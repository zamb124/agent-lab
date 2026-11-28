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
}

impl EventForwarder {
    fn forward(&mut self, event: linnex_core::platform_client::PromptEvent) {
        use linnex_core::platform_client::PromptEvent;
        match event {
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
                *self.bound_ctx.borrow_mut() = Some(context_id);
                *self.bound_task.borrow_mut() = Some(task_id);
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
                        .load_session(false)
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
        .unwrap_or_else(|| "https://linnex.ru".to_string());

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
                    state.host = Some(profile.host);
                    state.api_key = Some(key);
                } else {
                    // Креды только что сохранены внутри terminal_login — fallback чтения.
                    let mut state = self.state.borrow_mut();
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

        // Агент по умолчанию: discovery первого подходящего flow (Lara либо первый доступный).
        // Пользовательская смена агента — config options (фаза 4 мегаплана).
        let flow_id = {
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
        let (context_id, task_id) = {
            let state = self.state.borrow();
            match state.sessions.get(&session_key) {
                Some(s) => (s.context_id.clone(), s.task_id.clone()),
                None => (None, None),
            }
        };

        let client = linnex_core::platform_client::A2aClient::new(conn, flow_id);
        // Стримим чанки в IDE по мере прихода; порядок сохраняет очередь уведомлений.
        let bound_ctx = std::rc::Rc::new(std::cell::RefCell::new(None::<String>));
        let bound_task = std::rc::Rc::new(std::cell::RefCell::new(None::<String>));
        let stream_error = std::rc::Rc::new(std::cell::RefCell::new(None::<String>));
        let acks = std::rc::Rc::new(std::cell::RefCell::new(Vec::<tokio::sync::oneshot::Receiver<()>>::new()));

        let forwarder_state = (bound_ctx.clone(), bound_task.clone(), stream_error.clone(), acks.clone());
        let make_forwarder = |tx: NotificationTx, sid: acp::SessionId| EventForwarder {
            tx,
            session_id: sid,
            acks: forwarder_state.3.clone(),
            bound_ctx: forwarder_state.0.clone(),
            bound_task: forwarder_state.1.clone(),
            stream_error: forwarder_state.2.clone(),
        };

        let result = {
            let mut forwarder = make_forwarder(self.session_update_tx.clone(), args.session_id.clone());
            client
                .send_text(&text, context_id.as_deref(), task_id.as_deref(), |event| {
                    forwarder.forward(event);
                })
                .await
        };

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
                            &ctx,
                            &device,
                            &executed_tasks,
                            caps,
                        )
                        .await;
                        match wave {
                            Ok(Some((results, wave_ctx, wave_task))) => {
                                executed_tasks.insert(wave_task.clone());
                                // Стриминг-коммит: продолжение волны уходит в IDE вживую —
                                // пользователь видит ответ агента после исполнения на его машине.
                                let mut forwarder = make_forwarder(self.session_update_tx.clone(), args.session_id.clone());
                                if let Err(err) = client
                                    .send_tool_results_streaming(&wave_ctx, &wave_task, &results, |event| {
                                        forwarder.forward(event);
                                    })
                                    .await
                                {
                                    log::warn!("tool results commit failed: {err}");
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

        if let Err(err) = result {
            self.emit_text(&args.session_id, format!("Ошибка связи с платформой: {err}"))
                .await?;
        } else if let Some(err) = stream_error.borrow().clone() {
            self.emit_text(&args.session_id, format!("Ошибка протокола платформы: {err}"))
                .await?;
        }
        Ok(acp::PromptResponse::new(acp::StopReason::EndTurn))
    }

    async fn cancel(&self, args: acp::CancelNotification) -> Result<(), acp::Error> {
        log::info!("cancel session={:?}", args.session_id);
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
