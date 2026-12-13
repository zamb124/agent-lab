//! Один контекст локальной задачи для окна, фонового цикла и тестового драйвера.
//! Результаты для повторной доставки хранит зашифрованный журнал устройства.
use crate::contract::{ClientToolCallSpec, ClientToolResultItem};
use crate::file_transfer::FileTransferClient;
use crate::platform_client::PlatformConnection;
use crate::prefs::{Binding, WorkspaceScope};
use crate::recovery::{Journal, Receipt};
use crate::sha256_hex;
use crate::wave::{self, WaveHost};
use crate::{auth_store, paths, CoreError, CoreResult, WorkspaceJail};
use serde::Serialize;
use std::fs::{self, OpenOptions};
use std::io::{ErrorKind, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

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

pub struct Execution {
    scope: WorkspaceScope,
    binding: Option<Binding>,
    journal: Journal,
    origin: ApprovalOrigin,
    transfer: FileTransferClient,
    pub(crate) claim_lost: Arc<AtomicBool>,
}

impl Execution {
    pub fn open(
        connection: &PlatformConnection,
        project_id: Option<&str>,
        flow_id: &str,
        session_id: &str,
        task_id: &str,
    ) -> CoreResult<Self> {
        let credentials = auth_store::load()?.ok_or(CoreError::NotSignedIn)?;
        if PlatformConnection::from_credentials(&credentials) != *connection {
            return Err(CoreError::NotSignedIn);
        }
        let scope = WorkspaceScope::for_account(&credentials, project_id);
        let binding = scope.binding()?;
        let task_key = sha256_hex(&serde_json::to_vec(&(session_id, task_id))?);
        let journal = paths::config_dir()?
            .join("local-tasks")
            .join(&scope.profile)
            .join(&task_key);
        let identity = sha256_hex(&serde_json::to_vec(&(
            &scope.profile,
            project_id,
            flow_id,
            task_key,
            binding.as_ref().map(|item| &item.revision),
        ))?);
        let journal = Journal::open(journal, identity)?;
        let origin = ApprovalOrigin {
            server: connection.host.clone(),
            flow_id: flow_id.into(),
            project_id: scope.project_id.clone(),
            session_id: session_id.into(),
            task_id: task_id.into(),
            folder: binding
                .as_ref()
                .map(|b| b.folder.to_string_lossy().into_owned())
                .unwrap_or_default(),
        };
        let transfer = FileTransferClient::new(connection.clone(), flow_id, session_id)?;
        Ok(Self {
            scope,
            binding,
            journal,
            origin,
            transfer,
            claim_lost: Arc::default(),
        })
    }

    pub(crate) fn origin(&self) -> ApprovalOrigin {
        self.origin.clone()
    }

    pub(crate) fn revision(&self) -> Option<&str> {
        self.binding.as_ref().map(|b| b.revision.as_str())
    }

    pub(crate) fn verify_call(&self, call: &ClientToolCallSpec) -> CoreResult<()> {
        match call.workspace_revision.as_deref() {
            Some("on_device") => {} // A web task explicitly delegates folder choice to this device.
            Some(value) if value == self.revision().unwrap_or("unbound") => {}
            Some(_) => return Err(stale()),
            None => {
                return Err(std::io::Error::other(
                    "missing workspace binding; update the task worker and start a new task",
                )
                .into())
            }
        }
        self.verify()
    }

    pub(crate) fn verify(&self) -> CoreResult<()> {
        if self.claim_lost.load(Ordering::Acquire) {
            return Err(
                std::io::Error::other("local task is no longer assigned to this device").into(),
            );
        }
        if self.scope != WorkspaceScope::current(self.scope.project_id.as_deref())?
            || self.scope.binding()? != self.binding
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

    pub async fn run<H: WaveHost>(
        &self,
        host: &H,
        calls: &[ClientToolCallSpec],
    ) -> Vec<ClientToolResultItem> {
        let jail = self
            .binding
            .as_ref()
            .and_then(|b| WorkspaceJail::new(&b.folder).ok());
        wave::execute_wave(host, jail.as_ref(), Some(&self.transfer), calls, Some(self)).await
    }
}

fn stale() -> CoreError {
    std::io::Error::new(
        ErrorKind::InvalidInput,
        "workspace changed during task; confirm the folder and start a new task",
    )
    .into()
}
