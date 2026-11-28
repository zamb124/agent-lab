//! Гибридное исполнение локальных инструментов: когда IDE объявила fs/terminal
//! capabilities, операции выполняются нативно в редакторе (diff виньяетки,
//! видимость в open buffers), иначе — в workspace jail ядра. Поведение и
//! jail-валидация путей идентичны в обоих путях — различается только исполнитель.

use agent_client_protocol as acp;
use linnex_core::WorkspaceJail;

use agent_client_protocol::Client as _;
use crate::ClientCaps;

/// fs-операции, которые IDE умеет исполнять нативно. Остальное — jail ядра:
/// search/edit/shell либо не имеют прямого маппинга v1, либо требуют jail-семантики.
fn ide_delegable(name: &str, caps: ClientCaps) -> bool {
    match name {
        "local_read" => caps.fs_read,
        "local_write" => caps.fs_write,
        _ => false,
    }
}

/// Исполнение одного вызова: нативно в IDE при capability, иначе в jail.
/// Контракт результата идентичен `dispatch::execute_one` — вызывающий код
/// не различает пути исполнения (ноль дублирования обработки).
pub async fn execute_one_hybrid(
    conn: Option<&acp::AgentSideConnection>,
    session_id: &acp::SessionId,
    caps: ClientCaps,
    jail: &WorkspaceJail,
    name: &str,
    args: &serde_json::Value,
) -> Result<String, String> {
    let can_delegate = conn.is_some() && ide_delegable(name, caps);
    if !can_delegate {
        return linnex_core::dispatch::execute_one(jail, name, args);
    }
    let conn = conn.expect("checked above");

    // Путь валидируется ядром ДО делегирования: escape-семантика jail одинакова
    // независимо от того, кто исполняет — IDE или ядро.
    let raw_path = args.get("path").and_then(|v| v.as_str()).unwrap_or("");
    let resolved = match jail.resolve(raw_path, false) {
        Ok(p) => p,
        Err(err) => return Err(format!("{err}")),
    };
    if jail.is_sensitive(&resolved) {
        return Err(format!("access to sensitive path denied: {raw_path}"));
    }

    match name {
        "local_write" => {
            let content = args
                .get("content")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let request = acp::WriteTextFileRequest::new(session_id.clone(), resolved.clone(), content.clone());
            match conn.write_text_file(request).await {
                Ok(_) => Ok(format!(
                    "written {} bytes to {} (via IDE)",
                    content.len(),
                    resolved.display()
                )),
                Err(err) => Err(format!("IDE write_text_file failed: {err}")),
            }
        }
        "local_read" => {
            let request = acp::ReadTextFileRequest::new(session_id.clone(), resolved.clone());
            match conn.read_text_file(request).await {
                Ok(response) => Ok(response.content),
                Err(err) => Err(format!("IDE read_text_file failed: {err}")),
            }
        }
        _ => linnex_core::dispatch::execute_one(jail, name, args),
    }
}
