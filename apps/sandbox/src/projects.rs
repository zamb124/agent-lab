use crate::{
    engine::connect,
    gateway::{Rejection, field},
    server::{App, Fault, Reply, Service},
    store::{Files, Store, valid_path},
};
use anyhow::{Context, Result, ensure};
use axum::{
    Json, Router,
    extract::{Path, Query, State},
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use sandbox_protocol::{Manifest, hash, hex};
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashMap};

pub fn routes() -> Router<App> {
    Router::new()
        .route("/guest/rebuild", post(rebuild))
        .route("/guest/runtimes/{id}", get(status).delete(drop_project))
        .route("/guest/runtimes/{id}/logs", get(logs))
}
fn identity(actor: &Value, node: &str) -> Result<String> {
    let mut key = String::new();
    for key_name in ["company_id", "flow_id", "branch_id", node] {
        let s = field(actor, key_name)?;
        key.push_str(&format!("{}:{s}", s.chars().count()));
    }
    Ok(hash(key.as_bytes())[7..].to_owned())
}
fn source(input: Value, actor: &Value, limit: usize) -> Result<Files> {
    let encoded: BTreeMap<String, String> = serde_json::from_value(input)?;
    ensure!(
        !encoded.is_empty() && encoded.len() <= sandbox_protocol::PROJECT_FILES,
        "invalid source file count"
    );
    let mut remaining = limit;
    let mut files = Files::new();
    for (name, raw) in encoded {
        ensure!(valid_path(&name), "invalid source path");
        let bytes = STANDARD.decode(raw)?;
        remaining = remaining
            .checked_sub(bytes.len())
            .context("source exceeds company limit")?;
        files.insert(name, bytes);
    }
    let kind = field(actor, "invoke_kind")?;
    let args = actor["invoke_argv"]
        .as_array()
        .context("invoke_argv required")?;
    ensure!(
        !args.is_empty()
            && args
                .iter()
                .all(|v| v.as_str().is_some_and(|s| !s.trim().is_empty())),
        "invalid invocation"
    );
    let port = &actor["invoke_listen_port"];
    let entry = files.entry("sandbox.toml".into()).or_insert_with(|| {
        let mut declaration = format!("[invoke]\nkind={}\nargv={}\n", json!(kind), json!(args));
        if !port.is_null() {
            declaration.push_str(&format!("listen_port={port}\n"))
        }
        declaration.into_bytes()
    });
    let manifest: Value = toml::from_str(std::str::from_utf8(entry)?)?;
    let invoke = &manifest["invoke"];
    ensure!(
        invoke["kind"] == kind
            && invoke["argv"] == actor["invoke_argv"]
            && invoke["listen_port"] == *port,
        "sandbox.toml invocation conflicts with the program"
    );
    Ok(files)
}
fn budget(store: Store, digests: Vec<String>, limit: u64) -> Result<()> {
    let mut objects = HashMap::new();
    for id in digests {
        let bytes = std::fs::read(store.pin(&id)?)?;
        ensure!(hash(&bytes) == id, "invalid project manifest");
        let manifest: Manifest = serde_json::from_slice(&bytes)?;
        manifest.validate()?;
        objects.insert(id, bytes.len() as u64);
        for blob in manifest.blobs() {
            objects.insert(blob.digest.clone(), blob.size);
        }
    }
    objects
        .values()
        .try_fold(0u64, |n, size| n.checked_add(*size).filter(|s| *s <= limit))
        .ok_or_else(|| Rejection(409, json!({
            "error_code": "program_capacity_exceeded",
            "detail": format!("Превышен лимит образов компании ({limit} байт). Уменьшите размер результатов сборки или освободите место.")
        })))?;
    Ok(())
}
async fn publish(app: &Service, mut actor: Value) -> Result<Value> {
    let company = field(&actor, "company_id")?.to_string();
    let language = field(&actor, "language")?.to_string();
    let id = identity(&actor, "node_id")?;
    app.engine.require_member(&actor).await?;
    let encoded = actor
        .as_object_mut()
        .context("expected project")?
        .remove("files")
        .context("files required")?;
    let request = actor.clone();
    let limit = app.source_limit;
    let record = app
        .engine
        .publish(&actor, language, false, move || {
            source(encoded, &request, limit)
        })
        .await?;
    let mut conn = connect(&app.engine.settings.database).await?;
    let tx = conn.transaction().await?;
    tx.query_one(
        "SELECT pg_advisory_xact_lock(hashtext('sandbox.projects'),hashtext($1))",
        &[&company],
    )
    .await?;
    let mut digests = vec![record.manifest_digest.clone()];
    for row in tx.query("SELECT DISTINCT image_digest FROM sandbox_guests WHERE company_id=$1 AND sandbox_guest_id<>$2 AND image_digest IS NOT NULL",&[&company,&id]).await?{
        digests.push(row.try_get(0)?);
    }
    let store = app.engine.worker(&company, 60)?.store;
    let allowed = app.image_budget;
    tokio::task::spawn_blocking(move || budget(store, digests, allowed)).await??;
    let mut row = json!({"sandbox_guest_id":id,"image_digest":record.manifest_digest,"image_bytes":record.image_bytes,"build_status":"ready"});
    for key in [
        "company_id",
        "branch_id",
        "flow_id",
        "node_id",
        "catalog_id",
        "language",
        "invoke_kind",
        "invoke_argv",
        "invoke_listen_port",
        "git_url",
        "source_sha",
    ] {
        row[key] = actor[key].clone();
    }
    let updated=tx.execute("INSERT INTO sandbox_guests SELECT (jsonb_populate_record(NULL::sandbox_guests, $1::jsonb || jsonb_build_object('updated_at',now() AT TIME ZONE 'UTC'))).*
        ON CONFLICT(sandbox_guest_id) DO UPDATE SET catalog_id=excluded.catalog_id,language=excluded.language,
        invoke_kind=excluded.invoke_kind,invoke_argv=excluded.invoke_argv,invoke_listen_port=excluded.invoke_listen_port,
        git_url=excluded.git_url,source_sha=excluded.source_sha,image_digest=excluded.image_digest,image_bytes=excluded.image_bytes,
        build_status=excluded.build_status,build_error=NULL,updated_at=excluded.updated_at
        WHERE sandbox_guests.company_id=excluded.company_id",&[&row]).await?;
    ensure!(updated == 1, "project ownership mismatch");
    tx.commit().await?;
    append(
        app,
        &id,
        json!({"event":"published","line":record.program_id}),
    )
    .await?;
    Ok(
        json!({"program_id":record.program_id,"sandbox_guest_id":id,"image_digest":record.manifest_digest,
        "image_bytes":record.image_bytes,"build_status":"ready"}),
    )
}
async fn rebuild(State(app): State<App>, Json(input): Json<Value>) -> Reply {
    Ok(Json(
        publish(&app, app.engine.signed_request("sandbox.project", &input)?).await?,
    ))
}
fn company(app: &Service, headers: &HeaderMap, id: &str, action: &str) -> Result<String> {
    let verify = || -> Result<String> {
        let encoded = headers
            .get("x-sandbox-project")
            .context("missing project authorization")?
            .to_str()?;
        let grant = app.engine.signed_request(
            &format!("sandbox.project.{action}"),
            &serde_json::from_str(encoded)?,
        )?;
        ensure!(
            hex(id) && grant["runtime_id"] == id,
            "invalid project identifier"
        );
        Ok(field(&grant, "company_id")?.to_owned())
    };
    verify().map_err(|_| {
        Rejection(
            403,
            json!({"code":"forbidden","detail":"Invalid project authorization"}),
        )
        .into()
    })
}

async fn status(State(app): State<App>, Path(id): Path<String>, headers: HeaderMap) -> Reply {
    let owner = company(&app, &headers, &id, "status")?;
    let row = app
        .engine
        .database()
        .await?
        .query_opt(
            "SELECT to_jsonb(p) FROM sandbox_guests p WHERE sandbox_guest_id=$1 AND company_id=$2",
            &[&id, &owner],
        )
        .await?;
    let runtime = row.map(|r| r.try_get::<_, Value>(0)).transpose()?;
    Ok(Json(json!({"runtime":runtime})))
}
async fn drop_project(
    State(app): State<App>,
    Path(id): Path<String>,
    headers: HeaderMap,
) -> Result<StatusCode, Fault> {
    let owner = company(&app, &headers, &id, "drop")?;
    app.engine
        .database()
        .await?
        .execute(
            "DELETE FROM sandbox_guests WHERE sandbox_guest_id=$1 AND company_id=$2",
            &[&id, &owner],
        )
        .await?;
    Ok(StatusCode::NO_CONTENT)
}
async fn append(app: &Service, id: &str, mut item: Value) -> Result<()> {
    let mut redis = app.gateway.redis.clone();
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)?
        .as_secs_f64();
    item["ts"] = json!(now);
    let key = format!("guest:logs:{id}");
    redis::pipe()
        .atomic()
        .lpush(&key, item.to_string())
        .ignore()
        .ltrim(&key, 0, app.log_limit as isize - 1)
        .ignore()
        .expire(&key, app.log_ttl as i64)
        .ignore()
        .query_async::<()>(&mut redis)
        .await?;
    Ok(())
}
pub async fn log_execution(
    app: &Service,
    ctx: &Value,
    result: &Result<(Value, bool)>,
) -> Result<()> {
    let (event, line) = match result {
        Ok(_) => ("guest.invoke.completed", "completed".to_string()),
        Err(e) => ("guest.invoke.failed", e.to_string()),
    };
    let mut item = json!({"event":event,"line":line});
    for key in [
        "trace_id",
        "request_id",
        "task_id",
        "session_id",
        "context_id",
    ] {
        item[key] = ctx[key].clone();
    }
    append(app, &identity(ctx, "source_node_id")?, item).await
}
async fn logs(
    State(app): State<App>,
    Path(id): Path<String>,
    Query(filters): Query<HashMap<String, String>>,
    headers: HeaderMap,
) -> Reply {
    use redis::AsyncCommands;
    let owner = company(&app, &headers, &id, "logs")?;
    if app
        .engine
        .database()
        .await?
        .query_opt(
            "SELECT 1 FROM sandbox_guests WHERE sandbox_guest_id=$1 AND company_id=$2",
            &[&id, &owner],
        )
        .await?
        .is_none()
    {
        return Ok(Json(json!({"items":[]})));
    }
    if filters.iter().any(|(k, v)| {
        !matches!(k.as_str(), "task_id" | "context_id" | "session_id") || v.trim().is_empty()
    }) {
        return Err(anyhow::anyhow!("invalid project log filters").into());
    }
    let lines: Vec<String> = app
        .gateway
        .redis
        .clone()
        .lrange(format!("guest:logs:{id}"), 0, -1)
        .await?;
    let mut items = Vec::new();
    for raw in lines.into_iter().rev() {
        let line: Value = serde_json::from_str(&raw)?;
        if filters.iter().all(|(k, v)| line[k] == *v) {
            items.push(line)
        }
    }
    Ok(Json(json!({"items":items})))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn project_enforces_paths_and_limits_without_guessing_dependencies() {
        let actor = json!({"invoke_kind":"cli","invoke_argv":["python","main.py"]});
        for (file, data, ok) in [
            ("requirements.txt", "torch==2.0\n", true),
            ("requirements.txt", "cuda-python\n", true),
            ("uv.lock", "version = 1\nrevision = 1\n", true),
            ("uv.lock", "name = \"torch\"\n", true),
            ("main.py", "print('ok')\n", true),
            ("../main.py", "x", false),
            (
                "sandbox.toml",
                "[invoke]\nkind='cli'\nargv=['other']",
                false,
            ),
        ] {
            let body = json!({(file):STANDARD.encode(data)});
            assert_eq!(
                source(body.clone(), &actor, data.len()).is_ok(),
                ok,
                "{file} {data}"
            );
            assert!(source(body, &actor, data.len() - 1).is_err());
        }
    }

    #[test]
    fn charges_shared_layers_once() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let (store, base) = crate::store::fixture(dir.path())?;
        let (image, size) = store.compose(
            &base,
            Files::from([("code".into(), vec![1])]),
            &Default::default(),
        )?;
        let ids = vec![image.clone(), image];
        budget(store.clone(), ids.clone(), size)?;
        let error = budget(store.clone(), ids, size - 1)
            .unwrap_err()
            .downcast::<Rejection>()?;
        assert_eq!(error.0, 409);
        assert_eq!(error.1["error_code"], "program_capacity_exceeded");
        assert!(budget(store, vec![hash(b"unknown")], size).is_err());
        Ok(())
    }
}
