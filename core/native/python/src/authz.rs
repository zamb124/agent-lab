//! Conversion only. The OpenFGA contract and I/O belong to core/authz/native.
use std::collections::BTreeMap;
use std::time::Duration;

use linnex_authz::{Consistency, ContextValue, OpenFga, Tuple};
use pyo3::exceptions::{PyException, PyValueError};
use pyo3::prelude::*;
use pyo3_async_runtimes::tokio::future_into_py;

pyo3::create_exception!(linnex_native, AuthorizationUnavailable, PyException);

type Key = (String, String, String);

fn tuple((user, relation, object): Key) -> Tuple {
    Tuple {
        user,
        relation,
        object,
    }
}

#[derive(FromPyObject)]
enum Scalar {
    Boolean(bool),
    Text(String),
    Integer(i64),
}

impl From<Scalar> for ContextValue {
    fn from(value: Scalar) -> Self {
        match value {
            Scalar::Boolean(v) => Self::Boolean(v),
            Scalar::Text(v) => Self::Text(v),
            Scalar::Integer(v) => Self::Integer(v),
        }
    }
}

#[pyclass(module = "linnex_native", frozen)]
struct OpenFgaCheck(OpenFga);

#[pymethods]
impl OpenFgaCheck {
    #[new]
    fn new(
        base: &str,
        store: &str,
        model: String,
        timeout_ms: u64,
        token: Option<&str>,
    ) -> PyResult<Self> {
        OpenFga::new(base, store, model, token, Duration::from_millis(timeout_ms))
            .map(Self)
            .map_err(|_| AuthorizationUnavailable::new_err("Invalid OpenFGA check configuration"))
    }

    fn check<'py>(
        &self,
        py: Python<'py>,
        key: Key,
        contextual: Vec<Key>,
        context: Option<BTreeMap<String, Scalar>>,
        consistency: Option<&str>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let consistency = match consistency {
            Some("HIGHER_CONSISTENCY") => Some(Consistency::HigherConsistency),
            Some("MINIMIZE_LATENCY") => Some(Consistency::MinimizeLatency),
            None => None,
            _ => return Err(PyValueError::new_err("Invalid consistency preference")),
        };
        let client = self.0.clone();
        let key = tuple(key);
        let contextual = contextual.into_iter().map(tuple).collect::<Vec<_>>();
        let context =
            context.map(|values| values.into_iter().map(|(k, v)| (k, v.into())).collect());
        future_into_py(py, async move {
            client
                .check(&key, &contextual, context.as_ref(), consistency)
                .await
                .map_err(|_| AuthorizationUnavailable::new_err("OpenFGA check unavailable"))
        })
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add(
        "AuthorizationUnavailable",
        m.py().get_type::<AuthorizationUnavailable>(),
    )?;
    m.add_class::<OpenFgaCheck>()
}
