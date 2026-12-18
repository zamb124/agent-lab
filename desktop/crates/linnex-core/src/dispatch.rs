//! Один вызов `local_*`: типизированные аргументы контракта → исполнитель ядра.

use std::time::Duration;

use serde::Serialize;

use crate::cancellation::CancelFlag;
use crate::contract::{FileRef, LocalShellArgs, LocalToolArgs};
use crate::file_transfer::FileTransferClient;
use crate::local_tools::{self, GrepQuery, ToolError};
use crate::os_sandbox::{self, ShellRequest};
use crate::workspace_jail::WorkspaceJail;

/// Вывод для агента и файлы, поднятые в платформу.
#[derive(Debug, Clone, PartialEq)]
pub struct ToolOutput {
    pub output: String,
    pub files: Vec<FileRef>,
}

/// Изменение файла для карточки подтверждения: окно показывает diff, IDE — старый и новый текст.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct Preview {
    pub path: String,
    pub old_text: Option<String>,
    pub new_text: String,
    pub unified_diff: String,
}

/// Превью пишущего вызова; ошибка вычисления — ошибка самого вызова, подтверждать нечего.
pub fn preview(jail: &WorkspaceJail, args: &LocalToolArgs) -> Result<Option<Preview>, ToolError> {
    match args {
        LocalToolArgs::LocalWrite(write) => {
            let plan = local_tools::compute_write(jail, &write.path, &write.content, true)?;
            let old = plan.old_text.as_deref().unwrap_or_default();
            Ok(Some(Preview {
                path: write.path.clone(),
                unified_diff: local_tools::unified_diff(old, &plan.new_text, &write.path),
                old_text: plan.old_text,
                new_text: plan.new_text,
            }))
        }
        LocalToolArgs::LocalEdit(edit) => {
            let plan = local_tools::compute_edit(
                jail,
                &edit.path,
                &edit.search_text,
                &edit.replacement_text,
                edit.replace_all,
                true,
            )?;
            Ok(Some(Preview {
                path: edit.path.clone(),
                unified_diff: local_tools::unified_diff(
                    &plan.old_text,
                    &plan.final_text,
                    &edit.path,
                ),
                old_text: Some(plan.old_text),
                new_text: plan.final_text,
            }))
        }
        LocalToolArgs::LocalShell(shell) => {
            os_sandbox::check_shell_mode(shell.read_only)
                .map_err(|err| ToolError::Message(err.to_string()))?;
            Ok(None)
        }
        _ => Ok(None),
    }
}

/// Вызов касается чувствительного файла (`.env*`, ключи, сертификаты) — нужен явный ответ пользователя.
pub fn touches_sensitive(jail: &WorkspaceJail, args: &LocalToolArgs) -> bool {
    let paths: Vec<&str> = match args {
        LocalToolArgs::LocalRead(call) => vec![&call.path],
        LocalToolArgs::LocalWrite(call) => vec![&call.path],
        LocalToolArgs::LocalEdit(call) => vec![&call.path],
        LocalToolArgs::LocalMove(call) => vec![&call.from, &call.to],
        LocalToolArgs::LocalDelete(call) => vec![&call.path],
        LocalToolArgs::LocalUploadFile(call) => vec![&call.path],
        LocalToolArgs::LocalDownloadFile(call) => vec![&call.path],
        LocalToolArgs::LocalGlob(_)
        | LocalToolArgs::LocalGrep(_)
        | LocalToolArgs::LocalListDir(_)
        | LocalToolArgs::LocalMkdir(_)
        | LocalToolArgs::LocalShell(_) => vec![],
    };
    paths.into_iter().any(|path| {
        jail.resolve(path, false)
            .is_ok_and(|resolved| jail.is_sensitive(&resolved))
    })
}

/// Исполнение вызова; `confirmed` — пользователь подтвердил его, включая чувствительные файлы.
pub async fn execute(
    jail: &WorkspaceJail,
    transfer: Option<&FileTransferClient>,
    args: &LocalToolArgs,
    confirmed: bool,
    upload_hash: Option<&str>,
    cancel: CancelFlag,
) -> Result<ToolOutput, ToolError> {
    match args {
        LocalToolArgs::LocalUploadFile(upload) => {
            let file_ref = require_transfer(transfer)?
                .upload_file(
                    jail,
                    &upload.path,
                    confirmed,
                    upload_hash.ok_or_else(|| {
                        ToolError::Message("upload requires file approval".into())
                    })?,
                    &cancel,
                )
                .await?;
            let file_id = file_ref.file_id.clone().ok_or_else(|| {
                ToolError::Message("platform returned FileRef without file_id".into())
            })?;
            Ok(ToolOutput {
                output: format!("uploaded {} → file_id {file_id}", upload.path),
                files: vec![file_ref],
            })
        }
        LocalToolArgs::LocalDownloadFile(download) => {
            require_transfer(transfer)?
                .download_file(jail, &download.file_id, &download.path, confirmed, &cancel)
                .await?;
            Ok(ToolOutput {
                output: format!("downloaded {} → {}", download.file_id, download.path),
                files: vec![],
            })
        }
        _ => {
            let jail = jail.clone();
            let args = args.clone();
            let output = tokio::task::spawn_blocking(move || {
                execute_blocking(&jail, &args, confirmed, &cancel)
            })
            .await
            .map_err(|err| ToolError::Message(format!("tool task failed: {err}")))??;
            Ok(ToolOutput {
                output,
                files: vec![],
            })
        }
    }
}

fn require_transfer(
    transfer: Option<&FileTransferClient>,
) -> Result<&FileTransferClient, ToolError> {
    transfer
        .ok_or_else(|| ToolError::Message("file transfer needs an active platform session".into()))
}

fn execute_blocking(
    jail: &WorkspaceJail,
    args: &LocalToolArgs,
    confirmed: bool,
    cancel: &CancelFlag,
) -> Result<String, ToolError> {
    cancel.check()?;
    match args {
        LocalToolArgs::LocalRead(read) => {
            local_tools::execute_read(jail, &read.path, read.offset, read.limit, confirmed)
        }
        LocalToolArgs::LocalWrite(write) => {
            local_tools::execute_write(jail, &write.path, &write.content, confirmed)
        }
        LocalToolArgs::LocalEdit(edit) => local_tools::execute_edit(
            jail,
            &edit.path,
            &edit.search_text,
            &edit.replacement_text,
            edit.replace_all,
            confirmed,
        ),
        LocalToolArgs::LocalGlob(glob) => {
            local_tools::execute_glob(jail, &glob.path, &glob.pattern)
        }
        LocalToolArgs::LocalGrep(grep) => local_tools::execute_grep(
            jail,
            &GrepQuery {
                path: &grep.path,
                pattern: &grep.pattern,
                glob_pattern: grep.glob_pattern.as_deref(),
                case_insensitive: grep.case_insensitive,
                context_lines: grep.context_lines,
                max_results: grep.max_results,
            },
        ),
        LocalToolArgs::LocalListDir(list) => {
            local_tools::execute_list_dir(jail, &list.path, list.depth, list.include_hidden)
        }
        LocalToolArgs::LocalMove(moved) => {
            local_tools::execute_move(jail, &moved.from, &moved.to, confirmed)
        }
        LocalToolArgs::LocalDelete(delete) => {
            local_tools::execute_delete(jail, &delete.path, delete.recursive, confirmed)
        }
        LocalToolArgs::LocalMkdir(mkdir) => local_tools::execute_mkdir(jail, &mkdir.path),
        LocalToolArgs::LocalShell(shell) => execute_shell(jail, shell, cancel),
        LocalToolArgs::LocalUploadFile(_) | LocalToolArgs::LocalDownloadFile(_) => Err(
            ToolError::Message("file transfer runs on the async path".into()),
        ),
    }
}

fn execute_shell(
    jail: &WorkspaceJail,
    shell: &LocalShellArgs,
    cancel: &CancelFlag,
) -> Result<String, ToolError> {
    let cwd = jail.resolve(&shell.workdir, true)?;
    if !cwd.is_dir() {
        return Err(ToolError::Message(format!(
            "workdir is not a directory: {}",
            shell.workdir
        )));
    }
    let timeout = Duration::from_secs(shell.timeout_seconds);
    let outcome = os_sandbox::run_shell(&ShellRequest {
        command: &shell.command,
        cwd: &cwd,
        workspace_root: jail.root(),
        read_only: shell.read_only,
        cancel: Some(cancel),
        timeout,
    })
    .map_err(|err| ToolError::Message(err.to_string()))?;
    Ok(os_sandbox::format_shell_output(&outcome, timeout))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(name: &str, json: serde_json::Value) -> LocalToolArgs {
        LocalToolArgs::parse(name, json.as_object().unwrap()).unwrap()
    }

    #[test]
    fn unknown_tool_and_extra_fields_rejected() {
        let empty = serde_json::Map::new();
        assert!(LocalToolArgs::parse("local_nope", &empty).is_err());
        let extra = serde_json::json!({"path": "a", "offset": 1, "limit": 2, "evil": true});
        assert!(LocalToolArgs::parse("local_read", extra.as_object().unwrap()).is_err());
    }

    #[test]
    fn server_defaults_apply_to_omitted_fields() {
        match args("local_read", serde_json::json!({"path": "a.txt"})) {
            LocalToolArgs::LocalRead(read) => {
                assert_eq!((read.offset, read.limit), (1, 400));
            }
            other => panic!("unexpected {other:?}"),
        }
    }

    #[tokio::test]
    async fn read_and_shell_execute() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("a.txt"), "hello").unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let read = execute(
            &jail,
            None,
            &args("local_read", serde_json::json!({"path": "a.txt"})),
            false,
            None,
            CancelFlag::default(),
        )
        .await
        .unwrap();
        assert!(read.output.contains("hello"));
        let shell = args(
            "local_shell",
            serde_json::json!({"command": "echo dispatch-ok", "read_only": !cfg!(windows)}),
        );
        let out = execute(&jail, None, &shell, true, None, CancelFlag::default())
            .await
            .unwrap();
        assert!(out.output.contains("dispatch-ok"), "{}", out.output);
        assert!(out.output.contains("[exit 0]"));
    }

    #[tokio::test]
    async fn transfer_without_session_is_an_error() {
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let upload = args("local_upload_file", serde_json::json!({"path": "a.txt"}));
        assert!(
            execute(&jail, None, &upload, true, None, CancelFlag::default())
                .await
                .is_err()
        );
    }

    #[test]
    fn preview_shows_edit_and_sensitive_detection() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("a.txt"), "one\ntwo\n").unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let edit = args(
            "local_edit",
            serde_json::json!({"path": "a.txt", "search_text": "two", "replacement_text": "TWO"}),
        );
        let preview = preview(&jail, &edit).unwrap().unwrap();
        assert!(preview.unified_diff.contains("+TWO"));
        assert_eq!(preview.old_text.as_deref(), Some("one\ntwo\n"));
        let env = args("local_read", serde_json::json!({"path": ".env"}));
        assert!(touches_sensitive(&jail, &env));
        assert!(!touches_sensitive(
            &jail,
            &args("local_read", serde_json::json!({"path": "a.txt"}))
        ));
    }
}
