use crate::{
    providers::observe_id,
    sse::{Event, Frame},
    usage::Usage,
};
use axum::body::Bytes;
use serde_json::{Value, json};

pub enum Stream {
    Chat {
        finished: bool,
        progress_usage: bool,
        id: Option<String>,
    },
    Responses {
        last: Option<u64>,
        id: Option<String>,
    },
}

impl Stream {
    pub fn accept(
        &mut self,
        event: Event,
        alias: &str,
        usage: &mut Option<Usage>,
    ) -> Option<Frame> {
        if event.data == "[DONE]" {
            return matches!(self, Self::Chat { finished: true, .. }).then_some(Frame::Terminal(
                Bytes::from_static(b"data: [DONE]\n\n"),
                true,
            ));
        }
        let mut frame = event.json()?;
        super::cache::strip_echo(&mut frame);
        match self {
            Self::Chat {
                finished,
                id,
                progress_usage,
            } => {
                if let Some(current) = frame.get("id") {
                    observe_id(id, current)?;
                }
                if !matches!(event.name.as_deref(), None | Some("message" | "")) {
                    return None;
                }
                let choices = frame["choices"].as_array()?;
                if choices.len() > 1 || (*finished && !choices.is_empty()) {
                    return None;
                }
                if let Some(choice) = choices.first() {
                    if !choice["delta"].is_object() || choice["index"] != 0 {
                        return None;
                    }
                    if !choice["finish_reason"].is_null() {
                        if !valid_finish(&choice["finish_reason"]) {
                            return None;
                        }
                        *finished = true;
                    }
                }
                if !frame["usage"].is_null() {
                    let counts = Usage::parse(&frame["usage"])?;
                    if usage.is_some() {
                        return None;
                    }
                    if *finished {
                        *usage = Some(counts);
                    } else if *progress_usage && !choices.is_empty() {
                        // Requesty can include running totals in each delta. They are
                        // not receipts and must never be forwarded or added to the final bill.
                        frame.as_object_mut()?.remove("usage");
                    } else {
                        return None;
                    }
                }
                frame["model"] = json!(alias);
                Some(Frame::Delta(Bytes::from(format!("data: {frame}\n\n"))))
            }
            Self::Responses { last, id } => {
                let kind = frame["type"].as_str()?.to_owned();
                if !kind.starts_with("response.")
                    || !kind
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_'))
                    || event.name.is_some_and(|n| n != kind)
                    || kind == "response.failed"
                {
                    return None;
                }
                let number = frame["sequence_number"].as_u64()?;
                if let Some(previous) = *last {
                    if previous.checked_add(1)? != number || kind == "response.created" {
                        return None;
                    }
                } else if kind != "response.created" {
                    return None;
                }
                *last = Some(number);
                if let Some(response) = frame.get_mut("response") {
                    super::cache::strip_echo(response);
                    observe_id(id, &response["id"])?;
                    if !response["error"].is_null() {
                        return None;
                    }
                    response["model"] = json!(alias);
                }
                id.as_ref()?;
                let bytes = Bytes::from(format!("event: {kind}\ndata: {frame}\n\n"));
                if matches!(kind.as_str(), "response.completed" | "response.incomplete") {
                    let response = &frame["response"];
                    if response["status"] != kind.strip_prefix("response.")?
                        || !response["output"].is_array()
                    {
                        return None;
                    }
                    *usage = Usage::parse(&response["usage"]);
                    return Some(Frame::Terminal(bytes, kind == "response.completed"));
                }
                Some(Frame::Delta(bytes))
            }
        }
    }
}

pub fn valid_finish(reason: &Value) -> bool {
    matches!(
        reason.as_str(),
        Some("stop" | "tool_calls" | "function_call" | "length" | "content_filter")
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::providers::Adapter;

    #[test]
    fn responses_stream_separates_routing_hints_from_generated_data() {
        let mut stream = super::super::RequestShape::Responses.stream(Adapter::OpenaiCompatible);
        let mut usage = None;
        for (index, kind) in ["response.created", "response.completed"]
            .into_iter()
            .enumerate()
        {
            let event = Event {
                name: Some(kind.into()),
                data: json!({
                    "type":kind, "sequence_number":index, "session_id":"internal",
                    "response":{
                        "id":"resp-1", "status":if index == 0 { "in_progress" } else { "completed" },
                        "prompt_cache_key":"internal", "session_id":"internal",
                        "output":[{"type":"function_call","arguments":"session_id is visible here"}],
                        "usage":{"input_tokens":16,"output_tokens":3,"total_tokens":19,
                            "input_tokens_details":{"cached_tokens":12}}
                    }
                }).to_string(),
            };
            let bytes = match stream.accept(event, "alias", &mut usage) {
                Some(Frame::Delta(bytes)) if index == 0 => bytes,
                Some(Frame::Terminal(bytes, true)) if index == 1 => bytes,
                _ => panic!("invalid response sequence"),
            };
            let text = std::str::from_utf8(&bytes).unwrap();
            assert!(!text.contains("internal"));
            assert!(text.contains("session_id is visible here"));
            assert!(text.contains("alias"));
            assert_eq!(usage.is_some(), index == 1);
        }
        let confirmed = usage.unwrap();
        assert_eq!(confirmed.total_tokens, Some(19));
        assert_eq!(
            confirmed.prompt_tokens_details.unwrap().cached_tokens,
            Some(12)
        );
    }

    #[test]
    fn requesty_progress_is_not_a_receipt() {
        use super::super::RequestShape;
        let event = |n: u64, finish: Option<&str>| Event {
            name: None,
            data: json!({"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":finish}],
                "usage":{"prompt_tokens":5,"completion_tokens":n,"total_tokens":5+n}})
            .to_string(),
        };
        let mut usage = None;
        let mut strict = RequestShape::Chat.stream(Adapter::OpenaiCompatible);
        assert!(strict.accept(event(1, None), "m", &mut usage).is_none());
        let mut stream = RequestShape::Chat.stream(Adapter::Requesty);
        for n in [1, 2] {
            let Some(Frame::Delta(bytes)) = stream.accept(event(n, None), "m", &mut usage) else {
                panic!()
            };
            assert!(!std::str::from_utf8(&bytes).unwrap().contains("usage"));
            assert!(usage.is_none());
        }
        assert!(
            stream
                .accept(
                    Event {
                        name: None,
                        data: "[DONE]".into()
                    },
                    "m",
                    &mut usage
                )
                .is_none()
        );
        assert!(
            stream
                .accept(event(3, Some("stop")), "m", &mut usage)
                .is_some()
        );
        assert_eq!(usage.as_ref().unwrap().total_tokens, Some(8));
        let duplicate = Event {
            name: None,
            data: json!({"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":3}})
                .to_string(),
        };
        assert!(stream.accept(duplicate, "m", &mut usage).is_none());
    }

    #[test]
    fn chat_id_may_be_omitted_but_cannot_change() {
        let mut stream = super::super::RequestShape::Chat.stream(Adapter::OpenaiCompatible);
        let mut usage = None;
        for (id, accepted) in [
            (Some("one"), true),
            (None, true),
            (Some("one"), true),
            (Some("two"), false),
        ] {
            let mut body = json!({"choices":[{"index":0,"delta":{"content":"partial"}}]});
            if let Some(value) = id {
                body["id"] = json!(value);
            }
            let event = Event {
                name: None,
                data: body.to_string(),
            };
            assert_eq!(
                stream.accept(event, "alias", &mut usage).is_some(),
                accepted
            );
        }
        assert!(usage.is_none());
    }
}
