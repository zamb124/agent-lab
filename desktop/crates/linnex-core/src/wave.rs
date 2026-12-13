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
use crate::execution::{ApprovalOrigin, Execution};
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
    pub approval_id: String,
    pub origin: Option<ApprovalOrigin>,
    pub tool_call_id: String,
    pub name: String,
    #[cfg_attr(test, ts(type = "Record<string, unknown>"))]
    pub arguments: serde_json::Map<String, serde_json::Value>,
    pub preview: Option<Preview>,
}

pub trait WaveHost {
    fn permission_mode(&self, _revision: Option<&str>) -> PermissionMode;

    fn set_permission_mode(&self, _revision: Option<&str>, mode: PermissionMode);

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
    execution: Option<&Execution>,
) -> Vec<ClientToolResultItem> {
    let mut results = Vec::with_capacity(calls.len());
    for (index, call) in calls.iter().enumerate() {
        if host.is_cancelled() {
            results.extend(calls[index..].iter().map(cancelled));
            break;
        }
        let result = execute_call(host, workspace, transfer, call, execution).await;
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
    execution: Option<&Execution>,
) -> ClientToolResultItem {
    let receipt = match execution.map(|task| task.receipt(call)).transpose() {
        Ok(receipt) => receipt,
        Err(err) => return error(call, err.to_string()),
    };
    if let Some(ticket) = &receipt {
        match ticket.recover() {
            Ok(Some(previous)) => return previous,
            Ok(None) => {}
            Err(err) => return error(call, err.to_string()),
        }
    }
    let revision = execution.and_then(Execution::revision);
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
    let upload_hash = if let LocalToolArgs::LocalUploadFile(upload) = &args {
        let resolved = match jail.check_file_access(&upload.path, true, true) {
            Ok(path) if path.is_file() => path,
            _ => return error(call, "select an existing file in the workspace".into()),
        };
        match tokio::fs::read(resolved).await {
            Ok(bytes) => Some(crate::sha256_hex(&bytes)),
            Err(err) => return error(call, err.to_string()),
        }
    } else {
        None
    };
    let one_time = upload_hash.is_some() || matches!(args, LocalToolArgs::LocalDelete(_));
    let needs_confirmation = one_time
        || permission::requires_confirmation(
            args.confirmation_floor(),
            host.permission_mode(revision),
        )
        || dispatch::touches_sensitive(jail, &args);
    let mut always = false;
    if needs_confirmation {
        let request = ApprovalRequest {
            approval_id: uuid::Uuid::new_v4().to_string(),
            origin: execution.map(Execution::origin),
            tool_call_id: call.tool_call_id.clone(),
            name: call.name.clone(),
            arguments: call.arguments.clone(),
            preview: preview.clone(),
        };
        match host.approve(&request).await {
            Ok(Approval::Decided(ApprovalDecision::Approve)) => {}
            Ok(Approval::Decided(ApprovalDecision::ApproveAlways)) => {
                always = !one_time;
            }
            Ok(decision) => {
                let result = if decision == Approval::Cancelled {
                    cancelled(call)
                } else {
                    rejected(call)
                };
                if let Some(ticket) = receipt {
                    if let Err(err) = ticket.record_decision(&result) {
                        tracing::warn!(
                            kind = err.kind(),
                            "local approval outcome was not recorded"
                        );
                    }
                }
                return result;
            }
            Err(message) => return error(call, format!("approval failed: {message}")),
        }
    }

    if host.is_cancelled() {
        return cancelled(call);
    }
    if needs_confirmation && preview.is_some() {
        match dispatch::preview(jail, &args) {
            Ok(now) if now == preview => {}
            _ => {
                return error(
                    call,
                    "file changed during approval; review a fresh preview".into(),
                )
            }
        }
    }
    if let Some(task) = execution {
        if let Err(err) = task.verify_call(call) {
            return error(call, err.to_string());
        }
    }
    if let Some(ticket) = &receipt {
        if let Err(err) = ticket.reserve() {
            return error(call, err.to_string());
        }
    }
    if always {
        host.set_permission_mode(revision, PermissionMode::AllowAll);
    }
    host.on_started(call, preview.as_ref()).await;
    let executed = match host.delegate(jail, &args).await {
        Some(delegated) => delegated.map(|output| ToolOutput {
            output,
            files: vec![],
        }),
        None => dispatch::execute(
            jail,
            transfer,
            &args,
            needs_confirmation,
            upload_hash.as_deref(),
        )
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
    if let Some(ticket) = receipt {
        if let Err(err) = ticket.finish(&result) {
            tracing::warn!(kind = err.kind(), "local action outcome was not recorded");
        }
    }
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
        before_decision: Option<Box<dyn Fn()>>,
    }

    impl ScriptedHost {
        fn new(mode: PermissionMode, answers: Vec<Result<Approval, String>>) -> Self {
            Self {
                mode: Cell::new(mode),
                answers: RefCell::new(answers),
                asked: RefCell::new(vec![]),
                cancelled: Cell::new(false),
                before_decision: None,
            }
        }
    }

    impl WaveHost for ScriptedHost {
        fn permission_mode(&self, _revision: Option<&str>) -> PermissionMode {
            self.mode.get()
        }

        fn set_permission_mode(&self, _revision: Option<&str>, mode: PermissionMode) {
            self.mode.set(mode);
        }

        async fn approve(&self, request: &ApprovalRequest) -> Result<Approval, String> {
            self.asked.borrow_mut().push(request.clone());
            if let Some(change) = &self.before_decision {
                change();
            }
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
            workspace_revision: Some("on_device".into()),
        }
    }

    fn workspace() -> (tempfile::TempDir, WorkspaceJail) {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("a.txt"), "one\n").unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        (dir, jail)
    }

    #[tokio::test]
    async fn upload_and_recycle_require_consent_even_for_trusted_workspace() {
        let (dir, jail) = workspace();
        for name in ["local_upload_file", "local_delete"] {
            let host = ScriptedHost::new(
                PermissionMode::AllowAll,
                vec![Ok(Approval::Decided(ApprovalDecision::Reject))],
            );
            let calls = [call("1", name, serde_json::json!({"path":"a.txt"}))];
            let results = execute_wave(&host, Some(&jail), None, &calls, None).await;
            assert_eq!(host.asked.borrow().len(), 1);
            assert_eq!(results[0].outcome, rejected(&calls[0]).outcome);
            assert_eq!(
                std::fs::read_to_string(dir.path().join("a.txt")).unwrap(),
                "one\n"
            );
        }
    }

    #[tokio::test]
    async fn approval_cannot_overwrite_a_newer_file() {
        let (dir, jail) = workspace();
        let path = dir.path().join("a.txt");
        let mut host = ScriptedHost::new(
            PermissionMode::Ask,
            vec![Ok(Approval::Decided(ApprovalDecision::ApproveAlways))],
        );
        host.before_decision = Some(Box::new(move || {
            std::fs::write(&path, "changed outside").unwrap()
        }));
        let calls = [call(
            "1",
            "local_write",
            serde_json::json!({"path":"a.txt","content":"new"}),
        )];
        let result = execute_wave(&host, Some(&jail), None, &calls, None).await;
        assert_eq!(result[0].outcome, ClientToolOutcome::Error);
        assert_eq!(host.mode.get(), PermissionMode::Ask);
        assert_eq!(
            std::fs::read_to_string(dir.path().join("a.txt")).unwrap(),
            "changed outside"
        );
    }

    #[test]
    fn desktop_task_stays_bound_after_restart_and_rejects_repeat_effects() {
        let _env = crate::test_env::guard();
        let credentials = crate::test_env::login();
        let connection = crate::platform_client::PlatformConnection::from_credentials(&credentials);
        let scope = crate::prefs::WorkspaceScope::current(Some("a")).unwrap();
        let (a, _) = workspace();
        let (b, _) = workspace();
        scope.select(a.path()).unwrap();
        let open = || Execution::open(&connection, Some("a"), "flow", "flow:chat", "task").unwrap();
        let host = ScriptedHost::new(PermissionMode::AllowAll, vec![]);
        let rt = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let write = |id| {
            call(
                id,
                "local_write",
                serde_json::json!({"path":"a.txt","content":"from task"}),
            )
        };
        rt.block_on(async {
            // Before even the first call, a selection made after Send must not receive this write.
            let mut missing = write("1");
            missing.workspace_revision = None;
            let refused = open().run(&host, &[missing]).await;
            assert_eq!(refused[0].outcome, ClientToolOutcome::Error);
            assert!(refused[0].output.contains("missing workspace binding"));
            assert!(host.asked.borrow().is_empty());
            assert_eq!(
                std::fs::read_to_string(a.path().join("a.txt")).unwrap(),
                "one\n"
            );
            let mut stale = write("1");
            stale.workspace_revision = Some("unbound".into());
            assert_eq!(
                open().run(&host, &[stale.clone()]).await[0].outcome,
                ClientToolOutcome::Error
            );
            stale.workspace_revision = Some(scope.info().unwrap().unwrap().revision);
            scope.select(b.path()).unwrap();
            assert_eq!(
                open().run(&host, &[stale]).await[0].outcome,
                ClientToolOutcome::Error
            );
            scope.select(a.path()).unwrap();
            let mut current = write("1");
            current.workspace_revision = Some(scope.info().unwrap().unwrap().revision);
            let first = open().run(&host, std::slice::from_ref(&current)).await;
            assert_eq!(first[0].outcome, ClientToolOutcome::Ok);
            std::fs::write(a.path().join("a.txt"), "later user edit").unwrap();
            let again = open().run(&host, std::slice::from_ref(&current)).await;
            assert_eq!(again[0].outcome, ClientToolOutcome::Ok);
            assert_eq!(again, first);
            current.arguments.insert("content".into(), "other".into());
            let changed = open().run(&host, &[current]).await;
            assert_eq!(changed[0].outcome, ClientToolOutcome::Error);
            assert!(changed[0].output.contains("already started"));
            // A crash between reservation and completion leaves an unknown outcome.
            let pending = write("pending");
            open().receipt(&pending).unwrap().reserve().unwrap();
            let retry = open().run(&host, &[pending]).await;
            assert_eq!(retry[0].outcome, ClientToolOutcome::Error);
            scope.select(b.path()).unwrap();
            let next = open().run(&host, &[write("2")]).await;
            assert_eq!(next[0].outcome, ClientToolOutcome::Error);
            assert!(next[0].output.contains("workspace changed"));
            scope.select(a.path()).unwrap();
            assert_eq!(
                open().run(&host, &[write("3")]).await[0].outcome,
                ClientToolOutcome::Error
            );
        });
        assert_eq!(
            std::fs::read_to_string(a.path().join("a.txt")).unwrap(),
            "later user edit"
        );
        assert_eq!(
            std::fs::read_to_string(b.path().join("a.txt")).unwrap(),
            "one\n"
        );
    }

    #[test]
    fn replay_preserves_reads_errors_and_denied_calls_without_reprompting() {
        let _env = crate::test_env::guard();
        let credentials = crate::test_env::login();
        let connection = crate::platform_client::PlatformConnection::from_credentials(&credentials);
        let scope = crate::prefs::WorkspaceScope::current(Some("a")).unwrap();
        let (dir, _) = workspace();
        scope.select(dir.path()).unwrap();
        let open = || Execution::open(&connection, Some("a"), "flow", "flow:chat", "task").unwrap();
        let host = ScriptedHost::new(
            PermissionMode::Ask,
            vec![
                Ok(Approval::Decided(ApprovalDecision::Reject)),
                Ok(Approval::Cancelled),
            ],
        );
        let calls = [
            call("read", "local_read", serde_json::json!({"path":"a.txt"})),
            call("missing", "local_read", serde_json::json!({"path":"b.txt"})),
            call(
                "refused",
                "local_write",
                serde_json::json!({"path":"never","content":"no"}),
            ),
            call(
                "cancelled",
                "local_write",
                serde_json::json!({"path":"later","content":"no"}),
            ),
        ];
        tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap()
            .block_on(async {
                let first = open().run(&host, &calls).await;
                assert_eq!(first[0].outcome, ClientToolOutcome::Ok);
                assert_eq!(first[1].outcome, ClientToolOutcome::Error);
                assert_eq!(first[2].outcome, ClientToolOutcome::Rejected);
                assert_eq!(first[3].outcome, ClientToolOutcome::Cancelled);
                std::fs::write(dir.path().join("a.txt"), "later").unwrap();
                std::fs::write(dir.path().join("b.txt"), "new").unwrap();
                assert_eq!(open().run(&host, &calls).await, first);
                assert_eq!(host.asked.borrow().len(), 2);
                assert!(!dir.path().join("never").exists());
            });
    }

    #[test]
    fn switching_workspace_while_card_is_open_stops_the_effect() {
        let _env = crate::test_env::guard();
        let credentials = crate::test_env::login();
        let connection = crate::platform_client::PlatformConnection::from_credentials(&credentials);
        let scope = crate::prefs::WorkspaceScope::current(Some("a")).unwrap();
        let (a, _) = workspace();
        let (b, _) = workspace();
        scope.select(a.path()).unwrap();
        let mut host = ScriptedHost::new(
            PermissionMode::Ask,
            vec![Ok(Approval::Decided(ApprovalDecision::ApproveAlways))],
        );
        let changed = b.path().to_path_buf();
        host.before_decision = Some(Box::new(move || {
            scope.select(&changed).unwrap();
        }));
        let rt = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let result = rt.block_on(async {
            let run = Execution::open(&connection, Some("a"), "flow", "flow:chat", "t").unwrap();
            run.run(
                &host,
                &[call(
                    "1",
                    "local_mkdir",
                    serde_json::json!({"path":"created"}),
                )],
            )
            .await
        });
        let requests = host.asked.borrow();
        let origin = requests[0].origin.as_ref().unwrap();
        assert_eq!(origin.project_id.as_deref(), Some("a"));
        assert_eq!(origin.session_id, "flow:chat");
        assert_eq!(origin.task_id, "t");
        assert_eq!(result[0].outcome, ClientToolOutcome::Error);
        assert_eq!(host.mode.get(), PermissionMode::Ask);
        assert!(!a.path().join("created").exists() && !b.path().join("created").exists());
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
        let results = execute_wave(&host, Some(&jail), None, &calls, None).await;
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
        let results = execute_wave(&host, Some(&jail), None, &calls, None).await;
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
        let results = execute_wave(&host, Some(&jail), None, &calls, None).await;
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
        let results = execute_wave(&host, Some(&jail), None, &calls, None).await;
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
        let results = execute_wave(&host, None, None, &calls, None).await;
        assert_eq!(results[0].outcome, ClientToolOutcome::Error);
        assert!(results[0]
            .output
            .contains("workspace folder is not selected"));
        assert_eq!(results[1].outcome, ClientToolOutcome::Error);
    }
}
