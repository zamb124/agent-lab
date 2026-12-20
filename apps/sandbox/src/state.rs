//! Operations confined to the invocation's state document.
use crate::gateway::field;
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::sync::LazyLock;
use uuid::Uuid;

fn merge(base: &mut Value, patch: &Value) {
    if let (Some(map), Some(changes)) = (base.as_object_mut(), patch.as_object()) {
        for (key, value) in changes {
            merge(map.entry(key.clone()).or_insert(Value::Null), value);
        }
    } else {
        *base = patch.clone()
    }
}
fn array(v: &Value) -> Value {
    if v.is_array() { v.clone() } else { json!([]) }
}
pub(crate) fn apply(name: &str, state: &mut Value, args: &Value, ctx: &Value) -> Result<Value> {
    Ok(match name {
        "state.set_nested" | "state.get_nested" => {
            let parts: Vec<_> = field(args, "path")?
                .split('.')
                .filter(|key| !key.is_empty())
                .collect();
            ensure!(!parts.is_empty(), "path required");
            if name == "state.get_nested" {
                let mut node = &*state;
                for key in parts {
                    node = &node[key];
                    if node.is_null() {
                        return Ok(args["default"].clone());
                    }
                }
                node.clone()
            } else {
                let mut node = state;
                for key in parts {
                    if !node.is_object() {
                        *node = json!({})
                    }
                    node = &mut node[key];
                }
                *node = args["value"].clone();
                json!({"value":node})
            }
        }
        "state.merge" => {
            ensure!(args["updates"].is_object(), "updates must be an object");
            merge(state, &args["updates"]);
            json!({"state":state})
        }
        "state.get_tool_result" => state["tool_results"][field(args, "tool_name")?].clone(),
        "state.get_user" => {
            json!({"id":state["user_id"].as_str().or(ctx["user_id"].as_str()).unwrap_or_default(),"groups":array(&state["user_groups"])})
        }
        "state.extract_json" => {
            static FENCE: LazyLock<regex::Regex> =
                LazyLock::new(|| regex::Regex::new(r"(?is)```(?:json)?\s*(.*?)```").unwrap());
            let text = field(args, "text")?;
            FENCE
                .captures(text)
                .and_then(|m| serde_json::from_str(m[1].trim()).ok())
                .or_else(|| serde_json::from_str(text.trim()).ok())
                .unwrap_or(Value::Null)
        }
        "state.add_user_message"
        | "state.add_agent_message"
        | "channel.send"
        | "channel.send_with_buttons" => {
            let role = if name == "state.add_user_message" {
                "ROLE_USER"
            } else {
                "ROLE_AGENT"
            };
            let message = json!({"messageId":Uuid::new_v4().to_string(),"role":role,"taskId":field(ctx,"task_id")?,
                "parts":[{"text":field(args,"content")?.trim()}],"metadata":{"node_id":"__capability__"}});
            if !state["messages"].is_array() {
                state["messages"] = json!([]);
            }
            state["messages"]
                .as_array_mut()
                .context("missing message list")?
                .push(message.clone());
            if name.starts_with("channel.") {
                json!({"queued":true,"message":message})
            } else {
                message
            }
        }
        "state.get_files" => array(&state["files"]),
        "state.get_messages" => array(&state["messages"]),
        "state.find_file" => {
            let files = array(&state["files"]);
            let mut items = files.as_array().unwrap().iter().filter(|f| f.is_object());
            let found = if let Some(name) = args["original_name"].as_str() {
                items
                    .clone()
                    .find(|v| v["original_name"] == name)
                    .or_else(|| {
                        items.find(|v| {
                            v["original_name"]
                                .as_str()
                                .is_some_and(|s| s.to_lowercase().contains(&name.to_lowercase()))
                        })
                    })
            } else {
                items.next_back()
            };
            found.cloned().unwrap_or(Value::Null)
        }
        _ => bail!("unknown state operation"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn messages_are_queued_once_and_bound_to_the_signed_task() {
        let mut state = json!({"messages":[{"role":"ROLE_USER"}]});
        let args = json!({"content":" hello ","task_id":"wrong"});
        let ctx = json!({"task_id":"signed"});
        let result = apply("channel.send", &mut state, &args, &ctx).unwrap();
        assert_eq!(state["messages"].as_array().unwrap().len(), 2);
        assert_eq!(state["messages"][1], result["message"]);
        assert_eq!(result["message"]["taskId"], "signed");
        assert_eq!(result["message"]["role"], "ROLE_AGENT");
        assert_eq!(result["message"]["parts"][0]["text"], "hello");
        assert_eq!(
            apply("state.add_user_message", &mut state, &args, &ctx).unwrap()["role"],
            "ROLE_USER"
        );
    }

    #[test]
    fn extract_json_accepts_raw_and_fenced_data() {
        for (text, expected) in [
            (" [1,2] ", json!([1, 2])),
            ("text ```JSON\ntrue\n```", json!(true)),
            ("incomplete {", Value::Null),
        ] {
            assert_eq!(
                apply(
                    "state.extract_json",
                    &mut json!({}),
                    &json!({"text":text}),
                    &Value::Null
                )
                .unwrap(),
                expected
            );
        }
    }
    #[test]
    fn state_is_confined_to_the_supplied_document() {
        let mut state = json!({"keep":true});
        let args = json!({"path":"a.b","value":123});
        apply("state.set_nested", &mut state, &args, &Value::Null).unwrap();
        assert_eq!(
            apply("state.get_nested", &mut state, &args, &Value::Null).unwrap(),
            123
        );
        assert!(state["keep"] == true);
        assert!(
            apply(
                "state.set_nested",
                &mut state,
                &json!({"path":"."}),
                &Value::Null
            )
            .is_err()
        );
    }
}
