//! Shared request transport. The caller decides when another attempt is permitted.
use std::{
    cell::Cell,
    sync::{Arc, Mutex},
    task::Poll,
    time::Duration,
};
use tokio::time::{Instant, sleep};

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

// Only Python callers use independent connect and response timeouts.
// Router supplies an absolute deadline for the entire logical operation.
struct HeaderClock {
    deadline: Cell<Instant>,
    timeout: Duration,
}

tokio::task_local! {
    static HEADER_CLOCK: HeaderClock;
}

fn start_phase(connection_budget: Duration) {
    let _ = HEADER_CLOCK.try_with(|clock| {
        clock
            .deadline
            .set(Instant::now() + connection_budget + clock.timeout);
    });
}

// Hyper can pull upload chunks from a different task. Only streaming requests
// need this clock. Empty chunks must not keep an idle connection alive.
#[derive(Clone, Default)]
pub struct UploadProgress(Arc<Mutex<Option<Instant>>>);

impl UploadProgress {
    pub fn record(&self, bytes: usize) {
        if bytes != 0
            && let Ok(mut last) = self.0.lock()
        {
            *last = Some(Instant::now());
        }
    }

    fn last_chunk(&self) -> Option<Instant> {
        *self.0.lock().ok()?
    }
}

pub async fn send_with_timeout(
    request: reqwest::RequestBuilder,
    timeout: Duration,
    upload: Option<&UploadProgress>,
) -> Option<(reqwest::Result<reqwest::Response>, Option<ConnectionSample>)> {
    let clock = HeaderClock {
        deadline: Cell::new(Instant::now() + timeout),
        timeout,
    };
    HEADER_CLOCK
        .scope(clock, async {
            let mut send = std::pin::pin!(send_upstream(request));
            let mut timer = std::pin::pin!(sleep(timeout));
            std::future::poll_fn(|cx| {
                // Poll the connector first. Its timeout is positive evidence even when
                // the application read and connection deadlines coincide.
                if let Poll::Ready(result) = send.as_mut().poll(cx) {
                    return Poll::Ready(Some(result));
                }
                let deadline = HEADER_CLOCK.with(|c| c.deadline.get());
                if timer.deadline() != deadline {
                    timer.as_mut().reset(deadline);
                }
                if timer.as_mut().poll(cx).is_pending() {
                    return Poll::Pending;
                }
                // Check upload progress only when the previous idle deadline expires.
                if let Some(last) = upload.and_then(UploadProgress::last_chunk) {
                    let next = last + timeout;
                    if next > deadline {
                        HEADER_CLOCK.with(|c| c.deadline.set(next));
                        timer.as_mut().reset(next);
                        return timer.as_mut().poll(cx).map(|_| None);
                    }
                }
                Poll::Ready(None)
            })
            .await
        })
        .await
}

// Only a newly established connection reaches this layer. Reusing a pooled connection
// and waiting for model output never contribute to this histogram.
async fn time_connection<T, E>(
    future: impl Future<Output = Result<T, E>>,
    proxy: bool,
    connect_timeout: Duration,
    observe: impl Fn(Duration),
) -> Result<T, E> {
    start_phase(connect_timeout);
    let started = std::time::Instant::now();
    let result = future.await;
    start_phase(Duration::ZERO);
    let observation = match (proxy, result.is_ok()) {
        (true, true) => {
            let elapsed = started.elapsed();
            observe(elapsed);
            Some(ConnectionSample::Established(elapsed))
        }
        (true, false) => Some(ConnectionSample::Failed),
        (false, false) => Some(ConnectionSample::DirectFailed),
        (false, true) => None,
    };
    let _ = CONNECTION_SAMPLE.try_with(|slot| slot.set(observation));
    result
}

pub fn client_builder(
    proxy: Option<reqwest::Proxy>,
    connect_timeout: Duration,
    observe: impl Fn(Duration) + Clone + Send + Sync + 'static,
) -> reqwest::ClientBuilder {
    let proxied = proxy.is_some();
    let mut builder = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never());
    if let Some(proxy) = proxy {
        builder = builder.proxy(proxy);
    }
    let timing = tower::util::MapFutureLayer::new(move |future| {
        time_connection(future, proxied, connect_timeout, observe.clone())
    });
    builder
        .connector_layer(tower::timeout::TimeoutLayer::new(connect_timeout))
        .connector_layer(timing)
}

/// Bound a response even when the server omits its length.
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
