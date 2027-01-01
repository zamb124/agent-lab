use crate::{
    build::Plan,
    meter::Meter,
    node::{Warmups, Worker},
    publications::Publications,
    registry::{Program, identity},
    sdk::Validation,
    store::{Files, Store},
};
use anyhow::{Context, Result, bail, ensure};
use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD};
use ed25519_dalek::{Signature, VerifyingKey};
use sandbox_protocol::hex;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};
use std::{
    collections::BTreeMap,
    path::PathBuf,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio::{sync::Mutex, time::timeout};
use tokio_postgres::{Client, NoTls, types::Type};

pub struct Settings {
    pub environments: PathBuf,
    pub programs: PathBuf,
    pub socket: PathBuf,
    pub limit: u64,
    pub build_seconds: u16,
    pub concurrency: usize,
    pub speculative_warmup: bool,
    pub database: String,
    pub tracing: String,
    pub enforce_balance: bool,
    pub exempt: std::collections::HashSet<String>,
    pub included_us: i64,
    pub public_key: String,
}
pub struct Engine {
    pub(crate) settings: Settings,
    key: VerifyingKey,
    builds: Publications<Program>,
    pub(crate) registry: crate::dependencies::Registry,
    warmups: Warmups,
    reader: Mutex<Option<std::sync::Arc<Client>>>,
    traces: Mutex<Option<std::sync::Arc<Client>>>,
}
pub(crate) async fn connect(url: &str) -> Result<Client> {
    let (client, connection) = tokio_postgres::connect(url, NoTls).await?;
    tokio::spawn(async move {
        if let Err(e) = connection.await {
            eprintln!("registry connection: {e}");
        }
    });
    Ok(client)
}
async fn get(client: &Client, company: &str, program: &str) -> Result<Option<Program>> {
    ensure!(hex(program), "invalid program_id");
    let row = client
        .query_typed_opt(
            "SELECT to_jsonb(p) - 'created_at' FROM sandbox_programs p
             WHERE company_id=$1 AND program_id=$2",
            &[(&company, Type::TEXT), (&program, Type::TEXT)],
        )
        .await?;
    let Some(row) = row else { return Ok(None) };
    let record: Program = serde_json::from_value(row.try_get(0)?)?;
    ensure!(
        identity(company, &record.build_key)? == record.program_id,
        "program identity mismatch"
    );
    Ok(Some(record))
}

async fn installed_program(
    client: &Client,
    worker: &Worker,
    company: &str,
    id: &str,
) -> Result<Option<Program>> {
    let Some(record) = get(client, company, id).await? else {
        return Ok(None);
    };
    if worker.install_if_available(&record.manifest_digest).await? {
        return Ok(Some(record));
    }
    // Publication has the source. Rebuild under the existing advisory lock.
    // The stored record remains authoritative and is compared after deployment.
    Ok(None)
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Invocation {
    pub name: String,
    #[serde(default)]
    pub args: Vec<Value>,
    #[serde(default)]
    pub kwargs: Map<String, Value>,
    #[serde(default)]
    pub state: Map<String, Value>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Execution {
    pub program_id: String,
    pub context: Value,
    pub timeout_seconds: u16,
    pub debug: Option<Value>,
    #[serde(default)]
    pub args: Map<String, Value>,
    #[serde(default)]
    pub state: Map<String, Value>,
    #[serde(default)]
    pub metadata: Map<String, Value>,
    #[serde(default)]
    pub env: BTreeMap<String, String>,
}
impl Execution {
    fn input(&self, function: bool) -> Result<Vec<u8>> {
        ensure!(
            self.env.is_empty() || !function,
            "environment overrides forbidden for SDK functions"
        );
        ensure!(self.debug.is_none() || function, "debug requires SDK");
        for (key, value) in &self.env {
            ensure!(
                key.starts_with(|c: char| c.is_ascii_uppercase())
                    && key
                        .bytes()
                        .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || b == b'_')
                    && !["OPENAI_", "CAPABILITY_", "PLATFORM_", "GUEST_"]
                        .iter()
                        .any(|p| key.starts_with(p))
                    && !matches!(
                        key.as_str(),
                        "PATH"
                            | "HOME"
                            | "XDG_CACHE_HOME"
                            | "LANG"
                            | "PYTHONUNBUFFERED"
                            | "PYTHONDONTWRITEBYTECODE"
                            | "PYTHONPATH"
                            | "PYTHONHOME"
                    )
                    && !value.trim().is_empty()
                    && !value.contains('\0'),
                "invalid guest environment"
            )
        }
        Ok(serde_json::to_vec(
            &json!({"args":self.args,"state":self.state,"metadata":self.metadata,"env":self.env}),
        )?)
    }
}
pub fn verify(key: &VerifyingKey, ctx: &Value) -> Result<Value> {
    let (data, sig) = ctx["execution_token"]
        .as_str()
        .and_then(|t| t.split_once('.'))
        .context("missing execution token")?;
    key.verify_strict(
        data.as_bytes(),
        &Signature::from_slice(&URL_SAFE_NO_PAD.decode(sig)?)?,
    )?;
    let claims: Value = serde_json::from_slice(&URL_SAFE_NO_PAD.decode(data)?)?;
    ensure!(
        claims["exp"].as_u64().context("missing expiration")?
            > SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs(),
        "expired execution token"
    );
    ensure!(
        claims
            .get("audience")
            .is_none_or(|a| a == "sandbox.capability"),
        "invalid audience"
    );
    for field in [
        "company_id",
        "flow_id",
        "branch_id",
        "session_id",
        "task_id",
        "context_id",
        "channel",
    ] {
        ensure!(
            claims[field].as_str().is_some_and(|s| !s.is_empty()) && claims[field] == ctx[field],
            "token mismatch {field}"
        );
    }
    for field in [
        "user_id",
        "public_embed_session_id",
        "request_id",
        "durable_execution_branch_id",
        "durable_node_schedule_sequence",
        "durable_superstep_sequence",
        "source_node_id",
        "source_tool_call_id",
        "namespace",
    ] {
        ensure!(claims[field] == ctx[field], "token mismatch {field}");
    }
    Ok(claims)
}

impl Engine {
    pub fn new(settings: Settings) -> Result<Self> {
        ensure!(
            (1..=600).contains(&settings.build_seconds)
                && (1..=256).contains(&settings.concurrency),
            "invalid build limits"
        );
        let key = VerifyingKey::from_bytes(
            &URL_SAFE_NO_PAD
                .decode(settings.public_key.trim())?
                .as_slice()
                .try_into()?,
        )?;
        let builds = Publications::new(settings.concurrency);
        Ok(Self {
            key,
            settings,
            builds,
            registry: crate::dependencies::Registry::new()?,
            warmups: Warmups::default(),
            reader: Mutex::new(None),
            traces: Mutex::new(None),
        })
    }
    pub fn signed_request(&self, scope: &str, request: &Value) -> Result<Value> {
        let text = crate::gateway::field(request, "message")?;
        let sig = URL_SAFE_NO_PAD.decode(crate::gateway::field(request, "signature")?)?;
        self.key
            .verify_strict(text.as_bytes(), &Signature::from_slice(&sig)?)?;
        let mut parts = text.splitn(3, '\n');
        ensure!(parts.next() == Some(scope), "invalid request scope");
        let exp: u64 = parts.next().context("missing expiration")?.parse()?;
        ensure!(
            exp > SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs(),
            "expired request"
        );
        Ok(serde_json::from_str(
            parts.next().context("missing request")?,
        )?)
    }
    pub fn authorize(&self, ctx: &Value) -> Result<Value> {
        verify(&self.key, ctx).map_err(|_| {
            crate::gateway::Rejection(403, json!({"detail":"Invalid execution token"})).into()
        })
    }
    pub(crate) async fn require_member(&self, actor: &Value) -> Result<()> {
        use crate::gateway::{Rejection, field};
        let company = field(actor, "company_id")?;
        let user = field(actor, "user_id")?;
        let member = self
            .database()
            .await?
            .query_typed_opt(
                "SELECT 1 FROM users u JOIN companies c ON c.company_id=$1
             WHERE u.user_id=$2 AND u.status::text='active'
               AND (to_jsonb(u.companies) ? $1 OR to_jsonb(c.members) ? $2)",
                &[(&company, Type::TEXT), (&user, Type::TEXT)],
            )
            .await?;
        if member.is_none() {
            return Err(Rejection(
                403,
                json!({"detail":"Company membership required","code":"forbidden"}),
            )
            .into());
        }
        Ok(())
    }
    pub async fn database(&self) -> Result<std::sync::Arc<Client>> {
        self.connection(&self.reader, &self.settings.database).await
    }
    pub async fn tracing(&self) -> Result<std::sync::Arc<Client>> {
        self.connection(&self.traces, &self.settings.tracing).await
    }
    async fn connection(
        &self,
        pool: &Mutex<Option<std::sync::Arc<Client>>>,
        url: &str,
    ) -> Result<std::sync::Arc<Client>> {
        let mut guard = pool.lock().await;
        if let Some(client) = guard.as_ref()
            && !client.is_closed()
        {
            return Ok(client.clone());
        }
        let client = std::sync::Arc::new(connect(url).await?);
        *guard = Some(client.clone());
        Ok(client)
    }
    pub fn worker(&self, company: &str, seconds: u16) -> Result<Worker> {
        ensure!((1..=600).contains(&seconds), "invalid timeout");
        Ok(Worker {
            socket: self.settings.socket.clone(),
            seconds,
            store: Store::new(&self.settings.programs, company, self.settings.limit)?,
        })
    }
    pub(crate) async fn validate(&self, source: Validation) -> Result<Program> {
        let actor = source.context.clone();
        let lang = source.language.clone();
        self.publish(&actor, lang, true, move || source.project())
            .await
    }
    pub async fn publish(
        &self,
        actor: &Value,
        lang: String,
        function: bool,
        files: impl FnOnce() -> Result<Files> + Send + 'static,
    ) -> Result<Program> {
        let record = self.build(actor, lang, function, files).await?;
        if self.settings.speculative_warmup {
            let worker = self.worker(&record.company_id, self.settings.build_seconds)?;
            self.warmups.request(worker, &record.manifest_digest)?;
        }
        Ok(record)
    }
    pub async fn build(
        &self,
        actor: &Value,
        lang: String,
        function: bool,
        files: impl FnOnce() -> Result<Files> + Send + 'static,
    ) -> Result<Program> {
        let company = actor["company_id"]
            .as_str()
            .context("missing company")?
            .to_owned();
        let seconds = self.settings.build_seconds;
        timeout(Duration::from_secs(seconds.into()), async {
            let permit = self.builds.reserve().await?;
            let worker = self.worker(&company, seconds)?;
            let root = self.settings.environments.clone();
            let plan = tokio::task::spawn_blocking(move || {
                Plan::new(root, company, &lang, files()?, function)
            })
            .await??;
            let id = plan.record.program_id.clone();
            let meter = Meter { engine: self, actor };
            self.builds
                .publish(permit, &id, self.publish_once(plan, &worker, &meter))
                .await
        })
        .await
        .with_context(|| format!("Публикация программы не завершилась за {seconds} с. Повторите сборку или уменьшите объём зависимостей."))?
    }
    async fn publish_once(
        &self,
        plan: Plan,
        worker: &Worker,
        meter: &Meter<'_>,
    ) -> Result<Program> {
        let company = &plan.record.company_id;
        let id = &plan.record.program_id;
        let reader = self.database().await?;
        if let Some(record) = installed_program(&reader, worker, company, id).await? {
            return Ok(record);
        }
        // The session owns exactly one publication lock. It closes on cancellation.
        let owner = connect(&self.settings.database).await?;
        owner
            .query_one(
                "SELECT pg_advisory_lock(hashtextextended($1,0))",
                &[&format!("sandbox.program:{id}")],
            )
            .await?;
        if let Some(record) = installed_program(&owner, worker, company, id).await? {
            return Ok(record);
        }
        let record = plan.deploy(worker, meter).await?;
        owner.execute("INSERT INTO sandbox_programs
            (company_id,program_id,build_key,source_digest,manifest_digest,runtime_digest,builder_digest,shim_digest,
             architecture,image_bytes,is_function,created_at)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,NOW()) ON CONFLICT DO NOTHING",
            &[&record.company_id,&record.program_id,&record.build_key,&record.source_digest,&record.manifest_digest,&record.runtime_digest,
            &record.builder_digest,&record.shim_digest,&record.architecture,&i64::try_from(record.image_bytes)?,&record.is_function]).await?;
        ensure!(
            get(&owner, &record.company_id, &record.program_id)
                .await?
                .as_ref()
                == Some(&record),
            "inconsistent publication"
        );
        Ok(record)
    }
    async fn program(&self, company: &str, id: &str) -> Result<Program> {
        let client = self.database().await?;
        get(&client, company, id)
            .await?
            .context("sandbox program not found")
    }

    /// Prepare one clean guest for an existing publication, without executing it.
    pub async fn warm(&self, company: &str, id: &str) -> Result<()> {
        let seconds = self.settings.build_seconds;
        timeout(Duration::from_secs(seconds.into()), async {
            let record = self.program(company, id).await?;
            let worker = self.worker(company, seconds)?;
            while !worker.try_warm(&record.manifest_digest).await? {
                tokio::time::sleep(Duration::from_millis(100)).await;
            }
            Ok(())
        })
        .await
        .context("standby guest preparation timed out")?
    }

    pub(crate) async fn execute(
        &self,
        req: &Execution,
        gateway: &crate::gateway::Gateway,
        debug: &mut Option<crate::debug::Debug>,
        project: &mut bool,
    ) -> Result<(Value, bool)> {
        let company = req.context["company_id"]
            .as_str()
            .context("missing company")?;
        let worker = self.worker(company, req.timeout_seconds)?;
        timeout(Duration::from_secs(req.timeout_seconds.into()), async {
            let record = self.program(company, &req.program_id).await?;
            let input = req.input(record.is_function)?;
            let attempt = worker.reserve(&record.manifest_digest, false).await?;
            let hot = attempt.hot;
            self.authorize(&req.context)?;
            *project = !record.is_function;
            if *project {
                crate::gateway::field(&req.context, "source_node_id")?;
                crate::gateway::field(&req.context, "user_id")?;
            }
            let mut effects = Vec::<Value>::new();
            let meter = Meter {
                engine: self,
                actor: &req.context,
            };
            let body = meter
                .assign("run", async {
                    // Reserve the next clean guest while this attempt is running.
                    if self.settings.speculative_warmup {
                        let refill = Worker {
                            seconds: self.settings.build_seconds,
                            ..worker.clone()
                        };
                        self.warmups.request(refill, &record.manifest_digest)?;
                    }
                    attempt
                        .execute(
                            &input,
                            Dispatch {
                                engine: self,
                                gateway,
                                ctx: &req.context,
                                debug,
                                effects: &mut effects,
                            },
                        )
                        .await
                })
                .await?;
            let mut output: Value = serde_json::from_slice(&body)?;
            let obj = output
                .as_object_mut()
                .context("expected program result object")?;
            if let Some(submitted) = obj.remove("platform_effects") {
                ensure!(submitted == json!(effects), "untrusted platform effects");
            }
            if !record.is_function {
                output = json!({"status":"completed","result":output});
            } else if let Some(raw) = obj.remove("failure") {
                let report =
                    crate::diagnostic::resolve(worker.store.clone(), record.manifest_digest, raw)
                        .await?;
                output = json!({"failure":report});
            } else if !matches!(output["status"].as_str(), Some("completed" | "interrupted"))
                || !output["error"].is_null()
            {
                bail!("invalid SDK result")
            }
            output["platform_effects"] = Value::Array(effects);
            Ok((output, hot))
        })
        .await?
    }
}

pub(crate) struct Dispatch<'a> {
    engine: &'a Engine,
    gateway: &'a crate::gateway::Gateway,
    ctx: &'a Value,
    debug: &'a mut Option<crate::debug::Debug>,
    effects: &'a mut Vec<Value>,
}
impl crate::node::Channel for Dispatch<'_> {
    async fn invoke(&mut self, payload: Vec<u8>) -> Result<Vec<u8>> {
        let call: Invocation = serde_json::from_slice(&payload)?;
        let reply = if call.name == "debug.line" {
            self.engine.authorize(self.ctx)?;
            let session = self.debug.as_mut().context("debug session required")?;
            session.visit(Value::Object(call.kwargs)).await?
        } else {
            self.gateway
                .call(self.engine, self.ctx, call, crate::gateway::Origin::Sdk)
                .await
                .or_else(crate::gateway::guest_error)?
        };
        if let Some(items) = reply.get("platform_effects") {
            self.effects
                .extend(items.as_array().context("invalid effects")?.iter().cloned());
        }
        Ok(serde_json::to_vec(&reply)?)
    }
}
