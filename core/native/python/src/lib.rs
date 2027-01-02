mod authz;
mod billing;
mod http;
use linnex_billing_core::{Counts, Error, admission, amount, quote, uncached, usd_charge};
use linnex_capabilities::PublicationScope;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::collections::HashMap;

pyo3::create_exception!(linnex_native, MissingCacheEvidence, PyValueError);

fn billing_error(error: Error) -> PyErr {
    match error {
        Error::Invalid(message) => PyValueError::new_err(message),
        Error::Missing(message) => MissingCacheEvidence::new_err(message),
    }
}

#[pyfunction]
fn charge_units(unit: &str, quantity: u64) -> PyResult<String> {
    let unit = amount(unit).map_err(billing_error)?;
    Ok(linnex_billing_core::unit_charge(&unit, quantity).to_string())
}

#[pyfunction]
fn effective_rate(base: &str, multiplier: &str) -> PyResult<String> {
    Ok(linnex_billing_core::effective_rate(base, multiplier)
        .map_err(billing_error)?
        .to_string())
}

#[pyfunction]
fn router_turn_key(wire: &str, attempt: u64) -> PyResult<(String, String)> {
    admission::turn_key_wire(wire, attempt)
        .ok_or_else(|| PyValueError::new_err("Invalid Router turn identity"))
}

#[pyfunction]
fn router_scope_digest(
    company: &str,
    project: &str,
    principal: &str,
    key: &str,
    attempt: usize,
) -> String {
    admission::scope_digest(company, project, principal, key, attempt)
}

#[pyfunction]
fn router_selection_digest(terms: Vec<admission::Selection>) -> String {
    admission::selection_digest(&terms)
}

#[pyfunction]
fn router_image_error(editing: bool, projection: &str) -> PyResult<Option<&'static str>> {
    linnex_billing_core::image::validate_wire(editing, projection)
        .map_err(|_| PyValueError::new_err("Invalid Router image dimensions"))
}

#[pyfunction]
fn router_destination_digest(adapter: &str, endpoint: &str, model: &str) -> String {
    admission::destination_digest(adapter, endpoint, model)
}

#[pyfunction]
fn token_rates(
    prices: HashMap<String, String>,
    multipliers: HashMap<String, String>,
) -> PyResult<[Option<String>; 8]> {
    let rates = linnex_billing_core::token_rates(&prices, &multipliers).map_err(billing_error)?;
    Ok(rates.map(|rate| rate.map(|n| n.to_string())))
}

#[pyfunction]
fn charge_usd(usd: &str, rate: &str, multiplier: &str) -> PyResult<String> {
    Ok(usd_charge(usd, rate, multiplier)
        .map_err(billing_error)?
        .to_string())
}

#[pyfunction]
fn validate_totals(
    prompt: u64,
    output: Option<u64>,
    total: Option<u64>,
    reasoning: Option<u64>,
) -> PyResult<()> {
    linnex_billing_core::validate_totals(prompt, output, total, reasoning).map_err(billing_error)
}

#[pyfunction]
fn validate_amount(value: &str) -> PyResult<()> {
    amount(value).map(|_| ()).map_err(billing_error)
}

#[pyfunction]
fn validate_prompt(prompt: u64, counts: Counts) -> PyResult<()> {
    uncached(prompt, counts).map_err(billing_error)?;
    Ok(())
}

type Quote = (String, Vec<(&'static str, u64, String, String)>);

#[pyfunction]
fn quote_tokens(
    prompt: u64,
    output: u64,
    counts: Counts,
    prices: [Option<String>; 8],
) -> PyResult<Quote> {
    let mut rates = std::array::from_fn(|_| None);
    for (rate, price) in rates.iter_mut().zip(prices) {
        *rate = price
            .as_deref()
            .map(amount)
            .transpose()
            .map_err(billing_error)?;
    }
    let (total, lines) = quote(prompt, output, counts, rates).map_err(billing_error)?;
    Ok((
        total.to_string(),
        lines
            .into_iter()
            .map(|(name, n, rate, cost)| (name, n, rate.to_string(), cost.to_string()))
            .collect(),
    ))
}

type WireSample = (f64, Option<f64>, u8, f64);

fn sample(value: Option<WireSample>) -> linnex_http_core::Sample {
    let (observed, latency, failures, probe_until) = value.unwrap_or_default();
    linnex_http_core::Sample {
        observed,
        latency,
        failures,
        probe_until,
    }
}

#[pyfunction]
fn measure_route(
    prior: Option<WireSample>,
    seconds: Option<f64>,
    now: f64,
) -> PyResult<WireSample> {
    let result = sample(prior)
        .measure(seconds, now)
        .ok_or_else(|| PyValueError::new_err("Invalid connection duration"))?;
    Ok((
        result.observed,
        result.latency,
        result.failures,
        result.probe_until,
    ))
}

#[pyfunction]
fn rank_routes(
    samples: Vec<Option<WireSample>>,
    now: f64,
    limit: usize,
    ttl: f64,
) -> (Vec<usize>, Option<f64>) {
    let data: Vec<_> = samples.into_iter().map(sample).collect();
    linnex_http_core::rank_routes(&data, now, limit, ttl)
}

#[pyfunction]
fn trusted_router_url(url: &str) -> bool {
    linnex_http_core::trusted_url(url)
}

#[pyfunction]
fn approved_proxy_route(
    server: &str,
    allow_http_connect: bool,
    secure_destination: bool,
    authenticated: bool,
) -> Option<(String, bool)> {
    let proxy = linnex_http_core::ProxyAddress::parse(server, allow_http_connect)?;
    if !proxy.permits_destination(secure_destination, authenticated) {
        return None;
    }
    Some((proxy.route_id()?, proxy.connect_only))
}

#[pyfunction]
fn normalized_http_origin(absolute_url: &str) -> PyResult<String> {
    linnex_http_core::origin(absolute_url)
        .ok_or_else(|| PyValueError::new_err("egress preference requires absolute URL with host"))
}

#[pyfunction]
fn verify_signed_payload<'py>(
    py: Python<'py>,
    public: &[u8],
    token: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    let payload = linnex_capabilities::Verifier::from_raw(public)
        .and_then(|verifier| verifier.verify(token))
        .map_err(|_| PyValueError::new_err("Invalid execution token signature"))?;
    Ok(PyBytes::new(py, &payload))
}

fn publication_bytes<'py>(
    py: Python<'py>,
    scope: PublicationScope<'_>,
) -> PyResult<Bound<'py, PyBytes>> {
    let encoded = scope
        .encode()
        .map_err(|_| PyValueError::new_err("Invalid Router publication context"))?;
    Ok(PyBytes::new(py, &encoded))
}

#[pyfunction]
fn router_readiness_aad<'py>(py: Python<'py>, release: &str) -> PyResult<Bound<'py, PyBytes>> {
    publication_bytes(py, PublicationScope::Readiness { release })
}

#[pyfunction(signature = (*, company, project, principal, release, model, method, target, revision))]
#[allow(clippy::too_many_arguments)]
fn router_publication_aad<'py>(
    py: Python<'py>,
    company: &str,
    project: &str,
    principal: &str,
    release: &str,
    model: &str,
    method: &str,
    target: &str,
    revision: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    publication_bytes(
        py,
        PublicationScope::Route {
            company,
            project,
            principal,
            release,
            model,
            method,
            target,
            revision,
        },
    )
}

#[pyfunction]
fn rerank_scope(
    company: &str,
    project: &str,
    model: &str,
    generation: &str,
    revision: &str,
) -> String {
    linnex_capabilities::rerank_scope(company, project, model, generation, revision)
}

#[pyfunction]
fn inference_digest(content_type: &str, body: &[u8]) -> String {
    linnex_capabilities::inference_digest(content_type, body)
}

#[pyfunction]
fn turn_body_digest(body: &[u8]) -> String {
    linnex_capabilities::turn_body_digest(body)
}

#[pyfunction]
fn sign_payload(seed: &[u8], payload: &[u8]) -> PyResult<String> {
    let issuer = linnex_capabilities::Issuer::from_seed(seed)
        .map_err(|_| PyValueError::new_err("Invalid issuer key"))?;
    Ok(issuer.sign(payload))
}

#[pymodule(gil_used = false)]
fn linnex_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    http::register(m)?;
    authz::register(m)?;
    billing::register(m)?;
    m.add_function(wrap_pyfunction!(verify_signed_payload, m)?)?;
    m.add_function(wrap_pyfunction!(sign_payload, m)?)?;
    m.add_function(wrap_pyfunction!(turn_body_digest, m)?)?;
    m.add_function(wrap_pyfunction!(router_readiness_aad, m)?)?;
    m.add_function(wrap_pyfunction!(router_publication_aad, m)?)?;
    m.add_function(wrap_pyfunction!(rerank_scope, m)?)?;
    m.add_function(wrap_pyfunction!(inference_digest, m)?)?;
    m.add(
        "MissingCacheEvidence",
        m.py().get_type::<MissingCacheEvidence>(),
    )?;
    m.add_function(wrap_pyfunction!(measure_route, m)?)?;
    m.add_function(wrap_pyfunction!(rank_routes, m)?)?;
    m.add_function(wrap_pyfunction!(approved_proxy_route, m)?)?;
    m.add_function(wrap_pyfunction!(trusted_router_url, m)?)?;
    m.add_function(wrap_pyfunction!(normalized_http_origin, m)?)?;
    m.add_function(wrap_pyfunction!(validate_amount, m)?)?;
    m.add_function(wrap_pyfunction!(validate_totals, m)?)?;
    m.add_function(wrap_pyfunction!(charge_units, m)?)?;
    m.add_function(wrap_pyfunction!(effective_rate, m)?)?;
    m.add_function(wrap_pyfunction!(router_turn_key, m)?)?;
    m.add_function(wrap_pyfunction!(router_scope_digest, m)?)?;
    m.add_function(wrap_pyfunction!(router_selection_digest, m)?)?;
    m.add_function(wrap_pyfunction!(router_destination_digest, m)?)?;
    m.add_function(wrap_pyfunction!(router_image_error, m)?)?;
    m.add_function(wrap_pyfunction!(token_rates, m)?)?;
    m.add_function(wrap_pyfunction!(charge_usd, m)?)?;
    m.add_function(wrap_pyfunction!(validate_prompt, m)?)?;
    m.add_function(wrap_pyfunction!(quote_tokens, m)?)?;
    Ok(())
}
