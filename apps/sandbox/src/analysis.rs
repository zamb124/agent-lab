use axum::Json;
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
pub async fn analyze(Json(input): Json<Source>) -> Json<Value> {
    Json(json!({"language":input.language,"contract":contract(&input.code)}))
}
#[cfg(test)]
mod tests {
    use super::*;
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
