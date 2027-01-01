//! OpenFGA Check for one configured store and model. Only OpenFGA decides access.
use linnex_http_transport::{client_builder, read_bounded};
use reqwest::{Client, StatusCode, Url, header};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::time::Duration;

#[derive(Clone, Copy, Debug, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Consistency {
    MinimizeLatency,
    HigherConsistency,
}

#[derive(Serialize)]
pub struct Tuple {
    pub user: String,
    pub relation: String,
    pub object: String,
}

#[derive(Serialize)]
#[serde(untagged)]
pub enum ContextValue {
    Text(String),
    Integer(i64),
    Boolean(bool),
}

pub type Context = BTreeMap<String, ContextValue>;

#[derive(Serialize)]
struct Contextual<'a> {
    tuple_keys: &'a [Tuple],
}

#[derive(Serialize)]
struct Check<'a> {
    authorization_model_id: &'a str,
    tuple_key: &'a Tuple,
    #[serde(skip_serializing_if = "Option::is_none")]
    contextual_tuples: Option<Contextual<'a>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    context: Option<&'a Context>,
    #[serde(skip_serializing_if = "Option::is_none")]
    consistency: Option<Consistency>,
}

#[derive(Deserialize)]
struct Decision {
    allowed: bool,
}

#[derive(Clone)]
pub struct OpenFga {
    client: Client,
    endpoint: Url,
    model: String,
    timeout: Duration,
}

#[derive(Debug)]
pub struct Unavailable;

fn check_url(base: &str, store: &str) -> Result<Url, Unavailable> {
    let mut url = Url::parse(base).map_err(|_| Unavailable)?;
    if !matches!(url.scheme(), "http" | "https")
        || url.host().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.query().is_some()
        || url.fragment().is_some()
        || !valid_id(store)
    {
        return Err(Unavailable);
    }
    url.path_segments_mut()
        .map_err(|_| Unavailable)?
        .pop_if_empty()
        .extend(["stores", store, "check"]);
    Ok(url)
}

fn valid_id(id: &str) -> bool {
    !id.is_empty()
        && id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
}

impl OpenFga {
    pub fn new(
        base: &str,
        store: &str,
        model: String,
        token: Option<&str>,
        timeout: Duration,
    ) -> Result<Self, Unavailable> {
        if !valid_id(&model) || timeout.is_zero() {
            return Err(Unavailable);
        }
        let endpoint = check_url(base, store)?;
        let mut headers = header::HeaderMap::new();
        if let Some(value) = token {
            let mut auth = header::HeaderValue::try_from(format!("Bearer {value}"))
                .map_err(|_| Unavailable)?;
            auth.set_sensitive(true);
            headers.insert(header::AUTHORIZATION, auth);
        }
        let client = client_builder(None, timeout, |_| {})
            .default_headers(headers)
            .build()
            .map_err(|_| Unavailable)?;
        Ok(Self {
            client,
            endpoint,
            model,
            timeout,
        })
    }

    pub async fn check(
        &self,
        key: &Tuple,
        tuples: &[Tuple],
        context: Option<&Context>,
        consistency: Option<Consistency>,
    ) -> Result<bool, Unavailable> {
        let request = Check {
            authorization_model_id: &self.model,
            tuple_key: key,
            contextual_tuples: (!tuples.is_empty()).then_some(Contextual { tuple_keys: tuples }),
            context,
            consistency,
        };
        let payload = serde_json::to_vec(&request).map_err(|_| Unavailable)?;
        tokio::time::timeout(self.timeout, self.send(payload))
            .await
            .map_err(|_| Unavailable)?
    }

    async fn send(&self, payload: Vec<u8>) -> Result<bool, Unavailable> {
        let request = self
            .client
            .post(self.endpoint.clone())
            .header(header::CONTENT_TYPE, "application/json")
            .body(payload);
        for attempt in 0..3 {
            let result = request.try_clone().ok_or(Unavailable)?.send().await;
            match result {
                Ok(response) if response.status() == StatusCode::OK => {
                    let bytes = read_bounded(response, 64 * 1024).await.ok_or(Unavailable)?;
                    return decision(&bytes);
                }
                // Retry only transport disconnects on this read-only operation.
                Err(e) if attempt < 2 && !e.is_timeout() && (e.is_connect() || e.is_request()) => {
                    tokio::time::sleep(Duration::from_millis(50 << attempt)).await;
                }
                _ => return Err(Unavailable),
            }
        }
        Err(Unavailable)
    }
}

fn decision(bytes: &[u8]) -> Result<bool, Unavailable> {
    serde_json::from_slice::<Decision>(bytes)
        .map(|d| d.allowed)
        .map_err(|_| Unavailable)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_single_boolean_is_a_decision() {
        for invalid in [
            r#"{}"#,
            r#"{"allowed":1}"#,
            r#"{"allowed":"true"}"#,
            r#"{"allowed":null}"#,
            r#"{"allowed":false,"allowed":true}"#,
            r#"{"allowed":true}{}"#,
        ] {
            assert!(decision(invalid.as_bytes()).is_err());
        }
        assert!(!decision(br#"{"allowed":false}"#).unwrap());
        assert!(decision(br#"{"allowed":true,"resolution":""}"#).unwrap());
    }

    #[test]
    fn only_a_fixed_store_can_be_queried() {
        assert_eq!(
            check_url("http://openfga:8080/internal/", "store")
                .unwrap()
                .as_str(),
            "http://openfga:8080/internal/stores/store/check"
        );
        for bad in ["", "/", "../other", "x%2fy", "a#frag"] {
            assert!(check_url("http://openfga:8080", bad).is_err());
        }
        for bad in [
            "file:///tmp/x",
            "https://a@b",
            "https://fga/?q=test",
            "https://fga/#token",
        ] {
            assert!(check_url(bad, "store").is_err());
        }
    }
}
