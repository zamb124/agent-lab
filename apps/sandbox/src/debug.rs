use crate::gateway::{Gateway, digest, field};
use anyhow::{Context, Result, bail, ensure};
use redis::{AsyncCommands, aio::ConnectionManager};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
    time::Duration,
};
use tokio::time::sleep;
use uuid::Uuid;

pub(crate) const MAX_ROOTS: usize = 128;
// Collect one extra name so the UI can report truncated frames.
pub(crate) const ROOT_PROBE: usize = MAX_ROOTS + 1;
pub(crate) const MAX_ITEMS: usize = 256;
pub(crate) const MAX_DEPTH: usize = 5;

static SECRET: LazyLock<regex::Regex> = LazyLock::new(|| {
    regex::Regex::new(
        "(?i)password|passwd|secret|token|authorization|api.?key|cookie|credential|private.?key",
    )
    .unwrap()
});
pub(crate) fn sensitive(text: &str) -> bool {
    SECRET.is_match(text)
}

// SDK nodes are [runtime type, scalar or children, optional status, optional size].
// User keys never share a namespace with debugger metadata. Only this boundary
// may turn a guest snapshot into data visible outside the sandbox.
#[derive(Default)]
struct Snapshot {
    info: Vec<Value>,
    path: Vec<Value>,
    budget: usize,
}

impl Snapshot {
    fn read(&mut self, node: &Value, masked: bool) -> Option<Value> {
        let mut status = node[2]
            .as_str()
            .filter(|s| {
                matches!(
                    *s,
                    "partial" | "unassigned" | "undefined" | "numeric" | "unavailable"
                )
            })
            .unwrap_or("value");
        let mut kind = node[0]
            .as_str()
            .unwrap_or("")
            .chars()
            .take(80)
            .collect::<String>();
        let mut size = node[3].as_u64();
        let data = &node[1];
        if masked && status != "unassigned" {
            status = "masked";
            kind.clear();
            size = None;
        }
        // Reserve the parent before descending. A long collection can fill the
        // remaining space without dropping all siblings already inspected.
        let mut info = json!({"path":self.path,"type_name":kind,"status":status,"size":size});
        let bytes = info.to_string().len() + self.path.last()?.to_string().len() + 16;
        self.budget = self.budget.checked_sub(bytes)?;
        let value = if status == "unassigned" {
            Value::Null
        } else if masked {
            json!("•••")
        } else if self.path.len() > MAX_DEPTH && (data.is_array() || data.is_object()) {
            status = "partial";
            Value::Null
        } else if let Some(fields) = data.as_object() {
            let mut out = serde_json::Map::new();
            for (key, child) in fields.iter().take(MAX_ITEMS) {
                if key.len() > 256 {
                    continue;
                }
                self.path.push(json!(key));
                let next = self.read(child, sensitive(key));
                self.path.pop();
                if let Some(v) = next {
                    out.insert(key.clone(), v);
                }
            }
            if out.len() != fields.len() {
                status = "partial";
            }
            Value::Object(out)
        } else if let Some(items) = data.as_array() {
            let mut out = vec![];
            for (i, child) in items.iter().take(MAX_ITEMS).enumerate() {
                self.path.push(json!(i));
                let next = self.read(child, false);
                self.path.pop();
                if let Some(v) = next {
                    out.push(v);
                } else {
                    break;
                }
            }
            if out.len() != items.len() {
                status = "partial";
            }
            Value::Array(out)
        } else if let Some(text) = data.as_str() {
            let preview = text.chars().take(512).collect::<String>();
            if preview.len() < text.len() {
                status = "partial";
            }
            json!(preview)
        } else {
            data.clone()
        };
        if !value.is_object() && !value.is_array() {
            let payload = value.to_string().len();
            if payload > self.budget {
                self.budget += bytes;
                return None;
            }
            self.budget -= payload;
        }
        info["status"] = json!(status);
        self.info.push(info);
        Some(value)
    }

    fn capture(&mut self, point: &Value) -> Result<Value> {
        let fields = point["variables"]
            .as_object()
            .context("missing debug variables")?;
        let mut variables = serde_json::Map::new();
        let mut truncated = fields.len() > MAX_ROOTS;
        // A large state must never displace scalar locals.
        let mut locals = fields.iter().take(MAX_ROOTS).collect::<Vec<_>>();
        locals.sort_by_key(|(name, v)| {
            (
                matches!(name.as_str(), "args" | "state"),
                v[1].is_object() || v[1].is_array(),
            )
        });
        let mut locals = locals.into_iter();
        while let Some((name, node)) = locals.next() {
            if name.len() > 256 {
                truncated = true;
                continue;
            }
            self.path.push(json!(name));
            // A wide collection can spend the entire traversal budget. Leave
            // enough room for subsequent root descriptors and short scalars.
            let held = (locals.len() * 256).min(self.budget.saturating_sub(256));
            self.budget -= held;
            if let Some(value) = self.read(node, sensitive(name)) {
                if node[2] != "unassigned" {
                    variables.insert(name.clone(), value);
                }
            } else {
                truncated = true;
            }
            self.budget += held;
            self.path.pop();
        }
        Ok(json!({"variables":variables,"values":self.info,"truncated":truncated}))
    }
}

// Reserve room for the wire envelope and optional fields filled in by Flows.
const FRAME: usize = 48 * 1024;
const PAGE_LEN: usize = 64;
const PUBLISH: &str = "
    if redis.call('GET', KEYS[1]) ~= 'run' then return 0 end
    redis.call('DEL', KEYS[2])
    redis.call('HSET', KEYS[2], unpack(ARGV, 3))
    redis.call('PEXPIRE', KEYS[2], ARGV[2])
    redis.call('SET', KEYS[1], ARGV[1], 'EX', 600)
    return 1
";

struct RootValue {
    name: String,
    info: Value,
    data: Value,
    preview_bytes: Option<usize>,
}

// Only partition already-masked data. Each cursor opens the direct children
// of one object, never an expression or a second call into guest code.
#[derive(Default)]
struct Pages {
    fields: Vec<String>,
    total: usize,
}

impl Pages {
    fn push(&mut self, key: String, data: String) -> Result<()> {
        self.total += data.len() + key.len();
        ensure!(
            data.len() <= FRAME && self.total <= 384 * 1024,
            "debug page limit"
        );
        self.fields.extend([key, data]);
        Ok(())
    }

    fn children(&mut self, id: &Value, entries: Vec<Value>) -> Result<String> {
        let first = Uuid::new_v4().to_string();
        let mut cursor = first.clone();
        let mut bytes = 0;
        let mut batch = Vec::new();
        for entry in entries {
            let size = entry.to_string().len() + 1;
            if batch.len() == PAGE_LEN || bytes + size > FRAME - 256 {
                let next = Uuid::new_v4().to_string();
                self.push(
                    cursor,
                    json!({"pause_id":id,"values":batch,"next_cursor":next}).to_string(),
                )?;
                cursor = next;
                batch.clear();
                bytes = 0;
            }
            batch.push(entry);
            bytes += size;
        }
        self.push(cursor, json!({"pause_id":id,"values":batch}).to_string())?;
        Ok(first)
    }

    fn build(mut pause: Value) -> Result<Self> {
        let mut pages = Self::default();
        let body = pause.to_string();
        if body.len() <= FRAME {
            pages.push("pause".into(), body)?;
            return Ok(pages);
        }
        // Snapshot::read emits children before their parent. Collect each
        // subtree once, keeping the root names and scalar locals in the pause.
        let mut pending = BTreeMap::<String, Vec<Value>>::new();
        let mut roots = vec![];
        let mut available = FRAME.saturating_sub(pause["stack"].to_string().len() + 512);
        let mut previews = 0;
        let mut info = pause["values"].take();
        for mut entry in info.as_array_mut().unwrap().drain(..) {
            let path = entry["path"].as_array().context("missing path")?;
            let parent = (path.len() > 1)
                .then(|| serde_json::to_string(&path[..path.len() - 1]))
                .transpose()?;
            let raw = path.iter().fold(&pause["variables"], |v, key| {
                if let Some(name) = key.as_str() {
                    &v[name]
                } else {
                    &v[key.as_u64().unwrap() as usize]
                }
            });
            let data = match raw {
                Value::Array(_) => json!([]),
                Value::Object(_) => json!({}),
                _ => raw.clone(),
            };
            if let Some(children) = pending.remove(&entry["path"].to_string()) {
                entry["cursor"] = json!(pages.children(&pause["pause_id"], children)?);
            }
            if let Some(parent) = parent {
                entry["data"] = data;
                pending.entry(parent).or_default().push(entry);
            } else {
                let name = entry["path"][0]
                    .as_str()
                    .context("invalid root")?
                    .to_owned();
                let preview = data.is_string()
                    && matches!(entry["status"].as_str(), Some("value" | "partial"));
                let size = data.to_string().len();
                let bytes = entry.to_string().len()
                    + json!(name).to_string().len()
                    + 8
                    + if preview { 2 } else { size };
                if bytes > available {
                    pause["truncated"] = json!(true);
                    continue;
                }
                available -= bytes;
                previews += usize::from(preview);
                roots.push(RootValue {
                    name,
                    info: entry,
                    data,
                    preview_bytes: preview.then(|| size - 2),
                });
            }
        }
        // Keep names, types, cursors and exact scalars before spending space on
        // long string previews. Never clip a number or a masked value.
        let mut variables = serde_json::Map::new();
        let mut values = Vec::with_capacity(roots.len());
        roots.sort_by_key(|root| root.preview_bytes);
        for mut root in roots {
            if let (Value::String(text), Some(mut bytes)) = (&mut root.data, root.preview_bytes) {
                let limit = available / previews;
                while bytes > limit {
                    text.truncate(text.floor_char_boundary(text.len() / 2));
                    bytes = json!(text).to_string().len() - 2;
                    root.info["status"] = json!("partial");
                }
                available -= bytes;
                previews -= 1;
            }
            if root.info["status"] != "unassigned" {
                variables.insert(root.name, root.data);
            }
            values.push(root.info);
        }
        pause["variables"] = Value::Object(variables);
        pause["values"] = Value::Array(values);
        pages.push("pause".into(), pause.to_string())?;
        Ok(pages)
    }
}

pub struct Debug {
    pub key: String,
    redis: ConnectionManager,
    breaks: BTreeSet<u64>,
    depth: usize,
    call_id: Uuid,
    deadline: std::time::Instant,
}
async fn active(redis: &mut ConnectionManager, key: &str) -> Result<String> {
    let value: Option<String> = redis.get(key).await?;
    value
        .filter(|s| !s.is_empty() && s != "stop")
        .context("Debug session stopped")
}
pub async fn debug_active(gateway: &Gateway, key: &str) -> Result<()> {
    active(&mut gateway.redis.clone(), key).await.map(drop)
}
impl Debug {
    pub fn new(
        ctx: &Value,
        session: Option<&Value>,
        gateway: &Gateway,
        seconds: u16,
    ) -> Result<Option<Self>> {
        let Some(session) = session else {
            return Ok(None);
        };
        let id = Uuid::parse_str(field(session, "session_id")?)?;
        let scope = json!([
            field(ctx, "company_id")?,
            field(ctx, "user_id")?,
            id.to_string()
        ]);
        let breaks: Vec<u64> =
            serde_json::from_value(session.get("breakpoints").cloned().unwrap_or(json!([])))?;
        ensure!(
            breaks.len() <= 128 && breaks.iter().all(|n| (1..=1_000_000).contains(n)),
            "invalid breakpoints"
        );
        Ok(Some(Self {
            key: format!("sandbox:debug:{}", digest(&scope, true)),
            redis: gateway.redis.clone(),
            breaks: breaks.into_iter().collect(),
            depth: 64,
            call_id: Uuid::new_v4(),
            deadline: std::time::Instant::now() + Duration::from_secs(seconds.into()),
        }))
    }
    async fn replace(&mut self, from: &str, to: &str) -> Result<()> {
        let ok:bool=redis::Script::new("if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end redis.call('SET', KEYS[1], ARGV[2], 'EX', 600) return 1")
            .key(&self.key).arg(from).arg(to).invoke_async(&mut self.redis).await?;
        ensure!(ok, "Debug session changed");
        Ok(())
    }
    pub async fn visit(&mut self, point: Value) -> Result<Value> {
        let line = point["line"]
            .as_u64()
            .filter(|v| (1..=1_000_000).contains(v))
            .context("invalid debug line")?;
        let mut stack: Vec<String> = serde_json::from_value(point["stack"].clone())?;
        let depth = stack.len();
        ensure!(
            point["variables"].is_object()
                && (1..=64).contains(&depth)
                && (depth <= self.depth || self.breaks.contains(&line)),
            "invalid debug frame"
        );
        for name in &mut stack {
            *name = name.chars().take(100).collect();
        }
        let mut snapshot = Snapshot {
            budget: 192 * 1024,
            ..Default::default()
        };
        let mut pause = snapshot.capture(&point)?;
        pause["line"] = json!(line);
        pause["stack"] = json!(stack);
        let command = self.suspend("paused", pause).await?;
        self.depth = match command.as_str() {
            "continue" => 0,
            "into" => 64,
            "over" => depth,
            "out" => depth - 1,
            _ => bail!("invalid debug command"),
        };
        self.replace(&command, "run").await?;
        Ok(
            json!({"status":"ok","state":null,"result":{"depth":self.depth,"breakpoints":self.breaks}}),
        )
    }

    // The guest has unwound. Only the verified report survives, never the previous locals.
    pub async fn exception(&mut self, error: &Value) -> Result<()> {
        let until = tokio::time::Instant::from_std(self.deadline);
        let action =
            tokio::time::timeout_at(until, self.suspend("exception", json!({"error":error}))).await;
        // An expired inspection must not replace the original program failure.
        if let Ok(command) = action {
            ensure!(command? == "finish", "invalid exception command");
        }
        Ok(())
    }

    async fn suspend(&mut self, kind: &str, mut pause: Value) -> Result<String> {
        let pause_id = Uuid::new_v4();
        pause["pause_id"] = json!(pause_id.to_string());
        pause["call_id"] = json!(self.call_id.to_string());
        pause["remaining_ms"] = json!(0);
        let token = format!("{kind}:{pause_id}");
        ensure!(
            kind == "paused" || pause.to_string().len() <= FRAME,
            "oversized exception"
        );
        let pages = Pages::build(pause)?;
        let left = self
            .deadline
            .saturating_duration_since(std::time::Instant::now())
            .as_millis()
            .max(1) as u64;
        let ok: bool = redis::Script::new(PUBLISH)
            .key(&self.key)
            .key(format!("{}:pages", self.key))
            .arg(&token)
            .arg(left)
            .arg(&pages.fields)
            .invoke_async(&mut self.redis)
            .await?;
        ensure!(ok, "Debug session changed");
        loop {
            sleep(Duration::from_millis(60)).await;
            let command = active(&mut self.redis, &self.key).await?;
            if command == token {
                continue;
            }
            return Ok(command);
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn masks_nested_secrets() {
        let point = json!({"variables":{"headers":["dict",{"Authorization":["str","hidden"]}],"api_key":["str","hidden"],"n":["int",3],"next":["",null,"unassigned"]}});
        let snapshot = Snapshot {
            budget: 60_000,
            ..Default::default()
        }
        .capture(&point)
        .unwrap();
        assert_eq!(
            snapshot["variables"],
            json!({"headers":{"Authorization":"•••"},"api_key":"•••","n":3})
        );
        assert!(!snapshot.to_string().contains("hidden"));
        assert!(snapshot.to_string().contains("unassigned"));
    }

    #[test]
    fn bounded_pages_never_include_unmasked_data() {
        let items = vec![json!(["str", "x".repeat(240)]); 300];
        let point = json!({"variables":{
            "state":["dict",{"list":["list",items,"value",300],"token":["str","never-transmit"]}],
            "n":["int",0], "later":["",null,"unassigned"]
        }});
        let mut pause = Snapshot {
            budget: 192 * 1024,
            ..Default::default()
        }
        .capture(&point)
        .unwrap();
        pause["pause_id"] = json!(Uuid::new_v4().to_string());
        let pages = Pages::build(pause).unwrap();
        let data = pages
            .fields
            .as_chunks::<2>()
            .0
            .iter()
            .map(|p| {
                assert!(p[1].len() <= FRAME && !p[1].contains("never-transmit"));
                (p[0].as_str(), serde_json::from_str::<Value>(&p[1]).unwrap())
            })
            .collect::<BTreeMap<_, _>>();
        let pause = &data["pause"];
        assert_eq!(pause["variables"], json!({"n":0,"state":{}}));
        let cursor = pause["values"]
            .as_array()
            .unwrap()
            .iter()
            .find_map(|e| e["cursor"].as_str())
            .unwrap();
        let state = &data[cursor]["values"];
        assert_eq!(state[1]["status"], "masked");
        assert_eq!(state[0]["status"], "partial");
        let mut next = state[0]["cursor"].as_str();
        for start in [0, 64, 128, 192] {
            let page = &data[next.unwrap()];
            assert_eq!(page["pause_id"], pause["pause_id"]);
            assert_eq!(page["values"][0]["path"], json!(["state", "list", start]));
            assert_eq!(page["values"].as_array().unwrap().len(), PAGE_LEN);
            next = page["next_cursor"].as_str();
        }
        assert!(next.is_none());
    }

    #[test]
    fn large_unicode_previews_do_not_evict_names_or_change_scalar_types() {
        let mut point = json!({"variables":{
            "api_key":["str","never-transmit"], "last":["int",0], "later":["",null,"unassigned"],
            "amount":["bigint","9007199254740993","numeric"], "state":["dict",{"ok":["bool",false]}]
        }});
        for n in 0..MAX_ROOTS - 5 {
            point["variables"][format!("v{n}")] =
                json!(["str", "🚀\\\"".repeat(128), "value", 256]);
        }
        let mut pause = Snapshot {
            budget: 192 * 1024,
            ..Default::default()
        }
        .capture(&point)
        .unwrap();
        pause["pause_id"] = json!(Uuid::new_v4().to_string());
        let pages = Pages::build(pause).unwrap();
        let body = pages.fields.last().unwrap();
        assert!(body.len() <= FRAME && !body.contains("never-transmit"));
        let frame: Value = serde_json::from_str(body).unwrap();
        let entries = frame["values"].as_array().unwrap();
        assert_eq!(entries.len(), MAX_ROOTS);
        assert!(entries.iter().any(|e| e["status"] == "partial"));
        assert!(entries.iter().any(|e| e["status"] == "unassigned"));
        assert!(
            entries
                .iter()
                .any(|e| e["path"] == json!(["state"]) && e["cursor"].is_string())
        );
        assert_eq!(frame["variables"]["amount"], "9007199254740993");
        assert_eq!(frame["variables"]["last"], 0);
        assert_eq!(frame["truncated"], false);
    }

    #[test]
    fn large_state_leaves_room_for_locals() {
        let mut point =
            json!({"variables":{"state":["list",vec![json!(["str","x".repeat(512)]);64]]}});
        for n in 0..50 {
            point["variables"][format!("v{n}")] = json!(["int", n]);
        }
        let snapshot = Snapshot {
            budget: 12000,
            ..Default::default()
        }
        .capture(&point)
        .unwrap();
        assert!(snapshot.to_string().len() < 12500);
        assert_eq!(snapshot["variables"]["v49"], 49);
        assert!(snapshot.to_string().contains("partial"));
        assert!(
            !snapshot["variables"]["state"]
                .as_array()
                .unwrap()
                .is_empty()
        );
    }
}
