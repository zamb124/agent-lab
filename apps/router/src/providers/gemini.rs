//! Gemini Developer API. Model is a path segment, signatures stay attached to their parts.
use crate::{sse::Frame, usage::Usage};
use axum::body::Bytes;
use serde_json::{Value, json};

pub fn valid_model(model: &str) -> bool {
    !model.is_empty()
        && !matches!(model, "." | "..")
        && model
            .bytes()
            .all(|v| v.is_ascii_alphanumeric() || matches!(v, b'-' | b'_' | b'.'))
}

pub fn parse_method<'a>(
    segment: &'a str,
    query: Option<&str>,
    body: &mut Value,
) -> Option<&'a str> {
    let (model, method) = segment.rsplit_once(':')?;
    let stream = match (method, query) {
        ("generateContent", None) => false,
        ("streamGenerateContent", Some("alt=sse")) => true,
        _ => return None,
    };
    let fields = body.as_object_mut()?;
    if !valid_model(model)
        || [
            "model",
            "stream",
            "max_tokens",
            "max_output_tokens",
            "max_completion_tokens",
            "stream_options",
            "cachedContent",
            "cached_content",
            "generation_config",
        ]
        .iter()
        .any(|field| fields.contains_key(*field))
    {
        return None;
    }
    fields.insert("model".into(), json!(model));
    fields.insert("stream".into(), json!(stream));
    Some(method)
}

pub fn usage(raw: &Value) -> Option<Usage> {
    let input = raw["promptTokenCount"].as_u64()?;
    let output = raw["candidatesTokenCount"].as_u64()?;
    let reasoning = if raw["thoughtsTokenCount"].is_null() {
        0
    } else {
        raw["thoughtsTokenCount"].as_u64()?
    };
    // Tool prompts have separate pricing. Never fold them into a customer input rate.
    if !raw["toolUsePromptTokenCount"].is_null() && raw["toolUsePromptTokenCount"] != 0 {
        return None;
    }
    Usage::parse(&json!({
        "prompt_tokens":input,"completion_tokens":output.checked_add(reasoning)?,
        "total_tokens":raw["totalTokenCount"].as_u64()?,
        "prompt_tokens_details":{"cached_tokens":raw["cachedContentTokenCount"]},
        "completion_tokens_details":{"reasoning_tokens":raw["thoughtsTokenCount"]}
    }))
}

pub fn terminal(frame: &Value) -> Option<bool> {
    if frame["promptFeedback"]["blockReason"].is_string() {
        return Some(true);
    }
    let candidates = frame["candidates"].as_array()?;
    if candidates.len() != 1 {
        return None;
    }
    let item = &candidates[0];
    if !item.is_object() || item.get("index").is_some_and(|v| v != 0) {
        return None;
    }
    if let Some(reason) = item["finishReason"].as_str() {
        return (!reason.is_empty() && reason != "FINISH_REASON_UNSPECIFIED").then_some(true);
    }
    item["content"]["parts"]
        .as_array()
        .filter(|parts| !parts.is_empty())
        .map(|_| false)
}

/// Signed image jobs carry one text prompt and zero or more inline files.
/// Report only the count to control so that edit permissions cannot be inferred from chat.
pub(super) fn image_inputs(data: &Value) -> Option<usize> {
    let contents = data["contents"].as_array()?;
    if contents.len() != 1
        || contents[0]["role"] != "user"
        || data["generationConfig"]["responseModalities"] != json!(["TEXT", "IMAGE"])
    {
        return None;
    }
    let (prompt, references) = contents[0]["parts"].as_array()?.split_first()?;
    if prompt.as_object()?.len() != 1 || prompt["text"].as_str()?.trim().is_empty() {
        return None;
    }
    for part in references {
        let file = &part["inlineData"];
        if part.as_object()?.len() != 1
            || file.as_object()?.len() != 2
            || !matches!(
                file["mimeType"].as_str()?,
                "image/png" | "image/jpeg" | "image/webp"
            )
            || file["data"].as_str()?.is_empty()
        {
            return None;
        }
    }
    Some(references.len())
}

pub fn limit(data: &Value) -> Option<Option<u64>> {
    let config = &data["generationConfig"];
    if data["contents"].as_array()?.is_empty()
        || !(config.is_null() || config.is_object())
        || config.get("candidateCount").is_some_and(|n| n != 1)
        || config.get("candidate_count").is_some()
        || config.get("max_output_tokens").is_some()
    {
        return None;
    }
    match config.get("maxOutputTokens") {
        None => Some(None),
        Some(v) => Some(Some(v.as_u64().filter(|n| *n > 0)?)),
    }
}

pub fn upstream(path: &str, model: &str, data: &mut Value) -> Option<String> {
    if !valid_model(model) {
        return None;
    }
    let fields = data.as_object_mut()?;
    fields.remove("stream");
    fields.remove("model");
    let suffix = if path == "streamGenerateContent" {
        "?alt=sse"
    } else {
        ""
    };
    Some(format!("models/{model}:{path}{suffix}"))
}
pub fn finish(reply: &mut Value, alias: &str) -> Option<bool> {
    if !terminal(reply)? {
        return None;
    }
    reply["modelVersion"] = json!(alias);
    Some(true)
}

#[derive(Default)]
pub struct Stream {
    id: Option<String>,
}

impl Stream {
    pub fn accept(
        &mut self,
        mut frame: Value,
        alias: &str,
        usage: &mut Option<Usage>,
    ) -> Option<Frame> {
        if let Some(current) = frame.get("responseId") {
            super::observe_id(&mut self.id, current)?;
        }
        let terminal = terminal(&frame)?;
        frame["modelVersion"] = json!(alias);
        let bytes = Bytes::from(format!("data: {frame}\n\n"));
        if terminal {
            *usage = self::usage(&frame["usageMetadata"]);
            return Some(Frame::Terminal(bytes, true));
        }
        Some(Frame::Delta(bytes))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signed_image_jobs_distinguish_generation_and_edits() {
        let mut data = json!({"contents":[{"role":"user","parts":[{"text":"draw"}]}],
            "generationConfig":{"responseModalities":["TEXT","IMAGE"]}});
        assert_eq!(image_inputs(&data), Some(0));
        data["contents"][0]["parts"]
            .as_array_mut()
            .unwrap()
            .push(json!({"inlineData":{"mimeType":"image/png","data":"aQ=="}}));
        assert_eq!(image_inputs(&data), Some(1));
        data["contents"][0]["parts"][1] = json!({"fileData":{"fileUri":"external"}});
        assert_eq!(image_inputs(&data), None);
    }

    #[test]
    fn cache_is_part_of_input_and_thoughts_are_additional_output() {
        let raw = json!({
            "promptTokenCount": 11, "cachedContentTokenCount": 10,
            "candidatesTokenCount": 3, "thoughtsTokenCount": 7, "totalTokenCount": 21
        });
        let counts = usage(&raw).unwrap();
        assert_eq!(counts.prompt_tokens, 11);
        assert_eq!(counts.completion_tokens, Some(10));
        assert_eq!(
            counts.prompt_tokens_details.unwrap().cached_tokens,
            Some(10)
        );
        assert_eq!(
            counts.completion_tokens_details.unwrap().reasoning_tokens,
            Some(7)
        );
        for (field, value) in [
            ("cachedContentTokenCount", 12),
            ("totalTokenCount", 14),
            ("toolUsePromptTokenCount", 1),
            ("thoughtsTokenCount", u64::MAX),
        ] {
            let mut invalid = raw.clone();
            invalid[field] = json!(value);
            assert!(usage(&invalid).is_none(), "{field}");
        }
    }
}
