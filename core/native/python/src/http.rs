use std::{
    sync::{Arc, Once},
    time::Duration,
};

use linnex_http_core::routes::{Outcome, Plan, Policy, Strategy};
use linnex_http_transport::{
    ConnectionSample, UploadProgress, client_builder, connect_failed_before_send, send_with_timeout,
};
use pyo3::{
    exceptions::{PyException, PyStopAsyncIteration, PyValueError},
    prelude::*,
    types::PyBytes,
};
use pyo3_async_runtimes::{
    into_future_with_locals,
    tokio::{future_into_py, get_current_locals},
};
use reqwest::{
    Body, Client, Method, Proxy, Response,
    header::{HeaderMap, HeaderName, HeaderValue},
};
use tokio::sync::Mutex;

pyo3::create_exception!(linnex_native, TransportError, PyException);

#[pyfunction]
fn router_choices(mode: &str, flexible: bool) -> Vec<&'static str> {
    linnex_http_core::order::choices(mode, flexible)
}

#[pyfunction]
fn restrict_router_mode(mode: &str, owner_matches: bool, proxy_required: bool) -> &'static str {
    linnex_http_core::order::restrict(mode, owner_matches, proxy_required)
}

#[pyfunction]
fn router_order(mode: &str) -> Option<(&'static str, Option<&'static str>)> {
    use linnex_http_core::order::{Order, Route};
    let name = |route| match route {
        Route::Direct => "direct",
        Route::Proxy => "proxy",
    };
    let order = Order::from_policy(mode)?;
    Some((name(order.primary), order.alternate.map(name)))
}

#[pyclass(module = "linnex_native")]
struct RoutePlan(Plan);

#[pymethods]
impl RoutePlan {
    #[new]
    #[allow(clippy::too_many_arguments)]
    fn new(
        strategy: &str,
        method: &str,
        has_body: bool,
        direct_attempts: usize,
        proxy_enabled: bool,
        remember: bool,
        retry_401: bool,
        oauth_final_attempts: Option<usize>,
    ) -> PyResult<Self> {
        let strategy = Strategy::parse(strategy)
            .ok_or_else(|| PyValueError::new_err("Unknown proxy strategy"))?;
        let policy = Policy {
            strategy,
            direct_attempts,
            oauth_final_attempts,
            proxy_enabled,
            remember,
            retry_401,
        };
        Plan::new(policy, method, has_body)
            .map(Self)
            .map_err(PyValueError::new_err)
    }
    #[getter]
    fn learns(&self) -> bool {
        self.0.learns()
    }
    fn prefer_proxy(&mut self) {
        self.0.prefer_proxy();
    }
    #[getter]
    fn proxy_index(&self) -> Option<usize> {
        self.0.proxy_index()
    }
    fn inspect_body(&self, status: u16) -> bool {
        self.0.inspect_body(status)
    }
    fn response(&mut self, status: u16, text: &str, more: bool) -> (bool, Option<bool>) {
        self.0.advance(Outcome::Response(status, text), more)
    }
    fn failure(&mut self, read_timeout: bool, more: bool) -> (bool, Option<bool>) {
        self.0.advance(
            if read_timeout {
                Outcome::ReadTimeout
            } else {
                Outcome::ConnectFailed
            },
            more,
        )
    }
}

fn duration(seconds: f64) -> PyResult<Duration> {
    Duration::try_from_secs_f64(seconds).map_err(|_| PyValueError::new_err("Invalid HTTP timeout"))
}

fn failure(error: &reqwest::Error, before_send: bool, proxy: bool) -> PyErr {
    // Never return reqwest's diagnostic: URLs can contain query secrets or proxy credentials.
    TransportError::new_err(match (before_send, error.is_timeout(), proxy) {
        (true, true, _) => "connect_timeout",
        (true, false, true) => "proxy",
        (true, false, false) => "connect",
        (false, true, _) => "read_timeout",
        _ => "read",
    })
}

#[pyclass(module = "linnex_native", frozen)]
struct HttpClient {
    inner: Client,
    proxied: bool,
    timeout: Duration,
}

type Headers = Vec<(Vec<u8>, Vec<u8>)>;

fn headers(pairs: Headers) -> PyResult<HeaderMap> {
    let mut headers = HeaderMap::new();
    for (name, value) in pairs {
        let name = HeaderName::from_bytes(&name)
            .map_err(|_| PyValueError::new_err("Invalid HTTP header name"))?;
        let value = HeaderValue::from_bytes(&value)
            .map_err(|_| PyValueError::new_err("Invalid HTTP header value"))?;
        headers
            .try_append(name, value)
            .map_err(|_| PyValueError::new_err("Too many HTTP headers"))?;
    }
    Ok(headers)
}

fn streaming_body(
    py: Python<'_>,
    source: Bound<'_, PyAny>,
    progress: UploadProgress,
) -> PyResult<Body> {
    let stream = source.call_method0("__aiter__")?.unbind();
    let locals = get_current_locals(py)?;
    let chunks = futures_util::stream::try_unfold(
        (stream, locals, progress),
        |(stream, locals, progress)| async move {
            let next = Python::attach(|py| {
                into_future_with_locals(&locals, stream.bind(py).call_method0("__anext__")?)
            })?;
            match next.await {
                Ok(bytes) => {
                    let chunk = Python::attach(|py| bytes.extract::<Vec<u8>>(py))?;
                    progress.record(chunk.len());
                    Ok::<_, PyErr>(Some((chunk, (stream, locals, progress))))
                }
                Err(err) if Python::attach(|py| err.is_instance_of::<PyStopAsyncIteration>(py)) => {
                    Ok(None)
                }
                Err(err) => Err(err),
            }
        },
    );
    Ok(Body::wrap_stream(chunks))
}

#[pymethods]
impl HttpClient {
    #[new]
    fn new(connect_timeout: f64, timeout: f64, proxy: Option<&str>) -> PyResult<Self> {
        let proxy = proxy
            .map(Proxy::all)
            .transpose()
            .map_err(|_| PyValueError::new_err("Invalid proxy URL"))?;
        let proxied = proxy.is_some();
        let timeout = duration(timeout)?;
        let builder = client_builder(proxy, duration(connect_timeout)?, |_| {});
        let inner = builder
            .pool_idle_timeout(Duration::from_secs(5))
            .build()
            .map_err(|_| PyValueError::new_err("Invalid HTTP client configuration"))?;
        Ok(Self {
            inner,
            proxied,
            timeout,
        })
    }

    fn send<'py>(
        &self,
        py: Python<'py>,
        method: &str,
        url: &str,
        pairs: Headers,
        source: Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let method = Method::from_bytes(method.as_bytes())
            .map_err(|_| PyValueError::new_err("Invalid HTTP method"))?;
        let mut request = self.inner.request(method, url).headers(headers(pairs)?);
        let progress = if let Ok(bytes) = source.cast::<PyBytes>() {
            request = request.body(bytes.as_bytes().to_vec());
            None
        } else if source.is_none() {
            None
        } else {
            let progress = UploadProgress::default();
            request = request.body(streaming_body(py, source, progress.clone())?);
            Some(progress)
        };
        let proxied = self.proxied;
        let timeout = self.timeout;
        future_into_py(py, async move {
            let (result, sample) = send_with_timeout(request, timeout, progress.as_ref())
                .await
                .ok_or_else(|| TransportError::new_err("read_timeout"))?;
            let before_send = connect_failed_before_send(&result, sample);
            let response = result.map_err(|e| failure(&e, before_send, proxied))?;
            let elapsed = match sample {
                Some(ConnectionSample::Established(duration)) => Some(duration.as_secs_f64()),
                _ => None,
            };
            let pairs: Headers = response
                .headers()
                .iter()
                .map(|(key, value)| (key.as_str().as_bytes().to_vec(), value.as_bytes().to_vec()))
                .collect();
            let status = response.status().as_u16();
            let version = format!("{:?}", response.version());
            Ok((
                status,
                pairs,
                version,
                elapsed,
                HttpBody {
                    inner: Arc::new(Mutex::new(Some(response))),
                    timeout,
                },
            ))
        })
    }
}

#[pyclass(module = "linnex_native", frozen)]
struct HttpBody {
    inner: Arc<Mutex<Option<Response>>>,
    timeout: Duration,
}

#[pymethods]
impl HttpBody {
    fn chunk<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let body = self.inner.clone();
        let timeout = self.timeout;
        future_into_py(py, async move {
            let mut slot = body.lock().await;
            let Some(response) = slot.as_mut() else {
                return Ok(None);
            };
            let chunk = tokio::time::timeout(timeout, response.chunk())
                .await
                .map_err(|_| TransportError::new_err("read_timeout"))?
                .map_err(|err| failure(&err, false, false))?;
            match chunk {
                Some(bytes) => Ok(Some(Python::attach(|py| PyBytes::new(py, &bytes).unbind()))),
                None => {
                    *slot = None;
                    Ok(None)
                }
            }
        })
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    static INIT: Once = Once::new();
    INIT.call_once(|| {
        let mut builder = tokio::runtime::Builder::new_multi_thread();
        builder
            .enable_all()
            .worker_threads(2)
            .thread_name("linnex-http");
        pyo3_async_runtimes::tokio::init(builder);
    });
    m.add("TransportError", m.py().get_type::<TransportError>())?;
    m.add_function(wrap_pyfunction!(router_choices, m)?)?;
    m.add_function(wrap_pyfunction!(restrict_router_mode, m)?)?;
    m.add_function(wrap_pyfunction!(router_order, m)?)?;
    m.add_class::<RoutePlan>()?;
    m.add_class::<HttpClient>()?;
    m.add_class::<HttpBody>()
}
