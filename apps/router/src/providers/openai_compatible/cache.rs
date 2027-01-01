//! Caller hints affect provider locality, never authorization or proof of savings.
use linnex_capabilities::Fingerprint;
use serde_json::Value;

const HINTS: [&str; 2] = ["prompt_cache_key", "session_id"];

pub fn validate(path: &str, data: &Value) -> Option<()> {
    for field in HINTS {
        if data[field].is_null() {
            continue;
        }
        let key = data[field].as_str()?;
        if !matches!(path, "chat/completions" | "responses")
            || key.trim().is_empty()
            || (field == "session_id" && key.chars().count() > 256)
        {
            return None;
        }
    }
    Some(())
}

pub fn bind(data: &mut Value, path: &str, scope: Option<&str>) -> Option<()> {
    for field in HINTS {
        if data[field].is_null() {
            continue;
        }
        let scope = scope.filter(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))?;
        let mut key = Fingerprint::new(b"router-provider-cache-v1");
        for part in [
            scope,
            path,
            data["model"].as_str()?,
            field,
            data[field].as_str()?,
        ] {
            key.add(part.as_bytes());
        }
        data[field] = Value::String(key.finish());
    }
    Some(())
}

// Upstream may echo internal routing hints on both JSON and SSE envelopes.
// Do not rewrite fields inside tool arguments or generated content.
pub fn strip_echo(reply: &mut Value) {
    if let Some(object) = reply.as_object_mut() {
        for field in HINTS {
            object.remove(field);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn scoped_hints_require_an_approved_connection_and_do_not_depend_on_the_turn() {
        let a = "a".repeat(64);
        let b = "b".repeat(64);
        let bound = |scope: &str, path: &str, model: &str, turn: &str| {
            let mut data =
                json!({"model":model,"prompt_cache_key":"one","session_id":"one","input":turn});
            bind(&mut data, path, Some(scope)).unwrap();
            data
        };
        let first = bound(&a, "responses", "chat", "first");
        let key = &first["prompt_cache_key"];
        assert_eq!(key.as_str().unwrap().len(), 64);
        assert_ne!(key, &first["session_id"]);
        assert_eq!(
            key,
            &bound(&a, "responses", "chat", "next")["prompt_cache_key"]
        );
        for (scope, path, model) in [
            (&a, "responses", "other"),
            (&b, "responses", "chat"),
            (&a, "chat/completions", "chat"),
        ] {
            assert_ne!(key, &bound(scope, path, model, "first")["prompt_cache_key"]);
        }
        let mut raw = json!({"model":"chat","prompt_cache_key":"one"});
        assert!(bind(&mut raw, "responses", None).is_none());
        assert!(bind(&mut raw, "responses", Some("")).is_none());
        assert!(validate("embeddings", &raw).is_none());
        for bad in [
            json!({"session_id":"a".repeat(257)}),
            json!({"prompt_cache_key":3}),
            json!({"session_id":" "}),
        ] {
            assert!(validate("responses", &bad).is_none());
        }
        let mut echo = json!({"prompt_cache_key":key,"output":[{"session_id":"visible"}]});
        strip_echo(&mut echo);
        assert_eq!(echo, json!({"output":[{"session_id":"visible"}]}));
    }
}
