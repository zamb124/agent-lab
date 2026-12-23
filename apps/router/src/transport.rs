//! The platform chooses one permitted path per attempt. This executor never retries a POST.
use prometheus::Histogram;
use reqwest::{Client, Proxy, Url};
use serde::Deserialize;
use std::{cell::Cell, collections::VecDeque, sync::Mutex, time::Duration};

pub(crate) fn trusted_url(raw: &str) -> bool {
    if raw
        .bytes()
        .any(|b| b.is_ascii_control() || b.is_ascii_whitespace() || b == b'\\')
    {
        return false;
    }
    Url::parse(raw).is_ok_and(|u| {
        u.host().is_some()
            && u.port() != Some(0)
            && u.username().is_empty()
            && u.password().is_none()
            && u.query().is_none()
            && u.fragment().is_none()
            && (u.scheme() == "https"
                || (u.scheme() == "http" && matches!(u.host_str(), Some("127.0.0.1" | "[::1]"))))
    })
}

#[derive(Clone, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Egress {
    Direct,
    Proxy { url: String },
}

pub const REQUEST_TIMEOUT: Duration = Duration::from_secs(180);

pub struct Transport {
    direct: Client,
    proxy_connect: Histogram,
    // Keep connection reuse when successive grants name different approved proxies.
    proxies: Mutex<VecDeque<(String, Client)>>,
}

#[derive(Clone, Copy)]
pub enum ConnectionSample {
    Established(Duration),
    Failed,
    DirectFailed,
}

// A detached or pooled connector failure alone cannot prove that this POST was never sent.
pub fn connect_failed_before_send(
    result: &reqwest::Result<reqwest::Response>,
    sample: Option<ConnectionSample>,
) -> bool {
    matches!(
        sample,
        Some(ConnectionSample::Failed | ConnectionSample::DirectFailed)
    ) && result.as_ref().is_err_and(reqwest::Error::is_connect)
}

// A connector can be shared by many requests. Attach evidence only to its initiating
// operation. If the connector runs detached there is no attributable sample.
tokio::task_local! {
    static CONNECTION_SAMPLE: Cell<Option<ConnectionSample>>;
}

pub async fn send_upstream(
    request: reqwest::RequestBuilder,
) -> (reqwest::Result<reqwest::Response>, Option<ConnectionSample>) {
    CONNECTION_SAMPLE
        .scope(Cell::new(None), async {
            let result = request.send().await;
            (result, CONNECTION_SAMPLE.with(Cell::get))
        })
        .await
}

// Only a newly established connection reaches this layer. Reusing a pooled connection
// and waiting for model output never contribute to this histogram.
async fn time_connection<T, E>(
    future: impl Future<Output = Result<T, E>>,
    metric: Option<Histogram>,
) -> Result<T, E> {
    let started = std::time::Instant::now();
    let result = future.await;
    let observation = match (metric, result.is_ok()) {
        (Some(histogram), true) => {
            let elapsed = started.elapsed();
            histogram.observe(elapsed.as_secs_f64());
            Some(ConnectionSample::Established(elapsed))
        }
        (Some(_), false) => Some(ConnectionSample::Failed),
        (None, false) => Some(ConnectionSample::DirectFailed),
        (None, true) => None,
    };
    let _ = CONNECTION_SAMPLE.try_with(|slot| slot.set(observation));
    result
}

fn build(proxy: Option<(Proxy, Histogram)>) -> reqwest::Result<Client> {
    const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
    let mut builder = Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .timeout(REQUEST_TIMEOUT);
    let metric = if let Some((proxy, metric)) = proxy {
        builder = builder.proxy(proxy);
        Some(metric)
    } else {
        None
    };
    let timing =
        tower::util::MapFutureLayer::new(move |future| time_connection(future, metric.clone()));
    // Keep the timeout inside the tracked connector so a deadline is attributable.
    builder = builder
        .connector_layer(tower::timeout::TimeoutLayer::new(CONNECT_TIMEOUT))
        .connector_layer(timing);
    builder.build()
}

impl Transport {
    pub fn new(proxy_connect: Histogram) -> reqwest::Result<Self> {
        Ok(Self {
            direct: build(None)?,
            proxy_connect,
            proxies: Mutex::new(VecDeque::new()),
        })
    }

    pub fn direct(&self) -> &Client {
        &self.direct
    }

    pub fn for_route(&self, route: Egress) -> Option<Client> {
        let Egress::Proxy { url } = route else {
            return Some(self.direct.clone());
        };
        if !trusted_url(&url) {
            return None;
        }
        const POOL_LIMIT: usize = 16;
        let mut pool = self.proxies.lock().ok()?;
        let client = if let Some(index) = pool.iter().position(|(name, _)| name == &url) {
            pool.remove(index)?.1
        } else {
            let client = build(Some((Proxy::all(&url).ok()?, self.proxy_connect.clone()))).ok()?;
            if pool.len() == POOL_LIMIT {
                pool.pop_back();
            }
            client
        };
        pool.push_front((url, client.clone()));
        Some(client)
    }
}

/// Apply the same bound to chunked and fixed-length control and upstream bodies.
pub async fn read_body(response: reqwest::Response) -> Option<Vec<u8>> {
    read_bounded(response, 32 * 1024 * 1024).await
}

pub async fn read_bounded(mut response: reqwest::Response, limit: usize) -> Option<Vec<u8>> {
    if response.content_length().is_some_and(|n| n > limit as u64) {
        return None;
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = response.chunk().await.ok()? {
        if chunk.len() > limit - bytes.len() {
            return None;
        }
        bytes.extend_from_slice(&chunk);
    }
    Some(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::{
        io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
        net::TcpListener,
    };

    #[test]
    fn origin_policy_is_shared_by_control_provider_and_proxy() {
        for url in [
            "https://service.test/api",
            "http://[::1]:8000",
            "http://127.0.0.1:8080/v1",
        ] {
            assert!(trusted_url(url));
        }
        for url in [
            "http://service.test",
            "https://service.test:0",
            "https://service.test/a b",
            "https://service.test/\n",
            "https://user:token@service.test",
            "https://service.test/?data",
            "https://service.test/#fragment",
            "https://service.test/\\path",
        ] {
            assert!(!trusted_url(url));
        }
    }

    #[tokio::test]
    async fn proxy_connection_is_measured_once_across_pool_reuse() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let proxy = tokio::spawn(async move {
            let (stream, _) = listener.accept().await.unwrap();
            let mut reader = BufReader::new(stream);
            for _ in 0..2 {
                let mut line = String::new();
                reader.read_line(&mut line).await.unwrap();
                assert_eq!(line, "POST http://provider.example/v1 HTTP/1.1\r\n");
                while line != "\r\n" {
                    line.clear();
                    assert!(reader.read_line(&mut line).await.unwrap() > 0);
                }
                reader
                    .get_mut()
                    .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                    .await
                    .unwrap();
            }
        });
        let metric =
            Histogram::with_opts(prometheus::HistogramOpts::new("connection_seconds", "Test"))
                .unwrap();
        let transport = Transport::new(metric.clone()).unwrap();
        for index in 0..2 {
            let client = transport
                .for_route(Egress::Proxy { url: url.clone() })
                .unwrap();
            let (result, sample) = send_upstream(
                client
                    .post("http://provider.example/v1")
                    .timeout(Duration::from_secs(3)),
            )
            .await;
            let result = result.unwrap();
            assert_eq!(sample.is_some(), index == 0);
            // Rotating to another allowed route must not discard this live pool.
            let _other = transport
                .for_route(Egress::Proxy {
                    url: "http://127.0.0.1:1".into(),
                })
                .unwrap();
            assert_eq!(read_body(result).await.unwrap(), b"ok");
        }
        proxy.await.unwrap();
        assert_eq!(metric.get_sample_count(), 1);
    }
}
