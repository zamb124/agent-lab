//! Per-process telemetry. All series are fixed at startup, with no request-derived labels.
use prometheus::{Encoder, Histogram, HistogramOpts, IntCounter, IntGauge, Registry, TextEncoder};

const STAGES: [&str; 8] = [
    "identity",
    "roles",
    "egress",
    "key_lock",
    "company_lock",
    "resolve",
    "reserve",
    "commit",
];

const INFERENCE: [(&str, &str); 5] = [
    ("embeddings", "embedding"),
    ("rerank", "rerank"),
    ("audio/transcriptions", "stt"),
    ("audio/speech", "tts"),
    ("audio/vad", "vad"),
];
const EXECUTION: [&str; 2] = ["queue", "compute"];

pub struct Metrics {
    registry: Registry,
    stages: Vec<Histogram>,
    inference: Vec<Vec<Histogram>>,
    pub admissions: Histogram,
    pub confirmations: Histogram,
    pub proxy_connect: Histogram,
    pub upstream_headers: Histogram,
    pub attempts: IntCounter,
    pub replacements: IntCounter,
    pub model_fallbacks: IntCounter,
    pub active: IntGauge,
    pub interrupted: IntCounter,
    pub uncertain: IntCounter,
    pub unacknowledged: IntCounter,
}

impl Metrics {
    pub fn new() -> prometheus::Result<Self> {
        let registry = Registry::new();
        let counter = |name, help| -> prometheus::Result<IntCounter> {
            let metric = IntCounter::new(name, help)?;
            registry.register(Box::new(metric.clone()))?;
            Ok(metric)
        };
        let latency = |name: &str, help: &str| -> prometheus::Result<Histogram> {
            let metric = Histogram::with_opts(HistogramOpts::new(name, help).buckets(vec![
                0.001, 0.005, 0.010, 0.015, 0.025, 0.05, 0.1, 0.25, 0.5, 1., 2., 5., 15., 60., 180.,
            ]))?;
            registry.register(Box::new(metric.clone()))?;
            Ok(metric)
        };
        let active = IntGauge::new(
            "router_active_operations",
            "Admitted operations awaiting final submission.",
        )?;
        registry.register(Box::new(active.clone()))?;
        Ok(Self {
            active,
            inference: INFERENCE.iter().map(|(_, kind)| {
                EXECUTION.iter().map(|step| latency(
                    &format!("router_inference_{kind}_{step}_seconds"),
                    "Time observed per completed local request, including shared execution of its batch.",
                )).collect::<prometheus::Result<_>>()
            }).collect::<prometheus::Result<_>>()?,
            stages: STAGES
                .iter()
                .map(|stage| {
                    latency(
                        &format!("router_admission_{stage}_seconds"),
                        "Duration of one stage reported by the internal admission handler.",
                    )
                })
                .collect::<prometheus::Result<_>>()?,
            admissions: latency(
                "router_admission_seconds",
                "Control admission duration including failures.",
            )?,
            confirmations: latency(
                "router_confirmation_seconds",
                "Receipt submission through control acknowledgement, including failed attempts.",
            )?,
            proxy_connect: latency(
                "router_proxy_connect_seconds",
                "Successful new proxy connections including CONNECT and TLS, excluding upstream processing.",
            )?,
            upstream_headers: latency(
                "router_upstream_headers_seconds",
                "Upstream attempt through response headers or transport failure.",
            )?,
            model_fallbacks: counter(
                "router_model_fallbacks_total",
                "Explicit public fallback models admitted after a confirmed provider refusal.",
            )?,
            replacements: counter(
                "router_proxy_replacements_total",
                "Alternate proxy grants accepted after a confirmed connect failure.",
            )?,
            attempts: counter(
                "router_upstream_attempts_total",
                "Upstream POST attempts, including failed connections.",
            )?,
            interrupted: counter(
                "router_interrupted_streams_total",
                "Streams ending without a valid terminal frame.",
            )?,
            uncertain: counter(
                "router_unknown_outcomes_total",
                "Operations requiring reconciliation after dispatch or cancellation.",
            )?,
            unacknowledged: counter(
                "router_finish_errors_total",
                "Missing or invalid control acknowledgements.",
            )?,
            registry,
        })
    }

    /// Consume only the private control contract. Ignore duplicate or malformed entries.
    pub fn observe_admission(&self, timing: &str) {
        Self::observe(timing, STAGES, &self.stages, 5000.0);
    }

    pub fn observe_inference(&self, method: &str, timing: &str) {
        if let Some(index) = INFERENCE.iter().position(|(path, _)| *path == method) {
            Self::observe(timing, EXECUTION, &self.inference[index], 300000.0);
        }
    }

    fn observe<const N: usize>(timing: &str, names: [&str; N], metrics: &[Histogram], limit: f64) {
        let mut seen = [false; N];
        for entry in timing.split(',') {
            let Some((name, raw)) = entry.trim().split_once(";dur=") else {
                continue;
            };
            let Some(index) = names.iter().position(|stage| *stage == name) else {
                continue;
            };
            let Ok(ms) = raw.parse::<f64>() else { continue };
            if !seen[index] && (0.0..=limit).contains(&ms) {
                seen[index] = true;
                metrics[index].observe(ms / 1000.0);
            }
        }
    }

    pub fn encode(&self) -> prometheus::Result<Vec<u8>> {
        let mut buffer = Vec::new();
        TextEncoder::new().encode(&self.registry.gather(), &mut buffer)?;
        Ok(buffer)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inference_series_are_bounded_by_method_and_stage() {
        let metrics = Metrics::new().unwrap();
        metrics.observe_inference(
            "embeddings",
            "queue;dur=20, compute;dur=6000, queue;dur=9999",
        );
        metrics.observe_inference("private", "queue;dur=1234");
        metrics.observe_inference("rerank", "queue;dur=NaN, compute;dur=-5");
        assert_eq!(metrics.inference[0][0].get_sample_sum(), 0.02);
        assert_eq!(metrics.inference[0][1].get_sample_sum(), 6.0);
        assert!(
            metrics.inference[1..]
                .iter()
                .flatten()
                .all(|h| h.get_sample_count() == 0)
        );
    }

    #[test]
    fn admission_series_are_bounded_and_have_seconds_units() {
        let metrics = Metrics::new().unwrap();
        metrics.observe_admission("identity;dur=12, identity;dur=24, roles;dur=NaN, egress;dur=-1, key_lock;dur=5001, private;dur=2");
        assert_eq!(metrics.stages[0].get_sample_count(), 1);
        assert_eq!(metrics.stages[0].get_sample_sum(), 0.012);
        assert!(
            metrics.stages[1..]
                .iter()
                .all(|m| m.get_sample_count() == 0)
        );
        assert!(
            !String::from_utf8(metrics.encode().unwrap())
                .unwrap()
                .contains("private")
        );
    }
}
