//! The same one-operation capability and Billing decision serve initial delivery and replay.
use super::{Failure, UNAVAILABLE};
use linnex_billing_core::settlement::{Decision, Evidence, Receipt, Tariff, decide};
use linnex_capabilities::{Fingerprint, Issuer};
use serde::{Serialize, Serializer};
use serde_json::Value;
use sha2::{Digest, Sha256};

pub(super) struct Direct {
    proof: String,
    endpoint: String,
}

/// Only a binding goes into the signed admission plan. Never serialize the proof.
impl Serialize for Direct {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(&self.binding())
    }
}

pub(super) struct Command<'a> {
    pub proof: &'a str,
    pub state: &'static str,
}

impl Direct {
    pub(super) fn issue(signer: &Issuer, id: &str, endpoint: &str) -> Self {
        let mut request = Fingerprint::new(b"router-direct-byok-v1");
        request.add(id.as_bytes());
        request.add(endpoint.as_bytes());
        let signed = signer.sign(request.finish().as_bytes());
        Self {
            proof: format!("{:x}", Sha256::digest(signed.as_bytes())),
            endpoint: endpoint.to_owned(),
        }
    }

    pub(super) fn binding(&self) -> String {
        format!("{:x}", Sha256::digest(self.proof.as_bytes()))
    }

    /// The caller owns a typed provider response or has verified the signed original.
    pub(super) fn command(&self, payload: &Value) -> Result<Command<'_>, Failure> {
        let usage = payload.get("usage").ok_or(UNAVAILABLE)?;
        let receipt = Receipt {
            outcome: payload["outcome"].as_str().ok_or(UNAVAILABLE)?,
            evidence: if usage.is_null() {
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
        let state = match decide("company", &self.endpoint, 0.into(), Tariff::Byok, receipt) {
            Decision::RecordZero => "settled",
            Decision::Release => "rejected",
            Decision::Review => "reconciliation",
            _ => return Err(UNAVAILABLE),
        };
        Ok(Command {
            proof: &self.proof,
            state,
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
        let grant = Direct::issue(&signer, "operation", "chat/completions");
        assert_eq!(json!(grant), grant.binding());
        assert_ne!(grant.binding(), grant.proof);
        assert_eq!(
            grant.proof,
            Direct::issue(&signer, "operation", "chat/completions").proof
        );
        for foreign in [
            Direct::issue(&other, "operation", "chat/completions"),
            Direct::issue(&signer, "operation", "embeddings"),
            Direct::issue(&signer, "different", "chat/completions"),
        ] {
            assert_ne!(grant.binding(), foreign.binding());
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
            let grant = Direct::issue(&signer, "id", endpoint);
            assert_eq!(grant.command(&receipt).ok().map(|c| c.state), Some(state));
        }
    }
}
