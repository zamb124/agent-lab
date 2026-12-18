//! Один контекст локальной задачи для окна, фонового цикла и IDE.
//! Результаты для повторной доставки хранит зашифрованный журнал устройства.
use crate::cancellation::{CancelFlag, WorkspaceGrant, WorkspaceSource, CLAIM_TTL};
use crate::contract::{
    ClientToolCallSpec, ClientToolLeasePayload, ClientToolPendingRecord, ClientToolResultItem,
};
use crate::file_transfer::FileTransferClient;
use crate::platform_client::PlatformConnection;
use crate::prefs::{Binding, WorkspaceScope};
use crate::recovery::{Journal, Receipt};
use crate::routing::ClaimedWave;
use crate::sha256_hex;
use crate::wave::{self, WaveHost};
use crate::{auth_store, paths, CoreError, CoreResult, WorkspaceJail};
use serde::Serialize;
use std::collections::HashMap;
use std::fs::{self, OpenOptions};
use std::io::{ErrorKind, Write};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::Instant;

#[derive(Clone, Debug, PartialEq, Serialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct ApprovalOrigin {
    pub server: String,
    pub flow_id: String,
    pub project_id: Option<String>,
    pub session_id: String,
    pub task_id: String,
    pub folder: String,
}

/// IPC-команды могут прийти в обратном порядке. У каждой попытки своя аренда.
/// Ранний сигнал сохраняем на срок аренды, без путей, аргументов и данных задачи.
#[derive(Default)]
pub struct LocalWaves(Mutex<HashMap<String, WaveState>>);

enum WaveState {
    Running(CancelFlag),
    Stopped(Instant),
}

struct ActiveWave<'a> {
    waves: &'a LocalWaves,
    lease: &'a str,
}

impl LocalWaves {
    fn states(&self) -> MutexGuard<'_, HashMap<String, WaveState>> {
        let mut states = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        states.retain(
            |_, state| !matches!(state, WaveState::Stopped(at) if at.elapsed() >= CLAIM_TTL),
        );
        states
    }

    pub fn cancel(&self, lease: &str) {
        if lease.trim().is_empty() || lease.len() > 64 {
            return;
        }
        let mut states = self.states();
        if let Some(WaveState::Running(flag)) = states.get(lease) {
            flag.cancel();
        } else {
            states.insert(lease.into(), WaveState::Stopped(Instant::now()));
        }
    }

    fn register<'a>(&'a self, lease: &'a str, cancel: &CancelFlag) -> CoreResult<ActiveWave<'a>> {
        let mut states = self.states();
        if lease.trim().is_empty() || lease.len() > 64 || states.contains_key(lease) {
            return Err(std::io::Error::other("invalid, cancelled or reused local lease").into());
        }
        states.insert(lease.into(), WaveState::Running(cancel.clone()));
        Ok(ActiveWave { waves: self, lease })
    }
}

impl Drop for ActiveWave<'_> {
    fn drop(&mut self) {
        // Отброшенный future не должен оставить spawn_blocking без сигнала.
        let mut states = self.waves.states();
        if let Some(WaveState::Running(flag)) = states.get_mut(self.lease) {
            flag.cancel();
        }
        states.insert(self.lease.into(), WaveState::Stopped(Instant::now()));
    }
}

pub(crate) fn task_directory(
    profile: &str,
    session: &str,
    task: &str,
) -> CoreResult<(std::path::PathBuf, String)> {
    let key = sha256_hex(&serde_json::to_vec(&(session, task))?);
    let path = paths::config_dir()?
        .join("local-tasks")
        .join(profile)
        .join(&key);
    Ok((path, key))
}

pub struct Execution {
    grant: Arc<WorkspaceGrant>,
    journal: Journal,
    origin: ApprovalOrigin,
    transfer: FileTransferClient,
    pub(crate) cancel: CancelFlag,
}

impl Execution {
    pub fn open(
        connection: &PlatformConnection,
        project_id: Option<&str>,
        flow_id: &str,
        session_id: &str,
        task_id: &str,
    ) -> CoreResult<Self> {
        let session = auth_store::session_generation();
        let credentials = auth_store::load()?.ok_or(CoreError::NotSignedIn)?;
        if PlatformConnection::from_credentials(&credentials) != *connection {
            return Err(CoreError::NotSignedIn);
        }
        let scope = WorkspaceScope::for_account(&credentials, project_id);
        let binding = scope.binding()?;
        Self::from_grant(
            connection,
            flow_id,
            session_id,
            task_id,
            WorkspaceGrant {
                scope,
                source: WorkspaceSource::Desktop(binding),
                session,
            },
            &CancelFlag::default(),
        )
    }

    /// У ACP свой каталог и возможен вход по ключу API. Владельца и проект
    /// берём из ответа платформы, не из настроек открытого окна Desktop.
    pub fn open_ide(
        connection: &PlatformConnection,
        record: &ClientToolPendingRecord,
        lease: &ClaimedWave,
        jail: &WorkspaceJail,
        cancel: &CancelFlag,
    ) -> CoreResult<Self> {
        if record.task_id != lease.payload().task_id
            || record.device_name.as_deref() != Some(lease.payload().device_name.as_str())
            || record.company_id.trim().is_empty()
            || record.user_id.trim().is_empty()
        {
            return Err(stale());
        }
        let scope = WorkspaceScope::for_identity(
            &connection.host,
            &record.company_id,
            &record.user_id,
            lease.project_id.as_deref(),
        );
        let binding = Binding::new(jail, format!("ide:{}", jail.identity), None);
        Self::from_grant(
            connection,
            &record.flow_id,
            &record.session_id,
            &record.task_id,
            WorkspaceGrant {
                scope,
                source: WorkspaceSource::Ide(binding),
                session: auth_store::session_generation(),
            },
            cancel,
        )
    }

    fn from_grant(
        connection: &PlatformConnection,
        flow_id: &str,
        session_id: &str,
        task_id: &str,
        grant: WorkspaceGrant,
        cancel: &CancelFlag,
    ) -> CoreResult<Self> {
        let scope = &grant.scope;
        let binding = grant.binding();
        let (journal, task_key) = task_directory(&scope.profile, session_id, task_id)?;
        let identity = sha256_hex(&serde_json::to_vec(&(
            &scope.profile,
            &scope.project_id,
            flow_id,
            task_key,
            binding.map(|item| &item.revision),
        ))?);
        let journal = Journal::open(journal, identity)?;
        let origin = ApprovalOrigin {
            server: connection.host.clone(),
            flow_id: flow_id.into(),
            project_id: scope.project_id.clone(),
            session_id: session_id.into(),
            task_id: task_id.into(),
            folder: binding
                .map(|b| b.folder.to_string_lossy().into_owned())
                .unwrap_or_default(),
        };
        let transfer = FileTransferClient::new(connection.clone(), flow_id, session_id)?;
        let grant = Arc::new(grant);
        Ok(Self {
            cancel: cancel.with_workspace(grant.clone()),
            grant,
            journal,
            origin,
            transfer,
        })
    }

    pub(crate) fn origin(&self) -> ApprovalOrigin {
        self.origin.clone()
    }

    pub(crate) fn revision(&self) -> Option<&str> {
        self.grant.binding().map(|b| b.revision.as_str())
    }

    pub(crate) fn verify_call(&self, call: &ClientToolCallSpec) -> CoreResult<()> {
        match (&self.grant.source, call.workspace_revision.as_deref()) {
            (WorkspaceSource::Ide(_), None) => {}
            (WorkspaceSource::Desktop(_), Some("on_device")) => {}
            (WorkspaceSource::Desktop(_), Some(value))
                if value == self.revision().unwrap_or("unbound") => {}
            (_, Some(_)) => return Err(stale()),
            (WorkspaceSource::Desktop(_), None) => {
                return Err(std::io::Error::other(
                    "missing workspace binding; update the task worker and start a new task",
                )
                .into())
            }
        }
        self.verify()
    }

    pub(crate) fn verify(&self) -> CoreResult<()> {
        if self.cancel.is_cancelled() {
            return Err(
                std::io::Error::other("local task is no longer assigned to this device").into(),
            );
        }
        if matches!(self.grant.source, WorkspaceSource::Desktop(_))
            && self.grant.scope != WorkspaceScope::current(self.grant.scope.project_id.as_deref())?
        {
            return Err(stale());
        }
        fs::create_dir_all(&self.journal.dir)?;
        let file = self.journal.dir.join("binding");
        let expected = self.revision().unwrap_or_default().as_bytes();
        match OpenOptions::new().write(true).create_new(true).open(&file) {
            Ok(mut out) => {
                out.write_all(expected)?;
                out.sync_all()?;
            }
            Err(e) if e.kind() == ErrorKind::AlreadyExists => {
                if fs::read(file)? != expected {
                    return Err(stale());
                }
            }
            Err(e) => return Err(e.into()),
        }
        Ok(())
    }

    pub(crate) fn receipt(&self, call: &ClientToolCallSpec) -> CoreResult<Receipt<'_>> {
        self.verify_call(call)?;
        self.journal.receipt(call)
    }

    pub async fn run_claimed<H: WaveHost>(
        self,
        host: &H,
        calls: &[ClientToolCallSpec],
        waves: &LocalWaves,
        lease: &str,
        device: &str,
    ) -> CoreResult<Vec<ClientToolResultItem>> {
        let _active = waves.register(lease, &self.cancel)?;
        let api = self.transfer.platform_api();
        let payload = ClientToolLeasePayload {
            lease_id: lease.into(),
            device_name: device.into(),
            task_id: self.origin.task_id.clone(),
        };
        let claim =
            ClaimedWave::resume(api, payload, self.origin.project_id.clone(), &self.cancel).await?;
        self.run_with_lease(&claim, host, calls)
            .await
            .ok_or_else(|| std::io::Error::other("local task lease lost").into())
    }

    /// Окно, фоновый процесс и IDE продлевают аренду тем же подключением,
    /// которое обслуживает файлы, и останавливают работу одним сигналом.
    pub async fn run_with_lease<H: WaveHost>(
        &self,
        claim: &ClaimedWave,
        host: &H,
        calls: &[ClientToolCallSpec],
    ) -> Option<Vec<ClientToolResultItem>> {
        if claim.payload().task_id != self.origin.task_id
            || claim.project_id != self.origin.project_id
        {
            return None;
        }
        claim
            .run(
                self.transfer.platform_api(),
                &self.cancel,
                self.run(host, calls),
            )
            .await
    }

    /// Opening history can only deliver an authenticated complete batch. Never
    /// reserve a new call, ask for approval or dispatch an action from here.
    pub async fn recover_ide(
        &self,
        claim: &ClaimedWave,
        calls: &[ClientToolCallSpec],
    ) -> CoreResult<Vec<ClientToolResultItem>> {
        if !matches!(self.grant.source, WorkspaceSource::Ide(_))
            || calls.is_empty()
            || claim.payload().task_id != self.origin.task_id
            || claim.project_id != self.origin.project_id
        {
            return Err(stale());
        }
        let recover = async {
            if fs::read(self.journal.dir.join("binding"))?
                != self.revision().unwrap_or_default().as_bytes()
            {
                return Err(stale());
            }
            let mut results = Vec::with_capacity(calls.len());
            for call in calls {
                let result = self
                    .receipt(call)?
                    .recover()?
                    .ok_or_else(|| std::io::Error::other("incomplete local wave"))?;
                results.push(result);
            }
            self.verify()?;
            Ok(results)
        };
        claim
            .run(self.transfer.platform_api(), &self.cancel, recover)
            .await
            .ok_or_else(stale)?
    }

    pub async fn run<H: WaveHost>(
        &self,
        host: &H,
        calls: &[ClientToolCallSpec],
    ) -> Vec<ClientToolResultItem> {
        let jail = self
            .grant
            .binding()
            .and_then(|b| WorkspaceJail::new(&b.folder).ok());
        wave::execute_wave(
            host,
            jail.as_ref(),
            Some(&self.transfer),
            calls,
            Some(self),
            &self.cancel,
        )
        .await
    }
}

fn stale() -> CoreError {
    std::io::Error::new(
        ErrorKind::InvalidInput,
        "workspace changed during task; confirm the folder and start a new task",
    )
    .into()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn logout_cancels_the_old_task_even_if_the_same_user_returns() {
        let _env = crate::test_env::guard();
        let credentials = crate::test_env::login();
        let connection = PlatformConnection::from_credentials(&credentials);
        let dir = tempfile::tempdir().unwrap();
        WorkspaceScope::current(None)
            .unwrap()
            .select(dir.path())
            .unwrap();
        let open = || Execution::open(&connection, None, "flow", "flow:chat", "task").unwrap();
        let active = open();
        assert!(!active.cancel.is_cancelled());
        auth_store::clear().unwrap();
        crate::test_env::login();
        assert!(active.cancel.is_cancelled());
        assert!(!open().cancel.is_cancelled());
    }

    #[test]
    fn early_cancel_rejects_late_ipc_without_affecting_another_lease() {
        let waves = LocalWaves::default();
        let flag = CancelFlag::default();
        waves.cancel("previous");
        assert!(waves.register("previous", &flag).is_err());
        let _current = waves.register("current", &flag).unwrap();
        waves.cancel("previous");
        assert!(!flag.is_cancelled());
        waves.cancel("current");
        assert!(flag.is_cancelled());
    }

    #[test]
    fn duplicate_execution_cannot_replace_a_live_cancel_flag() {
        let waves = LocalWaves::default();
        let first = CancelFlag::default();
        let other = CancelFlag::default();
        let active = waves.register("lease", &first).unwrap();
        assert!(waves.register("lease", &other).is_err());
        assert!(!first.is_cancelled());
        drop(active);
        assert!(first.is_cancelled());
        assert!(!other.is_cancelled());
        assert!(waves.register("lease", &other).is_err());
    }
}
