use crate::{
    editor::{self, Sessions},
    engine::{Engine, Execution, Invocation, Settings},
    gateway::{Gateway, Origin, Rejection, field},
    meter::Denied,
    projects,
    sdk::Validation,
};
use anyhow::{Context, Result, ensure};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Query, State},
    http::StatusCode,
    response::{IntoResponse, Response},
    routing::{get, post},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{env, sync::Arc, time::Duration};
use tokio::{net::TcpListener, time::sleep};

pub type App = Arc<Service>;
pub struct Service {
    pub engine: Engine,
    pub gateway: Gateway,
    pub sessions: Sessions,
    pub source_limit: usize,
    pub image_budget: u64,
    pub log_limit: usize,
    pub log_ttl: u64,
}
pub struct Fault(pub anyhow::Error);
impl<E> From<E> for Fault
where
    E: Into<anyhow::Error>,
{
    fn from(e: E) -> Self {
        Self(e.into())
    }
}
impl IntoResponse for Fault {
    fn into_response(self) -> Response {
        if let Some(err) = self.0.downcast_ref::<Rejection>() {
            return (
                StatusCode::from_u16(err.0).unwrap_or(StatusCode::BAD_GATEWAY),
                Json(&err.1),
            )
                .into_response();
        }
        let (status, key) = match self.0.downcast_ref::<Denied>() {
            Some(Denied::Busy) => (StatusCode::CONFLICT, "sandbox_slot_busy"),
            Some(Denied::Empty) => (StatusCode::FORBIDDEN, "billing_balance_blocked"),
            None if self.0.is::<tokio::time::error::Elapsed>() => {
                (StatusCode::GATEWAY_TIMEOUT, "timeout")
            }
            None if self.0.is::<tokio_postgres::Error>()
                || self.0.is::<redis::RedisError>()
                || self.0.is::<std::io::Error>()
                || self.0.is::<reqwest::Error>() =>
            {
                log_dependency("request", &self.0);
                return (
                    StatusCode::SERVICE_UNAVAILABLE,
                    Json(json!({"detail":"Service unavailable","error_code":"unavailable"})),
                )
                    .into_response();
            }
            None => (StatusCode::BAD_REQUEST, "ws_invalid_payload"),
        };
        (
            status,
            Json(json!({"detail":self.0.to_string(),"error_code":key,"code":key})),
        )
            .into_response()
    }
}
pub type Reply = Result<Json<Value>, Fault>;
fn required(key: &str) -> Result<String> {
    env::var(key)
        .ok()
        .filter(|v| !v.trim().is_empty())
        .with_context(|| format!("{key} required"))
}
pub fn number<T: std::str::FromStr>(key: &str, default: T) -> Result<T> {
    match env::var(key) {
        Ok(raw) => raw.parse().ok().with_context(|| format!("invalid {key}")),
        Err(env::VarError::NotPresent) => Ok(default),
        Err(e) => Err(e.into()),
    }
}
// Keep storage paths, credentials and customer payloads out of logs and responses.
fn log_dependency(stage: &str, error: &anyhow::Error) {
    if let Some(e) = error.downcast_ref::<tokio_postgres::Error>() {
        let code = e.code().map_or("unknown", |code| code.code());
        eprintln!("sandbox dependency stage={stage} postgres={code}");
    } else if let Some(e) = error.downcast_ref::<std::io::Error>() {
        eprintln!("sandbox dependency stage={stage} io={:?}", e.kind());
    } else if let Some(e) = error.downcast_ref::<redis::RedisError>() {
        eprintln!("sandbox dependency stage={stage} redis={:?}", e.kind());
    } else if error.is::<reqwest::Error>() {
        eprintln!("sandbox dependency stage={stage} http");
    }
}

fn failure(ctx: &Value, stage: &str, error: &anyhow::Error) -> Value {
    let (stage, kind) = if error.is::<crate::syntax::PolicyViolation>() {
        ("security", "SandboxPolicyViolation")
    } else if error
        .downcast_ref::<Rejection>()
        .is_some_and(|r| r.0 == 403)
    {
        ("security", "PermissionError")
    } else if error.is::<tokio::time::error::Elapsed>() {
        ("timeout", "TimeoutError")
    } else if let Some(denied) = error.downcast_ref::<Denied>() {
        match denied {
            Denied::Empty => ("billing", "BillingBalanceBlockedError"),
            Denied::Busy => ("capacity", "PlatformConflictError"),
        }
    } else if error.is::<tokio_postgres::Error>()
        || error.is::<std::io::Error>()
        || error.is::<redis::RedisError>()
    {
        log_dependency(stage, error);
        ("infrastructure", "ServiceUnavailable")
    } else {
        (stage, "RuntimeError")
    };
    let message = if stage == "infrastructure" {
        "Sandbox unavailable".to_owned()
    } else {
        error.to_string().chars().take(4096).collect()
    };
    json!({"stage":stage,"service":"sandbox","message":message,"exception_type":kind,
        "request_id":ctx["request_id"],"trace_id":ctx["trace_id"]})
}
async fn validate(State(app): State<App>, Json(request): Json<Validation>) -> Json<Value> {
    let ctx = request.context.clone();
    let language = request.language.clone();
    let entry = request.entrypoint.clone().unwrap_or_default();
    let result = async {
        app.engine.authorize(&ctx)?;
        app.gateway.require_actor(&app.engine, &ctx).await?;
        app.engine.validate(request).await
    }
    .await;
    Json(match result {
        Ok(p) => json!({"valid":true,"program_id":p.program_id}),
        Err(e) => {
            let mut error = failure(&ctx, "build", &e);
            if let Some(site) = e.downcast_ref::<crate::syntax::SyntaxError>() {
                error["exception_type"] = json!("SyntaxError");
                error["diagnostic"] = json!({
                    "kind":"build", "source":{"language":language,"entrypoint":entry,"revision":site.revision},
                    "frames":[{"function":entry,"scope":"user","role":"origin",
                        "location":{"kind":"point","start":[site.line,site.column]}}],
                    "truncated":false,"causes":[]
                });
            }
            json!({"valid":false,"error":error})
        }
    })
}
async fn run(app: &Service, req: &Execution) -> Result<(Value, bool)> {
    let ctx = &req.context;
    app.engine.authorize(ctx)?;
    app.gateway.require_actor(&app.engine, ctx).await?;
    let mut debug =
        crate::debug::Debug::new(ctx, req.debug.as_ref(), &app.gateway, req.timeout_seconds)?;
    let watch = debug.as_ref().map(|d| d.key.clone());
    let mut project = false;
    let result = {
        let operation = app
            .engine
            .execute(req, &app.gateway, &mut debug, &mut project);
        tokio::pin!(operation);
        loop {
            tokio::select! {
                response=&mut operation=>break response,
                _=sleep(Duration::from_millis(300))=>{
                    app.gateway.check(ctx).await?;
                    if let Some(key)=&watch{crate::debug::debug_active(&app.gateway,key).await?;}
                }
            }
        }
    };
    if project {
        projects::log_execution(app, ctx, &result).await?;
    }
    let (output, hot) = result?;
    if let Some(f) = output.get("failure") {
        let message = field(f, "message")?.chars().take(4096).collect::<String>();
        let mut error = failure(ctx, "user", &anyhow::anyhow!("{message}"));
        error["exception_type"] = json!(
            field(f, "exception_type")?
                .chars()
                .take(256)
                .collect::<String>()
        );
        error["diagnostic"] = f["diagnostic"].clone();
        if req
            .debug
            .as_ref()
            .is_some_and(|s| s["break_on_exception"] == true)
            && let Some(debug) = debug.as_mut()
        {
            debug.exception(&error).await?;
        }
        return Ok((json!({"status":"failed","error":error}), hot));
    }
    Ok((output, hot))
}
async fn execute(State(app): State<App>, Json(req): Json<Execution>) -> Response {
    match run(&app, &req).await {
        Ok((output, hot)) => {
            let mode = if hot { "hot" } else { "cold" };
            ([("x-sandbox-vm", mode)], Json(output)).into_response()
        }
        Err(e) => Json(json!({"status":"failed","error":failure(&req.context,"runtime",&e)}))
            .into_response(),
    }
}
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct GraphCall {
    request_id: String,
    request: Value,
}

async fn call(State(app): State<App>, Json(mut req): Json<Value>) -> Reply {
    if req["message"]
        .as_str()
        .is_some_and(|m| m.starts_with("sandbox.read\n"))
    {
        let read = app
            .engine
            .signed_request("sandbox.read", &req)
            .map_err(|_| Rejection(403, json!({"detail":"Invalid delegated read"})))?;
        return Ok(Json(app.gateway.read(&app.engine, &read).await?));
    }
    let origin = if req.get("message").is_some() {
        let signed: GraphCall =
            serde_json::from_value(app.engine.signed_request("sandbox.tool", &req)?)?;
        req = signed.request;
        Origin::Graph {
            request_id: uuid::Uuid::parse_str(&signed.request_id)?,
        }
    } else {
        Origin::Sdk
    };
    let ctx = req
        .as_object_mut()
        .and_then(|map| map.remove("context"))
        .context("missing execution context")?;
    let call: Invocation = serde_json::from_value(req)?;
    Ok(Json(
        app.gateway.call(&app.engine, &ctx, call, origin).await?,
    ))
}
async fn manifest(State(app): State<App>) -> Reply {
    Ok(Json(app.gateway.manifest(None, None)))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CodegenScope {
    language: String,
    names: std::collections::BTreeSet<String>,
}

async fn codegen_snapshot(State(app): State<App>, Json(q): Json<CodegenScope>) -> Reply {
    let manifest = app.gateway.manifest(Some(&q.language), Some(&q.names));
    Ok(Json(crate::documentation::codegen_snapshot(
        manifest,
        &q.language,
    )?))
}
#[derive(Deserialize)]
struct Docs {
    language: Option<String>,
}
async fn documentation(State(app): State<App>, Query(q): Query<Docs>) -> Reply {
    Ok(Json(crate::documentation::documentation(
        app.gateway.manifest(q.language.as_deref(), None),
        q.language.as_deref(),
    )?))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ToolSources {
    language: String,
    tool_ids: Vec<String>,
}

async fn tool_sources(Json(q): Json<ToolSources>) -> Reply {
    if !(1..=4096).contains(&q.tool_ids.len()) {
        return Err(anyhow::anyhow!("invalid tool count").into());
    }
    let sources = q
        .tool_ids
        .iter()
        .map(|id| crate::sdk::tool_source(&q.language, id))
        .collect::<Result<Vec<_>>>()?;
    Ok(Json(json!({"sources":sources})))
}
async fn live() -> StatusCode {
    StatusCode::NO_CONTENT
}

async fn ready(State(app): State<App>) -> Result<StatusCode, Fault> {
    let database = async {
        app.engine
            .database()
            .await?
            .simple_query("SELECT 1")
            .await?;
        Ok::<_, anyhow::Error>(())
    };
    let redis = async {
        let _: String = redis::cmd("PING")
            .query_async(&mut app.gateway.redis.clone())
            .await?;
        Ok::<_, anyhow::Error>(())
    };
    tokio::try_join!(database, redis)?;
    Ok(StatusCode::NO_CONTENT)
}

async fn health(State(app): State<App>) -> Reply {
    ready(State(app.clone())).await?;
    crate::node::check(&app.engine.settings.socket).await?;
    app.engine.tracing().await?.simple_query("SELECT 1").await?;
    Ok(Json(json!({"status":"ok","service":"sandbox"})))
}
#[derive(Deserialize)]
struct Page {
    page: Option<usize>,
    per_page: Option<usize>,
    attempt: Option<u32>,
}
tokio::task_local! {
    pub(crate) static TEST_SCOPE: axum::http::HeaderValue;
}

async fn test_scope(request: axum::extract::Request, next: axum::middleware::Next) -> Response {
    match request.headers().get("X-Test-Scope").cloned() {
        Some(scope) => TEST_SCOPE.scope(scope, next.run(request)).await,
        None => next.run(request).await,
    }
}

fn testing() -> Router<App> {
    Router::new()
    .route("/capabilities/testing-redirect",get(async || axum::response::Redirect::temporary("/sandbox/api/v1/capabilities/manifest")))
    .route("/capabilities/testing-echo",post(async |Json(payload):Json<Value>|Json(json!({"method":"POST","echo":payload}))))
    .route("/capabilities/testing-paginated",get(async |Query(q):Query<Page>|->Reply{
        let page=q.page.unwrap_or(1);
        let per=q.per_page.unwrap_or(3);
        if page==0||!(1..=100).contains(&per){return Err(anyhow::anyhow!("invalid page").into())}
        let items=(1..=7).skip((page-1).saturating_mul(per).min(7)).take(per).map(|i|json!({"id":i,"name":format!("item-{i}"),"price":i as f64*100.0})).collect::<Vec<_>>();
        Ok(Json(json!({"items":items,"page":page,"per_page":per,"total":7,"has_more":page.saturating_mul(per)<7})))
    }))
    .route("/capabilities/testing-flaky",get(async|Query(q):Query<Page>|{
        let n=q.attempt.unwrap_or(1);
        if n<3{return (StatusCode::BAD_GATEWAY,Json(json!({"detail":"simulated transient failure"})))}
        (StatusCode::OK,Json(json!({"ok":true,"attempt":n,"message":"recovered on attempt 3"})))
    }))
}
pub fn routes(app: App, test: bool) -> Router {
    let mut api = Router::new()
        .route("/exec", post(execute))
        .route("/validate", post(validate))
        .route("/capabilities/call", post(call))
        .route(
            "/capabilities/manifest",
            get(manifest).post(codegen_snapshot),
        )
        .route("/capabilities/documentation", get(documentation))
        .route("/capabilities/tool-sources", post(tool_sources))
        .merge(editor::routes())
        .merge(projects::routes());
    if test {
        api = api
            .merge(testing())
            .layer(axum::middleware::from_fn(test_scope))
    }
    Router::new()
        .route("/health/live", get(live))
        .route("/health/ready", get(ready))
        .route("/health", get(health))
        .route("/sandbox/health", get(health))
        .nest("/sandbox/api/v1", api)
        .layer(DefaultBodyLimit::max(app.source_limit.saturating_mul(2)))
        .with_state(app)
}
pub fn settings() -> Result<Settings> {
    let settings = Settings {
        environments: required("SANDBOX_EXEC__ENVIRONMENTS_DIR")?.into(),
        programs: required("SANDBOX_EXEC__PROGRAMS_DIR")?.into(),
        socket: required("SANDBOX_EXEC__SOCKET")?.into(),
        limit: number("SANDBOX_EXEC__MAX_IMAGE_BYTES", 1 << 30)?,
        build_seconds: number("SANDBOX_EXEC__BUILD_TIMEOUT_SECONDS", 240)?,
        concurrency: number("SANDBOX_EXEC__BUILD_CONCURRENCY", 2)?,
        speculative_warmup: number("SANDBOX_EXEC__SPECULATIVE_WARMUP", true)?,
        database: required("DATABASE__SHARED_URL")?.replacen(
            "postgresql+asyncpg://",
            "postgresql://",
            1,
        ),
        tracing: required("DATABASE__TRACING_URL")?.replacen(
            "postgresql+asyncpg://",
            "postgresql://",
            1,
        ),
        public_key: required("SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY")?,
        enforce_balance: number("BILLING__BALANCE_ENFORCEMENT_ENABLED", true)?,
        exempt: serde_json::from_str(&required(
            "BILLING__BALANCE_ENFORCEMENT_EXEMPT_COMPANY_IDS",
        )?)?,
        included_us: include_str!("../../../core/billing/sandbox_included_ms")
            .trim()
            .parse::<i64>()?
            .checked_mul(1000)
            .context("invalid allowance")?,
    };
    ensure!(
        settings.included_us > 0 && settings.environments.is_dir() && settings.limit > 0,
        "invalid execution settings"
    );
    Ok(settings)
}

pub async fn serve() -> Result<()> {
    let addr = format!(
        "{}:{}",
        required("SERVER__HOST")?,
        required("SERVER__PORT")?
    );
    let settings = settings()?;
    let app = Arc::new(Service {
        gateway: Gateway::new(&required("DATABASE__REDIS_URL")?, |owner| {
            required(&format!("SERVER__{}_SERVICE_URL", owner.to_uppercase()))
        })
        .await?,
        engine: Engine::new(settings)?,
        sessions: Sessions::new()?,
        source_limit: number("SANDBOX_GUEST__MAX_SOURCE_BYTES", 50 << 20)?,
        image_budget: number("SANDBOX_GUEST__COMPANY_IMAGE_BUDGET_BYTES", 3 << 30)?,
        log_limit: number("SANDBOX_GUEST__LOG_LINES_MAX", 2000)?,
        log_ttl: number("SANDBOX_GUEST__LOG_RETENTION_SECONDS", 86400)?,
    });
    let test = env::var("SERVER__ENV").is_ok_and(|e| e == "test");
    let socket = TcpListener::bind(addr).await?;
    axum::serve(socket, routes(app, test))
        .with_graceful_shutdown(async {
            let mut term =
                tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
                    .expect("SIGTERM");
            tokio::select! {_=term.recv()=>(),_=tokio::signal::ctrl_c()=>()}
        })
        .await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn publication_timeout_is_not_a_manifest_error() {
        let error = tokio::time::timeout(std::time::Duration::ZERO, std::future::pending::<()>())
            .await
            .unwrap_err();
        let error = anyhow::Error::new(error).context("publication timed out");
        assert_eq!(failure(&Value::Null, "build", &error)["stage"], "timeout");
        let response = Fault(error).into_response();
        assert_eq!(response.status(), StatusCode::GATEWAY_TIMEOUT);
        let raw = axum::body::to_bytes(response.into_body(), 4096)
            .await
            .unwrap();
        let body: Value = serde_json::from_slice(&raw).unwrap();
        assert_eq!(body["error_code"], "timeout");
        assert_eq!(body["detail"], "publication timed out");
    }
}
