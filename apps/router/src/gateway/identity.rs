//! A live authority read followed by a strongly consistent OpenFGA check.
//! Only the signed, request-specific decision may cross into admission.
use super::{
    DENIED, Failure, UNAUTHORIZED, UNAVAILABLE, permit,
    plan::{Expected, Plan, Request, Subject},
    public_key,
    storage::{ClaimLanes, Connection, Database, LIMIT},
};
use crate::metrics::Metrics;
use linnex_authz::{Consistency, OpenFga, Tuple};
use linnex_capabilities::Issuer;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{env, time::Instant};
use tokio::time::timeout;
use tokio_postgres::{
    Row,
    types::{ToSql, Type},
};

mod turn;

#[derive(Clone, Copy, PartialEq)]
pub(super) enum Publication {
    Applications,
    Turns,
    Local,
}

pub(super) enum Witness {
    Application(Authority),
    Turn(Box<turn::TurnWitness>),
}

const ACCESS: &str = "
    AND has_function_privilege('public.router_identity(text)','EXECUTE')
    AND NOT has_function_privilege('public.router_pending_byok(text,text)','EXECUTE')
    AND NOT has_function_privilege('public.router_finish_byok(text,text,text)','EXECUTE')
    AND NOT has_function_privilege('public.router_finish_published(text,text,text,text)','EXECUTE')
    AND NOT has_function_privilege('public.router_claim_batch(boolean)','EXECUTE')
    AND NOT has_function_privilege('public.router_defer_receipt(text,text,integer)','EXECUTE')
    AND NOT has_function_privilege('public.router_claim_receipts()','EXECUTE')
    AND NOT has_function_privilege('public.router_pause_receipt(text,bigint,integer)','EXECUTE')
";

pub(super) enum Permission {
    Signed(String),
    Granted(Value),
}

pub(super) struct Identity {
    keys: Option<super::publication::PublicationKeys>,
    database: Database,
    reader: Connection,
    claims: ClaimLanes,
    grants: OpenFga,
    signer: Option<Issuer>,
    pub(super) catalog_revision: Option<String>,
}

struct CheckedKey {
    row: Row,
    snapshot: String,
    previous: bool,
    authority: Authority,
}

/// Recheck this exact principal on a connection change. The database fences the original epoch.
pub(super) struct Authority {
    digest: String,
    epoch: i64,
    principal: Tuple,
}

impl Authority {
    fn scope(&self) -> String {
        format!("{}#{}", self.principal.object, self.principal.user)
    }

    async fn check(&self, grants: &OpenFga) -> Result<(), Failure> {
        check_permission(grants, &self.principal).await
    }
}

async fn check_permission(grants: &OpenFga, principal: &Tuple) -> Result<(), Failure> {
    match grants
        .check(principal, &[], None, Some(Consistency::HigherConsistency))
        .await
    {
        Ok(true) => Ok(()),
        Ok(false) => Err(DENIED),
        Err(_) => Err(UNAVAILABLE),
    }
}

impl Identity {
    pub(super) fn configured(control: bool) -> Result<Option<Self>, &'static str> {
        if env::var_os("ROUTER_IDENTITY_DSN").is_none()
            && env::var_os("ROUTER_IDENTITY_PRIVATE_KEY").is_none()
            && env::var_os("ROUTER_CATALOG_REVISION").is_none()
            && env::var_os("ROUTER_PUBLICATION_KEY").is_none()
            && env::var_os("ROUTER_PUBLICATION_PREVIOUS_KEY").is_none()
        {
            return Ok(None);
        }
        let invalid = "Invalid Router identity configuration";
        let required = |key| env::var(key).map_err(|_| invalid);
        let catalog_revision = env::var_os("ROUTER_CATALOG_REVISION")
            .map(|s| s.into_string().map_err(|_| invalid))
            .transpose()?;
        if let Some(rev) = &catalog_revision
            && (!(1..=128).contains(&rev.len())
                || !rev
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b)))
        {
            return Err(invalid);
        }
        let keys = super::publication::PublicationKeys::configured()?;
        let mut privileges = ACCESS.to_owned();
        if keys.is_some() || !control {
            if catalog_revision.is_none() {
                return Err(invalid);
            }
            privileges.push_str(" AND has_function_privilege('public.router_turn_lookup(text,text)','EXECUTE')
                                  AND has_function_privilege('public.router_admit_turn(text,text,text)','EXECUTE')
                                  AND has_function_privilege('public.router_admit_units(text,text,text)','EXECUTE')
                                  AND has_function_privilege('public.router_local_probe(text)','EXECUTE')
                                  AND NOT has_function_privilege('public.router_local_turn(text,jsonb)','EXECUTE')
                                  AND NOT has_function_privilege('public.router_turn_context(text,jsonb,boolean)','EXECUTE')
                                  AND NOT has_function_privilege('public.router_reserve_published(text,bigint,jsonb,public.companies,text,text,text,boolean,jsonb,numeric,text)','EXECUTE')");
            privileges.push_str(" AND has_function_privilege('public.router_admit_published(text,text,text,bigint,text)','EXECUTE')");
        }
        if catalog_revision.is_some() {
            privileges.push_str(" AND has_function_privilege('public.router_admission_context(text,text,text[],text)','EXECUTE')");
            privileges.push_str(" AND has_function_privilege('public.router_catalog(text,text,text,boolean,bigint)','EXECUTE')");
            privileges.push_str(" AND has_function_privilege('public.router_claim_replacement(text,text,text,text,text,bigint,text,text)','EXECUTE')");
        }
        let database = Database::new(
            &required("ROUTER_IDENTITY_DSN")?,
            "linnex-router-identity",
            &privileges,
        )?;
        let signer = if control {
            let key = required("ROUTER_IDENTITY_PRIVATE_KEY")?;
            let signer = Issuer::from_encoded(&key).map_err(|_| invalid)?;
            for role in [
                "ROUTER_INTENT_PUBLIC_KEY",
                "ROUTER_PERMIT_PUBLIC_KEY",
                "ROUTER_WARMUP_PUBLIC_KEY",
                "ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY",
            ] {
                if public_key(role)? == Some(signer.verifier()) {
                    return Err(invalid);
                }
            }
            for role in [
                "ROUTER_RECEIPT_PRIVATE_KEY",
                "ROUTER_PERMIT_PRIVATE_KEY",
                "ROUTER_CONTROL_TOKEN",
            ] {
                if env::var(role).as_ref() == Ok(&key) {
                    return Err(invalid);
                }
            }
            Some(signer)
        } else {
            None
        };
        let grants = OpenFga::new(
            &required("OPENFGA__API_URL")?,
            &required("OPENFGA__STORE_ID")?,
            required("OPENFGA__AUTHORIZATION_MODEL_ID")?,
            env::var("OPENFGA__API_TOKEN")
                .ok()
                .filter(|v| !v.is_empty())
                .as_deref(),
            LIMIT,
        )
        .map_err(|_| invalid)?;
        Ok(Some(Self {
            database,
            keys,
            reader: Connection::default(),
            claims: ClaimLanes::default(),
            grants,
            signer,
            catalog_revision,
        }))
    }

    async fn lookup(&self, digest: &str) -> Result<Option<Row>, Failure> {
        self.read(
            "SELECT * FROM public.router_identity($1)",
            &[(&digest, Type::TEXT)],
        )
        .await
    }

    async fn read(
        &self,
        sql: &str,
        params: &[(&(dyn ToSql + Sync), Type)],
    ) -> Result<Option<Row>, Failure> {
        self.query(&self.reader, sql, params).await
    }

    async fn query(
        &self,
        lane: &Connection,
        sql: &str,
        params: &[(&(dyn ToSql + Sync), Type)],
    ) -> Result<Option<Row>, Failure> {
        let read = async {
            let session = lane.acquire(&self.database).await?;
            session.query_optional(sql, params).await
        };
        match timeout(LIMIT, read).await {
            Ok(Ok(row)) => Ok(row),
            _ => {
                lane.discard();
                Err(UNAVAILABLE)
            }
        }
    }

    pub(super) fn matches(&self, encoded: &str) -> bool {
        self.signer.as_ref().is_some_and(|signer| {
            linnex_capabilities::Verifier::from_encoded(encoded) == Ok(signer.verifier())
        })
    }

    /// Verify a real, current publication without reading a tenant secret or
    /// initiating a model call. No cached success survives revocation.
    pub(super) async fn publication_ready(&self, publication: Publication) -> Result<(), Failure> {
        let revision = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        let probe = match publication {
            Publication::Local => "SELECT public.router_local_probe($1)",
            Publication::Turns => "SELECT public.router_turn_probe($1)",
            Publication::Applications => "SELECT public.router_publication_probe($1)",
        };
        let params = [(&revision as &(dyn ToSql + Sync), Type::TEXT)];
        let (row, ()) = tokio::try_join!(self.read(probe, &params), async {
            self.claims
                .prepare(&self.database)
                .await
                .map_err(|_| UNAVAILABLE)
        },)?;
        let row = row.ok_or(UNAVAILABLE)?;
        if publication == Publication::Local {
            return match row.try_get::<_, bool>(0) {
                Ok(true) if self.published_turn() => Ok(()),
                _ => Err(UNAVAILABLE),
            };
        }
        let keys = self.keys.as_ref().ok_or(UNAVAILABLE)?;
        let proof: &str = row.try_get(0).map_err(|_| UNAVAILABLE)?;
        let opened = keys.open(
            proof,
            linnex_capabilities::PublicationScope::Readiness { release: revision },
        )?;
        if opened != json!({"ready": true}) {
            return Err(UNAVAILABLE);
        }
        Ok(())
    }

    pub(super) async fn ready(&self) -> Result<(), Failure> {
        // Check the pinned store and model without a real customer's identity.
        // Either decision is valid for this probe. A transport or schema error is not.
        let probe = Tuple {
            user: "user:router-readiness".into(),
            relation: "can_admin".into(),
            object: "company:router-readiness".into(),
        };
        let permission = async {
            self.grants
                .check(&probe, &[], None, None)
                .await
                .map_err(|_| UNAVAILABLE)
        };
        let (row, _) = tokio::try_join!(self.lookup(""), permission)?;
        if row.is_some() {
            return Err(UNAVAILABLE);
        }
        Ok(())
    }

    async fn authenticate(
        &self,
        token: &str,
        telemetry: Option<&Metrics>,
        request: Option<&Request<'_>>,
    ) -> Result<CheckedKey, Failure> {
        let start = Instant::now();
        let digest = format!("{:x}", Sha256::digest(token.as_bytes()));
        let row = if let Some(req) = request {
            self.read(
                "SELECT * FROM public.router_admission_context($1,$2,$3,$4)",
                &[
                    (&digest, Type::TEXT),
                    (&req.release, Type::TEXT),
                    (&req.aliases, Type::TEXT_ARRAY),
                    (&req.method, Type::TEXT),
                ],
            )
            .await?
        } else {
            self.lookup(&digest).await?
        }
        .ok_or(UNAUTHORIZED)?;
        let epoch: Option<i64> = row.try_get("epoch").map_err(|_| UNAVAILABLE)?;
        let epoch = epoch.ok_or(DENIED)?;
        if row
            .try_get::<_, bool>("changing")
            .map_err(|_| UNAVAILABLE)?
        {
            return Err(UNAVAILABLE);
        }
        let key = Tuple {
            user: row.try_get("principal").map_err(|_| UNAVAILABLE)?,
            relation: "can_admin".into(),
            object: row.try_get("resource").map_err(|_| UNAVAILABLE)?,
        };
        if !key
            .user
            .strip_prefix("user:")
            .is_some_and(|id| !id.is_empty() && !id.contains(':') && id != "*")
        {
            return Err(DENIED);
        }
        let check = Instant::now();
        let authority = Authority {
            digest,
            epoch,
            principal: key,
        };
        let allowed = authority.check(&self.grants).await;
        if let Some(metrics) = telemetry {
            metrics.observe_identity(check.duration_since(start), check.elapsed());
        }
        allowed?;
        Ok(CheckedKey {
            authority,
            snapshot: row.try_get("snapshot").map_err(|_| UNAVAILABLE)?,
            previous: row.try_get("previous").map_err(|_| UNAVAILABLE)?,
            row,
        })
    }

    pub(super) async fn catalog(&self, token: &str, revision: &str) -> Result<Value, Failure> {
        if !token.starts_with("lnxr_") {
            return Err(UNAUTHORIZED);
        }
        let key = self.authenticate(token, None, None).await?;
        let row = self
            .read(
                "SELECT * FROM public.router_catalog($1,$2,$3,$4,$5)",
                &[
                    (&key.authority.digest, Type::TEXT),
                    (&revision, Type::TEXT),
                    (&key.snapshot, Type::TEXT),
                    (&key.previous, Type::BOOL),
                    (&key.authority.epoch, Type::INT8),
                ],
            )
            .await?
            .ok_or(UNAVAILABLE)?;
        match row.try_get::<_, &str>("outcome").map_err(|_| UNAVAILABLE)? {
            "ok" => {
                let models: &str = row.try_get("models").map_err(|_| UNAVAILABLE)?;
                serde_json::from_str(models).map_err(|_| UNAVAILABLE)
            }
            "expired" => Err(UNAUTHORIZED),
            "denied" => Err(DENIED),
            _ => Err(UNAVAILABLE),
        }
    }

    pub(super) async fn claim_replacement(
        &self,
        witness: &Witness,
        data: &Value,
        proof: &str,
        alternate: &str,
    ) -> Result<(), Failure> {
        let release = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        let key = match witness {
            Witness::Application(key) => key,
            Witness::Turn(turn) => return self.replace_turn(turn, data, proof, alternate).await,
        };
        key.check(&self.grants).await?;
        let scope = key.scope();
        let operation = data["operation_id"].as_str().ok_or(UNAVAILABLE)?;
        let digest = data["request_digest"].as_str().ok_or(UNAVAILABLE)?;
        let (lane, _owner) = self
            .claims
            .select(&key.principal.object)
            .map_err(|_| UNAVAILABLE)?;
        let row = self
            .query(
                lane,
                "SELECT public.router_claim_replacement($1,$2,$3,$4,$5,$6,$7,$8)",
                &[
                    (&key.digest, Type::TEXT),
                    (&operation, Type::TEXT),
                    (&digest, Type::TEXT),
                    (&release, Type::TEXT),
                    (&scope, Type::TEXT),
                    (&key.epoch, Type::INT8),
                    (&proof, Type::TEXT),
                    (&alternate, Type::TEXT),
                ],
            )
            .await?
            .ok_or(UNAVAILABLE)?;
        match row.try_get::<_, bool>(0) {
            Ok(true) => Ok(()),
            Ok(false) => Err(DENIED),
            Err(_) => Err(UNAVAILABLE),
        }
    }

    pub(super) async fn authorize(
        &self,
        token: &str,
        action: &str,
        data: &Value,
        telemetry: Option<&Metrics>,
        recovery: Option<&super::recovery::Recovery>,
    ) -> Result<(Permission, Option<Expected>), Failure> {
        if action == "reconnect" && self.catalog_revision.is_some() {
            return Err(DENIED);
        }
        let request = self
            .catalog_revision
            .as_deref()
            .filter(|_| action == "admit")
            .map(|release| Request::parse(release, data))
            .transpose()?;
        let key = self
            .authenticate(token, telemetry, request.as_ref())
            .await?;
        let scope = key.authority.scope();
        let epoch = key.authority.epoch;
        let mut signed_plan = None;
        let mut expected = None;
        if let Some(request) = request {
            let generation: &str = key.row.try_get("publication_id").map_err(|_| UNAVAILABLE)?;
            let raw: &str = key.row.try_get("choices").map_err(|_| UNAVAILABLE)?;
            let choices = serde_json::from_str(raw).map_err(|_| UNAVAILABLE)?;
            let principal: Value = serde_json::from_str(&key.snapshot).map_err(|_| UNAVAILABLE)?;
            let subject = Subject::application(&principal)?;
            let mut plan = Plan::select(&request, generation, &choices, &subject)?;
            if let Some(store) = recovery {
                plan.authorize_receipt(
                    store,
                    data["operation_id"].as_str().ok_or(UNAVAILABLE)?,
                    request.method,
                    self.keys.is_some(),
                );
            }
            if let Some(keys) = &self.keys {
                let (route, mut command) = plan.open(keys, &request, &choices, &subject, data)?;
                command["previous"] = json!(key.previous);
                let command = command.to_string();
                let (lane, _owner) = self
                    .claims
                    .select(&key.authority.principal.object)
                    .map_err(|_| UNAVAILABLE)?;
                let row = self
                    .query(
                        lane,
                        "SELECT public.router_admit_published($1,$2,$3,$4,$5)",
                        &[
                            (&key.authority.digest, Type::TEXT),
                            (&request.release, Type::TEXT),
                            (&scope, Type::TEXT),
                            (&key.authority.epoch, Type::INT8),
                            (&command, Type::TEXT),
                        ],
                    )
                    .await?
                    .ok_or(UNAVAILABLE)?;
                plan.confirm_terms(reservation(&row)?)?;
                return Ok((
                    Permission::Granted(route),
                    Some(plan.expected(Witness::Application(key.authority), true)),
                ));
            }
            signed_plan = Some(serde_json::to_value(&plan).map_err(|_| UNAVAILABLE)?);
            expected = Some(plan.expected(Witness::Application(key.authority), false));
        }
        let mut payload = json!({
            "audience":"router-admission-v1", "action":action,
            "snapshot":key.snapshot, "previous":key.previous, "epoch":epoch, "scope":scope,
            "request":data.to_string(),
        });
        if let Some(plan) = signed_plan {
            payload["plan"] = plan;
        }
        payload["exp"] = json!(permit::now()? + 5);
        let wire = serde_json::to_vec(&payload).map_err(|_| UNAVAILABLE)?;
        Ok((
            Permission::Signed(self.signer.as_ref().ok_or(UNAVAILABLE)?.sign(&wire)),
            expected,
        ))
    }
}

fn reservation(row: &Row) -> Result<&str, Failure> {
    use axum::http::StatusCode;
    match row.try_get::<_, &str>(0).map_err(|_| UNAVAILABLE)? {
        response if response == "ok" || response.starts_with('{') => Ok(response),
        "funds" => Err(Failure::new(
            StatusCode::PAYMENT_REQUIRED,
            "insufficient_balance",
        )),
        "budget" => Err(Failure::new(
            StatusCode::PAYMENT_REQUIRED,
            "company_budget_exceeded",
        )),
        "project_limit" => Err(Failure::new(
            StatusCode::PAYMENT_REQUIRED,
            "project_daily_limit_exceeded",
        )),
        "key_limit" => Err(Failure::new(
            StatusCode::PAYMENT_REQUIRED,
            "key_daily_limit_exceeded",
        )),
        "replay" => Err(Failure::new(
            StatusCode::CONFLICT,
            "operation_already_admitted",
        )),
        "conflict" => Err(Failure::new(StatusCode::CONFLICT, "operation_conflict")),
        response if response.starts_with("wait:") => {
            let seconds = response[5..]
                .parse::<u32>()
                .ok()
                .filter(|n| (1..=86400).contains(n))
                .ok_or(UNAVAILABLE)?;
            let mut denied = Failure::new(StatusCode::TOO_MANY_REQUESTS, "free_quota_exceeded");
            denied.retry_after = Some(seconds);
            Err(denied)
        }
        "quota" => Err(Failure::new(
            StatusCode::TOO_MANY_REQUESTS,
            "project_byok_quota_exceeded",
        )),
        "expired" => Err(UNAUTHORIZED),
        "denied" => Err(DENIED),
        _ => Err(UNAVAILABLE),
    }
}
