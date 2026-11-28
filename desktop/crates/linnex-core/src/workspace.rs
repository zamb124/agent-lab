//! Детект рабочей папки: ветка git, маркеры проекта, ОС и шелл по умолчанию.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkspaceInfo {
    pub path: String,
    pub os_platform: String,
    pub default_shell: String,
    pub git_branch: Option<String>,
    pub has_agents_md: bool,
}

pub fn workspace_info(path: &std::path::Path) -> WorkspaceInfo {
    WorkspaceInfo {
        path: path.to_string_lossy().to_string(),
        os_platform: std::env::consts::OS.to_string(),
        default_shell: if cfg!(windows) { "powershell" } else { "sh" }.to_string(),
        git_branch: read_git_branch(path),
        has_agents_md: path.join("AGENTS.md").exists(),
    }
}

pub fn read_git_branch(path: &std::path::Path) -> Option<String> {
    let head = std::fs::read_to_string(path.join(".git").join("HEAD")).ok()?;
    head.trim()
        .strip_prefix("ref: refs/heads/")
        .map(|s| s.to_string())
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
        let info = workspace_info(dir.path());
        assert!(info.has_agents_md);
        let expected_shell = if cfg!(windows) { "powershell" } else { "sh" };
        assert_eq!(info.default_shell, expected_shell);
        assert!(!info.os_platform.is_empty());
    }
}
