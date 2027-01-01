//! Linnex AI Router. Admission, transport and receipt recovery share one operation identity.
mod admission;
mod gateway;
mod metrics;
mod providers;
mod sse;
mod transport;
mod usage;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let config = gateway::Config::from_env()?;
    let drain = gateway::Drain::default();
    let server = gateway::router(&config, &drain)?;
    let listener = tokio::net::TcpListener::bind(config.listen).await?;
    eprintln!("Linnex AI Router listening on {}", listener.local_addr()?);
    let stop_accepting = tokio_util::sync::CancellationToken::new();
    let mut serving = std::pin::pin!(
        axum::serve(listener, server)
            .with_graceful_shutdown(stop_accepting.clone().cancelled_owned())
            .into_future()
    );
    let result = tokio::select! {
        result = &mut serving => Some(result),
        _ = shutdown() => None,
    };
    // Keep probes and metrics available while streams and detached acknowledgements finish.
    // Leave room inside the pod grace period for the final connection shutdown.
    tokio::time::timeout(std::time::Duration::from_secs(315), async {
        let (_, result) = tokio::join!(
            async {
                drain.finish().await;
                stop_accepting.cancel();
            },
            async {
                match result {
                    Some(result) => result,
                    None => serving.await,
                }
            },
        );
        result
    })
    .await??;
    Ok(())
}

async fn shutdown() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        if let Ok(mut term) = signal(SignalKind::terminate()) {
            tokio::select! {
                _ = term.recv() => (),
                _ = tokio::signal::ctrl_c() => (),
            }
            return;
        }
    }
    let _ = tokio::signal::ctrl_c().await;
}
