//! Bind application admission to one immutable selection before any reservation.
//! The publisher resolves deployment priorities. A request can only narrow its output.
use super::{DENIED, Failure, UNAVAILABLE};
use linnex_billing_core::admission::{
    Selection, destination_digest, scope_digest, selection_digest,
};
use serde::Serialize;
use serde_json::Value;

#[derive(Serialize)]
struct Target<'a> {
    target_id: &'a str,
    connection_revision: &'a str,
    network_mode: &'a str,
}

#[derive(Serialize)]
pub(super) struct Plan<'a> {
    release: &'a str,
    publication_id: &'a str,
    scope_digest: String,
    selection_digest: Option<String>,
    targets: Vec<Target<'a>>,
    #[serde(skip)]
    selected: usize,
    #[serde(skip)]
    origin: &'static str,
    #[serde(skip)]
    destination: &'a str,
}

pub(super) struct Expected {
    origin: &'static str,
    destination: String,
    connection: String,
    scope: String,
}

fn text(field: &Value) -> Result<&str, Failure> {
    field.as_str().filter(|s| !s.is_empty()).ok_or(UNAVAILABLE)
}

fn digest(field: &Value) -> Result<&str, Failure> {
    text(field).and_then(|s| {
        (s.len() == 64
            && s.bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
        .then_some(s)
        .ok_or(UNAVAILABLE)
    })
}

pub(super) struct Request<'a> {
    pub release: &'a str,
    pub method: &'a str,
    pub aliases: Vec<&'a str>,
    selected: usize,
    retry: &'a str,
}

impl<'a> Request<'a> {
    pub(super) fn parse(release: &'a str, call: &'a Value) -> Result<Self, Failure> {
        let method = text(&call["endpoint"])?;
        let current = text(&call["model"])?;
        let (aliases, root) = if let Some(chain) = call.get("chain") {
            let names = chain["models"]
                .as_array()
                .filter(|v| (2..=4).contains(&v.len()))
                .ok_or(DENIED)?;
            (
                names.iter().map(text).collect::<Result<Vec<_>, _>>()?,
                text(&chain["request_id"])?,
            )
        } else {
            (vec![current], text(&call["operation_id"])?)
        };
        let selected = aliases.iter().position(|v| *v == current).ok_or(DENIED)?;
        if aliases
            .iter()
            .enumerate()
            .any(|(i, alias)| aliases[..i].contains(alias))
        {
            return Err(DENIED);
        }
        let retry = match call.get("idempotency_digest") {
            Some(Value::Null) | None => root,
            Some(value) => digest(value)?,
        };
        Ok(Self {
            release,
            method,
            aliases,
            selected,
            retry,
        })
    }
}

impl<'a> Plan<'a> {
    pub(super) fn select(
        request: &Request<'a>,
        publication_id: &'a str,
        choices: &'a Value,
        snapshot: &str,
    ) -> Result<Self, Failure> {
        let key: Value = serde_json::from_str(snapshot).map_err(|_| UNAVAILABLE)?;
        let policy = &key["policy"];
        let origin = match text(&policy["billing_mode"])? {
            "byok" => "company",
            "managed" => "platform",
            _ => return Err(UNAVAILABLE),
        };
        let aliases = &request.aliases;
        let attempt = request.selected;
        let mut targets = Vec::with_capacity(aliases.len());
        let mut terms: Vec<Selection> = Vec::new();
        let mut destination = None;
        for (index, &name) in aliases.iter().enumerate() {
            if !policy["grants"][name]
                .as_array()
                .is_some_and(|methods| methods.iter().any(|m| m == request.method))
            {
                return Err(DENIED);
            }
            let binding = choices.get(name).ok_or(UNAVAILABLE)?;
            if binding.is_null() {
                return Err(DENIED);
            }
            let target = Target {
                target_id: digest(&binding["target_id"])?,
                connection_revision: digest(&binding["connection_revision"])?,
                network_mode: text(&binding["network_mode"])?,
            };
            if index == attempt {
                destination = Some(digest(&binding["destination"])?);
            }
            if aliases.len() > 1 {
                terms.push((
                    name.to_owned(),
                    target.connection_revision.to_owned(),
                    text(&binding["maximum_usd"])?.to_owned(),
                    text(&binding["maximum_token_rub"])?.to_owned(),
                ));
            }
            targets.push(target);
        }
        Ok(Self {
            release: request.release,
            publication_id,
            scope_digest: scope_digest(
                text(&key["company_id"])?,
                text(&policy["project_id"])?,
                text(&key["key_id"])?,
                request.retry,
                attempt,
            ),
            selection_digest: (!terms.is_empty()).then(|| selection_digest(&terms)),
            targets,
            selected: attempt,
            origin,
            destination: destination.ok_or(UNAVAILABLE)?,
        })
    }

    pub(super) fn expected(self) -> Expected {
        Expected {
            origin: self.origin,
            destination: self.destination.to_owned(),
            connection: self.targets[self.selected].connection_revision.to_owned(),
            scope: self.scope_digest,
        }
    }
}

impl Expected {
    // Remove only the two private fields. Route::bind still rejects any unknown grant fields.
    pub(super) fn accepts(self, grant: &mut Value) -> bool {
        let Some(fields) = grant.as_object_mut() else {
            return false;
        };
        if fields
            .remove("scope_digest")
            .as_ref()
            .and_then(Value::as_str)
            != Some(&self.scope)
            || fields
                .remove("connection_revision")
                .as_ref()
                .and_then(Value::as_str)
                != Some(&self.connection)
            || grant["cost_origin"] != self.origin
            || grant["free_pool"] != false
            || grant
                .get("cache_scope")
                .is_some_and(|v| v != &self.connection)
        {
            return false;
        }
        let (Some(adapter), Some(endpoint), Some(model)) = (
            grant["adapter"].as_str(),
            grant["endpoint"].as_str(),
            grant["provider_model"].as_str(),
        ) else {
            return false;
        };
        destination_digest(adapter, endpoint, model) == self.destination
    }
}
