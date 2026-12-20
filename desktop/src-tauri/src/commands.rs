//! IPC окна: тонкие обёртки над linnex-core. Имена команд сверяет гейт
//! `scripts/gates/desktop/ipc_contract.py` с мостом `tauri-desktop-bridge.ts`.

use linnex_core::auth_store::{self, Credentials};
use linnex_core::contract::{ClientToolCallSpec, ClientToolResultItem};
use linnex_core::execution::Execution;
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{FlowSummary, PlatformApi, PlatformConnection};
use linnex_core::repository::{RepositoryAction, RepositoryReview};
use linnex_core::wave::{ApprovalDecision, WaveHost};
use linnex_core::workspace::WorkspaceInfo;
use linnex_core::{device, prefs};
use tauri::menu::{MenuBuilder, MenuItemBuilder};
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

use crate::host::{lock, GuiHost};
use crate::{lifecycle, AppState};

use linnex_core::error::CoreError;
use linnex_core::mcp_install::{self, McpClient, McpNext};
use serde::Serialize;

/// IPC-ошибка окна: типизированный конверт в JS-сторону. `kind` — машинная
/// классификация (`unauthorized` переводит окно в повторный вход), `message` —
/// человекочитаемая диагностика. Та же форма, что у конверта stdio-драйвера e2e:
/// поверхность не различает production и harness.
#[derive(Debug, Serialize)]
pub struct IpcError {
    kind: &'static str,
    message: String,
}

impl IpcError {
    fn internal(message: impl Into<String>) -> Self {
        Self {
            kind: "internal",
            message: message.into(),
        }
    }

    /// Ошибка состояния домена окна (approval не pending и т.п.) — не сбой ядра.
    fn domain(message: impl Into<String>) -> Self {
        Self {
            kind: "domain",
            message: message.into(),
        }
    }
}

impl From<CoreError> for IpcError {
    fn from(err: CoreError) -> Self {
        Self {
            kind: err.kind(),
            message: err.to_string(),
        }
    }
}

impl From<linnex_core::prefs::PrefsError> for IpcError {
    fn from(err: linnex_core::prefs::PrefsError) -> Self {
        CoreError::from(err).into()
    }
}

impl From<linnex_core::auth_store::AuthStoreError> for IpcError {
    fn from(err: linnex_core::auth_store::AuthStoreError) -> Self {
        CoreError::from(err).into()
    }
}

impl From<linnex_core::login::LoginError> for IpcError {
    fn from(err: linnex_core::login::LoginError) -> Self {
        CoreError::from(err).into()
    }
}

#[tauri::command]
pub async fn get_session() -> Result<Option<Credentials>, IpcError> {
    Ok(auth_store::load()?)
}

#[tauri::command]
pub async fn login(app: AppHandle) -> Result<Credentials, IpcError> {
    let result = crate::sign_in::run(&app).await;
    lifecycle::show_main_window(&app);
    result?.ok_or_else(|| IpcError {
        kind: "login_cancelled",
        message: "Sign-in cancelled".into(),
    })
}

#[tauri::command]
pub fn logout(state: State<'_, AppState>) -> Result<(), IpcError> {
    auth_store::clear()?;
    lock(&state.approvals).clear();
    lock(&state.permission_modes).clear();
    Ok(())
}

#[tauri::command]
pub fn get_device_name() -> String {
    device::device_name()
}

#[tauri::command]
pub async fn get_workspace(project_id: Option<String>) -> Result<Option<WorkspaceInfo>, IpcError> {
    Ok(prefs::WorkspaceScope::current(project_id.as_deref())?.info()?)
}

/// `None` — пользователь закрыл диалог без выбора.
#[tauri::command]
pub async fn pick_workspace_folder(
    app: AppHandle,
    project_id: Option<String>,
) -> Result<Option<WorkspaceInfo>, IpcError> {
    let scope = prefs::WorkspaceScope::current(project_id.as_deref())?;
    let Some(picked) = app.dialog().file().blocking_pick_folder() else {
        return Ok(None);
    };
    let folder = picked
        .into_path()
        .map_err(|err| IpcError::internal(err.to_string()))?;
    Ok(Some(scope.select(&folder)?))
}

#[tauri::command]
pub async fn revoke_workspace(
    app: AppHandle,
    project_id: Option<String>,
    revision: String,
) -> Result<(), IpcError> {
    prefs::WorkspaceScope::current(project_id.as_deref())?.revoke(&revision)?;
    lock(&app.state::<AppState>().permission_modes).remove(&revision);
    Ok(())
}

#[tauri::command]
pub async fn workspace_repository(
    project_id: Option<String>,
    revision: String,
    action: RepositoryAction,
) -> Result<RepositoryReview, IpcError> {
    Ok(prefs::WorkspaceScope::current(project_id.as_deref())?
        .repository(&revision, action)
        .await?)
}

#[tauri::command]
pub fn get_permission_mode(
    app: AppHandle,
    project_id: Option<String>,
) -> Result<PermissionMode, IpcError> {
    let binding = prefs::WorkspaceScope::current(project_id.as_deref())?.binding()?;
    Ok(GuiHost::new(app).permission_mode(binding.as_ref().map(|b| b.revision.as_str())))
}

#[tauri::command]
pub fn set_permission_mode(
    app: AppHandle,
    project_id: Option<String>,
    mode: PermissionMode,
) -> Result<(), IpcError> {
    let binding = prefs::WorkspaceScope::current(project_id.as_deref())?.binding()?;
    GuiHost::new(app).set_permission_mode(binding.as_ref().map(|b| b.revision.as_str()), mode);
    Ok(())
}

/// Волна открытого чата: исполняется ядром, подтверждения — карточками окна.
#[tauri::command]
pub async fn execute_local_tools(
    app: AppHandle,
    lease_id: String,
    flow_id: String,
    context_id: String,
    task_id: String,
    project_id: Option<String>,
    calls: Vec<ClientToolCallSpec>,
) -> Result<Vec<ClientToolResultItem>, IpcError> {
    let state = app.state::<AppState>();
    let session_id = format!("{flow_id}:{context_id}");
    let task = Execution::open(
        &PlatformConnection::stored()?,
        project_id.as_deref(),
        &flow_id,
        &session_id,
        &task_id,
    )?;
    Ok(task
        .run_claimed(
            &GuiHost::new(app.clone()),
            &calls,
            &state.local_waves,
            &lease_id,
            &device::device_name(),
        )
        .await?)
}

#[tauri::command]
pub fn cancel_local_tools(state: State<'_, AppState>, lease_id: String) {
    state.local_waves.cancel(&lease_id);
}

#[tauri::command]
pub fn resolve_approval(
    state: State<'_, AppState>,
    approval_id: String,
    decision: ApprovalDecision,
) -> Result<(), IpcError> {
    let sender = lock(&state.approvals)
        .remove(&approval_id)
        .ok_or_else(|| IpcError::domain(format!("approval {approval_id} is not pending")))?;
    sender
        .send(decision)
        .map_err(|_| IpcError::domain(format!("approval {approval_id} is no longer awaited")))
}

#[tauri::command]
pub async fn mcp_clients() -> Vec<McpClient> {
    mcp_install::available()
}

#[tauri::command]
pub async fn manage_mcp() -> Result<(), IpcError> {
    Ok(mcp_install::manage(&PlatformConnection::stored()?)?)
}

#[tauri::command]
pub async fn connect_mcp(client: McpClient) -> Result<McpNext, IpcError> {
    Ok(mcp_install::install(client, &PlatformConnection::stored()?).await?)
}

#[tauri::command]
pub async fn list_agents() -> Result<Vec<FlowSummary>, IpcError> {
    Ok(PlatformApi::new(PlatformConnection::stored()?)?
        .list_flows()
        .await?)
}

/// Подписи меню трея приходят из бандла `desktop` окна: строки интерфейса живут в одном месте.
#[tauri::command]
pub fn set_tray_labels(app: AppHandle, open: String, quit: String) -> Result<(), IpcError> {
    let open_item = MenuItemBuilder::with_id(lifecycle::TRAY_OPEN, open)
        .build(&app)
        .map_err(|err| IpcError::internal(err.to_string()))?;
    let quit_item = MenuItemBuilder::with_id(lifecycle::TRAY_QUIT, quit)
        .build(&app)
        .map_err(|err| IpcError::internal(err.to_string()))?;
    let menu = MenuBuilder::new(&app)
        .items(&[&open_item, &quit_item])
        .build()
        .map_err(|err| IpcError::internal(err.to_string()))?;
    app.tray_by_id(lifecycle::TRAY_ID)
        .ok_or_else(|| IpcError::internal("tray is not created"))?
        .set_menu(Some(menu))
        .map_err(|err| IpcError::internal(err.to_string()))
}

#[tauri::command]
pub fn restart_app(app: AppHandle) {
    app.restart();
}
