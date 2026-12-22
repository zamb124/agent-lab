//! Public HTTP endpoints and the single admitted execution path.
mod attempts;
mod catalog;
mod control;
mod errors;
mod response;

use crate::{
    admission::{self, Route},
    metrics::Metrics,
    providers::{self, Operation, media::Upload},
    transport::{Transport, trusted_url},
};
use axum::Extension;
use axum::{
    Json, Router,
    body::Bytes,
    extract::{DefaultBodyLimit, FromRequest, Multipart, Request, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
    routing::{get, post},
};
use catalog::{model, models};
use control::{Outcome, ready};
use errors::RequestContext;
use response::Receipt;
use serde_json::{Value, json};
use std::{env, net::SocketAddr, sync::Arc};

const MAX_BODY: usize = 8 * 1024 * 1024;

pub struct Config {
    pub listen: SocketAddr,
    control: String,
    service_key: String,
}

impl Config {
    pub fn from_env() -> Result<Self, Box<dyn std::error::Error>> {
        let listen = match env::var("ROUTER_LISTEN") {
            Ok(addr) => addr.parse()?,
            Err(env::VarError::NotPresent) => SocketAddr::from(([127, 0, 0, 1], 8030)),
            Err(e) => return Err(e.into()),
        };
        let control = env::var("ROUTER_CONTROL_URL")?;
        let service_key = env::var("ROUTER_CONTROL_TOKEN")?;
        if !trusted_url(&control)
            || service_key.len() < 32
            || !service_key.bytes().all(|b| b.is_ascii_graphic())
        {
            return Err("Invalid Router control configuration".into());
        }
        Ok(Self {
            listen,
            control: control.trim_end_matches('/').to_owned(),
            service_key,
        })
    }
}

struct Gateway {
    metrics: Metrics,
    transport: Transport,
    control: String,
    service_key: String,
}

type Shared = Arc<Gateway>;

#[derive(Clone, Copy)]
pub struct Failure(StatusCode, &'static str);
const NO_ROUTE: Failure = Failure(StatusCode::SERVICE_UNAVAILABLE, "egress_unavailable");
const UNAVAILABLE: Failure = Failure(StatusCode::SERVICE_UNAVAILABLE, "control_unavailable");
const UNKNOWN: Failure = Failure(StatusCode::BAD_GATEWAY, "upstream_outcome_unknown");
const INVALID: Failure = Failure(StatusCode::BAD_REQUEST, "invalid_request");
const UNAUTHORIZED: Failure = Failure(StatusCode::UNAUTHORIZED, "invalid_api_key");

pub fn router(config: &Config) -> Result<Router, Box<dyn std::error::Error>> {
    let telemetry = Metrics::new()?;
    Ok(Router::new()
        .route("/health", get(|| async { StatusCode::OK }))
        .route("/ready", get(ready))
        .route("/metrics", get(metrics))
        .route("/v1/models", get(models))
        .route("/v1/models/{*id}", get(model))
        .route("/v1/chat/completions", post(json_request))
        .route("/v1/responses", post(json_request))
        .route("/v1/messages", post(json_request))
        .route("/v1beta/models/{method}", post(json_request))
        .route("/v1/embeddings", post(json_request))
        .route("/v1/images/generations", post(json_request))
        .route("/v1/rerank", post(json_request))
        .route("/v1/audio/speech", post(json_request))
        .route("/v1/audio/transcriptions", post(multipart_request))
        .route("/v1/images/edits", post(multipart_request))
        .layer(DefaultBodyLimit::max(MAX_BODY))
        .layer(axum::middleware::from_fn(errors::boundary))
        .with_state(Arc::new(Gateway {
            transport: Transport::new(telemetry.proxy_connect.clone())?,
            metrics: telemetry,
            control: config.control.clone(),
            service_key: config.service_key.clone(),
        })))
}

async fn metrics(State(g): State<Shared>) -> Result<Response, Failure> {
    let body = g.metrics.encode().map_err(|_| UNAVAILABLE)?;
    Ok((
        [
            (
                header::CONTENT_TYPE,
                "text/plain; version=0.0.4; charset=utf-8",
            ),
            (header::CACHE_CONTROL, "no-store"),
        ],
        body,
    )
        .into_response())
}

async fn json_request(
    State(g): State<Shared>,
    headers: HeaderMap,
    uri: axum::http::Uri,
    Extension(context): Extension<RequestContext>,
    request: Request,
) -> Response {
    // Flows signs the exact bytes sent. Preserve normal Json rejection semantics
    // for SDK clients and never send the prompt to the control plane.
    let mut wire_digest = None;
    let body = if headers
        .get(header::AUTHORIZATION)
        .is_some_and(|h| h.as_bytes().starts_with(b"Bearer lnxf_"))
    {
        if headers
            .get(header::CONTENT_TYPE)
            .is_none_or(|h| h != "application/json")
        {
            return Failure::rejection(StatusCode::UNSUPPORTED_MEDIA_TYPE).into_response();
        }
        let raw = match Bytes::from_request(request, &g).await {
            Ok(bytes) => bytes,
            Err(e) => return Failure::rejection(e.status()).into_response(),
        };
        let mut hash = crate::fingerprint::Fingerprint::new(b"router-flow-body-v1");
        hash.add(&raw);
        wire_digest = Some(hash.finish());
        Json::<Value>::from_bytes(&raw)
    } else {
        Json::<Value>::from_request(request, &g).await
    };
    let Json(mut data) = match body {
        Ok(value) => value,
        Err(error) => return Failure::rejection(error.status()).into_response(),
    };
    let Some(path) = providers::json_method(&uri, &mut data) else {
        return INVALID.into_response();
    };
    dispatch(g, headers, data, path, context, None, wire_digest)
        .await
        .unwrap_or_else(IntoResponse::into_response)
}

async fn multipart_request(
    State(g): State<Shared>,
    headers: HeaderMap,
    uri: axum::http::Uri,
    Extension(context): Extension<RequestContext>,
    body: Multipart,
) -> Response {
    let path = uri.path().trim_start_matches("/v1/");
    let (data, upload) = match Upload::parse(body, path).await {
        Ok(pair) => pair,
        Err(providers::media::InvalidUpload::Large) => {
            return Failure::rejection(StatusCode::PAYLOAD_TOO_LARGE).into_response();
        }
        Err(err) => return Failure(StatusCode::BAD_REQUEST, err.code()).into_response(),
    };
    dispatch(g, headers, data, path, context, Some(upload), None)
        .await
        .unwrap_or_else(IntoResponse::into_response)
}

async fn dispatch(
    g: Shared,
    mut headers: HeaderMap,
    mut data: Value,
    path: &str,
    context: RequestContext,
    upload: Option<Upload>,
    wire_digest: Option<String>,
) -> Result<Response, Failure> {
    let op = &context.id;
    let model = data["model"]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .ok_or(Failure(StatusCode::BAD_REQUEST, "missing_model"))?
        .to_owned();
    let streaming = match data.get("stream") {
        None => false,
        Some(v) => v.as_bool().ok_or(INVALID)?,
    };
    let (shape, max_tokens) =
        Operation::parse(path, &headers, &mut data, streaming).ok_or(INVALID)?;
    shape.normalize_caller(&mut headers).ok_or(UNAUTHORIZED)?;
    let fields = admission::fields(&data).ok_or(INVALID)?;
    let retry_key = crate::fingerprint::retry_key(&headers)
        .map_err(|_| Failure(StatusCode::BAD_REQUEST, "invalid_idempotency_key"))?;
    let normalized = serde_json::to_vec(&data).map_err(|_| INVALID)?;
    let mut fingerprint = crate::fingerprint::Fingerprint::new(b"router-operation-v1");
    fingerprint.add(path.as_bytes());
    fingerprint.add(&serde_json::to_vec(&shape.version()).map_err(|_| INVALID)?);
    fingerprint.add(&normalized);
    if let Some(file) = &upload {
        fingerprint.add(file.digest.as_bytes());
    }
    let deadline = tokio::time::Instant::now() + crate::transport::REQUEST_TIMEOUT;
    let mut call = json!({
        "operation_id": op,
        "request_digest": fingerprint.finish(),
        "idempotency_digest": retry_key,
        "endpoint": path,
        "api_version": shape.version(),
        "model": model,
        "fields": fields,
        "stream": streaming,
        "pricing_dimensions": shape.pricing_dimensions(&data),
        "body_bytes": normalized.len() + upload.as_ref().map_or(0, Upload::len),
        "max_tokens": max_tokens,
    });
    if let Some(digest) = wire_digest {
        call["wire_digest"] = Value::String(digest);
    }
    drop(normalized);
    let admission_timer = g.metrics.admissions.start_timer();
    let mut admission = g.control("admit", Some(&headers), &call).await?;
    admission_timer.observe_duration();
    if admission
        .as_object_mut()
        .and_then(|v| v.remove("operation_id"))
        .as_ref()
        .and_then(Value::as_str)
        != Some(op.as_str())
    {
        return Err(UNAVAILABLE);
    }
    let mut receipt = Receipt::new(g.clone(), context, &shape);
    let Some(route) = Route::bind(admission, &shape, path, &mut data) else {
        receipt.finish(Outcome::Rejected).await?;
        return Err(UNAVAILABLE);
    };
    receipt.needs_usd = route.needs_usd;
    let (result, receipt) = attempts::Delivery {
        route: &route,
        data: &data,
        upload: upload.as_ref(),
        deadline,
    }
    .send(&g, &headers, &call, receipt)
    .await?;
    let adapter = route.adapter;
    // No further delivery can occur once a response arrives. Release the file,
    // request buffers and credentials before buffering a potentially large reply.
    drop((route, upload, data, headers, call));
    receipt
        .respond(result, model, &shape, adapter, streaming)
        .await
}
