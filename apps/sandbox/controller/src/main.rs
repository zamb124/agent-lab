mod cache;
mod images;
mod scheduler;
mod vm;
use anyhow::{Result, bail, ensure};
use containerd_client::services::v1 as rpc;
use containerd_client::{
    Client,
    services::v1::{
        ListContainersRequest, ListTasksRequest,
        snapshots::{Kind, ListSnapshotsRequest},
    },
    tonic::Request,
    with_namespace,
};
use std::{env, fs, os::unix::fs::FileTypeExt, time::Duration};
use std::{os::fd::FromRawFd, sync::Arc};
use tokio::time::timeout;

const SOCKET: &str = "/run/linnex/containerd.sock";

fn namespace(scope: &str) -> Result<String> {
    ensure!(sandbox_protocol::hex(scope), "invalid program scope");
    Ok(format!("linnex-{scope}"))
}

async fn idle(client: &Client, scope: &str) -> Result<()> {
    let ns = namespace(scope)?;
    let mut tasks = client.tasks();
    let mut containers = client.containers();
    let mut snapshots = client.snapshots();
    let (tasks, containers, stream) = tokio::try_join!(
        tasks.list(with_namespace!(ListTasksRequest::default(), ns)),
        containers.list(with_namespace!(ListContainersRequest::default(), ns)),
        snapshots.list(with_namespace!(
            ListSnapshotsRequest {
                snapshotter: "overlayfs".into(),
                filters: vec![]
            },
            ns
        )),
    )?;
    let mut stream = stream.into_inner();
    let mut transient = 0;
    while let Some(page) = stream.message().await? {
        transient += page
            .info
            .iter()
            .filter(|s| s.kind() != Kind::Committed)
            .count();
    }
    let tasks = tasks.into_inner().tasks.len();
    let containers = containers.into_inner().containers.len();
    ensure!(
        tasks == 0 && containers == 0 && transient == 0,
        "incomplete cleanup: tasks={tasks}, containers={containers}, transient snapshots={transient}"
    );
    Ok(())
}

async fn scopes(client: &Client) -> Result<Vec<String>> {
    let namespaces = client
        .namespaces()
        .list(rpc::ListNamespacesRequest::default())
        .await?
        .into_inner();
    Ok(namespaces
        .namespaces
        .iter()
        .filter_map(|entry| entry.name.strip_prefix("linnex-"))
        .filter(|scope| sandbox_protocol::hex(scope))
        .map(str::to_owned)
        .collect())
}

async fn reconcile(client: Arc<Client>, root: &str) -> Result<()> {
    for scope in scopes(&client).await? {
        let store = images::Store::new(client.clone(), namespace(&scope)?);
        let leases = client
            .leases()
            .list(store.req(rpc::ListRequest::default())?)
            .await?
            .into_inner()
            .leases;
        for lease in leases {
            if lease.id.starts_with("attempt-") {
                vm::cleanup(&store, &lease.id, root).await?;
            } else if !lease
                .id
                .strip_prefix("install-")
                .is_some_and(|s| s.len() == 32 && s.bytes().all(|c| c.is_ascii_hexdigit()))
            {
                continue;
            }
            client
                .leases()
                .delete(store.req(rpc::DeleteRequest {
                    id: lease.id,
                    sync: true,
                })?)
                .await?;
        }
        idle(&client, &scope).await?;
    }
    Ok(())
}

fn listener() -> Result<tokio::net::UnixListener> {
    ensure!(
        env::var("LISTEN_PID")? == std::process::id().to_string() && env::var("LISTEN_FDS")? == "1",
        "expected one systemd socket"
    );
    // SAFETY: systemd passed exclusive ownership of the sole listening socket on descriptor 3.
    let stream = unsafe { std::os::unix::net::UnixListener::from_raw_fd(3) };
    ensure!(
        stream.local_addr()?.as_pathname()
            == Some(std::path::Path::new("/run/linnex/operator/worker.sock")),
        "invalid controller socket"
    );
    stream.set_nonblocking(true)?;
    Ok(tokio::net::UnixListener::from_std(stream)?)
}

async fn run() -> Result<()> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    ensure!(
        fs::metadata("/dev/kvm")?.file_type().is_char_device(),
        "KVM required"
    );
    ensure!(
        fs::symlink_metadata(SOCKET)?.file_type().is_socket(),
        "containerd socket required"
    );
    let client = Arc::new(timeout(Duration::from_secs(10), Client::from_path(SOCKET)).await??);
    match args.as_slice() {
        [op] if op == "serve" => {
            let socket = listener()?;
            let root = vm::service_cgroup(&fs::read_to_string("/proc/self/cgroup")?)?.to_owned();
            timeout(Duration::from_secs(120), reconcile(client.clone(), &root)).await??;
            scheduler::serve(client, socket, root).await
        }
        [op] if op == "check" => {
            let info = client.version().version(()).await?.into_inner();
            ensure!(
                !info.version.is_empty() && !info.revision.is_empty(),
                "missing containerd build identity"
            );
            println!(
                "{}",
                serde_json::json!({"version":info.version,"revision":info.revision})
            );
            Ok(())
        }
        [op, scope] if op == "idle" => idle(&client, scope).await,
        _ => bail!("usage: sandbox-controller serve | check | idle SCOPE"),
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    run().await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn restricts_inventory_to_one_company() {
        let scope = "a".repeat(64);
        assert_eq!(namespace(&scope).unwrap(), format!("linnex-{scope}"));
        for value in [
            "",
            "default",
            "*",
            &scope[1..],
            &"A".repeat(64),
            &format!("{scope}/.."),
        ] {
            assert!(namespace(value).is_err());
        }
    }
}
