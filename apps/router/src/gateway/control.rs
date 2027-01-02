//! Only control requests can carry the service token. Bind every outcome to one operation.
use super::identity::Publication;
use super::plan::Execution;
use super::{Failure, Gateway, NO_ROUTE, Shared, UNAUTHORIZED, UNAVAILABLE, recovery::Stored};
use crate::{
    transport::{read_body, read_bounded},
    usage::Usage,
};
use axum::{
    extract::State,
    http::{HeaderMap, StatusCode, header},
};
use serde::Serialize;
use serde_json::{Value, json};
use std::time::Duration;

#[derive(Serialize)]
#[serde(untagged)]
pub(super) enum ProviderUsage<'a> {
    Tokens(&'a Usage),
    Image { cost: serde_json::Number },
}

pub(super) struct Report<'a> {
    pub usage: Option<ProviderUsage<'a>>,
    pub proxy_connection: Option<crate::transport::ConnectionSample>,
    pub attempt: Option<ProxyAttempt>,
    pub inference_units: Option<u64>,
    pub direct: Option<super::settlement::SettlementGrant>,
}

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Outcome {
    Completed,
    Rejected,
    #[serde(skip)]
    RateLimited(u32),
    Unknown,
}

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum ProxyAttempt {
    NotSent,
    Replacement,
}

pub(super) fn bearer(headers: &HeaderMap) -> Result<&str, Failure> {
    let mut values = headers.get_all(header::AUTHORIZATION).iter();
    let token = values
        .next()
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
        .filter(|v| !v.is_empty() && v.bytes().all(|c| c.is_ascii_graphic()))
        .ok_or(UNAUTHORIZED)?;
    if values.next().is_some() {
        return Err(UNAUTHORIZED);
    }
    Ok(token)
}

impl Gateway {
    fn control_request(&self, method: &str) -> Result<reqwest::RequestBuilder, Failure> {
        let control = self.control.as_ref().ok_or(UNAVAILABLE)?;
        Ok(self
            .transport
            .direct()
            .post(format!("{}/{}", control.url, method))
            .timeout(Duration::from_secs(5))
            .header("x-linnex-service", &control.token))
    }

    pub(super) async fn control(
        &self,
        method: &str,
        headers: Option<&HeaderMap>,
        data: &Value,
    ) -> Result<Value, Failure> {
        self.control_decision(method, headers, data, None)
            .await
            .map(|(reply, _)| reply)
    }

    pub(super) async fn control_decision(
        &self,
        method: &str,
        headers: Option<&HeaderMap>,
        data: &Value,
        turn: Option<&super::permit::Turn>,
    ) -> Result<(Value, Option<Execution>), Failure> {
        if self.drain.stopping.is_cancelled() && matches!(method, "admit" | "inference") {
            return Err(super::DRAINING);
        }
        if self
            .identity
            .as_ref()
            .is_some_and(super::identity::Identity::local_only)
            && turn.and_then(super::permit::Turn::free_provider) != Some("inference")
        {
            return Err(NO_ROUTE);
        }
        let token = headers.map(bearer).transpose()?;
        // Start after local validation. Drop covers cancellation, timeout and body errors.
        let _timer = match method {
            "admit" => Some(self.metrics.admissions.start_timer()),
            "catalog" => Some(self.metrics.catalogs.start_timer()),
            "inference" => Some(self.metrics.inference_admissions.start_timer()),
            "reconnect" => Some(self.metrics.reconnects.start_timer()),
            _ => None,
        };
        if let Some(turn) = turn
            && let Some(reader) = self.identity.as_ref()
            && reader.published_turn()
        {
            if method != "admit" {
                return Err(super::DENIED);
            }
            if turn.free_provider() == Some("inference") && self.replica.is_none() {
                return Err(NO_ROUTE);
            }
            let store = self.recovery.as_ref().ok_or(UNAVAILABLE)?;
            let (route, plan) = reader.admit_turn(turn, data, store, &self.metrics).await?;
            return Ok((route, Some(plan)));
        }
        let mut expected = None;
        let mut req;
        if let Some(secret) = token.filter(|s| s.starts_with("lnxr_")) {
            if !matches!(method, "admit" | "reconnect" | "catalog") {
                return Err(UNAUTHORIZED);
            }
            let identity = self.identity.as_ref().ok_or(UNAVAILABLE)?;
            let (permission, decision) = identity
                .authorize(
                    secret,
                    method,
                    data,
                    (method == "admit").then_some(&self.metrics),
                    self.recovery.as_ref(),
                )
                .await?;
            let signed = match permission {
                super::identity::Permission::Granted(route) => {
                    return Ok((route, decision.map(Execution::Provider)));
                }
                super::identity::Permission::Signed(signed) => signed,
            };
            expected = decision.map(Execution::Provider);
            req = self
                .control_request(method)?
                .header(header::AUTHORIZATION, "Linnex-Identity")
                .json(&signed);
        } else {
            req = self.control_request(method)?;
            if let Some(secret) = token {
                req = req.bearer_auth(secret);
            }
            req = req.json(data);
        }
        let result = req.send().await.map_err(|_| UNAVAILABLE)?;
        if method == "admit"
            && let Some(timing) = result
                .headers()
                .get("server-timing")
                .and_then(|v| v.to_str().ok())
        {
            self.metrics.observe_admission(timing);
        }
        match result.status() {
            StatusCode::OK => {
                let body = read_body(result).await.ok_or(UNAVAILABLE)?;
                serde_json::from_slice(&body)
                    .map(|reply| (reply, expected))
                    .map_err(|_| UNAVAILABLE)
            }
            _ if headers.is_none() => Err(UNAVAILABLE),
            StatusCode::UNAUTHORIZED => Err(UNAUTHORIZED),
            status @ (StatusCode::BAD_REQUEST
            | StatusCode::CONFLICT
            | StatusCode::PAYMENT_REQUIRED
            | StatusCode::TOO_MANY_REQUESTS
            | StatusCode::SERVICE_UNAVAILABLE)
                if matches!(method, "admit" | "inference")
                    || (method == "reconnect" && status == StatusCode::SERVICE_UNAVAILABLE) =>
            {
                let retry_after = result
                    .headers()
                    .get(header::RETRY_AFTER)
                    .and_then(|value| value.to_str().ok())
                    .and_then(|value| value.parse::<u32>().ok())
                    .filter(|seconds| (1..=86400).contains(seconds));
                let diagnostic = crate::transport::read_bounded(result, 1024)
                    .await
                    .and_then(|body| serde_json::from_slice::<Value>(&body).ok());
                let code = diagnostic.as_ref().and_then(|body| body["code"].as_str());
                let public = match (status, code) {
                    (StatusCode::BAD_REQUEST, Some("unsupported_route_profile")) => {
                        "unsupported_route_profile"
                    }
                    (StatusCode::BAD_REQUEST, Some("unsupported_image_parameter")) => {
                        "unsupported_image_parameter"
                    }
                    (StatusCode::BAD_REQUEST, Some("image_edge_too_short")) => {
                        "image_edge_too_short"
                    }
                    (StatusCode::BAD_REQUEST, Some("image_pixel_limit_exceeded")) => {
                        "image_pixel_limit_exceeded"
                    }
                    (StatusCode::BAD_REQUEST, _) => return Err(UNAVAILABLE),
                    (StatusCode::SERVICE_UNAVAILABLE, Some("egress_unavailable")) => {
                        return Err(NO_ROUTE);
                    }
                    (StatusCode::SERVICE_UNAVAILABLE, _) => return Err(UNAVAILABLE),
                    (StatusCode::CONFLICT, Some("operation_already_admitted")) => {
                        "operation_already_admitted"
                    }
                    (StatusCode::CONFLICT, _) => "operation_conflict",
                    (StatusCode::TOO_MANY_REQUESTS, Some("project_byok_quota_exceeded")) => {
                        "project_byok_quota_exceeded"
                    }
                    (StatusCode::TOO_MANY_REQUESTS, Some("free_quota_exceeded")) => {
                        "free_quota_exceeded"
                    }
                    (StatusCode::TOO_MANY_REQUESTS, _) => "rate_limited",
                    (_, Some("project_daily_limit_exceeded")) => "project_daily_limit_exceeded",
                    (_, Some("company_budget_exceeded")) => "company_budget_exceeded",
                    (_, Some("key_daily_limit_exceeded")) => "key_daily_limit_exceeded",
                    _ => "insufficient_balance",
                };
                let mut failure = Failure::new(status, public);
                if public == "free_quota_exceeded" {
                    failure.retry_after = retry_after;
                }
                Err(failure)
            }
            StatusCode::FORBIDDEN => Err(super::DENIED),
            StatusCode::TOO_MANY_REQUESTS => {
                Err(Failure::new(StatusCode::TOO_MANY_REQUESTS, "rate_limited"))
            }
            // A missing internal endpoint is a deployment failure. Catalog lookup owns model 404s.
            _ => Err(UNAVAILABLE),
        }
    }

    pub(super) async fn finish(
        &self,
        id: &str,
        outcome: Outcome,
        report: Report<'_>,
    ) -> Result<(), Failure> {
        let Report {
            usage,
            proxy_connection,
            attempt,
            inference_units,
            direct,
        } = report;
        let mut payload = match outcome {
            Outcome::RateLimited(delay) => json!({
                "operation_id":id, "outcome":Outcome::Rejected, "usage":usage, "provider_retry_after":delay
            }),
            _ => json!({"operation_id":id,"outcome":outcome,"usage":usage}),
        };
        if let Some(units) = inference_units {
            payload["inference_units"] = json!(units);
        }
        if let Some(attempt) = attempt {
            payload["proxy_attempt"] = json!(attempt);
        }
        match proxy_connection {
            Some(crate::transport::ConnectionSample::Established(duration)) => {
                payload["proxy_connect_us"] = json!(duration.as_micros());
            }
            Some(crate::transport::ConnectionSample::Failed) => {
                payload["proxy_connect_failed"] = json!(true);
            }
            Some(crate::transport::ConnectionSample::DirectFailed) | None => {}
        }
        if let Some(grant) = &direct {
            grant.normalize_usage(&mut payload);
        }
        let settlement = match (&self.recovery, &direct) {
            (Some(store), Some(grant)) => Some((store, grant.command(&payload)?)),
            _ => None,
        };
        let wire = axum::body::Bytes::from(serde_json::to_vec(&payload).map_err(|_| UNAVAILABLE)?);
        self.confirm_receipt(id, wire, settlement).await
    }

    async fn confirm_receipt(
        &self,
        id: &str,
        wire: axum::body::Bytes,
        settlement: Option<(&super::recovery::Recovery, super::settlement::Command<'_>)>,
    ) -> Result<(), Failure> {
        // Keep one bounded foreground budget, including stalled response bodies.
        // A lost ACK always retries the same command with the original bytes.
        let mut pending = false;
        const FOREGROUND_SECONDS: i32 = 5;
        let result = tokio::time::timeout(Duration::from_secs(FOREGROUND_SECONDS as u64), async {
            for (delay_ms, budget_ms) in [(0, 1800), (60, 1500), (240, 1400)] {
                if delay_ms != 0 {
                    tokio::time::sleep(Duration::from_millis(delay_ms)).await;
                    self.metrics.confirmation_retries.inc();
                }
                let budget = Duration::from_millis(budget_ms);
                let ack = if let Some((store, command)) = &settlement {
                    store
                        .finish_published(id, &wire, command, budget, &self.metrics)
                        .await
                } else {
                    self.submit_wire(id, wire.clone(), budget).await
                };
                if !matches!(ack, Ack::Transient) {
                    return ack;
                }
                if delay_ms == 0
                    && let Some(store) = &self.recovery
                {
                    match store
                        .confirm_or_defer(id, &wire, FOREGROUND_SECONDS + 1, &self.metrics)
                        .await
                    {
                        Stored::Recorded => return Ack::Recorded,
                        Stored::Refused => return Ack::Refused,
                        Stored::Pending => {
                            pending = true;
                            self.metrics.deferred.inc();
                        }
                        Stored::Unavailable => {}
                    }
                }
            }
            Ack::Transient
        })
        .await
        .unwrap_or(Ack::Transient);
        if matches!(result, Ack::Recorded) {
            return Ok(());
        }
        let Some(store) = &self.recovery else {
            return Err(UNAVAILABLE);
        };
        let confirmation = async {
            // A retry can commit and lose its ACK too. Extend a pending lease first
            // so that a later Retry-After also holds if the final probe times out.
            if pending && !matches!(result, Ack::Transient) {
                store
                    .apply_backoff(id, 0, false, &result, &self.metrics)
                    .await;
            }
            let delay = match result {
                Ack::Refused => return false,
                Ack::Delayed(seconds) => seconds,
                _ => FOREGROUND_SECONDS,
            };
            match store
                .confirm_or_defer(id, &wire, delay, &self.metrics)
                .await
            {
                Stored::Recorded => true,
                Stored::Pending if !pending => {
                    self.metrics.deferred.inc();
                    false
                }
                _ => false,
            }
        };
        if tokio::time::timeout(super::storage::LIMIT, confirmation)
            .await
            .unwrap_or(false)
        {
            return Ok(());
        }
        // Durable evidence is not a successful charge. Never emit a success marker on this path.
        Err(UNAVAILABLE)
    }

    pub(super) async fn submit_wire(
        &self,
        id: &str,
        body: axum::body::Bytes,
        budget: Duration,
    ) -> Ack {
        let Ok(request) = self.control_request("finish") else {
            return Ack::Transient;
        };
        let request = request
            .header(header::CONTENT_TYPE, "application/json")
            .body(body)
            .timeout(budget);
        let Ok(result) = request.send().await else {
            return Ack::Transient;
        };
        match result.status() {
            StatusCode::OK => {
                let Some(body) = read_bounded(result, 1024).await else {
                    return Ack::Transient;
                };
                match serde_json::from_slice::<Value>(&body) {
                    Ok(ack) if ack["operation_id"] == id && ack["recorded"] == true => {
                        Ack::Recorded
                    }
                    _ => Ack::Refused,
                }
            }
            StatusCode::BAD_GATEWAY
            | StatusCode::GATEWAY_TIMEOUT
            | StatusCode::SERVICE_UNAVAILABLE
            | StatusCode::INTERNAL_SERVER_ERROR
            | StatusCode::REQUEST_TIMEOUT
            | StatusCode::TOO_MANY_REQUESTS => {
                if result.headers().contains_key(header::RETRY_AFTER) {
                    return super::attempts::retry_after(result.headers())
                        .as_ref()
                        .and_then(retry_delay)
                        .map_or(Ack::Refused, Ack::Delayed);
                }
                if result.status() == StatusCode::TOO_MANY_REQUESTS {
                    Ack::Delayed(30)
                } else {
                    Ack::Transient
                }
            }
            _ => Ack::Refused,
        }
    }
}

pub(super) enum Ack {
    Recorded,
    Transient,
    Delayed(i32),
    Refused,
}

pub(super) fn retry_delay(value: &axum::http::HeaderValue) -> Option<i32> {
    let raw = value.to_str().ok()?;
    let seconds = match raw.parse::<u32>() {
        Ok(value) => u64::from(value),
        Err(_) => httpdate::parse_http_date(raw)
            .ok()?
            .duration_since(std::time::SystemTime::now())
            .unwrap_or_default()
            .as_secs()
            .saturating_add(1),
    };
    (seconds <= 86400).then_some(seconds.max(1) as i32)
}

fn accepting(g: &Gateway) -> Result<(), Failure> {
    if g.drain.stopping.is_cancelled() || g.recovery.as_ref().is_some_and(|store| !store.ready()) {
        return Err(UNAVAILABLE);
    }
    Ok(())
}

async fn storage_ready(g: &Gateway) -> Result<(), Failure> {
    accepting(g)?;
    if let Some(identity) = &g.identity {
        identity.ready().await?;
    }
    Ok(())
}

async fn published_ready(g: &Gateway, publication: Publication) -> Result<StatusCode, Failure> {
    let reader = g.identity.as_ref().ok_or(UNAVAILABLE)?;
    let receipts = g.recovery.as_ref().ok_or(UNAVAILABLE)?;
    if publication != Publication::Applications && g.callers.is_none() {
        return Err(UNAVAILABLE);
    }
    tokio::try_join!(
        storage_ready(g),
        reader.publication_ready(publication),
        async { receipts.prepare_delivery().await.map_err(|_| UNAVAILABLE) },
    )?;
    accepting(g)?;
    Ok(StatusCode::OK)
}

pub(super) async fn ready_applications(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    published_ready(&g, Publication::Applications).await
}

pub(super) async fn ready_turns(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    published_ready(&g, Publication::Turns).await
}

pub(super) async fn ready_local(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    tokio::try_join!(
        published_ready(&g, Publication::Local),
        super::inference::ready(State(g.clone()))
    )?;
    accepting(&g)?;
    Ok(StatusCode::OK)
}

pub(super) async fn ready(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    if g.control.is_none() {
        if g.identity
            .as_ref()
            .is_some_and(super::identity::Identity::local_only)
        {
            return ready_local(State(g)).await;
        }
        return ready_applications(State(g)).await;
    }
    storage_ready(&g).await?;
    let result = g.control("ready", None, &json!({})).await?;
    match (&g.identity, result.get("identity_key")) {
        (Some(reader), Some(Value::String(key))) if reader.matches(key) => {}
        (None, None) => {}
        _ => return Err(UNAVAILABLE),
    }
    accepting(&g)?;
    if result["ready"] == true {
        Ok(StatusCode::OK)
    } else {
        Err(UNAVAILABLE)
    }
}
