//! One authenticated, bounded PostgreSQL connection per independent role and lane.
use std::{
    net::IpAddr,
    sync::{Arc, Weak},
    time::Duration,
};
use tokio::sync::Mutex;
use tokio_postgres::{
    Client, Config, Row,
    config::{Host, SslMode},
    error::SqlState,
    types::{ToSql, Type},
};
use tokio_postgres_rustls::MakeRustlsConnect;
pub(super) const LIMIT: Duration = Duration::from_secs(2);
const ACCESS: &str = "
    SELECT NOT pg_catalog.pg_is_in_recovery()
       AND NOT has_schema_privilege('public', 'CREATE')
       AND NOT EXISTS (
         SELECT FROM pg_catalog.pg_roles r WHERE r.rolname = current_user
           AND (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
       )
       AND NOT EXISTS (
         SELECT FROM pg_catalog.pg_class t JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace
         WHERE n.nspname='public' AND t.relkind IN ('r','p','v','m','f')
           AND (has_table_privilege(t.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
             OR has_any_column_privilege(t.oid,'INSERT,UPDATE')
             OR (has_any_column_privilege(t.oid,'SELECT') AND NOT EXISTS (
                 SELECT FROM pg_catalog.pg_depend d JOIN pg_catalog.pg_extension e ON e.oid=d.refobjid
                 WHERE d.classid='pg_class'::regclass AND d.objid=t.oid AND d.deptype='e'
                   AND e.extname='pg_stat_statements' AND t.relkind='v'
             )))
       )
";

pub(super) struct Database {
    config: Config,
    tls: MakeRustlsConnect,
    check: String,
}

impl Database {
    pub(super) fn new(raw: &str, name: &str, privileges: &str) -> Result<Self, &'static str> {
        let mut config = database(raw)?;
        config.application_name(name);
        let (tls, _) =
            MakeRustlsConnect::with_native_certs().map_err(|_| "Missing database trust roots")?;
        Ok(Self {
            config,
            tls,
            check: format!("{ACCESS}{privileges}"),
        })
    }
}
#[derive(Default)]
pub(super) struct Connection(Mutex<Option<Arc<Session>>>);

// A company row lock must not block all other application admissions on the
// same PostgreSQL socket. Keep three active companies apart. Further companies
// share one overflow connection. PostgreSQL owns all correctness and ordering.
const DEDICATED: usize = 3;

#[derive(Default)]
pub(super) struct ClaimLanes {
    owners: std::sync::Mutex<[Weak<String>; DEDICATED]>,
    connections: [Connection; DEDICATED + 1],
}

impl ClaimLanes {
    /// Only the first socket is needed on an idle replica. The other lanes open
    /// on contention. Opening a socket checks the role without starting a claim.
    pub(super) async fn prepare(&self, store: &Database) -> Result<(), ()> {
        tokio::time::timeout(LIMIT, self.connections[0].acquire(store))
            .await
            .map_err(|_| ())??;
        Ok(())
    }

    /// Hold the returned owner across the DB operation. Cancellation releases
    /// the assignment automatically, even if PostgreSQL has not replied.
    pub(super) fn select(&self, company: &str) -> Result<(&Connection, Arc<String>), ()> {
        let mut owners = self.owners.lock().map_err(|_| ())?;
        let mut free = None;
        for (i, slot) in owners.iter().enumerate() {
            if let Some(owner) = slot.upgrade() {
                if owner.as_str() == company {
                    return Ok((&self.connections[i], owner));
                }
            } else if free.is_none() {
                free = Some(i);
            }
        }
        let owner = Arc::new(company.to_owned());
        if let Some(i) = free {
            owners[i] = Arc::downgrade(&owner);
        }
        Ok((&self.connections[free.unwrap_or(DEDICATED)], owner))
    }
}

pub(super) struct Session {
    pub(super) client: Client,
    driver: tokio::task::JoinHandle<()>,
}

impl Session {
    /// Each statement runs in its own implicit transaction. Retry only after
    /// PostgreSQL explicitly aborts it on lock contention, within the caller's
    /// original deadline. A lost acknowledgement must still go to recovery.
    pub(super) async fn query_optional(
        &self,
        sql: &str,
        params: &[(&(dyn ToSql + Sync), Type)],
    ) -> Result<Option<Row>, ()> {
        let first = self.client.query_typed_opt(sql, params).await;
        if first.as_ref().is_err_and(|error| {
            matches!(
                error.code(),
                Some(&SqlState::LOCK_NOT_AVAILABLE | &SqlState::T_R_DEADLOCK_DETECTED)
            )
        }) {
            return self
                .client
                .query_typed_opt(sql, params)
                .await
                .map_err(|_| ());
        }
        first.map_err(|_| ())
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        // A dead route may leave TCP open indefinitely after the command deadline.
        self.driver.abort();
    }
}

impl Connection {
    pub(super) fn discard(&self) {
        if let Ok(mut slot) = self.0.try_lock() {
            *slot = None;
        }
    }

    pub(super) async fn acquire(&self, store: &Database) -> Result<Arc<Session>, ()> {
        let mut slot = self.0.lock().await;
        if let Some(client) = slot.as_ref().filter(|c| !c.client.is_closed()) {
            return Ok(client.clone());
        }
        let (client, socket) = store
            .config
            .connect(store.tls.clone())
            .await
            .map_err(|_| ())?;
        let driver = tokio::spawn(async move {
            let _ = socket.await;
        });
        let session = Arc::new(Session { client, driver });
        // A misconfigured application/owner DSN must never run the worker.
        let allowed: bool = session
            .client
            .query_one(&store.check, &[])
            .await
            .and_then(|row| row.try_get(0))
            .map_err(|_| ())?;
        if !allowed {
            return Err(());
        }
        *slot = Some(session.clone());
        Ok(session)
    }
}

fn database(raw: &str) -> Result<Config, &'static str> {
    let mut config: Config = raw.parse().map_err(|_| "Invalid Router DSN")?;
    let [Host::Tcp(host)] = config.get_hosts() else {
        return Err("One Router database host required");
    };
    let local = host.parse::<IpAddr>().is_ok_and(|ip| ip.is_loopback());
    if !config.get_hostaddrs().is_empty()
        || config.get_options().is_some()
        || config.get_user().is_none()
        || config.get_dbname().is_none()
        || (!local && config.get_ssl_mode() != SslMode::Require)
    {
        return Err("Invalid Router connection policy");
    }
    config
        .options("-c statement_timeout=1500 -c lock_timeout=500 -c search_path=pg_catalog")
        .connect_timeout(LIMIT);
    Ok(config)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_literal_loopback_can_disable_tls() {
        assert!(database("postgresql://role@127.0.0.1/db?sslmode=disable").is_ok());
        assert!(database("postgresql://role@db.example/db?sslmode=require").is_ok());
        for raw in [
            "postgresql://role@db.example/db",
            "host=127.0.0.1 hostaddr=192.0.2.1 user=role dbname=db",
            "host=127.0.0.1,192.0.2.1 user=role dbname=db",
            "host=127.0.0.1 user=role dbname=db options='-c role=other'",
            "",
        ] {
            assert!(database(raw).is_err());
        }
    }

    #[test]
    fn claims_share_a_company_lane_until_its_last_inflight_request_leaves() {
        let lanes = ClaimLanes::default();
        let (a, first) = lanes.select("company:a").unwrap();
        let (same, last) = lanes.select("company:a").unwrap();
        assert!(std::ptr::eq(a, same));
        drop(first);
        let (b, _b) = lanes.select("company:b").unwrap();
        let (c, _c) = lanes.select("company:c").unwrap();
        let (overflow, _d) = lanes.select("company:d").unwrap();
        assert!(!std::ptr::eq(a, b) && !std::ptr::eq(b, c) && !std::ptr::eq(a, c));
        assert!([a, b, c].iter().all(|lane| !std::ptr::eq(*lane, overflow)));
        assert!(std::ptr::eq(overflow, lanes.select("company:e").unwrap().0));
        drop(last);
        assert!(std::ptr::eq(a, lanes.select("company:f").unwrap().0));
    }
}
