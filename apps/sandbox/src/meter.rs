//! One compute interval per assignment. Admission precedes delivery of user input.
use crate::engine::{Engine, connect};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    sync::Arc,
    time::{Duration, Instant},
};
use tokio_postgres::Client;
use uuid::Uuid;

pub struct Meter<'a> {
    pub engine: &'a Engine,
    pub actor: &'a Value,
}
struct Interval {
    database: Arc<Client>,
    tracing: Arc<Client>,
    actor: Value,
    user: String,
    month: String,
    activity: &'static str,
    limit: Option<u64>,
    started: Instant,
    included: i64,
}

#[derive(Debug)]
pub enum Denied {
    Empty,
    Busy,
}
impl std::fmt::Display for Denied {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::Empty => "Company code allowance exhausted. Add funds to continue.",
            Self::Busy => "Company code execution slot in use",
        })
    }
}
impl std::error::Error for Denied {}

impl Meter<'_> {
    async fn open(&self, activity: &'static str) -> Result<Interval> {
        let company = self.actor["company_id"]
            .as_str()
            .context("company required")?;
        let policy = &self.engine.settings;
        let reader = self.engine.database().await?;
        let tracing = self.engine.tracing().await?;
        let row = reader
            .query_one(
                "SELECT owner_user_id, balance > 0 FROM companies WHERE company_id=$1",
                &[&company],
            )
            .await?;
        let user = self.actor["user_id"]
            .as_str()
            .map(str::to_owned)
            .or(row.try_get::<_, Option<String>>(0)?)
            .filter(|s| !s.is_empty())
            .context("execution actor required")?;
        let restricted = policy.enforce_balance
            && !policy.exempt.contains(company)
            && !row.try_get::<_, bool>(1)?;
        let database = if restricted {
            let session = connect(&policy.database).await?;
            ensure!(
                session
                    .query_one(
                        "SELECT pg_try_advisory_lock(hashtext('sandbox.included'),hashtext($1))",
                        &[&company]
                    )
                    .await?
                    .try_get::<_, bool>(0)?,
                Denied::Busy
            );
            Arc::new(session)
        } else {
            reader
        };
        let row=database.query_one("WITH period AS (SELECT to_char(now() AT TIME ZONE 'UTC','YYYY-MM:') || $1::text AS id)
            SELECT id,coalesce(elapsed_us,0) FROM period LEFT JOIN sandbox_months ON sandbox_month_id=id", &[&company]).await?;
        let included = policy.included_us;
        let limit = if restricted {
            let left = included - row.try_get::<_, i64>(1)?;
            ensure!(left > 0, Denied::Empty);
            Some(left as u64)
        } else {
            None
        };
        Ok(Interval {
            database,
            tracing,
            actor: self.actor.clone(),
            user,
            month: row.try_get(0)?,
            activity,
            limit,
            included,
            started: Instant::now(),
        })
    }
    pub async fn assign<T>(
        &self,
        activity: &'static str,
        operation: impl Future<Output = Result<T>>,
    ) -> Result<T> {
        let mut guard = Charge(Some(self.open(activity).await?));
        let interval = guard.0.as_ref().unwrap();
        let result = if let Some(limit) = interval.limit {
            tokio::time::timeout(Duration::from_micros(limit), operation)
                .await
                .unwrap_or_else(|_| Err(Denied::Empty.into()))
        } else {
            operation.await
        };
        let receipt = guard.0.take().unwrap().finish(result.is_ok());
        tokio::spawn(receipt).await??;
        result
    }
}

// Dropping the HTTP future also closes the worker stream. Account for the elapsed part once.
struct Charge(Option<Interval>);
impl Drop for Charge {
    fn drop(&mut self) {
        if let Some(item) = self.0.take() {
            let receipt = item.finish(false);
            tokio::spawn(async move {
                if let Err(error) = receipt.await {
                    eprintln!("cancelled assignment settlement: {error:#}");
                }
            });
        }
    }
}

impl Interval {
    fn finish(self, success: bool) -> impl Future<Output = Result<()>> + Send + 'static {
        let us =
            (self.started.elapsed().as_micros() as u64).min(self.limit.unwrap_or(u64::MAX)) as i64;
        async move {
            let total=self.database.query_one("INSERT INTO sandbox_months (sandbox_month_id,elapsed_us) VALUES ($1,$2)
                ON CONFLICT (sandbox_month_id) DO UPDATE SET elapsed_us=sandbox_months.elapsed_us+EXCLUDED.elapsed_us
                RETURNING elapsed_us", &[&self.month,&us]).await?.try_get::<_,i64>(0)?;
            let paid = billable(total, us, self.included);
            let company = self.actor["company_id"]
                .as_str()
                .context("missing company")?;
            let id = Uuid::new_v4().simple().to_string();
            let trace = self.actor["trace_id"].as_str().unwrap_or(&id);
            let attrs = json!({"platform.billing.quantity":paid,"platform.billing.resource_name":"sandbox:millisecond",
                "platform.billing.usage_type":"agent_execution","platform.billing.pending_settlement":paid>0,
                "platform.tenant.company_id":company,"platform.user.id":self.user,"platform.flow_id":self.actor["flow_id"],
                "sandbox.activity":self.activity,"sandbox.elapsed_us":us,
                "sandbox.node_id":self.actor.get("source_node_id").or_else(||self.actor.get("node_id"))});
            let status = if success { "OK" } else { "ERROR" };
            let namespace = self.actor["namespace"].as_str().unwrap_or("default");
            self.tracing.execute("INSERT INTO spans (span_id,trace_id,operation_name,event_type,kind,service_name,status,company_id,user_id,namespace,start_time,end_time,duration_ms,attributes,events)
             VALUES ($1,$2,'sandbox.compute','sandbox.compute','INTERNAL','sandbox',$3,$4,$5,$6,
             (now() AT TIME ZONE 'UTC')-($7::bigint * INTERVAL '1 microsecond'),now() AT TIME ZONE 'UTC',$7::bigint/1000,$8,'[]'::jsonb)",
             &[&&id[..16],&trace,&status,&company,&self.user,&namespace,&us,&attrs]).await?;
            Ok(())
        }
    }
}
fn billable(total: i64, us: i64, included: i64) -> i64 {
    (total / 1000 - ((total - us).max(included) / 1000)).max(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn charges_only_the_increment_above_the_company_threshold() {
        for (base, expected) in [(0, 0), (580_000_000, 30_000), (600_000_000, 50_000)] {
            let sum: i64 = (1..=1000)
                .map(|i| billable(base + i * 50_000, 50_000, 600_000_000))
                .sum();
            assert_eq!(sum, expected);
        }
        for (base, count, interval, expected) in [
            (599_950_000, 12, 10_000, 70),
            (600_000_000, 1_000, 101, 101),
        ] {
            let charged: i64 = (1..=count)
                .map(|i| billable(base + i * interval, interval, 600_000_000))
                .sum();
            assert_eq!(charged, expected);
        }
        assert_eq!(billable(600_001_001, 2, 600_000_000), 1);
    }
}
