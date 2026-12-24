//! Public aliases only. Provider profiles, credentials and payer come from admission.
use super::Failure;
use axum::http::StatusCode;
use serde_json::Value;

const INVALID: Failure = Failure::new(StatusCode::BAD_REQUEST, "invalid_fallback_models");
const MAX_FALLBACKS: usize = 3;

pub(super) struct ModelChain {
    pub models: Vec<String>,
}

impl ModelChain {
    pub fn take(
        data: &mut Value,
        primary: &str,
        path: &str,
        signed: bool,
    ) -> Result<Option<Self>, Failure> {
        let Some(raw) = data
            .as_object_mut()
            .and_then(|obj| obj.remove("fallback_models"))
        else {
            return Ok(None);
        };
        if signed || !matches!(path, "chat/completions" | "responses") {
            return Err(INVALID);
        }
        let Value::Array(items) = raw else {
            return Err(INVALID);
        };
        if items.is_empty() {
            return Ok(None);
        }
        if items.len() > MAX_FALLBACKS || !valid_alias(primary) {
            return Err(INVALID);
        }
        let mut models = Vec::with_capacity(items.len() + 1);
        models.push(primary.to_owned());
        for item in items {
            let Value::String(model) = item else {
                return Err(INVALID);
            };
            if !valid_alias(&model) || models.contains(&model) {
                return Err(INVALID);
            }
            models.push(model);
        }
        Ok(Some(Self { models }))
    }
}

fn valid_alias(model: &str) -> bool {
    !model.is_empty()
        && model.chars().count() <= 255
        && !model
            .chars()
            .any(|c| c.is_control() || c.is_whitespace() || c == '*')
}
