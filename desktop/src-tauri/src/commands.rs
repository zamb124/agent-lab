//! IPC окна: тонкие обёртки над linnex-core. Имена команд сверяет гейт
//! `scripts/gates/desktop/ipc_contract.py` с мостом `tauri-desktop-bridge.ts`.

use std::time::Duration;

use linnex_core::auth_store::{self, Credentials};
use linnex_core::contract::{ClientToolCallSpec, ClientToolResultItem};
use linnex_core::file_transfer::FileTransferClient;
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{FlowSummary, PlatformApi, PlatformConnection};
use linnex_core::wave::{self, ApprovalDecision};
use linnex_core::workspace::WorkspaceInfo;
use linnex_core::{brand, device, login, prefs};
use tauri::menu::{MenuBuilder, MenuItemBuilder};
use tauri::{AppHandle, State};
use tauri_plugin_dialog::DialogExt;

use crate::host::{lock, GuiHost};
use crate::{lifecycle, AppState};

const LOGIN_TIMEOUT: Duration = Duration::from_secs(300);

#[tauri::command]
pub async fn get_session() -> Result<Option<Credentials>, String> {
    auth_store::load().map_err(|err| err.to_string())
}

#[tauri::command]
pub async fn login(app: AppHandle) -> Result<Credentials, String> {
    let credentials = login::browser_login(&brand::platform_host(), LOGIN_TIMEOUT)
        .await
        .map_err(|err| err.to_string())?;
    lifecycle::show_main_window(&app);
    Ok(credentials)
}

#[tauri::command]
pub async fn logout() -> Result<(), String> {
    auth_store::clear().map_err(|err| err.to_string())
}

#[tauri::command]
pub fn get_device_name() -> String {
    device::device_name()
}

#[tauri::command]
pub async fn get_workspace() -> Result<Option<WorkspaceInfo>, String> {
    Ok(prefs::workspace()?.map(|(info, _)| info))
}

/// `None` — пользователь закрыл диалог без выбора.
#[tauri::command]
pub async fn pick_workspace_folder(app: AppHandle) -> Result<Option<WorkspaceInfo>, String> {
    let Some(picked) = app.dialog().file().blocking_pick_folder() else {
        return Ok(None);
    };
    let folder = picked.into_path().map_err(|err| err.to_string())?;
    prefs::set_workspace(&folder).map(Some)
}

#[tauri::command]
pub fn get_permission_mode(state: State<'_, AppState>) -> PermissionMode {
    let mode = *lock(&state.permission_mode);
    mode
}

#[tauri::command]
pub fn set_permission_mode(state: State<'_, AppState>, mode: PermissionMode) {
    *lock(&state.permission_mode) = mode;
}

/// Волна открытого чата: исполняется ядром, подтверждения — карточками окна.
#[tauri::command]
pub async fn execute_local_tools(
    app: AppHandle,
    flow_id: String,
    context_id: String,
    calls: Vec<ClientToolCallSpec>,
) -> Result<Vec<ClientToolResultItem>, String> {
    let session_id = format!("{flow_id}:{context_id}");
    let transfer = FileTransferClient::new(PlatformConnection::stored()?, flow_id, session_id)?;
    let workspace = prefs::workspace()?;
    let jail = workspace.as_ref().map(|(_, jail)| jail);
    Ok(wave::execute_wave(&GuiHost::new(app), jail, Some(&transfer), &calls).await)
}

#[tauri::command]
pub fn resolve_approval(
    state: State<'_, AppState>,
    tool_call_id: String,
    decision: ApprovalDecision,
) -> Result<(), String> {
    let sender = lock(&state.approvals)
        .remove(&tool_call_id)
        .ok_or_else(|| format!("approval {tool_call_id} is not pending"))?;
    sender
        .send(decision)
        .map_err(|_| format!("approval {tool_call_id} is no longer awaited"))
}

#[tauri::command]
pub async fn list_agents() -> Result<Vec<FlowSummary>, String> {
    PlatformApi::new(PlatformConnection::stored()?)?
        .list_flows()
        .await
}

/// Подписи меню трея приходят из бандла `desktop` окна: строки интерфейса живут в одном месте.
#[tauri::command]
pub fn set_tray_labels(app: AppHandle, open: String, quit: String) -> Result<(), String> {
    let open_item = MenuItemBuilder::with_id(lifecycle::TRAY_OPEN, open)
        .build(&app)
        .map_err(|err| err.to_string())?;
    let quit_item = MenuItemBuilder::with_id(lifecycle::TRAY_QUIT, quit)
        .build(&app)
        .map_err(|err| err.to_string())?;
    let menu = MenuBuilder::new(&app)
        .items(&[&open_item, &quit_item])
        .build()
        .map_err(|err| err.to_string())?;
    app.tray_by_id(lifecycle::TRAY_ID)
        .ok_or("tray is not created")?
        .set_menu(Some(menu))
        .map_err(|err| err.to_string())
}

#[tauri::command]
pub fn restart_app(app: AppHandle) {
    app.restart();
}
