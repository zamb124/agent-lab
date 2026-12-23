//! `acp::Agent`: запросы IDE → вызовы ядра и платформы.

use std::cell::{Cell, OnceCell};
use std::env::VarError;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::Duration;

use agent_client_protocol as acp;
use linnex_core::cancellation::{CancelFlag, LocalStop};
use linnex_core::contract::LLMSelection;
use linnex_core::execution::Execution;
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{PlatformApi, PlatformConnection, TurnMetadata};
use linnex_core::routing::ClaimedWave;
use linnex_core::{auth_store, brand, device, login, prefs, session_registry, WorkspaceJail};
use serde::Deserialize;

use crate::client_tools::AcpWaveHost;
use crate::forwarder::{ForwardTarget, Forwarder};
use crate::model_option::{self, ModelChoice, MODEL_OPTION_ID};
use crate::notifier::Notifier;
use crate::slash_commands::{self, SlashCommand};
use crate::{prompt_text, ClientCaps, SessionState, SharedState};

/// Соединение с IDE: появляется после создания `AgentSideConnection`, которому нужен сам агент.
pub type IdeSlot = Rc<OnceCell<Rc<acp::AgentSideConnection>>>;

const MODE_OPTION_ID: &str = "mode";
const BROWSER_AUTH_METHOD: &str = "browser";
const LOGIN_TIMEOUT: Duration = Duration::from_secs(180);
/// Предел волн `local_*` за один ход: защита от бесконечной цепочки инструментов.
const MAX_WAVE_ROUNDS: usize = 32;
const HISTORY_REPLAY_MESSAGES: usize = 50;
const TITLE_CHARS: usize = 80;
const LISTED_TASKS: usize = 20;
const LISTED_DOCUMENTS: usize = 20;
const LISTED_SESSIONS: u32 = 50;

/// Задача worktracker в ответах REST-зеркала (`WorkItem` платформы).
#[derive(Deserialize)]
struct WorkItemLine {
    work_item_id: String,
    title: String,
    state: String,
}

/// Документ office в ответе `GET office/api/v1/documents` (`OfficeDocumentItem`).
#[derive(Deserialize)]
struct DocumentLine {
    file_id: String,
    title: String,
}

pub struct LinnexAcpAgent {
    state: SharedState,
    notifier: Notifier,
    ide: IdeSlot,
    next_session: Cell<u64>,
}

/// Ход, который сейчас исполняется в сессии.
struct Turn {
    number: u64,
    cancel: CancelFlag,
    mode: Rc<Cell<PermissionMode>>,
    jail: WorkspaceJail,
    cwd: PathBuf,
    context_id: Option<String>,
    task_id: Option<String>,
    llm_selection: Option<LLMSelection>,
    _guard: TurnGuard,
}

/// Снимает отметку идущего хода на любом выходе из prompt, если её не занял более новый ход.
struct TurnGuard {
    active: Rc<Cell<Option<u64>>>,
    number: u64,
}

impl Drop for TurnGuard {
    fn drop(&mut self) {
        if self.active.get() == Some(self.number) {
            self.active.set(None);
        }
    }
}

impl LinnexAcpAgent {
    pub fn new(state: SharedState, notifier: Notifier, ide: IdeSlot) -> Self {
        Self {
            state,
            notifier,
            ide,
            next_session: Cell::new(0),
        }
    }

    fn ide(&self) -> Result<Rc<acp::AgentSideConnection>, acp::Error> {
        self.ide
            .get()
            .cloned()
            .ok_or_else(|| internal("IDE connection is not established"))
    }

    /// Подключение запроса. Вход мог случиться в окне уже после старта агента — тогда
    /// хранилище перечитывается, и IDE не нужен перезапуск.
    fn current_connection(&self) -> Result<Option<PlatformConnection>, acp::Error> {
        let known = self.state.borrow().connection.clone();
        if known.is_some() {
            return Ok(known);
        }
        let stored = stored_connection().map_err(internal)?;
        self.state.borrow_mut().connection = stored.clone();
        Ok(stored)
    }

    fn connection(&self) -> Result<PlatformConnection, acp::Error> {
        self.current_connection()?.ok_or_else(auth_required)
    }

    fn require_session(&self, session_key: &str) -> Result<(), acp::Error> {
        if self.state.borrow().sessions.contains_key(session_key) {
            Ok(())
        } else {
            Err(unknown_session(session_key))
        }
    }

    /// Каталог компании и сохранённый выбор загружаются независимо.
    async fn model_catalog(&self) -> Result<(Vec<ModelChoice>, Option<LLMSelection>), acp::Error> {
        let choices = match self.current_connection()? {
            Some(connection) => model_option::load_catalog(&platform_api(connection)?)
                .await
                .map_err(|err| internal(format!("model catalog: {err}")))?,
            None => Vec::new(),
        };
        let saved = prefs::load()
            .map_err(|err| internal(format!("prefs: {err}")))?
            .llm_selection;
        Ok((choices, saved))
    }

    fn config_options(
        &self,
        session_key: &str,
    ) -> Result<Vec<acp::SessionConfigOption>, acp::Error> {
        let state = self.state.borrow();
        let session = state
            .sessions
            .get(session_key)
            .ok_or_else(|| unknown_session(session_key))?;
        session_config_options(session)
    }

    fn set_mode(&self, session_key: &str, mode: PermissionMode) -> Result<(), acp::Error> {
        let state = self.state.borrow();
        let session = state
            .sessions
            .get(session_key)
            .ok_or_else(|| unknown_session(session_key))?;
        session.permission_mode.set(mode);
        Ok(())
    }

    /// Режим сменился не по запросу IDE (`/mode`, «разрешить всегда»): IDE обновляет
    /// и переключатель режимов, и опции сессии.
    async fn announce_mode(&self, session_id: &acp::SessionId) -> Result<(), acp::Error> {
        let session_key = session_id.to_string();
        let mode = {
            let state = self.state.borrow();
            state
                .sessions
                .get(&session_key)
                .ok_or_else(|| unknown_session(&session_key))?
                .permission_mode
                .get()
        };
        let options = self.config_options(&session_key)?;
        self.notifier.queue(
            session_id,
            acp::SessionUpdate::CurrentModeUpdate(acp::CurrentModeUpdate::new(mode.as_str())),
        )?;
        self.notifier
            .send(
                session_id,
                acp::SessionUpdate::ConfigOptionUpdate(acp::ConfigOptionUpdate::new(options)),
            )
            .await
    }

    /// Slash-команды рекламируются после ответа на создание сессии: до него IDE ещё не знает
    /// сессию и отбрасывает её обновления.
    fn advertise_commands(&self, session_id: acp::SessionId) {
        let notifier = self.notifier.clone();
        tokio::task::spawn_local(async move {
            let update = acp::SessionUpdate::AvailableCommandsUpdate(
                acp::AvailableCommandsUpdate::new(slash_commands::advertised()),
            );
            if let Err(err) = notifier.send(&session_id, update).await {
                tracing::error!(%err, session = %session_id, "available commands are not delivered");
            }
        });
    }

    /// Агент компании по умолчанию: Lara по имени, иначе первый доступный; один раз на процесс.
    async fn default_flow(&self, api: &PlatformApi) -> Result<String, String> {
        let cached = self.state.borrow().default_flow_id.clone();
        if let Some(flow_id) = cached {
            return Ok(flow_id);
        }
        let flows = api.list_flows().await.map_err(|err| err.to_string())?;
        let chosen = flows
            .iter()
            .find(|flow| {
                let name = flow.name.to_lowercase();
                name.contains("lara") || name.contains("лара")
            })
            .or_else(|| flows.first())
            .map(|flow| flow.flow_id.clone())
            .ok_or_else(|| "the company has no agents".to_string())?;
        self.state.borrow_mut().default_flow_id = Some(chosen.clone());
        Ok(chosen)
    }

    async fn session_flow(&self, api: &PlatformApi, session_key: &str) -> Result<String, String> {
        let chosen = self
            .state
            .borrow()
            .sessions
            .get(session_key)
            .and_then(|session| session.flow_id.clone());
        match chosen {
            Some(flow_id) => Ok(flow_id),
            None => self.default_flow(api).await,
        }
    }

    /// Новый ход перебивает идущий: тот получает отмену (локально и на сервере), новый
    /// стартует сразу со своим флагом отмены.
    fn begin_turn(
        &self,
        session_key: &str,
        flow_id: &str,
        connection: &PlatformConnection,
    ) -> Result<Turn, acp::Error> {
        let mut state = self.state.borrow_mut();
        let session = state
            .sessions
            .get_mut(session_key)
            .ok_or_else(|| unknown_session(session_key))?;
        model_option::validate_selection(session.llm_selection.as_ref(), &session.model_choices)
            .map_err(invalid_params)?;
        if session.active_turn.get().is_some() {
            session.cancel.cancel();
            if let (Some(flow), Some(task)) = (&session.flow_id, &session.task_id) {
                spawn_server_cancel(connection.clone(), flow.clone(), task.clone());
            }
            tracing::info!(
                session = session_key,
                "new prompt interrupts the active turn"
            );
        }
        session.cancel = CancelFlag::default();
        session.turns_started += 1;
        let number = session.turns_started;
        session.active_turn.set(Some(number));
        session.flow_id = Some(flow_id.to_string());
        Ok(Turn {
            number,
            cancel: session.cancel.clone(),
            mode: session.permission_mode.clone(),
            jail: session.jail.clone(),
            cwd: session.cwd.clone(),
            context_id: session.context_id.clone(),
            task_id: session.task_id.clone(),
            llm_selection: session.llm_selection.clone(),
            _guard: TurnGuard {
                active: session.active_turn.clone(),
                number,
            },
        })
    }

    /// Ход платформы: текст пользователя, затем волны `local_*`, которые платформа
    /// припарковала для этого устройства. Возвращает ошибки, которые увидит пользователь.
    async fn run_turn(
        &self,
        api: &PlatformApi,
        session_id: &acp::SessionId,
        flow_id: &str,
        text: Option<&str>,
        turn: &Turn,
    ) -> Result<Vec<String>, acp::Error> {
        let device = device::device_name();
        let heartbeat = || async {
            if !matches!(
                tokio::time::timeout(Duration::from_secs(3), api.heartbeat(&device)).await,
                Ok(Ok(()))
            ) {
                tracing::warn!("IDE presence could not be confirmed");
            }
        };
        heartbeat().await;
        if turn.cancel.is_cancelled() {
            return Ok(Vec::new());
        }
        let presence = async {
            loop {
                tokio::time::sleep(Duration::from_secs(10)).await;
                heartbeat().await;
            }
        };
        let metadata = TurnMetadata {
            llm_selection: turn.llm_selection.clone(),
            device_name: Some(device.clone()),
        };
        let work = async {
            let mut forwarder = Forwarder::new(
                self.notifier.clone(),
                self.state.clone(),
                ForwardTarget {
                    session_id: session_id.clone(),
                    host: api.connection().host.clone(),
                    flow_id: flow_id.to_string(),
                    cwd: turn.cwd.clone(),
                    turn: turn.number,
                },
                turn.context_id.clone(),
                turn.task_id.clone(),
            );
            let mut problems = Vec::new();
            if let Some(text) = text {
                let sent = api
                    .a2a(flow_id)
                    .send_text(
                        text,
                        turn.context_id.as_deref(),
                        turn.task_id.as_deref(),
                        &metadata,
                        |event| forwarder.forward(event),
                        Some(turn.cancel.clone()),
                    )
                    .await;
                if let Err(err) = sent {
                    problems.push(format!("Ошибка связи с платформой: {err}"));
                    problems.extend(forwarder.take_errors());
                    return Ok(problems);
                }
                if let Some(context_id) = forwarder.context_id().filter(|_| !text.is_empty()) {
                    let title: String = text.chars().take(TITLE_CHARS).collect();
                    if let Err(err) =
                        session_registry::set_title_once(&format!("{flow_id}:{context_id}"), &title)
                    {
                        problems.push(format!("Заголовок разговора не сохранён: {err}"));
                    }
                }
            }
            let ide = self.ide()?;
            let caps = self.state.borrow().client_caps;
            let host = AcpWaveHost {
                client: &*ide,
                notifier: &self.notifier,
                session_id,
                mode: &turn.mode,
                caps,
            };
            let initial_mode = turn.mode.get();
            self.run_waves(
                api,
                text.map(|_| &host),
                &metadata,
                turn,
                &mut forwarder,
                &mut problems,
            )
            .await?;
            if turn.mode.get() != initial_mode {
                self.announce_mode(session_id).await?;
            }
            problems.extend(forwarder.take_errors());
            Ok(problems)
        };
        tokio::select! {
            result = work => result,
            () = presence => unreachable!(),
        }
    }

    /// Волны хода: claim → исполнение ядром с подтверждениями IDE → коммит результатов
    /// с продолжением ответа в IDE. Пока аренда действует, отправляем и результат отмены:
    /// иначе ход висел бы на платформе.
    async fn run_waves(
        &self,
        api: &PlatformApi,
        host: Option<&AcpWaveHost<'_>>,
        metadata: &TurnMetadata,
        turn: &Turn,
        forwarder: &mut Forwarder,
        problems: &mut Vec<String>,
    ) -> Result<(), acp::Error> {
        let Some(device_name) = metadata.device_name.as_deref() else {
            return Ok(());
        };
        for round in 0..MAX_WAVE_ROUNDS {
            if turn.cancel.is_cancelled()
                || ((host.is_some() || round > 0) && !forwarder.interrupted())
            {
                return Ok(());
            }
            let Some(target) = forwarder.wave_target() else {
                return Ok(());
            };
            let wave = match ClaimedWave::acquire_ide(
                api,
                target,
                device_name,
                &turn.jail,
                &turn.cancel,
                host.is_none(),
            )
            .await
            {
                Ok(Some(record)) => record,
                Ok(None) => return Ok(()),
                Err(err) if host.is_none() => {
                    tracing::warn!(kind = err.kind(), "could not verify IDE recovery");
                    problems.push(
                        "Не удалось восстановить результат. Проверьте подключение и откройте историю в исходной папке проекта. Команды не запускались.".into(),
                    );
                    return Ok(());
                }
                Err(err) => {
                    problems.push(format!("Волна инструментов не получена: {err}"));
                    return Ok(());
                }
            };
            let (record, lease) = (wave.record, wave.lease);
            let execution = match Execution::open_ide(
                api.connection(),
                &record,
                &lease,
                &turn.jail,
                &turn.cancel,
            ) {
                Ok(execution) => execution,
                Err(err) => {
                    problems.push(release_claim(api, lease, err.to_string()).await);
                    return Ok(());
                }
            };
            let results = if let Some(host) = host {
                let Some(results) = execution.run_with_lease(&lease, host, &record.calls).await
                else {
                    problems.push(
                        release_claim(api, lease, "локальное выполнение остановлено".into()).await,
                    );
                    return Ok(());
                };
                results
            } else {
                match execution.recover_ide(&lease, &record.calls).await {
                    Ok(results) => results,
                    Err(err) => {
                        tracing::warn!(kind = err.kind(), "IDE recovery unavailable");
                        if let Err(err) = lease.release(api).await {
                            tracing::warn!(kind = err.kind(), "IDE recovery release failed");
                        }
                        problems.push("Нет подтверждённого результата для этой папки. Команды не запускались. Проверьте изменения перед продолжением.".into());
                        return Ok(());
                    }
                }
            };
            forwarder.begin_continuation();
            let committed = api
                .a2a(record.flow_id.clone())
                .send_tool_results(
                    &record.context_id,
                    lease.payload(),
                    &results,
                    metadata,
                    |event| forwarder.forward(event),
                    Some(turn.cancel.clone()),
                )
                .await;
            if let Err(err) = committed {
                let failure = format!("результаты не переданы платформе: {err}");
                problems.push(release_claim(api, lease, failure).await);
                return Ok(());
            }
        }
        if forwarder.interrupted() && !turn.cancel.is_cancelled() {
            problems.push(format!(
                "Достигнут предел волн инструментов за один ход: {MAX_WAVE_ROUNDS}"
            ));
        }
        Ok(())
    }

    async fn execute_slash(
        &self,
        api: &PlatformApi,
        command: SlashCommand,
        session_id: &acp::SessionId,
    ) -> Result<String, acp::Error> {
        let session_key = session_id.to_string();
        Ok(match command {
            SlashCommand::Help => slash_commands::help_text(),
            SlashCommand::Mode(mode_id) => match PermissionMode::parse(&mode_id) {
                Ok(mode) => {
                    self.set_mode(&session_key, mode)?;
                    self.announce_mode(session_id).await?;
                    format!("Режим подтверждений: {}", mode.as_str())
                }
                Err(_) => format!(
                    "Неизвестный режим «{mode_id}». Доступны: {}.",
                    mode_ids().join(", ")
                ),
            },
            SlashCommand::Tasks => reply(tasks_text(api).await, "Не удалось получить задачи"),
            SlashCommand::TaskNew(title) => reply(
                created_task_text(api, &title).await,
                "Не удалось создать задачу",
            ),
            SlashCommand::Docs => reply(documents_text(api).await, "Не удалось получить документы"),
            SlashCommand::Agents => reply(
                self.agents_text(api, &session_key).await,
                "Не удалось получить список агентов",
            ),
            SlashCommand::AgentSwitch(flow_id) => {
                self.switch_agent(api, &session_key, &flow_id).await?
            }
        })
    }

    async fn agents_text(&self, api: &PlatformApi, session_key: &str) -> Result<String, String> {
        let flows = api.list_flows().await.map_err(|err| err.to_string())?;
        let current = {
            let state = self.state.borrow();
            state
                .sessions
                .get(session_key)
                .and_then(|session| session.flow_id.clone())
                .or_else(|| state.default_flow_id.clone())
        };
        let mut out = String::from("Агенты компании:\n");
        for flow in &flows {
            let marker = if current.as_deref() == Some(flow.flow_id.as_str()) {
                " ← текущий"
            } else {
                ""
            };
            out.push_str(&format!("  {} — {}{marker}\n", flow.flow_id, flow.name));
        }
        out.push_str("Переключение: /agent <id>");
        Ok(out)
    }

    /// Переключение агента начинает новый разговор: продолжать контекст прошлого агента
    /// с другим было бы рассинхроном.
    async fn switch_agent(
        &self,
        api: &PlatformApi,
        session_key: &str,
        flow_id: &str,
    ) -> Result<String, acp::Error> {
        let flows = match api.list_flows().await {
            Ok(flows) => flows,
            Err(err) => return Ok(format!("Не удалось получить список агентов: {err}")),
        };
        let Some(found) = flows.iter().find(|flow| flow.flow_id == flow_id) else {
            let available: Vec<&str> = flows.iter().map(|flow| flow.flow_id.as_str()).collect();
            return Ok(format!(
                "Агент «{flow_id}» не найден. Доступны: {}",
                available.join(", ")
            ));
        };
        let mut state = self.state.borrow_mut();
        let session = state
            .sessions
            .get_mut(session_key)
            .ok_or_else(|| unknown_session(session_key))?;
        session.flow_id = Some(found.flow_id.clone());
        session.context_id = None;
        session.task_id = None;
        Ok(format!(
            "Агент переключён: {} — новый разговор начнётся с ним.",
            found.name
        ))
    }
}

#[async_trait::async_trait(?Send)]
impl acp::Agent for LinnexAcpAgent {
    async fn initialize(
        &self,
        args: acp::InitializeRequest,
    ) -> Result<acp::InitializeResponse, acp::Error> {
        tracing::info!(client = ?args.client_info, "initialize");
        {
            let mut state = self.state.borrow_mut();
            state.client_caps = ClientCaps {
                fs_read: args.client_capabilities.fs.read_text_file,
                fs_write: args.client_capabilities.fs.write_text_file,
            };
            // Discovery must work before an OS keyring is available. The first
            // session resolves credentials through current_connection().
            state.connection = None;
        }
        Ok(acp::InitializeResponse::new(acp::ProtocolVersion::V1)
            .agent_info(
                acp::Implementation::new(env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"))
                    .title(brand::PRODUCT_NAME),
            )
            .agent_capabilities(
                acp::AgentCapabilities::new()
                    .load_session(true)
                    .prompt_capabilities(acp::PromptCapabilities::new().embedded_context(true)),
            )
            .auth_methods(vec![acp::AuthMethod::Agent(
                acp::AuthMethodAgent::new(BROWSER_AUTH_METHOD, "Вход через браузер").description(
                    format!(
                        "Подтверждение в браузере; ключ устройства хранится в системном хранилище и общий с окном {}.",
                        brand::PRODUCT_NAME
                    ),
                ),
            )]))
    }

    /// Вход общий с окном: если устройство уже вошло, браузер не открывается.
    async fn authenticate(
        &self,
        args: acp::AuthenticateRequest,
    ) -> Result<acp::AuthenticateResponse, acp::Error> {
        let method = &*args.method_id.0;
        if method != BROWSER_AUTH_METHOD {
            return Err(acp::Error::invalid_params().data(serde_json::json!({
                "reason": format!("unknown auth method: {method}"),
                "available": [BROWSER_AUTH_METHOD],
            })));
        }
        let credentials = match auth_store::load().map_err(internal)? {
            Some(credentials) => credentials,
            None => login::browser_login(&brand::platform_host(), LOGIN_TIMEOUT)
                .await
                .map_err(|err| internal(format!("browser login: {err}")))?,
        };
        tracing::info!(
            user_id = %credentials.account.user_id,
            company_id = %credentials.account.company_id,
            "authenticated"
        );
        self.state.borrow_mut().connection =
            Some(PlatformConnection::from_credentials(&credentials));
        Ok(acp::AuthenticateResponse::default())
    }

    /// cwd проекта IDE — корень рабочей папки: пользователь не выбирает её отдельно.
    async fn new_session(
        &self,
        args: acp::NewSessionRequest,
    ) -> Result<acp::NewSessionResponse, acp::Error> {
        let jail = WorkspaceJail::new(&args.cwd)
            .map_err(|err| invalid_params(format!("cwd {}: {err}", args.cwd.display())))?;
        let (choices, selection) = self.model_catalog().await?;
        let number = self.next_session.get();
        self.next_session.set(number + 1);
        let session_id = acp::SessionId::new(format!("acp-{number}"));
        let session = SessionState::new(args.cwd.clone(), jail, choices, selection);
        let response = acp::NewSessionResponse::new(session_id.clone())
            .modes(mode_state(session.permission_mode.get()))
            .config_options(session_config_options(&session)?);
        self.state
            .borrow_mut()
            .sessions
            .insert(session_id.to_string(), session);
        tracing::info!(session = %session_id, cwd = %args.cwd.display(), "new session");
        self.advertise_commands(session_id);
        Ok(response)
    }

    async fn set_session_mode(
        &self,
        args: acp::SetSessionModeRequest,
    ) -> Result<acp::SetSessionModeResponse, acp::Error> {
        let mode = parse_mode(&args.mode_id.0)?;
        self.set_mode(&args.session_id.to_string(), mode)?;
        tracing::info!(session = %args.session_id, mode = mode.as_str(), "set mode");
        Ok(acp::SetSessionModeResponse::default())
    }

    /// `mode` — режим подтверждений; `model` — модель ходов сессии, запоминается как последняя
    /// выбранная (модель компании по умолчанию снимает выбор).
    async fn set_session_config_option(
        &self,
        args: acp::SetSessionConfigOptionRequest,
    ) -> Result<acp::SetSessionConfigOptionResponse, acp::Error> {
        let session_key = args.session_id.to_string();
        let value = &*args.value.0;
        match &*args.config_id.0 {
            MODE_OPTION_ID => self.set_mode(&session_key, parse_mode(value)?)?,
            MODEL_OPTION_ID => {
                let selection = {
                    let state = self.state.borrow();
                    let session = state
                        .sessions
                        .get(&session_key)
                        .ok_or_else(|| unknown_session(&session_key))?;
                    model_option::decode(value, &session.model_choices).map_err(invalid_params)?
                };
                prefs::update(|prefs| prefs.llm_selection = selection.clone())
                    .map_err(|err| internal(format!("prefs: {err}")))?;
                let mut state = self.state.borrow_mut();
                let session = state
                    .sessions
                    .get_mut(&session_key)
                    .ok_or_else(|| unknown_session(&session_key))?;
                session.llm_selection = selection;
            }
            other => {
                return Err(acp::Error::invalid_params().data(serde_json::json!({
                    "reason": format!("unknown config option: {other}"),
                    "available": [MODE_OPTION_ID, MODEL_OPTION_ID],
                })));
            }
        }
        tracing::info!(session = %session_key, option = %args.config_id, "config option set");
        Ok(acp::SetSessionConfigOptionResponse::new(
            self.config_options(&session_key)?,
        ))
    }

    async fn prompt(&self, args: acp::PromptRequest) -> Result<acp::PromptResponse, acp::Error> {
        let text = prompt_text(&args.prompt);
        let session_key = args.session_id.to_string();
        tracing::info!(session = %session_key, chars = text.chars().count(), "prompt");
        self.require_session(&session_key)?;
        let connection = self.connection()?;
        let api = platform_api(connection.clone())?;

        // Slash-команды — дело клиента: в LLM платформы не уходят и завершают ход сразу.
        if let Some(command) = slash_commands::parse(&text) {
            let reply = self.execute_slash(&api, command, &args.session_id).await?;
            self.notifier
                .send(&args.session_id, text_update(reply))
                .await?;
            return Ok(acp::PromptResponse::new(acp::StopReason::EndTurn));
        }

        let flow_id = match self.session_flow(&api, &session_key).await {
            Ok(flow_id) => flow_id,
            Err(err) => {
                self.notifier
                    .send(
                        &args.session_id,
                        text_update(format!("Не удалось выбрать агента платформы: {err}")),
                    )
                    .await?;
                return Ok(acp::PromptResponse::new(acp::StopReason::EndTurn));
            }
        };
        let turn = self.begin_turn(&session_key, &flow_id, &connection)?;
        let problems = self
            .run_turn(&api, &args.session_id, &flow_id, Some(&text), &turn)
            .await?;
        if turn.cancel.is_cancelled() {
            let notice = match turn.cancel.stop_reason() {
                Some(LocalStop::Interrupted) => Some("Выполнение прервано из-за сна компьютера или длительной паузы. Перед повторным запуском проверьте изменения в папке проекта."),
                Some(LocalStop::RecoveryFailed) => Some("Не удалось подтвердить результат локального действия в этой папке. Проверьте изменения перед новой попыткой."),
                Some(LocalStop::WorkspaceRevoked) => Some("Доступ к папке проекта изменился. Откройте нужную папку и начните новую задачу."),
                Some(LocalStop::Cancelled) | None => None,
            };
            if let Some(text) = notice {
                self.notifier
                    .queue(&args.session_id, text_update(text.into()))?;
            }
            for problem in &problems {
                tracing::warn!(session = %session_key, problem, "cancelled turn did not finish cleanly");
            }
            self.notifier.flush().await?;
            return Ok(acp::PromptResponse::new(acp::StopReason::Cancelled));
        }
        for problem in problems {
            self.notifier
                .queue(&args.session_id, text_update(problem))?;
        }
        // Ответ на prompt не обгоняет поток: всё поставленное в очередь уже у IDE.
        self.notifier.flush().await?;
        Ok(acp::PromptResponse::new(acp::StopReason::EndTurn))
    }

    /// Разговор живёт на платформе, поэтому IDE подхватывает его целиком, где бы он ни вёлся.
    /// История ListTasks и продолжение после доставки сохранённых результатов
    /// проходят через одну очередь. Загрузка не даёт права запускать команды.
    async fn load_session(
        &self,
        args: acp::LoadSessionRequest,
    ) -> Result<acp::LoadSessionResponse, acp::Error> {
        let session_key = args.session_id.to_string();
        let Some((flow_id, context_id)) = session_key.split_once(':') else {
            return Err(invalid_params(
                "session id must be the platform composite flow_id:context_id",
            ));
        };
        let connection = self.connection()?;
        let jail = WorkspaceJail::new(&args.cwd)
            .map_err(|err| invalid_params(format!("cwd {}: {err}", args.cwd.display())))?;
        let (choices, selection) = self.model_catalog().await?;
        if self
            .state
            .borrow()
            .sessions
            .get(&session_key)
            .is_some_and(|s| s.active_turn.get().is_some())
        {
            return Err(invalid_params("session already has an active turn"));
        }
        let mut session = SessionState::new(args.cwd.clone(), jail, choices, selection);
        session.flow_id = Some(flow_id.to_string());
        session.context_id = Some(context_id.to_string());
        let response = acp::LoadSessionResponse::new()
            .modes(mode_state(session.permission_mode.get()))
            .config_options(session_config_options(&session)?);
        self.state
            .borrow_mut()
            .sessions
            .insert(session_key.clone(), session);

        let api = platform_api(connection.clone())?;
        let turn = self.begin_turn(&session_key, flow_id, &connection)?;
        let history = api
            .a2a(flow_id)
            .context_history(context_id)
            .await
            .map_err(|err| err.to_string())
            .and_then(|history| {
                replay_updates(history.messages)
                    .map(|updates| (history.task_id, history.input_required, updates))
            });
        if turn.cancel.is_cancelled() {
            return Ok(response);
        }
        match history {
            Ok((task_id, input_required, updates)) => {
                let mut turn = turn;
                turn.task_id = task_id;
                if let Some(session) = self.state.borrow_mut().sessions.get_mut(&session_key) {
                    session.task_id = turn.task_id.clone();
                }
                for update in updates {
                    self.notifier.queue(&args.session_id, update)?;
                }
                if input_required && turn.task_id.is_some() {
                    self.notifier.flush().await?;
                    let recovery = self.run_turn(&api, &args.session_id, flow_id, None, &turn);
                    let timeout =
                        "Платформа не подтвердила восстановление. Откройте историю ещё раз.";
                    let notices =
                        match tokio::time::timeout(Duration::from_secs(30), recovery).await {
                            Ok(result) => result?,
                            Err(_) => vec![timeout.into()],
                        };
                    for notice in notices {
                        self.notifier.queue(&args.session_id, text_update(notice))?;
                    }
                }
            }
            Err(err) => {
                tracing::warn!(%err, session = %session_key, "history replay failed");
                self.notifier.queue(
                    &args.session_id,
                    text_update(format!(
                        "История разговора недоступна: {err}. Новые сообщения продолжат тот же разговор."
                    )),
                )?;
            }
        }
        self.notifier.flush().await?;
        self.advertise_commands(args.session_id);
        Ok(response)
    }

    /// Сначала незавершённые задачи IDE у всех агентов, затем история основного.
    /// Показываем только разговоры платформы с локальной привязкой к папке.
    async fn list_sessions(
        &self,
        args: acp::ListSessionsRequest,
    ) -> Result<acp::ListSessionsResponse, acp::Error> {
        let api = platform_api(self.connection()?)?;
        let flow_id = self.default_flow(&api).await.map_err(internal)?;
        let mut bindings = session_registry::bindings(args.cwd.as_deref()).map_err(internal)?;
        let client = api.a2a(flow_id.clone());
        let device = device::device_name();
        let (tasks, pending) = tokio::join!(
            client.list_tasks(LISTED_SESSIONS, None),
            tokio::time::timeout(
                Duration::from_secs(3),
                linnex_core::routing::pending_ide_sessions(&api, &device)
            )
        );
        let pending = match pending {
            Ok(Ok(items)) => items,
            _ => {
                tracing::warn!("pending IDE sessions unavailable");
                Vec::new()
            }
        };
        let history = tasks
            .map_err(internal)?
            .into_iter()
            .map(|(_, context, _, at)| (format!("{flow_id}:{context}"), at));
        let mut sessions = Vec::new();
        for (platform_session_id, timestamp) in pending.into_iter().chain(history) {
            let Some(binding) = bindings.remove(&platform_session_id) else {
                continue;
            };
            let mut info = acp::SessionInfo::new(platform_session_id, binding.cwd);
            if let Some(title) = binding.title {
                info = info.title(title);
            }
            if let Some(timestamp) = timestamp {
                info = info.updated_at(timestamp);
            }
            sessions.push(info);
        }
        Ok(acp::ListSessionsResponse::new(sessions))
    }

    /// Отмена — флаг хода (поток, волна, ожидание карточки и работа shell) и CancelTask на
    /// платформе: без него генерация продолжала бы тратить токены. Отмена вне хода отбрасывается,
    /// иначе запоздалый cancel убил бы следующий ход.
    async fn cancel(&self, args: acp::CancelNotification) -> Result<(), acp::Error> {
        let session_key = args.session_id.to_string();
        let state = self.state.borrow();
        let session = state
            .sessions
            .get(&session_key)
            .ok_or_else(|| unknown_session(&session_key))?;
        if session.active_turn.get().is_none() {
            tracing::info!(session = %session_key, "cancel outside an active turn is dropped");
            return Ok(());
        }
        session.cancel.cancel();
        tracing::info!(session = %session_key, "turn cancelled");
        if let (Some(connection), Some(flow), Some(task)) =
            (&state.connection, &session.flow_id, &session.task_id)
        {
            spawn_server_cancel(connection.clone(), flow.clone(), task.clone());
        }
        Ok(())
    }
}

/// Серверная отмена не задерживает ответ IDE: её сбой виден в логе агента.
fn spawn_server_cancel(connection: PlatformConnection, flow_id: String, task_id: String) {
    tokio::task::spawn_local(async move {
        let cancelled = match PlatformApi::new(connection) {
            Ok(api) => api.a2a(flow_id).cancel_task(&task_id).await,
            Err(err) => Err(err),
        };
        if let Err(err) = cancelled {
            tracing::warn!(%err, task_id, "server-side CancelTask failed");
        }
    });
}

/// Коммит волны не удался: claim освобождается, чтобы волну можно было исполнить заново.
async fn release_claim(api: &PlatformApi, lease: ClaimedWave, failure: String) -> String {
    match lease.release(api).await {
        Ok(true) => {
            format!("Волна инструментов не завершена: {failure}. Аренда освобождена.")
        }
        Ok(_) => format!(
            "Волна инструментов не завершена: {failure}. Аренда уже не принадлежит этому устройству."
        ),
        Err(err) => {
            format!("Волна инструментов не завершена: {failure}. Не удалось освободить аренду: {err}")
        }
    }
}

fn env_value(name: &str) -> Result<Option<String>, String> {
    match std::env::var(name) {
        Ok(value) if !value.is_empty() => Ok(Some(value)),
        Ok(_) | Err(VarError::NotPresent) => Ok(None),
        Err(VarError::NotUnicode(_)) => Err(format!("{name} is not valid unicode")),
    }
}

/// `LINNEX_HOST` + `LINNEX_API_KEY` вместе: CI, headless-машины и golden-тесты агента.
pub fn env_connection() -> Result<Option<PlatformConnection>, String> {
    match (env_value("LINNEX_HOST")?, env_value("LINNEX_API_KEY")?) {
        (Some(host), Some(api_key)) => Ok(Some(PlatformConnection::new(host, api_key))),
        _ => Ok(None),
    }
}

/// Подключение устройства: окружение, иначе вход из хранилища ключей ОС — общий с окном.
pub fn stored_connection() -> Result<Option<PlatformConnection>, String> {
    if let Some(connection) = env_connection()? {
        return Ok(Some(connection));
    }
    Ok(auth_store::load()
        .map_err(|err| format!("credentials: {err}"))?
        .as_ref()
        .map(PlatformConnection::from_credentials))
}

fn platform_api(connection: PlatformConnection) -> Result<PlatformApi, acp::Error> {
    PlatformApi::new(connection).map_err(internal)
}

fn session_config_options(
    session: &SessionState,
) -> Result<Vec<acp::SessionConfigOption>, acp::Error> {
    Ok(vec![
        mode_option(session.permission_mode.get()),
        model_option::config_option(&session.model_choices, session.llm_selection.as_ref())
            .map_err(internal)?,
    ])
}

/// Подпись и описание режима ядра в переключателе IDE.
fn mode_text(mode: PermissionMode) -> (&'static str, &'static str) {
    match mode {
        PermissionMode::Ask => (
            "Спрашивать",
            "Каждая пишущая операция требует подтверждения",
        ),
        PermissionMode::AutoEdit => (
            "Авто-правки",
            "Файлы правятся без подтверждений, shell и удаление — спрашивают",
        ),
        PermissionMode::AllowAll => (
            "Без подтверждений",
            "Все операции исполняются сразу до конца сессии",
        ),
    }
}

fn mode_ids() -> Vec<&'static str> {
    PermissionMode::ALL
        .iter()
        .map(|mode| mode.as_str())
        .collect()
}

fn parse_mode(mode_id: &str) -> Result<PermissionMode, acp::Error> {
    PermissionMode::parse(mode_id).map_err(|reason| {
        acp::Error::invalid_params().data(serde_json::json!({
            "reason": reason,
            "available": mode_ids(),
        }))
    })
}

/// Режимы ядра как session modes ACP: прежний механизм IDE и config option `mode` — одна ячейка.
fn mode_state(current: PermissionMode) -> acp::SessionModeState {
    acp::SessionModeState::new(
        current.as_str(),
        PermissionMode::ALL
            .iter()
            .map(|mode| {
                let (name, description) = mode_text(*mode);
                acp::SessionMode::new(mode.as_str(), name).description(description)
            })
            .collect::<Vec<_>>(),
    )
}

fn mode_option(current: PermissionMode) -> acp::SessionConfigOption {
    acp::SessionConfigOption::select(
        MODE_OPTION_ID,
        "Режим подтверждений",
        current.as_str(),
        PermissionMode::ALL
            .iter()
            .map(|mode| {
                let (name, description) = mode_text(*mode);
                acp::SessionConfigSelectOption::new(mode.as_str(), name).description(description)
            })
            .collect::<Vec<_>>(),
    )
    .category(acp::SessionConfigOptionCategory::Mode)
}

/// Последние сообщения истории как чанки ACP; роли — проводная форма A2A платформы.
fn replay_updates(history: Vec<(String, String)>) -> Result<Vec<acp::SessionUpdate>, String> {
    let skip = history.len().saturating_sub(HISTORY_REPLAY_MESSAGES);
    history
        .into_iter()
        .skip(skip)
        .map(|(role, text)| {
            let chunk = acp::ContentChunk::new(text.into());
            match role.as_str() {
                "ROLE_USER" => Ok(acp::SessionUpdate::UserMessageChunk(chunk)),
                "ROLE_AGENT" => Ok(acp::SessionUpdate::AgentMessageChunk(chunk)),
                other => Err(format!("GetTask: unknown message role {other}")),
            }
        })
        .collect()
}

async fn tasks_text(api: &PlatformApi) -> Result<String, String> {
    let items = api
        .list_work_items(LISTED_TASKS)
        .await
        .map_err(|err| err.to_string())?;
    if items.is_empty() {
        return Ok("Открытых задач нет — всё сделано.".into());
    }
    let mut out = String::from("Открытые задачи:\n");
    for item in &items {
        let item = WorkItemLine::deserialize(item).map_err(|err| format!("work item: {err}"))?;
        out.push_str(&format!(
            "  • {} ({}) — `{}`\n",
            item.title, item.state, item.work_item_id
        ));
    }
    Ok(out)
}

async fn created_task_text(api: &PlatformApi, title: &str) -> Result<String, String> {
    let created = api
        .create_work_item(title)
        .await
        .map_err(|err| err.to_string())?;
    let item = WorkItemLine::deserialize(&created).map_err(|err| format!("work item: {err}"))?;
    Ok(format!(
        "Задача создана: «{}» — `{}`.",
        item.title, item.work_item_id
    ))
}

async fn documents_text(api: &PlatformApi) -> Result<String, String> {
    let items = api.list_documents().await.map_err(|err| err.to_string())?;
    if items.is_empty() {
        return Ok("Документов пока нет.".into());
    }
    let mut out = String::from("Последние документы:\n");
    for item in items.iter().take(LISTED_DOCUMENTS) {
        let document = DocumentLine::deserialize(item).map_err(|err| format!("document: {err}"))?;
        out.push_str(&format!(
            "  • {} — `{}`\n",
            document.title, document.file_id
        ));
    }
    Ok(out)
}

/// Ответ slash-команды: ошибка платформы показывается пользователю текстом хода.
fn reply(outcome: Result<String, String>, failure: &str) -> String {
    match outcome {
        Ok(text) => text,
        Err(err) => format!("{failure}: {err}"),
    }
}

fn text_update(text: String) -> acp::SessionUpdate {
    acp::SessionUpdate::AgentMessageChunk(acp::ContentChunk::new(text.into()))
}

fn internal(reason: impl std::fmt::Display) -> acp::Error {
    acp::Error::internal_error().data(serde_json::json!({ "reason": reason.to_string() }))
}

fn invalid_params(reason: impl std::fmt::Display) -> acp::Error {
    acp::Error::invalid_params().data(serde_json::json!({ "reason": reason.to_string() }))
}

fn unknown_session(session_key: &str) -> acp::Error {
    invalid_params(format!("unknown session: {session_key}"))
}

fn auth_required() -> acp::Error {
    acp::Error::auth_required().data(serde_json::json!({
        "hint": "Вызовите authenticate: вход — одно подтверждение в браузере"
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn history_roles_follow_a2a_wire_form() {
        let updates = replay_updates(vec![
            ("ROLE_USER".into(), "собери проект".into()),
            ("ROLE_AGENT".into(), "готово".into()),
        ])
        .unwrap();
        let kinds: Vec<String> = updates
            .iter()
            .map(|update| serde_json::to_value(update).unwrap()["sessionUpdate"].to_string())
            .collect();
        assert_eq!(kinds, ["\"user_message_chunk\"", "\"agent_message_chunk\""]);
        assert!(replay_updates(vec![("assistant".into(), "x".into())]).is_err());
    }

    #[test]
    fn history_replay_keeps_latest_messages() {
        let history: Vec<(String, String)> = (0..HISTORY_REPLAY_MESSAGES + 5)
            .map(|index| ("ROLE_USER".to_string(), format!("m{index}")))
            .collect();
        let updates = replay_updates(history).unwrap();
        assert_eq!(updates.len(), HISTORY_REPLAY_MESSAGES);
        let first = serde_json::to_value(&updates[0]).unwrap();
        assert_eq!(first["content"]["text"], "m5");
    }

    #[test]
    fn mode_option_lists_core_modes_with_category() {
        let option = serde_json::to_value(mode_option(PermissionMode::AutoEdit)).unwrap();
        assert_eq!(option["category"], "mode");
        assert_eq!(option["currentValue"], "auto_edit");
        let values: Vec<&str> = option["options"]
            .as_array()
            .unwrap()
            .iter()
            .map(|item| item["value"].as_str().unwrap())
            .collect();
        assert_eq!(values, ["ask", "auto_edit", "allow_all"]);
        let error = serde_json::to_value(parse_mode("yolo").unwrap_err()).unwrap();
        assert_eq!(error["data"]["available"], serde_json::json!(values));
    }
}
