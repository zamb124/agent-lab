//! Linnex Desktop: tray-агент платформы.
//!
//! Rust-ядро исполняет локальные инструменты нативно (без Python/Git/bash зависимостей),
//! держит ключи в keychain ОС, управляет tray/окнами и deep-link авторизацией.

use std::path::PathBuf;
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, State};

use linnex_core::auth_store::{self, AuthProfile};
use linnex_core::dispatch::{
    self, arg_bool, arg_str, ApprovalRequestWire, LocalToolCallWire, LocalToolResultWire,
    CLIENT_TOOL_USER_REJECTED_CONTENT,
};
use linnex_core::file_transfer;
use linnex_core::permission::{
    await_approval_decision, settle_approval_decision, tool_requires_confirmation, PermissionMode,
};
use linnex_core::workspace::{workspace_info, WorkspaceInfo};
use linnex_core::WorkspaceJail;

// ---------- Состояние приложения ----------

pub struct DesktopState {
    pub workspace: Mutex<Option<PathBuf>>,
    pub permission_mode: Mutex<PermissionMode>,
    pub login: Mutex<Option<PendingLogin>>,
    pub session: Mutex<Option<ActiveSession>>,
    /// Ожидающие решения пользователя подтверждения: tool_call_id → канал решения.
    pub approvals: Mutex<std::collections::HashMap<String, tokio::sync::oneshot::Sender<bool>>>,
}

/// Активная сессия компаньона: ключ hum_, база files API и контекст агента для upload/download.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ActiveSession {
    pub api_key: String,
    pub files_api_base: String,
    pub flow_id: String,
    pub session_id: String,
}

#[derive(Debug)]
pub struct PendingLogin {
    pub verifier: String,
    pub state: String,
}

impl Default for DesktopState {
    fn default() -> Self {
        Self {
            workspace: Mutex::new(None),
            permission_mode: Mutex::new(PermissionMode::Ask),
            login: Mutex::new(None),
            session: Mutex::new(None),
            approvals: Mutex::new(std::collections::HashMap::new()),
        }
    }
}

// ---------- IPC команды: подключение ----------

#[tauri::command]
async fn get_auth_profile() -> Result<Option<AuthProfile>, String> {
    auth_store::load_profile().map_err(|e| e.to_string())
}

#[tauri::command]
async fn save_auth_profile(profile: serde_json::Value) -> Result<(), String> {
    let api_key = profile
        .get("api_key")
        .and_then(|v| v.as_str())
        .ok_or("missing api_key")?
        .to_string();
    let auth = AuthProfile {
        host: arg_str(&profile, "host")?,
        company_id: arg_str(&profile, "company_id")?,
        company_name: arg_str(&profile, "company_name")?,
        company_subdomain: arg_str(&profile, "company_subdomain")?,
        user_id: arg_str(&profile, "user_id")?,
        user_name: arg_str(&profile, "user_name")?,
    };
    auth_store::save_credentials(&auth, &api_key).map_err(|e| e.to_string())
}

#[tauri::command]
async fn clear_auth_profile() -> Result<(), String> {
    auth_store::clear_credentials().map_err(|e| e.to_string())
}

#[tauri::command]
async fn get_api_key() -> Result<Option<String>, String> {
    auth_store::load_api_key().map_err(|e| e.to_string())
}

#[tauri::command]
async fn begin_login(
    approve_url: String,
    app: AppHandle,
    state: State<'_, DesktopState>,
) -> Result<(), String> {
    let (verifier, challenge) = auth_store::generate_pkce_pair();
    let handoff_state = auth_store::generate_handoff_state();
    let url = format!(
        "{}?challenge={}&state={}",
        approve_url,
        urlencoding::encode(&challenge),
        urlencoding::encode(&handoff_state)
    );
    {
        let mut guard = state.login.lock().map_err(|_| "login lock poisoned")?;
        *guard = Some(PendingLogin {
            verifier,
            state: handoff_state,
        });
    }
    webbrowser::open(&url).map_err(|e| format!("failed to open browser: {e}"))?;
    let _ = app.emit(
        "desktop://event",
        serde_json::json!({"kind": "login_started"}),
    );
    Ok(())
}

#[tauri::command]
async fn exchange_auth_code(
    handoff_code: String,
    state: State<'_, DesktopState>,
) -> Result<serde_json::Value, String> {
    let verifier = {
        let guard = state.login.lock().map_err(|_| "login lock poisoned")?;
        guard
            .as_ref()
            .map(|l| l.verifier.clone())
            .ok_or("no pending login")?
    };
    let profile = auth_store::load_profile()
        .map_err(|e| e.to_string())?
        .ok_or("no saved profile with host")?;
    let client = reqwest::Client::new();
    let response = client
        .post(format!(
            "{}/api/desktop-auth/exchange",
            profile.host.trim_end_matches('/')
        ))
        .json(&serde_json::json!({
            "handoff_code": handoff_code,
            "code_verifier": verifier,
        }))
        .send()
        .await
        .map_err(|e| format!("exchange request failed: {e}"))?;
    if !response.status().is_success() {
        let status = response.status();
        let body = response.text().await.unwrap_or_default();
        return Err(format!("exchange failed: HTTP {status}: {body}"));
    }
    let payload: serde_json::Value = response
        .json()
        .await
        .map_err(|e| format!("bad exchange payload: {e}"))?;
    let auth = AuthProfile {
        host: arg_str(&payload, "host")?,
        company_id: arg_str(&payload, "company_id")?,
        company_name: arg_str(&payload, "company_name")?,
        company_subdomain: arg_str(&payload, "company_subdomain")?,
        user_id: arg_str(&payload, "user_id").unwrap_or_default(),
        user_name: arg_str(&payload, "user_name")?,
    };
    let api_key = arg_str(&payload, "api_key")?;
    auth_store::save_credentials(&auth, &api_key).map_err(|e| e.to_string())?;
    {
        let mut guard = state.login.lock().map_err(|_| "login lock poisoned")?;
        *guard = None;
    }
    Ok(serde_json::json!({
        "host": auth.host,
        "company_id": auth.company_id,
        "company_name": auth.company_name,
        "company_subdomain": auth.company_subdomain,
        "user_id": auth.user_id,
        "user_name": auth.user_name,
    }))
}

// ---------- IPC команды: окна и рабочая папка ----------

#[tauri::command]
async fn set_window_mode(mode: String, app: AppHandle) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("no main window")?;
    match mode.as_str() {
        "compact" => {
            window
                .set_size(tauri::LogicalSize::new(420.0, 680.0))
                .map_err(|e| e.to_string())?;
            window.set_always_on_top(true).map_err(|e| e.to_string())?;
        }
        "expanded" => {
            window
                .set_size(tauri::LogicalSize::new(980.0, 760.0))
                .map_err(|e| e.to_string())?;
            window.set_always_on_top(false).map_err(|e| e.to_string())?;
        }
        other => return Err(format!("unknown window mode: {other}")),
    }
    Ok(())
}

#[tauri::command]
async fn hide_to_tray(app: AppHandle) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("no main window")?;
    window.hide().map_err(|e| e.to_string())
}

#[tauri::command]
async fn open_platform(path: String, state: State<'_, DesktopState>) -> Result<(), String> {
    let _ = state;
    let profile = auth_store::load_profile()
        .map_err(|e| e.to_string())?
        .ok_or("not logged in")?;
    let url = format!("{}{}", profile.host.trim_end_matches('/'), path);
    webbrowser::open(&url).map_err(|e| format!("failed to open browser: {e}"))
}

#[tauri::command]
async fn get_workspace(state: State<'_, DesktopState>) -> Result<Option<WorkspaceInfo>, String> {
    let guard = state
        .workspace
        .lock()
        .map_err(|_| "workspace lock poisoned")?;
    Ok(guard.as_ref().map(|p| workspace_info(p)))
}

#[tauri::command]
async fn set_workspace_path(
    path: String,
    state: State<'_, DesktopState>,
) -> Result<WorkspaceInfo, String> {
    let p = PathBuf::from(&path);
    if !p.is_dir() {
        return Err(format!("not a directory: {path}"));
    }
    let info = workspace_info(&p);
    let mut guard = state
        .workspace
        .lock()
        .map_err(|_| "workspace lock poisoned")?;
    *guard = Some(p);
    Ok(info)
}

#[tauri::command]
async fn set_permission_mode(mode: String, state: State<'_, DesktopState>) -> Result<(), String> {
    let parsed = match mode.as_str() {
        "ask" => PermissionMode::Ask,
        "auto_edit" => PermissionMode::AutoEdit,
        "allow_all" => PermissionMode::AllowAll,
        other => return Err(format!("unknown permission mode: {other}")),
    };
    let mut guard = state
        .permission_mode
        .lock()
        .map_err(|_| "mode lock poisoned")?;
    *guard = parsed;
    Ok(())
}

#[tauri::command]
async fn get_permission_mode(state: State<'_, DesktopState>) -> Result<String, String> {
    let guard = state
        .permission_mode
        .lock()
        .map_err(|_| "mode lock poisoned")?;
    Ok(match *guard {
        PermissionMode::Ask => "ask".to_string(),
        PermissionMode::AutoEdit => "auto_edit".to_string(),
        PermissionMode::AllowAll => "allow_all".to_string(),
    })
}

// ---------- IPC: батч исполнения локальных инструментов ----------

#[tauri::command]
async fn execute_local_tools(
    calls: Vec<LocalToolCallWire>,
    app: AppHandle,
    state: State<'_, DesktopState>,
) -> Result<Vec<LocalToolResultWire>, String> {
    let (root, mode) = {
        let guard = state
            .workspace
            .lock()
            .map_err(|_| "workspace lock poisoned")?;
        let mode = *state
            .permission_mode
            .lock()
            .map_err(|_| "mode lock poisoned")?;
        (guard.clone(), mode)
    };
    let root = root.ok_or("workspace folder is not selected")?;
    let jail = WorkspaceJail::new(&root).map_err(|e| e.to_string())?;

    let mut results = Vec::new();
    for call in calls {
        // Пишущие инструменты идут через карточку подтверждения в UI: IPC ждёт решения
        // пользователя (oneshot), затем исполняет с подтверждением или закрывает отменой —
        // серверная волна всегда получает финальный парный результат.
        if tool_requires_confirmation(&call.name, mode)
            && !arg_bool(&call.arguments, "user_confirmed")
        {
            let diff = dispatch::preview_diff(&jail, &call.name, &call.arguments);
            let request = ApprovalRequestWire {
                tool_call_id: call.tool_call_id.clone(),
                name: call.name.clone(),
                arguments: call.arguments.clone(),
                diff,
                command: call
                    .arguments
                    .get("command")
                    .and_then(|v| v.as_str())
                    .map(String::from),
            };
            let _ = app.emit(
                "desktop://approval-request",
                serde_json::to_value(&request).unwrap_or_default(),
            );
            // Ждём решение максимум 5 минут; таймаут — отказ.
            let approved = await_approval_decision(
                &state.approvals,
                &call.tool_call_id,
                std::time::Duration::from_secs(300),
            )
            .await?;
            if !approved {
                results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id,
                    content: CLIENT_TOOL_USER_REJECTED_CONTENT.into(),
                    is_error: false,
                    files: vec![],
                });
                continue;
            }
            // Решение «разрешить»: исполняем с подтверждением (и sensitive в рамках этого решения).
            let mut confirmed_args = call.arguments.clone();
            if let Some(obj) = confirmed_args.as_object_mut() {
                obj.insert("user_confirmed".into(), serde_json::Value::Bool(true));
                obj.insert(
                    "user_confirmed_sensitive".into(),
                    serde_json::Value::Bool(true),
                );
            }
            match dispatch::execute_one(&jail, &call.name, &confirmed_args) {
                Ok(content) => results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id,
                    content,
                    is_error: false,
                    files: vec![],
                }),
                Err(message) => results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id,
                    content: message,
                    is_error: true,
                    files: vec![],
                }),
            }
            continue;
        }
        if call.name == "local_upload_file" || call.name == "local_download_file" {
            let outcome = execute_transfer(&state, &jail, &call.name, &call.arguments).await;
            match outcome {
                Ok((content, files)) => results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id,
                    content,
                    is_error: false,
                    files,
                }),
                Err(message) => results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id,
                    content: message,
                    is_error: true,
                    files: vec![],
                }),
            }
            continue;
        }
        match dispatch::execute_one(&jail, &call.name, &call.arguments) {
            Ok(content) => results.push(LocalToolResultWire {
                tool_call_id: call.tool_call_id,
                content,
                is_error: false,
                files: vec![],
            }),
            Err(message) => results.push(LocalToolResultWire {
                tool_call_id: call.tool_call_id,
                content: message,
                is_error: true,
                files: vec![],
            }),
        }
    }
    Ok(results)
}

/// Upload/download через платформенный FilesService. Возвращает (content, files).
async fn execute_transfer(
    state: &State<'_, DesktopState>,
    jail: &WorkspaceJail,
    name: &str,
    args: &serde_json::Value,
) -> Result<(String, Vec<serde_json::Value>), String> {
    let session = {
        let guard = state.session.lock().map_err(|_| "session lock poisoned")?;
        guard.clone()
    };
    let session = session.ok_or("desktop session is not active: login and pick an agent first")?;
    let client = file_transfer::FileTransferClient {
        files_api_base: session.files_api_base,
        api_key: session.api_key,
        flow_id: session.flow_id,
        session_id: session.session_id,
        http: reqwest::Client::new(),
    };
    match name {
        "local_upload_file" => {
            let path = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("path required")?;
            let file_ref = client
                .upload_file(jail, path)
                .await
                .map_err(|e| e.to_string())?;
            let content = format!(
                "uploaded {} -> {} ({} bytes)",
                path, file_ref.file_id, file_ref.file_size
            );
            let wire = serde_json::to_value(&file_ref).map_err(|e| e.to_string())?;
            Ok((content, vec![wire]))
        }
        "local_download_file" => {
            let input = args
                .get("file_id")
                .or_else(|| args.get("url"))
                .and_then(|v| v.as_str())
                .ok_or("file_id or url required")?;
            let target = args
                .get("target_path")
                .and_then(|v| v.as_str())
                .ok_or("target_path required")?;
            let file_id = file_transfer::file_id_from_url_or_id(input);
            let rel = client
                .download_file(jail, file_id, target)
                .await
                .map_err(|e| e.to_string())?;
            Ok((format!("downloaded {file_id} -> {rel}"), vec![]))
        }
        other => Err(format!("unknown transfer tool: {other}")),
    }
}

/// UI передаёт контекст активной сессии после логина и выбора агента.
#[tauri::command]
async fn set_active_session(
    session: Option<ActiveSession>,
    state: State<'_, DesktopState>,
) -> Result<(), String> {
    let mut guard = state.session.lock().map_err(|_| "session lock poisoned")?;
    *guard = session;
    Ok(())
}

#[tauri::command]
async fn resolve_approval(
    tool_call_id: String,
    decision: String,
    app: AppHandle,
    state: State<'_, DesktopState>,
) -> Result<(), String> {
    let approved = decision == "approve" || decision == "approve_always";
    if decision == "approve_always" {
        let mut guard = state
            .permission_mode
            .lock()
            .map_err(|_| "mode lock poisoned")?;
        *guard = PermissionMode::AllowAll;
    }
    let _ = settle_approval_decision(&state.approvals, &tool_call_id, approved)?;
    let _ = app.emit(
        "desktop://event",
        serde_json::json!({"kind": "approval_resolved", "tool_call_id": tool_call_id, "decision": decision}),
    );
    Ok(())
}

// ---------- Запуск приложения ----------

pub fn run() {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .init();

    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(DesktopState::default())
        .setup(|app| {
            setup_tray(app)?;
            setup_deep_link(app)?;
            setup_cli_install(app)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_auth_profile,
            save_auth_profile,
            clear_auth_profile,
            get_api_key,
            begin_login,
            exchange_auth_code,
            set_window_mode,
            hide_to_tray,
            open_platform,
            get_workspace,
            set_workspace_path,
            set_permission_mode,
            get_permission_mode,
            execute_local_tools,
            set_active_session,
            resolve_approval,
        ])
        .run(tauri::generate_context!())
        .expect("error while running Linnex Desktop");
}

/// Единая установка продукта: .app несёт CLI `linnex-agent` ресурсом бандла.
/// При старте он исполняет `linnex-agent install` — тот сам копирует себя в
/// стабильный путь (~/.local/bin или платформенный аналог) и регистрирует IDE.
/// Команда идемпотентна, поэтому запуск при каждом старте дёшев и чинит
/// регистрацию после обновлений. Сбой не блокирует приложение: компаньон
/// работает и без IDE-интеграции, пользователь добирает установку вручную.
fn setup_cli_install(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    use tauri::Manager;
    let resource_dir = app.path().resource_dir()?;
    std::thread::spawn(move || {
        let cli = resource_dir.join("linnex-agent");
        if !cli.exists() {
            tracing::warn!("linnex-agent не найден в ресурсах бандла — CLI не установлен");
            return;
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if let Ok(meta) = std::fs::metadata(&cli) {
                let mut perms = meta.permissions();
                perms.set_mode(0o755);
                let _ = std::fs::set_permissions(&cli, perms);
            }
        }
        match std::process::Command::new(&cli).arg("install").output() {
            Ok(output) if output.status.success() => {
                tracing::info!("linnex-agent CLI установлен и зарегистрирован в IDE");
            }
            Ok(output) => {
                tracing::warn!(
                    stderr = %String::from_utf8_lossy(&output.stderr),
                    "linnex-agent install завершился с ошибкой"
                );
            }
            Err(err) => {
                tracing::warn!(%err, "не удалось запустить linnex-agent install");
            }
        }
    });
    Ok(())
}

fn setup_tray(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    use tauri::menu::{MenuBuilder, MenuItemBuilder};

    let open_item = MenuItemBuilder::with_id("tray-open", "Открыть Linnex").build(app)?;
    let quit_item = MenuItemBuilder::with_id("tray-quit", "Выход").build(app)?;
    let menu = MenuBuilder::new(app)
        .items(&[&open_item, &quit_item])
        .build()?;

    // Фирменная иконка Linnex (космическая звезда) — та же, что в бандле установщика.
    let icon = tauri::image::Image::from_bytes(include_bytes!("../icons/32x32.png")).ok();

    let mut builder = TrayIconBuilder::with_id("main-tray")
        .tooltip("Linnex")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "tray-open" => {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "tray-quit" => {
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                let app = tray.app_handle();
                if let Some(window) = app.get_webview_window("main") {
                    let visible = window.is_visible().unwrap_or(false);
                    if visible {
                        let _ = window.hide();
                    } else {
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                }
            }
        });
    if let Some(icon) = icon {
        builder = builder.icon(icon);
    }
    let _tray = builder.build(app)?;
    Ok(())
}

fn setup_deep_link(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    use tauri_plugin_deep_link::DeepLinkExt;
    let handle = app.handle().clone();
    app.deep_link().on_open_url(move |event| {
        for url in event.urls() {
            let raw = url.as_str().to_string();
            // linnex://auth/callback?code=...&state=...
            if raw.starts_with("linnex://auth/callback") {
                if let Some(code) = extract_query_param(&raw, "code") {
                    let _ = handle.emit(
                        "desktop://event",
                        serde_json::json!({"kind": "auth_callback", "code": code}),
                    );
                    if let Some(window) = handle.get_webview_window("main") {
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                }
            }
        }
    });
    Ok(())
}

fn extract_query_param(url: &str, key: &str) -> Option<String> {
    let query = url.split('?').nth(1)?;
    for pair in query.split('&') {
        let mut kv = pair.splitn(2, '=');
        if kv.next()? == key {
            let raw = kv.next()?;
            return percent_encoding::percent_decode_str(raw)
                .decode_utf8()
                .ok()
                .map(|s| s.into_owned());
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extract_query_param_decodes() {
        assert_eq!(
            extract_query_param("linnex://auth/callback?code=abc%20123&state=x", "code"),
            Some("abc 123".to_string())
        );
        assert_eq!(
            extract_query_param("linnex://auth/callback?state=x", "code"),
            None
        );
    }
}
