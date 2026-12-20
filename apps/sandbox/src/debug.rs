use crate::gateway::{Gateway, digest, field};
use anyhow::{Context, Result, bail, ensure};
use redis::{AsyncCommands, aio::ConnectionManager};
use serde_json::{Value, json};
use std::{collections::BTreeSet, sync::LazyLock, time::Duration};
use tokio::time::sleep;
use uuid::Uuid;

static SECRET: LazyLock<regex::Regex> = LazyLock::new(|| {
    regex::Regex::new(
        "(?i)password|passwd|secret|token|authorization|api.?key|cookie|credential|private.?key",
    )
    .unwrap()
});
fn preview(value: &Value, level: u8) -> Value {
    match value {
        Value::String(s) => json!(s.chars().take(256).collect::<String>()),
        Value::Array(_) | Value::Object(_) if level >= 3 => json!("…"),
        Value::Array(a) => Value::Array(a.iter().take(8).map(|v| preview(v, level + 1)).collect()),
        Value::Object(m) => Value::Object(
            m.iter()
                .take(12)
                .map(|(k, v)| {
                    (
                        k.chars().take(100).collect(),
                        if SECRET.is_match(k) {
                            json!("•••")
                        } else {
                            preview(v, level + 1)
                        },
                    )
                })
                .collect(),
        ),
        _ => value.clone(),
    }
}
pub struct Debug {
    pub key: String,
    redis: ConnectionManager,
    breaks: BTreeSet<u64>,
    depth: usize,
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
    pub fn new(ctx: &Value, session: Option<&Value>, gateway: &Gateway) -> Result<Option<Self>> {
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
        let body=json!({"pause_id":Uuid::new_v4().to_string(),"line":line,"stack":stack,"variables":preview(&point["variables"],0)}).to_string();
        ensure!(body.len() <= 65536, "debug frame exceeds 64 KiB");
        self.replace("run", &body).await?;
        loop {
            sleep(Duration::from_millis(60)).await;
            let command = active(&mut self.redis, &self.key).await?;
            if command == body {
                continue;
            }
            self.depth = match command.as_str() {
                "continue" => 0,
                "into" => 64,
                "over" => depth,
                "out" => depth - 1,
                _ => bail!("invalid debug command"),
            };
            self.replace(&command, "run").await?;
            return Ok(
                json!({"status":"ok","state":null,"result":{"depth":self.depth,"breakpoints":self.breaks}}),
            );
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn masks_nested_secrets() {
        assert_eq!(
            preview(
                &json!({"headers":{"Authorization":"123"},"api_key":"hidden","n":3}),
                0
            ),
            json!({"headers":{"Authorization":"•••"},"api_key":"•••","n":3})
        );
    }
}
