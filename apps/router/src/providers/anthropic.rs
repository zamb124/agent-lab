//! Native Claude Messages. Cache counts are additive, output deltas are cumulative.
use crate::{sse::Frame, usage::Usage};
use axum::body::Bytes;
use serde_json::{Value, json};

fn optional_count(value: &Value) -> Option<u64> {
    if value.is_null() {
        Some(0)
    } else {
        value.as_u64()
    }
}

pub fn usage(raw: &Value) -> Option<Usage> {
    let new = raw["input_tokens"].as_u64()?;
    let read = optional_count(&raw["cache_read_input_tokens"])?;
    let write = optional_count(&raw["cache_creation_input_tokens"])?;
    let input = new.checked_add(read)?.checked_add(write)?;
    let output = raw["output_tokens"].as_u64()?;
    let breakdown = &raw["cache_creation"];
    if !breakdown.is_null()
        && (!breakdown.is_object()
            || (write > 0
                && breakdown["ephemeral_5m_input_tokens"].is_null()
                && breakdown["ephemeral_1h_input_tokens"].is_null()))
    {
        return None;
    }
    Usage::parse(&json!({
        "prompt_tokens":input, "completion_tokens":output,
        "total_tokens":input.checked_add(output)?,
        "prompt_tokens_details":{
            "cached_tokens":raw["cache_read_input_tokens"],
            "cache_write_tokens":raw["cache_creation_input_tokens"],
            "cache_write_5m_tokens":breakdown["ephemeral_5m_input_tokens"],
            "cache_write_1h_tokens":breakdown["ephemeral_1h_input_tokens"]
        }
    }))
}

#[derive(Default)]
pub struct Messages {
    counts: Option<Value>,
    next_index: u64,
    block: Option<String>,
    stop: Option<String>,
    final_usage: bool,
}

impl Messages {
    pub fn accept(
        &mut self,
        name: Option<&str>,
        mut frame: Value,
        alias: &str,
        receipt: &mut Option<Usage>,
    ) -> Option<Frame> {
        let kind = frame["type"].as_str()?.to_owned();
        if name != Some(kind.as_str()) {
            return None;
        }
        let index = frame["index"].as_u64();
        let active = self.counts.is_some() && self.stop.is_none();
        match kind.as_str() {
            "ping" => {}
            "message_start" if self.counts.is_none() => {
                let message = frame.get_mut("message")?;
                if message["type"] != "message"
                    || !message["id"].is_string()
                    || !message["content"].as_array()?.is_empty()
                {
                    return None;
                }
                message["model"] = json!(alias);
                self.counts = Some(message["usage"].clone());
            }
            "content_block_start"
                if active && index? == self.next_index && self.block.is_none() =>
            {
                self.block = Some(frame["content_block"]["type"].as_str()?.to_owned());
            }
            "content_block_delta" if active && index? == self.next_index => {
                let block = self.block.as_deref()?;
                let delta = frame["delta"]["type"].as_str()?;
                if !matches!(
                    (block, delta),
                    ("thinking", "thinking_delta" | "signature_delta")
                        | ("text", "text_delta" | "citations_delta")
                        | ("tool_use" | "server_tool_use", "input_json_delta")
                ) {
                    return None;
                }
            }
            "content_block_stop" if active && index? == self.next_index => {
                self.block.take()?;
                self.next_index = self.next_index.checked_add(1)?;
            }
            "message_delta" if active && self.block.is_none() => {
                let counts = self.counts.as_mut()?.as_object_mut()?;
                if let Some(update) = frame["usage"].as_object() {
                    for key in [
                        "input_tokens",
                        "output_tokens",
                        "cache_read_input_tokens",
                        "cache_creation_input_tokens",
                        "cache_creation",
                    ] {
                        if let Some(v) = update.get(key) {
                            if key == "output_tokens" {
                                if counts
                                    .get(key)
                                    .and_then(Value::as_u64)
                                    .is_some_and(|n| v.as_u64().is_none_or(|m| m < n))
                                {
                                    return None;
                                }
                                self.final_usage = true;
                            }
                            counts.insert(key.to_owned(), v.clone());
                        }
                    }
                }
                self.stop = frame["delta"]["stop_reason"].as_str().map(str::to_owned);
            }
            "message_stop" if self.stop.is_some() && self.block.is_none() => {
                if self.final_usage {
                    *receipt = usage(self.counts.as_ref()?);
                }
                return Some(Frame::Terminal(
                    Bytes::from(format!("event: message_stop\ndata: {frame}\n\n")),
                    true,
                ));
            }
            _ => return None,
        }
        Some(Frame::Delta(Bytes::from(format!(
            "event: {kind}\ndata: {frame}\n\n"
        ))))
    }
}

pub fn version(headers: &axum::http::HeaderMap) -> Option<&'static str> {
    if headers.get_all("anthropic-version").iter().count() != 1
        || headers.contains_key("anthropic-beta")
    {
        return None;
    }
    match headers.get("anthropic-version")?.to_str().ok()? {
        "2023-06-01" => Some("2023-06-01"),
        "2026-10-21" => Some("2026-10-21"),
        _ => None,
    }
}

pub fn limit(data: &Value) -> Option<u64> {
    if data["messages"].as_array()?.is_empty()
        || [
            "max_completion_tokens",
            "max_output_tokens",
            "stream_options",
        ]
        .iter()
        .any(|k| data.get(*k).is_some())
    {
        return None;
    }
    data["max_tokens"].as_u64().filter(|n| *n > 0)
}

pub fn finish(reply: &mut Value, alias: &str) -> Option<bool> {
    if reply["type"] != "message"
        || reply["role"] != "assistant"
        || !reply["content"].is_array()
        || !reply["id"].as_str().is_some_and(|id| !id.is_empty())
        || !reply["stop_reason"].is_string()
    {
        return None;
    }
    reply["model"] = json!(alias);
    Some(true)
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cache_buckets_are_additive_and_bounded() {
        let mut raw = json!({"input_tokens":1,"output_tokens":5,"cache_creation_input_tokens":10,
            "cache_read_input_tokens":20, "cache_creation":{"ephemeral_1h_input_tokens":8,"ephemeral_5m_input_tokens":2}});
        assert_eq!(usage(&raw).unwrap().total_tokens, Some(36));
        raw["cache_creation_input_tokens"] = json!(11);
        assert!(usage(&raw).is_none());
        raw["input_tokens"] = json!(u64::MAX);
        assert!(usage(&raw).is_none());
    }
}
