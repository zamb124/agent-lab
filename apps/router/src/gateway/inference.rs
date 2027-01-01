//! Private calls share control authentication, transport, body limits and error boundaries.
use super::{Failure, INVALID, NO_ROUTE, Outcome, Receipt, RequestContext, Shared, UNKNOWN};
use crate::providers::catalog::{Catalog, Page};
use crate::providers::{Adapter, Credential, Operation};
use crate::transport::{Egress, connect_failed_before_send, read_body, send_upstream};
use axum::{
    body::Bytes,
    extract::{Path, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
};
use serde_json::json;
use std::{env, time::Duration};

pub(super) struct Replica {
    base: String,
    token: String,
    pub(super) permits: super::permit::Permits,
}

const DIMENSION_INPUT: &str = "dimension probe";

/// Only this exact system request may use the currently resident embedding
/// without a reservation. Canonical bytes also rule out duplicate fields.
pub(super) fn dimension_probe(model: &serde_json::Value, body: &[u8]) -> bool {
    #[derive(serde::Serialize)]
    struct Probe<'a> {
        model: &'a str,
        input: &'static str,
    }
    let Some(model) = model
        .as_str()
        .filter(|s| !s.trim().is_empty() && s.chars().count() <= 256)
    else {
        return false;
    };
    serde_json::to_vec(&Probe {
        model,
        input: DIMENSION_INPUT,
    })
    .is_ok_and(|fixed| fixed == body)
}

impl Replica {
    pub(super) fn chat_route(
        &self,
        caller: &super::permit::Turn,
        call: &serde_json::Value,
        grant: &serde_json::Value,
    ) -> Option<super::Route> {
        if grant.as_object()?.len() != 2 || grant["reservation_id"].as_str()?.trim().is_empty() {
            return None;
        }
        let permit = self.permits.chat(caller, call, &grant["local"]).ok()?;
        let mut headers = HeaderMap::new();
        let mut auth = header::HeaderValue::from_str(&format!("Bearer {permit}")).ok()?;
        auth.set_sensitive(true);
        headers.insert(header::AUTHORIZATION, auth);
        let mut replica = header::HeaderValue::from_str(&self.token).ok()?;
        replica.set_sensitive(true);
        headers.insert("x-linnex-replica", replica);
        Some(super::Route {
            adapter: Adapter::OpenaiCompatible,
            url: format!("{}/v1/chat/completions", self.base),
            headers,
            egress: Egress::Direct,
            needs_usd: false,
            free_pool: false,
            can_replace_proxy: false,
            direct_backup: false,
        })
    }

    pub(super) fn configured(
        callers: Option<linnex_capabilities::Verifier>,
    ) -> Result<Option<Self>, &'static str> {
        let Ok(base) = env::var("ROUTER_INFERENCE_URL") else {
            return Ok(None);
        };
        let token = env::var("ROUTER_INFERENCE_TOKEN").map_err(|_| "Missing Inference identity")?;
        let local = base
            .strip_prefix("http://127.0.0.1:")
            .and_then(|port| port.parse::<u16>().ok())
            .is_some_and(|port| port != 0);
        if (!local && base != "http://inference:8014")
            || token.len() < 32
            || !token.bytes().all(|b| b.is_ascii_graphic())
        {
            return Err("Invalid Inference configuration");
        }
        let key = |name| env::var(name).map_err(|_| "Missing Router permit configuration");
        let permits = super::permit::Permits::new(
            &key("ROUTER_PERMIT_PRIVATE_KEY")?,
            &key("ROUTER_PERMIT_PUBLIC_KEY")?,
            callers.ok_or("Missing Router intent key")?,
            &key("ROUTER_WARMUP_PUBLIC_KEY")?,
        )?;
        Ok(Some(Self {
            base,
            token,
            permits,
        }))
    }
}

/// A warmup reaches the replica through its Service, which may have no endpoints yet.
pub(super) async fn ready(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    if g.drain.stopping.is_cancelled() {
        return Err(super::DRAINING);
    }
    let replica = g.replica.as_ref().ok_or(NO_ROUTE)?;
    let response = g
        .transport
        .direct()
        .get(format!("{}/health", replica.base))
        .timeout(Duration::from_secs(2))
        .send()
        .await
        .map_err(|_| NO_ROUTE)?;
    if response.status() == StatusCode::OK && !g.drain.stopping.is_cancelled() {
        Ok(StatusCode::OK)
    } else {
        Err(NO_ROUTE)
    }
}

struct Prepared<'a> {
    request: reqwest::RequestBuilder,
    attempt: &'a str,
    text_operation: Option<(Operation, Adapter, &'a str)>,
}

fn destination(target: &serde_json::Value) -> Result<(&str, Egress), Failure> {
    let binding = &target["destination"];
    if target.get("endpoint").is_some() || target.get("egress").is_some() {
        return Err(NO_ROUTE);
    }
    let endpoint = binding["endpoint"]
        .as_str()
        .filter(|s| super::trusted_url(s))
        .ok_or(NO_ROUTE)?;
    let route = serde_json::from_value(binding["egress"].clone()).map_err(|_| NO_ROUTE)?;
    Ok((endpoint, route))
}

fn alternate(target: &serde_json::Value, primary: &Egress) -> Result<Option<Egress>, Failure> {
    replacement(
        target.get("alternate"),
        primary,
        target["direct_backup"] == true,
    )
}

fn replacement(
    value: Option<&serde_json::Value>,
    primary: &Egress,
    direct_backup: bool,
) -> Result<Option<Egress>, Failure> {
    let Some(value) = value else {
        return Ok(None);
    };
    let route: Egress = serde_json::from_value(value.clone()).map_err(|_| NO_ROUTE)?;
    if !route.can_replace(primary, direct_backup) {
        return Err(NO_ROUTE);
    }
    Ok(Some(route))
}

fn prepare<'a>(
    g: &Shared,
    method: &str,
    mime: &str,
    body: Bytes,
    grant: &'a serde_json::Value,
    local_permit: Option<&str>,
    replacement: Option<Egress>,
) -> Result<Prepared<'a>, Failure> {
    let attempt = grant["attempt"].as_str().ok_or(NO_ROUTE)?;
    let external = grant.get("external");
    let mut body = body;
    let mut text_operation = None;
    let request = if let Some(target) = external {
        let probe = target.get("probe").and_then(|v| v.as_str());
        if grant["operation_id"].is_string() == probe.is_some()
            || probe.is_some() && method != "embeddings"
            || !matches!(
                method,
                "audio/speech" | "audio/transcriptions" | "embeddings" | "rerank"
            )
        {
            return Err(NO_ROUTE);
        }
        let (endpoint, route) = destination(target)?;
        let authorization = target["authorization"]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or(NO_ROUTE)?;
        let client = g
            .transport
            .for_route(replacement.unwrap_or(route), endpoint)
            .ok_or(NO_ROUTE)?;
        let mut request = client.post(endpoint);
        if let Some(extra) = target.get("headers") {
            for (key, value) in extra.as_object().ok_or(NO_ROUTE)? {
                request = request.header(key, value.as_str().ok_or(NO_ROUTE)?);
            }
        }
        if let Some(format) = probe {
            let model = target["model"].as_str().ok_or(NO_ROUTE)?;
            let payload = match format {
                "embeddings" => json!({"model": model, "input": DIMENSION_INPUT}),
                "feature-extraction" => json!({"inputs": DIMENSION_INPUT}),
                _ => return Err(NO_ROUTE),
            };
            body = serde_json::to_vec(&payload).map_err(|_| INVALID)?.into();
            request.bearer_auth(authorization.strip_prefix("Bearer ").ok_or(NO_ROUTE)?)
        } else if matches!(method, "embeddings" | "rerank") {
            let adapter: Adapter =
                serde_json::from_value(target["adapter"].clone()).map_err(|_| NO_ROUTE)?;
            let model = target["model"].as_str().ok_or(NO_ROUTE)?;
            let mut data: serde_json::Value = serde_json::from_slice(&body).map_err(|_| INVALID)?;
            if data["model"] != model {
                return Err(INVALID);
            }
            let (operation, _) =
                Operation::parse(method, &HeaderMap::new(), &mut data, false).ok_or(INVALID)?;
            let (headers, _) = operation
                .bind(
                    adapter,
                    &Credential::Authorization(authorization.to_owned()),
                    method,
                    model,
                    &mut data,
                )
                .ok_or(NO_ROUTE)?;
            text_operation = Some((operation, adapter, model));
            body = serde_json::to_vec(&data).map_err(|_| INVALID)?.into();
            request.headers(headers)
        } else {
            let mut value = header::HeaderValue::from_str(authorization).map_err(|_| NO_ROUTE)?;
            value.set_sensitive(true);
            request.header(header::AUTHORIZATION, value)
        }
    } else {
        let replica = g.replica.as_ref().ok_or(NO_ROUTE)?;
        let permit = local_permit.ok_or(NO_ROUTE)?;
        g.transport
            .direct()
            .post(format!("{}/v1/{}", replica.base, method))
            .timeout(Duration::from_secs(300))
            .bearer_auth(permit)
            .header("x-linnex-replica", &replica.token)
    };
    let request = request.header(header::CONTENT_TYPE, mime).body(body);
    Ok(Prepared {
        request,
        attempt,
        text_operation,
    })
}

// The deadline covers both headers and the last byte. A successful GET with
// a stalled body must not be reported as a model operation of unknown outcome.
enum CatalogReply {
    Data(Vec<u8>),
    Rejected(reqwest::Response),
}

async fn catalog_get(
    request: reqwest::RequestBuilder,
    deadline: Duration,
) -> Result<CatalogReply, Failure> {
    let timeout = Failure::provider(StatusCode::GATEWAY_TIMEOUT);
    tokio::time::timeout(deadline, async {
        let (response, sample) = send_upstream(request).await;
        if connect_failed_before_send(&response, sample) {
            return Err(NO_ROUTE);
        }
        let response = response.map_err(|err| if err.is_timeout() { timeout } else { UNKNOWN })?;
        if response.status() != StatusCode::OK {
            return Ok(CatalogReply::Rejected(response));
        }
        let body = read_body(response)
            .await
            .filter(|body| !body.is_empty())
            .ok_or(UNKNOWN)?;
        Ok(CatalogReply::Data(body))
    })
    .await
    .map_err(|_| timeout)?
}

/// Metadata is a read-only system operation. No client headers, URL or request
/// bytes are forwarded. Only control can authorize an alternate network path.
async fn catalog(g: &Shared, grant: &serde_json::Value) -> Result<Response, Failure> {
    let target = &grant["catalog"];
    let attempt = grant["attempt"].as_str().ok_or(NO_ROUTE)?;
    let (endpoint, mut route) = destination(target)?;
    let query = target["query"]
        .as_str()
        .filter(|s| !s.contains('#') && s.is_ascii() && !s.bytes().any(|b| b.is_ascii_control()))
        .ok_or(NO_ROUTE)?;
    let url = if query.is_empty() {
        endpoint.to_owned()
    } else {
        format!("{endpoint}?{query}")
    };
    let mut headers = HeaderMap::new();
    for (name, value) in target["headers"].as_object().ok_or(NO_ROUTE)? {
        if !matches!(
            name.as_str(),
            "authorization" | "http-referer" | "x-title" | "x-folder-id"
        ) {
            return Err(NO_ROUTE);
        }
        let field = header::HeaderName::from_bytes(name.as_bytes()).map_err(|_| NO_ROUTE)?;
        let mut value =
            header::HeaderValue::from_str(value.as_str().ok_or(NO_ROUTE)?).map_err(|_| NO_ROUTE)?;
        value.set_sensitive(true);
        headers.insert(field, value);
    }
    let mut profile = Catalog::from_grant(target).ok_or(NO_ROUTE)?;
    if let Catalog::Balance(account) = &profile
        && let Some(field) = account.key_header()
    {
        let bearer = headers.remove(header::AUTHORIZATION).ok_or(NO_ROUTE)?;
        let key = bearer
            .to_str()
            .ok()
            .and_then(|v| v.strip_prefix("Bearer "))
            .ok_or(NO_ROUTE)?;
        let mut value = header::HeaderValue::from_str(key).map_err(|_| NO_ROUTE)?;
        value.set_sensitive(true);
        headers.insert(field, value);
    }
    let mut alternate = alternate(target, &route)?;
    let mut connect_backup = match (&route, &alternate, target.get("connect_backup")) {
        (_, _, None) => None,
        (Egress::Direct, Some(proxy), backup) => replacement(backup, proxy, false)?,
        _ => return Err(NO_ROUTE),
    };
    // One retry budget for the entire snapshot. Continuations stay on the
    // granted origin. Never follow a URL supplied by the upstream.
    let mut cursor = None;
    let mut retry = 0;
    let deadline = tokio::time::Instant::now() + Duration::from_secs(95);
    while retry < 3 {
        let client = g
            .transport
            .for_route(route.clone(), endpoint)
            .ok_or(NO_ROUTE)?;
        let request = client
            .get(&url)
            .headers(headers.clone())
            .header(header::ACCEPT, "application/json");
        let request = match &cursor {
            Some(after) => request.query(&[("after", after)]),
            None => request,
        };
        let remaining = deadline.saturating_duration_since(tokio::time::Instant::now());
        if remaining.is_zero() {
            return Err(Failure::provider(StatusCode::GATEWAY_TIMEOUT));
        }
        g.metrics.attempts.inc();
        let result = catalog_get(request, remaining.min(Duration::from_secs(30))).await;
        let response = match result {
            Ok(CatalogReply::Data(body)) => {
                let body = match profile.normalize(body) {
                    Some(Page::After(after)) => {
                        cursor = Some(after);
                        continue;
                    }
                    Some(Page::Complete(bytes)) => bytes,
                    None => return Err(Failure::provider(StatusCode::BAD_GATEWAY)),
                };
                return Ok((
                    [
                        ("x-linnex-attempt", attempt),
                        ("cache-control", "no-store"),
                        ("content-type", "application/json"),
                    ],
                    body,
                )
                    .into_response());
            }
            Ok(CatalogReply::Rejected(response)) => Ok(response),
            Err(error) => Err(error),
        };
        // A provider's HTTP decision never authorizes a different network path.
        let next = match (&response, retry) {
            (
                Err(Failure {
                    code: "egress_unavailable",
                    ..
                }),
                0,
            ) => alternate.take(),
            (
                Err(Failure {
                    code: "egress_unavailable",
                    ..
                }),
                1,
            ) if route != Egress::Direct => connect_backup.take(),
            _ => None,
        };
        if let Some(next) = next {
            route = next;
            retry += 1;
            g.metrics.replacements.inc();
            continue;
        }
        // A read timeout may follow received headers. Retry this idempotent GET
        // on the same path only, even when control supplied a connect backup.
        let transient = match &response {
            Err(Failure {
                code: "upstream_timeout",
                ..
            }) => true,
            Ok(reply) => matches!(reply.status().as_u16(), 408 | 502 | 503 | 504),
            _ => false,
        };
        if transient && retry == 0 {
            let wait = response
                .as_ref()
                .ok()
                .and_then(|reply| reply.headers().get(header::RETRY_AFTER))
                .and_then(|v| v.to_str().ok())
                .and_then(|v| v.parse::<u64>().ok())
                .unwrap_or(0)
                .clamp(1 + retry, 5);
            drop(response);
            tokio::time::sleep(Duration::from_secs(wait)).await;
            retry += 1;
            continue;
        }
        let status = response?.status();
        if status.is_client_error() || status.is_server_error() {
            return Err(Failure::new(status, "provider_rejected"));
        }
        return Err(UNKNOWN);
    }
    Err(NO_ROUTE)
}

pub(super) async fn execute(
    State(g): State<Shared>,
    axum::Extension(context): axum::Extension<RequestContext>,
    Path(method): Path<String>,
    headers: HeaderMap,
    body: Bytes,
) -> Result<Response, Failure> {
    let mime = headers
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .ok_or(INVALID)?;
    let valid = match method.as_str() {
        "audio/transcriptions" | "audio/vad" => mime.starts_with("multipart/form-data; boundary="),
        "chat/completions" | "embeddings" | "rerank" | "audio/speech" | "models" | "balance" => {
            mime == "application/json"
        }
        _ => false,
    };
    if !valid || headers.get_all(header::CONTENT_TYPE).iter().count() != 1 {
        return Err(INVALID);
    }
    let digest = linnex_capabilities::inference_digest(mime, &body);
    let (grant, local_permit) =
        super::permit::admit(&g, &context, &headers, &method, &digest, &body).await?;
    if grant.get("catalog").is_some() {
        return catalog(&g, &grant).await;
    }
    if let Some(cache) = grant.get("cache") {
        return Ok((
            [(header::CACHE_CONTROL, "no-store")],
            axum::Json(cache.clone()),
        )
            .into_response());
    }
    let mut receipt = grant["operation_id"]
        .as_str()
        .map(|id| Receipt::start(g.clone(), context, id.to_owned(), false));
    let external = grant.get("external");
    let mut replacement = None;
    let (sent, sample, attempt, text_operation) = loop {
        let replacing = replacement.is_some();
        let Prepared {
            request,
            attempt,
            text_operation,
        } = match prepare(
            &g,
            &method,
            mime,
            body.clone(),
            &grant,
            local_permit.as_deref(),
            replacement.take(),
        ) {
            Ok(prepared) => prepared,
            Err(error) => {
                if let Some(receipt) = receipt {
                    receipt.finish(Outcome::Rejected).await?;
                }
                return Err(error);
            }
        };
        g.metrics.attempts.inc();
        let (sent, sample) = send_upstream(request).await;
        if !replacing
            && connect_failed_before_send(&sent, sample)
            && let Some(target) = external
            && let Some(next) = alternate(target, &destination(target)?.1)?
        {
            replacement = Some(next);
            if let Some(active) = &mut receipt {
                active.attempt = Some(super::control::ProxyAttempt::Replacement);
            }
            g.metrics.replacements.inc();
            continue;
        }
        break (sent, sample, attempt, text_operation);
    };
    if let Some(active) = &mut receipt {
        active.proxy_connection = sample;
    }
    if connect_failed_before_send(&sent, sample)
        || sent.as_ref().is_err_and(reqwest::Error::is_builder)
    {
        if let Some(receipt) = receipt {
            receipt.finish(Outcome::Rejected).await?;
        }
        return Err(NO_ROUTE);
    }
    let result = sent.map_err(|_| UNKNOWN)?;
    let status = result.status();
    if status != StatusCode::OK {
        if let Some(receipt) = receipt
            && (matches!(
                status,
                StatusCode::BAD_REQUEST | StatusCode::UNPROCESSABLE_ENTITY | StatusCode::FORBIDDEN
            ) || external.is_none()
                && result
                    .headers()
                    .get("x-linnex-dispatch")
                    .is_some_and(|v| v == "rejected"))
        {
            receipt.finish(Outcome::Rejected).await?;
        }
        return Err(match status {
            StatusCode::FORBIDDEN
                if external.is_none()
                    && method == "embeddings"
                    && grant.get("operation_id").is_none() =>
            {
                super::DENIED
            }
            StatusCode::BAD_REQUEST | StatusCode::UNPROCESSABLE_ENTITY => INVALID,
            StatusCode::SERVICE_UNAVAILABLE | StatusCode::TOO_MANY_REQUESTS => NO_ROUTE,
            _ => UNKNOWN,
        });
    }
    let content = result
        .headers()
        .get(header::CONTENT_TYPE)
        .cloned()
        .ok_or(UNKNOWN)?;
    if external.is_none() && receipt.is_some() {
        g.metrics.observe_replica(&method, result.headers());
    }
    let units = if let Some(target) = external {
        target["units"].as_u64()
    } else {
        result
            .headers()
            .get("x-linnex-inference-units")
            .and_then(|n| n.to_str().ok()?.parse::<u64>().ok())
    };
    let mut response = read_body(result)
        .await
        .filter(|body| !body.is_empty())
        .ok_or(UNKNOWN)?;
    if let Some((operation, adapter, model)) = text_operation {
        let mut data = serde_json::from_slice(&response).map_err(|_| UNKNOWN)?;
        operation
            .finish(adapter, &mut data, model, &mut None)
            .ok_or(UNKNOWN)?;
        response = serde_json::to_vec(&data).map_err(|_| UNKNOWN)?;
    } else if external.is_some() && receipt.is_some() {
        let mime = content.to_str().map_err(|_| UNKNOWN)?;
        match method.as_str() {
            "audio/speech" if crate::providers::media::audio_response_type(mime).is_some() => {}
            "audio/transcriptions" => {
                let text = std::str::from_utf8(&response).map_err(|_| UNKNOWN)?.trim();
                if text.is_empty() || text.starts_with('<') {
                    return Err(UNKNOWN);
                }
                if mime.starts_with("application/json") || text.starts_with(['{', '[']) {
                    let data: serde_json::Value =
                        serde_json::from_str(text).map_err(|_| UNKNOWN)?;
                    if !data["error"].is_null()
                        || !data["errors"].is_null()
                        || !data["text"]
                            .as_str()
                            .or_else(|| data.as_str())
                            .is_some_and(|s| !s.trim().is_empty())
                    {
                        return Err(UNKNOWN);
                    }
                } else if !mime.starts_with("text/plain") {
                    return Err(UNKNOWN);
                }
            }
            _ => return Err(UNKNOWN),
        }
    }
    if let Some(receipt) = receipt {
        receipt.complete_inference(units.ok_or(UNKNOWN)?).await?;
    }
    Ok((
        [(header::CONTENT_TYPE, content)],
        [("x-linnex-attempt", attempt), ("cache-control", "no-store")],
        response,
    )
        .into_response())
}

pub(super) async fn vad_stream(
    State(g): State<Shared>,
    axum::Extension(context): axum::Extension<RequestContext>,
    headers: HeaderMap,
    upgrade: axum::extract::WebSocketUpgrade,
) -> Result<Response, Failure> {
    use axum::extract::ws::Message;
    use futures_util::{SinkExt, StreamExt};
    use tokio::time::timeout;
    use tokio_tungstenite::tungstenite::{Message as Frame, client::IntoClientRequest};

    let replica = g.replica.as_ref().ok_or(NO_ROUTE)?;
    let digest = linnex_capabilities::inference_digest("application/octet-stream", b"");
    let (grant, permit) =
        super::permit::admit(&g, &context, &headers, "audio/vad/stream", &digest, b"").await?;
    let permit = permit.ok_or(NO_ROUTE)?;
    let id = grant["operation_id"].as_str().ok_or(NO_ROUTE)?;
    let receipt = Receipt::start(g.clone(), context, id.to_owned(), false);
    let address = format!(
        "{}/v1/audio/vad/stream",
        replica.base.replacen("http:", "ws:", 1)
    );
    let mut req = address.into_client_request().map_err(|_| NO_ROUTE)?;
    req.headers_mut().insert(
        "x-linnex-replica",
        replica.token.parse().map_err(|_| NO_ROUTE)?,
    );
    req.headers_mut().insert(
        header::AUTHORIZATION,
        format!("Bearer {permit}").parse().map_err(|_| NO_ROUTE)?,
    );
    let (mut upstream, _) = timeout(
        Duration::from_secs(8),
        tokio_tungstenite::connect_async(req),
    )
    .await
    .map_err(|_| NO_ROUTE)?
    .map_err(|_| NO_ROUTE)?;
    Ok(upgrade
        .max_message_size(1033)
        .on_upgrade(move |mut client| async move {
            let mut closed = false;
            loop {
                let received = tokio::select! {
                    biased;
                    _ = g.drain.stopping.cancelled() => break,
                    result = timeout(Duration::from_secs(60), client.recv()) => result,
                };
                let Ok(Some(Ok(frame))) = received else { break };
                let bytes = match frame {
                    Message::Binary(bytes) if matches!(bytes.len(), 521 | 1033) => bytes,
                    Message::Ping(_) | Message::Pong(_) => continue,
                    Message::Close(_) => {
                        closed = true;
                        break;
                    }
                    _ => break,
                };
                let response = timeout(Duration::from_secs(5), async {
                    upstream.send(Frame::Binary(bytes)).await.ok()?;
                    while let Some(Ok(frame)) = upstream.next().await {
                        match frame {
                            Frame::Binary(bytes) if bytes.len() == 12 => return Some(bytes),
                            Frame::Ping(_) | Frame::Pong(_) => continue,
                            _ => break,
                        }
                    }
                    None
                })
                .await;
                let Ok(Some(bytes)) = response else {
                    break;
                };
                if !matches!(
                    timeout(Duration::from_secs(5), client.send(Message::Binary(bytes))).await,
                    Ok(Ok(()))
                ) {
                    break;
                }
            }
            if closed {
                let _ = receipt.complete_inference(1).await;
            } else {
                let _ = receipt.finish(Outcome::Unknown).await;
            }
            let _ = upstream.close(None).await;
            let _ = client.send(Message::Close(None)).await;
        }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    #[test]
    fn external_destination_requires_one_complete_route() {
        let endpoint = "https://models.example/v1";
        let binding = json!({"endpoint":endpoint, "egress":{"kind":"direct"}});
        assert!(matches!(
            destination(&json!({"destination":binding})),
            Ok((_, Egress::Direct))
        ));
        for invalid in [
            json!({"endpoint":endpoint}),
            json!({"endpoint":endpoint, "destination":binding}),
            json!({"destination":{"endpoint":endpoint}}),
            json!({"destination":{"endpoint":endpoint,"egress":{"kind":"proxy"}}}),
            json!({"destination":{"endpoint":endpoint,"egress":{"kind":"other"}}}),
        ] {
            assert!(destination(&invalid).is_err());
        }
    }

    #[test]
    fn direct_alternate_requires_an_explicit_proxy_first_grant() {
        let proxy = Egress::Proxy {
            url: "https://proxy.example".into(),
            auth: None,
            connect_only: false,
        };
        let mut grant = json!({"alternate":{"kind":"direct"}});
        assert!(alternate(&grant, &proxy).is_err());
        grant["direct_backup"] = json!(true);
        assert!(matches!(
            alternate(&grant, &proxy),
            Ok(Some(Egress::Direct))
        ));
        assert!(alternate(&grant, &Egress::Direct).is_err());
        grant["alternate"] = json!({"kind":"proxy","url":"https://other.example"});
        assert!(alternate(&grant, &proxy).is_err());
    }

    #[tokio::test]
    async fn catalog_deadline_covers_a_partial_body() {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let endpoint = format!("http://{}/models", listener.local_addr().unwrap());
        let request = reqwest::Client::builder()
            .no_proxy()
            .build()
            .unwrap()
            .get(endpoint);
        let (ready, headers) = tokio::sync::oneshot::channel();
        let provider = tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut buf = [0; 1024];
            assert!(socket.read(&mut buf).await.unwrap() > 0);
            socket
                .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n[")
                .await
                .unwrap();
            ready.send(()).unwrap();
            std::future::pending::<()>().await;
        });
        let reply = catalog_get(request, Duration::from_secs(1)).await;
        provider.abort();
        headers.await.unwrap();
        assert!(matches!(
            reply,
            Err(Failure {
                status: StatusCode::BAD_GATEWAY,
                code: "upstream_timeout",
                ..
            })
        ));
    }
}
