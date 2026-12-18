//! Хост волны в окне: карточка подтверждения в webview, ответ приходит командой `resolve_approval`.

use std::collections::HashMap;
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use linnex_core::permission::PermissionMode;
use linnex_core::wave::{Approval, ApprovalDecision, ApprovalRequest, WaveHost};
use tauri::{AppHandle, Emitter, Manager};
use tokio::sync::oneshot;

use crate::{lifecycle, AppState};

pub type ApprovalRegistry = Mutex<HashMap<String, oneshot::Sender<ApprovalDecision>>>;

pub const APPROVAL_REQUEST_EVENT: &str = "desktop://approval-request";
pub const APPROVAL_EXPIRED_EVENT: &str = "desktop://approval-expired";
pub const PERMISSION_MODE_EVENT: &str = "desktop://permission-mode";

/// Карточку без ответа закрывает отмена хода: агент узнаёт, что вызов не исполнен.
const APPROVAL_TIMEOUT: Duration = Duration::from_secs(300);

/// Отравленный мьютекс значит лишь панику другого потока — данные целы.
pub fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

pub struct GuiHost {
    app: AppHandle,
}

impl GuiHost {
    pub fn new(app: AppHandle) -> Self {
        Self { app }
    }
}

impl WaveHost for GuiHost {
    fn permission_mode(&self, revision: Option<&str>) -> PermissionMode {
        let state = self.app.state::<AppState>();
        let modes = lock(&state.permission_modes);
        revision
            .and_then(|key| modes.get(key))
            .copied()
            .unwrap_or(PermissionMode::Ask)
    }

    fn set_permission_mode(&self, revision: Option<&str>, mode: PermissionMode) {
        let Some(key) = revision else { return };
        lock(&self.app.state::<AppState>().permission_modes).insert(key.to_owned(), mode);
        if let Err(err) = self.app.emit(PERMISSION_MODE_EVENT, mode) {
            tracing::error!(%err, "permission mode event failed");
        }
    }

    fn dismiss_approval(&self, request: &ApprovalRequest) -> Result<(), String> {
        let id = &request.approval_id;
        lock(&self.app.state::<AppState>().approvals).remove(id);
        self.app
            .emit(APPROVAL_EXPIRED_EVENT, id)
            .map_err(|err| format!("approval expiry: {err}"))
    }

    async fn approve(&self, request: &ApprovalRequest) -> Result<Approval, String> {
        let (sender, receiver) = oneshot::channel();
        let state = self.app.state::<AppState>();
        let id = &request.approval_id;
        lock(&state.approvals).insert(id.clone(), sender);
        if let Err(err) = self.app.emit(APPROVAL_REQUEST_EVENT, request) {
            lock(&state.approvals).remove(id);
            return Err(format!("approval card: {err}"));
        }
        // Волна из браузера приходит при скрытом окне: карточку надо показать пользователю.
        lifecycle::show_main_window(&self.app);
        match tokio::time::timeout(APPROVAL_TIMEOUT, receiver).await {
            Ok(Ok(decision)) => Ok(Approval::Decided(decision)),
            Ok(Err(_)) => Err("approval card closed without a decision".into()),
            Err(_) => {
                self.dismiss_approval(request)?;
                Ok(Approval::Cancelled)
            }
        }
    }
}
