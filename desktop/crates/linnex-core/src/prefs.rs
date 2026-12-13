//! Настройки клиента на машине пользователя: рабочие папки проектов и последняя модель IDE-агента.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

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
    #[error(transparent)]
    Jail(#[from] crate::workspace_jail::JailError),
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Prefs {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workspace_folder: Option<PathBuf>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub project_folders: BTreeMap<String, PathBuf>,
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
    static UPDATE: Mutex<()> = Mutex::new(());
    let _guard = UPDATE.lock().unwrap_or_else(|err| err.into_inner());
    let mut prefs = load()?;
    change(&mut prefs);
    paths::write_atomic(
        &prefs_path()?,
        serde_json::to_string_pretty(&prefs)?.as_bytes(),
    )?;
    Ok(prefs)
}

/// Выбранная рабочая папка и jail над ней. Папка выбрана, но недоступна (удалена,
/// отмонтирована) — jail деградирует в None, а не в Err: execute_wave отвечает агенту
/// ошибкой на каждый вызов и волна закрывается, вместо молчаливого зависания всего
/// dispatch-канала. Выбор пользователя в prefs сохраняется — папка может вернуться
/// (съёмный диск, сетевая шара).
pub fn workspace(
    project_id: Option<&str>,
) -> Result<Option<(WorkspaceInfo, Option<WorkspaceJail>)>, PrefsError> {
    let mut prefs = load()?;
    let folder = match project_id {
        Some(id) => prefs.project_folders.remove(id),
        None => prefs.workspace_folder,
    };
    let Some(folder) = folder else {
        return Ok(None);
    };
    let jail = WorkspaceJail::new(&folder).ok();
    Ok(Some((workspace_info(&folder), jail)))
}

/// Новая рабочая папка сохраняется, только если над ней строится jail.
pub fn set_workspace(folder: &Path, project_id: Option<&str>) -> Result<WorkspaceInfo, PrefsError> {
    WorkspaceJail::new(folder)?;
    update(|prefs| match project_id {
        Some(id) => {
            prefs
                .project_folders
                .insert(id.to_owned(), folder.to_path_buf());
        }
        None => prefs.workspace_folder = Some(folder.to_path_buf()),
    })?;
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
    fn project_folders_never_fall_back_to_the_default() {
        let _env = crate::test_env::guard();
        let root = tempfile::tempdir().unwrap();
        let a = tempfile::tempdir().unwrap();
        let b = tempfile::tempdir().unwrap();
        let default = set_workspace(root.path(), None).unwrap();
        let first = set_workspace(a.path(), Some("a")).unwrap();
        let second = set_workspace(b.path(), Some("b")).unwrap();
        assert!(workspace(Some("c")).unwrap().is_none());
        for (id, expected) in [(Some("a"), first), (Some("b"), second), (None, default)] {
            let (info, jail) = workspace(id).unwrap().unwrap();
            assert_eq!(info.workspace_folder, expected.workspace_folder);
            assert!(jail.is_some());
        }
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
