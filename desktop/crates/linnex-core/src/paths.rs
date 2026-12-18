//! Каталоги клиента на машине пользователя.

use std::path::PathBuf;

use crate::brand;

#[derive(Debug, thiserror::Error)]
pub enum PathsError {
    #[error("environment variable {0} is not set")]
    MissingEnv(&'static str),
}

fn env_path(name: &'static str) -> Result<PathBuf, PathsError> {
    match std::env::var_os(name) {
        Some(value) if !value.is_empty() => Ok(PathBuf::from(value)),
        _ => Err(PathsError::MissingEnv(name)),
    }
}

pub fn home_dir() -> Result<PathBuf, PathsError> {
    #[cfg(windows)]
    {
        env_path("USERPROFILE")
    }
    #[cfg(not(windows))]
    {
        env_path("HOME")
    }
}

/// `%APPDATA%` на Windows: там живут конфиги IDE.
#[cfg(windows)]
pub fn roaming_dir() -> Result<PathBuf, PathsError> {
    env_path("APPDATA")
}

/// `%LOCALAPPDATA%` на Windows: стабильный путь бинаря IDE-агента.
#[cfg(windows)]
pub fn local_data_dir() -> Result<PathBuf, PathsError> {
    env_path("LOCALAPPDATA")
}

/// Конфигурация клиента. `LINNEX_CONFIG_DIR` задают тесты и headless-окружения,
/// иначе — каталог ОС по идентификатору продукта (тот же, что у Tauri `app_config_dir`).
pub fn config_dir() -> Result<PathBuf, PathsError> {
    if let Some(dir) = std::env::var_os("LINNEX_CONFIG_DIR").filter(|value| !value.is_empty()) {
        return Ok(PathBuf::from(dir));
    }
    #[cfg(target_os = "macos")]
    {
        Ok(home_dir()?
            .join("Library")
            .join("Application Support")
            .join(brand::IDENTIFIER))
    }
    #[cfg(windows)]
    {
        Ok(roaming_dir()?.join(brand::IDENTIFIER))
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        match std::env::var_os("XDG_CONFIG_HOME").filter(|value| !value.is_empty()) {
            Some(xdg) => Ok(PathBuf::from(xdg).join(brand::IDENTIFIER)),
            None => Ok(home_dir()?.join(".config").join(brand::IDENTIFIER)),
        }
    }
}

/// Блокируем отдельный файл, чтобы замена данных через rename не снимала блокировку.
pub(crate) fn lock_file(path: &std::path::Path) -> std::io::Result<std::fs::File> {
    let lock = open_lock(path)?;
    lock.lock()?;
    Ok(lock)
}

pub(crate) fn open_lock(path: &std::path::Path) -> std::io::Result<std::fs::File> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(path)
}

/// Атомарная запись: временный файл рядом и rename — частые записи не портят файл при обрыве.
pub fn write_atomic(path: &std::path::Path, contents: &[u8]) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let tmp = path.with_extension("tmp");
    std::fs::write(&tmp, contents)?;
    std::fs::rename(&tmp, path)
}
