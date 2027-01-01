//! Shared transport policy. The Python and Rust executors pass measurements, never credentials.
use sha2::{Digest, Sha256};
use url::Url;

fn endpoint(url: &Url) -> Option<(&str, &str, u16)> {
    let host = url.host_str()?.trim_end_matches('.');
    let port = url.port_or_known_default()?;
    if host.is_empty() || port == 0 || !matches!(url.scheme(), "https" | "http") {
        return None;
    }
    Some((url.scheme(), host, port))
}

pub fn origin(raw: &str) -> Option<String> {
    canonical_origin(&Url::parse(raw).ok()?)
}

pub fn canonical_origin(url: &Url) -> Option<String> {
    let (scheme, host, port) = endpoint(url)?;
    Some(format!("{scheme}://{host}:{port}"))
}

/// A spelling change or credential rotation cannot create a second network path.
pub fn different_origins(first: &Url, second: &Url) -> bool {
    endpoint(first)
        .zip(endpoint(second))
        .is_some_and(|(a, b)| a != b)
}

fn classify(raw: &str) -> Option<(Url, bool)> {
    if raw
        .chars()
        .any(|c| c.is_control() || c.is_whitespace() || matches!(c, '\\' | '?' | '#'))
    {
        return None;
    }
    let authority = raw.split_once("://")?.1.split('/').next()?;
    if authority.is_empty() || authority.contains('@') {
        return None;
    }
    let url = Url::parse(raw).ok()?;
    let (_, host, _) = endpoint(&url)?;
    let local = matches!(host, "127.0.0.1" | "[::1]")
        && (authority == host
            || authority
                .strip_prefix(host)
                .is_some_and(|s| s.starts_with(':')));
    let needs_connect = url.scheme() == "http" && !local;
    Some((url, needs_connect))
}

pub fn trusted_url(raw: &str) -> bool {
    matches!(classify(raw), Some((_, false)))
}

/// Policy is applied before ranking candidates and again at the actual transport.
/// A grant may also restrict a loopback proxy to CONNECT.
#[derive(PartialEq, Eq)]
pub struct ProxyAddress {
    pub url: Url,
    pub connect_only: bool,
}

impl ProxyAddress {
    pub fn parse(raw: &str, allow_http_connect: bool) -> Option<Self> {
        let (url, connect_only) = classify(raw)?;
        if (connect_only && !allow_http_connect) || url.path() != "/" {
            return None;
        }
        Some(Self { url, connect_only })
    }

    /// One opaque id for preference data, admission and a guarded second connection.
    pub fn route_id(&self) -> Option<String> {
        let origin = canonical_origin(&self.url)?;
        Some(format!("{:x}", Sha256::digest(origin.as_bytes())))
    }

    pub fn permits_destination(&self, secure: bool, authenticated: bool) -> bool {
        secure || !(self.connect_only || authenticated)
    }
}

#[derive(Clone, Copy, Default)]
pub struct Sample {
    pub observed: f64,
    pub latency: Option<f64>,
    pub failures: u8,
    pub probe_until: f64,
}

impl Sample {
    pub fn measure(self, seconds: Option<f64>, now: f64) -> Option<Self> {
        match seconds {
            None => Some(Self {
                failures: self.failures.saturating_add(1).min(6),
                observed: now,
                ..Self::default()
            }),
            Some(n) if n.is_finite() && n >= 0.0 => Some(Self {
                latency: Some(self.latency.map_or(n, |prior| 0.75 * prior + 0.25 * n)),
                observed: now,
                ..Self::default()
            }),
            _ => None,
        }
    }

    fn rank(self, probing: bool, now: f64) -> (i8, f64) {
        if self.failures > 0 {
            let retry = self.observed + (5_u16 << (self.failures - 1).min(5)).min(120) as f64;
            if retry > now {
                return (3, retry);
            }
        }
        if self.probe_until > now {
            return (2, self.probe_until);
        }
        match self.latency {
            Some(latency) if self.failures == 0 => (if probing { -1 } else { 1 }, latency),
            _ => (0, 0.0),
        }
    }
}

/// Preserve configuration order for equally ranked routes, including first use.
pub fn rank_routes(
    samples: &[Sample],
    now: f64,
    limit: usize,
    ttl: f64,
) -> (Vec<usize>, Option<f64>) {
    let probing = samples.iter().any(|s| s.probe_until > now);
    let order = |index: usize| samples[index].rank(probing, now);
    let mut ranked: Vec<_> = (0..samples.len()).collect();
    ranked.sort_by(|&a, &b| {
        let (left, x) = order(a);
        let (right, y) = order(b);
        left.cmp(&right).then_with(|| x.total_cmp(&y))
    });
    ranked.truncate(limit);
    let probe = (samples.len() > 1 && ranked.first().is_some_and(|&i| order(i).0 == 0))
        .then_some(now + ttl.min(5.0));
    (ranked, probe)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn addresses_match_the_actual_transport() {
        assert_eq!(
            origin("https://Vendor.Example./api?q=x").unwrap(),
            "https://vendor.example:443"
        );
        assert_eq!(origin("http://[::1]:9090/x").unwrap(), "http://[::1]:9090");
        for bad in [
            "http://127.1",
            "http://localhost",
            "https://@example.org/",
            "https:///vendor",
            "https://a.example/\u{a0}",
            "https://a:0/",
            "https://host?",
            "https://user:pass@host",
            "http://2130706433",
        ] {
            assert!(!trusted_url(bad));
        }
        assert!(!trusted_url("http://proxy.test"));
    }
    #[test]
    fn route_id_matches_stored_connection_history() {
        let id = |raw| ProxyAddress::parse(raw, false).unwrap().route_id().unwrap();
        let stored = "ebf58578d4d1e0cfd8142d09341a8a20b17b3064da899ad12a97b10c949f6435";
        assert_eq!(id("https://proxy.test"), stored);
        assert_eq!(id("https://PROXY.test.:443/"), stored);
        assert_ne!(id("https://proxy.test:8443"), stored);
    }

    #[test]
    fn proxy_approval_and_transport_obey_the_same_destination_policy() {
        for raw in [
            "https://proxy.test/api",
            "https://user@proxy.test",
            "socks5://proxy.test",
            "http://host:0",
            "https://proxy.test?",
        ] {
            assert!(ProxyAddress::parse(raw, true).is_none());
        }
        assert!(ProxyAddress::parse("http://proxy.test", false).is_none());
        let tunnel = ProxyAddress::parse("http://proxy.test", true).unwrap();
        assert!(tunnel.connect_only);
        assert!(!tunnel.permits_destination(false, false));
        assert!(tunnel.permits_destination(true, true));
        for raw in [
            "https://proxy.test",
            "http://[::1]:8000",
            "http://127.0.0.1",
        ] {
            let proxy = ProxyAddress::parse(raw, true).unwrap();
            assert!(!proxy.connect_only);
            assert!(proxy.permits_destination(false, false));
            assert!(!proxy.permits_destination(false, true));
            assert!(proxy.permits_destination(true, true));
        }
    }
    #[test]
    fn one_probe_then_fastest_and_bounded_backoff() {
        let new = Sample::default();
        let healthy = new.measure(Some(1.0), 0.0).unwrap();
        let slow = healthy.measure(Some(2.0), 0.0).unwrap();
        let down = healthy.measure(None, 0.0).unwrap();
        let mut routes = [slow, new, new, down, healthy];
        assert_eq!(
            rank_routes(&routes, 0.0, 5, 300.0),
            (vec![1, 2, 4, 0, 3], Some(5.0))
        );
        routes[1].probe_until = 5.0;
        assert_eq!(rank_routes(&routes, 1.0, 2, 300.0), (vec![4, 0], None));
        assert_eq!(rank_routes(&routes, 5.0, 1, 1.0), (vec![1], Some(6.0)));
        assert_eq!(rank_routes(&routes, 5.0, 0, 300.0), (vec![], None));
        assert!(new.measure(Some(f64::NAN), 0.0).is_none());
    }
}

pub mod order;
pub mod routes;
