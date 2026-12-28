//! Окно Linnex Desktop: IPC над linnex-core, окно и трей, регистрация IDE-агента,
//! автообновление и подхват волн из браузера. Логики клиента здесь нет — она в ядре.

mod commands;
#[cfg(feature = "e2e")]
mod e2e_input;
mod host;
mod lifecycle;
mod sign_in;

use std::sync::Mutex;

use linnex_core::permission::PermissionMode;

pub struct AppState {
    permission_modes: Mutex<std::collections::HashMap<String, PermissionMode>>,
    approvals: host::ApprovalRegistry,
    local_waves: linnex_core::execution::LocalWaves,
}

pub fn run() -> Result<(), tauri::Error> {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .init();
    let builder = tauri::Builder::default()
        // Плагин одного экземпляра регистрируется первым: повторный запуск открывает уже работающее окно.
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            lifecycle::show_main_window(app);
        }));
    // Embedded W3C WebDriver-сервер (:4445) — только тестовые сборки `--features e2e`.
    #[cfg(feature = "e2e")]
    let builder = builder.plugin(tauri_plugin_wdio_webdriver::init());
    let context = tauri::generate_context!();
    #[cfg(feature = "e2e")]
    let context = {
        // Single-instance forwarding stays active within each WebDriver scenario.
        // Concurrent checkouts and installed clients must never share its endpoint.
        let mut context = context;
        if let Some(port) = std::env::var("TAURI_WEBDRIVER_PORT")
            .ok()
            .and_then(|value| value.parse::<u16>().ok())
        {
            context
                .config_mut()
                .identifier
                .push_str(&format!(".e2e{port}"));
        }
        context
    };
    let handler: fn(tauri::ipc::Invoke<tauri::Wry>) -> bool = tauri::generate_handler![
        commands::get_session,
        commands::login,
        commands::logout,
        commands::get_device_name,
        commands::get_workspace,
        commands::revoke_workspace,
        commands::workspace_repository,
        commands::pick_workspace_folder,
        commands::get_permission_mode,
        commands::set_permission_mode,
        commands::execute_local_tools,
        commands::cancel_local_tools,
        commands::resolve_approval,
        commands::list_agents,
        commands::mcp_clients,
        commands::connect_mcp,
        commands::manage_mcp,
        commands::set_tray_labels,
        commands::restart_app,
    ];
    #[cfg(not(all(windows, feature = "microsoft-store")))]
    let builder = builder.plugin(tauri_plugin_updater::Builder::new().build());
    let app = builder
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState {
            permission_modes: Mutex::default(),
            approvals: Mutex::default(),
            local_waves: Default::default(),
        })
        .setup(|app| {
            #[cfg(feature = "e2e")]
            e2e_input::listen(app.handle().clone());
            lifecycle::setup(app)
        })
        .on_window_event(lifecycle::on_window_event)
        .invoke_handler(move |invoke| {
            if invoke.message.webview_ref().label() != lifecycle::MAIN_WINDOW {
                invoke
                    .resolver
                    .reject("Desktop IPC is restricted to the main window");
                return true;
            }
            handler(invoke)
        })
        .build(context)?;
    app.run(lifecycle::on_run_event);
    Ok(())
}
