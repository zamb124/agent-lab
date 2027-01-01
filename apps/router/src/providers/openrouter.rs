//! Reuse OpenAI chat, responses, image generation and embeddings. Rerank uses ranked documents.
use super::{media::Upload, openai_compatible::RequestShape};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use serde_json::{Value, json};

/// Bind exactly one free text route. No user-supplied plugins, server tools,
/// search, attachments, model lists or provider routing overrides.
pub(crate) fn guard_free_chat(data: &mut Value) -> Option<()> {
    let id = data["model"].as_str()?;
    if id != "openrouter/free" {
        let (vendor, model) = id.strip_suffix(":free")?.split_once('/')?;
        for segment in [vendor, model] {
            if !segment.starts_with(|c: char| c.is_ascii_alphanumeric())
                || !segment
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
            {
                return None;
            }
        }
    }
    if data.as_object()?.keys().any(|key| {
        !matches!(
            key.as_str(),
            "model"
                | "messages"
                | "stream"
                | "stream_options"
                | "max_tokens"
                | "max_completion_tokens"
                | "temperature"
                | "top_p"
                | "top_k"
                | "frequency_penalty"
                | "presence_penalty"
                | "seed"
                | "stop"
                | "response_format"
                | "reasoning_effort"
                | "reasoning"
                | "parallel_tool_calls"
                | "tools"
                | "tool_choice"
                | "prompt_cache_key"
                | "session_id"
        )
    }) {
        return None;
    }
    for msg in data["messages"].as_array()? {
        if !msg["content"].is_string()
            && !(msg["content"].is_null() && msg["tool_calls"].is_array())
            && !msg["content"]
                .as_array()?
                .iter()
                .all(|part| part["type"] == "text" && part["text"].is_string())
        {
            return None;
        }
    }
    if let Some(tools) = data.get("tools")
        && !tools
            .as_array()?
            .iter()
            .all(|tool| tool["type"] == "function" && tool["function"].is_object())
    {
        return None;
    }
    if let Some(choice) = data.get("tool_choice")
        && !matches!(choice.as_str(), Some("auto" | "none" | "required"))
        && !(choice["type"] == "function" && choice["function"]["name"].is_string())
    {
        return None;
    }
    data["provider"] = json!({
        "allow_fallbacks": false,
        "max_price": {"prompt": 0, "completion": 0, "request": 0, "image": 0}
    });
    Some(())
}

pub fn prepare(method: &RequestShape, data: &mut Value) -> Option<()> {
    match method {
        RequestShape::Chat | RequestShape::Responses | RequestShape::Embeddings(_) => Some(()),
        RequestShape::Images { .. }
            if data.get("mask").is_none() && data.get("input_fidelity").is_none() =>
        {
            Some(())
        }
        RequestShape::Rerank { count } => {
            let fields = data.as_object_mut()?;
            let documents = fields.remove("passages")?;
            fields.insert("documents".into(), documents);
            fields.insert("top_n".into(), json!(count));
            Some(())
        }
        _ => None,
    }
}

/// Only already validated multipart images can become data URLs. Never fetch caller URLs.
pub(crate) fn edit(data: &Value, upload: &Upload) -> Option<Value> {
    let mut body = data.clone();
    let files = body.as_object_mut()?.remove("image")?;
    let expected = files.as_array().map_or(1, Vec::len);
    let references: Vec<_> = upload
        .images()
        .map(|(mime, bytes)| {
            let mut url = format!("data:{mime};base64,");
            STANDARD.encode_string(bytes, &mut url);
            json!({"type":"image_url", "image_url":{"url":url}})
        })
        .collect();
    if references.is_empty() || references.len() != expected {
        return None;
    }
    body["input_references"] = Value::Array(references);
    Some(body)
}

pub fn normalize(method: &RequestShape, reply: &mut Value) -> Option<()> {
    let RequestShape::Rerank { count } = method else {
        return Some(());
    };
    let results = super::ordered(reply.get_mut("results")?, *count)?;
    let scores = results
        .iter_mut()
        .map(|item| item.get_mut("relevance_score").map(Value::take))
        .collect::<Option<Vec<_>>>()?;
    // Only input is metered in rerank. Keep search units distinct from tokens.
    // Do not echo documents or internal provider metadata into the public result.
    let usage = &reply["usage"];
    *reply = json!({"scores":scores,"usage":{
        "prompt_tokens":usage["total_tokens"], "total_tokens":usage["total_tokens"],
        "search_units":usage["search_units"],"cost":usage["cost"]
    }});
    Some(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn automatic_free_rejects_alternate_routes_and_billable_additions() {
        let input = json!({"model":"vendor/m:free","messages":[{"role":"user","content":"test"}]});
        for (key, value) in [
            ("model", json!("vendor/m:online:free")),
            ("model", json!("vendor/m:free:online")),
            ("models", json!(["vendor/paid"])),
            ("plugins", json!([{"id":"web"}])),
            ("provider", json!({"allow_fallbacks":true})),
            ("tools", json!([{"type":"web_search"}])),
            ("tool_choice", json!({"type":"web_search"})),
            ("messages", json!([{"content":[{"type":"file"}]}])),
        ] {
            let mut payload = input.clone();
            payload[key] = value;
            assert!(guard_free_chat(&mut payload).is_none(), "{key}");
        }
        let mut tools = input;
        tools["tools"] = json!([{"type":"function","function":{"name":"read_file"}}]);
        tools["tool_choice"] = json!("auto");
        guard_free_chat(&mut tools).unwrap();
        assert_eq!(
            tools["provider"]["max_price"],
            json!({"prompt":0,"completion":0,"request":0,"image":0})
        );
    }
}
