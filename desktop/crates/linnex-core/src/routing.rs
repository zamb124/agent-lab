//! Подхват волн сессий без своего исполнителя (веб-платформа в браузере): приложение
//! забирает их claim'ом, исполняет на этой машине и коммитит результаты в ту же сессию.
//! Волны, помеченные `device_name` этой машины, исполняет клиент своей сессии — но если
//! он погиб посреди хода, pump подхватывает их как crash recovery после grace-окна.
//! Взаимное исключение с shell-driven исполнителем — серверный claim: shell claim'ит
//! волну до начала исполнения. Живая аренда исключает второй запуск на том же устройстве.

use std::collections::HashMap;
use std::time::{Duration, Instant};

use crate::cancellation::{CancelFlag, LeaseClock, RESUME_GAP};
use crate::contract::{ClientToolLeasePayload, ClientToolPendingItem, ClientToolPendingRecord};
use crate::error::{CoreError, CoreResult};
use crate::execution::Execution;
use crate::platform_client::{PlatformApi, TurnMetadata};
use crate::wave::WaveHost;

const HEARTBEAT_INTERVAL: Duration = Duration::from_secs(crate::contract::CLAIM_TTL_SECONDS / 10);

fn transient_heartbeat_failure(err: &CoreError) -> bool {
    matches!(
        err,
        CoreError::Transport { .. }
            | CoreError::HttpStatus {
                status: 408 | 429 | 500..=599,
                ..
            }
    )
}

/// Право окна, фонового процесса или IDE выполнить одну волну.
/// Отсчёт ведём от отправки запроса, включая задержку сети и подготовку проекта.
pub struct ClaimedWave {
    payload: ClientToolLeasePayload,
    pub(crate) project_id: Option<String>,
    requested: LeaseClock,
}

pub struct IdeWave {
    pub record: ClientToolPendingRecord,
    pub lease: ClaimedWave,
    // Held across delivery, including the HTTP response. A process crash releases it.
    _lock: std::fs::File,
}

impl ClaimedWave {
    async fn acquire(api: &PlatformApi, task_id: &str, device: &str) -> CoreResult<Option<Self>> {
        let payload = ClientToolLeasePayload::new(task_id, device);
        let requested = LeaseClock::start();
        let claim = api.client_tools_claim(&payload).await?;
        if !claim.granted {
            tracing::info!(task_id, claimed_by = ?claim.claimed_by, "local wave already claimed");
            return Ok(None);
        }
        Ok(Some(Self {
            payload,
            project_id: claim.project_id,
            requested,
        }))
    }

    pub async fn acquire_ide(
        api: &PlatformApi,
        target: (&str, &str, &str),
        device: &str,
        jail: &crate::WorkspaceJail,
        cancel: &CancelFlag,
        recovering: bool,
    ) -> CoreResult<Option<IdeWave>> {
        let (flow, context, task) = target;
        let pending = api.client_tools_pending(Some(device)).await?;
        let Some(item) = pending
            .items
            .into_iter()
            .find(|item| matches_ide_turn(item, flow, context, task, device, recovering))
        else {
            return Ok(None);
        };
        let record = item.record;
        let profile = crate::prefs::WorkspaceScope::for_identity(
            &api.connection().host,
            &record.company_id,
            &record.user_id,
            None,
        )
        .profile;
        let (task_dir, _) = crate::execution::task_directory(&profile, &record.session_id, task)?;
        // A new prompt can supersede a still closing wave of the same Task.
        let ids: Vec<_> = record.calls.iter().map(|call| &call.tool_call_id).collect();
        let dir = task_dir
            .join("ide")
            .join(crate::sha256_hex(&serde_json::to_vec(&ids)?));
        if recovering && !dir.join("ide-lease").try_exists()? {
            return Ok(None);
        }
        let lock = crate::paths::open_lock(&dir.join("ide.lock"))?;
        match lock.try_lock() {
            Ok(()) => {}
            Err(std::fs::TryLockError::WouldBlock) => return Ok(None),
            Err(std::fs::TryLockError::Error(e)) => return Err(e.into()),
        }
        if cancel.is_cancelled() {
            return Ok(None);
        }
        let mut identity = serde_json::to_value((
            "ide-lease",
            &profile,
            flow,
            context,
            task,
            &record.session_id,
            device,
            &jail.identity,
            &record.calls,
        ))?;
        identity.sort_all_objects();
        let journal = crate::recovery::Journal::open(
            dir,
            crate::sha256_hex(&serde_json::to_vec(&identity)?),
        )?;
        let saved = recovering
            .then(|| journal.lease().read_lease())
            .transpose()?;
        let lease =
            if let Some((lease_id, project_id)) = saved.filter(|_| item.claimed_by.is_some()) {
                // A matching device name alone is never proof of ownership.
                let payload = ClientToolLeasePayload {
                    task_id: task.into(),
                    device_name: device.into(),
                    lease_id,
                };
                Self::resume(api, payload, project_id, cancel).await?
            } else {
                let Some(lease) = Self::acquire(api, task, device).await? else {
                    return Ok(None);
                };
                if let Err(err) = journal
                    .lease()
                    .save_lease(&lease.payload.lease_id, lease.project_id.as_deref())
                {
                    lease.release(api).await?;
                    return Err(err);
                }
                lease
            };
        Ok(Some(IdeWave {
            record,
            lease,
            _lock: lock,
        }))
    }

    /// Окно уже получило аренду. Проверяем её на платформе перед первым
    /// локальным действием, даже если IPC пришёл после сна или перезагрузки.
    pub(crate) async fn resume(
        api: &PlatformApi,
        payload: ClientToolLeasePayload,
        project_id: Option<String>,
        cancel: &CancelFlag,
    ) -> CoreResult<Self> {
        let requested = Self::verify(api, &payload, cancel, HEARTBEAT_INTERVAL).await?;
        Ok(Self {
            payload,
            project_id,
            requested,
        })
    }

    async fn verify(
        api: &PlatformApi,
        payload: &ClientToolLeasePayload,
        cancel: &CancelFlag,
        timeout: Duration,
    ) -> CoreResult<LeaseClock> {
        let requested = LeaseClock::start();
        let reply = tokio::select! {
            biased;
            () = cancel.wait_for_stop_request() => return Err(std::io::Error::other("local task cancelled").into()),
            result = tokio::time::timeout(timeout, api.client_tools_refresh(payload)) =>
                result.map_err(|_| std::io::Error::other("local lease verification timed out"))??,
        };
        if !reply.refreshed || requested.elapsed() >= timeout {
            return Err(std::io::Error::other("local task lease no longer active").into());
        }
        Ok(requested)
    }

    pub fn payload(&self) -> &ClientToolLeasePayload {
        &self.payload
    }

    pub async fn release(self, api: &PlatformApi) -> CoreResult<bool> {
        Ok(api.client_tools_release(&self.payload).await?.released)
    }

    /// При потере аренды ждём закрытия карточки или процесса и отбрасываем ответ.
    pub(crate) async fn run<T>(
        &self,
        api: &PlatformApi,
        cancel: &CancelFlag,
        operation: impl std::future::Future<Output = T>,
    ) -> Option<T> {
        self.monitor(api, cancel, operation, HEARTBEAT_INTERVAL)
            .await
    }

    async fn monitor<T>(
        &self,
        api: &PlatformApi,
        cancel: &CancelFlag,
        operation: impl std::future::Future<Output = T>,
        interval: Duration,
    ) -> Option<T> {
        let mut confirmed = self.requested;
        if !cancel.set_lease(Some(confirmed)) {
            return None;
        }
        tokio::pin!(operation);
        loop {
            let next = async {
                tokio::time::sleep(interval).await;
                if confirmed.remaining().is_zero() {
                    return None;
                }
                let sent = LeaseClock::start();
                Some((sent, api.client_tools_refresh(&self.payload).await))
            };
            tokio::select! {
                biased;
                () = cancel.wait_for_resume(confirmed) => {
                    // Сбрасываем в том числе неподтверждённый запрос, отправленный
                    // до сна. Обычная терпимость к временным сбоям здесь опасна.
                    let timeout = confirmed.remaining().min(RESUME_GAP);
                    if timeout.is_zero() {
                        break;
                    }
                    match Self::verify(api, &self.payload, cancel, timeout).await {
                        Ok(sent) if cancel.set_lease(Some(sent)) => confirmed = sent,
                        _ => break,
                    }
                }
                reply = tokio::time::timeout(confirmed.remaining(), next) => {
                    match reply {
                        Ok(Some((sent, Ok(reply)))) if reply.refreshed && cancel.set_lease(Some(sent)) => confirmed = sent,
                        Ok(Some((_, Err(err)))) if transient_heartbeat_failure(&err) && !confirmed.remaining().is_zero() => {
                            tracing::warn!(kind = err.kind(), "local task heartbeat interrupted");
                        }
                        _ => break,
                    }
                }
                result = &mut operation => {
                    return cancel.set_lease(None).then_some(result);
                }
            }
        }
        cancel.cancel();
        drop(operation.await);
        None
    }
}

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

// На одном устройстве могут одновременно работать окно, pump и несколько IDE.
// Только ACP получает от Flows вызовы без серверной ревизии каталога.
fn matches_ide_turn(
    item: &ClientToolPendingItem,
    flow: &str,
    context: &str,
    task: &str,
    device: &str,
    recovering: bool,
) -> bool {
    let record = &item.record;
    (item.claimed_by.is_none() || (recovering && item.claimed_by.as_deref() == Some(device)))
        && record.flow_id == flow
        && record.context_id == context
        && record.task_id == task
        && is_ide_record(record, device)
}

/// Чтение каталога не объявляет присутствие и не захватывает аренду.
pub async fn pending_ide_sessions(
    api: &PlatformApi,
    device: &str,
) -> CoreResult<Vec<(String, Option<String>)>> {
    Ok(api
        .client_tools_pending(None)
        .await?
        .items
        .into_iter()
        .map(|item| item.record)
        .filter(|record| is_ide_record(record, device))
        .map(|record| {
            (
                format!("{}:{}", record.flow_id, record.context_id),
                Some(record.created_at),
            )
        })
        .collect())
}

fn is_ide_record(record: &ClientToolPendingRecord, device: &str) -> bool {
    record.device_name.as_deref() == Some(device)
        && !record.calls.is_empty()
        && record
            .calls
            .iter()
            .all(|call| call.workspace_revision.is_none())
}

fn is_claimable(item: &ClientToolPendingItem, device_name: &str) -> bool {
    let binding_ok = match item.record.device_name.as_deref() {
        None => true,
        Some(bound) => bound == device_name,
    };
    binding_ok
        && item.claimed_by.is_none()
        && !item.record.calls.is_empty()
        && item
            .record
            .calls
            .iter()
            .all(|call| call.workspace_revision.is_some())
}

/// Один проход: claim → исполнение → коммит. Возвращает число исполненных волн.
/// Коммит не прошёл — claim освобождается, волну подхватит следующий проход или другое устройство.
pub async fn dispatch_pending<H: WaveHost>(
    api: &PlatformApi,
    host: &H,
    device_name: &str,
    tracker: &mut PumpTracker,
) -> CoreResult<usize> {
    let pending = api.client_tools_pending(Some(device_name)).await?;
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
        let Some(claim) = ClaimedWave::acquire(api, &record.task_id, device_name).await? else {
            continue;
        };
        let execution = match Execution::open(
            api.connection(),
            claim.project_id.as_deref(),
            &record.flow_id,
            &record.session_id,
            &record.task_id,
        ) {
            Ok(task) => task,
            Err(err) => {
                claim.release(api).await?;
                return Err(err);
            }
        };
        let Some(results) = execution.run_with_lease(&claim, host, &record.calls).await else {
            continue;
        };
        let committed = api
            .a2a(record.flow_id.clone())
            .send_tool_results(
                &record.context_id,
                claim.payload(),
                &results,
                &TurnMetadata::default(),
                |_| {},
                None,
            )
            .await;
        if let Err(err) = committed {
            claim.release(api).await?;
            return Err(err);
        }
        executed += 1;
    }
    Ok(executed)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cancellation::CLAIM_TTL;
    use crate::contract::ClientToolCallSpec;

    #[test]
    fn each_claim_has_a_distinct_lease_even_for_the_same_task_and_device() {
        let first = ClientToolLeasePayload::new("task", "laptop");
        let next = ClientToolLeasePayload::new("task", "laptop");
        assert_ne!(first.lease_id, next.lease_id);
        assert!((1..=64).contains(&first.lease_id.len()));
    }

    #[tokio::test]
    async fn late_claim_cannot_start_local_work() {
        let api = PlatformApi::with_http_client(
            crate::platform_client::PlatformConnection::new("http://127.0.0.1", "test"),
            reqwest::Client::builder().no_proxy().build().unwrap(),
        );
        let claim = ClaimedWave {
            payload: ClientToolLeasePayload::new("task", "device"),
            project_id: None,
            requested: LeaseClock::after_sleep(CLAIM_TTL),
        };
        let cancel = CancelFlag::default();
        let result: Option<()> = claim
            .run(&api, &cancel, async { panic!("expired wave started") })
            .await;
        assert!(result.is_none());
        assert!(cancel.is_cancelled());
    }

    #[tokio::test]
    async fn window_verifies_its_lease_then_handles_network_error_renewal_and_refusal() {
        use tiny_http::{Response, Server};
        let server = Server::http("127.0.0.1:0").unwrap();
        let api = PlatformApi::with_http_client(
            crate::platform_client::PlatformConnection::new(
                format!("http://{}", server.server_addr()),
                "test",
            ),
            reqwest::Client::builder().no_proxy().build().unwrap(),
        );
        let payload = ClientToolLeasePayload::new("task", "device");
        let expected = payload.clone();
        let server_thread = std::thread::spawn(move || {
            for (code, refreshed) in [
                (200, false),
                (200, true),
                (503, false),
                (200, true),
                (200, false),
            ] {
                let mut request = server
                    .recv_timeout(Duration::from_secs(4))
                    .unwrap()
                    .unwrap();
                assert_eq!(request.url(), "/flows/api/v1/client-tools/refresh");
                let lease: ClientToolLeasePayload =
                    serde_json::from_reader(request.as_reader()).unwrap();
                assert_eq!(lease, expected);
                request
                    .respond(
                        Response::from_string(
                            serde_json::json!({"refreshed":refreshed}).to_string(),
                        )
                        .with_status_code(code as u16),
                    )
                    .unwrap();
            }
        });
        let flag = CancelFlag::default();
        assert!(ClaimedWave::resume(&api, payload.clone(), None, &flag)
            .await
            .is_err());
        let claim = ClaimedWave::resume(&api, payload, None, &flag)
            .await
            .unwrap();
        let work = async {
            flag.wait().await;
            "late result"
        };
        let outcome = tokio::time::timeout(
            Duration::from_secs(4),
            claim.monitor(&api, &flag, work, Duration::from_millis(5)),
        )
        .await
        .unwrap();
        assert!(outcome.is_none());
        assert!(flag.is_cancelled());
        server_thread.join().unwrap();
    }

    #[tokio::test]
    async fn resume_offline_blocks_ready_write_before_lease_expiry() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let dir = tempfile::tempdir().unwrap();
        let target = dir.path().join("late.txt");
        let api = PlatformApi::with_http_client(
            crate::platform_client::PlatformConnection::new(format!("http://{addr}"), "test"),
            reqwest::Client::builder().no_proxy().build().unwrap(),
        );
        let claim = ClaimedWave {
            payload: ClientToolLeasePayload::new("task", "device"),
            project_id: None,
            requested: LeaseClock::start(),
        };
        let flag = CancelFlag::default();
        let work = async {
            drop(listener);
            flag.suspend_during_lease();
            tokio::task::yield_now().await;
            if !flag.is_cancelled() {
                std::fs::write(&target, "late").unwrap();
            }
            "unconfirmed"
        };
        assert_eq!(claim.run(&api, &flag, work).await, None);
        assert!(flag.is_cancelled());
        assert!(!target.exists());
        assert!(!claim.requested.remaining().is_zero());
    }

    #[tokio::test]
    async fn only_fresh_positive_refresh_allows_work_after_resume() {
        use tiny_http::{Response, Server};
        for (status, granted) in [(200, true), (200, false), (503, false)] {
            let server = Server::http("127.0.0.1:0").unwrap();
            let api = PlatformApi::with_http_client(
                crate::platform_client::PlatformConnection::new(
                    format!("http://{}", server.server_addr()),
                    "test",
                ),
                reqwest::Client::builder().no_proxy().build().unwrap(),
            );
            let claim = ClaimedWave {
                payload: ClientToolLeasePayload::new("task", "device"),
                project_id: None,
                requested: LeaseClock::start(),
            };
            let expected = claim.payload.clone();
            let responder = std::thread::spawn(move || {
                let mut request = server
                    .recv_timeout(Duration::from_secs(30))
                    .unwrap()
                    .unwrap();
                assert_eq!(request.url(), "/flows/api/v1/client-tools/refresh");
                let payload: ClientToolLeasePayload =
                    serde_json::from_reader(request.as_reader()).unwrap();
                assert_eq!(payload, expected);
                request
                    .respond(
                        Response::from_string(serde_json::json!({"refreshed":granted}).to_string())
                            .with_status_code(status as u16),
                    )
                    .unwrap();
            });
            let flag = CancelFlag::default();
            let work = async {
                if granted {
                    flag.suspend_during_lease();
                } else {
                    flag.simulate_pause();
                }
                tokio::task::yield_now().await;
                assert_eq!(flag.is_cancelled(), !granted);
                "done"
            };
            assert_eq!(
                claim.run(&api, &flag, work).await,
                granted.then_some("done")
            );
            responder.join().unwrap();
        }
    }

    #[test]
    fn permission_and_protocol_failures_stop_renewal() {
        for status in [400, 403, 404, 409, 422] {
            assert!(!transient_heartbeat_failure(&CoreError::HttpStatus {
                operation: "refresh".into(),
                status,
                body: String::new(),
            }));
        }
        assert!(!transient_heartbeat_failure(&CoreError::Unauthorized {
            operation: "refresh".into()
        }));
        assert!(!transient_heartbeat_failure(
            &CoreError::MalformedResponse {
                operation: "refresh".into(),
                detail: String::new(),
            }
        ));
    }

    #[tokio::test]
    async fn hanging_refresh_cannot_outlive_the_confirmed_deadline() {
        let server = tiny_http::Server::http("127.0.0.1:0").unwrap();
        let api = PlatformApi::with_http_client(
            crate::platform_client::PlatformConnection::new(
                format!("http://{}", server.server_addr()),
                "test",
            ),
            reqwest::Client::builder().no_proxy().build().unwrap(),
        );
        let claim = ClaimedWave {
            payload: ClientToolLeasePayload::new("task", "device"),
            project_id: None,
            requested: LeaseClock::after_sleep(CLAIM_TTL - Duration::from_millis(500)),
        };
        let flag = CancelFlag::default();
        let work = async {
            flag.wait().await;
            "too late"
        };
        let result = tokio::time::timeout(
            Duration::from_secs(3),
            claim.monitor(&api, &flag, work, Duration::from_millis(5)),
        )
        .await
        .unwrap();
        assert!(result.is_none());
        assert!(flag.is_cancelled());
        assert!(server
            .recv_timeout(Duration::from_secs(1))
            .unwrap()
            .is_some());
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
                    workspace_revision: Some("on_device".into()),
                }],
                device_name: device_name.map(str::to_string),
                created_at: "2026-01-01T00:00:00Z".into(),
            },
            claimed_by: claimed_by.map(str::to_string),
        }
    }

    #[test]
    fn ide_and_desktop_cannot_claim_each_others_calls() {
        let mut wave = item(Some("me"), None);
        let ours =
            |item: &ClientToolPendingItem| matches_ide_turn(item, "f", "c", "t", "me", false);
        assert!(!ours(&wave));
        let desktop_call = wave.record.calls[0].clone();
        wave.record.calls[0].workspace_revision = None;
        assert!(ours(&wave));
        assert!(!is_claimable(&wave, "me"));
        assert!(!matches_ide_turn(&wave, "other", "c", "t", "me", false));
        assert!(!matches_ide_turn(&wave, "f", "other", "t", "me", false));
        assert!(!matches_ide_turn(&wave, "f", "c", "other", "me", false));
        assert!(!matches_ide_turn(&wave, "f", "c", "t", "other", false));
        wave.claimed_by = Some("me".into());
        assert!(!ours(&wave));
        assert!(matches_ide_turn(&wave, "f", "c", "t", "me", true));
        wave.claimed_by = Some("other".into());
        assert!(!matches_ide_turn(&wave, "f", "c", "t", "me", true));
        wave.claimed_by = None;
        wave.record.calls.push(desktop_call);
        assert!(!ours(&wave));
        assert!(!is_claimable(&wave, "me"));
        wave.record.calls.clear();
        assert!(!ours(&wave));
        assert!(!is_claimable(&wave, "me"));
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
