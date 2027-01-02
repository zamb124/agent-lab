//! Only Router can mint a replica permit. Nothing from admission becomes a bearer
//! token: identity, method, purpose and payer come from the original signed call.
use super::{
    DENIED, DRAINING, Failure, NO_ROUTE, Outcome, Receipt, Shared, UNAUTHORIZED, control::bearer,
};
use axum::http::HeaderMap;
use linnex_capabilities::{Issuer, Verifier};
use serde::Deserialize;
use serde_json::{Value, json};
use std::time::{SystemTime, UNIX_EPOCH};

pub(super) struct Permits {
    signer: Issuer,
    warmup: Verifier,
}

/// Only locally authenticated request claims may be used for a replica permit.
/// Company grants and dynamic restrictions are checked separately at admission.
pub(super) struct Turn(pub(super) Value);

impl Turn {
    pub fn free_provider(&self) -> Option<&str> {
        let route = &self.0["route"];
        let provider = route["provider"].as_str()?;
        (route["free_pool"] == true && !provider.is_empty()).then_some(provider)
    }

    pub fn verify(
        callers: Option<Verifier>,
        headers: &HeaderMap,
        digest: &str,
        method: &str,
        model: &str,
    ) -> Result<Self, Failure> {
        let signed = bearer(headers)?.strip_prefix("lnxf_").ok_or(UNAUTHORIZED)?;
        let issuer = callers.ok_or(NO_ROUTE)?;
        let claims = match signed.strip_prefix("proxy_") {
            Some(token) => Permits::claims(issuer, token, "router.proxy")?,
            None => Permits::claims(issuer, signed, "router.flows")?,
        };
        let route = &claims["route"];
        if claims["approved_argument_hash"] != digest
            || claims["user_id"].as_str().is_none_or(str::is_empty)
            || claims["company_id"].as_str().is_none_or(str::is_empty)
        {
            return Err(UNAUTHORIZED);
        }
        if route["method"] != method || route["model"] != model {
            return Err(DENIED);
        }
        Ok(Self(claims))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Artifact<'a> {
    generation: &'a str,
    revision: &'a str,
}

pub(super) fn unit_method(method: &str) -> bool {
    matches!(
        method,
        "embeddings"
            | "rerank"
            | "audio/transcriptions"
            | "audio/speech"
            | "audio/vad"
            | "audio/vad/stream"
    )
}

pub(super) fn now() -> Result<u64, Failure> {
    Ok(SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| NO_ROUTE)?
        .as_secs())
}

/// Verify once, before asking for a reservation. The returned operation must
/// belong to this exact intent before a receipt can be created or finalized.
pub(super) async fn admit(
    g: &Shared,
    context: super::RequestContext,
    headers: &HeaderMap,
    method: &str,
    digest: &str,
    body: &[u8],
) -> Result<(Value, Option<String>, Option<Receipt>), Failure> {
    if g.drain.stopping.is_cancelled() {
        return Err(DRAINING);
    }
    let token = bearer(headers)?;
    let warmup = token.strip_prefix("lnxw_");
    let permits = || g.replica.as_ref().map(|r| &r.permits).ok_or(NO_ROUTE);
    let intent = if let Some(encoded) = warmup {
        Permits::claims(permits()?.warmup, encoded, "router.inference")?
    } else {
        Permits::claims(g.callers.ok_or(NO_ROUTE)?, token, "router.inference")?
    };
    let attempt = intent["attempt"].as_str().ok_or(UNAUTHORIZED)?;
    if intent["method"] != method
        || intent["digest"] != digest
        || attempt.len() != 32
        || !attempt
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    {
        return Err(UNAUTHORIZED);
    }
    let local = intent["provider"] == "inference";
    let probe = intent["purpose"] == "probe";
    if probe
        && (method != "embeddings" || !super::inference::dimension_probe(&intent["model"], body))
    {
        return Err(DENIED);
    }
    if warmup.is_some() || local && (method == "models" || probe) {
        if warmup.is_none()
            && method == "models"
            && (intent["model"] != "catalog" || body != br#"{"model":"catalog"}"#)
        {
            return Err(DENIED);
        }
        let grant = json!({"attempt":attempt});
        let permit = permits()?.maintenance(intent, warmup.is_some(), method)?;
        return Ok((grant, Some(permit), None));
    }
    let signed_id = uuid::Uuid::parse_str(attempt).map_err(|_| UNAUTHORIZED)?;
    if intent["purpose"] == "execute" {
        context.bind_attempt(signed_id)?;
        // A disabled replica is known before admission. Do not hold its budget.
        if local && g.replica.is_none() {
            return Err(NO_ROUTE);
        }
    }
    let (grant, direct) = if !local
        && g.control.is_none()
        && matches!(
            intent["purpose"].as_str(),
            Some("balance" | "free_limits" | "discovery" | "probe")
        ) {
        let _timer = g.metrics.inference_admissions.start_timer();
        let reader = g.identity.as_ref().ok_or(NO_ROUTE)?;
        (reader.inspect_provider(&intent, &g.metrics).await?, None)
    } else if unit_method(method)
        && (local || g.control.is_none())
        && let Some(reader) = g.identity.as_ref()
        && reader.published_turn()
    {
        let _timer = g.metrics.inference_admissions.start_timer();
        let store = g.recovery.as_ref().ok_or(NO_ROUTE)?;
        reader
            .admit_units(&intent, signed_id, store, &g.metrics)
            .await?
    } else {
        (
            g.control(
                "inference",
                Some(headers),
                &json!({"method":method,"digest":digest}),
            )
            .await?,
            None,
        )
    };
    let purpose = intent["purpose"].as_str().ok_or(NO_ROUTE)?;
    let expired = intent["exp"].as_u64().ok_or(NO_ROUTE)? <= now()?;
    if intent["attempt"] != grant["attempt"] || (expired && purpose != "execute") {
        return Err(NO_ROUTE);
    }
    let fields = grant.as_object().ok_or(NO_ROUTE)?.len();
    let mut receipt = None;
    match purpose {
        "discovery" | "balance" | "free_limits" => {
            let balance = purpose != "discovery";
            let profile = grant["catalog"]["catalog_profile"].as_str();
            if local
                || fields != 2
                || !grant["catalog"].is_object()
                || method != if balance { "balance" } else { "models" }
                || profile.is_some_and(|p| p.starts_with("balance_")) != balance
                || (profile == Some("balance_openrouter_free")) != (purpose == "free_limits")
            {
                return Err(NO_ROUTE);
            }
            return Ok((grant, None, None));
        }
        "cache" if method == "rerank" && fields == 2 && grant["cache"].is_object() => {
            return Ok((grant, None, None));
        }
        "probe" if method == "embeddings" && fields == 2 => {}
        "execute"
            if fields == 3
                && intent["units"].is_u64()
                && !matches!(method, "models" | "balance" | "chat/completions") =>
        {
            let id = uuid::Uuid::parse_str(grant["operation_id"].as_str().ok_or(NO_ROUTE)?)
                .map_err(|_| NO_ROUTE)?;
            if id != signed_id || !grant[if local { "local" } else { "external" }].is_object() {
                return Err(NO_ROUTE);
            }
            // Only after binding both identifiers can we release this exact hold.
            // Admission may have committed just before the signed request expired.
            let mut active = Receipt::start(g.clone(), context, id.to_string(), false);
            active.direct = direct;
            if expired {
                active.finish(Outcome::Rejected).await?;
                return Err(NO_ROUTE);
            }
            receipt = Some(active);
        }
        _ => return Err(NO_ROUTE),
    }
    let target = &grant["external"];
    let result = if local {
        permits()
            .and_then(|p| p.inference(intent, method, &grant["local"]))
            .map(Some)
    } else if target["model"] != intent["model"]
        || target["units"] != intent["units"]
        || target["probe"].is_string() != (purpose == "probe")
    {
        Err(NO_ROUTE)
    } else {
        Ok(None)
    };
    match result {
        Ok(permit) => Ok((grant, permit, receipt)),
        Err(error) => {
            if let Some(active) = receipt {
                active.finish(Outcome::Rejected).await?;
            }
            Err(error)
        }
    }
}

impl Permits {
    pub fn new(
        private: &str,
        public: &str,
        callers: Verifier,
        warmup: &str,
    ) -> Result<Self, &'static str> {
        let invalid = "Invalid Router permit keys";
        let signer = Issuer::from_encoded(private).map_err(|_| invalid)?;
        let warmup = Verifier::from_encoded(warmup).map_err(|_| invalid)?;
        if warmup == callers
            || warmup == signer.verifier()
            || signer.verifier() == callers
            || signer.verifier() != Verifier::from_encoded(public).map_err(|_| invalid)?
        {
            return Err(invalid);
        }
        Ok(Self { signer, warmup })
    }

    fn claims(issuer: Verifier, encoded: &str, audience: &str) -> Result<Value, Failure> {
        let bytes = issuer.verify(encoded).map_err(|_| UNAUTHORIZED)?;
        let claims: Value = serde_json::from_slice(&bytes).map_err(|_| UNAUTHORIZED)?;
        if claims["audience"] != audience || claims["exp"].as_u64().ok_or(UNAUTHORIZED)? <= now()? {
            return Err(UNAUTHORIZED);
        }
        Ok(claims)
    }

    /// These system-only operations have no tenant, reservation, credential or
    /// upstream route to resolve. The worker checks placement before loading weights.
    fn maintenance(&self, intent: Value, warmup: bool, method: &str) -> Result<String, Failure> {
        if intent["company"] != "system"
            || intent["exp"].as_u64().ok_or(UNAUTHORIZED)? > now()? + 35
            || intent["principal"] != intent["purpose"]
            || intent["byok"] != false
            || intent["provider"] != "inference"
            || intent.get("units").is_some()
            || !intent["model"].is_string()
        {
            return Err(UNAUTHORIZED);
        }
        let artifact = if warmup {
            if intent["purpose"] != "warmup"
                || !matches!(
                    method,
                    "chat/completions"
                        | "embeddings"
                        | "rerank"
                        | "audio/speech"
                        | "audio/transcriptions"
                        | "audio/vad"
                )
            {
                return Err(UNAUTHORIZED);
            }
            json!({"generation":intent["target_generation"], "revision":intent["target_revision"]})
        } else {
            if !matches!(
                (method, intent["purpose"].as_str()),
                ("models", Some("discovery")) | ("embeddings", Some("probe"))
            ) || intent.get("target_generation").is_some()
                || intent.get("target_revision").is_some()
            {
                return Err(UNAUTHORIZED);
            }
            json!({"generation":"", "revision":""})
        };
        self.issue(intent, &artifact)
    }

    fn inference(&self, intent: Value, method: &str, artifact: &Value) -> Result<String, Failure> {
        if intent["byok"] != false
            || intent.get("target_revision").is_some()
            || intent.get("target_generation").is_some_and(|generation| {
                method != "rerank" || generation != &artifact["generation"]
            })
            || intent["purpose"] != "execute"
        {
            return Err(NO_ROUTE);
        }
        self.issue(intent, artifact)
    }

    pub fn chat(&self, turn: &Turn, call: &Value, artifact: &Value) -> Result<String, Failure> {
        let claims = &turn.0;
        let route = &claims["route"];
        if route["method"] != "chat/completions"
            || route["provider"] != "inference"
            || route["cost_origin"] != "platform"
            || route["free_pool"] != true
            || claims["exp"].as_u64().ok_or(NO_ROUTE)? <= now()?
            || !call["inference_digest"].is_string()
        {
            return Err(NO_ROUTE);
        }
        let id = uuid::Uuid::parse_str(call["operation_id"].as_str().ok_or(NO_ROUTE)?)
            .map_err(|_| NO_ROUTE)?;
        let intent = json!({
            "exp": claims["exp"], "audience":"router.inference", "attempt":id.simple().to_string(),
            "company":claims["company_id"], "principal":claims["user_id"], "method":"chat/completions",
            "model":call["model"], "digest":call["inference_digest"], "purpose":"execute",
            "provider":"inference", "byok":false
        });
        self.issue(intent, artifact)
    }

    fn issue(&self, intent: Value, artifact: &Value) -> Result<String, Failure> {
        let Artifact {
            generation,
            revision,
        } = Artifact::deserialize(artifact).map_err(|_| NO_ROUTE)?;
        let current = matches!(intent["purpose"].as_str(), Some("discovery" | "probe"));
        if generation.is_empty() != current || revision.is_empty() != current {
            return Err(NO_ROUTE);
        }
        let exp = intent["exp"].as_u64().ok_or(NO_ROUTE)?.min(now()? + 15);
        let permit = json!({
            "audience":"inference.execute", "exp":exp, "intent":intent,
            "generation":generation, "revision":revision
        });
        Ok(self
            .signer
            .sign(&serde_json::to_vec(&permit).map_err(|_| NO_ROUTE)?))
    }
}
