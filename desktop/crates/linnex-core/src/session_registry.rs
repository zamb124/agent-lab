//! Клиентский реестр привязок сессий платформа↔workspace.
//!
//! Архитектурное решение фазы 5: cwd — состояние КЛИЕНТА, не сервера. Сессия,
//! начатая в браузере, не имеет workspace вовсе; IDE запрашивает session/list
//! с фильтром cwd, и сессии чужих машин в него честно не попадают. Поэтому
//! реестр живёт на устройстве рядом с credentials — ноль серверной схемы,
//! ноль дублирования: сервер хранит разговор (durable), клиент — привязку к проекту.
//!
//! Формат — один JSON-файл `session_registry.json`, атомарная перезапись
//! (tmp + rename): частые мелкие записи на ContextBound не корруптят файл
//! даже при kill -9 в момент записи.

use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};

/// Одна привязка: platform session (`flow_id:context_id`) → workspace устройства.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SessionBinding {
    /// Платформенный id сессии вида `flow_id:context_id`.
    pub platform_session_id: String,
    /// Корень workspace, из которого сессия велась на этом устройстве.
    pub cwd: PathBuf,
    /// Unix seconds последней активности биндинга; RFC3339 сериализуется на wire-границе протокола.
    pub updated_at: String,
    /// Заголовок разговора — первый prompt, который агент видел своими глазами.
    /// Локальная правда устройства: сервер не нужен для заголовков, протокол не
    /// расширяется — первое сообщение проходит через агента по построению.
    #[serde(default)]
    pub title: Option<String>,
}

#[derive(Debug, Default, Serialize, Deserialize)]
struct RegistryFile {
    bindings: Vec<SessionBinding>,
}

/// Каталог состояния клиента: рядом с credentials file в headless/CI,
/// иначе платформенный config-dir без лишних зависимостей.
fn state_dir() -> PathBuf {
    if let Ok(creds) = std::env::var("LINNEX_CREDENTIALS_FILE") {
        if !creds.is_empty() {
            if let Some(parent) = Path::new(&creds).parent() {
                return parent.to_path_buf();
            }
        }
    }
    #[cfg(windows)]
    {
        if let Ok(appdata) = std::env::var("APPDATA") {
            if !appdata.is_empty() {
                return Path::new(&appdata).join("linnex");
            }
        }
    }
    #[cfg(not(windows))]
    {
        if let Ok(home) = std::env::var("HOME") {
            if !home.is_empty() {
                return Path::new(&home).join(".config").join("linnex");
            }
        }
    }
    std::env::temp_dir().join("linnex-state")
}

fn registry_path() -> PathBuf {
    state_dir().join("session_registry.json")
}

fn load_file(path: &Path) -> RegistryFile {
    let Ok(raw) = std::fs::read_to_string(path) else {
        return RegistryFile::default();
    };
    serde_json::from_str(&raw).unwrap_or_default()
}

fn save_file(path: &Path, file: &RegistryFile) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let tmp = path.with_extension("json.tmp");
    let body = serde_json::to_string_pretty(file).expect("registry serialization is total");
    std::fs::write(&tmp, body)?;
    std::fs::rename(&tmp, path)?;
    Ok(())
}

/// Записать/обновить привязку сессии к workspace. Идемпотентно по platform_session_id:
/// повторный ContextBound того же разговора лишь обновляет updated_at.
pub fn bind_session(platform_session_id: &str, cwd: &Path, updated_at: &str) -> std::io::Result<()> {
    let path = registry_path();
    let mut file = load_file(&path);
    match file.bindings.iter_mut().find(|b| b.platform_session_id == platform_session_id) {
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

/// Записать заголовок разговора — один раз, первым сообщением. Повторные вызовы
/// не затирают: заголовок — память о том, с чего разговор начался.
pub fn set_title_once(platform_session_id: &str, title: &str) -> std::io::Result<()> {
    let path = registry_path();
    let mut file = load_file(&path);
    let Some(binding) = file.bindings.iter_mut().find(|b| b.platform_session_id == platform_session_id) else {
        return Ok(());
    };
    if binding.title.is_none() {
        binding.title = Some(title.to_string());
        save_file(&path, &file)?;
    }
    Ok(())
}

/// Привязка конкретной платформенной сессии, если она велась на этом устройстве.
pub fn binding_for(platform_session_id: &str) -> Option<SessionBinding> {
    load_file(&registry_path())
        .bindings
        .into_iter()
        .find(|b| b.platform_session_id == platform_session_id)
}

/// Все привязки workspace — для фильтра session/list по cwd клиента.
pub fn bindings_for_cwd(cwd: &Path) -> Vec<SessionBinding> {
    load_file(&registry_path())
        .bindings
        .into_iter()
        .filter(|b| b.cwd == cwd)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Изоляция — канонический guard credentials: реестр живёт в том же state-dir,
    /// что и файл кредов, поэтому один механизм покрывает оба. Свой мьютекс здесь
    /// запрещён: два мьютекса на один process-wide env = гонка (и было падение).
    fn guard() -> std::sync::MutexGuard<'static, ()> {
        crate::auth_store::test_credentials_file_guard()
    }

    #[test]
    fn bind_and_read_roundtrip() {
        let _g = guard();
        bind_session("flow-a:ctx-1", Path::new("/work/project"), "2026-01-01T00:00:00Z").unwrap();
        let b = binding_for("flow-a:ctx-1").expect("binding must persist");
        assert_eq!(b.cwd, PathBuf::from("/work/project"));
        assert_eq!(binding_for("flow-a:ctx-absent"), None);
    }

    #[test]
    fn rebind_updates_in_place_without_duplicates() {
        let _g = guard();
        bind_session("flow-a:ctx-1", Path::new("/work/a"), "2026-01-01T00:00:00Z").unwrap();
        bind_session("flow-a:ctx-1", Path::new("/work/b"), "2026-01-02T00:00:00Z").unwrap();
        let all = bindings_for_cwd(Path::new("/work/b"));
        assert_eq!(all.len(), 1, "rebind must update, not duplicate");
        assert_eq!(all[0].updated_at, "2026-01-02T00:00:00Z");
        assert!(bindings_for_cwd(Path::new("/work/a")).is_empty(), "old cwd superseded");
    }

    #[test]
    fn cwd_filter_isolates_workspaces() {
        let _g = guard();
        bind_session("flow-a:ctx-1", Path::new("/work/a"), "2026-01-01T00:00:00Z").unwrap();
        bind_session("flow-a:ctx-2", Path::new("/work/b"), "2026-01-01T00:00:00Z").unwrap();
        assert_eq!(bindings_for_cwd(Path::new("/work/a")).len(), 1);
        assert_eq!(bindings_for_cwd(Path::new("/work/none")).len(), 0);
    }

    #[test]
    fn corrupted_file_reads_as_empty_not_panic() {
        let _g = guard();
        let path = registry_path();
        std::fs::create_dir_all(path.parent().unwrap()).ok();
        std::fs::write(&path, "{not json").unwrap();
        assert!(binding_for("flow-a:ctx-1").is_none(), "corruption must degrade to empty, never panic");
    }
}
