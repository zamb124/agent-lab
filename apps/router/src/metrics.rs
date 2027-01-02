//! Per-process telemetry. All series are fixed at startup, with no request-derived labels.
use prometheus::{Encoder, Histogram, HistogramOpts, IntCounter, IntGauge, Registry, TextEncoder};

const STAGES: [&str; 9] = [
    "identity",
    "roles",
    "planning",
    "egress",
    "key_lock",
    "company_lock",
    "resolve",
    "reserve",
    "commit",
];

const INFERENCE: [(&str, &str); 6] = [
    ("embeddings", "embedding"),
    ("rerank", "rerank"),
    ("audio/transcriptions", "stt"),
    ("audio/speech", "tts"),
    ("audio/vad", "vad"),
    ("chat/completions", "chat"),
];
const EXECUTION: [&str; 2] = ["queue", "compute"];

pub struct Metrics {
    registry: Registry,
    stages: Vec<Histogram>,
    inference: Vec<Vec<Histogram>>,
    pub chat_stream: Histogram,
    pub chat_stream_tokens: IntCounter,
    pub admissions: Histogram,
    pub catalogs: Histogram,
    pub inference_admissions: Histogram,
    pub reconnects: Histogram,
    pub confirmations: Histogram,
    pub confirmation_retries: IntCounter,
    pub proxy_connect: Histogram,
    pub upstream_headers: Histogram,
    pub attempts: IntCounter,
    pub replacements: IntCounter,
    pub model_fallbacks: IntCounter,
    pub active: IntGauge,
    pub interrupted: IntCounter,
    pub uncertain: IntCounter,
    pub unacknowledged: IntCounter,
    pub direct_receipts: IntCounter,
    pub deferred: IntCounter,
    pub not_deferred: IntCounter,
    pub confirmed_by_store: IntCounter,
    pub recovered: IntCounter,
    pub recovery_errors: IntCounter,
    pub recovery_stopped: IntCounter,
    pub review_waiting: IntGauge,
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
                0.001, 0.005, 0.008, 0.010, 0.012, 0.015, 0.025, 0.05, 0.1, 0.25, 0.5, 1., 2., 5.,
                15., 60., 180.,
            ]))?;
            registry.register(Box::new(metric.clone()))?;
            Ok(metric)
        };
        let active = IntGauge::new(
            "router_active_operations",
            "Admitted operations awaiting a final acknowledgement or delivery failure.",
        )?;
        registry.register(Box::new(active.clone()))?;
        let review_waiting = IntGauge::new(
            "router_review_waiting",
            "At least one overdue operation awaits delivery to the System review queue.",
        )?;
        registry.register(Box::new(review_waiting.clone()))?;
        Ok(Self {
            active,
            review_waiting,
            chat_stream: latency(
                "router_inference_chat_stream_seconds",
                "Local chat response headers to complete SSE, including downstream backpressure.",
            )?,
            chat_stream_tokens: counter(
                "router_inference_chat_stream_tokens_total",
                "Reported completion tokens from complete local chat streams.",
            )?,
            inference: INFERENCE
                .iter()
                .map(|&(_, kind)| {
                    EXECUTION
                        .iter()
                        .map(|&step| {
                            // For streams the device returns a response before the body is sent.
                            let (stage, help) = match (kind, step) {
                                ("chat", "compute") => ("ready", "Device start to local chat response readiness."),
                                _ => (step, "Time observed per local request, including shared batch execution."),
                            };
                            latency(&format!("router_inference_{kind}_{stage}_seconds"), help)
                        })
                        .collect::<prometheus::Result<_>>()
                })
                .collect::<prometheus::Result<_>>()?,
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
                "Admission duration through PostgreSQL or control, including failures.",
            )?,
            catalogs: latency(
                "router_catalog_seconds",
                "Authenticated catalog lookup, including failures.",
            )?,
            inference_admissions: latency(
                "router_inference_admission_seconds",
                "Internal inference admission on control, excluding replica execution.",
            )?,
            reconnects: latency(
                "router_reconnect_seconds",
                "Authorization of a network path change through PostgreSQL or control, including failures.",
            )?,
            confirmations: latency(
                "router_confirmation_seconds",
                "Receipt submission through acknowledgement, including failed attempts.",
            )?,
            direct_receipts: counter(
                "router_receipts_direct_total",
                "Direct receipt confirmations acknowledged by PostgreSQL.",
            )?,
            confirmed_by_store: counter(
                "router_receipts_confirmed_by_store_total",
                "Lost acknowledgements verified against the original committed receipt.",
            )?,
            not_deferred: counter(
                "router_receipts_not_deferred_total",
                "Unhandled confirmations for closed, missing or conflicting operations.",
            )?,
            deferred: counter("router_receipts_deferred_total", "Receipts preserved for later delivery.")?,
            recovered: counter("router_receipts_recovered_total", "Deferred confirmations acknowledged by Billing.")?,
            recovery_errors: counter("router_receipt_storage_errors_total", "Failed receipt store commands.")?,
            recovery_stopped: counter("router_receipts_stopped_total", "Deferred confirmations requiring review.")?,
            confirmation_retries: counter(
                "router_confirmation_retries_total",
                "Resubmissions of the same receipt after transient acknowledgement loss.",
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
    pub fn observe_identity(&self, identity: std::time::Duration, roles: std::time::Duration) {
        self.stages[0].observe(identity.as_secs_f64());
        self.stages[1].observe(roles.as_secs_f64());
    }

    pub fn observe_admission(&self, timing: &str) {
        Self::observe(timing, STAGES, &self.stages, 5000.0);
    }

    pub fn observe_replica(&self, method: &str, headers: &axum::http::HeaderMap) {
        let mut values = headers.get_all("server-timing").iter();
        if let Some(timing) = values.next().and_then(|v| v.to_str().ok())
            && values.next().is_none()
        {
            self.observe_inference(method, timing);
        }
    }

    fn observe_inference(&self, method: &str, timing: &str) {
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
    fn chat_timing_is_single_source_and_keeps_response_readiness_separate() {
        let metrics = Metrics::new().unwrap();
        let mut headers = axum::http::HeaderMap::new();
        headers.insert(
            "server-timing",
            "queue;dur=55, compute;dur=240".parse().unwrap(),
        );
        metrics.observe_replica("chat/completions", &headers);
        headers.append("server-timing", "queue;dur=1".parse().unwrap());
        metrics.observe_replica("chat/completions", &headers);
        let text = String::from_utf8(metrics.encode().unwrap()).unwrap();
        assert!(text.contains("router_inference_chat_queue_seconds_count 1\n"));
        assert!(text.contains("router_inference_chat_ready_seconds_sum 0.24\n"));
        assert!(!text.contains("router_inference_chat_compute"));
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
