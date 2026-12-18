//! Подключение к платформе в хранилище ключей ОС: Keychain, Credential Manager, Secret Service.
//! `LINNEX_CREDENTIALS_FILE` переключает хранилище на файл с правами 0600: headless и тесты.

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::brand;
use crate::contract::DesktopAuthExchanged;

const ACCOUNT: &str = "credentials";

#[derive(Debug, Error)]
pub enum AuthStoreError {
    #[error("keyring: {0}")]
    Keyring(#[from] keyring::Error),
    #[error("credentials json: {0}")]
    Json(#[from] serde_json::Error),
    #[error("credentials file: {0}")]
    Io(#[from] std::io::Error),
}

/// Подключение устройства: адрес платформы, к которому клиент входил, и ответ обмена кода.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct Credentials {
    pub host: String,
    #[cfg_attr(
        test,
        ts(type = "import(\"../../a2a/contract.gen.js\").DesktopAuthExchanged")
    )]
    pub account: DesktopAuthExchanged,
}

fn credentials_file() -> Option<std::path::PathBuf> {
    std::env::var_os("LINNEX_CREDENTIALS_FILE")
        .filter(|value| !value.is_empty())
        .map(std::path::PathBuf::from)
}

fn keyring_entry() -> Result<keyring::Entry, AuthStoreError> {
    Ok(keyring::Entry::new(brand::IDENTIFIER, ACCOUNT)?)
}

/// Dedicated installation key. Never expose it to the UI or derive it from a platform credential.
pub(crate) fn recovery_key() -> Result<Vec<u8>, AuthStoreError> {
    use ring::rand::{SecureRandom, SystemRandom};
    use std::io::{Error, Write};
    // Окно и редакторы могут впервые открыть журнал одновременно в разных процессах.
    let file = credentials_file();
    let lock = match &file {
        Some(path) => path.with_extension("recovery-key.lock"),
        None => crate::paths::config_dir()
            .map_err(Error::other)?
            .join("recovery-key.lock"),
    };
    let _guard = crate::paths::lock_file(&lock)?;
    let generate = || {
        let mut bytes = vec![0; 32];
        SystemRandom::new()
            .fill(&mut bytes)
            .map_err(|_| Error::other("random source unavailable"))?;
        Ok::<_, Error>(bytes)
    };
    if let Some(path) = file {
        let path = path.with_extension("recovery-key");
        if path.exists() {
            return Ok(std::fs::read(path)?);
        }
        let bytes = generate()?;
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut file = options.open(path)?;
        file.write_all(&bytes)?;
        file.sync_all()?;
        return Ok(bytes);
    }
    let entry = keyring::Entry::new(brand::IDENTIFIER, "local-task-recovery")?;
    match entry.get_secret() {
        Ok(bytes) => Ok(bytes),
        Err(keyring::Error::NoEntry) => {
            let bytes = generate()?;
            entry.set_secret(&bytes)?;
            Ok(bytes)
        }
        Err(err) => Err(err.into()),
    }
}

// Остановка активных операций при выходе без опроса системной связки ключей в цикле.
static SESSION: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub(crate) fn session_generation() -> u64 {
    SESSION.load(std::sync::atomic::Ordering::Acquire)
}

pub fn save(credentials: &Credentials) -> Result<(), AuthStoreError> {
    let raw = serde_json::to_string(credentials)?;
    if let Some(path) = credentials_file() {
        crate::paths::write_atomic(&path, raw.as_bytes())?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600))?;
        }
    } else {
        keyring_entry()?.set_password(&raw)?;
    }
    SESSION.fetch_add(1, std::sync::atomic::Ordering::Release);
    Ok(())
}

/// `None` — устройство ещё не подключено.
pub fn load() -> Result<Option<Credentials>, AuthStoreError> {
    let raw = match credentials_file() {
        Some(path) => match std::fs::read_to_string(path) {
            Ok(raw) => raw,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(err) => return Err(err.into()),
        },
        None => match keyring_entry()?.get_password() {
            Ok(raw) => raw,
            Err(keyring::Error::NoEntry) => return Ok(None),
            Err(err) => return Err(err.into()),
        },
    };
    Ok(Some(serde_json::from_str(&raw)?))
}

pub fn clear() -> Result<(), AuthStoreError> {
    SESSION.fetch_add(1, std::sync::atomic::Ordering::Release);
    if let Some(path) = credentials_file() {
        return match std::fs::remove_file(path) {
            Ok(()) => Ok(()),
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(err) => Err(err.into()),
        };
    }
    match keyring_entry()?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(err) => Err(err.into()),
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    pub(crate) fn sample() -> Credentials {
        Credentials {
            host: "http://127.0.0.1:1".into(),
            account: DesktopAuthExchanged {
                api_key: "hum_test".into(),
                company_id: "co-1".into(),
                company_name: "Test Co".into(),
                company_subdomain: Some("test".into()),
                user_id: "u-1".into(),
                user_name: "Tester".into(),
            },
        }
    }

    #[test]
    fn file_store_roundtrip_and_clear() {
        let _env = crate::test_env::guard();
        assert_eq!(load().unwrap(), None);
        save(&sample()).unwrap();
        assert_eq!(load().unwrap(), Some(sample()));
        clear().unwrap();
        assert_eq!(load().unwrap(), None);
        clear().unwrap();
    }
}
