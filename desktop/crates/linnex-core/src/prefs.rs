//! Настройки клиента на машине пользователя: рабочие папки проектов и последняя модель IDE-агента.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};

use crate::contract::LLMSelection;
use crate::paths;
use crate::sha256_hex;
use crate::workspace::{workspace_info, WorkspaceInfo};
use crate::workspace_jail::WorkspaceJail;
use crate::{auth_store, CoreError, CoreResult};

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
    /// Last grant reference per local client. Never a token or a disconnect handle.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub(crate) mcp_references: BTreeMap<String, String>,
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

/// Привязка живёт на этом устройстве. У старых настроек нет владельца,
/// поэтому до явного выбора новым профилем они не используются.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Binding {
    pub folder: PathBuf,
    pub revision: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub alternate: Option<PathBuf>,
    // Older selections have no identity and cannot authorize a new action.
    #[serde(default)]
    pub(crate) identity: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    alternate_identity: Option<String>,
}

impl Binding {
    pub(crate) fn new(jail: &WorkspaceJail, revision: String, previous: Option<&Binding>) -> Self {
        Self {
            folder: jail.root().to_owned(),
            identity: jail.identity.clone(),
            revision,
            alternate: previous.map(|b| b.folder.clone()),
            alternate_identity: previous.map(|b| b.identity.clone()),
        }
    }

    pub(crate) fn current(&self) -> bool {
        crate::workspace_jail::matches_directory(&self.folder, &self.identity)
    }

    pub(crate) fn linked_folder(&self) -> CoreResult<&PathBuf> {
        self.alternate
            .as_ref()
            .filter(|path| {
                self.alternate_identity
                    .as_ref()
                    .is_some_and(|id| crate::workspace_jail::matches_directory(path, id))
            })
            .ok_or_else(|| std::io::Error::other("linked workspace changed or missing").into())
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct WorkspaceScope {
    pub(crate) profile: String,
    pub(crate) project_id: Option<String>,
}

impl WorkspaceScope {
    pub fn current(project_id: Option<&str>) -> CoreResult<Self> {
        let credentials = auth_store::load()?.ok_or(CoreError::NotSignedIn)?;
        Ok(Self::for_account(&credentials, project_id))
    }

    pub(crate) fn for_account(
        credentials: &auth_store::Credentials,
        project_id: Option<&str>,
    ) -> Self {
        let account = &credentials.account;
        Self::for_identity(
            &credentials.host,
            &account.company_id,
            &account.user_id,
            project_id,
        )
    }

    pub(crate) fn for_identity(
        host: &str,
        company_id: &str,
        user_id: &str,
        project_id: Option<&str>,
    ) -> Self {
        Self {
            profile: sha256_hex(
                serde_json::json!([host.trim_end_matches('/'), company_id, user_id])
                    .to_string()
                    .as_bytes(),
            ),
            project_id: project_id.map(str::to_owned),
        }
    }

    fn path(&self) -> CoreResult<PathBuf> {
        let key = sha256_hex(&serde_json::to_vec(&self.project_id)?);
        Ok(paths::config_dir()?
            .join("workspaces")
            .join(&self.profile)
            .join(format!("{key}.json")))
    }

    pub fn binding(&self) -> CoreResult<Option<Binding>> {
        match std::fs::read(self.path()?) {
            Ok(raw) => Ok(Some(serde_json::from_slice::<Binding>(&raw)?).filter(Binding::current)),
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(err) => Err(err.into()),
        }
    }

    pub fn info(&self) -> CoreResult<Option<WorkspaceInfo>> {
        Ok(self
            .binding()?
            .map(|item| workspace_info(&item.folder, item.revision)))
    }

    pub fn select(&self, folder: &Path) -> CoreResult<WorkspaceInfo> {
        self.bind(folder, None)
    }

    // Блокируем соседний файл: сама привязка заменяется атомарно. Окно и
    // другой процесс не могут поменять ревизию между проверкой и удалением.
    fn lock_binding(&self) -> CoreResult<std::fs::File> {
        let path = self.path()?;
        let lock = paths::lock_file(&path.with_extension("lock"))?;
        if Self::current(self.project_id.as_deref())? != *self {
            return Err(CoreError::NotSignedIn);
        }
        Ok(lock)
    }

    /// Отозвать только показанный пользователю доступ, не затрагивая содержимое папки.
    pub fn revoke(&self, revision: &str) -> CoreResult<()> {
        let _guard = self.lock_binding()?;
        if !self
            .binding()?
            .is_some_and(|binding| binding.revision == revision)
        {
            return Err(std::io::Error::other("project folder changed").into());
        }
        std::fs::remove_file(self.path()?)?;
        Ok(())
    }

    pub(crate) fn bind(
        &self,
        folder: &Path,
        previous: Option<&Binding>,
    ) -> CoreResult<WorkspaceInfo> {
        let _guard = self.lock_binding()?;
        if let Some(original) = previous {
            if self.binding()?.as_ref() != Some(original) {
                return Err(std::io::Error::other("project folder changed").into());
            }
        }
        let jail = WorkspaceJail::new(folder)?;
        if let Some(original) = previous.filter(|b| b.alternate.is_some()) {
            if original.linked_folder()? != jail.root()
                || original.alternate_identity.as_ref() != Some(&jail.identity)
            {
                return Err(std::io::Error::other("linked workspace changed").into());
            }
        }
        let binding = Binding::new(&jail, uuid::Uuid::new_v4().to_string(), previous);
        paths::write_atomic(&self.path()?, &serde_json::to_vec(&binding)?)?;
        Ok(workspace_info(&binding.folder, binding.revision))
    }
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
    fn project_folders_do_not_cross_accounts_hosts_or_projects() {
        let _env = crate::test_env::guard();
        let mut credentials = crate::test_env::login();
        let root = tempfile::tempdir().unwrap();
        let a = tempfile::tempdir().unwrap();
        let b = tempfile::tempdir().unwrap();
        update(|prefs| prefs.workspace_folder = Some(root.path().into())).unwrap();
        let current = |project| WorkspaceScope::current(project).unwrap();
        assert_eq!(current(None).info().unwrap(), None);
        let default = current(None).select(root.path()).unwrap();
        let first = current(Some("a")).select(a.path()).unwrap();
        let second = current(Some("b")).select(b.path()).unwrap();
        assert!(current(Some("c")).info().unwrap().is_none());
        for (id, expected) in [(Some("a"), first), (Some("b"), second), (None, default)] {
            assert_eq!(current(id).info().unwrap().unwrap(), expected);
        }
        let original = credentials.clone();
        let picker = current(Some("a"));
        for key in 0..3 {
            credentials = original.clone();
            match key {
                0 => credentials.host.push_str("-other"),
                1 => credentials.account.company_id.push('2'),
                _ => credentials.account.user_id.push('2'),
            }
            auth_store::save(&credentials).unwrap();
            assert!(current(None).info().unwrap().is_none());
            assert!(current(Some("a")).info().unwrap().is_none());
            assert!(picker.select(b.path()).is_err());
        }
        auth_store::save(&original).unwrap();
        assert_eq!(
            current(Some("a")).binding().unwrap().unwrap().folder,
            WorkspaceJail::new(a.path()).unwrap().root()
        );
        drop(a);
        assert!(current(Some("a")).info().unwrap().is_none());
        assert!(current(None).info().unwrap().is_some());
    }

    #[test]
    fn revocation_is_scoped_and_stale_windows_cannot_remove_a_new_grant() {
        let _env = crate::test_env::guard();
        crate::test_env::login();
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("report.txt");
        std::fs::write(&file, "keep").unwrap();
        let scope = WorkspaceScope::current(Some("a")).unwrap();
        let other = WorkspaceScope::current(Some("b")).unwrap();
        let previous = scope.select(dir.path()).unwrap();
        let current = scope.select(dir.path()).unwrap();
        let unrelated = other.select(dir.path()).unwrap();
        assert!(scope.revoke(&previous.revision).is_err());
        assert!(other.revoke(&current.revision).is_err());
        scope.revoke(&current.revision).unwrap();
        assert!(scope.binding().unwrap().is_none());
        assert_eq!(
            other.binding().unwrap().unwrap().revision,
            unrelated.revision
        );
        assert_eq!(std::fs::read_to_string(file).unwrap(), "keep");
    }

    #[test]
    fn unverified_binding_and_replaced_linked_folder_require_new_selection() {
        let _env = crate::test_env::guard();
        crate::test_env::login();
        let scope = WorkspaceScope::current(None).unwrap();
        let temp = tempfile::tempdir().unwrap();
        let first = temp.path().join("project");
        let second = temp.path().join("linked");
        std::fs::create_dir(&first).unwrap();
        std::fs::create_dir(&second).unwrap();
        scope.select(&first).unwrap();
        let old = scope.binding().unwrap().unwrap();
        std::fs::write(first.join("edit"), "normal changes do not revoke access").unwrap();
        scope.bind(&second, Some(&old)).unwrap();
        let linked = scope.binding().unwrap().unwrap();
        assert!(linked.linked_folder().is_ok());
        std::fs::rename(&first, temp.path().join("old")).unwrap();
        std::fs::create_dir(&first).unwrap();
        assert!(linked.linked_folder().is_err());
        assert!(scope.bind(&first, Some(&linked)).is_err());
        let raw = serde_json::json!({"folder":first,"revision":"unknown"});
        std::fs::write(scope.path().unwrap(), serde_json::to_vec(&raw).unwrap()).unwrap();
        assert!(scope.binding().unwrap().is_none());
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
