//! Жизненный цикл окна: окно видно при запуске, закрытие прячет в трей, повторный запуск и
//! Dock открывают то же окно. Фоном — регистрация IDE-агента, автообновление и подхват волн.

use std::time::Duration;

use linnex_core::platform_client::{PlatformApi, PlatformConnection};
use linnex_core::{auth_store, brand, device, prefs, routing};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{
    AppHandle, Emitter, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, Window, WindowEvent,
};
use tauri_plugin_updater::UpdaterExt;

use crate::host::GuiHost;

pub const MAIN_WINDOW: &str = "main";
pub const TRAY_ID: &str = "main-tray";
pub const TRAY_OPEN: &str = "tray-open";
pub const TRAY_QUIT: &str = "tray-quit";
const UPDATE_INSTALLED_EVENT: &str = "desktop://update-installed";
/// Сессия мертва (401 фонового подхвата): окно уходит в повторный вход.
const SESSION_EXPIRED_EVENT: &str = "desktop://session-expired";
/// Имя сайдкара — `bundle.externalBin` манифеста Tauri и пакет `linnex-agent` (сверяет гейт манифестов).
const IDE_AGENT_BINARY: &str = "linnex-agent";
const ROUTING_INTERVAL: Duration = Duration::from_secs(5);

pub fn setup(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    WebviewWindowBuilder::new(app, MAIN_WINDOW, WebviewUrl::App("companion.html".into()))
        .title(brand::PRODUCT_NAME)
        .inner_size(1100.0, 760.0)
        .min_inner_size(420.0, 600.0)
        .build()?;
    create_tray(app)?;
    install_ide_agent()?;
    let handle = app.handle().clone();
    tauri::async_runtime::spawn(check_updates(handle.clone()));
    tauri::async_runtime::spawn(route_browser_waves(handle));
    Ok(())
}

pub fn show_main_window(app: &AppHandle) {
    let Some(window) = app.get_webview_window(MAIN_WINDOW) else {
        tracing::error!("main window is missing");
        return;
    };
    let shown = window
        .show()
        .and_then(|()| window.unminimize())
        .and_then(|()| window.set_focus());
    if let Err(err) = shown {
        tracing::error!(%err, "show main window failed");
    }
}

fn toggle_main_window(app: &AppHandle) {
    let Some(window) = app.get_webview_window(MAIN_WINDOW) else {
        tracing::error!("main window is missing");
        return;
    };
    match window.is_visible() {
        Ok(true) => {
            if let Err(err) = window.hide() {
                tracing::error!(%err, "hide main window failed");
            }
        }
        Ok(false) => show_main_window(app),
        Err(err) => tracing::error!(%err, "main window visibility unknown"),
    }
}

fn create_tray(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    let icon = app
        .default_window_icon()
        .cloned()
        .ok_or("bundle icon is missing")?;
    TrayIconBuilder::with_id(TRAY_ID)
        .icon(icon)
        .tooltip(brand::PRODUCT_NAME)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            TRAY_OPEN => show_main_window(app),
            TRAY_QUIT => app.exit(0),
            other => tracing::error!(menu_id = other, "unknown tray menu item"),
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                toggle_main_window(tray.app_handle());
            }
        })
        .build(app)?;
    Ok(())
}

pub fn on_window_event(window: &Window, event: &WindowEvent) {
    if let WindowEvent::CloseRequested { api, .. } = event {
        api.prevent_close();
        if let Err(err) = window.hide() {
            tracing::error!(%err, "hide on close failed");
        }
    }
}

#[cfg_attr(not(target_os = "macos"), allow(unused_variables))]
pub fn on_run_event(app: &AppHandle, event: RunEvent) {
    #[cfg(target_os = "macos")]
    if let RunEvent::Reopen { .. } = event {
        show_main_window(app);
    }
}

/// Сайдкар `linnex-agent install` копирует себя в стабильный путь и регистрируется в IDE.
/// Идемпотентен, поэтому запускается на каждом старте и чинит регистрацию после обновлений.
fn install_ide_agent() -> Result<(), Box<dyn std::error::Error>> {
    let sidecar = std::env::current_exe()?.with_file_name(format!(
        "{IDE_AGENT_BINARY}{}",
        std::env::consts::EXE_SUFFIX
    ));
    std::thread::spawn(move || {
        match std::process::Command::new(&sidecar).arg("install").output() {
            Ok(output) if output.status.success() => {
                tracing::info!(stdout = %String::from_utf8_lossy(&output.stdout), "IDE agent installed");
            }
            Ok(output) => tracing::error!(
                status = %output.status,
                stderr = %String::from_utf8_lossy(&output.stderr),
                "IDE agent install failed"
            ),
            Err(err) => {
                tracing::error!(%err, sidecar = %sidecar.display(), "IDE agent install did not start")
            }
        }
    });
    Ok(())
}

/// Обновление скачивается и ставится фоном; окно предлагает перезапуск.
async fn check_updates(app: AppHandle) {
    let update = match app.updater() {
        Ok(updater) => updater.check().await,
        Err(err) => {
            tracing::error!(%err, "updater is not configured");
            return;
        }
    };
    match update {
        Ok(Some(update)) => {
            let version = update.version.clone();
            match update.download_and_install(|_, _| {}, || {}).await {
                Ok(()) => {
                    if let Err(err) = app.emit(UPDATE_INSTALLED_EVENT, version) {
                        tracing::error!(%err, "update event failed");
                    }
                }
                Err(err) => tracing::error!(%err, "update install failed"),
            }
        }
        Ok(None) => tracing::info!("application is up to date"),
        Err(err) => tracing::warn!(%err, "update check failed"),
    }
}

/// Волны сессий веб-платформы без исполнителя исполняет это приложение.
async fn route_browser_waves(app: AppHandle) {
    let device_name = device::device_name();
    let host = GuiHost::new(app.clone());
    let mut session_dead = false;
    // Трекер живёт между проходами: grace-окно self-bound волн измеряется через итерации.
    let mut tracker = routing::PumpTracker::new();
    loop {
        tokio::time::sleep(ROUTING_INTERVAL).await;
        let credentials = match auth_store::load() {
            Ok(Some(credentials)) => credentials,
            Ok(None) => continue,
            Err(err) => {
                tracing::error!(%err, "credentials unreadable");
                continue;
            }
        };
        let api = match PlatformApi::new(PlatformConnection::from_credentials(&credentials)) {
            Ok(api) => api,
            Err(err) => {
                tracing::error!(%err, "platform client init failed");
                continue;
            }
        };
        // Исчезнувшая папка — не зависание: jail деградирует в None, волна получает ошибки и закрывается.
        let workspace = match prefs::workspace() {
            Ok(workspace) => workspace,
            Err(err) => {
                tracing::error!(%err, "workspace unavailable for browser waves");
                continue;
            }
        };
        let jail = workspace.as_ref().and_then(|(_, jail)| jail.as_ref());
        match routing::dispatch_pending(&api, &host, jail, &device_name, &mut tracker).await {
            Ok(_) => session_dead = false,
            Err(err) => {
                tracing::warn!(%err, "browser waves dispatch failed");
                // Протухшая сессия не чинится сама — сигналим окну один раз на переход,
                // а не каждые пять секунд: повторный вход возвращает цикл в Ok.
                if err.is_unauthorized() && !session_dead {
                    session_dead = true;
                    if let Err(emit_err) = app.emit(SESSION_EXPIRED_EVENT, ()) {
                        tracing::warn!(%emit_err, "session-expired event emission failed");
                    }
                }
            }
        }
    }
}
