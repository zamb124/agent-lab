//! Restricted receipt commands and redelivery. No admission or provider requests here.
use super::storage::{ClaimLanes, Connection, Database, LIMIT};
use super::{
    Shared,
    control::Ack,
    public_key,
    settlement::{Command, SettlementGrant},
};
use crate::metrics::Metrics;
use futures_util::{StreamExt, stream};
use linnex_capabilities::{Fingerprint, Issuer, Verifier};
use std::{
    env,
    sync::atomic::{AtomicBool, Ordering},
    time::Duration,
};
use tokio::{
    sync::Semaphore,
    time::{Instant, sleep, timeout},
};
use zeroize::Zeroizing;
pub(super) enum Stored {
    Recorded,
    Pending,
    Refused,
    Unavailable,
}

const ACCESS: &str = "
       AND NOT has_function_privilege('public.router_identity(text)','EXECUTE')
       AND has_function_privilege('public.router_finish_byok(text,text,text)','EXECUTE')
       AND has_function_privilege('public.router_finish_published(text,text,text,text)','EXECUTE')
       AND has_function_privilege('public.router_claim_batch(boolean)','EXECUTE')
       AND has_function_privilege('public.router_review_pending()','EXECUTE')
       AND NOT has_function_privilege('public.router_add_usage(public.router_operations,text,text,jsonb,jsonb)','EXECUTE')
       AND has_function_privilege('public.router_defer_receipt(text,text,integer)','EXECUTE')
       AND has_function_privilege('public.router_claim_receipts()','EXECUTE')
       AND has_function_privilege('public.router_pause_receipt(text,bigint,integer)','EXECUTE')
";

pub(super) struct Recovery {
    signer: Issuer,
    previous: Option<Verifier>,
    // Optional only during an overlap. Never used to sign new receipts.
    previous_settlement: Option<Issuer>,
    database: Database,
    // Keep recovery independent from a burst of failed foreground confirmations.
    direct: ClaimLanes,
    writer: Connection,
    worker: Connection,
    writes: Semaphore,
    healthy: AtomicBool,
}

fn fingerprint(id: &str, body: &[u8]) -> String {
    let mut digest = Fingerprint::new(b"router-receipt-v1");
    digest.add(id.as_bytes());
    digest.add(body);
    digest.finish()
}

impl Recovery {
    pub(super) fn settlement_grant(&self, id: &str, endpoint: &str) -> SettlementGrant {
        SettlementGrant::issue(&self.signer, id, endpoint)
    }

    pub(super) fn configured(control: bool) -> Result<Option<Self>, &'static str> {
        let raw = match env::var("ROUTER_RECEIPT_DSN") {
            Err(env::VarError::NotPresent)
                if env::var_os("ROUTER_RECEIPT_PRIVATE_KEY").is_none()
                    && env::var_os("ROUTER_RECEIPT_PREVIOUS_PRIVATE_KEY").is_none()
                    && env::var_os("ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY").is_none() =>
            {
                return Ok(None);
            }
            Err(_) => return Err("Invalid Router receipt DSN"),
            Ok(raw) => raw,
        };
        let database = Database::new(&raw, "linnex-router-receipts", ACCESS)?;
        let invalid = "Invalid Router receipt signing key";
        let key = Zeroizing::new(env::var("ROUTER_RECEIPT_PRIVATE_KEY").map_err(|_| invalid)?);
        let signer = Issuer::from_encoded(&key).map_err(|_| invalid)?;
        let previous = public_key("ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY")?;
        let previous_settlement = match env::var("ROUTER_RECEIPT_PREVIOUS_PRIVATE_KEY") {
            Err(env::VarError::NotPresent) if previous.is_some() && !control => {
                return Err("Standalone receipt recovery requires the previous settlement key");
            }
            Err(env::VarError::NotPresent) => None,
            Err(_) => return Err(invalid),
            Ok(raw) => {
                let encoded = Zeroizing::new(raw);
                let old = Issuer::from_encoded(&encoded).map_err(|_| invalid)?;
                if Some(old.verifier()) != previous
                    || env::var("ROUTER_CONTROL_TOKEN").as_ref() == Ok(&*encoded)
                {
                    return Err(invalid);
                }
                Some(old)
            }
        };
        for name in [
            "ROUTER_PERMIT_PUBLIC_KEY",
            "ROUTER_WARMUP_PUBLIC_KEY",
            "ROUTER_INTENT_PUBLIC_KEY",
        ] {
            if let Some(other) = public_key(name)?
                && (signer.verifier() == other || previous == Some(other))
            {
                return Err(invalid);
            }
        }
        if previous == Some(signer.verifier())
            || env::var("ROUTER_CONTROL_TOKEN").as_ref() == Ok(&*key)
        {
            return Err(invalid);
        }
        Ok(Some(Self {
            signer,
            previous,
            previous_settlement,
            database,
            direct: ClaimLanes::default(),
            writer: Connection::default(),
            worker: Connection::default(),
            writes: Semaphore::new(16),
            healthy: AtomicBool::new(false),
        }))
    }

    pub(super) async fn prepare_delivery(&self) -> Result<(), ()> {
        self.direct.prepare(&self.database).await
    }

    pub(super) fn ready(&self) -> bool {
        self.healthy.load(Ordering::Acquire)
    }

    /// A single typed statement. Delivery and recovery keep independent connections.
    pub(super) async fn finish_published(
        &self,
        id: &str,
        body: &[u8],
        command: &Command<'_>,
        budget: Duration,
        metrics: &Metrics,
    ) -> Ack {
        use tokio_postgres::types::Type;
        let Ok((lane, _owner)) = self.direct.select(id) else {
            metrics.recovery_errors.inc();
            return Ack::Transient;
        };
        let send = async {
            let session = lane.acquire(&self.database).await?;
            let wire = std::str::from_utf8(body).map_err(|_| ())?;
            let amount = command.charge.as_deref().unwrap_or("");
            let input: [(&(dyn tokio_postgres::types::ToSql + Sync), Type); 4] = [
                (&wire, Type::TEXT),
                (&command.proof, Type::TEXT),
                (&command.state, Type::TEXT),
                (&amount, Type::TEXT),
            ];
            let row = session
                .query_optional("SELECT public.router_finish_published($1,$2,$3,$4)", &input)
                .await?
                .ok_or(())?;
            row.try_get::<_, bool>(0).map_err(|_| ())
        };
        match timeout(budget, send).await {
            Ok(Ok(true)) => {
                metrics.direct_receipts.inc();
                Ack::Recorded
            }
            Ok(Ok(false)) => Ack::Refused,
            _ => {
                lane.discard();
                metrics.recovery_errors.inc();
                Ack::Transient
            }
        }
    }

    /// Only an exact match to the original committed receipt may recover a lost acknowledgement.
    pub(super) async fn confirm_or_defer(
        &self,
        id: &str,
        body: &[u8],
        delay: i32,
        metrics: &Metrics,
    ) -> Stored {
        let result = timeout(LIMIT, async {
            let _permit = self.writes.acquire().await.map_err(|_| ())?;
            let wire = std::str::from_utf8(body).map_err(|_| ())?;
            let proof = self.signer.sign(fingerprint(id, body).as_bytes());
            let client = self.writer.acquire(&self.database).await?;
            let row = client
                .client
                .query_one(
                    "SELECT public.router_defer_receipt($1,$2,$3)",
                    &[&wire, &proof, &delay],
                )
                .await
                .map_err(|_| ())?;
            row.try_get::<_, String>(0).map_err(|_| ())
        })
        .await;
        match result {
            Ok(Ok(status)) if status == "recorded" => {
                metrics.confirmed_by_store.inc();
                Stored::Recorded
            }
            Ok(Ok(status)) if status == "deferred" => Stored::Pending,
            Ok(Ok(status)) if status == "refused" => {
                metrics.not_deferred.inc();
                Stored::Refused
            }
            _ => {
                self.writer.discard();
                metrics.recovery_errors.inc();
                Stored::Unavailable
            }
        }
    }

    /// The original sender owns attempt zero. A later lease always wins this update.
    pub(super) async fn apply_backoff(
        &self,
        id: &str,
        attempt: i64,
        last: bool,
        ack: &Ack,
        metrics: &Metrics,
    ) {
        if last || matches!(ack, Ack::Refused) {
            metrics.recovery_stopped.inc();
        }
        let delay = match ack {
            Ack::Refused => 0,
            Ack::Delayed(seconds) => *seconds,
            _ => return, // the lease already includes backoff
        };
        let lane = if attempt == 0 {
            &self.writer
        } else {
            &self.worker
        };
        let paused = async {
            let client = lane.acquire(&self.database).await?;
            client
                .client
                .execute(
                    "SELECT public.router_pause_receipt($1,$2,$3)",
                    &[&id, &attempt, &delay],
                )
                .await
                .map_err(|_| ())
        };
        if !matches!(timeout(LIMIT, paused).await, Ok(Ok(_))) {
            lane.discard();
            metrics.recovery_errors.inc();
        }
    }

    async fn review_pending(&self) -> Result<bool, ()> {
        self.worker
            .acquire(&self.database)
            .await?
            .client
            .query_one("SELECT public.router_review_pending()", &[])
            .await
            .map_err(|_| ())?
            .try_get(0)
            .map_err(|_| ())
    }

    async fn claim(&self, published_only: bool) -> Result<Vec<tokio_postgres::Row>, ()> {
        let client = self.worker.acquire(&self.database).await?;
        client
            .client
            .query(
                "SELECT * FROM public.router_claim_batch($1)",
                &[&published_only],
            )
            .await
            .map_err(|_| ())
    }
}

pub(super) async fn run(gateway: Shared) {
    let Some(store) = &gateway.recovery else {
        return;
    };
    let stopping = &gateway.drain.stopping;
    let published_only = gateway.control.is_none();
    let mut next_review = Instant::now();
    while !stopping.is_cancelled() {
        let result = timeout(LIMIT, store.claim(published_only)).await;
        store
            .healthy
            .store(matches!(result, Ok(Ok(_))), Ordering::Release);
        let delay = match result {
            Ok(Ok(rows)) => {
                let full = rows.len() == 8;
                stream::iter(rows)
                    .for_each_concurrent(8, |row| replay(&gateway, store, row))
                    .await;
                if full {
                    Duration::from_millis(100)
                } else {
                    Duration::from_secs(2)
                }
            }
            _ => {
                store.worker.discard();
                gateway.metrics.recovery_errors.inc();
                Duration::from_secs(5)
            }
        };
        // Monitor the durable queue even while the System ticket worker is offline.
        // Do this after replay, outside the admission and settlement lanes.
        if published_only
            && store.ready()
            && Instant::now() >= next_review
            && !stopping.is_cancelled()
        {
            match timeout(LIMIT, store.review_pending()).await {
                Ok(Ok(waiting)) => {
                    gateway.metrics.review_waiting.set(i64::from(waiting));
                    next_review = Instant::now() + Duration::from_secs(30);
                }
                _ => {
                    store.worker.discard();
                    gateway.metrics.recovery_errors.inc();
                    next_review = Instant::now() + Duration::from_secs(5);
                }
            }
        }
        tokio::select! {
            _ = stopping.cancelled() => break,
            _ = sleep(delay) => {}
        }
    }
}

async fn replay(gateway: &Shared, store: &Recovery, row: tokio_postgres::Row) {
    let (Ok(id), Ok(wire), Ok(proof), Ok(attempt), Ok(last), Ok(method), Ok(binding), Ok(pricing)) = (
        row.try_get::<_, &str>(0),
        row.try_get::<_, &str>(1),
        row.try_get::<_, &str>(2),
        row.try_get::<_, i64>(3),
        row.try_get::<_, bool>(4),
        row.try_get::<_, Option<&str>>(5),
        row.try_get::<_, Option<&str>>(6),
        row.try_get::<_, Option<&str>>(7),
    ) else {
        gateway.metrics.recovery_errors.inc();
        return;
    };
    let expected = fingerprint(id, wire.as_bytes());
    let verified = |key: Verifier| {
        key.verify(proof)
            .is_ok_and(|bytes| bytes == expected.as_bytes())
    };
    let current = verified(store.signer.verifier());
    let settlement = if current {
        Some(&store.signer)
    } else {
        store.previous_settlement.as_ref()
    };
    let ack = if !current && !store.previous.is_some_and(verified) {
        Ack::Refused
    } else if let (Some(signer), Some(method), Some(binding)) = (settlement, method, binding) {
        let mut grant = SettlementGrant::issue(signer, id, method);
        let valid = pricing.is_none_or(|raw| grant.priced(raw).is_ok());
        if valid
            && grant.binding() == binding
            && let Ok(v) = serde_json::from_str(wire)
            && let Ok(command) = grant.command(&v)
        {
            store
                .finish_published(id, wire.as_bytes(), &command, LIMIT, &gateway.metrics)
                .await
        } else {
            Ack::Refused
        }
    } else {
        // A public verification key can verify the old wire but cannot issue a proof.
        gateway
            .submit_wire(id, wire.to_owned().into(), Duration::from_secs(4))
            .await
    };
    // Only the settlement transaction removes evidence. Even a spurious 200 cannot delete it.
    if matches!(ack, Ack::Recorded) {
        gateway.metrics.recovered.inc();
        return;
    }
    store
        .apply_backoff(id, attempt, last, &ack, &gateway.metrics)
        .await;
}
