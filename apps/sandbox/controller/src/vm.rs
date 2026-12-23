use crate::images::{Runtime, SNAPSHOTTER, Store, absent_ok};
use anyhow::{Context, Result, bail, ensure};
use containerd_client::{
    services::v1::{self as rpc, snapshots as snap},
    tonic::Code,
};
use sandbox_protocol::{ARTIFACT, Event, Image, MESSAGE, bytes, send, send_bytes};
use std::{ffi::CString, os::unix::ffi::OsStrExt};
use std::{
    fs,
    path::{Path, PathBuf},
    time::Duration,
};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{UnixStream, unix::pipe},
    time::sleep,
};
use uuid::Uuid;

const KATA: &str = "/opt/kata/bin/containerd-shim-kata";
const FIFOS: &str = "/run/linnex/fifo";

// Kata places the hypervisor in the OCI cgroup, independently of the shim's parent.
pub fn service_cgroup(membership: &str) -> Result<&str> {
    let root = membership
        .trim_end()
        .strip_prefix("0::")
        .and_then(|path| path.strip_suffix("/supervisor"))
        .context("expected delegated supervisor cgroup")?;
    ensure!(
        root.starts_with('/')
            && root.ends_with(".service")
            && root[1..].split('/').all(|s| !matches!(s, "" | "." | ".."))
            && !root.contains([':', '\n']),
        "invalid controller cgroup"
    );
    Ok(root)
}

fn attempt_cgroup(root: &str, id: &str) -> Result<String> {
    ensure!(
        id.strip_prefix("attempt-")
            .is_some_and(|s| s.len() == 32 && s.bytes().all(|b| b.is_ascii_hexdigit())),
        "invalid attempt id"
    );
    Ok(format!("{root}/{id}"))
}

fn spec(runtime: &Runtime, cgroup: &str) -> Result<prost_types::Any> {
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
            "cgroupsPath":cgroup,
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
    root: String,
    path: PathBuf,
}

pub struct Pipes {
    stdin: pipe::Sender,
    stdout: BufReader<pipe::Receiver>,
    pub stderr: Option<pipe::Receiver>,
}

impl Vm {
    pub fn new(store: Store, root: &str) -> Self {
        let id = format!("attempt-{}", Uuid::new_v4().simple());
        let path = PathBuf::from(FIFOS).join(&id);

        Self {
            store,
            id,
            path,
            root: root.to_owned(),
        }
    }
    fn cgroup(&self) -> Result<String> {
        attempt_cgroup(&self.root, &self.id)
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
                    spec: Some(spec(runtime, &self.cgroup()?)?),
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
                ensure!(populated(&cgroup_path(&self.cgroup()?))?, "empty VM cgroup");
                let stage=if build{"build"}else{"program"};
                let frame=pipes.line(64).await?;
                ensure!(frame==format!(r#"{{"ready":"{stage}"}}"#).as_bytes(),"invalid VM readiness");
                Ok(())
            }=>result
        }
    }

    pub async fn cleanup(&mut self) -> Result<()> {
        cleanup(&self.store, &self.id, &self.root).await?;
        self.store.release().await
    }
}

fn cgroup_path(group: &str) -> PathBuf {
    PathBuf::from(format!("/sys/fs/cgroup{group}"))
}

fn populated(group: &Path) -> Result<bool> {
    let events = match fs::read_to_string(group.join("cgroup.events")) {
        Ok(events) => events,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(false),
        Err(e) => return Err(e.into()),
    };
    match events
        .lines()
        .find_map(|line| line.strip_prefix("populated "))
    {
        Some("1") => Ok(true),
        Some("0") => Ok(false),
        _ => bail!("invalid cgroup events"),
    }
}

// DeleteTask can return NotFound after a shim crash while the hypervisor
// and virtiofsd still occupy the private attempt cgroup.
async fn drain_attempt(group: &Path) -> Result<()> {
    if !populated(group)? {
        return Ok(());
    }
    if let Err(e) = fs::write(group.join("cgroup.kill"), "1")
        && populated(group)?
    {
        return Err(e.into());
    }
    tokio::time::timeout(Duration::from_secs(5), async {
        while populated(group)? {
            sleep(Duration::from_millis(25)).await;
        }
        Ok(())
    })
    .await
    .context("VM cgroup still populated after task deletion")?
}

pub async fn cleanup(store: &Store, id: &str, root: &str) -> Result<()> {
    let group = cgroup_path(&attempt_cgroup(root, id)?);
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
    drain_attempt(&group).await?;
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
    #[tokio::test]
    async fn drain_only_a_populated_attempt_and_wait_for_exit() -> Result<()> {
        let dir = std::env::temp_dir().join(Uuid::new_v4().simple().to_string());
        drain_attempt(&dir).await?;
        fs::create_dir(&dir)?;
        let events = dir.join("cgroup.events");
        let kill = dir.join("cgroup.kill");
        fs::write(&events, "populated 0\nfrozen 0\n")?;
        drain_attempt(&dir).await?;
        assert!(!kill.exists());
        fs::write(&events, "populated 1\nfrozen 0\n")?;
        let mut drain = std::pin::pin!(drain_attempt(&dir));
        assert!(
            tokio::time::timeout(Duration::from_millis(1), &mut drain)
                .await
                .is_err()
        );
        assert_eq!(fs::read_to_string(&kill)?, "1");
        fs::write(&events, "populated 0\nfrozen 0\n")?;
        drain.await?;
        fs::remove_dir_all(&dir)?;
        Ok(())
    }

    #[test]
    fn each_attempt_gets_a_private_cgroup() {
        let root = service_cgroup("0::/system.slice/example.service/supervisor\n").unwrap();
        assert_eq!(root, "/system.slice/example.service");
        for membership in [
            "0::/",
            "0::/supervisor",
            "0::/../x.service/supervisor",
            "0::/x.service",
        ] {
            assert!(service_cgroup(membership).is_err());
        }
        let runtime = Runtime {
            parent: String::new(),
            env: vec![],
        };
        for id in ["", "/", "attempt-../", "attempt-"] {
            assert!(attempt_cgroup(root, id).is_err());
        }
        for _ in 0..2 {
            let id = format!("attempt-{}", Uuid::new_v4().simple());
            let payload = spec(&runtime, &attempt_cgroup(root, &id).unwrap()).unwrap();
            let value: serde_json::Value = serde_json::from_slice(&payload.value).unwrap();
            assert_eq!(
                value["linux"]["cgroupsPath"],
                format!("/system.slice/example.service/{id}")
            );
            assert_eq!(value["root"]["readonly"], true);
            assert_eq!(value["process"]["user"]["uid"], 65534);
        }
    }
}
