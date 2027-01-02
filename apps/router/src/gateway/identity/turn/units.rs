//! A cache read checks exactly the same live principal and model as execution.
//! Only execution receives an operation and a receipt. Provider credentials never enter the database command.
use super::{
    DENIED, Failure, Identity, Metrics, Recovery, TurnWitness, UNAVAILABLE, scope_digest, text,
};
use crate::gateway::settlement::SettlementGrant;
use serde_json::{Value, json};
use std::time::Instant;

impl Identity {
    pub(in crate::gateway) async fn admit_units(
        &self,
        signed: &Value,
        id: uuid::Uuid,
        store: &Recovery,
        telemetry: &Metrics,
    ) -> Result<(Value, Option<SettlementGrant>), Failure> {
        let start = Instant::now();
        let method = text(&signed["method"])?;
        let model = text(&signed["model"])?;
        let purpose = text(&signed["purpose"])?;
        let company = text(&signed["company"])?;
        let actor = text(&signed["principal"])?;
        let cache = purpose == "cache";
        let provider = text(&signed["provider"])?;
        let local = provider == "inference";
        let byok = signed["byok"].as_bool().ok_or(DENIED)?;
        if local && byok
            || (!local && (self.keys.is_none() || signed.get("publication").is_some()))
            || signed.get("target_revision").is_some()
            || !crate::gateway::permit::unit_method(method)
            || (method != "rerank"
                && (cache
                    || signed.get("publication").is_some()
                    || signed.get("target_generation").is_some()))
            || (cache
                && (signed.get("units").is_some()
                    || signed.get("target_generation").is_some()
                    || signed["digest"]
                        != linnex_capabilities::inference_digest(
                            "application/json",
                            json!({"model":model}).to_string().as_bytes(),
                        )))
            || (!cache
                && (purpose != "execute"
                    || signed["units"].as_u64().is_none_or(|n| n > i32::MAX as u64)))
        {
            return Err(DENIED);
        }
        let release = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        let mut intent = json!({
            "company":company, "actor":actor, "executor":actor, "method":method,
            "exp":signed["exp"],"purpose":purpose,"digest":signed["digest"],"units":signed["units"],
            "selector":{"provider":provider,"model":model,"generation":signed["target_generation"]},
        });
        let origin = if byok { "company" } else { "platform" };
        if !local {
            intent["selector"]["connection"] = json!(":units");
            intent["selector"]["cost_origin"] = json!(origin);
        }
        if let Some(guest) = signed.get("publication") {
            intent["selector"]["scope"] = json!(text(&guest["flow_id"])?);
            intent["branch"] = json!(text(&guest["branch_id"])?);
            intent["publication"] = guest.clone();
        }
        let wire = intent.to_string();
        let snapshot = self.turn_snapshot(release, &wire).await?;
        let project = text(&snapshot["project"])?;
        let generation = text(&snapshot["binding"]["generation"])?;
        let revision = text(&snapshot["binding"]["revision"])?;
        let witness = TurnWitness {
            intent: wire,
            resource: text(&snapshot["resource"])?.to_owned(),
            admin: false,
            evidence: json!({"epochs":snapshot["epochs"]}),
        };
        let check = Instant::now();
        witness.check(self).await?;
        telemetry.observe_identity(check.duration_since(start), check.elapsed());
        // Open only the selected binding after authorization. A stale dependency,
        // including a rotated company key, is checked again by issue under lock.
        let mut grant = json!({"attempt":signed["attempt"]});
        if !local {
            let binding = &snapshot["binding"];
            if binding["provider"] != provider
                || binding["model"] != model
                || binding["cost_origin"] != origin
                || generation != revision
            {
                return Err(DENIED);
            }
            if !cache {
                let owner = format!("inference:{origin}");
                let mut target = self.keys.as_ref().ok_or(UNAVAILABLE)?.open(
                    text(&binding["execution"])?,
                    linnex_capabilities::PublicationScope::Route {
                        company,
                        project,
                        principal: &owner,
                        release,
                        model,
                        method,
                        target: provider,
                        revision: generation,
                    },
                )?;
                if target["model"] != model || target.get("units").is_some() {
                    return Err(UNAVAILABLE);
                }
                target["units"] = signed["units"].clone();
                grant["external"] = target;
            }
        }
        let op = id.to_string();
        let mut command = json!({"operation_id":op,"witness":snapshot});
        let mut receipt = (!cache).then(|| store.settlement_grant(&op, method));
        if let Some(grant) = &receipt {
            command["settlement_digest"] = json!(grant);
            command["scope_digest"] = json!(scope_digest(
                company,
                project,
                &format!("inference:{actor}"),
                &op,
                0
            ));
        }
        let result = self
            .issue(
                &witness,
                command,
                "SELECT public.router_admit_units($1,$2,$3)",
            )
            .await?;
        if let Some(active) = &mut receipt {
            active.priced(&result)?;
            grant["operation_id"] = json!(op);
            if local {
                grant["local"] = json!({"generation":generation,"revision":revision});
            }
        } else {
            if result != "ok" {
                return Err(UNAVAILABLE);
            }
            grant["cache"] = json!({"generation":generation,"scope":linnex_capabilities::rerank_scope(
                company,project,model,generation,revision,
            )});
        }
        Ok((grant, receipt))
    }
}
