//! Response and receipt share a lifetime, including SSE backpressure and cancellation.
use super::RequestContext;
use super::{
    Failure, Shared, UNAVAILABLE, UNKNOWN,
    control::{Outcome, ProviderUsage, Report},
};
use crate::{
    providers::{Adapter, Operation, Sequence, media},
    sse::{Decoder, Frame},
    transport::read_body,
    usage::Usage,
};
use axum::{
    Json,
    body::{Body, Bytes},
    http::header,
    response::{IntoResponse, Response},
};
use futures_util::stream;
use serde_json::Value;

// One owner from admission until the final acknowledgement, including while the
// response body is suspended by backpressure. The control plane reconciles lost acknowledgements.
pub(super) struct Receipt {
    gateway: Shared,
    context: RequestContext,
    operation_id: String,
    usage: Option<Usage>,
    image_cost: Option<serde_json::Number>,
    inference_units: Option<u64>,
    needs_output_tokens: bool,
    pub(super) needs_usd: bool,
    pub(super) chat_stream_started: Option<std::time::Instant>,
    pub(super) direct: Option<super::settlement::SettlementGrant>,
    pub(super) proxy_connection: Option<crate::transport::ConnectionSample>,
    pub(super) attempt: Option<super::control::ProxyAttempt>,
    pending: Option<tokio_util::task::task_tracker::TaskTrackerToken>,
}

impl Receipt {
    pub(super) fn new(
        gateway: Shared,
        context: RequestContext,
        operation_id: String,
        operation: &Operation,
    ) -> Self {
        Self::start(
            gateway,
            context,
            operation_id,
            operation.needs_output_tokens(),
        )
    }

    pub(super) fn start(
        gateway: Shared,
        context: RequestContext,
        operation_id: String,
        needs_output_tokens: bool,
    ) -> Self {
        gateway.metrics.active.inc();
        Self {
            pending: Some(gateway.drain.pending.token()),
            gateway,
            context,
            operation_id,
            usage: None,
            image_cost: None,
            inference_units: None,
            needs_output_tokens,
            needs_usd: false,
            chat_stream_started: None,
            direct: None,
            proxy_connection: None,
            attempt: None,
        }
    }

    pub(super) async fn respond(
        mut self,
        result: reqwest::Response,
        model: String,
        shape: &Operation,
        adapter: Adapter,
        streaming: bool,
    ) -> Result<Response, Failure> {
        if streaming {
            return Ok(stream_response(
                self,
                result,
                model,
                shape.sequence(adapter),
            ));
        }
        let mime = result
            .headers()
            .get(header::CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .and_then(media::audio_response_type);
        let Some(buf) = read_body(result).await else {
            self.finish(Outcome::Unknown).await?;
            return Err(UNKNOWN);
        };
        if shape.is_audio() {
            // Binary audio has no token receipt. Keep the operation for reconciliation.
            self.finish_response(false).await?;
            let mime = mime.filter(|_| !buf.is_empty()).ok_or(UNKNOWN)?;
            return Ok(([(header::CONTENT_TYPE, mime)], buf).into_response());
        }
        let reply = serde_json::from_slice::<Value>(&buf).ok();
        let Some(mut reply) = reply.filter(|r| r["error"].is_null()) else {
            self.finish(Outcome::Unknown).await?;
            return Err(UNKNOWN);
        };
        let Some(complete) = shape.finish(adapter, &mut reply, &model, &mut self.usage) else {
            self.finish(Outcome::Unknown).await?;
            return Err(UNKNOWN);
        };
        if complete && self.usage.is_none() {
            self.image_cost = shape.image_cost(adapter, &reply);
        }
        self.finish_response(complete).await?;
        Ok(Json(reply).into_response())
    }

    fn submit(&mut self, outcome: Outcome) -> tokio::task::JoinHandle<Result<(), Failure>> {
        // Include scheduler delay and all retries in one measurement per receipt.
        let timer = self.gateway.metrics.confirmations.start_timer();
        // Move the existing lease into the spawned task. There must be no gap
        // where graceful shutdown can observe zero work between these owners.
        let pending = self.pending.take();
        let gateway = self.gateway.clone();
        let id = std::mem::take(&mut self.operation_id);
        let usage = self.usage.take();
        let image_cost = self.image_cost.take();
        let direct = self.direct.take();
        let units = self.inference_units;
        let proxy_connection = self.proxy_connection;
        let attempt = self.attempt;
        if outcome == Outcome::Unknown {
            gateway.metrics.uncertain.inc();
        }
        tokio::spawn(async move {
            let _guard = pending;
            let ack = gateway
                .finish(
                    &id,
                    outcome,
                    Report {
                        usage: match image_cost {
                            Some(cost) => Some(ProviderUsage::Image { cost }),
                            None => usage.as_ref().map(ProviderUsage::Tokens),
                        },
                        proxy_connection,
                        attempt,
                        inference_units: units,
                        direct,
                    },
                )
                .await;
            gateway.metrics.active.dec();
            timer.observe_duration();
            if ack.is_err() {
                gateway.metrics.unacknowledged.inc();
            }
            ack
        })
    }

    pub(super) async fn complete_inference(mut self, units: u64) -> Result<(), Failure> {
        self.inference_units = Some(units);
        self.finish(Outcome::Completed).await.map_err(|_| UNKNOWN)
    }

    async fn finish_response(self, complete: bool) -> Result<(), Failure> {
        let confirmed = complete
            && (self.image_cost.is_some()
                || self.usage.as_ref().is_some_and(|usage| {
                    (!self.needs_output_tokens || usage.completion_tokens.is_some())
                        && (!self.needs_usd || usage.cost.is_some())
                }));
        if confirmed
            && let Some(started) = self.chat_stream_started
            && let Some(tokens) = self
                .usage
                .as_ref()
                .and_then(|usage| usage.completion_tokens)
        {
            self.gateway
                .metrics
                .chat_stream
                .observe(started.elapsed().as_secs_f64());
            self.gateway.metrics.chat_stream_tokens.inc_by(tokens);
        }
        self.finish(if confirmed {
            Outcome::Completed
        } else {
            Outcome::Unknown
        })
        .await
        .map_err(|_| UNKNOWN)
    }

    pub(super) async fn finish(mut self, outcome: Outcome) -> Result<(), Failure> {
        // Dropping the HTTP handler cannot cancel a finish already in flight.
        self.submit(outcome).await.map_err(|_| UNAVAILABLE)?
    }
}

impl Drop for Receipt {
    fn drop(&mut self) {
        if self.pending.is_some() {
            // Only cancellation in the pre-delivery authorization window proves zero sends.
            let outcome = if self.attempt == Some(super::control::ProxyAttempt::NotSent) {
                Outcome::Rejected
            } else {
                Outcome::Unknown
            };
            drop(self.submit(outcome));
        }
    }
}

struct Events {
    receipt: Receipt,
    upstream: reqwest::Response,
    chunk: Bytes,
    decoder: Decoder,
    sequence: Sequence,
    alias: String,
}

fn stream_response(
    receipt: Receipt,
    upstream: reqwest::Response,
    alias: String,
    sequence: Sequence,
) -> Response {
    let events = Events {
        receipt,
        upstream,
        chunk: Bytes::new(),
        decoder: Decoder::default(),
        sequence,
        alias,
    };
    let body = stream::unfold(Some(events), |state| async move {
        let mut events = state?;
        let frame = events.next_frame().await;
        let (bytes, next) = match frame {
            Some(Frame::Delta(bytes)) => (bytes, Some(events)),
            terminal => {
                let (bytes, complete) = match terminal {
                    Some(Frame::Terminal(bytes, complete)) => (Some(bytes), complete),
                    _ => {
                        events.receipt.gateway.metrics.interrupted.inc();
                        (None, false)
                    }
                };
                let context = events.receipt.context.clone();
                let ack = events.receipt.finish_response(complete).await;
                let terminal = bytes
                    .filter(|_| ack.is_ok())
                    .unwrap_or_else(|| context.interrupted());
                (terminal, None)
            }
        };
        Some((Ok::<_, std::convert::Infallible>(bytes), next))
    });
    (
        [(header::CONTENT_TYPE, "text/event-stream")],
        Body::from_stream(body),
    )
        .into_response()
}

impl Events {
    async fn next_frame(&mut self) -> Option<Frame> {
        loop {
            if let Some(event) = self.decoder.next(&mut self.chunk).ok()? {
                return self
                    .sequence
                    .accept(event, &self.alias, &mut self.receipt.usage);
            }
            self.chunk = self.upstream.chunk().await.ok()??;
        }
    }
}
