//! Portable request profiles shared by public catalog and admission.
//! Only the profile name crosses the control boundary.
use serde_json::Value;
use std::collections::HashSet;

const BASE: &[&str] = &[
    "stream",
    "stream_options",
    "max_tokens",
    "max_completion_tokens",
    "temperature",
    "top_p",
];
const FUNCTIONS: &[&str] = &["tools", "tool_choice", "parallel_tool_calls"];

#[derive(Debug, PartialEq, Eq, Clone, Copy, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ChatProfile {
    TextChatV1,
    FunctionChatV1,
    VisionChatV1,
}

fn fields(value: &Value, allowed: &[&str]) -> bool {
    value
        .as_object()
        .is_some_and(|obj| obj.keys().all(|key| allowed.contains(&key.as_str())))
}

fn function_name(function: &Value) -> Option<&str> {
    function["name"].as_str().filter(|name| {
        (1..=64).contains(&name.len())
            && name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
    })
}

fn definitions(data: &Value) -> bool {
    let Some(tools) = data["tools"].as_array() else {
        return false;
    };
    if !(1..=128).contains(&tools.len())
        || data
            .get("parallel_tool_calls")
            .is_some_and(|v| !v.is_boolean())
    {
        return false;
    }
    let mut names = HashSet::with_capacity(tools.len());
    for tool in tools {
        let f = &tool["function"];
        if !fields(tool, &["type", "function"])
            || tool["type"] != "function"
            || !fields(f, &["name", "description", "parameters", "strict"])
            || !function_name(f).is_some_and(|name| names.insert(name))
            || f.get("description").is_some_and(|v| !v.is_string())
            || f.get("strict").is_some_and(|v| !v.is_boolean())
            || f.get("parameters").is_some_and(|v| v["type"] != "object")
        {
            return false;
        }
    }
    data.get("tool_choice").is_none_or(|choice| {
        matches!(choice.as_str(), Some("auto" | "required" | "none"))
            || (fields(choice, &["type", "function"])
                && choice["type"] == "function"
                && fields(&choice["function"], &["name"])
                && function_name(&choice["function"]).is_some_and(|name| names.contains(name)))
    })
}

impl ChatProfile {
    pub(crate) fn inputs(self) -> &'static [&'static str] {
        match self {
            Self::TextChatV1 | Self::FunctionChatV1 => &["text"],
            Self::VisionChatV1 => &["text", "image"],
        }
    }

    pub(crate) fn supports_tools(self) -> bool {
        self == Self::FunctionChatV1
    }

    pub(crate) fn parameters(self) -> Vec<&'static str> {
        let mut params = BASE.to_vec();
        if self.supports_tools() {
            params.extend_from_slice(FUNCTIONS);
        }
        params
    }

    /// RequestShape::prepare has already checked token limits and normalized stream usage.
    pub(crate) fn classify(data: &Value) -> Option<Self> {
        let mut functions = false;
        for key in data.as_object()?.keys() {
            if FUNCTIONS.contains(&key.as_str()) {
                functions = true;
            } else if !matches!(key.as_str(), "model" | "messages") && !BASE.contains(&key.as_str())
            {
                return None;
            }
        }
        if functions && !definitions(data) {
            return None;
        }
        if data.get("stream_options").is_some_and(|opts| {
            data["stream"] != true
                || !fields(opts, &["include_usage"])
                || opts["include_usage"] != true
        }) || !data
            .get("temperature")
            .is_none_or(|v| v.as_f64().is_some_and(|n| (0.0..=2.0).contains(&n)))
            || !data
                .get("top_p")
                .is_none_or(|v| v.as_f64().is_some_and(|n| (0.0..=1.0).contains(&n)))
        {
            return None;
        }
        let messages = data["messages"].as_array()?;
        let mut pending = HashSet::new();
        let mut seen = HashSet::new();
        let mut images = 0;
        let mut remaining = 4 * 1024 * 1024;
        let mut parts = false;
        for msg in messages {
            let role = msg["role"].as_str()?;
            if role == "tool" {
                if !fields(msg, &["role", "content", "tool_call_id"])
                    || !msg["content"].is_string()
                    || !pending.remove(msg["tool_call_id"].as_str()?)
                {
                    return None;
                }
            } else if !pending.is_empty() {
                return None;
            } else if role == "assistant" && msg.get("tool_calls").is_some() {
                functions = true;
                let calls = msg["tool_calls"].as_array()?;
                if !fields(msg, &["role", "content", "tool_calls"])
                    || !(1..=128).contains(&calls.len())
                    || !(msg["content"].is_null() || msg["content"].is_string())
                {
                    return None;
                }
                for call in calls {
                    let id = call["id"].as_str()?;
                    let f = &call["function"];
                    if id.trim().is_empty()
                        || !seen.insert(id)
                        || call["type"] != "function"
                        || !fields(call, &["id", "type", "function"])
                        || !fields(f, &["name", "arguments"])
                        || function_name(f).is_none()
                        || !f["arguments"].is_string()
                    {
                        return None;
                    }
                    pending.insert(id);
                }
            } else if role == "user"
                && let Some(content) = msg["content"].as_array()
            {
                if functions || !fields(msg, &["role", "content"]) || content.is_empty() {
                    return None;
                }
                parts = true;
                for part in content {
                    match part["type"].as_str()? {
                        "text" if fields(part, &["type", "text"]) && part["text"].is_string() => (),
                        "image_url" if images < 4 && fields(part, &["type", "image_url"]) => {
                            let image = &part["image_url"];
                            if !fields(image, &["url", "detail"])
                                || image.get("detail").is_some_and(|v| {
                                    !matches!(v.as_str(), Some("auto" | "low" | "high"))
                                })
                            {
                                return None;
                            }
                            remaining =
                                super::media::portable_image(image["url"].as_str()?, remaining)?;
                            images += 1;
                        }
                        _ => return None,
                    }
                }
            } else if !matches!(role, "system" | "assistant" | "user")
                || !fields(msg, &["role", "content"])
                || !msg["content"].is_string()
            {
                return None;
            }
        }
        if messages.is_empty() || !pending.is_empty() || (parts && (functions || images == 0)) {
            return None;
        }
        Some(if images > 0 {
            Self::VisionChatV1
        } else if functions {
            Self::FunctionChatV1
        } else {
            Self::TextChatV1
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn vision_is_bounded_and_never_resolves_references() {
        let url = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgYAAAAAMAASsJTYQAAAAASUVORK5CYII=";
        let image = json!({"type":"image_url","image_url":{"url":url,"detail":"low"}});
        let mut body = json!({"messages":[{"role":"user","content":vec![image.clone();4]}]});
        assert_eq!(
            ChatProfile::classify(&body),
            Some(ChatProfile::VisionChatV1)
        );
        assert_eq!(super::super::media::portable_image(url, 68), Some(0));
        assert_eq!(super::super::media::portable_image(url, 67), None);
        body["messages"][0]["content"] = json!(vec![image.clone(); 5]);
        assert_eq!(ChatProfile::classify(&body), None);
        for invalid in [
            json!({"type":"image_url","image_url":{"url":url,"detail":"original"}}),
            json!({"type":"image_url","image_url":{"url":"https://example.test/a.jpg"}}),
            json!({"type":"file","file":{"file_id":"f"}}),
            json!({"type":"text","text":"text only"}),
        ] {
            body["messages"][0]["content"] = json!([invalid]);
            assert_eq!(ChatProfile::classify(&body), None);
        }
        body["messages"][0]["content"] = json!([image]);
        body["tools"] = json!([{"type":"function","function":{"name":"lookup"}}]);
        assert_eq!(ChatProfile::classify(&body), None);
    }

    #[test]
    fn only_declared_functions_can_be_forced() {
        let mut body = json!({"messages":[{"role":"user","content":"hi"}],
            "tools":[{"type":"function","function":{"name":"lookup","parameters":{"type":"object"},"strict":true}}],
            "parallel_tool_calls":false, "tool_choice":{"type":"function","function":{"name":"lookup"}}});
        assert_eq!(
            ChatProfile::classify(&body),
            Some(ChatProfile::FunctionChatV1)
        );
        body["tool_choice"]["function"]["name"] = json!("other");
        assert_eq!(ChatProfile::classify(&body), None);
        body["tool_choice"] = json!("auto");
        let copy = body["tools"][0].clone();
        body["tools"].as_array_mut().unwrap().push(copy);
        assert_eq!(ChatProfile::classify(&body), None);
    }

    #[test]
    fn results_must_match_each_call_exactly_once_before_resuming() {
        let call = |id| json!({"id":id,"type":"function","function":{"name":"f","arguments":"{}"}});
        let result = |id| json!({"role":"tool","tool_call_id":id,"content":"ok"});
        let mut body = json!({"messages":[{"role":"assistant","content":null,"tool_calls":[call("a"),call("b")]},result("b"),result("a")]});
        assert_eq!(
            ChatProfile::classify(&body),
            Some(ChatProfile::FunctionChatV1)
        );
        for invalid in [
            result("b"),
            result("orphan"),
            json!({"role":"user","content":"hi"}),
        ] {
            body["messages"][2] = invalid;
            assert_eq!(ChatProfile::classify(&body), None);
        }
        body["messages"][2] = result("a");
        body["messages"][0]["tool_calls"][0]["extra_content"] = json!({"signature":"opaque"});
        assert_eq!(ChatProfile::classify(&body), None);
        body["messages"][0]["tool_calls"][0] = call("b");
        assert_eq!(ChatProfile::classify(&body), None);
    }
}
