//! Public HTTP endpoints and the single admitted execution path.
mod attempts;
mod catalog;
mod control;
mod errors;
mod fallback;
mod identity;
mod inference;
mod permit;
mod plan;
mod publication;
mod recovery;
mod response;
mod settlement;
mod storage;

use crate::{
    admission::{self, Route},
    metrics::Metrics,
    providers::{self, Operation, media::Upload},
    transport::Transport,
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
use linnex_http_core::trusted_url;
use response::Receipt;
use serde_json::{Value, json};
use std::{env, net::SocketAddr, sync::Arc};

const MAX_BODY: usize = 8 * 1024 * 1024;

#[derive(Clone)]
struct Control {
    url: String,
    token: String,
}

pub struct Config {
    pub listen: SocketAddr,
    control: Option<Control>,
}

fn public_key(name: &str) -> Result<Option<linnex_capabilities::Verifier>, &'static str> {
    env::var_os(name)
        .map(|value| {
            linnex_capabilities::Verifier::from_encoded(&value.to_string_lossy())
                .map_err(|_| "Invalid Router verification key")
        })
        .transpose()
}

impl Config {
    pub fn from_env() -> Result<Self, Box<dyn std::error::Error>> {
        let listen = match env::var("ROUTER_LISTEN") {
            Ok(addr) => addr.parse()?,
            Err(env::VarError::NotPresent) => SocketAddr::from(([127, 0, 0, 1], 8030)),
            Err(e) => return Err(e.into()),
        };
        if env::var_os("ROUTER_CONTROL_URL").is_none()
            && env::var_os("ROUTER_CONTROL_TOKEN").is_none()
        {
            if env::var_os("ROUTER_PUBLICATION_KEY").is_none()
                && env::var_os("ROUTER_INFERENCE_URL").is_none()
            {
                return Err("Missing Router admission authority".into());
            }
            return Ok(Self {
                listen,
                control: None,
            });
        }
        let control = env::var("ROUTER_CONTROL_URL")?;
        let service_key = env::var("ROUTER_CONTROL_TOKEN")?;
        if (!trusted_url(&control)
            && control != "http://frontend:8002/frontend/api/internal/router")
            || service_key.len() < 32
            || !service_key.bytes().all(|b| b.is_ascii_graphic())
        {
            return Err("Invalid Router control configuration".into());
        }
        Ok(Self {
            listen,
            control: Some(Control {
                url: control.trim_end_matches('/').to_owned(),
                token: service_key,
            }),
        })
    }
}

#[derive(Clone, Default)]
pub struct Drain {
    pending: tokio_util::task::TaskTracker,
    stopping: tokio_util::sync::CancellationToken,
}

impl Drain {
    pub async fn finish(&self) {
        self.stopping.cancel();
        self.pending.close();
        self.pending.wait().await;
    }
}

struct Gateway {
    drain: Drain,
    replica: Option<inference::Replica>,
    callers: Option<linnex_capabilities::Verifier>,
    metrics: Metrics,
    identity: Option<identity::Identity>,
    recovery: Option<recovery::Recovery>,
    transport: Transport,
    control: Option<Control>,
}

type Shared = Arc<Gateway>;

#[derive(Clone, Copy)]
pub struct Failure {
    status: StatusCode,
    code: &'static str,
    retry_after: Option<u32>,
}

const NO_ROUTE: Failure = Failure::new(StatusCode::SERVICE_UNAVAILABLE, "egress_unavailable");
const DRAINING: Failure = Failure::new(StatusCode::SERVICE_UNAVAILABLE, "router_draining");
const UNAVAILABLE: Failure = Failure::new(StatusCode::SERVICE_UNAVAILABLE, "control_unavailable");
const UNKNOWN: Failure = Failure::new(StatusCode::BAD_GATEWAY, "upstream_outcome_unknown");
const INVALID: Failure = Failure::new(StatusCode::BAD_REQUEST, "invalid_request");
const DENIED: Failure = Failure::new(StatusCode::FORBIDDEN, "access_denied");
const UNAUTHORIZED: Failure = Failure::new(StatusCode::UNAUTHORIZED, "invalid_api_key");

pub fn router(config: &Config, drain: &Drain) -> Result<Router, Box<dyn std::error::Error>> {
    let telemetry = Metrics::new()?;
    let callers = public_key("ROUTER_INTENT_PUBLIC_KEY")?;
    let gateway = Arc::new(Gateway {
        drain: drain.clone(),
        replica: inference::Replica::configured(callers)?,
        callers,
        transport: Transport::new(telemetry.proxy_connect.clone())?,
        metrics: telemetry,
        identity: identity::Identity::configured(config.control.is_some())?,
        recovery: recovery::Recovery::configured(config.control.is_some())?,
        control: config.control.clone(),
    });
    if (config.control.is_none() || env::var_os("ROUTER_PUBLICATION_KEY").is_some())
        && (gateway.recovery.is_none() || gateway.identity.is_none())
    {
        return Err("Published invocation requires identity and receipt roles".into());
    }
    if gateway.recovery.is_some() {
        drain.pending.spawn(recovery::run(gateway.clone()));
    }
    Ok(Router::new()
        .route(
            "/internal/inference/v1/audio/vad/stream",
            get(inference::vad_stream),
        )
        .route("/internal/inference/v1/{*method}", post(inference::execute))
        .route("/health", get(|| async { StatusCode::OK }))
        .route("/ready", get(ready))
        .route("/ready/applications", get(control::ready_applications))
        .route("/ready/turns", get(control::ready_turns))
        .route("/ready/local", get(control::ready_local))
        .route("/ready/inference", get(inference::ready))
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
        .layer(axum::middleware::from_fn_with_state(
            drain.clone(),
            errors::boundary,
        ))
        .with_state(gateway))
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
        wire_digest = Some(linnex_capabilities::turn_body_digest(&raw));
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
        Err(err) => return Failure::new(StatusCode::BAD_REQUEST, err.code()).into_response(),
    };
    dispatch(g, headers, data, path, context, Some(upload), None)
        .await
        .unwrap_or_else(IntoResponse::into_response)
}

fn retry_key(headers: &HeaderMap) -> Result<Option<String>, ()> {
    let mut values = headers.get_all("idempotency-key").iter();
    let Some(value) = values.next() else {
        return Ok(None);
    };
    let bytes = value.as_bytes();
    if values.next().is_some()
        || !(1..=255).contains(&bytes.len())
        || !bytes.iter().all(|b| b.is_ascii_graphic() && *b != b',')
    {
        return Err(());
    }
    let mut hash = linnex_capabilities::Fingerprint::new(b"router-key-v1");
    hash.add(bytes);
    Ok(Some(hash.finish()))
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
    let model = data["model"]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .ok_or(Failure::new(StatusCode::BAD_REQUEST, "missing_model"))?
        .to_owned();
    let turn = wire_digest
        .as_deref()
        .map(|digest| permit::Turn::verify(g.callers, &headers, digest, path, &model))
        .transpose()?;
    let signed = turn.is_some();
    let chain = fallback::ModelChain::take(&mut data, &model, path, signed)?;
    let streaming = match data.get("stream") {
        None => false,
        Some(v) => v.as_bool().ok_or(INVALID)?,
    };
    let (shape, max_tokens) =
        Operation::parse(path, &headers, &mut data, streaming).ok_or(INVALID)?;
    shape.normalize_caller(&mut headers).ok_or(UNAUTHORIZED)?;
    let fields = admission::fields(&data).ok_or(INVALID)?;
    let retry_key = retry_key(&headers)
        .map_err(|_| Failure::new(StatusCode::BAD_REQUEST, "invalid_idempotency_key"))?;
    let normalized = serde_json::to_vec(&data).map_err(|_| INVALID)?;
    let mut fingerprint = linnex_capabilities::Fingerprint::new(b"router-operation-v1");
    fingerprint.add(path.as_bytes());
    fingerprint.add(&serde_json::to_vec(&shape.version()).map_err(|_| INVALID)?);
    fingerprint.add(&normalized);
    if let Some(chain) = &chain {
        fingerprint.add(&serde_json::to_vec(&chain.models).map_err(|_| INVALID)?);
    }
    if let Some(file) = &upload {
        fingerprint.add(file.digest.as_bytes());
    }
    let deadline = tokio::time::Instant::now() + crate::transport::REQUEST_TIMEOUT;
    let mut dimensions = shape.pricing_dimensions(&data, signed).ok_or(INVALID)?;
    if path == "images/edits" {
        let (edge, pixels) = upload
            .as_ref()
            .and_then(Upload::reference_bounds)
            .ok_or(Failure::new(StatusCode::BAD_REQUEST, "invalid_image"))?;
        dimensions["smallest_input_edge"] = json!(edge);
        dimensions["largest_input_pixels"] = json!(pixels);
    }
    let mut call = json!({
        "operation_id": context.id,
        "request_digest": fingerprint.finish(),
        "idempotency_digest": retry_key,
        "endpoint": path,
        "api_version": shape.version(),
        "model": model,
        "fields": fields,
        "stream": streaming,
        "pricing_dimensions": dimensions,
        "body_bytes": normalized.len() + upload.as_ref().map_or(0, Upload::len),
        "max_tokens": max_tokens,
    });
    if !signed
        && path == "chat/completions"
        && let Some(profile) = crate::providers::ChatProfile::classify(&data)
    {
        call["route_profile"] = json!(profile);
    }
    if let Some(digest) = wire_digest {
        call["wire_digest"] = Value::String(digest);
        if path == "chat/completions" && streaming {
            call["inference_digest"] = Value::String(linnex_capabilities::inference_digest(
                "application/json",
                &normalized,
            ));
        }
    }
    // The verified turn identifies a provider. The granting service must bind the
    // receipt to an actual Free operation before we can use the local writer.
    let mut free = None;
    if g.control.is_some()
        && !g
            .identity
            .as_ref()
            .is_some_and(identity::Identity::published_turn)
        && let (Some(provider), Some(store)) = (
            turn.as_ref()
                .and_then(permit::Turn::free_provider)
                .filter(|p| *p != "inference"),
            g.recovery.as_ref(),
        )
    {
        let mut grant =
            store.settlement_grant(call["operation_id"].as_str().ok_or(UNAVAILABLE)?, path);
        grant.free(provider);
        call["free_receipt_digest"] = json!(grant.binding());
        free = Some(grant);
    }
    // Reuse the fingerprint buffer. Even with a list, the first attempt never
    // clones the JSON tree. Only a confirmed refusal needs the pristine input.
    let original = chain.as_ref().map(|_| normalized);
    if let Some(plan) = &chain {
        call["chain"] = json!({"request_id": context.id, "models": plan.models});
    }
    let mut index = 0;
    let mut proxy_replaced = false;
    loop {
        let next = chain.as_ref().and_then(|plan| plan.models.get(index + 1));
        let (mut admission, expected) = tokio::time::timeout_at(
            deadline,
            g.control_decision("admit", Some(&headers), &call, turn.as_ref()),
        )
        .await
        .map_err(|_| UNAVAILABLE)??;
        let op = call["operation_id"].as_str().ok_or(UNAVAILABLE)?;
        if admission
            .as_object_mut()
            .and_then(|v| v.remove("operation_id"))
            .as_ref()
            .and_then(Value::as_str)
            != Some(op)
        {
            return Err(UNAVAILABLE);
        }
        let mut receipt = Receipt::new(g.clone(), context.clone(), op.to_owned(), &shape);
        if let Some(binding) = admission
            .as_object_mut()
            .and_then(|row| row.remove("free_receipt_digest"))
        {
            let grant = free.take().ok_or(UNAVAILABLE)?;
            if binding != grant.binding()
                || admission["free_pool"] != true
                || admission["cost_origin"] != "platform"
                || !admission["reservation_id"].is_string()
            {
                return Err(UNAVAILABLE);
            }
            receipt.direct = Some(grant);
        }
        let local_chat = admission.get("local").is_some() && call.get("inference_digest").is_some();
        let bound = match expected {
            Some(plan::Execution::Provider(plan)) => {
                plan.bind(admission, &shape, path, &mut data, &mut receipt)
            }
            decision if local_chat => {
                if let Some(plan::Execution::Replica(grant)) = decision {
                    receipt.direct = Some(grant);
                }
                g.replica
                    .as_ref()
                    .and_then(|replica| replica.chat_route(turn.as_ref()?, &call, &admission))
                    .map(|route| (route, None))
            }
            Some(plan::Execution::Replica(_)) => return Err(UNAVAILABLE),
            None => Route::bind(admission, &shape, path, &mut data).map(|route| (route, None)),
        };
        let Some((route, backup)) = bound else {
            receipt.finish(Outcome::Rejected).await?;
            return Err(UNAVAILABLE);
        };
        if index > 0 {
            g.metrics.model_fallbacks.inc();
        }
        receipt.needs_usd = route.needs_usd;
        let delivery = attempts::Delivery {
            route: &route,
            backup,
            data: &data,
            upload: upload.as_ref(),
            deadline,
        }
        .send(&g, &headers, &call, receipt, &mut proxy_replaced)
        .await;
        match delivery {
            Err(attempts::DeliveryFailure::Rejected {
                failure,
                allow_next,
                allow_replan,
                retry_after,
            }) => {
                let Some(alias) = next.filter(|_| allow_next) else {
                    let mut response = failure.into_response();
                    if signed && (allow_next || allow_replan) {
                        response.extensions_mut().insert(errors::ModelRefused);
                    }
                    if let Some(value) = retry_after {
                        response
                            .headers_mut()
                            .insert(axum::http::header::RETRY_AFTER, value);
                    }
                    return Ok(response);
                };
                index += 1;
                // Discard provider-specific transformations and scoped cache keys.
                drop(data);
                data = serde_json::from_slice(original.as_deref().ok_or(INVALID)?)
                    .map_err(|_| INVALID)?;
                data["model"] = Value::String(alias.clone());
                call["model"] = data["model"].clone();
                call["operation_id"] = Value::String(uuid::Uuid::new_v4().to_string());
            }
            Err(attempts::DeliveryFailure::Final(error)) => return Err(error),
            Ok((result, mut receipt)) => {
                if local_chat {
                    g.metrics
                        .observe_replica("chat/completions", result.headers());
                    if streaming {
                        receipt.chat_stream_started = Some(std::time::Instant::now());
                    }
                }
                let adapter = route.adapter;
                let alias = call["model"].as_str().ok_or(UNAVAILABLE)?.to_owned();
                drop((route, upload, original, data, headers, call));
                let mut response = receipt
                    .respond(result, alias, &shape, adapter, streaming)
                    .await?;
                if chain.is_some() {
                    response
                        .headers_mut()
                        .insert("x-linnex-fallbacks", index.into());
                }
                return Ok(response);
            }
        }
    }
}
