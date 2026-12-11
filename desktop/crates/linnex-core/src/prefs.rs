//! Настройки клиента на машине пользователя: рабочая папка окна и последняя модель IDE-агента.

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::contract::LLMSelection;
use crate::paths;
use crate::workspace::{workspace_info, WorkspaceInfo};
use crate::workspace_jail::WorkspaceJail;

const PREFS_FILE: &str = "prefs.json";

#[derive(Debug, thiserror::Error)]
pub enum PrefsError {
    #[error(transparent)]
    Paths(#[from] paths::PathsError),
    #[error("prefs io: {0}")]
    Io(#[from] std::io::Error),
    #[error("prefs json: {0}")]
    Json(#[from] serde_json::Error),
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Prefs {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workspace_folder: Option<PathBuf>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub llm_selection: Option<LLMSelection>,
}

fn prefs_path() -> Result<PathBuf, PrefsError> {
    Ok(paths::config_dir()?.join(PREFS_FILE))
}

/// Нет файла — первый запуск, настройки пустые; битый файл — ошибка.
pub fn load() -> Result<Prefs, PrefsError> {
    match std::fs::read_to_string(prefs_path()?) {
        Ok(raw) => Ok(serde_json::from_str(&raw)?),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(Prefs::default()),
        Err(err) => Err(err.into()),
    }
}

pub fn update(change: impl FnOnce(&mut Prefs)) -> Result<Prefs, PrefsError> {
    let mut prefs = load()?;
    change(&mut prefs);
    paths::write_atomic(
        &prefs_path()?,
        serde_json::to_string_pretty(&prefs)?.as_bytes(),
    )?;
    Ok(prefs)
}

/// Выбранная рабочая папка и jail над ней; исчезнувшая папка — ошибка, пользователь выберет новую.
/// Папка выбрана, но недоступна (удалена, отмонтирована) — jail деградирует в None,
/// а не в Err: execute_wave отвечает агенту ошибкой на каждый вызов и волна закрывается,
/// вместо молчаливого зависания всего dispatch-канала. Выбор пользователя в prefs
/// сохраняется — папка может вернуться (съёмный диск, сетевая шара).
pub fn workspace() -> Result<Option<(WorkspaceInfo, Option<WorkspaceJail>)>, String> {
    let Some(folder) = load().map_err(|err| err.to_string())?.workspace_folder else {
        return Ok(None);
    };
    let jail = WorkspaceJail::new(&folder).ok();
    Ok(Some((workspace_info(&folder), jail)))
}

/// Новая рабочая папка сохраняется, только если над ней строится jail.
pub fn set_workspace(folder: &Path) -> Result<WorkspaceInfo, String> {
    WorkspaceJail::new(folder)
        .map_err(|err| format!("workspace folder {}: {err}", folder.display()))?;
    update(|prefs| prefs.workspace_folder = Some(folder.to_path_buf()))
        .map_err(|err| err.to_string())?;
    Ok(workspace_info(folder))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_file_is_empty_prefs() {
        let _env = crate::test_env::guard();
        assert_eq!(load().unwrap(), Prefs::default());
    }

    #[test]
    fn update_persists_workspace_and_model() {
        let _env = crate::test_env::guard();
        update(|prefs| {
            prefs.workspace_folder = Some(PathBuf::from("/work/project"));
            prefs.llm_selection = Some(LLMSelection {
                provider: "linnex_llm".into(),
                model: "auto".into(),
            });
        })
        .unwrap();
        let loaded = load().unwrap();
        assert_eq!(
            loaded.workspace_folder,
            Some(PathBuf::from("/work/project"))
        );
        assert_eq!(
            loaded.llm_selection.map(|s| s.model),
            Some("auto".to_string())
        );
    }

    #[test]
    fn corrupted_file_is_an_error() {
        let _env = crate::test_env::guard();
        let path = prefs_path().unwrap();
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(&path, "{not json").unwrap();
        assert!(matches!(load(), Err(PrefsError::Json(_))));
    }
}
