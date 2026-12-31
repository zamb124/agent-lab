use axum::{
    Json,
    extract::rejection::JsonRejection,
    http::StatusCode,
    response::{IntoResponse, Response},
};
use regex::Regex;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{collections::BTreeSet, sync::LazyLock};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Source {
    language: String,
    code: String,
}

static ACCESS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"\b(state|variables)(?:\.([a-zA-Z_]\w*)|\[\s*['"]([\w.-]+)['"]\s*\])\s*"#).unwrap()
});
static ASSIGN: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[-+*/|&^:]?=(?:[^=]|$)").unwrap());
static GET: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"\bstate\.get\s*\(\s*['"]([\w.-]+)['"]"#).unwrap());
static OBJECT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"\b(return\s+(?:new\s+(?:[\w.]+\s*)?)?|(?:variables|state)\.update\s*\(\s*)\{([^}]*)\}",
    )
    .unwrap()
});
static KEY: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"['"]?([A-Za-z_]\w*)['"]?\s*[:=]"#).unwrap());
fn contract(code: &str) -> Value {
    let mut reads = BTreeSet::new();
    let mut writes = BTreeSet::new();
    let mut variables = BTreeSet::new();
    let mut returns = BTreeSet::new();
    let optional = GET
        .captures_iter(code)
        .map(|m| m[1].to_owned())
        .collect::<BTreeSet<_>>();
    for access in ACCESS.captures_iter(code) {
        let key = access.get(2).or_else(|| access.get(3)).unwrap().as_str();
        let rest = &code[access.get(0).unwrap().end()..];
        if &access[1] == "variables" {
            if ASSIGN.is_match(rest) {
                variables.insert(key);
            }
        } else if !rest.starts_with('(') {
            reads.insert(key);
            if ASSIGN.is_match(rest) {
                writes.insert(key);
            }
        }
    }
    for item in OBJECT.captures_iter(code) {
        let dest = if item[1].starts_with("return") {
            &mut returns
        } else if item[1].starts_with("state") {
            &mut writes
        } else {
            &mut variables
        };
        for key in KEY.captures_iter(item.get(2).unwrap().as_str()) {
            dest.insert(key.get(1).unwrap().as_str());
        }
    }
    json!({"reads":reads,"optional_reads":optional,"writes":writes,"variable_writes":variables,"return_keys":returns})
}
// Keep contract hints available while the user is still editing incomplete source.
fn selectable_functions<'a>(language: &str, code: &'a str) -> Option<Vec<&'a str>> {
    let tree = crate::syntax::parse(language, code).ok()?;
    let mut names = crate::syntax::entrypoints(tree.root_node(), code);
    let mut seen = BTreeSet::new();
    let mut ambiguous = BTreeSet::new();
    for &name in &names {
        if !seen.insert(name) {
            ambiguous.insert(name);
        }
    }
    names.retain(|name| !ambiguous.contains(name));
    Some(names)
}

pub async fn analyze(input: Result<Json<Source>, JsonRejection>) -> Response {
    match input {
        Ok(Json(input)) if input.code.len() > 1 << 20 => {
            StatusCode::PAYLOAD_TOO_LARGE.into_response()
        }
        Ok(Json(input)) => Json(json!({
            "language": input.language,
            "contract": contract(&input.code),
            "entrypoints": selectable_functions(&input.language, &input.code),
        }))
        .into_response(),
        Err(JsonRejection::JsonSyntaxError(_) | JsonRejection::JsonDataError(_)) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({"error_code":"ws_invalid_payload","detail":"Invalid analysis request"})),
        )
            .into_response(),
        Err(other) => other.into_response(),
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_unambiguous_names_can_be_picked() {
        let code = "def a(): pass\ndef run(): pass\ndef a(): pass";
        assert_eq!(selectable_functions("python", code), Some(vec!["run"]));
        assert_eq!(selectable_functions("python", "def unfinished("), None);
        assert_eq!(selectable_functions("python", ""), Some(vec![]));
    }

    #[tokio::test]
    async fn invalid_analysis_input_does_not_echo_source() {
        for payload in [r#"{"code":"private""#, r#"{"code":"private","language":1}"#] {
            let response = analyze(Json::from_bytes(payload.as_bytes())).await;
            assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
            let raw = axum::body::to_bytes(response.into_body(), 4096)
                .await
                .unwrap();
            let body: Value = serde_json::from_slice(&raw).unwrap();
            assert_eq!(body["error_code"], "ws_invalid_payload");
            assert!(!body.to_string().contains("private"));
        }
    }

    #[test]
    fn inspect_fields() {
        assert_eq!(
            contract(
                "state.answer = state.get('x')\nvariables['q']=state['a']\nreturn { ok: true }"
            ),
            json!({"reads":["a","answer"],"writes":["answer"],"optional_reads":["x"],"variable_writes":["q"],"return_keys":["ok"]})
        );
    }
}
