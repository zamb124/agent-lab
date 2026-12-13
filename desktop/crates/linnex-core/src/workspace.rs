//! Паспорт рабочей папки: имена полей совпадают с переменными flow, окно передаёт его как есть.

use std::path::Path;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct WorkspaceInfo {
    pub workspace_folder: String,
    pub revision: String,
    pub os_platform: String,
    pub default_shell: String,
    pub git_branch: Option<String>,
    pub has_git: bool,
    pub workspace_has_agents_md: bool,
}

pub fn workspace_info(path: &Path, revision: String) -> WorkspaceInfo {
    WorkspaceInfo {
        revision,
        workspace_folder: path.to_string_lossy().to_string(),
        os_platform: std::env::consts::OS.to_string(),
        default_shell: if cfg!(windows) { "powershell" } else { "sh" }.to_string(),
        git_branch: read_git_branch(path),
        has_git: path.join(".git").exists(),
        workspace_has_agents_md: path.join("AGENTS.md").exists(),
    }
}

/// Ветка из `.git/HEAD`; папка без git и detached HEAD — веток нет.
fn read_git_branch(path: &Path) -> Option<String> {
    let head = std::fs::read_to_string(path.join(".git").join("HEAD")).ok()?;
    head.trim()
        .strip_prefix("ref: refs/heads/")
        .map(str::to_string)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn git_branch_read() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::create_dir_all(dir.path().join(".git")).unwrap();
        std::fs::write(dir.path().join(".git/HEAD"), "ref: refs/heads/main\n").unwrap();
        assert_eq!(read_git_branch(dir.path()), Some("main".to_string()));
    }

    #[test]
    fn workspace_info_detects_shell_and_agents_md() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("AGENTS.md"), "# test").unwrap();
        let info = workspace_info(dir.path(), "test".into());
        assert!(info.workspace_has_agents_md);
        let expected_shell = if cfg!(windows) { "powershell" } else { "sh" };
        assert_eq!(info.default_shell, expected_shell);
        assert!(!info.os_platform.is_empty());
    }
}
