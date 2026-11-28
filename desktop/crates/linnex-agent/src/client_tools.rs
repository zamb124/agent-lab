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

/// Запрос разрешения у пользователя IDE через session/request_permission.
/// allow_always переключает режим сессии — агент владеет remembered decisions
/// по протоколу, scope и срок — семантика ядра: сессия процесса.
async fn ask_permission(
    conn: &acp::AgentSideConnection,
    session_id: &acp::SessionId,
    call_id: &str,
    name: &str,
    args: &serde_json::Value,
) -> Decision {
    let fields = acp::ToolCallUpdateFields::new()
        .kind(tool_kind(name))
        .title(tool_title(name, args))
        .raw_input(args.clone());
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
    match conn.request_permission(request).await {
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
    record: &ClientToolPendingRecord,
    caps: crate::ClientCaps,
) -> (Vec<LocalToolResultWire>, Vec<(String, String, bool)>) {
    let mut results = Vec::new();
    // (tool_call_id, title, executed) — для tool-call обновлений в IDE.
    let mut executed_report = Vec::new();
    for call in &record.calls {
        let title = tool_title(&call.name, &call.arguments);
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
                    ask_permission(&conn, session_id, &call.tool_call_id, &call.name, &call.arguments)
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
                // Гибрид: fs-операции нативно в IDE при capability, остальное — jail.
                let conn = conn_slot.borrow().clone();
                let out = crate::ide_exec::execute_one_hybrid(
                    conn.as_deref(),
                    session_id,
                    caps,
                    jail,
                    &call.name,
                    &call.arguments,
                )
                .await;
                let (content, is_error) = match out {
                    Ok(text) => (text, false),
                    Err(err) => (err, true),
                };
                results.push(LocalToolResultWire {
                    tool_call_id: call.tool_call_id.clone(),
                    content,
                    is_error,
                    files: vec![],
                });
                executed_report.push((call.tool_call_id.clone(), title, true));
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
        }
    }
    (results, executed_report)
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
        execute_wave(conn_slot, session_id, jail, mode_cell, &record, caps).await;
    Ok(Some((results, record.context_id, record.task_id)))
}

/// Имя устройства для claim-семантики: стабильное per-install, как у компаньона.
pub fn device_name() -> String {
    let host = gethostname::gethostname().to_string_lossy().to_string();
    format!("linnex-agent@{host}")
}
