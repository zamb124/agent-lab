//! One authorized operation, at most two connect attempts, never replay a delivered POST.
use super::{
    Failure, Gateway, INVALID, NO_ROUTE, UNAVAILABLE, UNKNOWN, control::Outcome, response::Receipt,
};
use crate::{
    admission::Route,
    providers::{Adapter, media::Upload, openrouter},
    transport::{Egress, connect_failed_before_send, send_upstream},
};
use axum::http::{HeaderMap, HeaderValue, StatusCode, header};
use reqwest::{RequestBuilder, Response};
use serde::Deserialize;
use serde_json::Value;
use tokio::time::{Instant, timeout_at};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Replacement {
    operation_id: String,
    egress: Egress,
}

impl Replacement {
    fn bind(value: Value, original: &Egress, call: &Value, direct_backup: bool) -> Option<Egress> {
        let next: Self = serde_json::from_value(value).ok()?;
        if next.operation_id != call["operation_id"].as_str()?
            || !next.egress.can_replace(original, direct_backup)
        {
            return None;
        }
        Some(next.egress)
    }
}

/// Only a provider refusal followed by a committed rejection permits another model.
pub(super) enum DeliveryFailure {
    Final(Failure),
    Rejected {
        failure: Failure,
        allow_next: bool,
        allow_replan: bool,
        retry_after: Option<HeaderValue>,
    },
}

// Forward only a validated delay or a canonical HTTP date. Never reflect provider text.
pub(super) fn retry_after(headers: &HeaderMap) -> Option<HeaderValue> {
    let mut values = headers.get_all(header::RETRY_AFTER).iter();
    let value = values.next()?.to_str().ok()?.trim();
    if values.next().is_some() {
        return None;
    }
    if !value.is_empty() && value.bytes().all(|b| b.is_ascii_digit()) {
        return Some(value.parse::<u32>().ok()?.into());
    }
    let date = httpdate::parse_http_date(value).ok()?;
    httpdate::fmt_http_date(date).parse().ok()
}

impl From<Failure> for DeliveryFailure {
    fn from(error: Failure) -> Self {
        Self::Final(error)
    }
}

pub(super) struct Delivery<'a> {
    pub route: &'a Route,
    pub backup: Option<super::plan::Backup>,
    pub data: &'a Value,
    pub upload: Option<&'a Upload>,
    pub deadline: Instant,
}

impl Delivery<'_> {
    fn request(&self, g: &Gateway, egress: Egress) -> Result<RequestBuilder, Failure> {
        let client = g
            .transport
            .for_route(egress, &self.route.url)
            .ok_or(NO_ROUTE)?;
        let request = client
            .post(&self.route.url)
            .headers(self.route.headers.clone());
        let request = match self.upload {
            Some(file) if matches!(self.route.adapter, Adapter::Openrouter) => {
                request.json(&openrouter::edit(self.data, file).ok_or(INVALID)?)
            }
            Some(file) => request.multipart(file.form(self.data).ok_or(INVALID)?),
            None => request.json(self.data),
        };
        let remaining = self
            .deadline
            .checked_duration_since(Instant::now())
            .ok_or(NO_ROUTE)?;
        Ok(request.timeout(remaining))
    }

    async fn replacement(
        &mut self,
        g: &Gateway,
        headers: &HeaderMap,
        call: &Value,
    ) -> Result<Egress, Failure> {
        if let Some(backup) = self.backup.take() {
            let _timer = g.metrics.reconnects.start_timer();
            let identity = g.identity.as_ref().ok_or(UNAVAILABLE)?;
            identity
                .claim_replacement(
                    &backup.authority,
                    call,
                    &backup.proof,
                    &backup.egress.route_id().ok_or(NO_ROUTE)?,
                )
                .await?;
            return Ok(backup.egress);
        }
        let value = g.control("reconnect", Some(headers), call).await?;
        Replacement::bind(value, &self.route.egress, call, self.route.direct_backup)
            .ok_or(UNAVAILABLE)
    }

    pub async fn send(
        mut self,
        g: &Gateway,
        headers: &HeaderMap,
        call: &Value,
        mut receipt: Receipt,
        proxy_replaced: &mut bool,
    ) -> Result<(Response, Receipt), DeliveryFailure> {
        let mut egress = self.route.egress.clone();
        let result = loop {
            let request = match self.request(g, egress) {
                Ok(request) => request,
                Err(error) => {
                    receipt.finish(Outcome::Rejected).await?;
                    return Err(error.into());
                }
            };
            g.metrics.attempts.inc();
            let timer = g.metrics.upstream_headers.start_timer();
            let (sent, sample) = send_upstream(request).await;
            timer.observe_duration();
            receipt.proxy_connection = sample;
            if !connect_failed_before_send(&sent, sample) {
                break sent;
            }
            if *proxy_replaced || !self.route.can_replace_proxy {
                receipt.finish(Outcome::Rejected).await?;
                return Err(NO_ROUTE.into());
            }
            // The first connector failed before any POST. A lost approval must not strand the hold.
            receipt.attempt = Some(super::control::ProxyAttempt::NotSent);
            let decision = timeout_at(self.deadline, self.replacement(g, headers, call))
                .await
                .unwrap_or(Err(NO_ROUTE));
            match decision {
                Ok(next) => {
                    *proxy_replaced = true;
                    receipt.attempt = Some(super::control::ProxyAttempt::Replacement);
                    receipt.proxy_connection = None;
                    egress = next;
                    g.metrics.replacements.inc();
                }
                Err(error) => {
                    receipt.finish(Outcome::Rejected).await?;
                    return Err(error.into());
                }
            }
        };
        let result = match result {
            Ok(result) if result.status().is_success() => result,
            Ok(result)
                if result.status().is_client_error()
                    && result.status() != StatusCode::REQUEST_TIMEOUT =>
            {
                let permitted = result
                    .headers()
                    .get_all("x-should-retry")
                    .iter()
                    .all(|v| v == "true");
                let delay = retry_after(result.headers());
                let depleted = matches!(
                    result.status(),
                    StatusCode::TOO_MANY_REQUESTS | StatusCode::PAYMENT_REQUIRED
                );
                receipt
                    .finish(if depleted && self.route.free_pool {
                        let seconds = delay
                            .as_ref()
                            .and_then(super::control::retry_delay)
                            .unwrap_or(60);
                        Outcome::RateLimited(seconds as u32)
                    } else {
                        Outcome::Rejected
                    })
                    .await?;
                let failure = Failure::rejected(result).await;
                let limited = failure.code == "provider_rate_limited";
                return Err(DeliveryFailure::Rejected {
                    failure,
                    allow_next: permitted
                        && (limited || failure.code == "provider_model_not_found"),
                    allow_replan: permitted && failure.code == "provider_context_length",
                    retry_after: if limited { delay } else { None },
                });
            }
            other => {
                receipt.finish(Outcome::Unknown).await?;
                return Err(match other {
                    Ok(result) => Failure::provider(result.status()),
                    Err(err) if err.is_timeout() => Failure::provider(StatusCode::GATEWAY_TIMEOUT),
                    Err(_) => UNKNOWN,
                }
                .into());
            }
        };

        Ok((result, receipt))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn reconnect_changes_only_the_granted_path_for_the_current_operation() {
        let original = Egress::Proxy {
            url: "https://first.test".into(),
            auth: None,
            connect_only: false,
        };
        let call = json!({"operation_id":"id"});
        let grant =
            json!({"operation_id":"id","egress":{"kind":"proxy","url":"https://next.test"}});
        let direct = json!({"operation_id":"id","egress":{"kind":"direct"}});
        assert!(Replacement::bind(direct.clone(), &original, &call, true).is_some());
        assert!(Replacement::bind(direct.clone(), &original, &call, false).is_none());
        assert!(Replacement::bind(direct, &Egress::Direct, &call, true).is_none());
        assert!(Replacement::bind(grant.clone(), &original, &call, true).is_none());
        assert!(Replacement::bind(grant.clone(), &original, &call, false).is_some());
        assert!(Replacement::bind(grant.clone(), &Egress::Direct, &call, false).is_some());
        assert!(
            Replacement::bind(
                grant.clone(),
                &original,
                &json!({"operation_id":"other"}),
                false
            )
            .is_none()
        );
        for url in [
            "https://FIRST.TEST:443/a",
            "http://next.test",
            "https://user@next.test",
            "https://next.test/?x=1",
        ] {
            let mut invalid = grant.clone();
            invalid["egress"]["url"] = json!(url);
            assert!(Replacement::bind(invalid, &original, &call, false).is_none());
        }
        let mut extra = grant.clone();
        extra["credential"] = json!("secret");
        assert!(Replacement::bind(extra, &original, &call, false).is_none());
    }
}
