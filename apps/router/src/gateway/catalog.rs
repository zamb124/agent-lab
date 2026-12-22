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

async fn catalog(g: &Gateway, headers: &HeaderMap) -> Result<Vec<Value>, Failure> {
    let result = g.control("catalog", Some(headers), &json!({})).await?;
    let items = result["models"].as_array().ok_or(UNAVAILABLE)?;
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
        .ok_or(Failure(StatusCode::NOT_FOUND, "model_not_found"))?;
    Ok(catalog_response(found))
}
