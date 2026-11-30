//! Волна `local_*`: подтверждение, исполнение и исходы — одна реализация для окна и IDE-агента.
//!
//! Хост (окно или ACP) отвечает только за интерфейс: как спросить пользователя, как показать
//! ход вызова и какие вызовы исполнит сама IDE. Порядок, отмена, чувствительные файлы
//! и форма результата живут здесь.

use std::future::Future;

use serde::{Deserialize, Serialize};

use crate::brand;
use crate::contract::{ClientToolCallSpec, ClientToolOutcome, ClientToolResultItem, LocalToolArgs};
use crate::dispatch::{self, Preview, ToolOutput};
use crate::file_transfer::FileTransferClient;
use crate::permission::{self, PermissionMode};
use crate::workspace_jail::WorkspaceJail;

/// Ответ пользователя на карточку подтверждения.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub enum ApprovalDecision {
    Approve,
    /// Разрешить и больше не спрашивать до конца сессии приложения.
    ApproveAlways,
    Reject,
}

/// Исход ожидания: решение или отмена хода, пока карточка висела.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Approval {
    Decided(ApprovalDecision),
    Cancelled,
}

/// Карточка подтверждения: что вызывается и, для записи, как изменится файл.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct ApprovalRequest {
    pub tool_call_id: String,
    pub name: String,
    #[cfg_attr(test, ts(type = "Record<string, unknown>"))]
    pub arguments: serde_json::Map<String, serde_json::Value>,
    pub preview: Option<Preview>,
}

pub trait WaveHost {
    fn permission_mode(&self) -> PermissionMode;

    fn set_permission_mode(&self, mode: PermissionMode);

    fn approve(&self, request: &ApprovalRequest) -> impl Future<Output = Result<Approval, String>>;

    /// Вызов, который исполняет сам клиент (терминал и файлы IDE); `None` — исполняет ядро.
    fn delegate(
        &self,
        _jail: &WorkspaceJail,
        _args: &LocalToolArgs,
    ) -> impl Future<Output = Option<Result<String, String>>> {
        std::future::ready(None)
    }

    /// Пользователь отменил ход: оставшиеся вызовы волны закрываются отменой.
    fn is_cancelled(&self) -> bool {
        false
    }

    fn on_started(
        &self,
        _call: &ClientToolCallSpec,
        _preview: Option<&Preview>,
    ) -> impl Future<Output = ()> {
        std::future::ready(())
    }

    fn on_finished(
        &self,
        _call: &ClientToolCallSpec,
        _result: &ClientToolResultItem,
    ) -> impl Future<Output = ()> {
        std::future::ready(())
    }
}

/// Результат на каждый вызов волны в её порядке; без рабочей папки вызовы получают ошибку.
pub async fn execute_wave<H: WaveHost>(
    host: &H,
    workspace: Option<&WorkspaceJail>,
    transfer: Option<&FileTransferClient>,
    calls: &[ClientToolCallSpec],
) -> Vec<ClientToolResultItem> {
    let mut results = Vec::with_capacity(calls.len());
    for (index, call) in calls.iter().enumerate() {
        if host.is_cancelled() {
            results.extend(calls[index..].iter().map(cancelled));
            break;
        }
        let result = execute_call(host, workspace, transfer, call).await;
        let stop = result.outcome == ClientToolOutcome::Cancelled;
        results.push(result);
        if stop {
            results.extend(calls[index + 1..].iter().map(cancelled));
            break;
        }
    }
    results
}

async fn execute_call<H: WaveHost>(
    host: &H,
    workspace: Option<&WorkspaceJail>,
    transfer: Option<&FileTransferClient>,
    call: &ClientToolCallSpec,
) -> ClientToolResultItem {
    let args = match LocalToolArgs::parse(&call.name, &call.arguments) {
        Ok(args) => args,
        Err(message) => return error(call, message),
    };
    let Some(jail) = workspace else {
        return error(
            call,
            format!(
                "workspace folder is not selected: ask the user to choose a folder in {}",
                brand::PRODUCT_NAME
            ),
        );
    };
    let preview = match dispatch::preview(jail, &args) {
        Ok(preview) => preview,
        Err(err) => return error(call, err.to_string()),
    };
    let needs_confirmation =
        permission::requires_confirmation(args.confirmation_floor(), host.permission_mode())
            || dispatch::touches_sensitive(jail, &args);
    if needs_confirmation {
        let request = ApprovalRequest {
            tool_call_id: call.tool_call_id.clone(),
            name: call.name.clone(),
            arguments: call.arguments.clone(),
            preview: preview.clone(),
        };
        match host.approve(&request).await {
            Ok(Approval::Decided(ApprovalDecision::Approve)) => {}
            Ok(Approval::Decided(ApprovalDecision::ApproveAlways)) => {
                host.set_permission_mode(PermissionMode::AllowAll);
            }
            Ok(Approval::Decided(ApprovalDecision::Reject)) => return rejected(call),
            Ok(Approval::Cancelled) => return cancelled(call),
            Err(message) => return error(call, format!("approval failed: {message}")),
        }
    }

    host.on_started(call, preview.as_ref()).await;
    let executed = match host.delegate(jail, &args).await {
        Some(delegated) => delegated.map(|output| ToolOutput {
            output,
            files: vec![],
        }),
        None => dispatch::execute(jail, transfer, &args, needs_confirmation)
            .await
            .map_err(|err| err.to_string()),
    };
    // Отмена во время исполнения перекрывает исход: частичный вывод прерванной операции — шум для агента.
    let result = if host.is_cancelled() {
        cancelled(call)
    } else {
        match executed {
            Ok(output) => ClientToolResultItem {
                tool_call_id: call.tool_call_id.clone(),
                outcome: ClientToolOutcome::Ok,
                output: output.output,
                files: output.files,
            },
            Err(message) => error(call, message),
        }
    };
    host.on_finished(call, &result).await;
    result
}

fn error(call: &ClientToolCallSpec, message: String) -> ClientToolResultItem {
    ClientToolResultItem {
        tool_call_id: call.tool_call_id.clone(),
        outcome: ClientToolOutcome::Error,
        output: message,
        files: vec![],
    }
}

fn rejected(call: &ClientToolCallSpec) -> ClientToolResultItem {
    ClientToolResultItem {
        tool_call_id: call.tool_call_id.clone(),
        outcome: ClientToolOutcome::Rejected,
        output: String::new(),
        files: vec![],
    }
}

fn cancelled(call: &ClientToolCallSpec) -> ClientToolResultItem {
    ClientToolResultItem {
        tool_call_id: call.tool_call_id.clone(),
        outcome: ClientToolOutcome::Cancelled,
        output: String::new(),
        files: vec![],
    }
}

#[cfg(test)]
mod tests {
    use std::cell::{Cell, RefCell};

    use super::*;

    struct ScriptedHost {
        mode: Cell<PermissionMode>,
        answers: RefCell<Vec<Result<Approval, String>>>,
        asked: RefCell<Vec<ApprovalRequest>>,
        cancelled: Cell<bool>,
    }

    impl ScriptedHost {
        fn new(mode: PermissionMode, answers: Vec<Result<Approval, String>>) -> Self {
            Self {
                mode: Cell::new(mode),
                answers: RefCell::new(answers),
                asked: RefCell::new(vec![]),
                cancelled: Cell::new(false),
            }
        }
    }

    impl WaveHost for ScriptedHost {
        fn permission_mode(&self) -> PermissionMode {
            self.mode.get()
        }

        fn set_permission_mode(&self, mode: PermissionMode) {
            self.mode.set(mode);
        }

        async fn approve(&self, request: &ApprovalRequest) -> Result<Approval, String> {
            self.asked.borrow_mut().push(request.clone());
            self.answers.borrow_mut().remove(0)
        }

        fn is_cancelled(&self) -> bool {
            self.cancelled.get()
        }
    }

    fn call(id: &str, name: &str, arguments: serde_json::Value) -> ClientToolCallSpec {
        ClientToolCallSpec {
            tool_call_id: id.into(),
            name: name.into(),
            arguments: arguments.as_object().unwrap().clone(),
            node_id: "node".into(),
        }
    }

    fn workspace() -> (tempfile::TempDir, WorkspaceJail) {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("a.txt"), "one\n").unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        (dir, jail)
    }

    #[tokio::test]
    async fn read_runs_without_card_and_write_asks() {
        let (dir, jail) = workspace();
        let host = ScriptedHost::new(
            PermissionMode::Ask,
            vec![Ok(Approval::Decided(ApprovalDecision::Approve))],
        );
        let calls = vec![
            call("1", "local_read", serde_json::json!({"path": "a.txt"})),
            call(
                "2",
                "local_write",
                serde_json::json!({"path": "b.txt", "content": "new"}),
            ),
        ];
        let results = execute_wave(&host, Some(&jail), None, &calls).await;
        assert_eq!(results[0].outcome, ClientToolOutcome::Ok);
        assert_eq!(results[1].outcome, ClientToolOutcome::Ok);
        assert_eq!(host.asked.borrow().len(), 1);
        assert!(host.asked.borrow()[0].preview.is_some());
        assert_eq!(
            std::fs::read_to_string(dir.path().join("b.txt")).unwrap(),
            "new"
        );
    }

    #[tokio::test]
    async fn reject_and_always_change_flow() {
        let (_dir, jail) = workspace();
        let host = ScriptedHost::new(
            PermissionMode::Ask,
            vec![
                Ok(Approval::Decided(ApprovalDecision::Reject)),
                Ok(Approval::Decided(ApprovalDecision::ApproveAlways)),
            ],
        );
        let calls = vec![
            call("1", "local_mkdir", serde_json::json!({"path": "x"})),
            call("2", "local_mkdir", serde_json::json!({"path": "y"})),
            call("3", "local_mkdir", serde_json::json!({"path": "z"})),
        ];
        let results = execute_wave(&host, Some(&jail), None, &calls).await;
        let outcomes: Vec<_> = results.iter().map(|r| r.outcome).collect();
        assert_eq!(
            outcomes,
            vec![
                ClientToolOutcome::Rejected,
                ClientToolOutcome::Ok,
                ClientToolOutcome::Ok
            ]
        );
        assert_eq!(host.mode.get(), PermissionMode::AllowAll);
        assert_eq!(host.asked.borrow().len(), 2);
    }

    #[tokio::test]
    async fn sensitive_read_asks_even_when_allow_all() {
        let (dir, jail) = workspace();
        std::fs::write(dir.path().join(".env"), "SECRET=1").unwrap();
        let host = ScriptedHost::new(
            PermissionMode::AllowAll,
            vec![Ok(Approval::Decided(ApprovalDecision::Approve))],
        );
        let calls = vec![call("1", "local_read", serde_json::json!({"path": ".env"}))];
        let results = execute_wave(&host, Some(&jail), None, &calls).await;
        assert_eq!(results[0].outcome, ClientToolOutcome::Ok);
        assert!(results[0].output.contains("SECRET=1"));
        assert_eq!(host.asked.borrow().len(), 1);
    }

    #[tokio::test]
    async fn cancellation_closes_rest_of_wave() {
        let (_dir, jail) = workspace();
        let host = ScriptedHost::new(PermissionMode::Ask, vec![Ok(Approval::Cancelled)]);
        let calls = vec![
            call(
                "1",
                "local_write",
                serde_json::json!({"path": "b.txt", "content": "x"}),
            ),
            call("2", "local_read", serde_json::json!({"path": "a.txt"})),
        ];
        let results = execute_wave(&host, Some(&jail), None, &calls).await;
        assert!(results
            .iter()
            .all(|r| r.outcome == ClientToolOutcome::Cancelled && r.output.is_empty()));
        assert_eq!(results.len(), 2);
    }

    #[tokio::test]
    async fn missing_workspace_and_bad_arguments_are_errors() {
        let host = ScriptedHost::new(PermissionMode::Ask, vec![]);
        let calls = vec![
            call("1", "local_read", serde_json::json!({"path": "a.txt"})),
            call("2", "local_nope", serde_json::json!({})),
        ];
        let results = execute_wave(&host, None, None, &calls).await;
        assert_eq!(results[0].outcome, ClientToolOutcome::Error);
        assert!(results[0]
            .output
            .contains("workspace folder is not selected"));
        assert_eq!(results[1].outcome, ClientToolOutcome::Error);
    }
}
