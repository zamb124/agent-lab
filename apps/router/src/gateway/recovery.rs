//! Failure-only delivery of the original evidence. No admission or provider requests here.
use super::storage::{Connection, Database, LIMIT, Session};
use super::{Shared, control::Ack, public_key};
use crate::metrics::Metrics;
use futures_util::{StreamExt, stream};
use linnex_capabilities::{Fingerprint, Issuer, Verifier};
use std::{
    env,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::Duration,
};
use tokio::{
    sync::Semaphore,
    time::{sleep, timeout},
};
use tokio_postgres::Client;

const ACCESS: &str = "
       AND NOT has_function_privilege('public.router_identity(text)','EXECUTE')
       AND has_function_privilege('public.router_defer_receipt(text,text,integer)','EXECUTE')
       AND has_function_privilege('public.router_claim_receipts()','EXECUTE')
       AND has_function_privilege('public.router_pause_receipt(text,bigint,integer)','EXECUTE')
";

pub(super) struct Recovery {
    signer: Issuer,
    previous: Option<Verifier>,
    database: Database,
    // Keep recovery independent from a burst of failed foreground confirmations.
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
    pub(super) fn configured() -> Result<Option<Self>, &'static str> {
        let raw = match env::var("ROUTER_RECEIPT_DSN") {
            Err(env::VarError::NotPresent)
                if env::var_os("ROUTER_RECEIPT_PRIVATE_KEY").is_none()
                    && env::var_os("ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY").is_none() =>
            {
                return Ok(None);
            }
            Err(_) => return Err("Invalid Router receipt DSN"),
            Ok(raw) => raw,
        };
        let database = Database::new(&raw, "linnex-router-receipts", ACCESS)?;
        let invalid = "Invalid Router receipt signing key";
        let key = env::var("ROUTER_RECEIPT_PRIVATE_KEY").map_err(|_| invalid)?;
        let signer = Issuer::from_encoded(&key).map_err(|_| invalid)?;
        let previous = public_key("ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY")?;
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
            || env::var("ROUTER_CONTROL_TOKEN").as_ref() == Ok(&key)
        {
            return Err(invalid);
        }
        Ok(Some(Self {
            signer,
            previous,
            database,
            writer: Connection::default(),
            worker: Connection::default(),
            writes: Semaphore::new(16),
            healthy: AtomicBool::new(false),
        }))
    }

    pub(super) fn ready(&self) -> bool {
        self.healthy.load(Ordering::Acquire)
    }

    /// Only an exact match to the original committed receipt may recover a lost acknowledgement.
    pub(super) async fn confirm_or_defer(
        &self,
        id: &str,
        body: &[u8],
        delay: i32,
        metrics: &Metrics,
    ) -> bool {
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
                return true;
            }
            Ok(Ok(status)) if status == "deferred" => metrics.deferred.inc(),
            Ok(Ok(status)) if status == "refused" => metrics.not_deferred.inc(),
            _ => {
                self.writer.discard();
                metrics.recovery_errors.inc();
            }
        }
        false
    }

    async fn claim(&self) -> Result<(Arc<Session>, Vec<tokio_postgres::Row>), ()> {
        let client = self.worker.acquire(&self.database).await?;
        let rows = client.client
            .query(
                "SELECT operation_id,body,proof,attempt,last_attempt FROM public.router_claim_receipts()",
                &[],
            )
            .await
            .map_err(|_| ())?;
        Ok((client, rows))
    }
}

pub(super) async fn run(gateway: Shared) {
    let Some(store) = &gateway.recovery else {
        return;
    };
    let stopping = &gateway.drain.stopping;
    while !stopping.is_cancelled() {
        let result = timeout(LIMIT, store.claim()).await;
        store
            .healthy
            .store(matches!(result, Ok(Ok(_))), Ordering::Release);
        let delay = match result {
            Ok(Ok((client, rows))) => {
                let full = rows.len() == 8;
                stream::iter(rows)
                    .for_each_concurrent(8, |row| replay(&gateway, store, &client.client, row))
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
        tokio::select! {
            _ = stopping.cancelled() => break,
            _ = sleep(delay) => {}
        }
    }
}

async fn replay(gateway: &Shared, store: &Recovery, client: &Client, row: tokio_postgres::Row) {
    let (Ok(id), Ok(wire), Ok(proof), Ok(attempt), Ok(last)) = (
        row.try_get::<_, &str>(0),
        row.try_get::<_, &str>(1),
        row.try_get::<_, &str>(2),
        row.try_get::<_, i64>(3),
        row.try_get::<_, bool>(4),
    ) else {
        gateway.metrics.recovery_errors.inc();
        return;
    };
    let verified = std::iter::once(store.signer.verifier())
        .chain(store.previous)
        .any(|key| {
            key.verify(proof)
                .is_ok_and(|bytes| bytes == fingerprint(id, wire.as_bytes()).as_bytes())
        });
    let ack = if verified {
        gateway
            .submit_wire(id, wire.to_owned().into(), Duration::from_secs(4))
            .await
    } else {
        Ack::Refused
    };
    // Only the settlement transaction removes evidence. Even a spurious 200 cannot delete it.
    if matches!(ack, Ack::Recorded) {
        gateway.metrics.recovered.inc();
        return;
    }
    if last || matches!(ack, Ack::Refused) {
        gateway.metrics.recovery_stopped.inc();
    }
    let delay = match ack {
        Ack::Delayed(seconds) => seconds,
        Ack::Refused => 0,
        _ => return, // the lease already includes backoff
    };
    let paused = async {
        client
            .execute(
                "SELECT public.router_pause_receipt($1,$2,$3)",
                &[&id, &attempt, &delay],
            )
            .await
    };
    if !matches!(timeout(LIMIT, paused).await, Ok(Ok(_))) {
        store.worker.discard();
        gateway.metrics.recovery_errors.inc();
    }
}
