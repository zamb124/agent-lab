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
}

impl LinnexAcpAgent {
    pub fn new() -> (Self, NotificationRx) {
        Self::with_state(new_shared_state())
    }

    /// Точка инъекции состояния для тестов: разделяемое состояние видно снаружи.
    pub fn with_state(state: SharedState) -> (Self, NotificationRx) {
        let (tx, rx) = mpsc::unbounded_channel();
        (
            Self {
                state: Rc::clone(&state),
                session_update_tx: tx,
                next_acp_session: Cell::new(0),
            },
            rx,
        )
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

#[async_trait::async_trait(?Send)]
impl acp::Agent for LinnexAcpAgent {
    async fn initialize(
        &self,
        args: acp::InitializeRequest,
    ) -> Result<acp::InitializeResponse, acp::Error> {
        log::info!("initialize: client={:?}", args.client_info);
        // Аутентификация: ключ платформы из общего с компаньоном keychain (ноль сложности)
        // либо terminal-auth — наполняется в фазе 2 мегаплана.
        if let Ok(Some(profile)) = linnex_core::auth_store::load_profile() {
            let mut state = self.state.borrow_mut();
            state.host = Some(profile.host.clone());
            state.api_key = linnex_core::auth_store::load_api_key().ok().flatten();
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
                ),
        )
    }

    async fn authenticate(
        &self,
        args: acp::AuthenticateRequest,
    ) -> Result<acp::AuthenticateResponse, acp::Error> {
        log::info!("authenticate: method={:?}", args.method_id);
        Ok(acp::AuthenticateResponse::default())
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
                    platform_session_id: None,
                },
            );
        }
        log::info!("new_session: {session_id} cwd={:?}", args.cwd);
        Ok(acp::NewSessionResponse::new(session_id))
    }

    async fn prompt(&self, args: acp::PromptRequest) -> Result<acp::PromptResponse, acp::Error> {
        let text = prompt_text(&args.prompt);
        log::info!("prompt session={:?} len={}", args.session_id, text.len());
        // Фаза 1: wire-скелет. Мост в платформу (A2A SSE через linnex-core platform_client)
        // подключается здесь следующим шагом; честный ответ о состоянии — в поток.
        let connected = {
            let state = self.state.borrow();
            state.api_key.is_some()
        };
        let reply = if connected {
            format!("Linnex Agent: сессия связана с платформой. Мост A2A активируется в фазе 1.2. Ваш запрос: {text}")
        } else {
            "Linnex Agent: ключ платформы не найден. Выполните вход (компаньон Linnex Desktop либо authenticate) — тогда я подключусь к платформе.".to_string()
        };
        self.emit_text(&args.session_id, reply).await?;
        Ok(acp::PromptResponse::new(acp::StopReason::EndTurn))
    }

    async fn cancel(&self, args: acp::CancelNotification) -> Result<(), acp::Error> {
        log::info!("cancel session={:?}", args.session_id);
        Ok(())
    }
}
