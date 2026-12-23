//! One authorized operation, at most two connect attempts, never replay a delivered POST.
use super::{
    Failure, Gateway, INVALID, NO_ROUTE, UNAVAILABLE, UNKNOWN, control::Outcome, response::Receipt,
};
use crate::{
    admission::Route,
    providers::{Adapter, media::Upload, openrouter},
    transport::{Egress, connect_failed_before_send, send_upstream, trusted_url},
};
use axum::http::{HeaderMap, StatusCode};
use reqwest::{RequestBuilder, Response, Url};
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
    fn bind(value: Value, original: &Egress, call: &Value) -> Option<Egress> {
        let next: Self = serde_json::from_value(value).ok()?;
        let Egress::Proxy { url } = &next.egress else {
            return None;
        };
        if next.operation_id != call["operation_id"].as_str()?
            || !trusted_url(url)
            || match original {
                Egress::Direct => false,
                Egress::Proxy { url: prior } => {
                    Url::parse(prior).ok()?.origin() == Url::parse(url).ok()?.origin()
                }
            }
        {
            return None;
        }
        Some(next.egress)
    }
}

/// Only a provider refusal followed by a committed rejection permits another model.
pub(super) enum DeliveryFailure {
    Final(Failure),
    Refused(Failure),
}

impl From<Failure> for DeliveryFailure {
    fn from(error: Failure) -> Self {
        Self::Final(error)
    }
}

pub(super) struct Delivery<'a> {
    pub route: &'a Route,
    pub data: &'a Value,
    pub upload: Option<&'a Upload>,
    pub deadline: Instant,
}

impl Delivery<'_> {
    fn request(&self, g: &Gateway, egress: Egress) -> Result<RequestBuilder, Failure> {
        let client = g.transport.for_route(egress).ok_or(NO_ROUTE)?;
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

    pub async fn send(
        &self,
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
            let decision = timeout_at(self.deadline, g.control("reconnect", Some(headers), call))
                .await
                .unwrap_or(Err(NO_ROUTE))
                .and_then(|value| {
                    Replacement::bind(value, &self.route.egress, call).ok_or(UNAVAILABLE)
                });
            match decision {
                Ok(next) => {
                    *proxy_replaced = true;
                    receipt.replacement = true;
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
                receipt.finish(Outcome::Rejected).await?;
                let permitted = result
                    .headers()
                    .get_all("x-should-retry")
                    .iter()
                    .all(|v| v == "true");
                let failure = Failure::rejected(result).await;
                return Err(
                    if permitted
                        && matches!(
                            failure.1,
                            "provider_rate_limited" | "provider_model_not_found"
                        )
                    {
                        DeliveryFailure::Refused(failure)
                    } else {
                        DeliveryFailure::Final(failure)
                    },
                );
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
    fn reconnect_changes_only_the_proxy_for_the_current_operation() {
        let original = Egress::Proxy {
            url: "https://first.test".into(),
        };
        let call = json!({"operation_id":"id"});
        let grant =
            json!({"operation_id":"id","egress":{"kind":"proxy","url":"https://next.test"}});
        assert!(Replacement::bind(grant.clone(), &original, &call).is_some());
        assert!(Replacement::bind(grant.clone(), &Egress::Direct, &call).is_some());
        assert!(
            Replacement::bind(grant.clone(), &original, &json!({"operation_id":"other"})).is_none()
        );
        for url in [
            "https://FIRST.TEST:443/a",
            "http://next.test",
            "https://user@next.test",
            "https://next.test/?x=1",
        ] {
            let mut invalid = grant.clone();
            invalid["egress"]["url"] = json!(url);
            assert!(Replacement::bind(invalid, &original, &call).is_none());
        }
        let mut extra = grant.clone();
        extra["credential"] = json!("secret");
        assert!(Replacement::bind(extra, &original, &call).is_none());
        assert!(
            Replacement::bind(
                json!({"operation_id":"id","egress":{"kind":"direct"}}),
                &original,
                &call
            )
            .is_none()
        );
    }
}
