//! Бренд продукта. Имя и идентификатор — `desktop/src-tauri/tauri.conf.json`,
//! адрес платформы — `primary_platform_domain` в `conf.json`; значения подставляет `build.rs`.

pub const PRODUCT_NAME: &str = env!("LINNEX_PRODUCT_NAME");
pub const IDENTIFIER: &str = env!("LINNEX_IDENTIFIER");
pub const DEFAULT_HOST: &str = env!("LINNEX_DEFAULT_HOST");

/// Адрес платформы для входа: `LINNEX_HOST` задаёт стенд разработки и тестов.
pub fn platform_host() -> String {
    match std::env::var("LINNEX_HOST") {
        Ok(host) if !host.is_empty() => host.trim_end_matches('/').to_string(),
        _ => DEFAULT_HOST.to_string(),
    }
}
