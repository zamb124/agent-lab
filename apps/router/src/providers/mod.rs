//! Admission chooses the provider adapter. The public method determines the wire protocol.
//! Never infer a credential type from a URL, model name or display label.
mod anthropic;
mod balance;
pub(crate) mod catalog;
mod gemini;
pub use openai_compatible::media;
pub(crate) use openai_compatible::{ChatProfile, cache};
mod openai_compatible;
pub(crate) mod openrouter;

use crate::{
    sse::{Event, Frame},
    usage::Usage,
};
use axum::http::{HeaderMap, header};
use openai_compatible::RequestShape;
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Clone, Copy, Default, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Adapter {
    #[default]
    OpenaiCompatible,
    Caila,
    Openrouter,
    Requesty,
    Anthropic,
    Gemini,
}

impl Adapter {
    pub fn requires_usd(self) -> bool {
        matches!(self, Self::Openrouter)
    }
}

#[derive(Deserialize)]
#[serde(tag = "kind", content = "value", rename_all = "snake_case")]
pub enum Credential {
    Authorization(String),
    Anthropic(String),
    Google(String),
}

pub fn json_method<'a>(uri: &'a axum::http::Uri, data: &mut Value) -> Option<&'a str> {
    if let Some(segment) = uri.path().strip_prefix("/v1beta/models/") {
        return gemini::parse_method(segment, uri.query(), data);
    }
    uri.path().strip_prefix("/v1/")
}

pub enum Operation {
    Compatible(RequestShape),
    Claude(&'static str),
    Gemini,
}

impl Operation {
    pub fn parse(
        path: &str,
        headers: &HeaderMap,
        data: &mut Value,
        streaming: bool,
    ) -> Option<(Self, Option<u64>)> {
        cache::validate(path, data)?;
        match path {
            "messages" => Some((
                Self::Claude(anthropic::version(headers)?),
                Some(anthropic::limit(data)?),
            )),
            "generateContent" | "streamGenerateContent" => {
                Some((Self::Gemini, gemini::limit(data)?))
            }
            _ => {
                let op = RequestShape::parse(path, data, streaming)?;
                let max = op.prepare(data, streaming)?;
                Some((Self::Compatible(op), max))
            }
        }
    }

    pub fn version(&self) -> Option<&'static str> {
        match self {
            Self::Compatible(_) => None,
            Self::Claude(version) => Some(version),
            Self::Gemini => Some("v1beta"),
        }
    }

    pub fn normalize_caller(&self, headers: &mut HeaderMap) -> Option<()> {
        let expected = match self {
            Self::Compatible(_) => None,
            Self::Claude(_) => Some("x-api-key"),
            Self::Gemini => Some("x-goog-api-key"),
        };
        for name in ["x-api-key", "x-goog-api-key"] {
            if let Some(key) = headers.get(name) {
                if expected != Some(name)
                    || headers.contains_key(header::AUTHORIZATION)
                    || headers.get_all(name).iter().count() != 1
                {
                    return None;
                }
                let mut value =
                    header::HeaderValue::from_str(&format!("Bearer {}", key.to_str().ok()?))
                        .ok()?;
                value.set_sensitive(true);
                headers.insert(header::AUTHORIZATION, value);
                headers.remove(name);
            }
        }
        Some(())
    }

    pub fn bind(
        &self,
        adapter: Adapter,
        credential: &Credential,
        path: &str,
        model: &str,
        data: &mut Value,
    ) -> Option<(HeaderMap, String)> {
        let (name, secret) = match (self, adapter, credential) {
            (
                Self::Compatible(_),
                Adapter::OpenaiCompatible | Adapter::Caila,
                Credential::Authorization(value),
            )
            | (
                Self::Compatible(RequestShape::Chat),
                Adapter::Requesty,
                Credential::Authorization(value),
            ) => ("authorization", value),
            (Self::Compatible(method), Adapter::Openrouter, Credential::Authorization(value)) => {
                openrouter::prepare(method, data)?;
                ("authorization", value)
            }
            (Self::Claude(_), Adapter::Anthropic, Credential::Anthropic(value)) => {
                ("x-api-key", value)
            }
            (Self::Gemini, Adapter::Gemini, Credential::Google(value)) => ("x-goog-api-key", value),
            _ => return None,
        };
        if secret.trim().is_empty() {
            return None;
        }
        let mut value = header::HeaderValue::from_str(secret).ok()?;
        value.set_sensitive(true);
        let mut headers = HeaderMap::new();
        headers.insert(name, value);
        if let Self::Claude(version) = self {
            headers.insert(
                "anthropic-version",
                header::HeaderValue::from_static(version),
            );
        }

        let upstream = if matches!(self, Self::Gemini) {
            gemini::upstream(path, model, data)?
        } else {
            data["model"] = json!(model);
            if matches!(adapter, Adapter::Openrouter) && path == "images/edits" {
                "images/generations".to_owned()
            } else {
                path.to_owned()
            }
        };
        Some((headers, upstream))
    }

    pub fn pricing_dimensions(&self, data: &Value, signed: bool) -> Option<Value> {
        if signed && matches!(self, Self::Gemini) {
            return Some(json!({"candidates":1,"input_images":gemini::image_inputs(data)?}));
        }
        Some(match self {
            Self::Compatible(method) => method.pricing_dimensions(data),
            Self::Claude(_) => json!({}),
            Self::Gemini => json!({"candidates":1}),
        })
    }

    pub fn needs_output_tokens(&self) -> bool {
        match self {
            Self::Compatible(method) => matches!(
                method,
                RequestShape::Chat | RequestShape::Responses | RequestShape::Images { .. }
            ),
            Self::Claude(_) | Self::Gemini => true,
        }
    }

    pub fn image_cost(&self, adapter: Adapter, reply: &Value) -> Option<serde_json::Number> {
        if !matches!(
            (self, adapter),
            (
                Self::Compatible(RequestShape::Images { .. }),
                Adapter::Openrouter
            )
        ) {
            return None;
        }
        // Cost-only receipts are valid for per-image pricing. A malformed token
        // report must never be silently reinterpreted as a different tariff.
        let usage = reply["usage"].as_object()?;
        if usage.len() != 1 {
            return None;
        }
        usage
            .get("cost")?
            .as_number()
            .filter(|n| crate::usage::provider_cost(n))
            .cloned()
    }

    pub fn is_audio(&self) -> bool {
        matches!(self, Self::Compatible(RequestShape::Speech { .. }))
    }

    pub fn finish(
        &self,
        adapter: Adapter,
        reply: &mut Value,
        alias: &str,
        usage: &mut Option<Usage>,
    ) -> Option<bool> {
        match self {
            Self::Compatible(method) => {
                if matches!(adapter, Adapter::Openrouter) {
                    openrouter::normalize(method, reply)?;
                }
                *usage = Usage::parse(&reply["usage"]);
                method.finish(reply, alias, adapter)
            }
            Self::Claude(_) => {
                *usage = anthropic::usage(&reply["usage"]);
                anthropic::finish(reply, alias)
            }
            Self::Gemini => {
                *usage = gemini::usage(&reply["usageMetadata"]);
                gemini::finish(reply, alias)
            }
        }
    }

    pub fn sequence(&self, adapter: Adapter) -> Sequence {
        match self {
            Self::Compatible(method) => Sequence::Compatible(method.stream(adapter)),
            Self::Claude(_) => Sequence::Messages(anthropic::Messages::default()),
            Self::Gemini => Sequence::Gemini(gemini::Stream::default()),
        }
    }
}

/// Some providers omit the ID on intermediate deltas. A supplied ID must be stable.
fn observe_id(id: &mut Option<String>, value: &Value) -> Option<()> {
    let current = value.as_str().filter(|v| !v.trim().is_empty())?;
    match id {
        Some(previous) if previous != current => return None,
        None => *id = Some(current.to_owned()),
        _ => {}
    }
    Some(())
}

pub enum Sequence {
    Compatible(openai_compatible::Stream),
    Messages(anthropic::Messages),
    Gemini(gemini::Stream),
}

impl Sequence {
    pub fn accept(
        &mut self,
        event: Event,
        alias: &str,
        usage: &mut Option<Usage>,
    ) -> Option<Frame> {
        match self {
            Self::Compatible(stream) => stream.accept(event, alias, usage),
            Self::Messages(stream) => {
                stream.accept(event.name.as_deref(), event.json()?, alias, usage)
            }
            Self::Gemini(stream) => stream.accept(event.json()?, alias, usage),
        }
    }
}

// Both embeddings and ranked documents must be a permutation of the original inputs.
// Every swap places one item at its final position. A repeated index cannot make progress.
fn ordered(items: &mut Value, count: usize) -> Option<&mut [Value]> {
    let items = items.as_array_mut()?;
    if items.len() != count {
        return None;
    }
    for index in 0..count {
        loop {
            let target = usize::try_from(items[index]["index"].as_u64()?).ok()?;
            if target == index {
                break;
            }
            if items.get(target)?["index"].as_u64()? == target as u64 {
                return None;
            }
            items.swap(index, target);
        }
    }
    Some(items)
}
