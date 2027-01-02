//! A signed turn narrows an already published route. No prompt, user credential
//! or provider credential is passed into the reservation transaction.
use super::{
    DENIED, Failure, Identity, Metrics, Plan, Request, Subject, Tuple, Type, UNAVAILABLE, Witness,
    permit, reservation,
};
use crate::gateway::{plan::Execution, recovery::Recovery};
use linnex_billing_core::admission::{scope_digest, turn_key};
use serde_json::{Value, json};
use std::time::Instant;

pub(in crate::gateway) struct TurnWitness {
    intent: String,
    resource: String,
    evidence: Value,
    admin: bool,
}

impl TurnWitness {
    async fn check(&self, identity: &Identity) -> Result<(), Failure> {
        let epochs = self.evidence["epochs"].as_object().ok_or(UNAVAILABLE)?;
        if !(1..=2).contains(&epochs.len()) {
            return Err(DENIED);
        }
        let checks = epochs.keys().map(|actor| async move {
            let principal = Tuple {
                user: format!("user:{actor}"),
                relation: if self.admin { "can_admin" } else { "can_view" }.into(),
                object: self.resource.clone(),
            };
            super::check_permission(&identity.grants, &principal).await
        });
        futures_util::future::try_join_all(checks).await?;
        Ok(())
    }
}

fn text(field: &Value) -> Result<&str, Failure> {
    field.as_str().filter(|s| !s.is_empty()).ok_or(DENIED)
}

fn intent(claims: &Value, call: &Value, principal: &str) -> Result<Value, Failure> {
    let route = &claims["route"];
    let method = text(&route["method"])?;
    let free = route["free_pool"].as_bool().ok_or(DENIED)?;
    if !call["idempotency_digest"].is_null()
        || !call["chain"].is_null()
        || call["stream"] != (method == "chat/completions")
        || (free && (method != "chat/completions" || route["cost_origin"] != "platform"))
        || !matches!(
            method,
            "chat/completions" | "images/generations" | "generateContent"
        )
        || (method != "generateContent" && route["image_index"] != 0)
    {
        return Err(DENIED);
    }
    let proxy = claims["audience"] == "router.proxy";
    let actor = text(&claims["user_id"])?;
    let (executor, scope) = if proxy {
        if claims.get("publication").is_some()
            || !claims["scope"].is_object()
            || (!free
                && matches!(
                    text(&claims["scope"]["kind"])?,
                    "provider_probe" | "crawl_enrichment"
                ))
            || (claims["scope"]["kind"] == "provider_probe" && route["attempt"] != 0)
            || (method != "chat/completions"
                && !matches!(
                    text(&claims["scope"]["kind"])?,
                    "image_transform" | "office_editor" | "execution" | "evaluation"
                ))
        {
            return Err(DENIED);
        }
        (actor, &claims["scope"])
    } else {
        if claims["channel"] != "flows"
            || claims["restrict_capabilities"] != true
            || claims["max_calls"] != 1
            || (method != "chat/completions" && claims["purpose"] != "image")
        {
            return Err(DENIED);
        }
        (text(&claims["executor"])?, &claims["flow_id"])
    };
    let mut request = json!({
        "company":text(&claims["company_id"])?, "actor":actor, "executor":executor,
        "principal":principal, "method":method, "exp":claims["exp"], "attempt":route["attempt"],
        "max_tokens":call["max_tokens"],
        "selector":{
            "scope":scope, "free_pool":free, "model":route["model"], "provider":route["provider"],
            "cost_origin":route["cost_origin"], "connection":route["connection"],
            "endpoint_digest":route["endpoint_digest"]
        }
    });
    if let Some(guest) = claims.get("publication") {
        if !guest.is_object() || method != "chat/completions" {
            return Err(DENIED);
        }
        request["publication"] = guest.clone();
        request["branch"] = json!(text(&claims["branch_id"])?);
    }
    Ok(request)
}

mod service;
mod units;

impl Identity {
    async fn turn_snapshot(&self, release: &str, wire: &str) -> Result<Value, Failure> {
        let row = self
            .read(
                "SELECT public.router_turn_lookup($1,$2)",
                &[(&release, Type::TEXT), (&wire, Type::TEXT)],
            )
            .await?
            .ok_or(UNAVAILABLE)?;
        let raw: Option<&str> = row.try_get(0).map_err(|_| UNAVAILABLE)?;
        serde_json::from_str(raw.ok_or(DENIED)?).map_err(|_| UNAVAILABLE)
    }

    pub(in crate::gateway) fn local_only(&self) -> bool {
        self.signer.is_none() && self.keys.is_none()
    }

    pub(in crate::gateway) fn published_turn(&self) -> bool {
        self.keys.is_some() || self.local_only()
    }

    async fn issue_turn(
        &self,
        witness: &TurnWitness,
        mut command: Value,
    ) -> Result<String, Failure> {
        command
            .as_object_mut()
            .ok_or(UNAVAILABLE)?
            .extend(witness.evidence.as_object().ok_or(UNAVAILABLE)?.clone());
        self.issue(
            witness,
            command,
            "SELECT public.router_admit_turn($1,$2,$3)",
        )
        .await
    }

    async fn issue(
        &self,
        witness: &TurnWitness,
        command: Value,
        statement: &'static str,
    ) -> Result<String, Failure> {
        let release = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        let (lane, _owner) = self
            .claims
            .select(&witness.resource)
            .map_err(|_| UNAVAILABLE)?;
        let row = self
            .query(
                lane,
                statement,
                &[
                    (&release, Type::TEXT),
                    (&witness.intent, Type::TEXT),
                    (&command.to_string(), Type::TEXT),
                ],
            )
            .await?
            .ok_or(UNAVAILABLE)?;
        Ok(reservation(&row)?.to_owned())
    }

    pub(super) async fn replace_turn(
        &self,
        witness: &TurnWitness,
        call: &Value,
        proof: &str,
        alternate: &str,
    ) -> Result<(), Failure> {
        witness.check(self).await?;
        let command = json!({
            "operation_id":call["operation_id"], "request_digest":call["request_digest"],
            "proof":proof,"alternate":alternate
        });
        if self.issue_turn(witness, command).await? != "ok" {
            return Err(UNAVAILABLE);
        }
        Ok(())
    }

    pub(in crate::gateway) async fn admit_turn(
        &self,
        turn: &permit::Turn,
        call: &Value,
        store: &Recovery,
        telemetry: &Metrics,
    ) -> Result<(Value, Execution), Failure> {
        let start = Instant::now();
        let claims = &turn.0;
        let release = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        let attempt = claims["route"]["attempt"].as_u64().ok_or(DENIED)?;
        let (principal, retry) = turn_key(claims, attempt).ok_or(DENIED)?;
        let request = intent(claims, call, &principal)?;
        let origin = match text(&request["selector"]["cost_origin"])? {
            "platform" => "platform",
            "company" => "company",
            _ => return Err(DENIED),
        };
        let wire = request.to_string();
        let mut snapshot = self.turn_snapshot(release, &wire).await?;
        let binding = snapshot["binding"].take();
        let publication = text(&snapshot["publication_id"])?;
        let free = turn.free_provider();
        if binding.get("free").is_some() != free.is_some()
            || free.is_some_and(|p| binding["free"]["provider"] != p)
        {
            return Err(DENIED);
        }
        let mut witness = TurnWitness {
            admin: claims["scope"]["kind"] == "provider_probe",
            resource: text(&snapshot["resource"])?.to_owned(),
            intent: wire,
            evidence: json!({"epochs":snapshot["epochs"],"publication_id":publication,
                             "connection_revision":binding["connection_revision"]}),
        };
        let check = Instant::now();
        witness.check(self).await?;
        telemetry.observe_identity(check.duration_since(start), check.elapsed());
        let mut plan_request = Request::parse(release, call)?;
        plan_request.retry = &retry;
        let company = text(&request["company"])?;
        let project = text(&snapshot["project"])?;
        witness.evidence["turn_attempt"] = json!(attempt);
        witness.evidence["previous"] = json!(false);
        if attempt > 0 {
            let (_, previous) = turn_key(claims, attempt - 1).ok_or(DENIED)?;
            witness.evidence["previous_scope"] =
                json!(scope_digest(company, project, &principal, &previous, 0));
        }
        if free == Some("inference") {
            if binding["execution"] != "inference"
                || !call["inference_digest"].is_string()
                || witness.admin
                || origin != "platform"
            {
                return Err(DENIED);
            }
            let id = text(&call["operation_id"])?;
            let mut receipt = store.settlement_grant(id, plan_request.method);
            let scope = scope_digest(company, project, &principal, &retry, 0);
            let command =
                plan_request.command(call, &scope, &receipt, text(&binding["path"]["origin"])?)?;
            let artifact = json!({
                "generation": text(&binding["free"]["generation"])?,
                "revision": text(&binding["free"]["revision"])?,
            });
            let response = self.issue_turn(&witness, command).await?;
            receipt.priced(&response)?;
            if !receipt.replica() {
                return Err(UNAVAILABLE);
            }
            return Ok((
                json!({"operation_id":id,"reservation_id":id,"local":artifact}),
                Execution::Replica(receipt),
            ));
        }
        if plan_request.method == "generateContent" {
            let capability = match call["pricing_dimensions"]["input_images"].as_u64() {
                Some(0) => "image_gen",
                Some(1..=14) => "image_edit",
                _ => return Err(DENIED),
            };
            if call["api_version"] != "v1beta"
                || !binding["capabilities"]
                    .as_array()
                    .is_some_and(|caps| caps.iter().any(|c| c == capability))
            {
                return Err(DENIED);
            }
        }
        let choices = json!({ (plan_request.aliases[0]):binding });
        let subject = Subject {
            company,
            project,
            principal: &principal,
            owner: text(&binding["target_id"])?,
            origin,
            revision: &json!(0),
            grants: None,
        };
        let mut plan = Plan::select(&plan_request, publication, &choices, &subject)?;
        plan.authorize_receipt(
            store,
            text(&call["operation_id"])?,
            plan_request.method,
            true,
        );
        let (grant, command) = plan.open(
            self.keys.as_ref().ok_or(UNAVAILABLE)?,
            &plan_request,
            &choices,
            &subject,
            call,
        )?;
        let response = self.issue_turn(&witness, command).await?;
        plan.confirm_terms(&response)?;
        Ok((
            grant,
            Execution::Provider(plan.expected(Witness::Turn(Box::new(witness)), true)),
        ))
    }
}
