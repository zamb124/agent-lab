//! A signed inspection is a read. No provider accepts a caller-selected URL,
//! authorization header or arbitrary GET. Company balances also require can_admin.
use super::{DENIED, Failure, Identity, Metrics, TurnWitness, UNAVAILABLE, text};
use serde_json::{Value, json};
use std::time::Instant;

impl Identity {
    pub(in crate::gateway) async fn inspect_provider(
        &self,
        signed: &Value,
        telemetry: &Metrics,
    ) -> Result<Value, Failure> {
        let start = Instant::now();
        let company = text(&signed["company"])?;
        let actor = text(&signed["principal"])?;
        let provider = text(&signed["provider"])?;
        let model = text(&signed["model"])?;
        let purpose = text(&signed["purpose"])?;
        let method = text(&signed["method"])?;
        let own = signed["byok"].as_bool().ok_or(DENIED)?;
        if signed.get("units").is_some()
            || signed.get("target_revision").is_some()
            || signed.get("target_generation").is_some()
            || signed.get("publication").is_some()
            || !matches!(
                (method, purpose),
                ("embeddings", "probe")
                    | ("balance", "balance" | "free_limits")
                    | ("models", "discovery")
            )
            || model.chars().count() > 256
            || provider == "inference"
            || own && (purpose != "balance" || company == "system")
            || !own && (company != "system" || actor != purpose)
            || purpose != "probe"
                && signed["digest"]
                    != linnex_capabilities::inference_digest(
                        "application/json",
                        json!({"model":model}).to_string().as_bytes(),
                    )
        {
            return Err(DENIED);
        }
        let release = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        // For a dimension probe the fixed body is checked by permit::admit.
        // The sealed template permits substitution of one model ID only.
        let section = if purpose == "probe" {
            "probe-model"
        } else {
            model
        };
        let request = if own {
            json!({"company":company, "actor":actor, "executor":actor, "method":method,
                "purpose":purpose,"exp":signed["exp"],"selector":{"connection":":units","cost_origin":"company",
                "provider":provider,"model":section}})
        } else {
            json!({"service":"platform","selector":{"cost_origin":"platform","method":method,
                "purpose":purpose,"provider":provider,"model":section}})
        }.to_string();
        let snapshot = self.turn_snapshot(release, &request).await?;
        if own {
            let witness = TurnWitness {
                intent: request,
                resource: text(&snapshot["resource"])?.to_owned(),
                admin: true,
                evidence: json!({"epochs":snapshot["epochs"]}),
            };
            let check = Instant::now();
            witness.check(self).await?;
            telemetry.observe_identity(check.duration_since(start), check.elapsed());
            if self
                .issue(
                    &witness,
                    json!({"witness":snapshot}),
                    "SELECT public.router_admit_units($1,$2,$3)",
                )
                .await?
                != "ok"
            {
                return Err(DENIED);
            }
        }
        let project = text(&snapshot["project"])?;
        let mut target = self.keys.as_ref().ok_or(UNAVAILABLE)?.open(
            text(&snapshot["binding"]["execution"])?,
            linnex_capabilities::PublicationScope::Route {
                company,
                project,
                principal: &format!("service:{purpose}"),
                release,
                model: section,
                method,
                target: provider,
                revision: "v1",
            },
        )?;
        let mut grant = json!({"attempt":signed["attempt"]});
        if purpose == "probe" {
            if target["probe"] == "feature-extraction" {
                let url = feature_endpoint(text(&target["destination"]["endpoint"])?, model)?;
                target["destination"]["endpoint"] = json!(url);
            }
            target["model"] = json!(model);
            grant["external"] = target;
        } else {
            grant["catalog"] = target;
        }
        Ok(grant)
    }
}

fn feature_endpoint(endpoint: &str, model: &str) -> Result<String, Failure> {
    if matches!(model, "." | "..")
        || !endpoint.ends_with("/hf-inference/models/probe-model/pipeline/feature-extraction")
    {
        return Err(DENIED);
    }
    let mut url = reqwest::Url::parse(endpoint).map_err(|_| UNAVAILABLE)?;
    url.path_segments_mut()
        .map_err(|_| UNAVAILABLE)?
        .pop()
        .pop()
        .pop()
        .extend([model, "pipeline", "feature-extraction"]);
    Ok(url.into())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn feature_model_cannot_change_the_destination_or_add_a_query() {
        let template =
            "https://example.test/hf-inference/models/probe-model/pipeline/feature-extraction";
        assert_eq!(
            feature_endpoint(template, "lab/a?x#z").ok().as_deref(),
            Some(
                "https://example.test/hf-inference/models/lab%2Fa%3Fx%23z/pipeline/feature-extraction"
            )
        );
        assert!(feature_endpoint(template, "..").is_err());
        assert!(feature_endpoint("https://example.test/", "a").is_err());
    }
}
