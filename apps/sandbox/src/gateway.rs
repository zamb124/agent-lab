//! Signed invocation policy. No authority or identity is ever accepted from guest frames.
use crate::engine::{Engine, Invocation};
use anyhow::{Context, Result, bail, ensure};
use redis::{AsyncCommands, aio::ConnectionManager};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio::time::{sleep, timeout};

#[derive(PartialEq, Eq)]
pub(crate) enum Origin {
    Sdk,
    Graph { request_id: uuid::Uuid },
}

fn tool_id<'a>(name: &'a str, origin: &Origin) -> Result<Option<&'a str>> {
    let tool = name.strip_prefix("tools.");
    ensure!(
        matches!(origin, Origin::Sdk) || tool.is_some(),
        "expected concrete tool"
    );
    if let Some(id) = tool {
        ensure!(!id.trim().is_empty() && id != "call", "invalid tool id");
    }
    Ok(tool)
}

// Only a single, signed graph operation may run as a search visitor.
// Office checks the live visitor and the upload's owner and session before reading.
fn search_attachment(claims: &Value, name: &str, origin: &Origin) -> bool {
    matches!(origin, Origin::Graph { .. })
        && name == "tools.read_file"
        && claims["flow_id"] == "public_search"
        && claims["public_embed_session_id"]
            .as_str()
            .is_some_and(|id| !id.is_empty())
        && claims["allowed_capabilities"]
            .as_array()
            .is_some_and(|caps| caps.len() == 1 && caps[0] == name)
}

fn require_grant(claims: &Value, name: &str) -> Result<u64> {
    let grants = match claims.get("allowed_capabilities") {
        None => &[][..],
        Some(value) => value
            .as_array()
            .context("invalid capability list")?
            .as_slice(),
    };
    if (claims["restrict_capabilities"] == true || !grants.is_empty())
        && !grants.iter().any(|n| n == name)
    {
        return Err(Rejection(
            403,
            json!({"detail":"Capability not allowed by execution token"}),
        )
        .into());
    }
    let limit = claims["max_calls"].as_u64().unwrap_or(0);
    if name == "sandbox.codegen" || grants.iter().any(|n| n == "sandbox.codegen") {
        Ok(if limit == 0 { 129 } else { limit.min(129) })
    } else {
        Ok(limit)
    }
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct ReadRoute {
    owner: String,
    fingerprint: String,
    target: Option<String>,
    partition_field: Option<String>,
}

pub struct Gateway {
    pub redis: ConnectionManager,
    http: reqwest::Client,
    endpoints: BTreeMap<String, String>,
    reads: BTreeMap<String, ReadRoute>,
    definitions: BTreeMap<String, Value>,
    flow_operations: BTreeSet<String>,
    pub(crate) operations: BTreeMap<String, String>,
}
pub fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .with_context(|| format!("invalid {key}"))
}

// Python's canonical signed identities use ASCII JSON and sorted object keys.
pub fn digest(value: &Value, spaced: bool) -> String {
    use std::fmt::Write;
    let source = value.to_string();
    let mut canonical = String::new();
    let mut quoted = false;
    let mut escaped = false;
    for c in source.chars() {
        if c == '"' && !escaped {
            quoted = !quoted
        }
        escaped = c == '\\' && !escaped;
        if c.is_ascii() && c != '\u{7f}' {
            canonical.push(c)
        } else {
            for unit in c.encode_utf16(&mut [0; 2]) {
                write!(&mut canonical, "\\u{unit:04x}").unwrap();
            }
        }
        if spaced && !quoted && matches!(c, ',' | ':') {
            canonical.push(' ')
        }
    }
    format!("{:x}", Sha256::digest(canonical.as_bytes()))
}

#[derive(Debug)]
pub struct Rejection(pub u16, pub Value);
impl std::fmt::Display for Rejection {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.1)
    }
}
impl std::error::Error for Rejection {}

/// Only a domain's explicit, public argument diagnostic can be handled by
/// guest code. Denials, cancellation and infrastructure failures terminate it.
pub(crate) fn guest_error(error: anyhow::Error) -> Result<Value> {
    if let Some(Rejection(400, payload)) = error.downcast_ref::<Rejection>()
        && payload["error_code"] == "invalid_operation_arguments"
        && let Some(detail) = payload["detail"].as_str().filter(|s| !s.trim().is_empty())
    {
        return Ok(json!({"status":"invalid_arguments", "detail":detail, "state":null}));
    }
    Err(error)
}

impl Gateway {
    pub async fn new(redis: &str, endpoint: impl Fn(&str) -> Result<String>) -> Result<Self> {
        let mut definitions = BTreeMap::new();
        let mut operations = BTreeMap::new();
        for entry in serde_json::from_str::<Vec<Value>>(include_str!("../capabilities.json"))? {
            if let Some(tool) = entry["tool_id"].as_str() {
                ensure!(
                    operations
                        .insert(tool.to_owned(), field(&entry, "name")?.to_owned())
                        .is_none(),
                    "duplicate tool"
                );
            }
            ensure!(
                definitions
                    .insert(field(&entry, "name")?.to_owned(), entry)
                    .is_none(),
                "duplicate capability"
            );
        }
        #[derive(serde::Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Routes {
            flows: Vec<String>,
            platform: Vec<String>,
            reads: BTreeMap<String, ReadRoute>,
            aliases: BTreeMap<String, String>,
            standalone: Vec<Value>,
        }
        let routes: Routes = serde_json::from_str(include_str!("../tool_routes.json"))?;
        ensure!(
            !routes.platform.is_empty() && !routes.flows.is_empty(),
            "empty tool routes"
        );
        ensure!(!routes.reads.is_empty(), "empty connected route table");
        let mut endpoints = BTreeMap::new();
        for owner in ["flows", "office", "frontend", "worktracker", "search"]
            .into_iter()
            .chain(routes.reads.values().map(|r| r.owner.as_str()))
        {
            if !endpoints.contains_key(owner) {
                endpoints.insert(owner.to_owned(), endpoint(owner)?);
            }
        }
        for (id, method) in routes.aliases {
            let binding = operations.get(&id).context("alias without operation")?;
            let mut alias = definitions
                .get(binding)
                .context("unpublished operation")?
                .clone();
            let object = alias.as_object_mut().context("invalid operation schema")?;
            object.remove("tool_id");
            let name = format!("tools.{id}");
            alias["name"] = json!(name);
            alias["sdk_namespace"] = json!("tools");
            alias["sdk_method"] = json!(method);
            let tags = alias["tags"]
                .as_array_mut()
                .context("missing operation tags")?;
            if !tags.iter().any(|tag| tag == "tools") {
                tags.insert(0, json!("tools"));
            }
            ensure!(
                definitions.insert(name, alias).is_none(),
                "duplicate tool alias"
            );
        }
        for tool in routes.standalone {
            let name = field(&tool, "name")?.to_owned();
            ensure!(
                name.starts_with("tools.") && definitions.insert(name, tool).is_none(),
                "invalid standalone tool"
            );
        }
        for id in routes.platform {
            ensure!(
                !id.trim().is_empty()
                    && operations
                        .insert(id.clone(), format!("tools.{id}"))
                        .is_none(),
                "invalid platform tool {id}"
            );
        }
        let mut flow_operations = BTreeSet::new();
        for id in routes.flows {
            ensure!(
                !id.trim().is_empty()
                    && !operations.contains_key(&id)
                    && flow_operations.insert(id.clone()),
                "invalid or duplicate flow operation: {id}"
            );
        }
        let http = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs(5))
            .build()?;
        let redis = redis::Client::open(redis)?.get_connection_manager().await?;
        Ok(Self {
            redis,
            http,
            endpoints,
            reads: routes.reads,
            definitions,
            flow_operations,
            operations,
        })
    }
    pub(crate) async fn domain(
        &self,
        ctx: &Value,
        grant: &str,
        name: &str,
        args: Value,
        state: Value,
    ) -> Result<Value> {
        let domain = name.split_once('.').context("invalid operation")?.0;
        let owner = match domain {
            "search" | "worktracker" | "flows" => domain,
            "files" | "images" | "tables" | "voice" => "office",
            _ if let Some(route) = self.reads.get(name) => &route.owner,
            "tools" | "http" | "platform" | "log" | "trace" | "channel" | "ui" | "llm" | "text"
            | "sandbox" => "frontend",
            _ if self.definitions.contains_key(name) => "frontend",
            _ => bail!("unregistered domain"),
        };
        let command = json!({"operation":name,"request":{"context":ctx,"name":grant,"kwargs":args,"state":state}});
        self.deliver(owner, &command).await
    }

    async fn deliver(&self, owner: &str, command: &Value) -> Result<Value> {
        let base = self.endpoints.get(owner).context("unregistered receiver")?;
        let id = uuid::Uuid::new_v4().to_string();
        let body = serde_json::to_vec(command)?;
        ensure!(
            body.len() <= sandbox_protocol::MESSAGE,
            "oversized operation"
        );
        let key = format!("sandbox:{owner}:{id}");
        let _: () = self
            .redis
            .clone()
            .set_ex(&key, sandbox_protocol::hash(&body), 30)
            .await?;
        let url = format!("{base}/{owner}/api/internal/capabilities");
        Self::response(
            self.http
                .post(url)
                .header("X-Operation-Id", id)
                .header("Content-Type", "application/json")
                .body(body),
        )
        .await
    }
    async fn response(request: reqwest::RequestBuilder) -> Result<Value> {
        let request = match crate::server::TEST_SCOPE.try_with(Clone::clone) {
            Ok(scope) => request.header("X-Test-Scope", scope),
            Err(_) => request,
        };
        let mut response = request.send().await?;
        let status = response.status();
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await? {
            ensure!(
                bytes.len() + chunk.len() <= 32 << 20,
                "oversized tool response"
            );
            bytes.extend_from_slice(&chunk);
        }
        if !status.is_success() {
            let payload = serde_json::from_slice(&bytes)
                .unwrap_or_else(|_| json!({"detail":"Tool request failed"}));
            return Err(Rejection(status.as_u16(), payload).into());
        }
        Ok(serde_json::from_slice(&bytes)?)
    }
    pub fn manifest(&self, language: Option<&str>, names: Option<&BTreeSet<String>>) -> Value {
        let selected = self
            .definitions
            .iter()
            .filter(|(name, def)| {
                names.is_none_or(|allowed| allowed.contains(*name))
                    && language.is_none_or(|lang| {
                        def["languages"]
                            .as_array()
                            .is_some_and(|langs| langs.iter().any(|v| v == lang))
                    })
            })
            .map(|(_, def)| def)
            .collect::<Vec<_>>();
        json!({"version":"capabilities.v1","capabilities":selected})
    }
    pub(crate) async fn require_actor(&self, engine: &Engine, ctx: &Value) -> Result<()> {
        tokio::try_join!(self.check(ctx), engine.require_member(ctx))?;
        Ok(())
    }
    pub async fn check(&self, ctx: &Value) -> Result<()> {
        let company = field(ctx, "company_id")?;
        let task = field(ctx, "task_id")?;
        let key = format!(
            "execution:{{{}}}:cancelled",
            digest(&json!([company, task]), false)
        );
        let user = field(ctx, "user_id")?;
        let (cancelled, revoked): (bool, bool) = redis::pipe()
            .exists(key)
            .exists(format!("identity:membership_revoked:{user}:{company}"))
            .query_async(&mut self.redis.clone())
            .await?;
        if cancelled {
            return Err(Rejection(409, json!({"detail":"Task cancelled"})).into());
        }
        if revoked {
            return Err(Rejection(403, json!({"detail":"Company membership revoked"})).into());
        }
        Ok(())
    }
    async fn admit(
        &self,
        scope: &str,
        identity: &Value,
        expires: i64,
        limit: u64,
        nonce: Option<&str>,
    ) -> Result<(i64, Duration)> {
        let mut redis = self.redis.clone();
        let mut admission = redis::cmd("EVAL");
        let mut keys = vec![
            format!("{scope}:cancelled"),
            format!("{scope}:budget:{}", digest(identity, false)),
        ];
        if let Some(request_id) = nonce {
            keys.push(format!("{scope}:tool:{request_id}"));
        }
        let deadline: i64 = admission
            .arg(include_str!("admit.lua"))
            .arg(keys.len())
            .arg(&keys)
            .arg(expires)
            .arg(limit)
            .arg(3660)
            .query_async(&mut redis)
            .await?;
        if deadline < 0 {
            let (code, detail) = match deadline {
                -1 => (409, "Task cancelled"),
                -2 => (409, "Sandbox execution deadline exceeded"),
                -3 => (403, "Sandbox execution max_calls exceeded"),
                -4 => (409, "Tool request already admitted"),
                _ => bail!("invalid admission result"),
            };
            return Err(Rejection(code, json!({"detail":detail})).into());
        }
        let remaining = Duration::from_secs(deadline as u64)
            .checked_sub(SystemTime::now().duration_since(UNIX_EPOCH)?)
            .context("execution expired")?;
        Ok((deadline, remaining))
    }

    async fn live_read(&self, request: &Value, route: &ReadRoute) -> Result<()> {
        let denied = || Rejection(403, json!({"detail":"Read outside connection grant"}));
        let key = field(request, "grant_key")?;
        let hash = key
            .strip_prefix("mcp:oauth:grant:")
            .context("invalid grant reference")?;
        ensure!(
            hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit()),
            "invalid reference"
        );
        let user = field(request, "user_id")?;
        let company = field(request, "company_id")?;
        let (grant, revoked): (Option<String>, bool) = redis::pipe()
            .get(key)
            .exists(format!("identity:membership_revoked:{user}:{company}"))
            .query_async(&mut self.redis.clone())
            .await?;
        let grant: Value = serde_json::from_str(&grant.ok_or_else(denied)?)?;
        let name = field(request, "operation")?;
        let domain = name.split_once('.').context("invalid read")?.0;
        if revoked
            || ["company_id", "user_id", "namespace", "issuer"]
                .iter()
                .any(|k| grant[*k] != request[*k])
            || grant["contracts"][name] != route.fingerprint
            || request["fingerprint"] != route.fingerprint
        {
            return Err(denied().into());
        }
        if let Some(target) = grant["targets"].get(domain) {
            let field = route.target.as_deref().ok_or_else(denied)?;
            let value = target.as_str().ok_or_else(denied)?;
            let primary = if let Some(partition) = &route.partition_field {
                let (primary, part) = value.split_once('/').ok_or_else(denied)?;
                if part.is_empty() || part.contains('/') || request["kwargs"][partition] != part {
                    return Err(denied().into());
                }
                primary
            } else {
                value
            };
            if primary.is_empty() || request["kwargs"][field] != primary {
                return Err(denied().into());
            }
        } else if route.partition_field.is_some() {
            return Err(denied().into());
        }
        Ok(())
    }

    pub(crate) async fn read(&self, engine: &Engine, request: &Value) -> Result<Value> {
        let name = field(request, "operation")?;
        let route = self
            .reads
            .get(name)
            .ok_or_else(|| Rejection(403, json!({"detail":"Unknown connected read"})))?;
        let request_id = field(request, "request_id")?;
        uuid::Uuid::parse_str(request_id)?;
        tokio::try_join!(
            self.live_read(request, route),
            engine.require_member(request)
        )?;
        let expires = request["expires"].as_i64().context("expiration required")?;
        let identity = json!([request["company_id"], request_id]);
        let scope = format!("execution:{{{}}}", digest(&identity, false));
        let (_, left) = self
            .admit(&scope, &identity, expires, 1, Some(request_id))
            .await?;
        let result = Self::bounded(left, self.deliver(&route.owner, request), || {
            self.live_read(request, route)
        })
        .await?;
        self.live_read(request, route).await?;
        Ok(result)
    }

    async fn bounded<T: Future<Output = Result<()>>>(
        left: Duration,
        operation: impl Future<Output = Result<Value>>,
        check: impl Fn() -> T,
    ) -> Result<Value> {
        tokio::pin!(operation);
        timeout(left, async {
            loop {
                tokio::select! {
                    result = &mut operation => return result,
                    _ = sleep(Duration::from_millis(500)) => check().await?,
                }
            }
        })
        .await?
    }

    pub(crate) async fn call(
        &self,
        engine: &Engine,
        ctx: &Value,
        call: Invocation,
        origin: Origin,
    ) -> Result<Value> {
        let claims = engine.authorize(ctx)?;
        let name = call.name.as_str();
        ensure!(
            call.args.is_empty(),
            "Only named capability arguments are supported"
        );
        let tool = tool_id(name, &origin)?;
        ensure!(
            self.definitions.contains_key(name) || tool.is_some(),
            "Unknown capability: {name}"
        );
        if tool.is_some() {
            for key in [
                "company_id",
                "user_id",
                "task_id",
                "session_id",
                "context_id",
                "branch_id",
                "flow_id",
            ] {
                if call.state.get(key).is_some_and(|value| value != &ctx[key]) {
                    return Err(Rejection(
                        403,
                        json!({"detail":"Tool state differs from signed identity"}),
                    )
                    .into());
                }
            }
        }
        let limit = require_grant(&claims, name)?;
        let company = field(ctx, "company_id")?;
        if search_attachment(&claims, name, &origin) {
            self.check(ctx).await?;
        } else {
            self.require_actor(engine, ctx).await?;
        }
        let scope = format!(
            "execution:{{{}}}",
            digest(&json!([company, ctx["task_id"]]), false)
        );
        let mut identity: Value = [
            "branch_id",
            "company_id",
            "context_id",
            "flow_id",
            "session_id",
            "source_node_id",
            "source_tool_call_id",
            "task_id",
        ]
        .into_iter()
        .map(|k| (k.to_owned(), ctx[k].clone()))
        .collect();
        if !claims["public_embed_session_id"].is_null() {
            identity["public_embed_session_id"] = claims["public_embed_session_id"].clone();
        }
        let nonce = match &origin {
            Origin::Graph { request_id } => Some(request_id.to_string()),
            Origin::Sdk => None,
        };
        let (deadline, left) = self
            .admit(
                &scope,
                &identity,
                claims["exp"].as_i64().context("expiration required")?,
                limit,
                nonce.as_deref(),
            )
            .await?;
        let operation = async {
            let args = Value::Object(call.kwargs);
            let mut state = Value::Object(call.state);
            match name {
                "flow.ask_user" => crate::tools::ask_user(&args, state),
                "files.create" | "files.replace" | "files.edit" | "files.delete" => {
                    self.file_operation(ctx, name, name, args, state).await
                }
                _ if name.starts_with("state.") || name.starts_with("channel.") => {
                    let result = crate::state::apply(name, &mut state, &args, ctx)?;
                    let mut response = json!({"status":"ok","state":state,"result":result});
                    if name == "channel.send_with_buttons" {
                        let mut issued = self.domain(ctx, name, name, args, json!({})).await?;
                        ensure!(
                            issued["status"] == "ok"
                                && issued["platform_effects"]
                                    .as_array()
                                    .is_some_and(|effects| effects.len() == 1),
                            "expected a single channel effect"
                        );
                        response["platform_effects"] = issued["platform_effects"].take();
                    }
                    Ok(response)
                }
                _ if let Some(tool) = tool => {
                    let apply = self.flow_operations.contains(tool);
                    let validated = match origin {
                        Origin::Graph { request_id } if apply => {
                            return Ok(
                                json!({"request_id":request_id.to_string(), "tool_id":tool, "deadline":deadline}),
                            );
                        }
                        Origin::Graph { .. } => args,
                        Origin::Sdk => {
                            let operation = if apply { "flows.apply" } else { "flows.tool" };
                            let mut decision = self
                                .domain(ctx, name, operation, args, state.clone())
                                .await?;
                            if let Some(status) = decision.get("status") {
                                ensure!(
                                    matches!(status.as_str(), Some("ok" | "interrupt")),
                                    "invalid graph result"
                                );
                                return Ok(decision);
                            }
                            ensure!(
                                !apply && decision["arguments"].is_object(),
                                "tool authorization missing"
                            );
                            decision["arguments"].take()
                        }
                    };
                    self.tool(ctx, tool, validated, state).await
                }
                _ => self.domain(ctx, name, name, args, state).await,
            }
        };
        Self::bounded(left, operation, || self.check(ctx)).await
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_a_scoped_graph_reader_can_use_search_attachments() {
        let graph = Origin::Graph {
            request_id: uuid::Uuid::new_v4(),
        };
        let name = "tools.read_file";
        let claims = json!({"flow_id":"public_search","public_embed_session_id":"sid","allowed_capabilities":[name]});
        assert!(search_attachment(&claims, name, &graph));
        assert!(!search_attachment(&claims, name, &Origin::Sdk));
        assert!(!search_attachment(&claims, "tools.create_file", &graph));
        for (field, value) in [
            ("flow_id", json!("other")),
            ("public_embed_session_id", Value::Null),
            ("public_embed_session_id", json!("")),
            ("allowed_capabilities", json!([])),
            ("allowed_capabilities", json!([name, "tools.create_file"])),
        ] {
            let mut other = claims.clone();
            other[field] = value;
            assert!(!search_attachment(&other, name, &graph));
        }
    }

    #[test]
    fn only_safe_operation_diagnostics_are_recoverable() {
        let payload = json!({
            "error_code":"invalid_operation_arguments", "detail":"ambiguous match",
            "input":"private", "platform_effects":[{}], "state":{"changed":true}
        });
        assert_eq!(
            guest_error(Rejection(400, payload.clone()).into()).unwrap(),
            json!({"status":"invalid_arguments", "detail":"ambiguous match", "state":null})
        );
        for status in [401, 403, 404, 409, 422, 429, 500, 503] {
            let error = guest_error(Rejection(status, payload.clone()).into()).unwrap_err();
            assert_eq!(error.downcast_ref::<Rejection>().unwrap().0, status);
        }
        for body in [
            json!({"detail":"other"}),
            json!({"error_code":"invalid_operation_arguments"}),
        ] {
            assert!(guest_error(Rejection(400, body).into()).is_err());
        }
    }

    #[test]
    fn tool_calls_have_one_concrete_target() {
        for origin in [
            Origin::Sdk,
            Origin::Graph {
                request_id: uuid::Uuid::new_v4(),
            },
        ] {
            assert_eq!(
                tool_id("tools.calculator", &origin).unwrap(),
                Some("calculator")
            );
            for name in ["tools.", "tools.call", "tools.  "] {
                assert!(tool_id(name, &origin).is_err());
            }
        }
        assert!(
            tool_id(
                "state.merge",
                &Origin::Graph {
                    request_id: uuid::Uuid::new_v4()
                }
            )
            .is_err()
        );
        assert_eq!(tool_id("state.merge", &Origin::Sdk).unwrap(), None);
    }

    #[test]
    fn restricted_grants_are_closed_and_codegen_budget_is_shared() {
        let restricted = json!({"restrict_capabilities":true});
        assert!(require_grant(&restricted, "tools.calculator").is_err());
        let mut claims = json!({"allowed_capabilities":["sandbox.codegen","tools.calculator"]});
        assert_eq!(require_grant(&claims, "tools.calculator").unwrap(), 129);
        assert!(require_grant(&claims, "tools.finish").is_err());
        claims["max_calls"] = json!(2);
        assert_eq!(require_grant(&claims, "sandbox.codegen").unwrap(), 2);
        assert_eq!(require_grant(&json!({}), "tools.calculator").unwrap(), 0);
    }
}
