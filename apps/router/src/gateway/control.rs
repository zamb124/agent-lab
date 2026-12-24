//! Only control requests can carry the service token. Bind every outcome to one operation.
use super::{Failure, Gateway, NO_ROUTE, Shared, UNAUTHORIZED, UNAVAILABLE};
use crate::{transport::read_body, usage::Usage};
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
    Image { cost: f64 },
}

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Outcome {
    Completed,
    Rejected,
    Unknown,
}

impl Gateway {
    pub(super) async fn control(
        &self,
        method: &str,
        headers: Option<&HeaderMap>,
        data: &Value,
    ) -> Result<Value, Failure> {
        let mut req = self
            .transport
            .direct()
            .post(format!("{}/{}", self.control, method))
            .timeout(Duration::from_secs(5))
            .header("x-linnex-service", &self.service_key);
        if let Some(headers) = headers {
            let mut values = headers.get_all(header::AUTHORIZATION).iter();
            let token = values
                .next()
                .and_then(|v| v.to_str().ok())
                .and_then(|v| v.strip_prefix("Bearer "))
                .filter(|v| !v.trim().is_empty())
                .ok_or(UNAUTHORIZED)?;
            if values.next().is_some() {
                return Err(UNAUTHORIZED);
            }
            req = req.bearer_auth(token);
        }
        let result = req.json(data).send().await.map_err(|_| UNAVAILABLE)?;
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
                serde_json::from_slice(&body).map_err(|_| UNAVAILABLE)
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
            StatusCode::FORBIDDEN => Err(Failure::new(StatusCode::FORBIDDEN, "access_denied")),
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
        let _timer = self.metrics.confirmations.start_timer();
        let ack = self.control("finish", None, &payload).await?;
        if ack["operation_id"] != id || ack["recorded"] != true {
            return Err(UNAVAILABLE);
        }
        Ok(())
    }
}

pub(super) async fn ready(State(g): State<Shared>) -> Result<StatusCode, Failure> {
    let result = g.control("ready", None, &json!({})).await?;
    if result["ready"] == true {
        Ok(StatusCode::OK)
    } else {
        Err(UNAVAILABLE)
    }
}
