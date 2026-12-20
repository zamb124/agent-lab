use crate::images::{Runtime, SNAPSHOTTER, Store, absent_ok};
use anyhow::{Context, Result, bail, ensure};
use containerd_client::{
    services::v1::{self as rpc, snapshots as snap},
    tonic::Code,
};
use sandbox_protocol::{ARTIFACT, Event, Image, MESSAGE, bytes, send, send_bytes};
use std::{ffi::CString, os::unix::ffi::OsStrExt};
use std::{fs, path::PathBuf, time::Duration};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{UnixStream, unix::pipe},
    time::sleep,
};
use uuid::Uuid;

const KATA: &str = "/opt/kata/bin/containerd-shim-kata";
const FIFOS: &str = "/run/linnex/fifo";

fn spec(runtime: &Runtime, image: &Image, id: &str) -> Result<prost_types::Any> {
    image.validate()?;
    ensure!(
        id.strip_prefix("attempt-")
            .is_some_and(|s| s.len() == 32 && s.bytes().all(|b| b.is_ascii_hexdigit())),
        "invalid attempt id"
    );
    let value = serde_json::json!({
        "ociVersion":"1.1.0","root":{"path":"rootfs","readonly":true},
        "process":{
            "terminal":false,"user":{"uid":65534,"gid":65534},
            "args":["/src/.linnex-shim","--task"],"cwd":"/src","env":runtime.env,
            "noNewPrivileges":true,
            "capabilities":{"bounding":[],"effective":[],"inheritable":[],"permitted":[],"ambient":[]},
            "rlimits":[{"type":"RLIMIT_NOFILE","soft":1024,"hard":1024},{"type":"RLIMIT_CORE","soft":0,"hard":0}]
        },
        "mounts":[
            {"destination":"/proc","type":"proc","source":"proc","options":["nosuid","noexec","nodev"]},
            {"destination":"/dev","type":"tmpfs","source":"tmpfs","options":["nosuid","strictatime","mode=755","size=65536k"]},
            {"destination":"/dev/shm","type":"tmpfs","source":"shm","options":["nosuid","noexec","nodev","mode=1777","size=65536k"]},
            {"destination":"/sys","type":"sysfs","source":"sysfs","options":["nosuid","noexec","nodev","ro"]},
            {"destination":"/tmp","type":"tmpfs","source":"tmpfs","options":["nosuid","nodev","mode=1777","size=256m"]}
        ],
        "linux":{
            "cgroupsPath":format!("/{}/{id}",image.namespace()),
            "resources":{"cpu":{"period":100000,"quota":100000},"memory":{"limit":536870912},"pids":{"limit":256}},
            "namespaces":[{"type":"pid"},{"type":"ipc"},{"type":"uts"},{"type":"mount"},{"type":"network"}],
            "maskedPaths":["/proc/kcore","/proc/keys","/proc/timer_list","/sys/firmware"],
            "readonlyPaths":["/proc/sys","/proc/sysrq-trigger","/proc/irq","/proc/bus"]
        }
    });
    Ok(prost_types::Any {
        type_url: "types.containerd.io/opencontainers/runtime-spec/1/Spec".into(),
        value: serde_json::to_vec(&value)?,
    })
}

pub struct Vm {
    pub store: Store,
    pub id: String,
    path: PathBuf,
}

pub struct Pipes {
    stdin: pipe::Sender,
    stdout: BufReader<pipe::Receiver>,
    pub stderr: Option<pipe::Receiver>,
}

impl Vm {
    pub fn new(store: Store) -> Self {
        let id = format!("attempt-{}", Uuid::new_v4().simple());
        let path = PathBuf::from(FIFOS).join(&id);
        Self { store, id, path }
    }
    pub async fn create(&mut self, image: &Image, runtime: &Runtime) -> Result<Pipes> {
        self.store.hold(self.id.clone()).await?;
        fs::create_dir_all(FIFOS)?;
        fs::create_dir(&self.path)?;
        let fifo = |name: &str| -> Result<String> {
            let path = self.path.join(name);
            let name = CString::new(path.as_os_str().as_bytes())?;
            // SAFETY: name is a live, NUL-terminated path within the private attempt directory.
            if unsafe { libc::mkfifo(name.as_ptr(), 0o600) } != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            Ok(path.to_str().context("invalid FIFO path")?.into())
        };
        let (stdin, stdout, stderr) = (fifo("stdin")?, fifo("stdout")?, fifo("stderr")?);
        let options = pipe::OpenOptions::new();
        #[cfg(target_os = "linux")]
        let options = {
            let mut options = options;
            options.read_write(true);
            options
        };
        let pipes = Pipes {
            stdin: options.open_sender(&stdin)?,
            stdout: BufReader::new(options.open_receiver(&stdout)?),
            stderr: Some(options.open_receiver(&stderr)?),
        };
        let store = &self.store;
        let rootfs = store
            .client
            .snapshots()
            .prepare(store.req(snap::PrepareSnapshotRequest {
                snapshotter: SNAPSHOTTER.into(),
                key: self.id.clone(),
                parent: runtime.parent.clone(),
                ..Default::default()
            })?)
            .await?
            .into_inner()
            .mounts;
        store
            .client
            .containers()
            .create(store.req(rpc::CreateContainerRequest {
                container: Some(rpc::Container {
                    id: self.id.clone(),
                    image: image.reference(),
                    snapshotter: SNAPSHOTTER.into(),
                    snapshot_key: self.id.clone(),
                    runtime: Some(rpc::container::Runtime {
                        name: KATA.into(),
                        options: None,
                    }),
                    spec: Some(spec(runtime, image, &self.id)?),
                    ..Default::default()
                }),
            })?)
            .await?;
        store
            .client
            .tasks()
            .create(store.req(rpc::CreateTaskRequest {
                container_id: self.id.clone(),
                rootfs,
                stdin,
                stdout,
                stderr,
                ..Default::default()
            })?)
            .await?;
        Ok(pipes)
    }

    pub async fn start(&self, pipes: &mut Pipes, build: bool) -> Result<()> {
        let wait = self.store.req(rpc::WaitRequest {
            container_id: self.id.clone(),
            ..Default::default()
        })?;
        let mut observer = self.store.client.tasks();
        let mut tasks = self.store.client.tasks();
        let start = self.store.req(rpc::StartRequest {
            container_id: self.id.clone(),
            ..Default::default()
        })?;
        tokio::select! {
            biased;
            status=observer.wait(wait)=>bail!("guest exited before readiness: {}",status?.into_inner().exit_status),
            result=async{
                tasks.start(start).await?;
                let stage=if build{"build"}else{"program"};
                let frame=pipes.line(64).await?;
                ensure!(frame==format!(r#"{{"ready":"{stage}"}}"#).as_bytes(),"invalid VM readiness");
                Ok(())
            }=>result
        }
    }

    pub async fn cleanup(&mut self) -> Result<()> {
        cleanup(&self.store, &self.id).await?;
        self.store.release().await
    }
}

pub async fn cleanup(store: &Store, id: &str) -> Result<()> {
    let token = id.strip_prefix("attempt-").context("unknown VM owner")?;
    ensure!(
        token.len() == 32 && token.bytes().all(|c| c.is_ascii_hexdigit()),
        "invalid attempt"
    );
    let mut tasks = store.client.tasks();
    let kill = tasks
        .kill(store.req(rpc::KillRequest {
            container_id: id.into(),
            signal: 9,
            all: true,
            ..Default::default()
        })?)
        .await;
    if let Err(e) = kill
        && !matches!(e.code(), Code::NotFound | Code::FailedPrecondition)
    {
        return Err(e.into());
    }
    loop {
        match tasks
            .delete(store.req(rpc::DeleteTaskRequest {
                container_id: id.into(),
            })?)
            .await
        {
            Ok(_) => break,
            Err(e) if e.code() == Code::NotFound => break,
            Err(e) if e.code() == Code::FailedPrecondition => {
                sleep(Duration::from_millis(25)).await
            }
            Err(e) => return Err(e.into()),
        }
    }
    absent_ok(
        store
            .client
            .containers()
            .delete(store.req(rpc::DeleteContainerRequest { id: id.into() })?)
            .await,
    )?;
    store.remove_snapshot(id).await?;
    let path = PathBuf::from(FIFOS).join(id);
    if path.try_exists()? {
        fs::remove_dir_all(path)?;
    }
    Ok(())
}

impl Pipes {
    async fn line(&mut self, limit: usize) -> Result<Vec<u8>> {
        let mut data = Vec::new();
        (&mut self.stdout)
            .take(limit as u64 + 1)
            .read_until(b'\n', &mut data)
            .await?;
        ensure!(
            data.pop() == Some(b'\n') && !data.contains(&b'\r'),
            "invalid task frame"
        );
        Ok(data)
    }

    async fn input(&mut self, id: &str, seq: u32, kind: &str, data: &[u8]) -> Result<()> {
        ensure!(
            !data.is_empty()
                && data.len() <= MESSAGE
                && !data.contains(&b'\n')
                && !data.contains(&b'\r'),
            "invalid invocation"
        );
        self.stdin
            .write_all(format!("{id}:{seq}:{kind} ").as_bytes())
            .await?;
        self.stdin.write_all(data).await?;
        self.stdin.write_all(b"\n").await?;
        Ok(())
    }

    pub async fn execute(&mut self, peer: &mut UnixStream, hot: bool, build: bool) -> Result<()> {
        send(peer, &Event::Ready { hot }).await?;
        let invocation = bytes(peer, MESSAGE).await?;
        ensure!(!build || invocation == b"{}", "build takes no input");
        let id = Uuid::new_v4().simple().to_string();
        self.input(&id, 0, "invoke", &invocation).await?;
        let max = if build { ARTIFACT } else { MESSAGE };
        for seq in 1..=129u32 {
            let frame = tokio::select! {
                result=self.line(max+128)=>result?,
                _=peer.read_u8()=>bail!("attempt channel closed or unsolicited input")
            };
            let pos = frame
                .iter()
                .position(|c| *c == b' ')
                .context("missing message body")?;
            let data = &frame[pos + 1..];
            ensure!(
                !data.is_empty() && data.len() <= max,
                "invalid response size"
            );
            let prefix = format!("{id}:{seq}:");
            let kind = std::str::from_utf8(&frame[..pos])?
                .strip_prefix(&prefix)
                .context("mismatched attempt")?;
            match kind {
                "result" => {
                    send(peer, &Event::Result).await?;
                    send_bytes(peer, data).await?;
                    return Ok(());
                }
                "error" => {
                    ensure!(data.len() <= 24578, "invalid error");
                    let message: String = serde_json::from_slice(data)?;
                    bail!("{message}")
                }
                "call" if !build && seq <= 128 => {
                    send(peer, &Event::Call).await?;
                    send_bytes(peer, data).await?;
                    let reply = bytes(peer, MESSAGE).await?;
                    self.input(&id, seq, "reply", &reply).await?;
                }
                _ => bail!("unexpected guest message"),
            }
        }
        bail!("capability limit exceeded")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn each_attempt_gets_a_private_cgroup() {
        let image = Image {
            scope: "a".repeat(64),
            digest: sandbox_protocol::hash(b"program"),
        };
        let runtime = Runtime {
            parent: String::new(),
            env: vec![],
        };
        for id in ["", "/", "attempt-../", "attempt-"] {
            assert!(spec(&runtime, &image, id).is_err());
        }
        for _ in 0..2 {
            let id = format!("attempt-{}", Uuid::new_v4().simple());
            let payload = spec(&runtime, &image, &id).unwrap();
            let value: serde_json::Value = serde_json::from_slice(&payload.value).unwrap();
            assert_eq!(
                value["linux"]["cgroupsPath"],
                format!("/linnex-{}/{id}", image.scope)
            );
            assert_eq!(value["root"]["readonly"], true);
            assert_eq!(value["process"]["user"]["uid"], 65534);
        }
    }
}
