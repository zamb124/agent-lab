//! The platform chooses one permitted path per attempt. This executor never retries a POST.
use linnex_http_core::{
    ProxyAddress,
    order::{Order, Route},
};
use prometheus::Histogram;
use reqwest::{Client, Proxy, Url};
use serde::Deserialize;
use std::{collections::VecDeque, sync::Mutex, time::Duration};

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
    pub fn kind(&self) -> Route {
        match self {
            Self::Direct => Route::Direct,
            Self::Proxy { .. } => Route::Proxy,
        }
    }

    pub fn can_replace(&self, primary: &Egress, direct_backup: bool) -> bool {
        let Some(order) = Order::from_grant(primary.kind(), true, direct_backup) else {
            return false;
        };
        let distinct = match (primary, self) {
            (Self::Direct, _) => self.proxy_address().is_some(),
            (_, Self::Direct) => primary.proxy_address().is_some(),
            _ => primary
                .proxy_address()
                .zip(self.proxy_address())
                .is_some_and(|(prior, next)| {
                    linnex_http_core::different_origins(&prior.url, &next.url)
                }),
        };
        order.allows_replacement(self.kind(), distinct)
    }

    pub fn route_id(&self) -> Option<String> {
        match self {
            Self::Direct => Some("direct".into()),
            Self::Proxy { .. } => self.proxy_address()?.route_id(),
        }
    }

    fn proxy_address(&self) -> Option<ProxyAddress> {
        let Self::Proxy {
            url,
            auth,
            connect_only,
        } = self
        else {
            return None;
        };
        if auth.as_ref().is_some_and(|a| {
            a.username.is_empty()
                || a.password.is_empty()
                || a.username.contains(':')
                || a.username
                    .chars()
                    .chain(a.password.chars())
                    .any(char::is_control)
        }) {
            return None;
        }
        let mut address = ProxyAddress::parse(url, *connect_only)?;
        address.connect_only |= *connect_only;
        Some(address)
    }
}

pub const REQUEST_TIMEOUT: Duration = Duration::from_secs(180);

struct CachedProxy {
    address: ProxyAddress,
    auth: Option<ProxyAuth>,
    client: Client,
}

pub struct Transport {
    direct: Client,
    proxy_connect: Histogram,
    // Keep connection reuse when successive grants name different approved proxies.
    proxies: Mutex<VecDeque<CachedProxy>>,
}

pub use linnex_http_transport::{
    ConnectionSample, connect_failed_before_send, read_bounded, send_upstream,
};

fn build(proxy: Option<(Proxy, Histogram)>) -> reqwest::Result<Client> {
    let (proxy, metric) = proxy.unzip();
    linnex_http_transport::client_builder(proxy, Duration::from_secs(5), move |elapsed| {
        if let Some(metric) = &metric {
            metric.observe(elapsed.as_secs_f64());
        }
    })
    .timeout(REQUEST_TIMEOUT)
    .build()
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
        let address = route.proxy_address();
        let Egress::Proxy { auth, .. } = route else {
            return Some(self.direct.clone());
        };
        let address = address?;
        if !address.permits_destination(
            Url::parse(destination).ok()?.scheme() == "https",
            auth.is_some(),
        ) {
            return None;
        }
        const POOL_LIMIT: usize = 16;
        let mut pool = self.proxies.lock().ok()?;
        let cached = if let Some(index) = pool
            .iter()
            .position(|entry| entry.address == address && entry.auth == auth)
        {
            pool.remove(index)?
        } else {
            let mut proxy = Proxy::all(address.url.clone()).ok()?;
            if let Some(auth) = &auth {
                proxy = proxy.basic_auth(&auth.username, &auth.password);
            }
            let client = build(Some((proxy, self.proxy_connect.clone()))).ok()?;
            // A spelling change cannot leave a client with a rotated credential in the pool.
            pool.retain(|entry| {
                linnex_http_core::different_origins(&entry.address.url, &address.url)
            });
            if pool.len() == POOL_LIMIT {
                pool.pop_back();
            }
            CachedProxy {
                address,
                auth,
                client,
            }
        };
        let client = cached.client.clone();
        pool.push_front(cached);
        Some(client)
    }
}

/// Apply the same bound to chunked and fixed-length control and upstream bodies.
pub async fn read_body(response: reqwest::Response) -> Option<Vec<u8>> {
    read_bounded(response, 32 * 1024 * 1024).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use linnex_http_core::trusted_url;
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
        assert!(!proxy("https://proxy.test.:443").can_replace(&first, false));
        assert!(proxy("https://proxy.test:8443").can_replace(&first, false));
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
                url: if password == "v1" {
                    url.clone()
                } else {
                    format!("{url}/")
                },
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
