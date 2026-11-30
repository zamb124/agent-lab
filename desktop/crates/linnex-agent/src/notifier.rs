//! Упорядоченная доставка `session/update`.
//!
//! Поток ответа платформы приходит в синхронный колбэк, а карточки инструментов, план и смена
//! режима — из асинхронного кода. Все они идут одной очередью, иначе IDE увидела бы их
//! вперемешку; ответ на запрос IDE и встречные запросы агента уходят только после неё.

use agent_client_protocol as acp;
use tokio::sync::{mpsc, oneshot};

pub enum Outgoing {
    Update(Box<acp::SessionNotification>),
    /// Квитанция: всё, что встало в очередь раньше, уже передано IDE.
    Barrier(oneshot::Sender<()>),
}

pub type OutgoingRx = mpsc::UnboundedReceiver<Outgoing>;

#[derive(Clone)]
pub struct Notifier {
    tx: mpsc::UnboundedSender<Outgoing>,
}

impl Notifier {
    pub fn channel() -> (Self, OutgoingRx) {
        let (tx, rx) = mpsc::unbounded_channel();
        (Self { tx }, rx)
    }

    pub fn queue(
        &self,
        session_id: &acp::SessionId,
        update: acp::SessionUpdate,
    ) -> Result<(), acp::Error> {
        self.tx
            .send(Outgoing::Update(Box::new(acp::SessionNotification::new(
                session_id.clone(),
                update,
            ))))
            .map_err(|_| connection_closed())
    }

    /// Ждёт, пока IDE получит всё, что уже стоит в очереди.
    pub async fn flush(&self) -> Result<(), acp::Error> {
        let (done, delivered) = oneshot::channel();
        self.tx
            .send(Outgoing::Barrier(done))
            .map_err(|_| connection_closed())?;
        delivered.await.map_err(|_| connection_closed())
    }

    pub async fn send(
        &self,
        session_id: &acp::SessionId,
        update: acp::SessionUpdate,
    ) -> Result<(), acp::Error> {
        self.queue(session_id, update)?;
        self.flush().await
    }
}

fn connection_closed() -> acp::Error {
    acp::Error::internal_error()
        .data(serde_json::json!({ "reason": "IDE connection is closed: session/update is not delivered" }))
}

/// Перекладывает очередь в соединение с IDE. Обрыв соединения останавливает доставку:
/// дальнейшие `queue` и `flush` получают ошибку, а не теряют обновления молча.
pub async fn deliver(client: &impl acp::Client, mut outgoing: OutgoingRx) {
    while let Some(message) = outgoing.recv().await {
        match message {
            Outgoing::Update(notification) => {
                if let Err(err) = client.session_notification(*notification).await {
                    tracing::error!(%err, "session/update delivery failed, IDE connection is gone");
                    return;
                }
            }
            Outgoing::Barrier(done) => {
                if done.send(()).is_err() {
                    tracing::debug!("session/update barrier waiter is gone");
                }
            }
        }
    }
}
