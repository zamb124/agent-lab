//! Клиентский реестр привязок сессий платформы к рабочим папкам устройства.
//!
//! Рабочая папка — состояние клиента, не сервера: сессия из браузера папки не имеет,
//! а IDE просит session/list с фильтром cwd — сессии чужих машин в него не попадают.
//! Один JSON-файл в каталоге конфигурации, атомарная перезапись.

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::paths;

const REGISTRY_FILE: &str = "session_registry.json";

#[derive(Debug, thiserror::Error)]
pub enum RegistryError {
    #[error(transparent)]
    Paths(#[from] paths::PathsError),
    #[error("session registry io: {0}")]
    Io(#[from] std::io::Error),
    #[error("session registry json: {0}")]
    Json(#[from] serde_json::Error),
}

/// Привязка: сессия платформы (`flow_id:context_id`) → рабочая папка устройства.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SessionBinding {
    pub platform_session_id: String,
    pub cwd: PathBuf,
    /// Время последней активности, RFC3339.
    pub updated_at: String,
    /// Заголовок разговора — первый prompt, который видел агент.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub title: Option<String>,
}

#[derive(Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct RegistryFile {
    bindings: Vec<SessionBinding>,
}

fn registry_path() -> Result<PathBuf, RegistryError> {
    Ok(paths::config_dir()?.join(REGISTRY_FILE))
}

/// Нет файла — привязок ещё не было; битый файл — ошибка.
fn load_file(path: &Path) -> Result<RegistryFile, RegistryError> {
    match std::fs::read_to_string(path) {
        Ok(raw) => Ok(serde_json::from_str(&raw)?),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(RegistryFile::default()),
        Err(err) => Err(err.into()),
    }
}

fn save_file(path: &Path, file: &RegistryFile) -> Result<(), RegistryError> {
    paths::write_atomic(path, serde_json::to_string_pretty(file)?.as_bytes())?;
    Ok(())
}

/// Записать или обновить привязку; повторный вызов для той же сессии обновляет cwd и время.
pub fn bind_session(
    platform_session_id: &str,
    cwd: &Path,
    updated_at: &str,
) -> Result<(), RegistryError> {
    let path = registry_path()?;
    let _lock = paths::lock_file(&path.with_extension("lock"))?;
    let mut file = load_file(&path)?;
    match file
        .bindings
        .iter_mut()
        .find(|binding| binding.platform_session_id == platform_session_id)
    {
        Some(existing) => {
            existing.cwd = cwd.to_path_buf();
            existing.updated_at = updated_at.to_string();
        }
        None => file.bindings.push(SessionBinding {
            platform_session_id: platform_session_id.to_string(),
            cwd: cwd.to_path_buf(),
            updated_at: updated_at.to_string(),
            title: None,
        }),
    }
    save_file(&path, &file)
}

/// Заголовок пишется один раз — память о том, с чего разговор начался.
pub fn set_title_once(platform_session_id: &str, title: &str) -> Result<(), RegistryError> {
    let path = registry_path()?;
    let _lock = paths::lock_file(&path.with_extension("lock"))?;
    let mut file = load_file(&path)?;
    let Some(binding) = file
        .bindings
        .iter_mut()
        .find(|binding| binding.platform_session_id == platform_session_id)
    else {
        return Ok(());
    };
    if binding.title.is_none() {
        binding.title = Some(title.to_string());
        save_file(&path, &file)?;
    }
    Ok(())
}

pub fn bindings(
    cwd: Option<&Path>,
) -> Result<std::collections::HashMap<String, SessionBinding>, RegistryError> {
    Ok(load_file(&registry_path()?)?
        .bindings
        .into_iter()
        .filter(|binding| cwd.is_none_or(|path| binding.cwd == path))
        .map(|binding| (binding.platform_session_id.clone(), binding))
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bind_and_read_roundtrip() {
        let _env = crate::test_env::guard();
        bind_session(
            "flow-a:ctx-1",
            Path::new("/work/project"),
            "2026-01-01T00:00:00Z",
        )
        .unwrap();
        let binding = bindings(None)
            .unwrap()
            .remove("flow-a:ctx-1")
            .expect("binding persists");
        assert_eq!(binding.cwd, PathBuf::from("/work/project"));
        assert_eq!(bindings(None).unwrap().get("flow-a:ctx-absent"), None);
    }

    #[test]
    fn rebind_updates_in_place_without_duplicates() {
        let _env = crate::test_env::guard();
        bind_session("flow-a:ctx-1", Path::new("/work/a"), "2026-01-01T00:00:00Z").unwrap();
        bind_session("flow-a:ctx-1", Path::new("/work/b"), "2026-01-02T00:00:00Z").unwrap();
        let all = bindings(Some(Path::new("/work/b"))).unwrap();
        assert_eq!(all.len(), 1);
        assert_eq!(all["flow-a:ctx-1"].updated_at, "2026-01-02T00:00:00Z");
        assert!(bindings(Some(Path::new("/work/a"))).unwrap().is_empty());
    }

    #[test]
    fn title_written_once() {
        let _env = crate::test_env::guard();
        bind_session("flow-a:ctx-1", Path::new("/work/a"), "2026-01-01T00:00:00Z").unwrap();
        set_title_once("flow-a:ctx-1", "first").unwrap();
        set_title_once("flow-a:ctx-1", "second").unwrap();
        let binding = bindings(None).unwrap().remove("flow-a:ctx-1").unwrap();
        assert_eq!(binding.title.as_deref(), Some("first"));
    }

    #[test]
    fn corrupted_file_is_an_error() {
        let _env = crate::test_env::guard();
        let path = registry_path().unwrap();
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(&path, "{not json").unwrap();
        assert!(matches!(bindings(None), Err(RegistryError::Json(_))));
    }
}
