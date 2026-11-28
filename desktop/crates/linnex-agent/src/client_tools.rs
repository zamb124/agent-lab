//! Исполнение client-tools волн платформы в IDE-сессии: permission через
//! session/request_permission, исполнение в workspace jail ядра, результаты
//! обратно в durable runtime — полный цикл «руки агента на машине пользователя».

use agent_client_protocol as acp;
use linnex_core::dispatch::{LocalToolResultWire, CLIENT_TOOL_USER_REJECTED_CONTENT};
use linnex_core::permission::{tool_requires_confirmation, PermissionMode};
use linnex_core::platform_client::{A2aClient, ClientToolPendingRecord};
use linnex_core::WorkspaceJail;

use agent_client_protocol::Client as _;
use crate::agent::ConnSlot;

/// Результат одного разрешения: исполнять или синтетическая отмена.
enum Decision {
    Execute,
    /// allow_always — агент владеет remembered decisions: режим сессии переключается.
    ExecuteAndRemember,
    Rejected,
    /// Отмена turn'а во время ожидания permission — синтетика cancelled, не rejected:
    /// пользователь прервал ход, а не запретил действие; LLM не должна читать это как отказ.
    Cancelled,
}

/// Маппинг локальных инструментов на нативные tool-kind ACP для отображения в IDE.
fn tool_kind(name: &str) -> acp::ToolKind {
    match name {
        "local_read" => acp::ToolKind::Read,
        "local_write" | "local_edit" => acp::ToolKind::Edit,
        "local_delete" => acp::ToolKind::Delete,
        "local_move" => acp::ToolKind::Move,
        "local_glob" | "local_grep" | "local_list_dir" => acp::ToolKind::Search,
        "local_shell" => acp::ToolKind::Execute,
        _ => acp::ToolKind::Other,
    }
}

/// Заголовок вызова для карточки разрешения: инструмент + ключевой аргумент.
fn tool_title(name: &str, args: &serde_json::Value) -> String {
    let key = match name {
        "local_shell" => "command",
        "local_grep" | "local_glob" => "pattern",
        "local_move" => "from",
        _ => "path",
    };
    let detail = args
        .get(key)
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if detail.is_empty() {
        name.to_string()
    } else {
        format!("{name}: {detail}")
    }
}

/// Diff-превью для карточки разрешения: пользователь видит ровно то изменение,
/// которое будет применено, — через ту же compute-логику ядра, что и исполнение.
/// Не-write/edit инструменты и ошибки вычисления (файл ещё не существует для edit,
/// sensitive-путь) — честное отсутствие превью, карточка показывает заголовок и input.
fn preview_diff(
    jail: &WorkspaceJail,
    name: &str,
    args: &serde_json::Value,
) -> Option<acp::Diff> {
    let path = args.get("path").and_then(|v| v.as_str())?;
    match name {
        "local_write" => {
            let content = args.get("content").and_then(|v| v.as_str())?;
            let plan = linnex_core::local_tools::compute_write(
                jail,
                path,
                content,
                linnex_core::local_tools::LineEnding::Preserve,
                false,
            )
            .ok()?;
            let diff = acp::Diff::new(path, plan.new_text);
            Some(if plan.existed {
                diff.old_text(plan.old_text)
            } else {
                diff
            })
        }
        "local_edit" => {
            let old_string = args.get("old_string").and_then(|v| v.as_str())?;
            let new_string = args.get("new_string").and_then(|v| v.as_str())?;
            let replace_all = args
                .get("replace_all")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let plan = linnex_core::local_tools::compute_edit(
                jail,
                path,
                old_string,
                new_string,
                replace_all,
                false,
            )
            .ok()?;
            Some(acp::Diff::new(path, plan.final_text).old_text(plan.old_text))
        }
        _ => None,
    }
}

/// Запрос разрешения у пользователя IDE через session/request_permission.
/// allow_always переключает режим сессии — агент владеет remembered decisions
/// по протоколу, scope и срок — семантика ядра: сессия процесса.
async fn ask_permission(
    conn: &acp::AgentSideConnection,
    session_id: &acp::SessionId,
    jail: &WorkspaceJail,
    cancel: std::rc::Rc<std::cell::Cell<bool>>,
    call_id: &str,
    name: &str,
    args: &serde_json::Value,
) -> Decision {
    let mut fields = acp::ToolCallUpdateFields::new()
        .kind(tool_kind(name))
        .title(tool_title(name, args))
        .raw_input(args.clone());
    // Нативный diff прямо в карточке разрешения — уровень лучших coding-агентов:
    // решение принимается по реальному изменению, а не по имени инструмента.
    if let Some(diff) = preview_diff(jail, name, args) {
        fields = fields.content(vec![acp::ToolCallContent::Diff(diff)]);
    }
    let tool_call = acp::ToolCallUpdate::new(call_id.to_string(), fields);
    let options = vec![
        acp::PermissionOption::new("allow_once", "Разрешить", acp::PermissionOptionKind::AllowOnce),
        acp::PermissionOption::new(
            "allow_always",
            "Разрешить всегда в этой сессии",
            acp::PermissionOptionKind::AllowAlways,
        ),
        acp::PermissionOption::new("reject_once", "Отклонить", acp::PermissionOptionKind::RejectOnce),
    ];
    let request = acp::RequestPermissionRequest::new(session_id.clone(), tool_call, options);
    let permission = conn.request_permission(request);
    tokio::pin!(permission);
    let response = tokio::select! {
        r = &mut permission => r,
        _ = crate::agent::watch_cancel(cancel.clone()) => return Decision::Cancelled,
    };
    match response {
        Ok(response) => match response.outcome {
            acp::RequestPermissionOutcome::Selected(selected) => {
                match selected.option_id.to_string().as_str() {
                    "allow_once" => Decision::Execute,
                    "allow_always" => Decision::ExecuteAndRemember,
                    _ => Decision::Rejected,
                }
            }
            // Отмена промпта пользователем — честный отказ исполнения.
            acp::RequestPermissionOutcome::Cancelled => Decision::Rejected,
            _ => Decision::Rejected,
        },
        Err(err) => {
            log::warn!("permission request failed, fail-closed: {err}");
            Decision::Rejected
        }
    }
}

/// Исполнение одной припаркованной волны: claim уже сделан вызывающим.
/// Возвращает результаты для коммита в платформу.
pub async fn execute_wave(
    conn_slot: &ConnSlot,
    session_id: &acp::SessionId,
    jail: &WorkspaceJail,
    mode_cell: std::rc::Rc<std::cell::RefCell<PermissionMode>>,
    cancel: std::rc::Rc<std::cell::Cell<bool>>,
    tx: crate::agent::NotificationTx,
    record: &ClientToolPendingRecord,
    caps: crate::ClientCaps,
) -> (Vec<LocalToolResultWire>, Vec<(String, String, bool)>) {
    let mut results = Vec::new();
    // (tool_call_id, title, executed) — для tool-call обновлений в IDE.
    let mut executed_report = Vec::new();
    let mut calls_iter = record.calls.iter().enumerate();
    let mut pending_cancel: Option<usize> = None;
    while let Some((idx, call)) = calls_iter.next() {
        let title = tool_title(&call.name, &call.arguments);
        // ГРАНИЦА ОТМЕНЫ перед каждым вызовом: текущий и ВСЕ оставшиеся получают
        // cancelled-синтетику — LLM обязана видеть tool_result на каждый tool_call,
        // волна никогда не висит сервером (инвариант once-claimed-always-committed).
        if cancel.get() {
            pending_cancel = Some(idx);
        }
        if let Some(from) = pending_cancel {
            for rest in record.calls.iter().skip(from) {
                results.push(LocalToolResultWire {
                    tool_call_id: rest.tool_call_id.clone(),
                    content: linnex_core::dispatch::CLIENT_TOOL_USER_CANCELLED_CONTENT.to_string(),
                    is_error: true,
                    files: vec![],
                });
                executed_report.push((rest.tool_call_id.clone(), tool_title(&rest.name, &rest.arguments), false));
            }
            break;
        }
        // Режим перечитывается на каждый вызов: переключение в IDE mid-turn
        // (или allow_always на предыдущем вызове) действует со СЛЕДУЮЩЕГО tool call —
        // явная семантика, идентичная лучшим реализациям протокола.
        let needs_confirmation = {
            let mode = *mode_cell.borrow();
            tool_requires_confirmation(&call.name, mode)
        };
        let decision = if !needs_confirmation {
            Decision::Execute
        } else {
            let conn = conn_slot.borrow().clone();
            match conn {
                Some(conn) => {
                    ask_permission(
                        &conn,
                        session_id,
                        jail,
                        cancel.clone(),
                        &call.tool_call_id,
                        &call.name,
                        &call.arguments,
                    )
                    .await
                }
                None => {
                    log::error!("no IDE connection for permission — fail-closed");
                    Decision::Rejected
                }
            }
        };
        if matches!(decision, Decision::ExecuteAndRemember) {
            // Решение «всегда» запоминается на сессию — как в компаньоне (in-memory,
            // перезапуск сбрасывает); дальнейшие вызовы волны идут без подтверждений.
            // Запись прямо в ячейку сессии — эффект мгновенный и переживает волны turn'а.
            *mode_cell.borrow_mut() = PermissionMode::AllowAll;
        }
        match decision {
            Decision::Execute | Decision::ExecuteAndRemember => {
                // Первое представление вызова — полный ToolCall по протоколу (upsert-update
                // не канон): карточка исполнения живая с diff-контентом permission.
                let mut initial = acp::ToolCall::new(call.tool_call_id.clone(), title.clone())
                    .kind(tool_kind(&call.name))
                    .status(acp::ToolCallStatus::InProgress)
                    .raw_input(call.arguments.clone());
                if let Some(diff) = preview_diff(jail, &call.name, &call.arguments) {
                    initial = initial.content(vec![acp::ToolCallContent::Diff(diff)]);
                }
                emit_tool_call(&tx, session_id, initial).await;

                // Гибрид: fs-операции нативно в IDE при capability, остальное — jail.
                let conn = conn_slot.borrow().clone();
                let out = crate::ide_exec::execute_one_hybrid(
                    conn.as_deref(),
                    session_id,
                    caps,
                    jail,
                    cancel.clone(),
                    &call.name,
                    &call.arguments,
                )
                .await;
                let (mut content, mut is_error) = match out {
                    Ok(text) => (text, false),
                    Err(err) => (err, true),
                };
                // POST-CALL OVERRIDE: отмена перекрывает любой исход в одном месте —
                // частичный вывод прерванной операции для LLM шум, а не сигнал.
                if cancel.get() {
                    content = linnex_core::dispatch::CLIENT_TOOL_USER_CANCELLED_CONTENT.to_string();
                    is_error = true;
                }
                // Финальный статус карточки: completed/failed + вывод (укороченный —
                // карточка IDE не терминал, полный вывод уходит платформе).
                let mut preview = content.clone();
                if preview.chars().count() > 4000 {
                    preview = preview.chars().take(4000).collect::<String>() + "\n…";
                }
                let final_status = if is_error {
                    acp::ToolCallStatus::Failed
                } else {
                    acp::ToolCallStatus::Completed
                };
                let final_fields = acp::ToolCallUpdateFields::new()
                    .status(final_status)
                    .content(vec![acp::ToolCallContent::from(acp::ContentBlock::Text(
                        acp::TextContent::new(preview),
                    ))]);
                emit_tool_update(&tx, session_id, &call.tool_call_id, final_fields).await;

                results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id.clone(),
                    content,
                    is_error,
                    files: vec![],
                });
                executed_report.push((call.tool_call_id.clone(), title, !is_error));
            }
            Decision::Rejected => {
                results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id.clone(),
                    content: CLIENT_TOOL_USER_REJECTED_CONTENT.to_string(),
                    is_error: true,
                    files: vec![],
                });
                executed_report.push((call.tool_call_id.clone(), title, false));
            }
            Decision::Cancelled => {
                // Отмена пришла на permission-ожидании: текущий и оставшиеся — cancelled.
                for rest in record.calls.iter().skip(idx) {
                    results.push(LocalToolResultWire {
                        tool_call_id: rest.tool_call_id.clone(),
                        content: linnex_core::dispatch::CLIENT_TOOL_USER_CANCELLED_CONTENT.to_string(),
                        is_error: true,
                        files: vec![],
                    });
                    executed_report.push((rest.tool_call_id.clone(), tool_title(&rest.name, &rest.arguments), false));
                }
                break;
            }
        }
    }
    (results, executed_report)
}

/// Эмит первого представления tool call — полный объект по протоколу.
async fn emit_tool_call(
    tx: &crate::agent::NotificationTx,
    session_id: &acp::SessionId,
    tool_call: acp::ToolCall,
) {
    let (ack, rx) = tokio::sync::oneshot::channel();
    let notification = acp::SessionNotification::new(
        session_id.clone(),
        acp::SessionUpdate::ToolCall(tool_call),
    );
    if tx.send((notification, ack)).is_ok() {
        let _ = rx.await;
    }
}

/// Эмит tool-call обновления через упорядоченный канал нотификаций.
/// Доставка best-effort: обрыв канала не останавливает исполнение — контракт
/// коммита результатов в платформу важнее отображения в IDE.
async fn emit_tool_update(
    tx: &crate::agent::NotificationTx,
    session_id: &acp::SessionId,
    call_id: &str,
    fields: acp::ToolCallUpdateFields,
) {
    let (ack, rx) = tokio::sync::oneshot::channel();
    let notification = acp::SessionNotification::new(
        session_id.clone(),
        acp::SessionUpdate::ToolCallUpdate(acp::ToolCallUpdate::new(call_id.to_string(), fields)),
    );
    if tx.send((notification, ack)).is_ok() {
        let _ = rx.await;
    }
}

/// Подхват одной припаркованной волны для сессии: find по context_id → claim →
/// исполнение в jail с разрешениями IDE. НЕ коммитит — результаты возвращаются
/// вызывающему для стриминг-коммита (продолжение волны видно в IDE вживую).
pub async fn claim_and_execute_wave(
    conn_slot: &ConnSlot,
    client: &A2aClient,
    session_id: &acp::SessionId,
    jail: &WorkspaceJail,
    mode_cell: std::rc::Rc<std::cell::RefCell<PermissionMode>>,
    cancel: std::rc::Rc<std::cell::Cell<bool>>,
    tx: crate::agent::NotificationTx,
    context_id: &str,
    device: &str,
    executed_tasks: &std::collections::HashSet<String>,
    caps: crate::ClientCaps,
) -> Result<Option<(Vec<LocalToolResultWire>, String, String)>, String> {
    let pending = client.client_tools_pending().await?;
    // Дедупликация: уже исполненная в этом turn'е волна не исполняется повторно
    // даже если серверный индекс аномально вернул её снова.
    let wave = pending
        .into_iter()
        .find(|item| item.record.context_id == context_id && !executed_tasks.contains(&item.record.task_id));
    let Some(item) = wave else {
        return Ok(None);
    };
    let record = item.record;
    if !client.client_tools_claim(&record.task_id, device).await? {
        // Подхвачено другим устройством владельца (компаньон/веб) — честный no-op.
        return Ok(None);
    }
    let (results, _report) =
        execute_wave(conn_slot, session_id, jail, mode_cell, cancel, tx, &record, caps).await;
    Ok(Some((results, record.context_id, record.task_id)))
}

/// Имя устройства для claim-семантики: стабильное per-install, как у компаньона.
pub fn device_name() -> String {
    let host = gethostname::gethostname().to_string_lossy().to_string();
    format!("linnex-agent@{host}")
}
