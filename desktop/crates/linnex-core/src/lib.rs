//! linnex-core — ядро Linnex Agent: вся логика клиента для окна (Tauri) и IDE-агента (ACP).
//!
//! Поверхности не содержат своей логики: вход, платформенный клиент, волна `local_*`,
//! подтверждения, песочница и настройки живут здесь. Мозг агента (LLM, skills, durable-сессии)
//! — на платформе; ядро ходит туда через `platform_client`.

pub mod auth_store;
pub mod brand;
pub mod cancellation;
#[path = "contract.gen.rs"]
pub mod contract;
pub mod device;
pub mod dispatch;
pub mod error;
pub mod execution;
pub mod file_transfer;
pub mod http;
pub mod local_tools;
pub mod login;
pub mod mcp_install;
pub mod os_sandbox;
pub mod paths;
pub mod permission;
pub mod platform_client;
pub mod prefs;
mod recovery;
pub mod repository;
pub mod routing;
pub mod session_registry;
pub mod wave;
pub mod workspace;
pub mod workspace_jail;

pub use error::{CoreError, CoreResult};
pub use workspace_jail::WorkspaceJail;

fn sha256_hex(value: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    format!("{:x}", Sha256::digest(value))
}

/// Изоляция тестов: хранилище ключей и каталог конфигурации уходят во временную папку.
#[cfg(test)]
pub(crate) mod test_env {
    /// Run one isolated case. Only the parent reports to libtest, child panics still go to stderr.
    pub(crate) fn isolated_case(name: &str) -> std::process::Command {
        let mut child = std::process::Command::new(std::env::current_exe().unwrap());
        child
            .args(["--exact", name, "--include-ignored", "--nocapture"])
            .stdout(std::process::Stdio::null());
        child
    }

    pub(crate) fn login() -> crate::auth_store::Credentials {
        let credentials = crate::auth_store::Credentials {
            host: "https://example.test".into(),
            account: crate::contract::DesktopAuthExchanged {
                api_key: "test".into(),
                company_id: "company".into(),
                company_name: "Company".into(),
                company_subdomain: None,
                user_id: "user".into(),
                user_name: "User".into(),
            },
        };
        crate::auth_store::save(&credentials).unwrap();
        credentials
    }

    pub(crate) fn guard() -> std::sync::MutexGuard<'static, ()> {
        static LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
        let guard = LOCK
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        // Канон desktop.mdc §9: тест ядра обнуляет прокси-окружение. На dev-машинах
        // HTTP_PROXY/HTTPS_PROXY направляют даже 127.0.0.1 в удалённый прокси — mock-сервер
        // ничего не получает, тест висит навсегда. Мьютекс guard'а сериализует сетевые
        // тесты: первый же захват зачищает окружение до постройки singleton-клиента.
        for key in [
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "http_proxy",
            "https_proxy",
            "ALL_PROXY",
            "all_proxy",
        ] {
            std::env::remove_var(key);
        }
        std::env::set_var("NO_PROXY", "*");
        let dir = std::env::temp_dir().join(format!("linnex-test-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        std::env::set_var("LINNEX_CREDENTIALS_FILE", dir.join("credentials.json"));
        std::env::set_var("LINNEX_CONFIG_DIR", dir.join("config"));
        guard
    }
}
