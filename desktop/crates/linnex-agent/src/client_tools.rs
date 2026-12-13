//! Волна `local_*` в IDE: хост ACP для `wave::execute_wave` ядра и подхват волны своей сессии.
//!
//! Что подтверждать, как исполнять и что вернуть платформе, решает ядро. Здесь — только как
//! спросить пользователя IDE, как показать ход вызова и какие вызовы исполнит сама IDE.

use std::cell::Cell;
use std::sync::atomic::Ordering;
use std::time::Duration;

use agent_client_protocol as acp;
use linnex_core::contract::{
    ClientToolCallSpec, ClientToolLeasePayload, ClientToolOutcome, ClientToolPendingRecord,
    ClientToolResultItem, LocalToolArgs,
};
use linnex_core::dispatch::Preview;
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{CancelFlag, PlatformApi};
use linnex_core::wave::{Approval, ApprovalDecision, ApprovalRequest, WaveHost};
use linnex_core::WorkspaceJail;

use crate::ide_exec::IdeExecutor;
use crate::notifier::Notifier;
use crate::ClientCaps;

const ALLOW_ONCE: &str = "allow_once";
const ALLOW_ALWAYS: &str = "allow_always";
const REJECT_ONCE: &str = "reject_once";

/// Вывод в карточке IDE: полный вывод уходит платформе, карточка — не терминал.
const CARD_OUTPUT_CHARS: usize = 4000;
const CANCEL_POLL: Duration = Duration::from_millis(30);

pub struct AcpWaveHost<'a> {
    pub client: &'a dyn acp::Client,
    pub notifier: &'a Notifier,
    pub session_id: &'a acp::SessionId,
    pub mode: &'a Cell<PermissionMode>,
    pub cancel: &'a CancelFlag,
    pub caps: ClientCaps,
}

impl WaveHost for AcpWaveHost<'_> {
    fn permission_mode(&self, _revision: Option<&str>) -> PermissionMode {
        self.mode.get()
    }

    fn set_permission_mode(&self, _revision: Option<&str>, mode: PermissionMode) {
        self.mode.set(mode);
    }

    /// Карточка `session/request_permission` с diff изменения. Отмена хода, пока карточка
    /// висит, — `Cancelled`; ошибка транспорта — ошибка вызова, а не молчаливый отказ.
    async fn approve(&self, request: &ApprovalRequest) -> Result<Approval, String> {
        let args = LocalToolArgs::parse(&request.name, &request.arguments)?;
        let tool_call = acp::ToolCallUpdate::new(
            request.tool_call_id.clone(),
            card_fields(&args, &request.arguments, request.preview.as_ref()),
        );
        let permission = acp::RequestPermissionRequest::new(
            self.session_id.clone(),
            tool_call,
            permission_options(),
        );
        self.notifier.flush().await.map_err(|err| err.to_string())?;
        tokio::select! {
            answered = self.client.request_permission(permission) => {
                let response = answered
                    .map_err(|err| format!("session/request_permission: {err}"))?;
                approval(response.outcome)
            }
            () = watch_cancel(self.cancel) => Ok(Approval::Cancelled),
        }
    }

    async fn delegate(
        &self,
        jail: &WorkspaceJail,
        args: &LocalToolArgs,
    ) -> Option<Result<String, String>> {
        let ide = IdeExecutor {
            client: self.client,
            session_id: self.session_id,
            cancel: self.cancel,
        };
        match args {
            LocalToolArgs::LocalRead(read) if self.caps.fs_read => Some(ide.read(jail, read).await),
            LocalToolArgs::LocalWrite(write) if self.caps.fs_write => {
                Some(ide.write(jail, write).await)
            }
            LocalToolArgs::LocalShell(shell) if self.caps.terminal => {
                Some(ide.shell(jail, shell).await)
            }
            _ => None,
        }
    }

    fn is_cancelled(&self) -> bool {
        self.cancel.load(Ordering::SeqCst)
    }

    async fn on_started(&self, call: &ClientToolCallSpec, preview: Option<&Preview>) {
        let args = match LocalToolArgs::parse(&call.name, &call.arguments) {
            Ok(args) => args,
            Err(err) => {
                tracing::error!(%err, tool_call_id = %call.tool_call_id, "started call has invalid arguments");
                return;
            }
        };
        let (kind, title) = presentation(&args);
        let mut tool_call = acp::ToolCall::new(call.tool_call_id.clone(), title)
            .kind(kind)
            .status(acp::ToolCallStatus::InProgress)
            .raw_input(serde_json::Value::Object(call.arguments.clone()));
        if let Some(preview) = preview {
            tool_call = tool_call.content(vec![diff(preview)]);
        }
        if let Err(err) = self
            .notifier
            .send(self.session_id, acp::SessionUpdate::ToolCall(tool_call))
            .await
        {
            tracing::error!(%err, tool_call_id = %call.tool_call_id, "tool call card is not delivered");
        }
    }

    /// Итог вызова в карточке. Успешная правка файла оставляет diff — он и есть результат.
    async fn on_finished(&self, call: &ClientToolCallSpec, result: &ClientToolResultItem) {
        let edits_file = matches!(
            LocalToolArgs::parse(&call.name, &call.arguments),
            Ok(LocalToolArgs::LocalWrite(_) | LocalToolArgs::LocalEdit(_))
        );
        let status = match result.outcome {
            ClientToolOutcome::Ok => acp::ToolCallStatus::Completed,
            ClientToolOutcome::Error
            | ClientToolOutcome::Rejected
            | ClientToolOutcome::Cancelled => acp::ToolCallStatus::Failed,
        };
        let mut fields = acp::ToolCallUpdateFields::new().status(status);
        let keeps_diff = result.outcome == ClientToolOutcome::Ok && edits_file;
        if !keeps_diff && !result.output.is_empty() {
            fields = fields.content(vec![acp::ToolCallContent::from(card_output(
                &result.output,
            ))]);
        }
        let update = acp::ToolCallUpdate::new(call.tool_call_id.clone(), fields);
        if let Err(err) = self
            .notifier
            .send(self.session_id, acp::SessionUpdate::ToolCallUpdate(update))
            .await
        {
            tracing::error!(%err, tool_call_id = %call.tool_call_id, "tool call result is not delivered");
        }
    }
}

fn permission_options() -> Vec<acp::PermissionOption> {
    vec![
        acp::PermissionOption::new(
            ALLOW_ONCE,
            "Разрешить",
            acp::PermissionOptionKind::AllowOnce,
        ),
        acp::PermissionOption::new(
            ALLOW_ALWAYS,
            "Разрешить всегда в этой сессии",
            acp::PermissionOptionKind::AllowAlways,
        ),
        acp::PermissionOption::new(
            REJECT_ONCE,
            "Отклонить",
            acp::PermissionOptionKind::RejectOnce,
        ),
    ]
}

fn approval(outcome: acp::RequestPermissionOutcome) -> Result<Approval, String> {
    match outcome {
        acp::RequestPermissionOutcome::Cancelled => Ok(Approval::Cancelled),
        acp::RequestPermissionOutcome::Selected(selected) => match &*selected.option_id.0 {
            ALLOW_ONCE => Ok(Approval::Decided(ApprovalDecision::Approve)),
            ALLOW_ALWAYS => Ok(Approval::Decided(ApprovalDecision::ApproveAlways)),
            REJECT_ONCE => Ok(Approval::Decided(ApprovalDecision::Reject)),
            other => Err(format!("IDE selected unknown permission option: {other}")),
        },
        other => Err(format!("unsupported permission outcome: {other:?}")),
    }
}

/// Вид и заголовок карточки по типизированным аргументам вызова.
pub fn presentation(args: &LocalToolArgs) -> (acp::ToolKind, String) {
    let (kind, subject) = match args {
        LocalToolArgs::LocalRead(read) => (acp::ToolKind::Read, read.path.clone()),
        LocalToolArgs::LocalWrite(write) => (acp::ToolKind::Edit, write.path.clone()),
        LocalToolArgs::LocalEdit(edit) => (acp::ToolKind::Edit, edit.path.clone()),
        LocalToolArgs::LocalDelete(delete) => (acp::ToolKind::Delete, delete.path.clone()),
        LocalToolArgs::LocalMove(moved) => (
            acp::ToolKind::Move,
            format!("{} → {}", moved.from, moved.to),
        ),
        LocalToolArgs::LocalGlob(glob) => (acp::ToolKind::Search, glob.pattern.clone()),
        LocalToolArgs::LocalGrep(grep) => (acp::ToolKind::Search, grep.pattern.clone()),
        LocalToolArgs::LocalListDir(list) => (acp::ToolKind::Search, list.path.clone()),
        LocalToolArgs::LocalShell(shell) => (acp::ToolKind::Execute, shell.command.clone()),
        LocalToolArgs::LocalMkdir(mkdir) => (acp::ToolKind::Other, mkdir.path.clone()),
        LocalToolArgs::LocalUploadFile(upload) => (acp::ToolKind::Other, upload.path.clone()),
        LocalToolArgs::LocalDownloadFile(download) => (
            acp::ToolKind::Other,
            format!("{} → {}", download.file_id, download.path),
        ),
    };
    (kind, format!("{}: {subject}", args.name()))
}

fn card_fields(
    args: &LocalToolArgs,
    arguments: &serde_json::Map<String, serde_json::Value>,
    preview: Option<&Preview>,
) -> acp::ToolCallUpdateFields {
    let (kind, title) = presentation(args);
    let fields = acp::ToolCallUpdateFields::new()
        .kind(kind)
        .title(title)
        .raw_input(serde_json::Value::Object(arguments.clone()));
    match preview {
        Some(preview) => fields.content(vec![diff(preview)]),
        None => fields,
    }
}

/// Нативный diff IDE: старый текст отсутствует, когда файл создаётся.
fn diff(preview: &Preview) -> acp::ToolCallContent {
    acp::ToolCallContent::Diff(
        acp::Diff::new(preview.path.clone(), preview.new_text.clone())
            .old_text(preview.old_text.clone()),
    )
}

fn card_output(output: &str) -> String {
    let mut chars = output.chars();
    let shown: String = chars.by_ref().take(CARD_OUTPUT_CHARS).collect();
    if chars.next().is_some() {
        format!("{shown}\n…")
    } else {
        shown
    }
}

/// Ожидание отмены хода: флаг выставляет session/cancel или перебивающий промпт.
pub async fn watch_cancel(cancel: &CancelFlag) {
    while !cancel.load(Ordering::SeqCst) {
        tokio::time::sleep(CANCEL_POLL).await;
    }
}

/// Волна разговора сессии, которую платформа отдала этому устройству (метка `device_name`
/// хода). Claim атомарен: волну исполняет ровно один клиент.
pub async fn claim_own_wave(
    api: &PlatformApi,
    context_id: &str,
    device_name: &str,
) -> Result<Option<(ClientToolPendingRecord, ClientToolLeasePayload)>, String> {
    let pending = api
        .client_tools_pending(device_name)
        .await
        .map_err(|err| err.to_string())?;
    let Some(record) = pending
        .items
        .into_iter()
        .map(|item| item.record)
        .find(|record| {
            record.context_id == context_id && record.device_name.as_deref() == Some(device_name)
        })
    else {
        return Ok(None);
    };
    let lease = ClientToolLeasePayload::new(&record.task_id, device_name);
    let claim = api
        .client_tools_claim(&lease)
        .await
        .map_err(|err| err.to_string())?;
    if !claim.granted {
        tracing::info!(
            task_id = %record.task_id,
            claimed_by = ?claim.claimed_by,
            "own wave is already claimed by a previous turn"
        );
        return Ok(None);
    }
    Ok(Some((record, lease)))
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;
    use std::sync::{Arc, Mutex};

    use super::*;
    use crate::notifier::Outgoing;

    /// IDE из сценария: ответы на карточки по очереди; `None` — карточка висит без ответа.
    struct ScriptedIde {
        answers: RefCell<Vec<Option<acp::Result<acp::RequestPermissionOutcome>>>>,
        asked: RefCell<Vec<acp::RequestPermissionRequest>>,
    }

    #[async_trait::async_trait(?Send)]
    impl acp::Client for ScriptedIde {
        async fn request_permission(
            &self,
            args: acp::RequestPermissionRequest,
        ) -> acp::Result<acp::RequestPermissionResponse> {
            self.asked.borrow_mut().push(args);
            let answer = self.answers.borrow_mut().remove(0);
            match answer {
                Some(outcome) => outcome.map(acp::RequestPermissionResponse::new),
                None => std::future::pending().await,
            }
        }

        async fn session_notification(&self, _args: acp::SessionNotification) -> acp::Result<()> {
            Ok(())
        }
    }

    /// Доставка очереди уведомлений в тесте: квитанции подтверждаются, обновления копятся.
    fn drain(mut outgoing: crate::notifier::OutgoingRx) -> Arc<Mutex<Vec<serde_json::Value>>> {
        let seen = Arc::new(Mutex::new(Vec::new()));
        let sink = seen.clone();
        tokio::spawn(async move {
            while let Some(message) = outgoing.recv().await {
                match message {
                    Outgoing::Update(notification) => sink
                        .lock()
                        .unwrap()
                        .push(serde_json::to_value(notification.update).unwrap()),
                    Outgoing::Barrier(done) => done.send(()).unwrap(),
                }
            }
        });
        seen
    }

    fn selected(option: &str) -> Option<acp::Result<acp::RequestPermissionOutcome>> {
        Some(Ok(acp::RequestPermissionOutcome::Selected(
            acp::SelectedPermissionOutcome::new(option.to_string()),
        )))
    }

    fn write_request() -> ApprovalRequest {
        ApprovalRequest {
            approval_id: "approval".into(),
            origin: None,
            tool_call_id: "tc-1".into(),
            name: "local_write".into(),
            arguments: serde_json::json!({"path": "a.txt", "content": "new"})
                .as_object()
                .unwrap()
                .clone(),
            preview: Some(Preview {
                path: "a.txt".into(),
                old_text: Some("old".into()),
                new_text: "new".into(),
                unified_diff: String::new(),
            }),
        }
    }

    async fn ask(
        answers: Vec<Option<acp::Result<acp::RequestPermissionOutcome>>>,
        cancel: CancelFlag,
    ) -> (
        Vec<Result<Approval, String>>,
        Vec<acp::RequestPermissionRequest>,
    ) {
        let ide = ScriptedIde {
            answers: RefCell::new(answers),
            asked: RefCell::new(Vec::new()),
        };
        let (notifier, outgoing) = Notifier::channel();
        drain(outgoing);
        let session_id = acp::SessionId::new("acp-0");
        let mode = Cell::new(PermissionMode::Ask);
        let host = AcpWaveHost {
            client: &ide,
            notifier: &notifier,
            session_id: &session_id,
            mode: &mode,
            cancel: &cancel,
            caps: ClientCaps::default(),
        };
        let mut decisions = Vec::new();
        while !ide.answers.borrow().is_empty() {
            decisions.push(host.approve(&write_request()).await);
        }
        (decisions, ide.asked.into_inner())
    }

    #[tokio::test]
    async fn permission_options_map_to_core_decisions() {
        let (decisions, asked) = ask(
            vec![
                selected(ALLOW_ONCE),
                selected(ALLOW_ALWAYS),
                selected(REJECT_ONCE),
                Some(Ok(acp::RequestPermissionOutcome::Cancelled)),
            ],
            CancelFlag::default(),
        )
        .await;
        assert_eq!(
            decisions,
            vec![
                Ok(Approval::Decided(ApprovalDecision::Approve)),
                Ok(Approval::Decided(ApprovalDecision::ApproveAlways)),
                Ok(Approval::Decided(ApprovalDecision::Reject)),
                Ok(Approval::Cancelled),
            ]
        );
        let card = serde_json::to_value(&asked[0].tool_call).unwrap();
        assert_eq!(card["kind"], "edit");
        assert_eq!(card["title"], "local_write: a.txt");
        assert_eq!(card["content"][0]["type"], "diff");
        assert_eq!(card["content"][0]["oldText"], "old");
        assert_eq!(card["content"][0]["newText"], "new");
    }

    #[tokio::test]
    async fn unknown_option_and_transport_error_are_errors() {
        let (decisions, _) = ask(
            vec![
                selected("allow_forever"),
                Some(Err(acp::Error::internal_error())),
            ],
            CancelFlag::default(),
        )
        .await;
        assert!(decisions.iter().all(Result::is_err), "{decisions:?}");
    }

    #[tokio::test]
    async fn cancelled_turn_releases_hanging_card() {
        let cancel = CancelFlag::default();
        let trigger = cancel.clone();
        tokio::spawn(async move {
            tokio::time::sleep(Duration::from_millis(50)).await;
            trigger.store(true, Ordering::SeqCst);
        });
        let (decisions, _) = ask(vec![None], cancel).await;
        assert_eq!(decisions, vec![Ok(Approval::Cancelled)]);
    }

    #[test]
    fn presentation_follows_typed_arguments() {
        let parse = |name: &str, json: serde_json::Value| {
            LocalToolArgs::parse(name, json.as_object().unwrap()).unwrap()
        };
        let (kind, title) = presentation(&parse(
            "local_shell",
            serde_json::json!({"command": "cargo test"}),
        ));
        assert_eq!(
            (kind, title.as_str()),
            (acp::ToolKind::Execute, "local_shell: cargo test")
        );
        let (kind, title) = presentation(&parse(
            "local_move",
            serde_json::json!({"from": "a.txt", "to": "b.txt"}),
        ));
        assert_eq!(
            (kind, title.as_str()),
            (acp::ToolKind::Move, "local_move: a.txt → b.txt")
        );
        let (kind, _) = presentation(&parse("local_grep", serde_json::json!({"pattern": "fn"})));
        assert_eq!(kind, acp::ToolKind::Search);
    }

    #[test]
    fn long_output_is_trimmed_for_the_card() {
        let output = "x".repeat(CARD_OUTPUT_CHARS + 10);
        let shown = card_output(&output);
        assert!(shown.ends_with('…'));
        assert_eq!(shown.chars().count(), CARD_OUTPUT_CHARS + 2);
        assert_eq!(card_output("short"), "short");
    }
}
