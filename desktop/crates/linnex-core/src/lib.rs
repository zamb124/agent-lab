//! linnex-core — ядро Linnex Agent: вся логика клиента для окна (Tauri) и IDE-агента (ACP).
//!
//! Поверхности не содержат своей логики: вход, платформенный клиент, волна `local_*`,
//! подтверждения, песочница и настройки живут здесь. Мозг агента (LLM, skills, durable-сессии)
//! — на платформе; ядро ходит туда через `platform_client`.

pub mod auth_store;
pub mod brand;
#[path = "contract.gen.rs"]
pub mod contract;
pub mod device;
pub mod dispatch;
pub mod file_transfer;
pub mod http;
pub mod local_tools;
pub mod login;
pub mod os_sandbox;
pub mod paths;
pub mod permission;
pub mod platform_client;
pub mod prefs;
pub mod routing;
pub mod session_registry;
pub mod wave;
pub mod workspace;
pub mod workspace_jail;

pub use workspace_jail::WorkspaceJail;

/// Изоляция тестов: хранилище ключей и каталог конфигурации уходят во временную папку.
#[cfg(test)]
pub(crate) mod test_env {
    pub(crate) fn guard() -> std::sync::MutexGuard<'static, ()> {
        static LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
        let guard = LOCK
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let dir = std::env::temp_dir().join(format!("linnex-test-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        std::env::set_var("LINNEX_CREDENTIALS_FILE", dir.join("credentials.json"));
        std::env::set_var("LINNEX_CONFIG_DIR", dir.join("config"));
        guard
    }
}
