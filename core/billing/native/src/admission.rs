//! Stable keys for the existing Router journal. Changing the encoding invalidates retries.
use sha2::{Digest, Sha256};
use std::fmt::Write;

fn journal_digest(json: String) -> String {
    // The journal uses compact JSON with ASCII escapes, including DEL and UTF-16 pairs.
    if json.bytes().all(|b| b < 0x7f) {
        return format!("{:x}", Sha256::digest(json.as_bytes()));
    }
    let mut encoded = String::with_capacity(json.len());
    for unit in json.encode_utf16() {
        if unit < 0x7f {
            encoded.push(unit as u8 as char);
        } else {
            write!(encoded, "\\u{unit:04x}").expect("writing to String cannot fail");
        }
    }
    format!("{:x}", Sha256::digest(encoded.as_bytes()))
}

pub fn scope_digest(
    company: &str,
    project: &str,
    principal: &str,
    key: &str,
    attempt: usize,
) -> String {
    let scope = [company, project, principal, key];
    let json = if attempt == 0 {
        serde_json::to_string(&scope)
    } else {
        serde_json::to_string(&[
            company,
            project,
            principal,
            key,
            &format!("model:{attempt}"),
        ])
    };
    journal_digest(json.expect("string array"))
}

pub type Selection = (String, String, String, String);

pub fn selection_digest(terms: &[Selection]) -> String {
    journal_digest(serde_json::to_string(terms).expect("string tuples"))
}

pub fn destination_digest(adapter: &str, endpoint: &str, model: &str) -> String {
    journal_digest(
        serde_json::to_string(&["router-destination-v1", adapter, endpoint, model])
            .expect("string array"),
    )
}

/// Identity of a signed workflow step or service action. The credential, selected
/// provider and prompt cannot create a fresh first attempt after a restart.
pub fn turn_key(claims: &serde_json::Value, attempt: u64) -> Option<(String, String)> {
    use serde_json::{Value, json};
    let text = |value: &Value| value.as_str().filter(|v| !v.is_empty()).map(str::to_owned);
    let digest = |parts: Value| journal_digest(parts.to_string());
    let (principal, parts) = match claims["audience"].as_str()? {
        "router.proxy" => {
            let scope = &claims["scope"];
            let principal = format!(
                "{}:{}",
                text(&scope["kind"])?,
                digest(json!([
                    text(&claims["user_id"])?,
                    text(&scope["namespace"])?,
                    text(&scope["resource_id"])?,
                ]))
            );
            let parts = json!([
                "proxy-v1",
                principal,
                text(&claims["request_digest"])?,
                attempt
            ]);
            (principal, parts)
        }
        "router.flows" => {
            let flow = text(&claims["flow_id"])?;
            let session = text(&claims["session_id"])?;
            let request = text(&claims["request_id"])?;
            if session != format!("{}:{}", flow, text(&claims["context_id"])?) {
                return None;
            }
            let purpose = text(&claims["purpose"])?;
            if !matches!(
                purpose.as_str(),
                "chat" | "image" | "summary" | "reflection"
            ) {
                return None;
            }
            let parts = json!([
                "flows-v1",
                flow,
                session,
                text(&claims["task_id"])?,
                text(&claims["durable_execution_branch_id"])?,
                text(&claims["source_node_id"])?,
                claims["durable_node_schedule_sequence"].as_u64()?,
                purpose,
                claims["turn"].as_u64()?,
                (purpose == "summary").then_some(request),
                attempt
            ]);
            (format!("flows:{flow}"), parts)
        }
        _ => return None,
    };
    let key = digest(parts);
    let key = match claims["route"]["image_index"].as_u64()? {
        0 => key,
        index @ 1..=3 => digest(json!([key, "image", index])),
        _ => return None,
    };
    Some((principal, key))
}

pub fn turn_key_wire(wire: &str, attempt: u64) -> Option<(String, String)> {
    turn_key(&serde_json::from_str(wire).ok()?, attempt)
}
