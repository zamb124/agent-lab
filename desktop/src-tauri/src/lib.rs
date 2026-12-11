//! Окно Linnex Desktop: IPC над linnex-core, окно и трей, регистрация IDE-агента,
//! автообновление и подхват волн из браузера. Логики клиента здесь нет — она в ядре.

mod commands;
mod host;
mod lifecycle;

use std::sync::Mutex;

use linnex_core::permission::PermissionMode;

pub struct AppState {
    permission_mode: Mutex<PermissionMode>,
    approvals: host::ApprovalRegistry,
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
    let app = builder
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(AppState {
            permission_mode: Mutex::new(PermissionMode::Ask),
            approvals: Mutex::default(),
        })
        .setup(|app| lifecycle::setup(app))
        .on_window_event(lifecycle::on_window_event)
        .invoke_handler(tauri::generate_handler![
            commands::get_session,
            commands::login,
            commands::logout,
            commands::get_device_name,
            commands::get_workspace,
            commands::pick_workspace_folder,
            commands::get_permission_mode,
            commands::set_permission_mode,
            commands::execute_local_tools,
            commands::resolve_approval,
            commands::list_agents,
            commands::set_tray_labels,
            commands::restart_app,
        ])
        .build(tauri::generate_context!())?;
    app.run(lifecycle::on_run_event);
    Ok(())
}
