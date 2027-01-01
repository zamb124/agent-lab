//! Public model views. Only explicit capability fields cross the control boundary.
use super::{Failure, Gateway, Shared, UNAVAILABLE};
use axum::{
    Json,
    extract::{Path, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
};
use serde_json::{Value, json};
use std::collections::HashSet;

fn image_parameters(raw: &Value) -> Option<Value> {
    let mut result = json!({});
    for (name, rule) in raw.as_object()? {
        result[name] = match (name.as_str(), rule["type"].as_str()) {
            ("size" | "seed", Some("boolean")) => json!({"type":"boolean"}),
            ("n" | "output_compression" | "image", Some("range")) => {
                let lo = rule["min"].as_u64()?;
                let hi = rule["max"].as_u64()?;
                if lo > hi || hi > 100 {
                    return None;
                }
                let mut range = json!({"type":"range","min":lo,"max":hi});
                if name == "image" {
                    for key in ["min_edge", "max_pixels"] {
                        if let Some(value) = rule.get(key) {
                            range[key] = json!(value.as_u64().filter(|n| *n > 0)?);
                        }
                    }
                }
                range
            }
            (
                "quality" | "resolution" | "aspect_ratio" | "output_format" | "background",
                Some("enum"),
            ) => {
                let options = rule["values"].as_array()?;
                if !(1..=128).contains(&options.len())
                    || !options
                        .iter()
                        .all(|v| v.as_str().is_some_and(|s| (1..=64).contains(&s.len())))
                {
                    return None;
                }
                json!({"type":"enum","values":options})
            }
            _ => continue,
        };
    }
    Some(result)
}

async fn catalog(g: &Gateway, headers: &HeaderMap) -> Result<Vec<Value>, Failure> {
    let result = if let Some(identity) = &g.identity
        && let Some(revision) = &identity.catalog_revision
    {
        let token = super::control::bearer(headers)?;
        let _timer = g.metrics.catalogs.start_timer();
        identity.catalog(token, revision).await?
    } else {
        g.control("catalog", Some(headers), &json!({})).await?["models"].take()
    };
    let items = result.as_array().ok_or(UNAVAILABLE)?;
    let mut seen = HashSet::with_capacity(items.len());
    let mut public = Vec::with_capacity(items.len());
    for item in items {
        let id = item["id"]
            .as_str()
            .filter(|id| !id.trim().is_empty() && seen.insert(*id))
            .ok_or(UNAVAILABLE)?;
        let owner = item["owned_by"]
            .as_str()
            .filter(|v| !v.trim().is_empty())
            .ok_or(UNAVAILABLE)?;
        let created = item["created"].as_u64().ok_or(UNAVAILABLE)?;
        let mut model = json!({"object":"model","id":id,"owned_by":owner,"created":created});
        // Public projection of AIModelRecord. Do not forward provider payloads or connection data.
        for field in [
            "capabilities",
            "input_modalities",
            "output_modalities",
            "supported_parameters",
            "allowed_methods",
        ] {
            if !item[field].is_null() {
                let values = item[field].as_array().ok_or(UNAVAILABLE)?;
                if field == "allowed_methods" && values.is_empty() {
                    return Err(UNAVAILABLE);
                }
                if !values
                    .iter()
                    .all(|v| v.as_str().is_some_and(|s| !s.trim().is_empty()))
                {
                    return Err(UNAVAILABLE);
                }
                model[field] = item[field].clone();
            }
        }
        for field in ["context_length", "native_dimension"] {
            if !item[field].is_null() {
                model[field] = json!(item[field].as_u64().filter(|v| *v > 0).ok_or(UNAVAILABLE)?);
            }
        }
        for field in ["supports_tools", "supports_structured_output"] {
            if !item[field].is_null() {
                model[field] = json!(item[field].as_bool().ok_or(UNAVAILABLE)?);
            }
        }
        for (method, field) in [
            ("images/generations", "image_parameters"),
            ("images/edits", "image_edit_parameters"),
        ] {
            if let Some(raw) = item.get(field)
                && model["allowed_methods"]
                    .as_array()
                    .is_some_and(|methods| methods.iter().any(|m| m == method))
            {
                model[field] = image_parameters(raw).ok_or(UNAVAILABLE)?;
            }
        }
        if let Some(profile) = item.get("route_profile") {
            let contract: crate::providers::ChatProfile =
                serde_json::from_value(profile.clone()).map_err(|_| UNAVAILABLE)?;
            if model["allowed_methods"] != json!(["chat/completions"]) {
                return Err(UNAVAILABLE);
            }
            model["route_profile"] = profile.clone();
            model["input_modalities"] = json!(contract.inputs());
            model["output_modalities"] = json!(["text"]);
            model["supports_tools"] = json!(contract.supports_tools());
            model["supports_structured_output"] = json!(false);
            model["supported_parameters"] = json!(contract.parameters());
        }
        public.push(model);
    }
    Ok(public)
}

fn catalog_response(data: Value) -> Response {
    ([(header::CACHE_CONTROL, "private, no-store")], Json(data)).into_response()
}

pub(super) async fn models(
    State(g): State<Shared>,
    headers: HeaderMap,
) -> Result<Response, Failure> {
    let items = catalog(&g, &headers).await?;
    Ok(catalog_response(json!({"object":"list","data":items})))
}

pub(super) async fn model(
    State(g): State<Shared>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<Response, Failure> {
    let found = catalog(&g, &headers)
        .await?
        .into_iter()
        .find(|item| item["id"] == id)
        .ok_or(Failure::new(StatusCode::NOT_FOUND, "model_not_found"))?;
    Ok(catalog_response(found))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_public_image_constraints_cross_the_boundary() {
        let raw = json!({"n":{"type":"range","min":1,"max":2,"provider":"hidden"},
                         "resolution":{"type":"enum","values":["1K"]},"input_references":{},
                         "token":{"type":"boolean"}});
        assert_eq!(
            image_parameters(&raw),
            Some(json!({"n":{"type":"range","min":1,"max":2},
            "resolution":{"type":"enum","values":["1K"]}}))
        );
        assert!(image_parameters(&json!({"quality":{"type":"enum","values":[{}]}})).is_none());
    }
}
