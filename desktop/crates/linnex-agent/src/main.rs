//! linnex-agent — headless ACP-агент платформы.
//!
//! IDE запускает бинарь подпроцессом в папке проекта и говорит JSON-RPC по stdio.
//! Логи — только в stderr: stdout — канал протокола, любой шум в нём ломает парсинг.

use agent_client_protocol::{self as acp, Client as _};
use tokio_util::compat::{TokioAsyncReadCompatExt as _, TokioAsyncWriteCompatExt as _};

mod agent_impl_entry {
    pub use linnex_agent::agent::LinnexAcpAgent;
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> acp::Result<()> {
    // Логи в stderr, stdout зарезервирован под JSON-RPC.
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .target(env_logger::Target::Stderr)
        .init();

    let outgoing = tokio::io::stdout().compat_write();
    let incoming = tokio::io::stdin().compat();

    let local_set = tokio::task::LocalSet::new();
    local_set
        .run_until(async move {
            use agent_impl_entry::LinnexAcpAgent;
            let conn_slot: linnex_agent::agent::ConnSlot =
                std::rc::Rc::new(std::cell::RefCell::new(None));
            let (agent, tx) =
                LinnexAcpAgent::with_conn_slot(linnex_agent::new_shared_state(), std::rc::Rc::clone(&conn_slot));
            let (conn, handle_io) =
                acp::AgentSideConnection::new(agent, outgoing, incoming, |fut| {
                    tokio::task::spawn_local(fut);
                });
            let conn = std::rc::Rc::new(conn);
            *conn_slot.borrow_mut() = Some(std::rc::Rc::clone(&conn));
            tokio::task::spawn_local(async move {
                let mut rx = tx;
                while let Some((notification, ack)) = rx.recv().await {
                    if let Err(err) = conn.session_notification(notification).await {
                        log::error!("session notification failed: {err}");
                        break;
                    }
                    let _ = ack.send(());
                }
            });
            handle_io.await
        })
        .await
}
