//! The platform chooses one permitted path per attempt. This executor never retries a POST.
use prometheus::Histogram;
use reqwest::{Client, Proxy, Url};
use serde::Deserialize;
use std::{cell::Cell, collections::VecDeque, sync::Mutex, time::Duration};

pub(crate) fn trusted_url(raw: &str) -> bool {
    permitted_url(raw, false)
}

fn permitted_url(raw: &str, connect_only: bool) -> bool {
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
                || (u.scheme() == "http"
                    && (connect_only || matches!(u.host_str(), Some("127.0.0.1" | "[::1]")))))
    })
}

#[derive(Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ProxyAuth {
    username: String,
    password: String,
}

#[derive(Clone, Deserialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Egress {
    Direct,
    Proxy {
        url: String,
        auth: Option<ProxyAuth>,
        #[serde(default)]
        connect_only: bool,
    },
}

impl Egress {
    pub fn can_replace(&self, primary: &Egress, direct_backup: bool) -> bool {
        if direct_backup {
            return matches!(self, Self::Direct) && primary.proxy_url().is_some();
        }
        let Some(next) = self.proxy_url() else {
            return false;
        };
        matches!(primary, Self::Direct)
            || primary
                .proxy_url()
                .is_some_and(|prior| prior.origin() != next.origin())
    }

    fn proxy_url(&self) -> Option<Url> {
        let Self::Proxy {
            url,
            auth,
            connect_only,
        } = self
        else {
            return None;
        };
        if !permitted_url(url, *connect_only)
            || auth.as_ref().is_some_and(|a| {
                a.username.is_empty()
                    || a.password.is_empty()
                    || a.username.contains(':')
                    || a.username
                        .chars()
                        .chain(a.password.chars())
                        .any(char::is_control)
            })
        {
            return None;
        }
        let address = Url::parse(url).ok()?;
        (address.path() == "/").then_some(address)
    }
}

pub const REQUEST_TIMEOUT: Duration = Duration::from_secs(180);

pub struct Transport {
    direct: Client,
    proxy_connect: Histogram,
    // Keep connection reuse when successive grants name different approved proxies.
    proxies: Mutex<VecDeque<(Egress, Client)>>,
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

    pub fn for_route(&self, route: Egress, destination: &str) -> Option<Client> {
        let Egress::Proxy {
            auth, connect_only, ..
        } = &route
        else {
            return Some(self.direct.clone());
        };
        let address = route.proxy_url()?;
        if (*connect_only || auth.is_some()) && Url::parse(destination).ok()?.scheme() != "https" {
            return None;
        }
        const POOL_LIMIT: usize = 16;
        let mut pool = self.proxies.lock().ok()?;
        let client = if let Some(index) = pool.iter().position(|(cached, _)| cached == &route) {
            pool.remove(index)?.1
        } else {
            let mut proxy = Proxy::all(address).ok()?;
            if let Some(auth) = auth {
                proxy = proxy.basic_auth(&auth.username, &auth.password);
            }
            let client = build(Some((proxy, self.proxy_connect.clone()))).ok()?;
            // A rotated credential must never reuse the previous tunnel or stay cached.
            pool.retain(|(cached, _)| {
                !matches!((cached, &route),
                (Egress::Proxy { url: old, .. }, Egress::Proxy { url: next, .. }) if old == next)
            });
            if pool.len() == POOL_LIMIT {
                pool.pop_back();
            }
            client
        };
        pool.push_front((route, client.clone()));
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
    fn backup_must_be_a_different_proxy_origin() {
        let proxy = |url: &str| Egress::Proxy {
            url: url.into(),
            auth: None,
            connect_only: false,
        };
        let first = proxy("https://proxy.test");
        assert!(first.can_replace(&Egress::Direct, false));
        assert!(proxy("https://other.test").can_replace(&first, false));
        assert!(!proxy("https://PROXY.test:443/").can_replace(&first, false));
        assert!(!Egress::Direct.can_replace(&first, false));
        assert!(Egress::Direct.can_replace(&first, true));
        assert!(!Egress::Direct.can_replace(&Egress::Direct, true));
        assert!(!proxy("http://proxy.test").can_replace(&first, false));
    }

    #[test]
    fn provider_and_control_urls_never_accept_external_http_or_credentials() {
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
    async fn connect_auth_belongs_only_to_the_proxy_and_rotates_with_the_pool() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let proxy = tokio::spawn(async move {
            use base64::{Engine, engine::general_purpose::STANDARD};
            for password in ["v1", "v2"] {
                let (stream, _) = listener.accept().await.unwrap();
                let mut reader = BufReader::new(stream);
                let mut headers = Vec::new();
                loop {
                    let mut line = String::new();
                    assert!(reader.read_line(&mut line).await.unwrap() > 0);
                    if line == "\r\n" {
                        break;
                    }
                    headers.push(line.trim_end().to_owned());
                }
                assert_eq!(headers[0], "CONNECT provider.test:443 HTTP/1.1");
                assert!(headers.iter().all(|h| !h.contains("provider-fixture")));
                let auth = STANDARD.encode(format!("user:{password}"));
                assert!(headers.iter().any(|h| {
                    h.split_once(": ").is_some_and(|(k, v)| {
                        k.eq_ignore_ascii_case("proxy-authorization")
                            && v == format!("Basic {auth}")
                    })
                }));
                reader
                    .get_mut()
                    .write_all(
                        b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n",
                    )
                    .await
                    .unwrap();
            }
        });
        let transport = Transport::new(
            Histogram::with_opts(prometheus::HistogramOpts::new(
                "test_tunnel_connect",
                "test",
            ))
            .unwrap(),
        )
        .unwrap();
        let target = "https://provider.test/v1";
        for password in ["v1", "v2"] {
            let route = Egress::Proxy {
                url: url.clone(),
                connect_only: true,
                auth: Some(ProxyAuth {
                    username: "user".into(),
                    password: password.into(),
                }),
            };
            assert!(
                transport
                    .for_route(route.clone(), "http://127.0.0.1:1234")
                    .is_none()
            );
            let client = transport.for_route(route, target).unwrap();
            assert!(
                client
                    .get(target)
                    .bearer_auth("provider-fixture")
                    .timeout(Duration::from_secs(3))
                    .send()
                    .await
                    .is_err()
            );
            assert_eq!(transport.proxies.lock().unwrap().len(), 1);
        }
        tokio::time::timeout(Duration::from_secs(5), proxy)
            .await
            .unwrap()
            .unwrap();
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
                .for_route(
                    Egress::Proxy {
                        url: url.clone(),
                        auth: None,
                        connect_only: false,
                    },
                    "http://provider.example/v1",
                )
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
                .for_route(
                    Egress::Proxy {
                        url: "http://127.0.0.1:1".into(),
                        auth: None,
                        connect_only: false,
                    },
                    "http://provider.example/v1",
                )
                .unwrap();
            assert_eq!(read_body(result).await.unwrap(), b"ok");
        }
        proxy.await.unwrap();
        assert_eq!(metric.get_sample_count(), 1);
    }
}
