//! Public request methods. Admission receives counts and price dimensions, never raw prompts.
pub(crate) mod cache;
mod embeddings;
pub mod media;
mod profiles;
pub(crate) use profiles::ChatProfile;
mod stream;
use super::Adapter;
use base64::{Engine as _, engine::general_purpose::STANDARD};
use embeddings::Batch;
use serde_json::{Value, json};
pub use stream::Stream;

pub enum RequestShape {
    Chat,
    Responses,
    Speech {
        characters: usize,
    },
    Transcription {
        bytes: u64,
    },
    Embeddings(Batch),
    Images {
        count: u64,
        inputs: usize,
        bytes: Option<u64>,
    },
    Rerank {
        count: usize,
    },
}

fn nonblank(value: &Value) -> bool {
    value.as_str().is_some_and(|s| !s.trim().is_empty())
}

impl RequestShape {
    pub fn parse(path: &str, data: &Value, streaming: bool) -> Option<Self> {
        if !matches!(path, "chat/completions" | "responses")
            && (streaming || data.get("stream_options").is_some())
        {
            return None;
        }
        match path {
            "chat/completions"
                if !data["messages"].as_array()?.is_empty()
                    && data.get("n").is_none_or(|n| n == 1) =>
            {
                Some(Self::Chat)
            }
            "responses"
                if (nonblank(&data["input"])
                    || data["input"].as_array().is_some_and(|v| !v.is_empty()))
                    && data.get("store").is_none_or(|v| v == false)
                    && data.get("background").is_none_or(|v| v == false)
                    && !["previous_response_id", "conversation", "prompt"]
                        .iter()
                        .any(|name| !data[name].is_null())
                    && !data["input"].as_array().is_some_and(|items| {
                        items.iter().any(|v| v["type"] == "item_reference")
                    }) =>
            {
                Some(Self::Responses)
            }
            "audio/speech"
                if nonblank(&data["input"])
                    && nonblank(&data["voice"])
                    && data.get("stream_format").is_none_or(|v| v == "audio")
                    && data.get("response_format").is_none_or(|v| {
                        matches!(
                            v.as_str(),
                            Some("mp3" | "opus" | "aac" | "flac" | "wav" | "pcm")
                        )
                    }) =>
            {
                Some(Self::Speech {
                    characters: data["input"].as_str()?.chars().count(),
                })
            }
            "audio/transcriptions"
                if data
                    .get("response_format")
                    .is_none_or(|v| v == "json" || v == "verbose_json") =>
            {
                Some(Self::Transcription {
                    bytes: data["file"].as_u64().filter(|n| *n > 0)?,
                })
            }
            "embeddings" => Some(Self::Embeddings(Batch::from_request(data)?)),
            "images/generations" | "images/edits" if nonblank(&data["prompt"]) => {
                if data.get("input_references").is_some()
                    || data.get("markup").is_some()
                    || data.get("seed").is_some_and(|v| v.as_i64().is_none())
                    || data.get("output_compression").is_some_and(|v| {
                        !v.as_u64().is_some_and(|n| n <= 100)
                            || !matches!(data["output_format"].as_str(), Some("jpeg" | "webp"))
                    })
                    || data
                        .get("response_format")
                        .is_some_and(|v| !matches!(v.as_str(), Some("url" | "b64_json")))
                    || data
                        .get("output_format")
                        .is_some_and(|v| !matches!(v.as_str(), Some("png" | "jpeg" | "webp")))
                    || data.get("background").is_some_and(|v| {
                        !matches!(v.as_str(), Some("auto" | "opaque" | "transparent"))
                    })
                    || (data["background"] == "transparent" && data["output_format"] == "jpeg")
                {
                    return None;
                }
                let count = match data.get("n") {
                    None => 1,
                    Some(n) => n.as_u64().filter(|n| *n > 0)?,
                };
                for field in ["size", "quality", "resolution", "aspect_ratio"] {
                    if data
                        .get(field)
                        .is_some_and(|v| !nonblank(v) || v.as_str().is_some_and(|s| s.len() > 64))
                    {
                        return None;
                    }
                }
                // Only the multipart parser supplies these sizes. Never trust
                // client-supplied JSON as a measurement for admission.
                let (inputs, bytes) = if path == "images/edits" {
                    match &data["image"] {
                        Value::Array(sizes) if !sizes.is_empty() => {
                            let total = sizes
                                .iter()
                                .try_fold(0_u64, |total, size| total.checked_add(size.as_u64()?))?;
                            (sizes.len(), Some(total))
                        }
                        size => (1, Some(size.as_u64()?)),
                    }
                } else {
                    if data.get("image").is_some() || data.get("mask").is_some() {
                        return None;
                    }
                    (0, None)
                };
                Some(Self::Images {
                    count,
                    inputs,
                    bytes,
                })
            }
            "rerank"
                if nonblank(&data["query"])
                    && data.get("documents").is_none()
                    && data.get("top_n").is_none() =>
            {
                let passages = data["passages"].as_array()?;
                if passages.is_empty() || !passages.iter().all(Value::is_string) {
                    return None;
                }
                Some(Self::Rerank {
                    count: passages.len(),
                })
            }
            _ => None,
        }
    }

    pub fn prepare(&self, data: &mut Value, streaming: bool) -> Option<Option<u64>> {
        if matches!(self, Self::Responses) {
            data["store"] = json!(false);
        }
        if matches!(self, Self::Chat) && streaming {
            if !data["stream_options"].is_null() && !data["stream_options"].is_object() {
                return None;
            }
            data["stream_options"]["include_usage"] = json!(true);
        }
        match (
            data.get("max_tokens"),
            data.get("max_completion_tokens"),
            data.get("max_output_tokens"),
        ) {
            (None, None, None) => Some(None),
            (Some(v), None, None) | (None, Some(v), None) if matches!(self, Self::Chat) => {
                Some(Some(v.as_u64().filter(|n| *n > 0)?))
            }
            (None, None, Some(v)) if matches!(self, Self::Responses) => {
                Some(Some(v.as_u64().filter(|n| *n > 0)?))
            }
            _ => None,
        }
    }

    pub fn stream(&self, adapter: Adapter) -> Stream {
        match self {
            Self::Responses => Stream::Responses {
                last: None,
                id: None,
            },
            _ => Stream::Chat {
                finished: false,
                progress_usage: matches!(adapter, Adapter::Requesty),
                id: None,
            },
        }
    }

    pub fn finish(&self, reply: &mut Value, alias: &str, adapter: Adapter) -> Option<bool> {
        cache::strip_echo(reply);
        if !self.validate_reply(reply, adapter) {
            return None;
        }
        if reply.get("model").is_some() || !matches!(self, Self::Transcription { .. }) {
            reply["model"] = json!(alias);
        }
        Some(!matches!(self, Self::Responses) || reply["status"] == "completed")
    }

    pub fn pricing_dimensions(&self, data: &Value) -> Value {
        match self {
            Self::Speech { characters } => {
                json!({"characters":characters,"format":data["response_format"]})
            }
            Self::Transcription { bytes } => json!({"audio_bytes":bytes}),
            Self::Images {
                count,
                inputs,
                bytes,
            } => json!({
                "images":count,"size":data["size"],"quality":data["quality"],"output_format":data["output_format"],
                "resolution":data["resolution"],"aspect_ratio":data["aspect_ratio"],"background":data["background"],
                "output_compression":data["output_compression"],"seed":data["seed"],
                "input_images":inputs,"image_bytes":bytes,"mask_bytes":data["mask"]
            }),
            Self::Rerank { count } => json!({"passages":count}),
            Self::Embeddings(batch) => batch.pricing_dimensions(),
            Self::Chat | Self::Responses => json!({}),
        }
    }

    fn validate_reply(&self, reply: &mut Value, adapter: Adapter) -> bool {
        match self {
            Self::Chat => reply["choices"].as_array().is_some_and(|choices| {
                choices.len() == 1
                    && choices[0]["message"].is_object()
                    && stream::valid_finish(&choices[0]["finish_reason"])
            }),
            Self::Responses => {
                nonblank(&reply["id"])
                    && reply["object"] == "response"
                    && reply["output"].is_array()
                    && matches!(reply["status"].as_str(), Some("completed" | "incomplete"))
            }
            Self::Speech { .. } => false,
            Self::Transcription { .. } => reply["text"].is_string(),
            Self::Embeddings(batch) => batch.order_response(reply).is_some(),
            Self::Rerank { count } => reply["scores"].as_array().is_some_and(|scores| {
                scores.len() == *count
                    && scores
                        .iter()
                        .all(|score| score.as_f64().is_some_and(f64::is_finite))
            }),
            Self::Images { count, .. } => reply["data"].as_array().is_some_and(|items| {
                !items.is_empty()
                    && match adapter {
                        Adapter::Openrouter => items.len() as u64 <= *count,
                        _ => items.len() as u64 == *count,
                    }
                    && items.iter().all(|item| {
                        item["url"].as_str().is_some_and(|url| {
                            reqwest::Url::parse(url).is_ok_and(|parsed| parsed.scheme() == "https")
                        }) || item["b64_json"].as_str().is_some_and(|encoded| {
                            !encoded.is_empty() && STANDARD.decode(encoded).is_ok()
                        })
                    })
            }),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn text_chat_classifies_the_actual_payload_before_admission() {
        let mut data =
            json!({"model":"v3","messages":[{"role":"user","content":"ok"}],"stream":true});
        RequestShape::Chat.prepare(&mut data, true).unwrap();
        assert_eq!(ChatProfile::classify(&data), Some(ChatProfile::TextChatV1));
        for field in ["tools", "reasoning", "response_format", "route_profile"] {
            data[field] = json!({});
            assert_eq!(ChatProfile::classify(&data), None);
            data.as_object_mut().unwrap().remove(field);
        }
        data["messages"][0]["tool_calls"] = json!([]);
        assert_eq!(ChatProfile::classify(&data), None);
        data["messages"][0] = json!({"role":"user","content":[{"type":"image_url"}]});
        assert_eq!(ChatProfile::classify(&data), None);
    }

    #[test]
    fn rerank_must_score_every_input() {
        let body = json!({"query":"test","passages":["a","b"]});
        let request = RequestShape::parse("rerank", &body, false).unwrap();
        assert_eq!(request.pricing_dimensions(&body), json!({"passages":2}));
        assert!(!request.validate_reply(&mut json!({"scores":[1]}), Adapter::OpenaiCompatible));
        assert!(
            !request.validate_reply(&mut json!({"scores":[1,false]}), Adapter::OpenaiCompatible)
        );
        assert!(
            request.validate_reply(&mut json!({"scores":[0.1,0.2]}), Adapter::OpenaiCompatible)
        );
    }

    #[test]
    fn image_request_cannot_bypass_upload_policy() {
        for field in [
            json!({"input_references":["private"]}),
            json!({"response_format":"raw"}),
            json!({"n":null}),
            json!({"markup":{"data":"private"}}),
            json!({"seed":false}),
            json!({"resolution":null}),
            json!({"output_compression":20,"output_format":"png"}),
            json!({"output_compression":101,"output_format":"jpeg"}),
        ] {
            let mut body = field;
            body["prompt"] = json!("test");
            assert!(RequestShape::parse("images/generations", &body, false).is_none());
        }
    }

    #[test]
    fn openrouter_n_is_an_upper_bound() {
        let body = json!({"prompt":"test","n":2});
        let request = RequestShape::parse("images/generations", &body, false).unwrap();
        let item = json!({"b64_json":"YQ=="});
        for count in 0..=3 {
            let mut reply = json!({"data":vec![item.clone();count]});
            assert_eq!(
                request.validate_reply(&mut reply, Adapter::Openrouter),
                (1..=2).contains(&count)
            );
        }
    }

    #[test]
    fn image_count_must_agree_with_admission() {
        let body = json!({"prompt":"test","n":2});
        let request = RequestShape::parse("images/generations", &body, false).unwrap();
        assert!(RequestShape::parse("images/generations", &body, true).is_none());
        assert!(!request.validate_reply(
            &mut json!({"data":[{"url":"https://example.test"}]}),
            Adapter::OpenaiCompatible
        ));
        assert!(request.validate_reply(
            &mut json!({"data":[{"url":"https://example.test"},{"b64_json":"YQ=="}]}),
            Adapter::default()
        ));
    }
}
