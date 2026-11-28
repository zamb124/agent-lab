//! Диспетчер локальных инструментов: маппинг JSON-вызовов на исполнение в workspace jail,
//! wire-типы обмена с поверхностями, preview-диффы для карточек подтверждения.
//! Чистая логика без UI — единая для компаньона и linnex-agent (ACP).

use std::time::Duration;

use serde::{Deserialize, Serialize};

use crate::local_tools;
use crate::local_tools::{
    execute_delete, execute_edit, execute_glob, execute_grep, execute_list_dir, execute_mkdir,
    execute_move, execute_read, execute_write, GrepOutputMode, LineEnding,
};
use crate::os_sandbox;
use crate::workspace_jail::WorkspaceJail;

/// Пользователь отклонил подтверждение действия в карточке: закрываем вызов отменой,
/// чтобы LLM поняла — действие не выполнено по воле пользователя, и не повторяла его вслепую.
pub const CLIENT_TOOL_USER_REJECTED_CONTENT: &str =
    "[cancelled] Пользователь отклонил выполнение действия на своём компьютере. Не повторяй вызов без явной просьбы пользователя.";

/// Wire-паритет с core/a2a/client_tools.py CLIENT_TOOL_USER_CANCELLED_CONTENT:
/// синтетический результат на каждый вызов прерванной волны — LLM обязана
/// видеть tool_result на каждый tool_call, волна не зависает сервером.
pub const CLIENT_TOOL_USER_CANCELLED_CONTENT: &str =
    "[cancelled] Выполнение на компьютере пользователя отменено: пользователь продолжил диалог текстом вместо ожидания локальных инструментов.";

// ---------- Wire-типы IPC ----------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkspaceInfo {
    pub path: String,
    pub os_platform: String,
    pub default_shell: String,
    pub git_branch: Option<String>,
    pub has_agents_md: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LocalToolCallWire {
    pub tool_call_id: String,
    pub name: String,
    pub arguments: serde_json::Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LocalToolResultWire {
    pub tool_call_id: String,
    pub content: String,
    pub is_error: bool,
    pub files: Vec<serde_json::Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApprovalRequestWire {
    pub tool_call_id: String,
    pub name: String,
    pub arguments: serde_json::Value,
    pub diff: Option<String>,
    pub command: Option<String>,
}

pub fn arg_str(args: &serde_json::Value, key: &str) -> Result<String, String> {
    args.get(key)
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .ok_or_else(|| format!("missing string argument: {key}"))
}

pub fn arg_usize(args: &serde_json::Value, key: &str, default: usize) -> usize {
    args.get(key)
        .and_then(|v| v.as_u64())
        .map(|v| v as usize)
        .unwrap_or(default)
}

pub fn arg_bool(args: &serde_json::Value, key: &str) -> bool {
    args.get(key).and_then(|v| v.as_bool()).unwrap_or(false)
}

// ---------- Диспетчер локальных инструментов ----------

pub fn execute_one(
    jail: &WorkspaceJail,
    name: &str,
    args: &serde_json::Value,
) -> Result<String, String> {
    let sensitive_confirmed = arg_bool(args, "user_confirmed_sensitive");
    match name {
        "local_read" => {
            let path = arg_str(args, "path")?;
            let offset = arg_usize(args, "offset", 0);
            let limit = arg_usize(args, "limit", 0);
            execute_read(jail, &path, offset, limit, sensitive_confirmed)
                .map(|o| o.content)
                .map_err(|e| e.to_string())
        }
        "local_write" => {
            let path = arg_str(args, "path")?;
            let content = arg_str(args, "content")?;
            execute_write(
                jail,
                &path,
                &content,
                LineEnding::Preserve,
                sensitive_confirmed,
            )
            .map(|o| o.content)
            .map_err(|e| e.to_string())
        }
        "local_edit" => {
            let path = arg_str(args, "path")?;
            let old = arg_str(args, "old_string")?;
            let new = arg_str(args, "new_string")?;
            execute_edit(
                jail,
                &path,
                &old,
                &new,
                arg_bool(args, "replace_all"),
                sensitive_confirmed,
            )
            .map(|o| o.content)
            .map_err(|e| e.to_string())
        }
        "local_list_dir" => {
            let path = arg_str(args, "path").unwrap_or_else(|_| ".".into());
            let depth = arg_usize(args, "depth", 2);
            execute_list_dir(jail, &path, depth, arg_bool(args, "include_hidden"))
                .map(|o| o.content)
                .map_err(|e| e.to_string())
        }
        "local_glob" => {
            let pattern = arg_str(args, "pattern")?;
            let limit = arg_usize(args, "limit", 100);
            execute_glob(jail, &pattern, limit)
                .map(|o| o.content)
                .map_err(|e| e.to_string())
        }
        "local_grep" => {
            let pattern = arg_str(args, "pattern")?;
            let include = args.get("include_glob").and_then(|v| v.as_str());
            let mode = match args
                .get("output_mode")
                .and_then(|v| v.as_str())
                .unwrap_or("files_with_matches")
            {
                "content" => GrepOutputMode::Content,
                "count" => GrepOutputMode::Count,
                _ => GrepOutputMode::FilesWithMatches,
            };
            let context = arg_usize(args, "context_lines", 0);
            let limit = arg_usize(args, "limit", 100);
            execute_grep(
                jail,
                &pattern,
                include,
                mode,
                arg_bool(args, "case_insensitive"),
                context,
                limit,
            )
            .map(|o| o.content)
            .map_err(|e| e.to_string())
        }
        "local_move" => {
            let from = arg_str(args, "from")?;
            let to = arg_str(args, "to")?;
            execute_move(jail, &from, &to, sensitive_confirmed)
                .map(|o| o.content)
                .map_err(|e| e.to_string())
        }
        "local_delete" => {
            let path = arg_str(args, "path")?;
            execute_delete(
                jail,
                &path,
                arg_bool(args, "recursive"),
                sensitive_confirmed,
            )
            .map(|o| o.content)
            .map_err(|e| e.to_string())
        }
        "local_mkdir" => {
            let path = arg_str(args, "path")?;
            execute_mkdir(jail, &path)
                .map(|o| o.content)
                .map_err(|e| e.to_string())
        }
        "local_shell" => {
            let command = arg_str(args, "command")?;
            let timeout_secs = arg_usize(args, "timeout_seconds", 60).clamp(1, 600);
            os_sandbox::run_shell(
                &command,
                jail.root(),
                os_sandbox::ShellKind::Auto,
                Duration::from_secs(timeout_secs as u64),
            )
            .map(|outcome| {
                let mut text = String::new();
                if !outcome.stdout.is_empty() {
                    text.push_str(&outcome.stdout);
                }
                if !outcome.stderr.is_empty() {
                    if !text.is_empty() {
                        text.push('\n');
                    }
                    text.push_str("[stderr]\n");
                    text.push_str(&outcome.stderr);
                }
                if outcome.timed_out {
                    text.push_str(&format!(
                        "\n[timeout {}s: процесс и дерево убиты]",
                        timeout_secs
                    ));
                }
                if text.is_empty() {
                    text = format!("[exit {}]", outcome.exit_code);
                } else {
                    text.push_str(&format!("\n[exit {}]", outcome.exit_code));
                }
                text
            })
            .map_err(|e| e.to_string())
        }
        other => Err(format!("unknown local tool: {other}")),
    }
}

/// Диффы для пишущих операций — вычисляются до исполнения для карточки подтверждения.
pub fn preview_diff(jail: &WorkspaceJail, name: &str, args: &serde_json::Value) -> Option<String> {
    match name {
        "local_write" => {
            let path = arg_str(args, "path").ok()?;
            let content = arg_str(args, "content").ok()?;
            let resolved = jail.resolve(&path, false).ok()?;
            let old = if resolved.exists() {
                local_tools::decode_text(&std::fs::read(&resolved).ok()?)
            } else {
                String::new()
            };
            Some(local_tools::unified_diff(&old, &content, &path))
        }
        "local_edit" => {
            let path = arg_str(args, "path").ok()?;
            let old_string = arg_str(args, "old_string").ok()?;
            let new_string = arg_str(args, "new_string").ok()?;
            let resolved = jail.resolve(&path, true).ok()?;
            let old_text = local_tools::decode_text(&std::fs::read(&resolved).ok()?);
            let replaced = old_text.replacen(&old_string, &new_string, 1);
            Some(local_tools::unified_diff(&old_text, &replaced, &path))
        }
        _ => None,
    }
}



#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_tool_is_error() {
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let err = execute_one(&jail, "local_hack", &serde_json::json!({})).unwrap_err();
        assert!(err.contains("unknown local tool"));
    }

    #[test]
    fn dispatch_read_through_json() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("t.txt"), "content-line").unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let out = execute_one(&jail, "local_read", &serde_json::json!({"path": "t.txt"})).unwrap();
        assert!(out.contains("content-line"));
    }

    #[test]
    fn dispatch_shell_through_json() {
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let out = execute_one(
            &jail,
            "local_shell",
            &serde_json::json!({"command": "echo dispatch-ok"}),
        )
        .unwrap();
        assert!(out.contains("dispatch-ok"));
    }

    #[test]
    fn preview_diff_for_write() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("f.txt"), "old\n").unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let diff = preview_diff(
            &jail,
            "local_write",
            &serde_json::json!({
                "path": "f.txt", "content": "new\n"
            }),
        )
        .unwrap();
        assert!(diff.contains("-old"));
        assert!(diff.contains("+new"));
    }
}
