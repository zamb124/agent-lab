//! Trust boundary between a public request and the route approved by the control plane.
use crate::{
    providers::{Adapter, Credential, Operation},
    transport::Egress,
};
use axum::http::HeaderMap;
use linnex_http_core::trusted_url;
use serde::Deserialize;
use serde_json::Value;

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Payer {
    Company,
    Platform,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Grant {
    #[serde(default)]
    adapter: Adapter,
    provider_model: String,
    endpoint: String,
    credential: Credential,
    egress: Egress,
    cost_origin: Payer,
    #[serde(default)]
    free_pool: bool,
    #[serde(default)]
    zero_price_only: bool,
    reservation_id: Option<String>,
    #[serde(default)]
    can_replace_proxy: bool,
    #[serde(default)]
    direct_backup: bool,
    cache_scope: Option<String>,
}

/// The control plane sees field names and price dimensions, never inputs.
/// Routing overrides are also forbidden on generic compatible endpoints.
pub fn fields(data: &Value) -> Option<Vec<&String>> {
    let fields: Vec<_> = data.as_object()?.keys().collect();
    if fields.iter().any(|name| {
        matches!(
            name.as_str(),
            "api_key"
                | "adapter"
                | "credential"
                | "auth_profile"
                | "route_profile"
                | "publication_id"
                | "api_version"
                | "x-api-key"
                | "x-goog-api-key"
                | "base_url"
                | "provider"
                | "models"
                | "fallbacks"
                | "chain"
                | "route"
                | "headers"
                | "cost_origin"
                | "free_pool"
                | "zero_price_only"
                | "authorization"
                | "proxy"
                | "egress"
                | "cache_scope"
                | "can_replace_proxy"
                | "direct_backup"
                | "alternate"
                | "replacement_proof"
                | "effective_mode"
                | "proxy_attempt"
                | "endpoint"
                | "reservation_id"
                | "operation_id"
                | "billing_mode"
                | "tariff_plan"
                | "tariff_multiplier"
                | "usage"
                | "extra_headers"
        )
    }) {
        return None;
    }
    Some(fields)
}

pub struct Route {
    pub adapter: Adapter,
    pub url: String,
    pub headers: HeaderMap,
    pub egress: Egress,
    pub needs_usd: bool,
    pub free_pool: bool,
    pub can_replace_proxy: bool,
    pub direct_backup: bool,
}

impl Route {
    // The caller has correlated and removed operation_id before opening a receipt.
    pub fn bind(
        admission: Value,
        operation: &Operation,
        path: &str,
        data: &mut Value,
    ) -> Option<Self> {
        let grant: Grant = serde_json::from_value(admission).ok()?;
        if grant.provider_model.trim().is_empty() || !trusted_url(&grant.endpoint) {
            return None;
        }
        linnex_http_core::order::Order::from_grant(
            grant.egress.kind(),
            grant.can_replace_proxy,
            grant.direct_backup,
        )?;
        let needs_usd = match (grant.cost_origin, grant.reservation_id.as_deref()) {
            (Payer::Company, None) if !grant.free_pool => false,
            (Payer::Platform, Some(id)) if !id.trim().is_empty() => {
                if grant.free_pool && path != "chat/completions" {
                    return None;
                }
                !grant.free_pool && grant.adapter.requires_usd()
            }
            _ => return None,
        };
        crate::providers::cache::bind(data, path, grant.cache_scope.as_deref())?;
        let (headers, upstream_path) = operation.bind(
            grant.adapter,
            &grant.credential,
            path,
            &grant.provider_model,
            data,
        )?;
        if grant.zero_price_only {
            if !grant.free_pool
                || !matches!(grant.adapter, Adapter::Openrouter)
                || grant.endpoint != "https://openrouter.ai/api/v1"
            {
                return None;
            }
            crate::providers::openrouter::guard_free_chat(data)?;
        }
        Some(Self {
            adapter: grant.adapter,
            url: format!("{}/{}", grant.endpoint.trim_end_matches('/'), upstream_path),
            headers,
            egress: grant.egress,
            needs_usd,
            free_pool: grant.free_pool,
            can_replace_proxy: grant.can_replace_proxy,
            direct_backup: grant.direct_backup,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn grant(kind: &str) -> Value {
        json!({
            "endpoint":"https://vendor.example/v1", "provider_model":"upstream",
            "credential":{"kind":kind, "value":"test"},
            "egress":{"kind":"direct"}, "cost_origin":"company"
        })
    }

    #[test]
    fn method_profile_and_credential_matrix() {
        let mut headers = HeaderMap::new();
        headers.insert("anthropic-version", "2023-06-01".parse().unwrap());
        for (path, mut input) in [
            (
                "chat/completions",
                json!({"messages":[{"role":"user","content":"test"}]}),
            ),
            ("responses", json!({"input":"test"})),
            ("embeddings", json!({"input":"test"})),
            ("images/generations", json!({"prompt":"test"})),
            ("images/edits", json!({"prompt":"test","image":8})),
            ("audio/transcriptions", json!({"file":8})),
            ("audio/speech", json!({"voice":"test","input":"test"})),
            ("rerank", json!({"query":"test","passages":["item"]})),
            (
                "messages",
                json!({"messages":[{"role":"user","content":"test"}],"max_tokens":100}),
            ),
            (
                "generateContent",
                json!({"contents":[{"parts":[{"text":"test"}]}]}),
            ),
            (
                "streamGenerateContent",
                json!({"contents":[{"parts":[{"text":"test"}]}]}),
            ),
        ] {
            let (op, _) =
                Operation::parse(path, &headers, &mut input, path == "streamGenerateContent")
                    .unwrap();
            for profile in [
                None,
                Some("openai_compatible"),
                Some("caila"),
                Some("openrouter"),
                Some("requesty"),
                Some("gemini"),
                Some("anthropic"),
                Some("typo"),
            ] {
                for kind in ["authorization", "anthropic", "google"] {
                    let mut permission = grant(kind);
                    if let Some(name) = profile {
                        permission["adapter"] = json!(name);
                    }
                    let route = Route::bind(permission, &op, path, &mut input.clone());
                    let allowed = match path {
                        "messages" => profile == Some("anthropic") && kind == "anthropic",
                        "generateContent" | "streamGenerateContent" => {
                            profile == Some("gemini") && kind == "google"
                        }
                        _ => {
                            kind == "authorization"
                                && (matches!(profile, None | Some("openai_compatible" | "caila"))
                                    || profile == Some("requesty") && path == "chat/completions"
                                    || profile == Some("openrouter")
                                        && matches!(
                                            path,
                                            "chat/completions"
                                                | "responses"
                                                | "embeddings"
                                                | "rerank"
                                                | "images/generations"
                                                | "images/edits"
                                        ))
                        }
                    };
                    assert_eq!(route.is_some(), allowed, "{path} {profile:?} {kind}");
                    if let Some(route) = route {
                        assert!(!route.needs_usd);
                        let secret = match kind {
                            "google" => "x-goog-api-key",
                            "anthropic" => "x-api-key",
                            _ => "authorization",
                        };
                        assert!(route.headers[secret].is_sensitive());
                        assert_eq!(route.headers.len(), if path == "messages" { 2 } else { 1 });
                    }
                }
            }
        }
    }

    #[test]
    fn client_cannot_select_or_claim_an_alternate() {
        for name in [
            "alternate",
            "replacement_proof",
            "effective_mode",
            "direct_backup",
            "can_replace_proxy",
            "proxy_attempt",
        ] {
            assert!(fields(&json!({(name): null})).is_none());
        }
    }

    #[test]
    fn only_control_can_approve_zero_price_chat_without_dollar_usage() {
        assert!(fields(&json!({"free_pool":true})).is_none());
        let path = "chat/completions";
        let mut input = json!({"messages":[{"role":"user","content":"test"}]});
        let (op, _) = Operation::parse(path, &HeaderMap::new(), &mut input, true).unwrap();
        let mut permission = grant("authorization");
        permission["adapter"] = json!("openrouter");
        permission["cost_origin"] = json!("platform");
        permission["reservation_id"] = json!("operation");
        for free in [false, true] {
            permission["free_pool"] = json!(free);
            let route = Route::bind(permission.clone(), &op, path, &mut input).unwrap();
            assert_eq!(route.needs_usd, !free);
        }
        permission["reservation_id"] = Value::Null;
        assert!(Route::bind(permission, &op, path, &mut input).is_none());
    }

    #[test]
    fn zero_price_grant_binds_only_the_authorized_text_model_on_the_verified_origin() {
        let path = "chat/completions";
        let mut input = json!({"model":"alias", "messages":[{"role":"user","content":"test"}]});
        let (op, _) = Operation::parse(path, &HeaderMap::new(), &mut input, true).unwrap();
        let mut permission = grant("authorization");
        permission["adapter"] = json!("openrouter");
        permission["cost_origin"] = json!("platform");
        permission["reservation_id"] = json!("operation");
        permission["free_pool"] = json!(true);
        permission["zero_price_only"] = json!(true);
        permission["provider_model"] = json!("vendor/text:free");
        assert!(Route::bind(permission.clone(), &op, path, &mut input.clone()).is_none());
        permission["endpoint"] = json!("https://openrouter.ai/api/v1");
        let mut body = input.clone();
        let route = Route::bind(permission.clone(), &op, path, &mut body).unwrap();
        assert!(route.free_pool);
        assert_eq!(body["model"], "vendor/text:free");
        assert_eq!(body["provider"]["max_price"]["completion"], 0);
        assert_eq!(body["provider"]["allow_fallbacks"], false);
        permission["provider_model"] = json!("vendor/text");
        assert!(Route::bind(permission, &op, path, &mut input).is_none());
    }

    #[test]
    fn invalid_grants_cannot_fall_back_to_the_default() {
        let mut input = json!({"input":"test"});
        let path = "responses";
        let (op, _) = Operation::parse(path, &HeaderMap::new(), &mut input, false).unwrap();
        for (name, value) in [
            ("adaptor", json!("openrouter")),
            ("free_pool", json!(true)),
            ("adapter", Value::Null),
            ("endpoint", json!("https://vendor.example/v1?route=other")),
            ("provider_model", json!(" ")),
            ("reservation_id", json!("hold")),
            ("cost_origin", json!("platform")),
            ("credential", json!({"kind":"authorization","value":" "})),
        ] {
            let mut permission = grant("authorization");
            permission[name] = value;
            assert!(
                Route::bind(permission, &op, path, &mut input).is_none(),
                "{name}"
            );
        }
    }
}
