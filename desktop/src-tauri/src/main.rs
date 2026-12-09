//! Точка входа окна Linnex Desktop.

// Релизная сборка Windows — без консольного окна.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    if std::env::args().any(|arg| arg == "--version" || arg == "-V") {
        println!("{} {}", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"));
        return;
    }
    if let Err(err) = linnex_agent_app_lib::run() {
        eprintln!("Linnex Desktop: {err}");
        std::process::exit(1);
    }
}
