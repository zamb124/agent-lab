//! A live authority read followed by a strongly consistent OpenFGA check.
//! Only the signed, request-specific decision may cross into admission.
use super::{
    DENIED, Failure, UNAUTHORIZED, UNAVAILABLE, permit,
    plan::{Expected, Plan, Request},
    public_key,
    storage::{Connection, Database, LIMIT},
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

const ACCESS: &str = "
    AND has_function_privilege('public.router_identity(text)','EXECUTE')
    AND NOT has_function_privilege('public.router_pending_byok(text,text)','EXECUTE')
    AND NOT has_function_privilege('public.router_finish_byok(text,text,text)','EXECUTE')
    AND NOT has_function_privilege('public.router_defer_receipt(text,text,integer)','EXECUTE')
    AND NOT has_function_privilege('public.router_claim_receipts()','EXECUTE')
    AND NOT has_function_privilege('public.router_pause_receipt(text,bigint,integer)','EXECUTE')
";

pub(super) struct Identity {
    database: Database,
    reader: Connection,
    claims: Connection,
    grants: OpenFga,
    signer: Issuer,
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
        match grants
            .check(
                &self.principal,
                &[],
                None,
                Some(Consistency::HigherConsistency),
            )
            .await
        {
            Ok(true) => Ok(()),
            Ok(false) => Err(DENIED),
            Err(_) => Err(UNAVAILABLE),
        }
    }
}

impl Identity {
    pub(super) fn configured() -> Result<Option<Self>, &'static str> {
        if env::var_os("ROUTER_IDENTITY_DSN").is_none()
            && env::var_os("ROUTER_IDENTITY_PRIVATE_KEY").is_none()
            && env::var_os("ROUTER_CATALOG_REVISION").is_none()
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
        let mut privileges = ACCESS.to_owned();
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
            reader: Connection::default(),
            claims: Connection::default(),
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
            session
                .client
                .query_typed_opt(sql, params)
                .await
                .map_err(|_| ())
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
        linnex_capabilities::Verifier::from_encoded(encoded) == Ok(self.signer.verifier())
    }

    pub(super) async fn ready(&self) -> Result<(), Failure> {
        // An impossible digest exercises the actual function with the current role.
        if self.lookup("").await?.is_some() {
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
        key: &Authority,
        data: &Value,
        proof: &str,
        alternate: &str,
    ) -> Result<(), Failure> {
        let release = self.catalog_revision.as_deref().ok_or(UNAVAILABLE)?;
        key.check(&self.grants).await?;
        let scope = key.scope();
        let operation = data["operation_id"].as_str().ok_or(UNAVAILABLE)?;
        let digest = data["request_digest"].as_str().ok_or(UNAVAILABLE)?;
        // Keep contended claims off the lane serving catalog and admission reads.
        let row = self
            .query(
                &self.claims,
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
    ) -> Result<(String, Option<Expected>), Failure> {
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
        let mut payload = json!({
            "audience":"router-admission-v1", "action":action,
            "snapshot":key.snapshot, "previous":key.previous, "epoch":key.authority.epoch, "scope":key.authority.scope(),
            "request":data.to_string(),
        });
        let mut expected = None;
        if let Some(request) = request {
            let generation: &str = key.row.try_get("publication_id").map_err(|_| UNAVAILABLE)?;
            let raw: &str = key.row.try_get("choices").map_err(|_| UNAVAILABLE)?;
            let choices = serde_json::from_str(raw).map_err(|_| UNAVAILABLE)?;
            let mut plan = Plan::select(&request, generation, &choices, &key.snapshot)?;
            if let Some(store) = recovery {
                plan.authorize_receipt(
                    store,
                    data["operation_id"].as_str().ok_or(UNAVAILABLE)?,
                    request.method,
                );
            }
            payload["plan"] = serde_json::to_value(&plan).map_err(|_| UNAVAILABLE)?;
            expected = Some(plan.expected(key.authority));
        }
        payload["exp"] = json!(permit::now()? + 5);
        let wire = serde_json::to_vec(&payload).map_err(|_| UNAVAILABLE)?;
        Ok((self.signer.sign(&wire), expected))
    }
}
