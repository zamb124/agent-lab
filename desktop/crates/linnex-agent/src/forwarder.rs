//! События хода платформы → обновления ACP: текст ответа, карточки серверных инструментов,
//! план и привязка разговора. Один экземпляр на ход: первичный поток и продолжения после волн.

use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use agent_client_protocol as acp;
use linnex_core::platform_client::{is_interrupted_state, PromptEvent};
use linnex_core::session_registry;
use serde::Deserialize;

use crate::notifier::Notifier;
use crate::SharedState;

const PLAN_TOOL: &str = "agent_plan_write";
const HANDOFF_TOOL: &str = "handoff_to_flow";

/// Превью результата серверного инструмента: полный результат остаётся в ленте платформы.
const RESULT_PREVIEW_CHARS: usize = 500;
const MAX_DEEP_LINKS: usize = 8;

/// Ключи результата, которые адресуют объекты платформы, и REST-пути этих объектов.
const DEEP_LINK_PATHS: &[(&str, &str)] = &[("work_item_id", "worktracker/api/v1/work-items")];

/// Аргументы `agent_plan_write` (`AgentPlanStepWriteInput` платформы).
#[derive(Deserialize)]
struct PlanWriteArgs {
    steps: Vec<PlanStepArgs>,
}

#[derive(Deserialize)]
struct PlanStepArgs {
    title: String,
    status: PlanStepStatus,
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum PlanStepStatus {
    Pending,
    InProgress,
    Completed,
    NeedHelp,
    Failed,
}

#[derive(Deserialize)]
struct HandoffArgs {
    target_flow_id: String,
}

/// Сессия, к которой относятся события хода.
pub struct ForwardTarget {
    pub session_id: acp::SessionId,
    pub host: String,
    pub flow_id: String,
    pub cwd: PathBuf,
    /// Номер хода: привязка пишется в сессию, только пока этот ход в ней текущий.
    pub turn: u64,
}

pub struct Forwarder {
    notifier: Notifier,
    state: SharedState,
    target: ForwardTarget,
    context_id: Option<String>,
    task_id: Option<String>,
    registry_bound: bool,
    last_state: Option<String>,
    last_plan: Option<Vec<acp::PlanEntry>>,
    delivery_failed: bool,
    errors: Vec<String>,
}

impl Forwarder {
    pub fn new(
        notifier: Notifier,
        state: SharedState,
        target: ForwardTarget,
        context_id: Option<String>,
        task_id: Option<String>,
    ) -> Self {
        Self {
            notifier,
            state,
            target,
            context_id,
            task_id,
            registry_bound: false,
            last_state: None,
            last_plan: None,
            delivery_failed: false,
            errors: Vec::new(),
        }
    }

    pub fn context_id(&self) -> Option<&str> {
        self.context_id.as_deref()
    }

    pub fn wave_target(&self) -> Option<(&str, &str, &str)> {
        Some((
            &self.target.flow_id,
            self.context_id.as_deref()?,
            self.task_id.as_deref()?,
        ))
    }

    /// Платформа припарковала ход (`input-required`): его может ждать волна `local_*`.
    pub fn interrupted(&self) -> bool {
        self.last_state.as_deref().is_some_and(is_interrupted_state)
    }

    /// Перед коммитом волны: состояние хода снова определяет только его продолжение.
    pub fn begin_continuation(&mut self) {
        self.last_state = None;
    }

    /// Ошибки хода, которые пользователь должен увидеть: кадры, которые не удалось разобрать,
    /// и запись локального реестра сессий.
    pub fn take_errors(&mut self) -> Vec<String> {
        std::mem::take(&mut self.errors)
    }

    pub fn forward(&mut self, event: PromptEvent) {
        match event {
            PromptEvent::Text(text) => self.queue(acp::SessionUpdate::AgentMessageChunk(
                acp::ContentChunk::new(text.into()),
            )),
            PromptEvent::ServerToolCall {
                tool_call_id,
                name,
                arguments,
            } => self.server_tool_call(&tool_call_id, &name, arguments),
            PromptEvent::ServerToolResult {
                tool_call_id,
                result,
                ..
            } => self.server_tool_result(&tool_call_id, &result),
            PromptEvent::ContextBound {
                context_id,
                task_id,
            } => self.bind(context_id, task_id),
            PromptEvent::StateChanged(state) => self.last_state = Some(state),
            PromptEvent::Finished(state) => {
                tracing::info!(%state, "platform turn finished");
                self.last_state = Some(state);
            }
            PromptEvent::StreamError(err) => {
                tracing::warn!(%err, "platform stream frame is not parsed");
                self.errors
                    .push(format!("Ошибка протокола платформы: {err}"));
            }
        }
    }

    fn queue(&mut self, update: acp::SessionUpdate) {
        if let Err(err) = self.notifier.queue(&self.target.session_id, update) {
            if !self.delivery_failed {
                self.delivery_failed = true;
                self.errors
                    .push(format!("Обновления хода не доставлены в IDE: {err}"));
            }
        }
    }

    /// Серверный вызов — карточка in_progress: в IDE видна вся работа агента, не только
    /// локальные волны. Handoff подписан целевым агентом, `agent_plan_write` рисуется планом ACP.
    fn server_tool_call(&mut self, tool_call_id: &str, name: &str, arguments: serde_json::Value) {
        let title = match name {
            HANDOFF_TOOL => match HandoffArgs::deserialize(&arguments) {
                Ok(handoff) => format!("Передача субагенту {}", handoff.target_flow_id),
                Err(err) => {
                    self.errors.push(format!("Аргументы {HANDOFF_TOOL}: {err}"));
                    name.to_string()
                }
            },
            _ => name.to_string(),
        };
        let plan = (name == PLAN_TOOL).then(|| plan_entries(&arguments));
        let call = acp::ToolCall::new(server_call_id(tool_call_id), title)
            .kind(acp::ToolKind::Other)
            .status(acp::ToolCallStatus::InProgress)
            .raw_input(arguments)
            .meta(self.platform_meta(Vec::new()));
        self.queue(acp::SessionUpdate::ToolCall(call));
        match plan {
            Some(Ok(entries)) => self.plan(entries),
            Some(Err(err)) => self.errors.push(err),
            None => {}
        }
    }

    /// Платформа шлёт план целиком на каждый вызов; IDE получает его, только когда он изменился.
    fn plan(&mut self, entries: Vec<acp::PlanEntry>) {
        if self.last_plan.as_ref() == Some(&entries) {
            return;
        }
        self.last_plan = Some(entries.clone());
        self.queue(acp::SessionUpdate::Plan(acp::Plan::new(entries)));
    }

    fn server_tool_result(&mut self, tool_call_id: &str, result: &serde_json::Value) {
        let text = match result {
            serde_json::Value::String(text) => text.clone(),
            other => other.to_string(),
        };
        let preview: String = text.chars().take(RESULT_PREVIEW_CHARS).collect();
        let fields = acp::ToolCallUpdateFields::new()
            .status(acp::ToolCallStatus::Completed)
            .content(vec![acp::ToolCallContent::from(preview)]);
        let update = acp::ToolCallUpdate::new(server_call_id(tool_call_id), fields)
            .meta(self.platform_meta(deep_links(&self.target.host, result)));
        self.queue(acp::SessionUpdate::ToolCallUpdate(update));
    }

    /// `_meta.platform` — точка расширения ACP: откуда пришло исполнение и ссылки на объекты
    /// платформы, которые IDE может открыть в браузере.
    fn platform_meta(&self, deep_links: Vec<String>) -> acp::Meta {
        let mut platform = serde_json::Map::new();
        platform.insert("host".into(), self.target.host.clone().into());
        if let Some(context_id) = &self.context_id {
            platform.insert("contextId".into(), context_id.clone().into());
        }
        if !deep_links.is_empty() {
            platform.insert("deepLinks".into(), deep_links.into());
        }
        let mut meta = acp::Meta::new();
        meta.insert("platform".into(), platform.into());
        meta
    }

    /// Привязка разговора пишется в сессию сразу: отмена посреди волны должна знать task_id.
    /// Реестр папок — раз за ход и при смене разговора: время последней активности для session/list.
    fn bind(&mut self, context_id: String, task_id: String) {
        let context_changed = self.context_id.as_deref() != Some(context_id.as_str());
        let task_changed = self.task_id.as_deref() != Some(task_id.as_str());
        if context_changed || task_changed {
            let mut state = self.state.borrow_mut();
            if let Some(session) = state
                .sessions
                .get_mut(&*self.target.session_id.0)
                .filter(|session| session.active_turn.get() == Some(self.target.turn))
            {
                session.context_id = Some(context_id.clone());
                session.task_id = Some(task_id.clone());
            }
        }
        if context_changed || !self.registry_bound {
            self.registry_bound = true;
            let platform_session_id = format!("{}:{context_id}", self.target.flow_id);
            let written = rfc3339_now().and_then(|now| {
                session_registry::bind_session(&platform_session_id, &self.target.cwd, &now)
                    .map_err(|err| err.to_string())
            });
            if let Err(err) = written {
                self.errors
                    .push(format!("Привязка разговора к папке не сохранена: {err}"));
            }
        }
        self.context_id = Some(context_id);
        self.task_id = Some(task_id);
    }
}

fn server_call_id(tool_call_id: &str) -> String {
    format!("srv-{tool_call_id}")
}

fn plan_entries(arguments: &serde_json::Value) -> Result<Vec<acp::PlanEntry>, String> {
    let plan = PlanWriteArgs::deserialize(arguments)
        .map_err(|err| format!("Аргументы {PLAN_TOOL}: {err}"))?;
    Ok(plan
        .steps
        .into_iter()
        .map(|step| {
            // need_help и failed не имеют аналога в ACP: шаг не выполнен, это Pending.
            let status = match step.status {
                PlanStepStatus::InProgress => acp::PlanEntryStatus::InProgress,
                PlanStepStatus::Completed => acp::PlanEntryStatus::Completed,
                PlanStepStatus::Pending | PlanStepStatus::NeedHelp | PlanStepStatus::Failed => {
                    acp::PlanEntryStatus::Pending
                }
            };
            acp::PlanEntry::new(step.title, acp::PlanEntryPriority::Medium, status)
        })
        .collect())
}

fn deep_links(host: &str, result: &serde_json::Value) -> Vec<String> {
    let mut links = Vec::new();
    collect_deep_links(host, result, &mut links);
    links.truncate(MAX_DEEP_LINKS);
    links
}

fn collect_deep_links(host: &str, value: &serde_json::Value, links: &mut Vec<String>) {
    match value {
        serde_json::Value::Object(map) => {
            for (key, nested) in map {
                if let (Some(id), Some((_, path))) = (
                    nested.as_str().filter(|id| !id.is_empty()),
                    DEEP_LINK_PATHS.iter().find(|(name, _)| name == key),
                ) {
                    links.push(format!("{host}/{path}/{id}"));
                }
                collect_deep_links(host, nested, links);
            }
        }
        serde_json::Value::Array(items) => {
            for item in items {
                collect_deep_links(host, item, links);
            }
        }
        _ => {}
    }
}

/// Текущее время UTC в RFC 3339 — формат `updated_at` реестра привязок.
fn rfc3339_now() -> Result<String, String> {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|err| format!("system clock is before 1970: {err}"))?
        .as_secs();
    let seconds = i64::try_from(seconds).map_err(|err| format!("system clock: {err}"))?;
    let (year, month, day) = civil_from_days(seconds.div_euclid(86_400));
    let of_day = seconds.rem_euclid(86_400);
    Ok(format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        of_day / 3600,
        of_day % 3600 / 60,
        of_day % 60
    ))
}

/// Дата по числу дней от 1970-01-01 в пролептическом григорианском календаре (алгоритм Хиннанта).
fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let shifted = days + 719_468;
    let era = shifted.div_euclid(146_097);
    let day_of_era = shifted.rem_euclid(146_097);
    let year_of_era =
        (day_of_era - day_of_era / 1460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let month_index = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * month_index + 2) / 5 + 1;
    let month = if month_index < 10 {
        month_index + 3
    } else {
        month_index - 9
    };
    let year = year_of_era + era * 400 + i64::from(month <= 2);
    (year, month, day)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::notifier::Outgoing;

    fn forwarder() -> (Forwarder, crate::notifier::OutgoingRx) {
        let (notifier, outgoing) = Notifier::channel();
        let target = ForwardTarget {
            session_id: acp::SessionId::new("acp-0"),
            host: "https://linnex.test".into(),
            flow_id: "lara".into(),
            cwd: PathBuf::from("/work"),
            turn: 1,
        };
        let forwarder = Forwarder::new(notifier, crate::new_shared_state(), target, None, None);
        (forwarder, outgoing)
    }

    fn updates(outgoing: &mut crate::notifier::OutgoingRx) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        while let Ok(message) = outgoing.try_recv() {
            if let Outgoing::Update(notification) = message {
                out.push(serde_json::to_value(notification.update).unwrap());
            }
        }
        out
    }

    fn plan_call(id: &str, statuses: [&str; 2]) -> PromptEvent {
        PromptEvent::ServerToolCall {
            tool_call_id: id.into(),
            name: PLAN_TOOL.into(),
            arguments: serde_json::json!({"steps": [
                {"id": "1", "title": "Прочитать код", "status": statuses[0]},
                {"id": "2", "title": "Написать тесты", "status": statuses[1]},
            ]}),
        }
    }

    #[test]
    fn repeated_plan_is_sent_once_and_need_help_is_pending() {
        let (mut forwarder, mut outgoing) = forwarder();
        forwarder.forward(plan_call("p1", ["in_progress", "need_help"]));
        forwarder.forward(plan_call("p2", ["in_progress", "need_help"]));
        forwarder.forward(plan_call("p3", ["completed", "in_progress"]));
        let plans: Vec<_> = updates(&mut outgoing)
            .into_iter()
            .filter(|update| update["sessionUpdate"] == "plan")
            .collect();
        assert_eq!(plans.len(), 2);
        assert_eq!(plans[0]["entries"][1]["status"], "pending");
        assert_eq!(plans[1]["entries"][0]["status"], "completed");
        assert!(forwarder.take_errors().is_empty());
    }

    #[test]
    fn malformed_plan_and_handoff_are_reported() {
        let (mut forwarder, mut outgoing) = forwarder();
        forwarder.forward(PromptEvent::ServerToolCall {
            tool_call_id: "p".into(),
            name: PLAN_TOOL.into(),
            arguments: serde_json::json!({"steps": [{"title": "x", "status": "someday"}]}),
        });
        forwarder.forward(PromptEvent::ServerToolCall {
            tool_call_id: "h".into(),
            name: HANDOFF_TOOL.into(),
            arguments: serde_json::json!({"flow": "researcher"}),
        });
        assert_eq!(forwarder.take_errors().len(), 2);
        let cards = updates(&mut outgoing);
        assert_eq!(cards.len(), 2, "cards are still shown: {cards:?}");
    }

    #[test]
    fn handoff_card_names_target_agent() {
        let (mut forwarder, mut outgoing) = forwarder();
        forwarder.forward(PromptEvent::ServerToolCall {
            tool_call_id: "h".into(),
            name: HANDOFF_TOOL.into(),
            arguments: serde_json::json!({"target_flow_id": "researcher-flow", "task": "x"}),
        });
        let cards = updates(&mut outgoing);
        assert_eq!(cards[0]["toolCallId"], "srv-h");
        assert!(cards[0]["title"]
            .as_str()
            .unwrap()
            .contains("researcher-flow"));
        assert_eq!(cards[0]["_meta"]["platform"]["host"], "https://linnex.test");
    }

    #[test]
    fn deep_links_come_from_known_keys_only() {
        let result = serde_json::json!({
            "agent_plan_id": "plan-1",
            "items": [{"work_item_id": "wi-7"}, {"work_item_id": ""}],
            "work_item_id": "wi-8"
        });
        let links = deep_links("https://h", &result);
        assert_eq!(
            links,
            vec![
                "https://h/worktracker/api/v1/work-items/wi-7".to_string(),
                "https://h/worktracker/api/v1/work-items/wi-8".to_string(),
            ]
        );
    }

    #[test]
    fn interrupted_state_tracks_last_frame() {
        let (mut forwarder, _outgoing) = forwarder();
        forwarder.forward(PromptEvent::StateChanged("working".into()));
        assert!(!forwarder.interrupted());
        forwarder.forward(PromptEvent::StateChanged("input-required".into()));
        assert!(forwarder.interrupted());
        forwarder.begin_continuation();
        assert!(!forwarder.interrupted());
        forwarder.forward(PromptEvent::Finished("completed".into()));
        assert!(!forwarder.interrupted());
    }

    #[test]
    fn civil_dates_match_calendar() {
        assert_eq!(civil_from_days(0), (1970, 1, 1));
        assert_eq!(civil_from_days(11_017), (2000, 3, 1));
        assert_eq!(civil_from_days(19_723), (2024, 1, 1));
        assert_eq!(civil_from_days(19_782), (2024, 2, 29));
        assert_eq!(civil_from_days(-1), (1969, 12, 31));
        let now = rfc3339_now().unwrap();
        assert_eq!(now.len(), "2026-11-30T08:40:00Z".len());
        assert!(now.ends_with('Z'));
    }
}
