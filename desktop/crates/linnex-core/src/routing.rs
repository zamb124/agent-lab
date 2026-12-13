//! Подхват волн сессий без своего исполнителя (веб-платформа в браузере): приложение
//! забирает их claim'ом, исполняет на этой машине и коммитит результаты в ту же сессию.
//! Волны, помеченные `device_name` этой машины, исполняет клиент своей сессии — но если
//! он погиб посреди хода, pump подхватывает их как crash recovery после grace-окна.
//! Взаимное исключение с shell-driven исполнителем — серверный claim: shell claim'ит
//! волну до начала исполнения. Живая аренда исключает второй запуск на том же устройстве.

use std::collections::HashMap;
use std::time::{Duration, Instant};

use crate::contract::{ClientToolLeasePayload, ClientToolPendingItem};
use crate::error::CoreResult;
use crate::execution::Execution;
use crate::platform_client::PlatformApi;
use crate::wave::WaveHost;

/// Окно приоритета клиента своей сессии: pump не трогает свежие self-bound волны —
/// shell-driven исполнитель получает interrupt по SSE и claim'ит волну за доли секунды.
/// Нетронутая волна старше окна — признак погибшего исполнителя, pump подхватывает её.
pub const SELF_BOUND_GRACE: Duration = Duration::from_secs(30);

/// Трекер «первого наблюдения» self-bound волн между проходами pump'а.
/// Намеренно in-memory: перезапуск приложения просто открывает окно заново,
/// что для recovery-пути безопасно (волна живёт до TTL сервера).
pub struct PumpTracker {
    first_seen: HashMap<String, Instant>,
    grace: Duration,
}

impl Default for PumpTracker {
    fn default() -> Self {
        Self::with_grace(SELF_BOUND_GRACE)
    }
}

impl PumpTracker {
    pub fn new() -> Self {
        Self::default()
    }

    /// Трекер со сжатым окном — e2e-драйвер не ждёт production-минуту на recovery.
    pub fn with_grace(grace: Duration) -> Self {
        Self {
            first_seen: HashMap::new(),
            grace,
        }
    }

    /// true — волна наблюдается нетронутой дольше grace-окна: shell её не подхватил.
    fn matured(&mut self, task_id: &str) -> bool {
        let grace = self.grace;
        let first = self
            .first_seen
            .entry(task_id.to_owned())
            .or_insert_with(Instant::now);
        first.elapsed() >= grace
    }

    /// Забывает волны, ушедшие из pending-индекса (исполнены или истёк TTL).
    fn retain(&mut self, pending: &[ClientToolPendingItem]) {
        self.first_seen
            .retain(|task_id, _| pending.iter().any(|item| item.record.task_id == *task_id));
    }
}

fn is_claimable(item: &ClientToolPendingItem, device_name: &str) -> bool {
    let binding_ok = match item.record.device_name.as_deref() {
        None => true,
        Some(bound) => bound == device_name,
    };
    binding_ok && item.claimed_by.is_none()
}

/// Один проход: claim → исполнение → коммит. Возвращает число исполненных волн.
/// Коммит не прошёл — claim освобождается, волну подхватит следующий проход или другое устройство.
pub async fn dispatch_pending<H: WaveHost>(
    api: &PlatformApi,
    host: &H,
    device_name: &str,
    tracker: &mut PumpTracker,
) -> CoreResult<usize> {
    let pending = api.client_tools_pending(device_name).await?;
    tracker.retain(&pending.items);
    let mut executed = 0;
    for item in pending.items {
        if !is_claimable(&item, device_name) {
            continue;
        }
        // Self-bound волна без активного claim'а ждёт grace-окно: приоритет shell-driven
        // исполнителя своей сессии. Зрелая нетронутая волна — crash recovery.
        if item.record.device_name.as_deref() == Some(device_name)
            && !tracker.matured(&item.record.task_id)
        {
            continue;
        }
        let record = item.record;
        let lease = ClientToolLeasePayload::new(&record.task_id, device_name);
        let claim = api.client_tools_claim(&lease).await?;
        if !claim.granted {
            continue;
        }
        let execution = match Execution::open(
            api.connection(),
            claim.project_id.as_deref(),
            &record.flow_id,
            &record.session_id,
            &record.task_id,
        ) {
            Ok(task) => task,
            Err(err) => {
                api.client_tools_release(&lease).await?;
                return Err(err);
            }
        };
        // Keep-alive lease на время исполнения: approval пользователя может длиться
        // дольше 600s claim-lease — без refresh sweeper дедлайна закрыл бы волну посреди
        // подтверждения. Обрыв refresh не фатален: lease переживает минуты партиции,
        // а потерянный claim сервер отклонит на коммите результатов.
        let keepalive_api = api.clone();
        let keepalive_lease = lease.clone();
        let lost = execution.claim_lost.clone();
        let keepalive = tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_secs(60)).await;
                match keepalive_api.client_tools_refresh(&keepalive_lease).await {
                    Ok(reply) if !reply.refreshed => {
                        lost.store(true, std::sync::atomic::Ordering::Release);
                        break;
                    }
                    Ok(_) => {}
                    Err(err) => {
                        tracing::warn!(kind = err.kind(), "local task heartbeat interrupted")
                    }
                }
            }
        });
        let results = execution.run(host, &record.calls).await;
        keepalive.abort();
        if execution
            .claim_lost
            .load(std::sync::atomic::Ordering::Acquire)
        {
            continue;
        }
        let committed = api
            .a2a(record.flow_id.clone())
            .send_tool_results(&record.context_id, &record.task_id, &results, |_| {}, None)
            .await;
        if let Err(err) = committed {
            api.client_tools_release(&lease).await?;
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

    #[test]
    fn each_claim_has_a_distinct_lease_even_for_the_same_task_and_device() {
        let first = ClientToolLeasePayload::new("task", "laptop");
        let next = ClientToolLeasePayload::new("task", "laptop");
        assert_ne!(first.lease_id, next.lease_id);
        assert!((1..=64).contains(&first.lease_id.len()));
    }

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
                    workspace_revision: None,
                }],
                device_name: device_name.map(str::to_string),
                created_at: "2026-01-01T00:00:00Z".into(),
            },
            claimed_by: claimed_by.map(str::to_string),
        }
    }

    #[test]
    fn unbound_and_self_bound_waves_are_claimable() {
        assert!(is_claimable(&item(None, None), "me"));
        assert!(!is_claimable(&item(None, Some("me")), "me"));
        assert!(!is_claimable(&item(None, Some("other")), "me"));
        // Self-bound — claimable: crash recovery погибшего shell-driven исполнителя
        assert!(is_claimable(&item(Some("me"), None), "me"));
        assert!(!is_claimable(&item(Some("me"), Some("me")), "me"));
        // Волны другого устройства — никогда
        assert!(!is_claimable(&item(Some("ide"), None), "me"));
        assert!(!is_claimable(&item(Some("ide"), Some("me")), "me"));
    }

    #[test]
    fn self_bound_wave_matures_only_after_grace() {
        let mut tracker = PumpTracker::new();
        assert!(!tracker.matured("wave-1"));
        tracker.first_seen.insert(
            "wave-1".into(),
            Instant::now() - SELF_BOUND_GRACE - Duration::from_secs(1),
        );
        assert!(tracker.matured("wave-1"));
    }

    #[test]
    fn tracker_forgets_waves_gone_from_pending() {
        let mut tracker = PumpTracker::new();
        let _ = tracker.matured("t");
        let _ = tracker.matured("wave-2");
        tracker.retain(&[item(None, None)]);
        assert_eq!(tracker.first_seen.len(), 1);
        assert!(tracker.first_seen.contains_key("t"));
    }
}
