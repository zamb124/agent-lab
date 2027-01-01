//! Typed conversion at the Python boundary. All decisions belong to Billing.
use crate::billing_error;
use linnex_billing_core::{
    amount, ledger_amount,
    settlement::{self, Decision, Evidence, Receipt, Tariff},
};
use pyo3::{exceptions::PyValueError, prelude::*};

#[pyfunction]
fn remaining_amount(limit: &str, charges: Vec<String>) -> PyResult<String> {
    let values = charges
        .iter()
        .map(|n| ledger_amount(n))
        .collect::<Result<Vec<_>, _>>()
        .map_err(billing_error)?;
    Ok(
        settlement::remaining(ledger_amount(limit).map_err(billing_error)?, &values)
            .map_err(billing_error)?
            .to_string(),
    )
}

#[pyfunction]
fn ledger_fits(value: &str) -> PyResult<bool> {
    Ok(settlement::representable(
        &ledger_amount(value).map_err(billing_error)?,
    ))
}

#[pyfunction]
fn can_post_usage(balance: &str, spent: &str, charge: &str) -> PyResult<bool> {
    Ok(settlement::can_post(
        ledger_amount(balance).map_err(billing_error)?,
        ledger_amount(spent).map_err(billing_error)?,
        &ledger_amount(charge).map_err(billing_error)?,
    ))
}

#[pyfunction]
fn router_settlement(
    origin: &str,
    endpoint: &str,
    held: &str,
    outcome: &str,
    tariff: (&str, Option<&str>, Option<u64>),
    evidence: (&str, Option<&str>, Option<u64>),
) -> PyResult<(&'static str, Option<String>)> {
    let terms = match tariff {
        ("byok", None, None) => Tariff::Byok,
        ("free", Some(provider), None) => Tariff::Free(provider),
        ("units", Some(rate), Some(quantity)) => Tariff::Units {
            quantity,
            rate: amount(rate).map_err(billing_error)?,
        },
        ("managed", quote, None) => Tariff::Managed {
            quote: quote
                .map(ledger_amount)
                .transpose()
                .map_err(billing_error)?,
        },
        _ => return Err(PyValueError::new_err("Invalid Router tariff")),
    };
    let receipt = Receipt {
        outcome,
        evidence: match evidence {
            ("units", None, Some(n)) => Evidence::Units(n),
            ("pause", None, Some(n)) => Evidence::ProviderPause(n),
            ("tokens", _, None) => Evidence::Tokens,
            ("image", Some(_), None) => Evidence::Image,
            ("missing", None, None) => Evidence::Missing,
            _ => return Err(PyValueError::new_err("Invalid Router evidence")),
        },
        provider_usd: evidence.1.map(amount).transpose().map_err(billing_error)?,
    };
    Ok(
        match settlement::decide(
            origin,
            endpoint,
            ledger_amount(held).map_err(billing_error)?,
            terms,
            receipt,
        ) {
            Decision::Conflict => ("conflict", None),
            Decision::Release => ("release", None),
            Decision::Review => ("review", None),
            Decision::Quarantine => ("quarantine", None),
            Decision::RecordZero => ("record", Some("0".to_owned())),
            Decision::Charge(price) => ("charge", Some(price.to_string())),
        },
    )
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(router_settlement, m)?)?;
    m.add_function(wrap_pyfunction!(remaining_amount, m)?)?;
    m.add_function(wrap_pyfunction!(ledger_fits, m)?)?;
    m.add_function(wrap_pyfunction!(can_post_usage, m)?)?;
    Ok(())
}
