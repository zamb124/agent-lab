//! Вызовы, которые исполняет сама IDE: чтение и запись через её буферы, shell — в терминале IDE.
//!
//! Путь сначала проходит jail ядра: граница рабочей папки одна для любого исполнителя.
//! Чувствительные файлы к этому моменту уже подтверждены пользователем в волне ядра.

use std::time::Duration;

use agent_client_protocol as acp;
use linnex_core::contract::{LocalReadArgs, LocalShellArgs, LocalWriteArgs};
use linnex_core::local_tools::MAX_SHELL_OUTPUT_BYTES;
use linnex_core::os_sandbox::{self, ShellOutcome};
use linnex_core::platform_client::CancelFlag;
use linnex_core::WorkspaceJail;

use crate::client_tools::watch_cancel;

/// Исполнитель shell в `ShellOutcome`: терминал IDE, песочница ОС здесь не применяется.
const IDE_TERMINAL: &str = "ide-terminal";

pub struct IdeExecutor<'a> {
    pub client: &'a dyn acp::Client,
    pub session_id: &'a acp::SessionId,
    pub cancel: &'a CancelFlag,
}

enum TerminalEnd {
    Exited(acp::TerminalExitStatus),
    TimedOut,
    Cancelled,
}

impl IdeExecutor<'_> {
    pub async fn read(&self, jail: &WorkspaceJail, args: &LocalReadArgs) -> Result<String, String> {
        let path = jail
            .resolve(&args.path, true)
            .map_err(|err| err.to_string())?;
        let line = u32::try_from(args.offset)
            .map_err(|_| format!("local_read offset is out of range: {}", args.offset))?;
        let limit = u32::try_from(args.limit)
            .map_err(|_| format!("local_read limit is out of range: {}", args.limit))?;
        let request = acp::ReadTextFileRequest::new(self.session_id.clone(), path)
            .line(line)
            .limit(limit);
        let response = self
            .client
            .read_text_file(request)
            .await
            .map_err(|err| format!("IDE fs/read_text_file: {err}"))?;
        Ok(response.content)
    }

    pub async fn write(
        &self,
        jail: &WorkspaceJail,
        args: &LocalWriteArgs,
    ) -> Result<String, String> {
        let path = jail
            .resolve(&args.path, false)
            .map_err(|err| err.to_string())?;
        let request =
            acp::WriteTextFileRequest::new(self.session_id.clone(), path, args.content.clone());
        self.client
            .write_text_file(request)
            .await
            .map_err(|err| format!("IDE fs/write_text_file: {err}"))?;
        Ok(format!(
            "written {} bytes to {}",
            args.content.len(),
            args.path
        ))
    }

    /// Команда в терминале IDE: тот же shell и текст команды, что у песочницы ядра, и тот же
    /// формат результата. Таймаут и отмена хода убивают процесс — сирот на машине не остаётся.
    pub async fn shell(
        &self,
        jail: &WorkspaceJail,
        args: &LocalShellArgs,
    ) -> Result<String, String> {
        let cwd = jail
            .resolve(&args.workdir, true)
            .map_err(|err| err.to_string())?;
        if !cwd.is_dir() {
            return Err(format!("workdir is not a directory: {}", args.workdir));
        }
        let (program, mut program_args) = os_sandbox::shell_program();
        let program = program
            .to_str()
            .ok_or_else(|| format!("shell path is not valid unicode: {}", program.display()))?
            .to_string();
        program_args.push(os_sandbox::shell_command_text(&args.command));
        let output_limit = u64::try_from(MAX_SHELL_OUTPUT_BYTES)
            .map_err(|err| format!("shell output limit: {err}"))?;
        let created = self
            .client
            .create_terminal(
                acp::CreateTerminalRequest::new(self.session_id.clone(), program)
                    .args(program_args)
                    .cwd(cwd)
                    .output_byte_limit(output_limit),
            )
            .await
            .map_err(|err| format!("IDE terminal/create: {err}"))?;
        let terminal_id = created.terminal_id;
        let timeout = Duration::from_secs(args.timeout_seconds);

        let ended = self.wait_for_exit(&terminal_id, timeout).await;
        let stopped = match &ended {
            Ok(TerminalEnd::Exited(_)) => Ok(()),
            _ => self.kill(&terminal_id).await,
        };
        let output = self
            .client
            .terminal_output(acp::TerminalOutputRequest::new(
                self.session_id.clone(),
                terminal_id.clone(),
            ))
            .await
            .map_err(|err| format!("IDE terminal/output: {err}"));
        if let Err(err) = self
            .client
            .release_terminal(acp::ReleaseTerminalRequest::new(
                self.session_id.clone(),
                terminal_id,
            ))
            .await
        {
            tracing::warn!(%err, "IDE terminal/release failed: the terminal stays open in the IDE");
        }

        let ended = ended?;
        stopped?;
        let output = output?;
        let (exit_status, timed_out) = match ended {
            TerminalEnd::Exited(status) => (Some(status), false),
            TerminalEnd::TimedOut => (output.exit_status, true),
            TerminalEnd::Cancelled => (output.exit_status, false),
        };
        let outcome = ShellOutcome {
            exit_code: exit_status
                .and_then(|status| status.exit_code)
                .map(exit_code),
            stdout: output.output,
            stderr: String::new(),
            timed_out,
            sandbox: IDE_TERMINAL,
        };
        Ok(os_sandbox::format_shell_output(&outcome, timeout))
    }

    async fn wait_for_exit(
        &self,
        terminal_id: &acp::TerminalId,
        timeout: Duration,
    ) -> Result<TerminalEnd, String> {
        let wait = self
            .client
            .wait_for_terminal_exit(acp::WaitForTerminalExitRequest::new(
                self.session_id.clone(),
                terminal_id.clone(),
            ));
        tokio::select! {
            waited = tokio::time::timeout(timeout, wait) => match waited {
                Ok(Ok(response)) => Ok(TerminalEnd::Exited(response.exit_status)),
                Ok(Err(err)) => Err(format!("IDE terminal/wait_for_exit: {err}")),
                Err(_elapsed) => Ok(TerminalEnd::TimedOut),
            },
            () = watch_cancel(self.cancel) => Ok(TerminalEnd::Cancelled),
        }
    }

    async fn kill(&self, terminal_id: &acp::TerminalId) -> Result<(), String> {
        self.client
            .kill_terminal(acp::KillTerminalRequest::new(
                self.session_id.clone(),
                terminal_id.clone(),
            ))
            .await
            .map(|_| ())
            .map_err(|err| format!("IDE terminal/kill: {err}"))
    }
}

/// Код выхода терминала IDE (`u32`) в коде `ShellOutcome` (`i32`): коды NTSTATUS Windows больше
/// `i32::MAX` и становятся отрицательными — так же их отдаёт `ExitStatus::code()` std.
fn exit_code(code: u32) -> i32 {
    i32::from_ne_bytes(code.to_ne_bytes())
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;

    use super::*;

    /// Терминал и файлы IDE из сценария; `hang` — процесс не завершается сам.
    struct ScriptedIde {
        hang: bool,
        calls: RefCell<Vec<String>>,
    }

    impl ScriptedIde {
        fn new(hang: bool) -> Self {
            Self {
                hang,
                calls: RefCell::new(Vec::new()),
            }
        }

        fn log(&self, call: String) {
            self.calls.borrow_mut().push(call);
        }
    }

    #[async_trait::async_trait(?Send)]
    impl acp::Client for ScriptedIde {
        async fn request_permission(
            &self,
            _args: acp::RequestPermissionRequest,
        ) -> acp::Result<acp::RequestPermissionResponse> {
            Err(acp::Error::method_not_found())
        }

        async fn session_notification(&self, _args: acp::SessionNotification) -> acp::Result<()> {
            Ok(())
        }

        async fn write_text_file(
            &self,
            args: acp::WriteTextFileRequest,
        ) -> acp::Result<acp::WriteTextFileResponse> {
            self.log(format!("write {}", args.path.display()));
            Ok(acp::WriteTextFileResponse::new())
        }

        async fn create_terminal(
            &self,
            args: acp::CreateTerminalRequest,
        ) -> acp::Result<acp::CreateTerminalResponse> {
            self.log(format!("create {} {}", args.command, args.args.join(" ")));
            Ok(acp::CreateTerminalResponse::new("term-1"))
        }

        async fn wait_for_terminal_exit(
            &self,
            _args: acp::WaitForTerminalExitRequest,
        ) -> acp::Result<acp::WaitForTerminalExitResponse> {
            self.log("wait".into());
            if self.hang {
                std::future::pending::<()>().await;
            }
            Ok(acp::WaitForTerminalExitResponse::new(
                acp::TerminalExitStatus::new().exit_code(3),
            ))
        }

        async fn terminal_output(
            &self,
            _args: acp::TerminalOutputRequest,
        ) -> acp::Result<acp::TerminalOutputResponse> {
            self.log("output".into());
            Ok(acp::TerminalOutputResponse::new("built\n", false))
        }

        async fn kill_terminal(
            &self,
            _args: acp::KillTerminalRequest,
        ) -> acp::Result<acp::KillTerminalResponse> {
            self.log("kill".into());
            Ok(acp::KillTerminalResponse::new())
        }

        async fn release_terminal(
            &self,
            _args: acp::ReleaseTerminalRequest,
        ) -> acp::Result<acp::ReleaseTerminalResponse> {
            self.log("release".into());
            Ok(acp::ReleaseTerminalResponse::new())
        }
    }

    fn shell_args(command: &str, timeout_seconds: u64) -> LocalShellArgs {
        LocalShellArgs {
            command: command.into(),
            workdir: ".".into(),
            timeout_seconds,
            read_only: false,
        }
    }

    async fn run_shell(ide: &ScriptedIde, args: &LocalShellArgs) -> Result<String, String> {
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let session_id = acp::SessionId::new("acp-0");
        let cancel = CancelFlag::default();
        IdeExecutor {
            client: ide,
            session_id: &session_id,
            cancel: &cancel,
        }
        .shell(&jail, args)
        .await
    }

    #[tokio::test]
    async fn exited_command_formats_like_core_sandbox() {
        let ide = ScriptedIde::new(false);
        let output = run_shell(&ide, &shell_args("cargo build", 10))
            .await
            .unwrap();
        assert_eq!(output, "built\n\n[exit 3]");
        let calls = ide.calls.borrow();
        assert!(calls[0].contains("cargo build"), "{calls:?}");
        assert_eq!(calls[1..], ["wait", "output", "release"]);
    }

    #[tokio::test]
    async fn hung_command_is_killed_after_timeout() {
        let ide = ScriptedIde::new(true);
        let output = run_shell(&ide, &shell_args("read x", 1)).await.unwrap();
        assert!(output.contains("[timeout 1s"), "{output}");
        assert_eq!(
            ide.calls.borrow()[1..],
            ["wait", "kill", "output", "release"]
        );
    }

    #[tokio::test]
    async fn write_outside_workspace_never_reaches_ide() {
        let ide = ScriptedIde::new(false);
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let session_id = acp::SessionId::new("acp-0");
        let cancel = CancelFlag::default();
        let executor = IdeExecutor {
            client: &ide,
            session_id: &session_id,
            cancel: &cancel,
        };
        let escape = LocalWriteArgs {
            path: "../escape.txt".into(),
            content: "x".into(),
        };
        assert!(executor.write(&jail, &escape).await.is_err());
        assert!(ide.calls.borrow().is_empty());
        let inside = LocalWriteArgs {
            path: "notes/a.txt".into(),
            content: "hello".into(),
        };
        assert_eq!(
            executor.write(&jail, &inside).await.unwrap(),
            "written 5 bytes to notes/a.txt"
        );
        assert!(ide.calls.borrow()[0].ends_with("a.txt"));
    }

    #[test]
    fn windows_status_codes_keep_std_semantics() {
        assert_eq!(exit_code(0), 0);
        assert_eq!(exit_code(3), 3);
        assert_eq!(exit_code(0xC000_0005), -1_073_741_819);
    }
}
