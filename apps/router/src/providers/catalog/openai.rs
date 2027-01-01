//! OpenAI /v1/models is an access list, not a declaration of model capabilities.
//! Use only IDs present in that list. Never infer support from a prefix or accept
//! a server-supplied route, tariff, tool flag or arbitrary dated alias.
//! Sources: https://developers.openai.com/api/docs/models/all (per-model cards)
//! and https://developers.openai.com/api/reference/resources/models/methods/list
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::HashSet;

#[derive(Default)]
pub(crate) struct Pages {
    rows: Vec<Value>,
    cursors: HashSet<String>,
}

#[derive(Deserialize)]
struct List {
    object: String,
    data: Vec<Model>,
    error: Option<serde::de::IgnoredAny>,
    #[serde(default, deserialize_with = "page_flag")]
    has_more: Option<bool>,
    first_id: Option<String>,
    last_id: Option<String>,
}

// Single, unpaginated catalogs may omit the field. Null is not a valid flag.
fn page_flag<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Option<bool>, D::Error> {
    bool::deserialize(input).map(Some)
}

#[derive(Deserialize)]
struct Model {
    id: String,
    object: Option<String>,
    created: Option<u64>,
}

impl Pages {
    pub(super) fn push(&mut self, body: &[u8]) -> Option<super::Page> {
        let page: List = serde_json::from_slice(body).ok()?;
        let continuing = !self.cursors.is_empty();
        let paginated = continuing || page.first_id.is_some() || page.last_id.is_some();
        // Bound both amplification and tiny-page loops, including cursor cycles.
        if page.object != "list"
            || page.error.is_some()
            || (paginated && page.has_more.is_none())
            || page.data.len() > 10_000
            || self.rows.len() + page.data.len() > 25_000
            || page
                .first_id
                .as_ref()
                .is_some_and(|id| page.data.first().map(|m| &m.id) != Some(id))
            || page
                .last_id
                .as_ref()
                .is_some_and(|id| page.data.last().map(|m| &m.id) != Some(id))
            || (continuing && page.data.is_empty())
        {
            return None;
        }
        for model in page.data {
            if model.object.is_some_and(|kind| kind != "model") || !super::valid_id(&model.id) {
                return None;
            }
            let mut row = profile(&model.id);
            row["id"] = Value::String(model.id);
            if let Some(created) = model.created {
                row["created"] = created.into();
            }
            self.rows.push(row);
        }
        if page.has_more == Some(true) {
            let after = page.last_id?;
            if self.cursors.len() >= 31 || !self.cursors.insert(after.clone()) {
                return None;
            }
            return Some(super::Page::After(after));
        }
        super::finish(std::mem::take(&mut self.rows), true)
    }
}

fn operation(methods: &[&str], inputs: &[&str], outputs: &[&str]) -> Value {
    json!({"endpoints": methods, "architecture": {"input_modalities":inputs, "output_modalities":outputs}})
}

const CHAT: &[&str] = &["chat/completions", "responses"];
const RESPONSES: &[&str] = &["responses"];
const VISION: &[&str] = &["text", "image"];
const TEXT: &[&str] = &["text"];
const TOOLS: &[&str] = &["tools", "json_schema"];

fn language(
    methods: &[&str],
    inputs: &[&str],
    window: u32,
    output: u32,
    parameters: &[&str],
) -> Value {
    let mut row = operation(methods, inputs, TEXT);
    row["context_length"] = window.into();
    row["max_output_tokens"] = output.into();
    row["supported_parameters"] = json!(parameters);
    row
}

fn profile(id: &str) -> Value {
    match id {
        "gpt-4o"
        | "gpt-4o-2024-08-06"
        | "gpt-4o-2024-11-20"
        | "gpt-4o-mini"
        | "gpt-4o-mini-2024-07-18"
        | "gpt-5-chat-latest"
        | "gpt-5.1-chat-latest"
        | "gpt-5.2-chat-latest"
        | "gpt-5.3-chat-latest" => language(CHAT, VISION, 128_000, 16_384, TOOLS),
        "gpt-4.1"
        | "gpt-4.1-2025-04-14"
        | "gpt-4.1-mini"
        | "gpt-4.1-mini-2025-04-14"
        | "gpt-4.1-nano"
        | "gpt-4.1-nano-2025-04-14" => language(CHAT, VISION, 1_047_576, 32_768, TOOLS),
        "gpt-5"
        | "gpt-5-2025-08-07"
        | "gpt-5-mini"
        | "gpt-5-mini-2025-08-07"
        | "gpt-5-nano"
        | "gpt-5-nano-2025-08-07"
        | "gpt-5.1"
        | "gpt-5.1-2025-11-13"
        | "gpt-5.2"
        | "gpt-5.2-2025-12-11"
        | "gpt-5.4-mini"
        | "gpt-5.4-mini-2026-03-17"
        | "gpt-5.4-nano"
        | "gpt-5.4-nano-2026-03-17"
        | "chat-latest" => language(CHAT, VISION, 400_000, 128_000, TOOLS),
        "gpt-5.4" | "gpt-5.4-2026-03-05" | "gpt-5.5" | "gpt-5.5-2026-04-23" | "gpt-5.6-luna"
        | "gpt-5.6-sol" | "gpt-5.6-terra" | "gpt-6-astra" | "gpt-6-luna" | "gpt-6-sol"
        | "gpt-6.1-sol" | "gpt-6.1-terra" | "gpt-6.2-astra" | "gpt-6.2-sol" | "gpt-6.3-astra" => {
            language(CHAT, VISION, 1_050_000, 128_000, TOOLS)
        }
        "o1" | "o1-2024-12-17" | "o3" | "o3-2025-04-16" | "o4-mini" | "o4-mini-2025-04-16" => {
            language(CHAT, VISION, 200_000, 100_000, TOOLS)
        }
        "o3-mini" | "o3-mini-2025-01-31" => language(CHAT, TEXT, 200_000, 100_000, TOOLS),
        "gpt-4-turbo" | "gpt-4-turbo-2024-04-09" => {
            language(CHAT, VISION, 128_000, 4_096, &["tools"])
        }
        "gpt-4" | "gpt-4-0613" => language(CHAT, TEXT, 8_192, 8_192, &[]),
        "gpt-3.5-turbo" | "gpt-3.5-turbo-0125" | "gpt-3.5-turbo-1106" => {
            language(CHAT, TEXT, 16_385, 4_096, &[])
        }
        "gpt-4o-search-preview"
        | "gpt-4o-search-preview-2025-03-11"
        | "gpt-4o-mini-search-preview"
        | "gpt-4o-mini-search-preview-2025-03-11" => language(
            &["chat/completions"],
            TEXT,
            128_000,
            16_384,
            &["json_schema"],
        ),
        "gpt-5.2-pro" | "gpt-5.2-pro-2025-12-11" => {
            language(RESPONSES, VISION, 400_000, 128_000, &["tools"])
        }
        "gpt-5.4-pro" | "gpt-5.4-pro-2026-03-05" => {
            language(RESPONSES, VISION, 1_050_000, 128_000, &["tools"])
        }
        "gpt-5.5-pro" | "gpt-5.5-pro-2026-04-23" => {
            language(RESPONSES, VISION, 1_050_000, 128_000, TOOLS)
        }
        "gpt-5-pro" | "gpt-5-pro-2025-10-06" => {
            language(RESPONSES, VISION, 400_000, 272_000, TOOLS)
        }
        "gpt-5-codex" | "gpt-5.1-codex" | "gpt-5.1-codex-mini" | "gpt-5.1-codex-max"
        | "gpt-5.2-codex" | "gpt-5.3-codex" => language(RESPONSES, VISION, 400_000, 128_000, TOOLS),
        "o1-pro" | "o1-pro-2025-03-19" | "o3-pro" | "o3-pro-2025-06-10" => {
            language(RESPONSES, VISION, 200_000, 100_000, TOOLS)
        }
        "text-embedding-3-small" | "text-embedding-3-large" | "text-embedding-ada-002" => {
            let mut row = operation(&["embeddings"], TEXT, &["embedding"]);
            row["supports_mrl"] = json!(id != "text-embedding-ada-002");
            row["native_dimension"] = json!(if id == "text-embedding-3-large" {
                3072
            } else {
                1536
            });
            row
        }
        "gpt-4o-mini-tts"
        | "gpt-4o-mini-tts-2025-03-20"
        | "gpt-4o-mini-tts-2025-12-15"
        | "tts-1"
        | "tts-1-hd" => operation(&["audio/speech"], TEXT, &["audio"]),
        "gpt-4o-transcribe"
        | "gpt-4o-transcribe-diarize"
        | "gpt-4o-mini-transcribe"
        | "gpt-4o-mini-transcribe-2025-03-20"
        | "gpt-4o-mini-transcribe-2025-12-15"
        | "gpt-transcribe"
        | "whisper-1" => operation(&["audio/transcriptions"], &["audio"], TEXT),
        "gpt-image-1"
        | "gpt-image-1-mini"
        | "gpt-image-1.5"
        | "gpt-image-1.5-2025-12-16"
        | "chatgpt-image-latest"
        | "gpt-image-2"
        | "gpt-image-2-2026-04-21"
        | "gpt-image-2.5-flare"
        | "gpt-image-2.5-flare-2026-09-08"
        | "gpt-image-2.5-sunburst"
        | "gpt-image-2.5-sunburst-2026-09-08"
        | "gpt-image-2.6-flare"
        | "gpt-image-2.6-sunburst" => {
            operation(&["images/generations", "images/edits"], VISION, &["image"])
        }
        _ => operation(&[], &[], &[]),
    }
}
