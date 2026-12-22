//! One authorized operation, at most two connect attempts, never replay a delivered POST.
use super::{
    Failure, Gateway, INVALID, NO_ROUTE, UNAVAILABLE, UNKNOWN, control::Outcome, response::Receipt,
};
use crate::{
    admission::Route,
    providers::media::Upload,
    transport::{Egress, ProxyConnection, send_upstream, trusted_url},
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
        let (Egress::Proxy { url: old }, Egress::Proxy { url }) = (original, &next.egress) else {
            return None;
        };
        if next.operation_id != call["operation_id"].as_str()?
            || !trusted_url(url)
            || Url::parse(old).ok()?.origin() == Url::parse(url).ok()?.origin()
        {
            return None;
        }
        Some(next.egress)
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
    ) -> Result<(Response, Receipt), Failure> {
        let mut egress = self.route.egress.clone();
        let result = loop {
            let request = match self.request(g, egress) {
                Ok(request) => request,
                Err(error) => {
                    receipt.finish(Outcome::Rejected).await?;
                    return Err(error);
                }
            };
            g.metrics.attempts.inc();
            let timer = g.metrics.upstream_headers.start_timer();
            let (sent, sample) = send_upstream(request).await;
            timer.observe_duration();
            receipt.proxy_connection = sample;
            // A connector failure alone cannot disambiguate a concurrent pooled
            // request. Only this pair of observations proves non-delivery.
            if !matches!(sample, Some(ProxyConnection::Failed))
                || !sent.as_ref().is_err_and(reqwest::Error::is_connect)
            {
                break sent;
            }
            if receipt.replacement || !self.route.can_replace_proxy {
                receipt.finish(Outcome::Rejected).await?;
                return Err(NO_ROUTE);
            }
            let decision = timeout_at(self.deadline, g.control("reconnect", Some(headers), call))
                .await
                .unwrap_or(Err(NO_ROUTE))
                .and_then(|value| {
                    Replacement::bind(value, &self.route.egress, call).ok_or(UNAVAILABLE)
                });
            match decision {
                Ok(next) => {
                    receipt.replacement = true;
                    receipt.proxy_connection = None;
                    egress = next;
                    g.metrics.replacements.inc();
                }
                Err(error) => {
                    receipt.finish(Outcome::Rejected).await?;
                    return Err(error);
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
                return Err(Failure::rejected(result).await);
            }
            other => {
                receipt.finish(Outcome::Unknown).await?;
                return Err(match other {
                    Ok(result) => Failure::provider(result.status()),
                    Err(err) if err.is_timeout() => Failure::provider(StatusCode::GATEWAY_TIMEOUT),
                    Err(_) => UNKNOWN,
                });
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
        assert!(Replacement::bind(grant.clone(), &Egress::Direct, &call).is_none());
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
