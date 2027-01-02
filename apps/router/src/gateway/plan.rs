//! Bind application admission to one immutable selection before any reservation.
//! The publisher resolves deployment priorities. A request can only narrow its output.
use super::settlement::SettlementGrant;
use super::{DENIED, Failure, UNAVAILABLE};
use crate::{admission::Route, providers::Operation, transport::Egress};
use linnex_billing_core::admission::{
    Selection, destination_digest, scope_digest, selection_digest,
};
use linnex_http_core::order::Order;
use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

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
    #[serde(rename = "settlement_digest", skip_serializing_if = "Option::is_none")]
    direct: Option<SettlementGrant>,
    targets: Vec<Target<'a>>,
    #[serde(skip)]
    selected: usize,
    #[serde(skip)]
    origin: &'static str,
    #[serde(skip)]
    destination: &'a str,
    #[serde(skip)]
    order: Order,
    #[serde(skip)]
    free: bool,
}

pub(super) enum Execution {
    Provider(Expected),
    Replica(SettlementGrant),
}

pub(super) struct Expected {
    authority: super::identity::Witness,
    origin: &'static str,
    destination: String,
    connection: String,
    scope: String,
    order: Order,
    free: bool,
    published: bool,
    direct: Option<SettlementGrant>,
}

pub(super) struct Backup {
    pub authority: super::identity::Witness,
    pub egress: Egress,
    pub proof: String,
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
    pub retry: &'a str,
}

impl<'a> Request<'a> {
    pub(super) fn command(
        &self,
        data: &Value,
        scope: &str,
        grant: &SettlementGrant,
        origin: &str,
    ) -> Result<Value, Failure> {
        Ok(json!({
            "aliases":self.aliases, "attempt":self.selected, "method":self.method,
            "request_digest":digest(&data["request_digest"])?, "operation_id":text(&data["operation_id"])?,
            "scope_digest":scope, "settlement_digest":grant, "origin":origin,
        }))
    }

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

/// Ledger principal and AAD owner coincide for an app key. For a service
/// grant only the issuer knows the route at publication time, before any turn.
pub(super) struct Subject<'a> {
    pub company: &'a str,
    pub project: &'a str,
    pub principal: &'a str,
    pub owner: &'a str,
    pub origin: &'static str,
    pub revision: &'a Value,
    pub grants: Option<&'a Value>,
}

impl<'a> Subject<'a> {
    pub fn application(key: &'a Value) -> Result<Self, Failure> {
        let policy = &key["policy"];
        let origin = match text(&policy["billing_mode"])? {
            "byok" => "company",
            "managed" => "platform",
            _ => return Err(UNAVAILABLE),
        };
        let principal = text(&key["key_id"])?;
        Ok(Self {
            company: text(&key["company_id"])?,
            project: text(&policy["project_id"])?,
            principal,
            owner: principal,
            origin,
            revision: &key["revision"],
            grants: Some(&policy["grants"]),
        })
    }
}

impl<'a> Plan<'a> {
    pub(super) fn select(
        request: &Request<'a>,
        publication_id: &'a str,
        choices: &'a Value,
        subject: &Subject<'_>,
    ) -> Result<Self, Failure> {
        let origin = subject.origin;
        let aliases = &request.aliases;
        let attempt = request.selected;
        let mut targets = Vec::with_capacity(aliases.len());
        let mut terms: Vec<Selection> = Vec::new();
        let mut destination = None;
        for (index, &name) in aliases.iter().enumerate() {
            if let Some(grants) = subject.grants
                && !grants[name]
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
                subject.company,
                subject.project,
                subject.principal,
                request.retry,
                attempt,
            ),
            free: choices[aliases[attempt]].get("free").is_some(),
            direct: None,
            selection_digest: (!terms.is_empty()).then(|| selection_digest(&terms)),
            targets,
            selected: attempt,
            origin,
            destination: destination.ok_or(UNAVAILABLE)?,
            order: Order::from_policy(text(&choices[aliases[attempt]]["effective_mode"])?)
                .ok_or(UNAVAILABLE)?,
        })
    }

    pub(super) fn authorize_receipt(
        &mut self,
        store: &super::recovery::Recovery,
        id: &str,
        endpoint: &str,
        native: bool,
    ) {
        if native
            || (self.origin == "company"
                && self.order.primary == linnex_http_core::order::Route::Direct)
        {
            self.direct = Some(store.settlement_grant(id, endpoint));
        }
    }

    /// Build the same provider grant as other admissions, but keep credentials out
    /// of the DB command. A missing, stale or corrupt publication is terminal.
    pub(super) fn open(
        &self,
        keys: &super::publication::PublicationKeys,
        request: &Request<'_>,
        choices: &Value,
        subject: &Subject<'_>,
        data: &Value,
    ) -> Result<(Value, Value), Failure> {
        let direct = self.direct.as_ref().ok_or(UNAVAILABLE)?;
        let company = subject.company;
        let project = subject.project;
        let owner = subject.owner;
        let alias = request.aliases[self.selected];
        let choice = &choices[alias];
        let target = &self.targets[self.selected];
        let operation = text(&data["operation_id"])?;
        for name in &request.aliases {
            let item = &choices[name];
            if Order::from_policy(text(&item["effective_mode"])?).is_none()
                || item.get("execution").is_none()
            {
                return Err(UNAVAILABLE);
            }
            if item.get("profile").is_some()
                && (data["route_profile"].is_null()
                    || data["route_profile"] != "text_chat_v1"
                        && data["route_profile"] != item["profile"])
            {
                return Err(Failure::new(
                    axum::http::StatusCode::BAD_REQUEST,
                    "unsupported_route_profile",
                ));
            }
        }
        let mut grant = keys.open(
            text(&choice["execution"])?,
            linnex_capabilities::PublicationScope::Route {
                company,
                project,
                principal: owner,
                release: self.release,
                model: alias,
                method: request.method,
                target: target.target_id,
                revision: target.connection_revision,
            },
        )?;
        if request.method.starts_with("images/") && grant["adapter"] == "openrouter" {
            let parameters = choice
                .get("image_parameters")
                .filter(|p| p.is_object())
                .ok_or(DENIED)?;
            if let Err(name) = linnex_billing_core::image::validate(
                request.method == "images/edits",
                data["fields"].as_array().ok_or(UNAVAILABLE)?,
                &data["pricing_dimensions"],
                parameters,
            ) {
                let code = match name {
                    "min_edge" => "image_edge_too_short",
                    "max_pixels" => "image_pixel_limit_exceeded",
                    _ => "unsupported_image_parameter",
                };
                return Err(Failure::new(axum::http::StatusCode::BAD_REQUEST, code));
            }
        }
        let endpoint = text(&grant["endpoint"])?;
        let origin = linnex_http_core::origin(endpoint).ok_or(UNAVAILABLE)?;
        if !linnex_http_core::trusted_url(endpoint)
            || destination_digest(
                text(&grant["adapter"])?,
                endpoint,
                text(&grant["provider_model"])?,
            ) != self.destination
        {
            return Err(UNAVAILABLE);
        }
        let mut command = request.command(
            data,
            &self.scope_digest,
            direct,
            &format!("{:x}", Sha256::digest(origin.as_bytes())),
        )?;
        command["revision"] = subject.revision.clone();
        command["publication_id"] = json!(self.publication_id);
        command["connection_revision"] = json!(target.connection_revision);
        command["selection_digest"] = json!(self.selection_digest);
        if self.selected > 0 {
            command["previous_scope"] = json!(scope_digest(
                company,
                project,
                owner,
                request.retry,
                self.selected - 1
            ));
            command["parent_id"] = json!(text(&data["chain"]["request_id"])?);
        }
        grant["operation_id"] = json!(operation);
        grant["connection_revision"] = json!(target.connection_revision);
        grant["scope_digest"] = json!(self.scope_digest);
        grant["cost_origin"] = json!(self.origin);
        let path = &choice["path"];
        let primary: Egress =
            serde_json::from_value(grant["egress"].clone()).map_err(|_| UNAVAILABLE)?;
        if primary.kind() != self.order.primary
            || primary.route_id().ok_or(UNAVAILABLE)? != path["proxy"].as_str().unwrap_or("direct")
            || path["origin"] != command["origin"]
        {
            return Err(UNAVAILABLE);
        }
        let backup = path["can_replace"] == true;
        grant["can_replace_proxy"] = json!(backup);
        if backup {
            let alternate: Egress =
                serde_json::from_value(grant["alternate"].clone()).map_err(|_| UNAVAILABLE)?;
            let fallback = path["alternate_direct"] == true;
            let name = if fallback {
                "direct"
            } else {
                digest(&path["alternate_proxy"])?
            };
            if self.order.alternate != Some(alternate.kind())
                || !alternate.can_replace(&primary, fallback)
                || alternate.route_id().ok_or(UNAVAILABLE)? != name
            {
                return Err(UNAVAILABLE);
            }
            let mut random = [0; 32];
            ring::rand::SecureRandom::fill(&ring::rand::SystemRandom::new(), &mut random)
                .map_err(|_| UNAVAILABLE)?;
            let proof = format!("{:x}", Sha256::digest(random));
            command["replacement_digest"] =
                json!(format!("{:x}", Sha256::digest(proof.as_bytes())));
            grant["direct_backup"] = json!(fallback);
            grant["replacement_proof"] = json!(proof);
        } else {
            grant
                .as_object_mut()
                .ok_or(UNAVAILABLE)?
                .remove("alternate");
        }
        grant["free_pool"] = json!(self.free);
        if self.free && choice["free"]["automatic"] == true {
            grant["zero_price_only"] = json!(true);
        }
        grant["reservation_id"] = if self.origin == "platform" {
            json!(operation)
        } else {
            Value::Null
        };
        if data["fields"].as_array().is_some_and(|fields| {
            fields
                .iter()
                .any(|name| name == "session_id" || name == "prompt_cache_key")
        }) {
            grant["cache_scope"] = json!(target.connection_revision);
        }
        Ok((grant, command))
    }

    pub(super) fn confirm_terms(&mut self, response: &str) -> Result<(), Failure> {
        if self.origin == "company" {
            return if response == "ok" {
                Ok(())
            } else {
                Err(UNAVAILABLE)
            };
        }
        self.direct.as_mut().ok_or(UNAVAILABLE)?.priced(response)
    }

    pub(super) fn expected(self, authority: super::identity::Witness, published: bool) -> Expected {
        Expected {
            authority,
            origin: self.origin,
            destination: self.destination.to_owned(),
            connection: self.targets[self.selected].connection_revision.to_owned(),
            scope: self.scope_digest,
            direct: self.direct,
            order: self.order,
            free: self.free,
            published,
        }
    }
}

impl Expected {
    pub(super) fn bind(
        self,
        mut grant: Value,
        operation: &Operation,
        path: &str,
        data: &mut Value,
        receipt: &mut super::Receipt,
    ) -> Option<(Route, Option<Backup>)> {
        if !self.accepts(&mut grant) {
            return None;
        }
        let backup = if grant["can_replace_proxy"] == true {
            let fields = grant.as_object_mut()?;
            Some(Backup {
                authority: self.authority,
                egress: serde_json::from_value(fields.remove("alternate")?).ok()?,
                proof: digest(&fields.remove("replacement_proof")?)
                    .ok()?
                    .to_owned(),
            })
        } else {
            None
        };
        if self.published || backup.is_none() {
            receipt.direct = self.direct;
        }
        let route = Route::bind(grant, operation, path, data)?;
        // A missing second proxy may narrow an order. It may never change the first hop.
        if self.order.primary != route.egress.kind()
            || backup.as_ref().is_some_and(|b| {
                self.order.alternate != Some(b.egress.kind())
                    || !b.egress.can_replace(&route.egress, route.direct_backup)
            })
        {
            return None;
        }
        Some((route, backup))
    }

    fn accepts(&self, grant: &mut Value) -> bool {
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
            || grant["free_pool"] != self.free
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
