//! Linnex AI Router. The control plane owns identity, route policy and charging.
mod admission;
mod fingerprint;
mod gateway;
mod metrics;
mod providers;
mod sse;
mod transport;
mod usage;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let config = gateway::Config::from_env()?;
    let server = gateway::router(&config)?;
    let listener = tokio::net::TcpListener::bind(config.listen).await?;
    eprintln!("Linnex AI Router listening on {}", listener.local_addr()?);
    axum::serve(listener, server)
        .with_graceful_shutdown(shutdown())
        .await?;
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
