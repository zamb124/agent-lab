//! Точка входа окна Linnex Agent.

// Релизная сборка Windows — без консольного окна.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    if let Err(err) = linnex_agent_app_lib::run() {
        eprintln!("Linnex Agent: {err}");
        std::process::exit(1);
    }
}
