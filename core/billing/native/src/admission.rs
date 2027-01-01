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
