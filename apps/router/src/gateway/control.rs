//! Only control requests can carry the service token. Bind every outcome to one operation.
use super::{Failure, Gateway, NO_ROUTE, Shared, UNAUTHORIZED, UNAVAILABLE};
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

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Outcome {
    Completed,
    Rejected,
    Unknown,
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
    fn control_request(&self, method: &str) -> reqwest::RequestBuilder {
        self.transport
            .direct()
            .post(format!("{}/{}", self.control, method))
            .timeout(Duration::from_secs(5))
            .header("x-linnex-service", &self.service_key)
    }

    pub(super) async fn control(
        &self,
        method: &str,
        headers: Option<&HeaderMap>,
        data: &Value,
    ) -> Result<Value, Failure> {
        self.control_decision(method, headers, data)
            .await
            .map(|(reply, _)| reply)
    }

    pub(super) async fn control_decision(
        &self,
        method: &str,
        headers: Option<&HeaderMap>,
        data: &Value,
    ) -> Result<(Value, Option<super::plan::Expected>), Failure> {
        if self.drain.stopping.is_cancelled() && matches!(method, "admit" | "inference") {
            return Err(super::DRAINING);
        }
        let token = headers.map(bearer).transpose()?;
        let mut req = self.control_request(method);
        // Start after local validation. Drop covers cancellation, timeout and body errors.
        let _timer = match method {
            "admit" => Some(self.metrics.admissions.start_timer()),
            "catalog" => Some(self.metrics.catalogs.start_timer()),
            "inference" => Some(self.metrics.inference_admissions.start_timer()),
            "reconnect" => Some(self.metrics.reconnects.start_timer()),
            _ => None,
        };
        let mut expected = None;
        if let Some(secret) = token.filter(|s| s.starts_with("lnxr_")) {
            if !matches!(method, "admit" | "reconnect" | "catalog") {
                return Err(UNAUTHORIZED);
            }
            let identity = self.identity.as_ref().ok_or(UNAVAILABLE)?;
            let (signed, decision) = identity
                .authorize(
                    secret,
                    method,
                    data,
                    (method == "admit").then_some(&self.metrics),
                )
                .await?;
            expected = decision;
            req = req
                .header(header::AUTHORIZATION, "Linnex-Identity")
                .json(&signed);
        } else {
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
        usage: Option<ProviderUsage<'_>>,
        proxy_connection: Option<crate::transport::ConnectionSample>,
        replacement: bool,
        inference_units: Option<u64>,
    ) -> Result<(), Failure> {
        let mut payload = json!({"operation_id":id,"outcome":outcome,"usage":usage});
        if let Some(units) = inference_units {
            payload["inference_units"] = json!(units);
        }
        if replacement {
            payload["proxy_attempt"] = json!("replacement");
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
        let wire = axum::body::Bytes::from(serde_json::to_vec(&payload).map_err(|_| UNAVAILABLE)?);
        // Keep one bounded foreground budget, including stalled response bodies.
        let result = tokio::time::timeout(Duration::from_secs(5), async {
            for (delay_ms, budget_ms) in [(0, 1800), (60, 1500), (240, 1400)] {
                if delay_ms != 0 {
                    tokio::time::sleep(Duration::from_millis(delay_ms)).await;
                    self.metrics.confirmation_retries.inc();
                }
                let ack = self
                    .submit_wire(id, wire.clone(), Duration::from_millis(budget_ms))
                    .await;
                if !matches!(ack, Ack::Transient) {
                    return ack;
                }
            }
            Ack::Transient
        })
        .await
        .unwrap_or(Ack::Transient);
        let delay = match result {
            Ack::Recorded => return Ok(()),
            Ack::Refused => return Err(UNAVAILABLE),
            Ack::Transient => 5,
            Ack::Delayed(seconds) => seconds,
        };
        if let Some(recovery) = &self.recovery
            && recovery
                .confirm_or_defer(id, &wire, delay, &self.metrics)
                .await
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
        let request = self
            .control_request("finish")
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
                    return retry_delay(result.headers()).map_or(Ack::Refused, Ack::Delayed);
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

fn retry_delay(headers: &HeaderMap) -> Option<i32> {
    let value = super::attempts::retry_after(headers)?;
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

pub(super) async fn ready(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    if g.recovery.as_ref().is_some_and(|store| !store.ready()) {
        return Err(UNAVAILABLE);
    }
    if let Some(identity) = &g.identity {
        identity.ready().await?;
    }
    let result = g.control("ready", None, &json!({})).await?;
    match (&g.identity, result.get("identity_key")) {
        (Some(reader), Some(Value::String(key))) if reader.matches(key) => {}
        (None, None) => {}
        _ => return Err(UNAVAILABLE),
    }
    if !g.drain.stopping.is_cancelled() && result["ready"] == true {
        Ok(StatusCode::OK)
    } else {
        Err(UNAVAILABLE)
    }
}
