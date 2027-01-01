//! The same one-operation capability and Billing decision serve initial delivery and replay.
use super::{Failure, UNAVAILABLE};
use linnex_billing_core::BigDecimal;
use linnex_billing_core::settlement::{Decision, Evidence, Receipt, Tariff, decide};
use linnex_capabilities::{Fingerprint, Issuer};
use serde::{Serialize, Serializer};
use serde_json::Value;
use sha2::{Digest, Sha256};

pub(super) struct SettlementGrant {
    proof: String,
    endpoint: String,
    terms: Terms,
}

enum Terms {
    Byok,
    Free(String),
    Managed { held: BigDecimal, tariff: Value },
}

fn quote(usage: &Value, tariff: &Value) -> Option<BigDecimal> {
    if let Some(rate) = tariff["rub_per_usd"].as_str() {
        return linnex_billing_core::usd_charge(
            usage["cost"].as_number()?.as_str(),
            rate,
            tariff["multiplier"].as_str()?,
        )
        .ok();
    }
    let counters = crate::usage::Usage::parse(usage)?;
    if counters.cost.is_some() || counters.search_units.unwrap_or(0) != 0 {
        return None;
    }
    let mut rates = linnex_billing_core::Rates::default();
    for (field, rate) in [
        "input_rub",
        "output_rub",
        "cache_read_rub",
        "cache_write_rub",
        "cache_write_5m_rub",
        "cache_write_1h_rub",
        "cache_write_30m_rub",
        "cache_write_12h_rub",
    ]
    .iter()
    .zip(&mut rates)
    {
        if !tariff[*field].is_null() {
            *rate = Some(linnex_billing_core::ledger_amount(tariff[*field].as_str()?).ok()?);
        }
    }
    Some(
        linnex_billing_core::quote(
            counters.prompt_tokens,
            counters.completion_tokens?,
            counters.cache_counts(),
            rates,
        )
        .ok()?
        .0,
    )
}

/// Only a binding goes into the signed admission plan. Never serialize the proof.
impl Serialize for SettlementGrant {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(&self.binding())
    }
}

pub(super) struct Command<'a> {
    pub proof: &'a str,
    pub state: &'static str,
    pub charge: Option<String>,
}

impl SettlementGrant {
    pub(super) fn issue(signer: &Issuer, id: &str, endpoint: &str) -> Self {
        let mut request = Fingerprint::new(b"router-direct-byok-v1");
        request.add(id.as_bytes());
        request.add(endpoint.as_bytes());
        let signed = signer.sign(request.finish().as_bytes());
        Self {
            proof: format!("{:x}", Sha256::digest(signed.as_bytes())),
            endpoint: endpoint.to_owned(),
            terms: Terms::Byok,
        }
    }

    pub(super) fn free(&mut self, provider: &str) {
        self.terms = Terms::Free(provider.to_owned());
    }

    pub(super) fn priced(&mut self, raw: &str) -> Result<(), Failure> {
        let mut terms: Value = serde_json::from_str(raw).map_err(|_| UNAVAILABLE)?;
        let held = linnex_billing_core::ledger_amount(terms["held"].as_str().ok_or(UNAVAILABLE)?)
            .map_err(|_| UNAVAILABLE)?;
        let tariff = terms
            .get_mut("tariff")
            .filter(|v| v.is_object())
            .ok_or(UNAVAILABLE)?
            .take();
        self.terms = if tariff["source"] == "platform_free" {
            let provider = tariff["provider"]
                .as_str()
                .filter(|v| !v.is_empty())
                .ok_or(UNAVAILABLE)?;
            if held != 0 || self.endpoint != "chat/completions" {
                return Err(UNAVAILABLE);
            }
            Terms::Free(provider.to_owned())
        } else {
            Terms::Managed { held, tariff }
        };
        Ok(())
    }

    pub(super) fn binding(&self) -> String {
        format!("{:x}", Sha256::digest(self.proof.as_bytes()))
    }

    /// The caller owns a typed provider response or has verified the signed original.
    pub(super) fn command(&self, payload: &Value) -> Result<Command<'_>, Failure> {
        let usage = payload.get("usage").ok_or(UNAVAILABLE)?;
        let receipt = Receipt {
            outcome: payload["outcome"].as_str().ok_or(UNAVAILABLE)?,
            evidence: if let Some(delay) = payload.get("provider_retry_after") {
                if !usage.is_null() {
                    return Err(UNAVAILABLE);
                }
                Evidence::ProviderPause(delay.as_u64().ok_or(UNAVAILABLE)?)
            } else if usage.is_null() {
                Evidence::Missing
            } else if usage.get("prompt_tokens").is_some() {
                Evidence::Tokens
            } else {
                Evidence::Image
            },
            provider_usd: usage["cost"]
                .as_number()
                .map(|cost| linnex_billing_core::amount(cost.as_str()))
                .transpose()
                .map_err(|_| UNAVAILABLE)?,
        };
        let (origin, held, tariff) = match &self.terms {
            Terms::Byok => ("company", 0.into(), Tariff::Byok),
            Terms::Free(provider) => ("platform", 0.into(), Tariff::Free(provider)),
            Terms::Managed { held, tariff } => (
                "platform",
                held.clone(),
                Tariff::Managed {
                    quote: quote(usage, tariff),
                },
            ),
        };
        let decision = decide(origin, &self.endpoint, held, tariff, receipt);
        let (state, charge) = match decision {
            Decision::RecordZero => ("settled", None),
            Decision::Charge(value) => ("settled", Some(value.normalized().to_plain_string())),
            Decision::Release => ("rejected", None),
            Decision::Review | Decision::Quarantine => ("reconciliation", None),
            _ => return Err(UNAVAILABLE),
        };
        Ok(Command {
            proof: &self.proof,
            state,
            charge,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn only_a_matching_replica_can_reissue_the_admitted_proof() {
        let signer = Issuer::from_seed(&[7; 32]).unwrap();
        let other = Issuer::from_seed(&[8; 32]).unwrap();
        let grant = SettlementGrant::issue(&signer, "operation", "chat/completions");
        assert_eq!(json!(grant), grant.binding());
        assert_ne!(grant.binding(), grant.proof);
        assert_eq!(
            grant.proof,
            SettlementGrant::issue(&signer, "operation", "chat/completions").proof
        );
        for foreign in [
            SettlementGrant::issue(&other, "operation", "chat/completions"),
            SettlementGrant::issue(&signer, "operation", "embeddings"),
            SettlementGrant::issue(&signer, "different", "chat/completions"),
        ] {
            assert_ne!(grant.binding(), foreign.binding());
        }
    }

    #[test]
    fn free_replay_respects_zero_spend_and_provider_pauses() {
        let signer = Issuer::from_seed(&[7; 32]).unwrap();
        let mut grant = SettlementGrant::issue(&signer, "id", "chat/completions");
        let pause = json!({"outcome":"rejected","usage":null,"provider_retry_after":37});
        assert!(grant.command(&pause).is_err());
        assert!(
            grant
                .priced(r#"{"held":"1","tariff":{"source":"platform_free","provider":"vendor"}}"#)
                .is_err()
        );
        assert!(
            grant
                .priced(r#"{"held":"0","tariff":{"source":"platform_free","provider":"vendor"}}"#)
                .is_ok()
        );
        let check = |payload: Value| {
            let command = grant.command(&payload).ok().unwrap();
            assert!(command.charge.is_none());
            command.state
        };
        assert_eq!(check(pause), "rejected");
        assert_eq!(
            check(json!({"outcome":"completed","usage":{"cost":0,"prompt_tokens":4}})),
            "settled"
        );
        for usage in [
            json!({"prompt_tokens":4}),
            json!({"prompt_tokens":4,"cost":0.001}),
        ] {
            assert_eq!(
                check(json!({"outcome":"completed","usage":usage})),
                "reconciliation"
            );
        }
    }

    #[test]
    fn only_an_image_operation_can_settle_from_cost_alone() {
        let signer = Issuer::from_seed(&[7; 32]).unwrap();
        let receipt = json!({"outcome":"completed", "usage":{"cost":0.012}});
        for (endpoint, state) in [
            ("images/generations", "settled"),
            ("chat/completions", "reconciliation"),
        ] {
            let grant = SettlementGrant::issue(&signer, "id", endpoint);
            assert_eq!(grant.command(&receipt).ok().map(|c| c.state), Some(state));
        }
    }
}
