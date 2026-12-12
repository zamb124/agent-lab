//! Подхват волн сессий без своего исполнителя (веб-платформа в браузере): приложение
//! забирает их claim'ом, исполняет на этой машине и коммитит результаты в ту же сессию.
//! Волны, помеченные `device_name`, исполняет клиент своей сессии — здесь они не трогаются.

use crate::contract::ClientToolPendingItem;
use crate::file_transfer::FileTransferClient;
use crate::platform_client::PlatformApi;
use crate::error::CoreResult;
use crate::wave::{execute_wave, WaveHost};
use crate::workspace_jail::WorkspaceJail;

fn is_claimable(item: &ClientToolPendingItem, device_name: &str) -> bool {
    item.record.device_name.is_none()
        && item
            .claimed_by
            .as_deref()
            .is_none_or(|owner| owner == device_name)
}

/// Один проход: claim → исполнение → коммит. Возвращает число исполненных волн.
/// Коммит не прошёл — claim освобождается, волну подхватит следующий проход или другое устройство.
pub async fn dispatch_pending<H: WaveHost>(
    api: &PlatformApi,
    host: &H,
    workspace: Option<&WorkspaceJail>,
    device_name: &str,
) -> CoreResult<usize> {
    let pending = api.client_tools_pending().await?;
    let mut executed = 0;
    for item in pending.items {
        if !is_claimable(&item, device_name) {
            continue;
        }
        let record = item.record;
        if !api
            .client_tools_claim(&record.task_id, device_name)
            .await?
            .granted
        {
            continue;
        }
        let transfer = FileTransferClient::new(
            api.connection().clone(),
            record.flow_id.clone(),
            record.session_id.clone(),
        )?;
        let results = execute_wave(host, workspace, Some(&transfer), &record.calls).await;
        let committed = api
            .a2a(record.flow_id.clone())
            .send_tool_results(&record.context_id, &record.task_id, &results, |_| {}, None)
            .await;
        if let Err(err) = committed {
            api.client_tools_release(&record.task_id, device_name)
                .await?;
            return Err(err);
        }
        executed += 1;
    }
    Ok(executed)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::contract::{ClientToolCallSpec, ClientToolPendingRecord};

    fn item(device_name: Option<&str>, claimed_by: Option<&str>) -> ClientToolPendingItem {
        ClientToolPendingItem {
            record: ClientToolPendingRecord {
                task_id: "t".into(),
                context_id: "c".into(),
                session_id: "f:c".into(),
                flow_id: "f".into(),
                user_id: "u".into(),
                company_id: "co".into(),
                question: String::new(),
                calls: vec![ClientToolCallSpec {
                    tool_call_id: "1".into(),
                    name: "local_read".into(),
                    arguments: serde_json::Map::new(),
                    node_id: "n".into(),
                }],
                device_name: device_name.map(str::to_string),
                created_at: "2026-01-01T00:00:00Z".into(),
            },
            claimed_by: claimed_by.map(str::to_string),
        }
    }

    #[test]
    fn only_waves_without_session_executor_are_claimable() {
        assert!(is_claimable(&item(None, None), "me"));
        assert!(is_claimable(&item(None, Some("me")), "me"));
        assert!(!is_claimable(&item(None, Some("other")), "me"));
        assert!(!is_claimable(&item(Some("ide"), None), "me"));
    }
}
