//! Реализация acp::Agent: адаптация протокола к ядру и платформе.

use std::cell::Cell;
use std::rc::Rc;

use agent_client_protocol as acp;
use tokio::sync::{mpsc, oneshot};

use crate::{new_shared_state, prompt_text, SessionState, SharedState};

pub type NotificationTx = mpsc::UnboundedSender<(acp::SessionNotification, oneshot::Sender<()>)>;
pub type NotificationRx = mpsc::UnboundedReceiver<(acp::SessionNotification, oneshot::Sender<()>)>;

pub struct LinnexAcpAgent {
    state: SharedState,
    session_update_tx: NotificationTx,
    next_acp_session: Cell<u64>,
    /// Слот соединения: main заполняет после создания AgentSideConnection —
    /// агент зовёт клиентские методы (request_permission) через него.
    conn_slot: ConnSlot,
}

/// Разделяемый слот соединения с клиентом IDE.
pub type ConnSlot = Rc<std::cell::RefCell<Option<Rc<acp::AgentSideConnection>>>>;

impl LinnexAcpAgent {
    pub fn new() -> (Self, NotificationRx) {
        Self::with_state(new_shared_state())
    }

    /// Точка инъекции состояния для тестов: разделяемое состояние видно снаружи.
    pub fn with_state(state: SharedState) -> (Self, NotificationRx) {
        Self::with_conn_slot(state, Rc::new(std::cell::RefCell::new(None)))
    }

    /// Полное конструирование со слотом соединения — main передаёт свой слот.
    pub fn with_conn_slot(state: SharedState, conn_slot: ConnSlot) -> (Self, NotificationRx) {
        let (tx, rx) = mpsc::unbounded_channel();
        (
            Self {
                state: Rc::clone(&state),
                session_update_tx: tx,
                next_acp_session: Cell::new(0),
                conn_slot,
            },
            rx,
        )
    }

    /// Нотификация смены режима — IDE обновляет нативный индикатор режима.
    async fn emit_mode_update(
        &self,
        session_id: &acp::SessionId,
        mode: linnex_core::permission::PermissionMode,
    ) -> Result<(), acp::Error> {
        let (tx, rx) = oneshot::channel();
        self.session_update_tx
            .send((
                acp::SessionNotification::new(
                    session_id.clone(),
                    acp::SessionUpdate::CurrentModeUpdate(acp::CurrentModeUpdate::new(
                        mode.as_str(),
                    )),
                ),
                tx,
            ))
            .map_err(|_| acp::Error::internal_error())?;
        rx.await.map_err(|_| acp::Error::internal_error())?;
        Ok(())
    }

    /// Публикация произвольного обновления в поток сессии с ordering-barrier —
    /// единственный путь доставки: live-стрим, replay истории и уведомления режима
    /// делят его, поэтому порядок кадров гарантирован везде одинаково.
    /// Исполнение slash-команды — мета клиента, LLM платформы не участвует.
    /// Каждая команда завершает turn немедленно: ответ — agent_message_chunk,
    /// эффекты (режим, агент) применяются к ячейкам сессии атомарно.
    /// Probe-клиент платформы для slash-команд: REST-mirrors канона (worktracker/office)
    /// и каталог агентов делят одно подключение — ноль дублирования сборки.
    fn platform_probe(&self) -> Option<linnex_core::platform_client::A2aClient> {
        let state = self.state.borrow();
        match (state.host.clone(), state.api_key.clone()) {
            (Some(host), Some(key)) => Some(linnex_core::platform_client::A2aClient::new(
                linnex_core::platform_client::PlatformConnection::new(host, key),
                "probe",
            )),
            _ => None,
        }
    }

    async fn execute_slash(
        &self,
        command: crate::slash_commands::SlashCommand,
        args: &acp::PromptRequest,
    ) -> Result<acp::PromptResponse, acp::Error> {
        use crate::slash_commands::SlashCommand;
        let session_key = args.session_id.to_string();
        let end = || Ok(acp::PromptResponse::new(acp::StopReason::EndTurn));
        match command {
            SlashCommand::Help => {
                self.emit_text(&args.session_id, crate::slash_commands::help_text()).await?;
                end()
            }
            SlashCommand::Mode(mode_id) => {
                let mode = match linnex_core::permission::PermissionMode::parse(&mode_id) {
                    Ok(m) => m,
                    Err(_) => {
                        self.emit_text(
                            &args.session_id,
                            format!("Неизвестный режим «{mode_id}». Доступны: ask, auto_edit, allow_all."),
                        )
                        .await?;
                        return end();
                    }
                };
                {
                    let state = self.state.borrow();
                    if let Some(session) = state.sessions.get(&session_key) {
                        *session.permission_mode.borrow_mut() = mode;
                    }
                }
                // IDE узнаёт о смене протокольно — переключатель UI синхронизирован
                // независимо от того, как режим изменён (set_mode, config, slash).
                let _ = self
                    .emit_update(
                        &args.session_id,
                        acp::SessionUpdate::CurrentModeUpdate(acp::CurrentModeUpdate::new(mode.as_str())),
                    )
                    .await;
                self.emit_text(&args.session_id, format!("Режим подтверждений: {}", mode.as_str()))
                    .await?;
                end()
            }
            SlashCommand::Tasks => {
                let Some(probe) = self.platform_probe() else {
                    self.emit_text(&args.session_id, "Нет подключения к платформе.".to_string())
                        .await?;
                    return end();
                };
                match probe.list_work_items(20).await {
                    Ok(items) if items.is_empty() => {
                        self.emit_text(&args.session_id, "Открытых задач нет — всё сделано.".to_string())
                            .await?;
                    }
                    Ok(items) => {
                        let mut out = String::from("Открытые задачи:
");
                        for item in &items {
                            let title = item.get("title").and_then(|v| v.as_str()).unwrap_or("—");
                            let state = item.get("state").and_then(|v| v.as_str()).unwrap_or("");
                            let id = item.get("id").or_else(|| item.get("work_item_id")).and_then(|v| v.as_str()).unwrap_or("");
                            out.push_str(&format!("  • {title} ({state}) — `{id}`
"));
                        }
                        self.emit_text(&args.session_id, out).await?;
                    }
                    Err(err) => {
                        self.emit_text(&args.session_id, format!("Не удалось получить задачи: {err}"))
                            .await?;
                    }
                }
                end()
            }
            SlashCommand::TaskNew(title) => {
                let Some(probe) = self.platform_probe() else {
                    self.emit_text(&args.session_id, "Нет подключения к платформе.".to_string())
                        .await?;
                    return end();
                };
                match probe.create_work_item(&title).await {
                    Ok(item) => {
                        let id = item.get("id").or_else(|| item.get("work_item_id")).and_then(|v| v.as_str()).unwrap_or("");
                        self.emit_text(&args.session_id, format!("Задача создана: «{title}» — `{id}`. Видна в платформе всей компании."))
                            .await?;
                    }
                    Err(err) => {
                        self.emit_text(&args.session_id, format!("Не удалось создать задачу: {err}"))
                            .await?;
                    }
                }
                end()
            }
            SlashCommand::Docs => {
                let Some(probe) = self.platform_probe() else {
                    self.emit_text(&args.session_id, "Нет подключения к платформе.".to_string())
                        .await?;
                    return end();
                };
                match probe.list_documents().await {
                    Ok(items) if items.is_empty() => {
                        self.emit_text(&args.session_id, "Документов пока нет.".to_string()).await?;
                    }
                    Ok(items) => {
                        let mut out = String::from("Последние документы:
");
                        for doc in items.iter().take(20) {
                            let title = doc.get("title").or_else(|| doc.get("name")).and_then(|v| v.as_str()).unwrap_or("—");
                            let id = doc.get("id").or_else(|| doc.get("document_id")).and_then(|v| v.as_str()).unwrap_or("");
                            out.push_str(&format!("  • {title} — `{id}`
"));
                        }
                        self.emit_text(&args.session_id, out).await?;
                    }
                    Err(err) => {
                        self.emit_text(&args.session_id, format!("Не удалось получить документы: {err}"))
                            .await?;
                    }
                }
                end()
            }
            SlashCommand::Agents | SlashCommand::AgentSwitch(_) => {
                let Some(probe) = self.platform_probe() else {
                    self.emit_text(&args.session_id, "Нет подключения к платформе.".to_string())
                        .await?;
                    return end();
                };
                let flows = match probe.list_flows().await {
                    Ok(f) => f,
                    Err(err) => {
                        self.emit_text(&args.session_id, format!("Не удалось получить список агентов: {err}"))
                            .await?;
                        return end();
                    }
                };
                match command {
                    SlashCommand::Agents => {
                        let current = {
                            let state = self.state.borrow();
                            state
                                .sessions
                                .get(&session_key)
                                .and_then(|s| s.flow_id.clone())
                                .or_else(|| state.default_flow_id.clone())
                        };
                        let mut out = String::from("Агенты компании:
");
                        for f in &flows {
                            let marker = if Some(&f.flow_id) == current.as_ref() { " ← текущий" } else { "" };
                            out.push_str(&format!("  {} — {}{}
", f.flow_id, f.name, marker));
                        }
                        out.push_str("Переключение: /agent <id>");
                        self.emit_text(&args.session_id, out).await?;
                        end()
                    }
                    SlashCommand::AgentSwitch(id) => {
                        let Some(found) = flows.iter().find(|f| f.flow_id == id) else {
                            let available: Vec<&str> = flows.iter().map(|f| f.flow_id.as_str()).collect();
                            self.emit_text(
                                &args.session_id,
                                format!("Агент «{id}» не найден. Доступны: {}", available.join(", ")),
                            )
                            .await?;
                            return end();
                        };
                        {
                            let mut state = self.state.borrow_mut();
                            if let Some(session) = state.sessions.get_mut(&session_key) {
                                session.flow_id = Some(found.flow_id.clone());
                                // Свежий контекст: durable-привязка принадлежала прошлому flow —
                                // продолжать её с чужим агентом было бы рассинхроном разговора.
                                session.context_id = None;
                                session.task_id = None;
                            }
                        }
                        self.emit_text(
                            &args.session_id,
                            format!("Агент переключён: {} — новый разговор начнётся с ним.", found.name),
                        )
                        .await?;
                        end()
                    }
                    _ => unreachable!("agents arm covers only agents variants"),
                }
            }
        }
    }

    async fn emit_update(
        &self,
        session_id: &acp::SessionId,
        update: acp::SessionUpdate,
    ) -> Result<(), acp::Error> {
        let (tx, rx) = oneshot::channel();
        self.session_update_tx
            .send((
                acp::SessionNotification::new(session_id.clone(), update),
                tx,
            ))
            .map_err(|_| acp::Error::internal_error())?;
        rx.await.map_err(|_| acp::Error::internal_error())?;
        Ok(())
    }

    /// Публикация чанка ответа в поток сессии; нарушение канала — internal error протокола.
    async fn emit_text(
        &self,
        session_id: &acp::SessionId,
        text: String,
    ) -> Result<(), acp::Error> {
        let (tx, rx) = oneshot::channel();
        self.session_update_tx
            .send((
                acp::SessionNotification::new(
                    session_id.clone(),
                    acp::SessionUpdate::AgentMessageChunk(acp::ContentChunk::new(text.into())),
                ),
                tx,
            ))
            .map_err(|_| acp::Error::internal_error())?;
        rx.await.map_err(|_| acp::Error::internal_error())
    }
}

/// Пересылка событий платформы в поток IDE: единая для первичного промпта
/// и продолжений волн после исполнения инструментов — без дублирования.
struct EventForwarder {
    tx: NotificationTx,
    session_id: acp::SessionId,
    acks: std::rc::Rc<std::cell::RefCell<Vec<tokio::sync::oneshot::Receiver<()>>>>,
    bound_ctx: std::rc::Rc<std::cell::RefCell<Option<String>>>,
    bound_task: std::rc::Rc<std::cell::RefCell<Option<String>>>,
    stream_error: std::rc::Rc<std::cell::RefCell<Option<String>>>,
    /// Write-through durable-привязки в состояние сессии: cancel mid-turn обязан
    /// видеть task_id в момент прихода привязки, а не в конце prompt — иначе
    /// серверная отмена теряла бы цель во время волн client-tools.
    state: SharedState,
    session_key: String,
    /// Dedup plan updates: accumulated tool_calls кадры несут один и тот же вызов
    /// в consecutive статусах — IDE получает план только при реальном изменении.
    last_plan_json: Option<String>,
}

impl EventForwarder {
    /// Эмиссия уведомления с acknowledgement — единая точка forwarder'а.
    fn emit(&mut self, update: acp::SessionUpdate) {
        let (ack, rx) = tokio::sync::oneshot::channel();
        let _ = self.tx.send((
            acp::SessionNotification::new(self.session_id.clone(), update),
            ack,
        ));
        self.acks.borrow_mut().push(rx);
    }

    /// `_meta.platform` — протокольно легальная точка расширения ACP (spec резервирует
    /// _meta для implementations): provenance исполнения + canonical deep-links объектов
    /// платформы. IDE/инструменты могут показать «открыть в платформе», не нарушая схему.
    fn platform_meta(&self, deep_links: Vec<String>) -> serde_json::Map<String, serde_json::Value> {
        let state = self.state.borrow();
        let mut platform = serde_json::Map::new();
        if let Some(host) = &state.host {
            platform.insert("host".to_string(), serde_json::Value::String(host.clone()));
        }
        if let Some(ctx) = self.bound_ctx.borrow().as_ref() {
            platform.insert("contextId".to_string(), serde_json::Value::String(ctx.clone()));
        }
        if !deep_links.is_empty() {
            platform.insert(
                "deepLinks".to_string(),
                serde_json::Value::Array(deep_links.into_iter().map(serde_json::Value::String).collect()),
            );
        }
        let mut meta = serde_json::Map::new();
        meta.insert("platform".to_string(), serde_json::Value::Object(platform));
        meta
    }

    /// Canonical deep-links из результата инструмента: платформа адресует объекты
    /// REST-путями (канон hitl-transport: /worktracker/api/v1/work-items/{id}) —
    /// ссылка честная, открывается в браузере с сессией пользователя.
    /// Извлечение консервативное: только явные ключи реестра, ноль эвристик угадывания.
    fn extract_deep_links(&self, result: &serde_json::Value) -> Vec<String> {
        const REGISTRY: &[(&str, &str)] = &[
            ("work_item_id", "worktracker/api/v1/work-items"),
        ];
        let state = self.state.borrow();
        let Some(host) = &state.host else { return Vec::new() };
        let base = host.trim_end_matches('/');
        let mut links = Vec::new();
        fn walk(value: &serde_json::Value, registry: &[(&str, &str)], base: &str, links: &mut Vec<String>) {
            match value {
                serde_json::Value::Object(map) => {
                    for (key, val) in map {
                        if let Some(id) = val.as_str() {
                            for (suffix, path) in registry {
                                if key == suffix && !id.is_empty() {
                                    links.push(format!("{base}/{path}/{id}"));
                                }
                            }
                        }
                        walk(val, registry, base, links);
                    }
                }
                serde_json::Value::Array(items) => {
                    for item in items {
                        walk(item, registry, base, links);
                    }
                }
                _ => {}
            }
        }
        walk(result, REGISTRY, base, &mut links);
        links.truncate(8);
        links
    }

    /// Серверный вызов инструмента → нативный tool_call in_progress в IDE.
    /// Пользователь видит ВСЮ работу агента живьём — не только локальные волны:
    /// документы, RAG, задачи, handoff. Handoff получает человеческий заголовок
    /// целевого агента — вложенность субагентов видна честно.
    fn forward_server_tool_call(&mut self, tool_call_id: &str, name: &str, arguments: &serde_json::Value) {
        let title = if name == "handoff_to_flow" {
            let target = arguments
                .get("flow_id")
                .or_else(|| arguments.get("flow"))
                .or_else(|| arguments.get("target_flow_id"))
                .and_then(|v| v.as_str())
                .unwrap_or("агенту");
            format!("Передача субагенту {target}")
        } else {
            format!("{name}")
        };
        let mut call = acp::ToolCall::new(format!("srv-{tool_call_id}"), title)
            .kind(acp::ToolKind::Other)
            .status(acp::ToolCallStatus::InProgress)
            .raw_input(arguments.clone());
        call.meta = Some(self.platform_meta(Vec::new()));
        self.emit(acp::SessionUpdate::ToolCall(call));
    }

    /// Серверный результат → tool_call_update completed: честное завершение
    /// lifecycle, IDE снимает спиннер ровно когда платформа закончила инструмент.
    fn forward_server_tool_result(&mut self, tool_call_id: &str, _name: &str, result: &serde_json::Value) {
        let preview = {
            let raw = match result {
                serde_json::Value::String(s) => s.clone(),
                other => serde_json::to_string(other).unwrap_or_default(),
            };
            // Результаты серверных инструментов бывают огромными (RAG-выдача, документы) —
            // карточка несёт компактное превью, полнота остаётся в ленте платформы.
            raw.chars().take(500).collect::<String>()
        };
        let fields = acp::ToolCallUpdateFields::new()
            .status(acp::ToolCallStatus::Completed)
            .content(vec![acp::ToolCallContent::from(acp::ContentBlock::Text(
                acp::TextContent::new(preview),
            ))]);
        let mut update = acp::ToolCallUpdate::new(
            format!("srv-{tool_call_id}"),
            fields,
        );
        update.meta = Some(self.platform_meta(self.extract_deep_links(result)));
        self.emit(acp::SessionUpdate::ToolCallUpdate(update));
    }

    fn forward(&mut self, event: linnex_core::platform_client::PromptEvent) {
        use linnex_core::platform_client::PromptEvent;
        match event {
            PromptEvent::ServerToolCall { ref tool_call_id, ref name, ref arguments } => {
                // Видимость серверного исполнения в IDE: каждый вызов — нативный
                // tool_call протокола in_progress. Handoff получает человеческий
                // заголовок с целевым агентом — вложенность работы видна честно.
                self.forward_server_tool_call(tool_call_id, name, arguments);
                // agent_plan_write — протокольный Plan update для IDE: чеклист рисуется
                // нативно, паритет с веб-чатом платформы. Статусы need_help/failed не
                // имеют протокольного аналога — честно Pending (шаг НЕ выполнен — правда).
                if name == "agent_plan_write" {
                    if let Some(steps) = arguments.get("steps").and_then(|s| s.as_array()) {
                        let entries: Vec<acp::PlanEntry> = steps
                            .iter()
                            .filter_map(|step| {
                                let title = step.get("title").and_then(|t| t.as_str())?;
                                let status = match step.get("status").and_then(|s| s.as_str()).unwrap_or("pending") {
                                    "in_progress" => acp::PlanEntryStatus::InProgress,
                                    "completed" => acp::PlanEntryStatus::Completed,
                                    _ => acp::PlanEntryStatus::Pending,
                                };
                                Some(acp::PlanEntry::new(title, acp::PlanEntryPriority::Medium, status))
                            })
                            .collect();
                        if !entries.is_empty() {
                            let fingerprint = serde_json::to_string(
                                &entries.iter().map(|e| (e.content.clone(), e.status.clone())).collect::<Vec<_>>(),
                            )
                            .unwrap_or_default();
                            if self.last_plan_json.as_deref() != Some(fingerprint.as_str()) {
                                self.last_plan_json = Some(fingerprint);
                                let (ack, rx) = tokio::sync::oneshot::channel();
                                let _ = self.tx.send((
                                    acp::SessionNotification::new(
                                        self.session_id.clone(),
                                        acp::SessionUpdate::Plan(acp::Plan::new(entries)),
                                    ),
                                    ack,
                                ));
                                self.acks.borrow_mut().push(rx);
                            }
                        }
                    }
                }
            }
            PromptEvent::ServerToolResult { ref tool_call_id, ref name, ref result } => {
                self.forward_server_tool_result(tool_call_id, name, result);
            }
            PromptEvent::Text(chunk) => {
                let (ack, rx) = tokio::sync::oneshot::channel();
                let _ = self.tx.send((
                    acp::SessionNotification::new(
                        self.session_id.clone(),
                        acp::SessionUpdate::AgentMessageChunk(acp::ContentChunk::new(chunk.into())),
                    ),
                    ack,
                ));
                self.acks.borrow_mut().push(rx);
            }
            PromptEvent::ContextBound { context_id, task_id } => {
                *self.bound_ctx.borrow_mut() = Some(context_id.clone());
                *self.bound_task.borrow_mut() = Some(task_id.clone());
                let mut binding: Option<(String, std::path::PathBuf)> = None;
                if let Some(session) = self.state.borrow_mut().sessions.get_mut(&self.session_key) {
                    if let Some(flow) = &session.flow_id {
                        binding = Some((format!("{flow}:{context_id}"), session.cwd.clone()));
                    }
                    session.context_id = Some(context_id);
                    session.task_id = Some(task_id);
                }
                // Реестр привязок платформа↔workspace: фундамент session/list —
                // cwd живёт на клиенте, сервер хранит только разговор.
                if let Some((platform_id, cwd)) = binding {
                    let now = std::time::SystemTime::now()
                        .duration_since(std::time::UNIX_EPOCH)
                        .map(|d| d.as_secs())
                        .unwrap_or(0);
                    if let Err(err) = linnex_core::session_registry::bind_session(
                        &platform_id,
                        &cwd,
                        &format!("{now}"),
                    ) {
                        log::warn!("session registry write failed (non-fatal): {err}");
                    }
                }
            }
            PromptEvent::Finished(state) => {
                log::info!("turn finished: {state}");
            }
            PromptEvent::StateChanged(state) => {
                if let Some(err) = state.strip_prefix("error: ") {
                    *self.stream_error.borrow_mut() = Some(err.to_string());
                }
            }
        }
    }
}

#[async_trait::async_trait(?Send)]
impl acp::Agent for LinnexAcpAgent {
    async fn initialize(
        &self,
        args: acp::InitializeRequest,
    ) -> Result<acp::InitializeResponse, acp::Error> {
        log::info!("initialize: client={:?}", args.client_info);
        {
            let mut state = self.state.borrow_mut();
            state.client_caps = crate::ClientCaps {
                fs_read: args.client_capabilities.fs.read_text_file,
                fs_write: args.client_capabilities.fs.write_text_file,
                terminal: args.client_capabilities.terminal,
            };
        }
        // Аутентификация: ключ платформы из общего с компаньоном keychain (ноль сложности)
        // либо terminal-auth — наполняется в фазе 2 мегаплана.
        // Приоритет: явная env-конфигурация (CI, headless Linux, golden-тесты),
        // затем keychain — разделяемый с компаньоном вход без действий пользователя.
        let env_host = std::env::var("LINNEX_HOST").ok().filter(|v| !v.is_empty());
        let env_key = std::env::var("LINNEX_API_KEY").ok().filter(|v| !v.is_empty());
        let mut state = self.state.borrow_mut();
        match (env_host, env_key) {
            (Some(h), Some(k)) => {
                state.host = Some(h);
                state.api_key = Some(k);
            }
            _ => {
                if let Ok(Some(profile)) = linnex_core::auth_store::load_profile() {
                    state.host = Some(profile.host.clone());
                    state.user_id = Some(profile.user_id.clone());
                    state.api_key = linnex_core::auth_store::load_api_key().ok().flatten();
                }
            }
        }
        Ok(
            acp::InitializeResponse::new(acp::ProtocolVersion::V1)
                .agent_info(
                    acp::Implementation::new("linnex-agent", env!("CARGO_PKG_VERSION"))
                        .title("Linnex Agent"),
                )
                .agent_capabilities(
                    acp::AgentCapabilities::new()
                        .load_session(true)
                        .prompt_capabilities(acp::PromptCapabilities::new().embedded_context(true)),
                )
                .auth_methods(vec![acp::AuthMethod::Agent(
                    acp::AuthMethodAgent::new("browser", "Вход через браузер").description(
                        "Один клик в браузере — ключ устройства сохраняется в системном хранилище                          и разделяется с Linnex Desktop. Пароль в терминале не нужен.",
                    ),
                )]),
        )
    }

    async fn authenticate(
        &self,
        args: acp::AuthenticateRequest,
    ) -> Result<acp::AuthenticateResponse, acp::Error> {
        log::info!("authenticate: method={:?}", args.method_id);

        // Компаньон уже залогинен — креды разделяются через общее хранилище,
        // пользователь не делает ничего вообще.
        if let Ok(Some((profile, key))) = linnex_core::auth_store::load_credentials() {
            let mut state = self.state.borrow_mut();
            state.host = Some(profile.host.clone());
            state.user_id = Some(profile.user_id.clone());
            state.api_key = Some(key);
            log::info!("authenticate: credentials adopted from shared store");
            return Ok(acp::AuthenticateResponse::default());
        }

        // Terminal login: loopback listener + браузер + PKCE exchange в том же
        // серверном контракте, что у компаньона. Env-конфигурация хоста в приоритете
        // (CI, on-prem), иначе продовый дефолт — тот же, что у компаньона.
        let host = {
            let state = self.state.borrow();
            state.host.clone()
        }
        .or_else(|| std::env::var("LINNEX_HOST").ok().filter(|v| !v.is_empty()))
        .unwrap_or_else(|| "https://linnex.io".to_string());

        let device = crate::client_tools::device_name();
        match linnex_core::terminal_login::terminal_login(
            &host,
            &device,
            std::time::Duration::from_secs(180),
        )
        .await
        {
            Ok(profile) => {
                if let Ok(Some((profile, key))) = linnex_core::auth_store::load_credentials() {
                    let mut state = self.state.borrow_mut();
                    state.user_id = Some(profile.user_id.clone());
                    state.host = Some(profile.host);
                    state.api_key = Some(key);
                } else {
                    // Креды только что сохранены внутри terminal_login — fallback чтения.
                    let mut state = self.state.borrow_mut();
                    state.user_id = Some(profile.user_id.clone());
                    state.host = Some(profile.host);
                }
                log::info!("authenticate: terminal login completed");
                Ok(acp::AuthenticateResponse::default())
            }
            Err(err) => {
                log::warn!("authenticate: terminal login failed: {err}");
                Err(acp::Error::internal_error()
                    .data(serde_json::json!({ "reason": format!("terminal login failed: {err}") })))
            }
        }
    }

    async fn new_session(
        &self,
        args: acp::NewSessionRequest,
    ) -> Result<acp::NewSessionResponse, acp::Error> {
        // cwd — корень проекта из IDE: он же корень workspace jail, пользователь
        // никогда не выбирает папку отдельно.
        let seq = self.next_acp_session.get();
        self.next_acp_session.set(seq + 1);
        let session_id = format!("acp-{seq}");
        {
            let mut state = self.state.borrow_mut();
            state.sessions.insert(
                session_id.clone(),
                SessionState {
                    cwd: args.cwd.clone(),
                    flow_id: None,
                    context_id: None,
                    task_id: None,
                    permission_mode: std::rc::Rc::new(std::cell::RefCell::new(
                        linnex_core::permission::PermissionMode::Ask,
                    )),
                    cancelled: std::rc::Rc::new(std::cell::Cell::new(false)),
                    turn_active: std::rc::Rc::new(std::cell::Cell::new(false)),
                    turn_generation: std::rc::Rc::new(std::cell::Cell::new(0)),
                },
            );
        }
        log::info!("new_session: {session_id} cwd={:?}", args.cwd);
        // Режимы подтверждений платформы как нативные session modes протокола —
        // прямая проекция PermissionMode ядра (parity с компаньоном 1:1).
        // Рекламируются ОБОИМИ механизмами — legacy `modes` и v2 `configOptions`
        // из одного резолвера: IDE любого поколения видит переключатель,
        // записи обоих путей сходятся в одной ячейке режима сессии.
        let spec = permission_mode_spec();
        let modes = acp::SessionModeState::new(
            "ask",
            spec.iter()
                .map(|(id, name, desc)| acp::SessionMode::new(*id, *name).description(*desc))
                .collect::<Vec<_>>(),
        );
        // Slash-команды рекламируются протокольно сразу при создании сессии —
        // IDE рисует автокомплит, пользователь не угадывает синтаксис.
        // Транспорт упорядочен: клиент создаёт сессию при отправке session/new,
        // поэтому ранний update обрабатывается корректно (индустриальный паттерн).
        let _ = self
            .emit_update(
                &acp::SessionId::new(session_id.clone()),
                acp::SessionUpdate::AvailableCommandsUpdate(acp::AvailableCommandsUpdate::new(
                    crate::slash_commands::advertised(),
                )),
            )
            .await;
        Ok(acp::NewSessionResponse::new(session_id)
            .modes(modes)
            .config_options(vec![mode_config_option("ask")]))
    }

    async fn set_session_config_option(
        &self,
        args: acp::SetSessionConfigOptionRequest,
    ) -> Result<acp::SetSessionConfigOptionResponse, acp::Error> {
        // v2-путь переключения: config_id "mode" — тот же резолвер, что и set_session_mode.
        let config_id = args.config_id.to_string();
        if config_id != "mode" {
            return Err(acp::Error::invalid_params().data(serde_json::json!({
                "reason": format!("unknown config option: {config_id}"),
                "available": ["mode"],
            })));
        }
        let mode_id = args.value.to_string();
        let mode = linnex_core::permission::PermissionMode::parse(&mode_id)
            .map_err(|_| acp::Error::invalid_params().data(serde_json::json!({
                "reason": format!("unknown mode: {mode_id}"),
                "available": ["ask", "auto_edit", "allow_all"],
            })))?;
        let session_key = args.session_id.to_string();
        let mut state = self.state.borrow_mut();
        let Some(session) = state.sessions.get_mut(&session_key) else {
            return Err(acp::Error::invalid_params().data(serde_json::json!({
                "reason": format!("unknown session: {session_key}")
            })));
        };
        *session.permission_mode.borrow_mut() = mode;
        log::info!("set_session_config_option: {session_key} mode → {mode_id}");
        Ok(acp::SetSessionConfigOptionResponse::new(vec![
            mode_config_option(mode.as_str()),
        ]))
    }

    async fn set_session_mode(
        &self,
        args: acp::SetSessionModeRequest,
    ) -> Result<acp::SetSessionModeResponse, acp::Error> {
        let mode_id = args.mode_id.to_string();
        let mode = linnex_core::permission::PermissionMode::parse(&mode_id)
            .map_err(|_| acp::Error::invalid_params().data(serde_json::json!({
                "reason": format!("unknown mode: {mode_id}"),
                "available": ["ask", "auto_edit", "allow_all"],
            })))?;
        let session_key = args.session_id.to_string();
        let mut state = self.state.borrow_mut();
        let Some(session) = state.sessions.get_mut(&session_key) else {
            return Err(acp::Error::invalid_params().data(serde_json::json!({
                "reason": format!("unknown session: {session_key}")
            })));
        };
        *session.permission_mode.borrow_mut() = mode;
        log::info!("set_session_mode: {session_key} → {mode_id}");
        Ok(acp::SetSessionModeResponse::default())
    }

    async fn prompt(&self, args: acp::PromptRequest) -> Result<acp::PromptResponse, acp::Error> {
        let text = prompt_text(&args.prompt);
        log::info!("prompt session={:?} len={}", args.session_id, text.len());

        // Ключ и хост платформы — без них честная ошибка аутентификации.
        // Креды перечитываются каждый turn: вход в компаньон после старта IDE
        // подхватывается без перезапуска агента.
        {
            let needs_reload = {
                let state = self.state.borrow();
                state.api_key.is_none()
            };
            if needs_reload {
                if let Ok(Some((profile, key))) = linnex_core::auth_store::load_credentials() {
                    let mut state = self.state.borrow_mut();
                    state.user_id = Some(profile.user_id.clone());
                    state.host = Some(profile.host);
                    state.api_key = Some(key);
                }
            }
        }
        let (host, api_key) = {
            let state = self.state.borrow();
            (state.host.clone(), state.api_key.clone())
        };
        let (host, api_key) = match (host, api_key) {
            (Some(h), Some(k)) => (h, k),
            _ => {
                log::info!("prompt rejected: auth_required");
                return Err(acp::Error::auth_required().data(serde_json::json!({
                    "hint": "Вызовите authenticate — вход выполняется одним кликом в браузере"
                })));
            }
        };

        let conn = linnex_core::platform_client::PlatformConnection::new(host, api_key);

        // Slash-команды — мета клиента, в LLM платформы НЕ уходят: исполняются
        // локально и завершают turn немедленно. Рекламируются available_commands_update.
        if let Some(command) = crate::slash_commands::parse(&text) {
            return self.execute_slash(command, &args).await;
        }

        // Агент по умолчанию: discovery первого подходящего flow (Lara либо первый доступный).
        // Per-session выбор через `/agent` приоритетнее глобального default.
        let session_flow_pref = {
            let state = self.state.borrow();
            state
                .sessions
                .get(&args.session_id.to_string())
                .and_then(|s| s.flow_id.clone())
        };
        let flow_id = match session_flow_pref {
            Some(id) => Some(id),
            None => {
            let cached = self.state.borrow().default_flow_id.clone();
            match cached {
                Some(id) => Some(id),
                None => {
                    let probe = linnex_core::platform_client::A2aClient::new(conn.clone(), "probe");
                    match probe.list_flows().await {
                        Ok(flows) => {
                            let lara = flows
                                .iter()
                                .find(|f| f.name.to_lowercase().contains("lara") || f.name.to_lowercase().contains("лара"));
                            let chosen = lara.or_else(|| flows.first()).map(|f| f.flow_id.clone());
                            if let Some(id) = &chosen {
                                self.state.borrow_mut().default_flow_id = Some(id.clone());
                            }
                            chosen
                        }
                        Err(err) => {
                            log::warn!("flow discovery failed: {err}");
                            None
                        }
                    }
                }
            }
        }
        };
        let flow_id = match flow_id {
            Some(id) => id,
            None => {
                self.emit_text(
                    &args.session_id,
                    "Не удалось найти агента платформы. Проверьте подключение и права.".to_string(),
                )
                .await?;
                return Ok(acp::PromptResponse::new(acp::StopReason::EndTurn));
            }
        };

        // Привязка durable-сессии: context+task продолжают один разговор сквозь поверхности.
        let session_key = args.session_id.to_string();
        // ПЕРЕБИВАНИЕ (кейс 18a мегаплана): prompt во время активного turn'а — лучшая
        // семантика чатов: текущий turn отменяется честно (флаг + серверный CancelTask —
        // волна сворачивается cancelled-результатами, генерация не жжёт токены), новый
        // turn стартует НЕМЕДЛЕННО. Пользователь никогда не ждёт «пока освободится».
        //
        // Ключ корректности — per-turn ячейка флага: перебитый turn держит СВОЮ ячейку,
        // новый turn получает свежую; подмена в сессии атомарна (один поток рантайма),
        // поэтому отмена старого никогда не задевает новый, а cancel-нотификация
        // всегда адресуется текущему turn'у.
        let mut interruption: Option<(String, String, String, String)> = None;
        let (context_id, task_id, cancel_flag, active_flag, generation) = {
            let mut state = self.state.borrow_mut();
            let host_snap = state.host.clone();
            let key_snap = state.api_key.clone();
            match state.sessions.get_mut(&session_key) {
                Some(s) => {
                    if s.turn_active.get() {
                        // Текущая ячейка сессии принадлежит старому turn'у — взводим её.
                        s.cancelled.set(true);
                        if let (Some(host), Some(key), Some(flow), Some(task)) =
                            (&host_snap, &key_snap, &s.flow_id, &s.task_id)
                        {
                            interruption = Some((host.clone(), key.clone(), flow.clone(), task.clone()));
                        }
                        log::info!("prompt interrupts active turn — old turn cancelled, new starts immediately");
                    }
                    // Свежая ячейка на каждый turn: перебитие/отмена прошлого не трогает новый.
                    let fresh = std::rc::Rc::new(std::cell::Cell::new(false));
                    s.cancelled = fresh.clone();
                    let gen = s.turn_generation.get() + 1;
                    s.turn_generation.set(gen);
                    (
                        s.context_id.clone(),
                        s.task_id.clone(),
                        fresh,
                        s.turn_active.clone(),
                        gen,
                    )
                }
                None => (
                    None,
                    None,
                    std::rc::Rc::new(std::cell::Cell::new(false)),
                    std::rc::Rc::new(std::cell::Cell::new(false)),
                    0,
                ),
            }
        };
        if let Some((host, key, flow, task)) = interruption {
            // Единая серверная отмена — та же точка, что session/cancel и стоп в вебе.
            let _ = key;
            tokio::task::spawn_local(async move {
                let conn = linnex_core::platform_client::PlatformConnection::new(host, key);
                let client = linnex_core::platform_client::A2aClient::new(conn, flow);
                if let Err(err) = client.cancel_task(&task).await {
                    log::warn!("interruption server cancel failed (best-effort): {err}");
                }
            });
        }
        // Guard снимает turn_active на ЛЮБОМ выходе (включая ?-возвраты и паники
        // раскрутки), но только если новее нас turn не начался — перебитый не гасит перебивающего.
        let generation_cell = {
            let state = self.state.borrow();
            state
                .sessions
                .get(&session_key)
                .map(|s| s.turn_generation.clone())
                .unwrap_or_else(|| std::rc::Rc::new(std::cell::Cell::new(0)))
        };
        let _turn_guard = TurnGuard::new(active_flag.clone(), generation_cell, generation);

        // Запоминаем агента в состоянии сессии: cancel и смена режима адресуют
        // серверные вызовы именно тому flow, который исполняет этот разговор.
        if let Some(session) = self.state.borrow_mut().sessions.get_mut(&session_key) {
            session.flow_id = Some(flow_id.clone());
        }

        let client = linnex_core::platform_client::A2aClient::new(conn, flow_id);
        // Стримим чанки в IDE по мере прихода; порядок сохраняет очередь уведомлений.
        let bound_ctx = std::rc::Rc::new(std::cell::RefCell::new(None::<String>));
        let bound_task = std::rc::Rc::new(std::cell::RefCell::new(None::<String>));
        let stream_error = std::rc::Rc::new(std::cell::RefCell::new(None::<String>));
        let acks = std::rc::Rc::new(std::cell::RefCell::new(Vec::<tokio::sync::oneshot::Receiver<()>>::new()));

        let forwarder_state = (bound_ctx.clone(), bound_task.clone(), stream_error.clone(), acks.clone());
        let forwarder_shared = self.state.clone();
        let forwarder_key = session_key.clone();
        let make_forwarder = |tx: NotificationTx, sid: acp::SessionId| EventForwarder {
            tx,
            session_id: sid,
            acks: forwarder_state.3.clone(),
            bound_ctx: forwarder_state.0.clone(),
            bound_task: forwarder_state.1.clone(),
            stream_error: forwarder_state.2.clone(),
            state: forwarder_shared.clone(),
            session_key: forwarder_key.clone(),
            last_plan_json: None,
        };

        // Отмена во время генерации: read-фаза SSE прерывается по флагу внутри
        // платформенного клиента; send-фаза непрерывна по инварианту доставки.
        // Серверная flow завершается сама — контент остаётся в durable-ленте платформы.
        let result = {
            let mut forwarder = make_forwarder(self.session_update_tx.clone(), args.session_id.clone());
            client
                .send_text_cancellable(
                    &text,
                    context_id.as_deref(),
                    task_id.as_deref(),
                    |event| forwarder.forward(event),
                    Some(cancel_flag.clone()),
                )
                .await
        };

        // Заголовок разговора — первый prompt, который агент видел своими глазами.
        // once-семантика реестра: вызов на каждом turn безопасен, первый выигрывает.
        if result.is_ok() {
            let captured = {
                let state = self.state.borrow();
                state.sessions.get(&session_key).and_then(|s| {
                    match (&s.flow_id, &s.context_id) {
                        (Some(flow), Some(ctx)) => Some(format!("{flow}:{ctx}")),
                        _ => None,
                    }
                })
            };
            if let Some(platform_id) = captured {
                let title: String = text.chars().take(80).collect();
                if let Err(err) = linnex_core::session_registry::set_title_once(&platform_id, &title) {
                    log::warn!("session title capture failed (non-fatal): {err}");
                }
            }
        }

        // Цикл client-tools волн: платформа припарковала вызовы → исполняем в jail
        // с разрешениями IDE → коммит → волна продолжается. Граница — защита от бесконечных цепочек.
        if result.is_ok() {
            let jail_root = {
                let state = self.state.borrow();
                state.sessions.get(&session_key).map(|s| s.cwd.clone())
            };
            if let Some(root) = jail_root {
                if let Ok(jail) = linnex_core::WorkspaceJail::new(&root) {
                    let mode_cell = {
                        let state = self.state.borrow();
                        state
                            .sessions
                            .get(&session_key)
                            .map(|s| s.permission_mode.clone())
                    };
                    let Some(mode_cell) = mode_cell else {
                        log::warn!("session vanished before wave loop: {session_key}");
                        return Ok(acp::PromptResponse::new(acp::StopReason::EndTurn));
                    };
                    let initial_mode = *mode_cell.borrow();
                    let device = crate::client_tools::device_name();
                    let mut executed_tasks = std::collections::HashSet::new();
                    for _wave in 0..32 {
                        // Граница отмены между волнами: новая волна не подхватывается —
                        // незаклейменная работа реконсилируется сервером (TTL/новое сообщение).
                        if cancel_flag.get() {
                            break;
                        }
                        // ctx привязки мог обновиться в первичном стриме
                        let ctx = bound_ctx.borrow().clone().or(context_id.clone());
                        let Some(ctx) = ctx else { break };
                        let caps = self.state.borrow().client_caps;
                        let wave = crate::client_tools::claim_and_execute_wave(
                            &self.conn_slot,
                            &client,
                            &args.session_id,
                            &jail,
                            mode_cell.clone(),
                            cancel_flag.clone(),
                            self.session_update_tx.clone(),
                            &ctx,
                            &device,
                            &executed_tasks,
                            caps,
                        )
                        .await;
                        match wave {
                            Ok(Some((results, wave_ctx, wave_task))) => {
                                executed_tasks.insert(wave_task.clone());
                                // ИНВАРИАНТ once-claimed-always-committed: даже отменённая волна
                                // коммитится (cancelled-маркерами) — flow не висит сервером навечно.
                                // send-фаза коммита непрерывна конструктивно: отмена прерывает
                                // лишь чтение потока ответа внутри клиента, доставка гарантирована.
                                let mut forwarder = make_forwarder(self.session_update_tx.clone(), args.session_id.clone());
                                let committed = client
                                    .send_tool_results_streaming_cancellable(
                                        &wave_ctx,
                                        &wave_task,
                                        &results,
                                        |event| forwarder.forward(event),
                                        Some(cancel_flag.clone()),
                                    )
                                    .await;
                                if let Err(err) = committed {
                                    log::warn!("tool results commit failed: {err}");
                                    break;
                                }
                                if cancel_flag.get() {
                                    break;
                                }
                            }
                            Ok(None) => break,
                            Err(err) => {
                                log::warn!("client tools wave failed: {err}");
                                break;
                            }
                        }
                    }
                    // allow_always-флип внутри волны писал прямо в ячейку — это и есть
                    // живое состояние сессии. IDE узнаёт о внешнем (не ею инициированном)
                    // изменении нативной current_mode_update нотификацией.
                    let final_mode = *mode_cell.borrow();
                    if final_mode != initial_mode {
                        self.emit_mode_update(&args.session_id, final_mode).await?;
                    }
                }
            }
        }

        // Барьер порядка: прежде чем ответить на prompt, дожидаемся доставки всех
        // стрим-чанков в IDE — нотификации протокола не должны обгонять финальный ответ.
        for rx in acks.borrow_mut().drain(..) {
            let _ = rx.await;
        }

        // Сохраняем durable-привязку в состоянии сессии.
        {
            let mut state = self.state.borrow_mut();
            if let Some(session) = state.sessions.get_mut(&session_key) {
                if let Some(ctx) = bound_ctx.borrow().clone() {
                    session.context_id = Some(ctx);
                }
                if let Some(task) = bound_task.borrow().clone() {
                    session.task_id = Some(task);
                }
            }
        }

        if cancel_flag.get() {
            return Ok(acp::PromptResponse::new(acp::StopReason::Cancelled));
        }
        if let Err(err) = result {
            self.emit_text(&args.session_id, format!("Ошибка связи с платформой: {err}"))
                .await?;
        } else if let Some(err) = stream_error.borrow().clone() {
            self.emit_text(&args.session_id, format!("Ошибка протокола платформы: {err}"))
                .await?;
        }
        Ok(acp::PromptResponse::new(acp::StopReason::EndTurn))
    }

    /// Кросс-поверхностное продолжение разговора — уникальная семантика платформы:
    /// разговор durable на сервере, поэтому IDE подхватывает его целиком с историей,
    /// независимо от того, где он вёлся (другая IDE, браузер, компаньон).
    ///
    /// Честность replay: история приходит из GetTask сервера как есть — ни одно
    /// сообщение не синтезируется и не теряется клиентом; все чанки проходят тот
    /// же ordering-barrier, что и live-стрим.
    async fn load_session(
        &self,
        args: acp::LoadSessionRequest,
    ) -> Result<acp::LoadSessionResponse, acp::Error> {
        let raw = args.session_id.to_string();
        // Платформенный id сессии — составной `flow_id:context_id` (split по первому
        // двоеточию: flow_id двоеточий не содержит — контракт сервера).
        let Some((flow_id, context_id)) = raw.split_once(':') else {
            return Err(acp::Error::invalid_params().data(serde_json::json!({
                "cause": "session id must be platform composite flow_id:context_id"
            })));
        };
        let (host, api_key) = {
            let state = self.state.borrow();
            (state.host.clone(), state.api_key.clone())
        };
        let (host, api_key) = match (host, api_key) {
            (Some(h), Some(k)) => (h, k),
            _ => {
                return Err(acp::Error::auth_required().data(serde_json::json!({
                    "hint": "Вызовите authenticate — вход выполняется одним кликом в браузере"
                })));
            }
        };

        // Сессия адресуется тем же id, что запросил клиент, — продолжение прозрачно.
        let session_key = raw.clone();
        {
            let mut state = self.state.borrow_mut();
            state.sessions.insert(
                session_key.clone(),
                crate::SessionState {
                    cwd: args.cwd.clone(),
                    flow_id: Some(flow_id.to_string()),
                    context_id: Some(context_id.to_string()),
                    task_id: None,
                    permission_mode: std::rc::Rc::new(std::cell::RefCell::new(
                        linnex_core::permission::PermissionMode::Ask,
                    )),
                    cancelled: std::rc::Rc::new(std::cell::Cell::new(false)),
                    turn_active: std::rc::Rc::new(std::cell::Cell::new(false)),
                    turn_generation: std::rc::Rc::new(std::cell::Cell::new(0)),
                },
            );
        }

        // Replay истории: GetTask по context_id — сервер резолвит в последний task.
        let conn = linnex_core::platform_client::PlatformConnection::new(host, api_key);
        let client = linnex_core::platform_client::A2aClient::new(conn, flow_id.to_string());
        match client.get_task_history(context_id).await {
            Ok((task_id, _ctx, history)) => {
                if !task_id.is_empty() {
                    if let Some(session) = self.state.borrow_mut().sessions.get_mut(&session_key) {
                        session.task_id = Some(task_id);
                    }
                }
                // Последние 50 сообщений — плановая граница replay; роль маппится
                // в нативные чанки протокола, поэтому IDE рисует историю как живую.
                for (role, text) in history.into_iter().rev().take(50).rev() {
                    let chunk = acp::ContentChunk::new(text.into());
                    let update = if role == "ROLE_USER" || role == "user" {
                        acp::SessionUpdate::UserMessageChunk(chunk)
                    } else {
                        acp::SessionUpdate::AgentMessageChunk(chunk)
                    };
                    self.emit_update(&args.session_id, update).await?;
                }
            }
            Err(err) => {
                // История недоступна — сессия всё равно продолжаема (binding стоит),
                // но пользователь честно видит причину вместо молчаливой потери.
                log::warn!("history replay failed: {err}");
                self.emit_text(
                    &args.session_id,
                    "История разговора недоступна, но продолжение работает — новые сообщения пойдут в тот же контекст.".to_string(),
                )
                .await?;
            }
        }

        // Режимы — те же, что у новой сессии: единая спека, ноль расхождения.
        let spec = permission_mode_spec();
        let modes = acp::SessionModeState::new(
            "ask",
            spec.iter()
                .map(|(id, name, desc)| acp::SessionMode::new(*id, *name).description(*desc))
                .collect::<Vec<_>>(),
        );
        Ok(acp::LoadSessionResponse::new().modes(modes))
    }

    /// Каталог durable-сессий пользователя — кросс-поверхностная уникальная семантика
    /// платформы: разговор, начатый в IDE, продолжается в браузере/компаньоне и наоборот.
    ///
    /// Строгий A2A: серверная правда приходит ТОЛЬКО через ListTasks протокола —
    /// ноль REST-обходов. Сервер скоупит выборку по владельцу токена и flow из URL.
    /// Workspace-привязка и заголовок — локальная правда устройства (session_registry):
    /// перечисляются сессии, которые велись на ЭТОМ устройстве, — для чужих нет честного cwd.
    async fn list_sessions(
        &self,
        args: acp::ListSessionsRequest,
    ) -> Result<acp::ListSessionsResponse, acp::Error> {
        let (host, api_key, flow_id) = {
            let state = self.state.borrow();
            (state.host.clone(), state.api_key.clone(), state.default_flow_id.clone())
        };
        let (host, api_key) = match (host, api_key) {
            (Some(h), Some(k)) => (h, k),
            _ => {
                return Err(acp::Error::auth_required().data(serde_json::json!({
                    "hint": "Вызовите authenticate — вход выполняется одним кликом в браузере"
                })));
            }
        };
        // Flow может быть ещё не discovered (list до первого prompt) — discovery тот же,
        // что в prompt: Lara по имени, иначе первый доступный агент компании.
        let flow_id = match flow_id {
            Some(id) => id,
            None => {
                let probe_conn = linnex_core::platform_client::PlatformConnection::new(host.clone(), api_key.clone());
                let probe = linnex_core::platform_client::A2aClient::new(probe_conn, "probe");
                let flows = probe
                    .list_flows()
                    .await
                    .map_err(|err| acp::Error::internal_error().data(serde_json::json!({ "cause": err })))?;
                let lara = flows
                    .iter()
                    .find(|f| f.name.to_lowercase().contains("lara") || f.name.to_lowercase().contains("лара"));
                let Some(chosen) = lara.or_else(|| flows.first()).map(|f| f.flow_id.clone()) else {
                    return Ok(acp::ListSessionsResponse::new(vec![]));
                };
                self.state.borrow_mut().default_flow_id = Some(chosen.clone());
                chosen
            }
        };

        let conn = linnex_core::platform_client::PlatformConnection::new(host, api_key);
        let client = linnex_core::platform_client::A2aClient::new(conn, flow_id.clone());
        let tasks = client
            .list_tasks(50, None)
            .await
            .map_err(|err| acp::Error::internal_error().data(serde_json::json!({ "cause": err })))?;

        let mut out: Vec<acp::SessionInfo> = Vec::new();
        for (_task_id, context_id, _state, timestamp) in tasks {
            let platform_session_id = format!("{flow_id}:{context_id}");
            // Привязка к workspace этого устройства — единственный честный cwd.
            let Some(binding) = linnex_core::session_registry::binding_for(&platform_session_id) else {
                continue;
            };
            // Фильтр протокола по проекту: чужие workspace исключаются строго.
            if let Some(filter) = &args.cwd {
                if &binding.cwd != filter {
                    continue;
                }
            }
            let mut info = acp::SessionInfo::new(platform_session_id, binding.cwd);
            if let Some(title) = binding.title.filter(|t| !t.is_empty()) {
                info = info.title(title);
            }
            if let Some(ts) = timestamp.filter(|t| !t.is_empty()) {
                info = info.updated_at(ts);
            }
            out.push(info);
        }
        Ok(acp::ListSessionsResponse::new(out))
    }

    async fn cancel(&self, args: acp::CancelNotification) -> Result<(), acp::Error> {
        log::info!("cancel session={:?}", args.session_id);
        // Кооперативная отмена: исполнение проверяет флаг на границах —
        // стрим платформы, каждый tool call волны, ожидание терминала IDE.
        let server_cancel = {
            let state = self.state.borrow();
            match state.sessions.get(&args.session_id.to_string()) {
                Some(session) if session.turn_active.get() => {
                    session.cancelled.set(true);
                    // Единая точка отмены платформы: локальный fast-path мгновенно
                    // отвечает IDE, а серверный tasks/cancel останавливает само
                    // исполнение — LLM-стрим, волну тулов, remote-детей. Без него
                    // отмена была бы косметической: генерация жгла бы токены дальше.
                    match (&state.host, &state.api_key, &session.flow_id, &session.task_id) {
                        (Some(host), Some(key), Some(flow), Some(task)) => {
                            Some((host.clone(), key.clone(), flow.clone(), task.clone()))
                        }
                        _ => None,
                    }
                }
                _ => {
                    // Stale cancel: turn уже завершён или не начинался — отбрасываем,
                    // иначе запоздалый cancel убил бы СЛЕДУЮЩИЙ turn при его старте.
                    log::info!("cancel outside active turn — dropped");
                    None
                }
            }
        };
        if let Some((host, key, flow, task)) = server_cancel {
            // Fire-and-forget: нотификация протокола не блокируется на сети,
            // серверная отмена best-effort — локальная семантика уже гарантирована.
            tokio::task::spawn_local(async move {
                let conn = linnex_core::platform_client::PlatformConnection::new(host, key);
                let client = linnex_core::platform_client::A2aClient::new(conn, flow);
                if let Err(err) = client.cancel_task(&task).await {
                    log::warn!("server cancel failed (best-effort): {err}");
                }
            });
        }
        Ok(())
    }
}

/// Спека режимов подтверждений — единственный источник для legacy modes и v2 configOptions.
/// Порядок значим: от строгого к свободному, как в нативном переключателе IDE.
/// v2 configOption «Режим подтверждений» с текущим значением — из той же спеки, что и modes.
fn mode_config_option(current: &str) -> acp::SessionConfigOption {
    acp::SessionConfigOption::new(
        "mode",
        "Режим подтверждений",
        acp::SessionConfigKind::Select(acp::SessionConfigSelect::new(
            current.to_string(),
            permission_mode_spec()
                .iter()
                .map(|(id, name, _desc)| acp::SessionConfigSelectOption::new(*id, *name))
                .collect::<Vec<_>>(),
        )),
    )
}

fn permission_mode_spec() -> [(&'static str, &'static str, &'static str); 3] {
    [
        ("ask", "Спрашивать", "Каждая пишущая операция требует подтверждения"),
        ("auto_edit", "Авто-правки", "Файлы правятся без подтверждений, shell и удаление — спрашивают"),
        ("allow_all", "Без подтверждений", "Все операции исполняются сразу до конца сессии"),
    ]
}

/// RAII-guard активного turn'а: выставляет turn_active при создании и гарантированно
/// снимает при Drop — на любом пути выхода из prompt, включая ранние возвраты.
struct TurnGuard {
    active: std::rc::Rc<std::cell::Cell<bool>>,
    generation_cell: std::rc::Rc<std::cell::Cell<u64>>,
    generation: u64,
}

impl TurnGuard {
    fn new(
        active: std::rc::Rc<std::cell::Cell<bool>>,
        generation_cell: std::rc::Rc<std::cell::Cell<u64>>,
        generation: u64,
    ) -> Self {
        active.set(true);
        Self { active, generation_cell, generation }
    }
}

impl Drop for TurnGuard {
    fn drop(&mut self) {
        // Перебитый turn не гасит активность перебивающего: флаг снимается,
        // только если новее нас turn не начался.
        if self.generation_cell.get() == self.generation {
            self.active.set(false);
        }
    }
}

/// Ожидание флага отмены: кооперативное, опрос каждые 30мс — один агент-процесс,
/// нагрузка нулевая, задержка реакции незаметна человеку.
pub(crate) async fn watch_cancel(flag: std::rc::Rc<std::cell::Cell<bool>>) {
    while !flag.get() {
        tokio::time::sleep(std::time::Duration::from_millis(30)).await;
    }
}
