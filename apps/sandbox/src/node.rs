use crate::store::Store;
use anyhow::{Context, Result, bail, ensure};
use sandbox_protocol::{
    ARTIFACT, BLOB_CHUNK, Command, Event, Image, MESSAGE, Manifest, Operation, Request, bytes,
    hash, receive, send, send_bytes,
};
use std::{
    collections::HashSet,
    path::PathBuf,
    sync::{Arc, Mutex},
    time::Duration,
};
use tokio::{
    fs,
    io::{self, AsyncReadExt},
    net::UnixStream,
    time::timeout,
};

#[derive(Clone)]
pub struct Worker {
    pub socket: PathBuf,
    pub store: Store,
    pub seconds: u16,
}
/// Bound speculative work independently of live reservations. The node owns VM slots.
#[derive(Default)]
pub(crate) struct Warmups(Arc<Mutex<HashSet<Image>>>);

struct Refill {
    pending: Arc<Mutex<HashSet<Image>>>,
    image: Image,
}

impl Drop for Refill {
    fn drop(&mut self) {
        self.pending
            .lock()
            .expect("warmup registry")
            .remove(&self.image);
    }
}

impl Warmups {
    const LIMIT: usize = 256;

    fn claim(&self, image: Image) -> Option<Refill> {
        let mut pending = self.0.lock().expect("warmup registry");
        if pending.len() >= Self::LIMIT || !pending.insert(image.clone()) {
            return None;
        }
        Some(Refill {
            pending: self.0.clone(),
            image,
        })
    }

    pub(crate) fn request(&self, worker: Worker, digest: &str) -> Result<()> {
        let Some(refill) = self.claim(worker.store.image(digest)?) else {
            return Ok(());
        };
        tokio::spawn(async move {
            match timeout(
                Duration::from_secs(worker.seconds.into()),
                worker.warm(&refill.image.digest),
            )
            .await
            {
                Ok(Ok(())) => (),
                Ok(Err(e)) => eprintln!("sandbox warmup failed: {e:#}"),
                Err(_) => eprintln!("sandbox warmup timed out"),
            }
        });
        Ok(())
    }
}

pub struct Attempt {
    stream: UnixStream,
    pub hot: bool,
    build: bool,
}
async fn event(stream: &mut UnixStream) -> Result<Event> {
    match receive(stream).await? {
        Event::Error(message) => bail!("{message}"),
        Event::Rejected(message) => bail!("worker busy: {message}"),
        e => Ok(e),
    }
}
pub async fn check(socket: &std::path::Path) -> Result<()> {
    timeout(Duration::from_secs(3), async {
        let mut stream = UnixStream::connect(socket).await?;
        send(&mut stream, &Command::Check).await?;
        ensure!(
            matches!(event(&mut stream).await?, Event::Healthy),
            "invalid controller health response"
        );
        Ok(())
    })
    .await?
}

impl Worker {
    async fn open(&self, digest: &str, operation: Operation) -> Result<UnixStream> {
        let image = self.store.image(digest)?;
        let mut stream = UnixStream::connect(&self.socket)
            .await
            .context("controller unavailable")?;
        send(
            &mut stream,
            &Command::Job(Request {
                image,
                operation,
                seconds: self.seconds,
            }),
        )
        .await?;
        Ok(stream)
    }

    // A rejected first frame guarantees that the controller never assigned a VM.
    // Never replay a disconnect, a failed guest or an already accepted operation.
    async fn admission(&self, digest: &str, operation: Operation) -> Result<(UnixStream, Event)> {
        let budget = Duration::from_secs(self.seconds.into());
        timeout(budget, async {
            let mut delay_ms = 50;
            loop {
                let mut stream = self.open(digest, operation).await?;
                match receive(&mut stream).await? {
                    Event::Rejected(_) => drop(stream),
                    Event::Error(message) => bail!("{message}"),
                    reply => return Ok((stream, reply)),
                }
                // Spread retries from simultaneous tenants. No connection, VM or
                // billing interval is held while waiting for the node.
                let jitter = uuid::Uuid::new_v4().as_u64_pair().1 % delay_ms;
                tokio::time::sleep(Duration::from_millis(delay_ms + jitter)).await;
                delay_ms = (delay_ms * 2).min(1000);
            }
        })
        .await?
    }
    pub async fn install(&self, digest: &str) -> Result<()> {
        ensure!(
            self.install_if_available(digest).await?,
            "missing published image"
        );
        Ok(())
    }

    // Only a missing local pin after an explicit controller miss is recoverable.
    // A failed transfer or invalid manifest must still fail the request.
    pub async fn install_if_available(&self, digest: &str) -> Result<bool> {
        let (mut stream, reply) = self.admission(digest, Operation::Install).await?;
        match reply {
            Event::Installed => return Ok(true),
            Event::Missing => (),
            _ => bail!("expected installation request"),
        }
        let path = self.store.pin(digest)?;
        let meta = match fs::symlink_metadata(&path).await {
            Ok(meta) => meta,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(false),
            Err(error) => return Err(error.into()),
        };
        ensure!(meta.is_file() && meta.len() <= 4 << 20, "invalid manifest");
        let raw = fs::read(&path).await?;
        ensure!(hash(&raw) == digest, "invalid pin");
        let manifest: Manifest = serde_json::from_slice(&raw)?;
        manifest.validate()?;
        send_bytes(&mut stream, &raw).await?;
        let mut next = 0;
        loop {
            match event(&mut stream).await? {
                Event::Installed => return Ok(true),
                Event::Blob(i) if i >= next => {
                    let d = manifest
                        .blobs()
                        .nth(i as usize)
                        .context("invalid blob index")?;
                    let source = self.store.blob(&d.digest)?;
                    let meta = fs::symlink_metadata(&source).await?;
                    ensure!(meta.is_file() && meta.len() == d.size, "invalid blob");
                    let file = fs::File::open(source).await?;
                    let mut reader = io::BufReader::with_capacity(BLOB_CHUNK, file.take(d.size));
                    ensure!(
                        io::copy_buf(&mut reader, &mut stream).await? == d.size,
                        "incomplete upload"
                    );
                    next = i + 1;
                }
                _ => bail!("invalid installation response"),
            }
        }
    }
    pub async fn warm(&self, id: &str) -> Result<()> {
        ensure!(self.try_warm(id).await?, "standby unavailable");
        Ok(())
    }
    // Only a capacity rejection can be retried. Disconnects and guest failures
    // must reach the caller even if the controller may have started a guest.
    pub(crate) async fn try_warm(&self, id: &str) -> Result<bool> {
        let mut stream = self.open(id, Operation::Warm).await?;
        match receive(&mut stream).await? {
            Event::Installed => Ok(true),
            Event::Rejected(_) => Ok(false),
            Event::Error(message) => bail!("{message}"),
            _ => bail!("invalid standby response"),
        }
    }
    pub async fn reserve(&self, digest: &str, build: bool) -> Result<Attempt> {
        let op = if build {
            Operation::Build
        } else {
            Operation::Run
        };
        let (mut stream, mut reply) = self.admission(digest, op).await?;
        if matches!(reply, Event::Missing) {
            drop(stream);
            self.install(digest).await?;
            (stream, reply) = self.admission(digest, op).await?;
        }
        let Event::Ready { hot } = reply else {
            bail!("program unavailable after installation")
        };
        Ok(Attempt { stream, hot, build })
    }
}
pub trait Channel: Send {
    fn invoke(&mut self, body: Vec<u8>) -> impl Future<Output = Result<Vec<u8>>> + Send;
}

impl Attempt {
    pub async fn execute(mut self, input: &[u8], mut channel: impl Channel) -> Result<Vec<u8>> {
        ensure!(input.len() <= MESSAGE, "oversized assignment");
        send_bytes(&mut self.stream, input).await?;
        for _ in 0..=128 {
            match event(&mut self.stream).await? {
                Event::Result => {
                    return bytes(
                        &mut self.stream,
                        if self.build { ARTIFACT } else { MESSAGE },
                    )
                    .await;
                }
                Event::Call if !self.build => {
                    let reply = channel
                        .invoke(bytes(&mut self.stream, MESSAGE).await?)
                        .await?;
                    ensure!(reply.len() <= MESSAGE, "oversized reply");
                    send_bytes(&mut self.stream, &reply).await?;
                }
                _ => bail!("invalid execution response"),
            }
        }
        bail!("too many calls")
    }
}

impl Channel for () {
    async fn invoke(&mut self, _: Vec<u8>) -> Result<Vec<u8>> {
        bail!("unexpected capability")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::sync::oneshot;
    #[test]
    fn a_burst_shares_pending_warmup_only_within_its_company() {
        let pool = Warmups::default();
        let image = |company: &str| Image {
            scope: company.into(),
            digest: hash(b"same"),
        };
        let requests: Vec<_> = (0..4096).filter_map(|_| pool.claim(image("a"))).collect();
        assert_eq!(requests.len(), 1);
        let other = pool.claim(image("b")).unwrap();
        drop(requests);
        assert!(pool.claim(image("a")).is_some());
        assert!(pool.claim(image("b")).is_none());
        drop(other);
        let requests: Vec<_> = (0..4096)
            .filter_map(|n| pool.claim(image(&n.to_string())))
            .collect();
        assert_eq!(requests.len(), Warmups::LIMIT);
        drop(requests);
        assert!(pool.0.lock().unwrap().is_empty());
    }

    #[tokio::test]
    async fn installation_streams_exact_blobs_across_chunk_boundaries() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let (store, base) = crate::store::fixture(dir.path())?;
        let files = crate::store::Files::from([("main".into(), vec![42; BLOB_CHUNK * 2 + 1])]);
        let (id, _) = store.compose(&base, files, &Default::default())?;
        let worker = Worker {
            socket: dir.path().join("controller"),
            store,
            seconds: 5,
        };
        let listener = tokio::net::UnixListener::bind(&worker.socket)?;
        let receive_image = async {
            let (mut peer, _) = listener.accept().await?;
            let request: Request = receive(&mut peer).await?;
            assert!(matches!(request.operation, Operation::Install));
            assert_eq!(request.image.digest, id);
            send(&mut peer, &Event::Missing).await?;
            let raw = bytes(&mut peer, MESSAGE).await?;
            assert_eq!(hash(&raw), id);
            let manifest: Manifest = serde_json::from_slice(&raw)?;
            manifest.validate()?;
            for (index, blob) in manifest.blobs().enumerate() {
                send(&mut peer, &Event::Blob(index.try_into()?)).await?;
                let mut data = vec![0; blob.size.try_into()?];
                peer.read_exact(&mut data).await?;
                assert_eq!(hash(&data), blob.digest);
            }
            send(&mut peer, &Event::Installed).await
        };
        timeout(Duration::from_secs(5), async {
            tokio::try_join!(worker.install(&id), receive_image)
        })
        .await??;

        let missing = async || -> Result<()> {
            let (mut peer, _) = listener.accept().await?;
            let _: Request = receive(&mut peer).await?;
            send(&mut peer, &Event::Missing).await
        };
        let pin = worker.store.pin(&id)?;
        fs::remove_file(&pin).await?;
        let (available, ()) = tokio::try_join!(worker.install_if_available(&id), missing())?;
        assert!(!available);
        fs::write(pin, b"corrupt").await?;
        let error = tokio::try_join!(worker.install_if_available(&id), missing()).unwrap_err();
        assert_eq!(error.to_string(), "invalid pin");
        Ok(())
    }

    fn standby_node() -> Result<(tempfile::TempDir, Worker, tokio::net::UnixListener)> {
        let dir = tempfile::tempdir()?;
        let worker = Worker {
            socket: dir.path().join("controller"),
            store: Store::new(dir.path(), "company", 1 << 20)?,
            seconds: 5,
        };
        let listener = tokio::net::UnixListener::bind(&worker.socket)?;
        Ok((dir, worker, listener))
    }

    #[tokio::test]
    async fn admission_retries_only_before_assignment() -> Result<()> {
        let (_dir, worker, listener) = standby_node()?;
        let digest = hash(b"published");
        for build in [false, true] {
            let serve = async {
                for reply in [Event::Rejected("busy".into()), Event::Ready { hot: false }] {
                    let (mut peer, _) = listener.accept().await?;
                    let request: Request = receive(&mut peer).await?;
                    assert_eq!(request.image, worker.store.image(&digest)?);
                    assert_eq!(request.operation == Operation::Build, build);
                    send(&mut peer, &reply).await?;
                    if matches!(reply, Event::Ready { .. }) {
                        assert_eq!(bytes(&mut peer, MESSAGE).await?, b"{}");
                        send(&mut peer, &Event::Rejected("after assignment".into())).await?;
                    }
                }
                Ok::<_, anyhow::Error>(())
            };
            let run = async {
                let attempt = worker.reserve(&digest, build).await?;
                let failure = attempt.execute(b"{}", ()).await.unwrap_err();
                assert!(failure.to_string().contains("after assignment"));
                Ok::<_, anyhow::Error>(())
            };
            tokio::try_join!(serve, run)?;
        }
        Ok(())
    }

    #[tokio::test]
    async fn install_rejections_share_one_deadline() -> Result<()> {
        let (_dir, mut worker, listener) = standby_node()?;
        worker.seconds = 1;
        let digest = hash(b"published");
        let mut attempts = 0;
        let reject = async {
            while attempts < 10 {
                let (mut peer, _) = listener.accept().await?;
                let request: Request = receive(&mut peer).await?;
                assert!(request.operation == Operation::Install);
                attempts += 1;
                send(&mut peer, &Event::Rejected("busy".into())).await?;
            }
            bail!("admission deadline renewed on rejection")
        };
        let result = timeout(Duration::from_secs(3), async {
            tokio::select! {
                outcome = reject => outcome,
                outcome = worker.install_if_available(&digest) => outcome,
            }
        })
        .await?;
        assert!(result.unwrap_err().is::<tokio::time::error::Elapsed>());
        assert!(attempts >= 2);
        Ok(())
    }

    #[tokio::test]
    async fn admission_never_replays_unknown_outcomes() -> Result<()> {
        let (_dir, worker, listener) = standby_node()?;
        let digest = hash(b"published");
        for reply in [None, Some(Event::Error("failed".into()))] {
            let serve = async {
                let (mut peer, _) = listener.accept().await?;
                let _: Request = receive(&mut peer).await?;
                if let Some(event) = reply {
                    send(&mut peer, &event).await?;
                }
                Ok::<_, anyhow::Error>(())
            };
            let (result, served) = tokio::join!(worker.reserve(&digest, false), serve);
            served?;
            assert!(result.is_err());
            assert!(
                timeout(Duration::from_millis(20), listener.accept())
                    .await
                    .is_err()
            );
        }
        Ok(())
    }

    #[tokio::test]
    async fn standby_only_retries_rejected_admission() -> Result<()> {
        let (_dir, worker, listener) = standby_node()?;
        let digest = hash(b"published");
        let attempt = async |response| -> Result<bool> {
            let controller = async {
                let (mut peer, _) = listener.accept().await?;
                let request: Request = receive(&mut peer).await?;
                assert!(matches!(request.operation, Operation::Warm));
                assert_eq!(request.image, worker.store.image(&digest)?);
                send(&mut peer, &response).await
            };
            let (admitted, ()) = tokio::try_join!(worker.try_warm(&digest), controller)?;
            Ok(admitted)
        };
        assert!(!attempt(Event::Rejected("busy".into())).await?);
        assert!(attempt(Event::Installed).await?);
        assert!(attempt(Event::Missing).await.is_err());
        let failure = attempt(Event::Error("boot failed".into()))
            .await
            .unwrap_err();
        assert_eq!(failure.to_string(), "boot failed");
        Ok(())
    }

    #[tokio::test]
    async fn concurrent_refills_share_one_request_and_release_on_disconnect() -> Result<()> {
        let (_dir, worker, listener) = standby_node()?;
        let pool = Warmups::default();
        let digest = hash(b"published");
        for disconnect in [true, false] {
            for _ in 0..1024 {
                pool.request(worker.clone(), &digest)?;
            }
            let (mut peer, _) = timeout(Duration::from_secs(2), listener.accept()).await??;
            let request: Request = receive(&mut peer).await?;
            assert!(matches!(request.operation, Operation::Warm));
            assert_eq!(request.image, worker.store.image(&digest)?);
            assert!(
                timeout(Duration::from_millis(25), listener.accept())
                    .await
                    .is_err()
            );
            if !disconnect {
                send(&mut peer, &Event::Installed).await?;
            }
            drop(peer);
            timeout(Duration::from_secs(2), async {
                while !pool.0.lock().unwrap().is_empty() {
                    tokio::task::yield_now().await;
                }
            })
            .await?;
        }
        Ok(())
    }

    #[tokio::test]
    async fn readiness_requires_controller_acknowledgement() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let path = dir.path().join("worker.sock");
        let listener = tokio::net::UnixListener::bind(&path)?;
        for response in [None, Some(Event::Installed), Some(Event::Healthy)] {
            let healthy = matches!(response, Some(Event::Healthy));
            let reply = async {
                let (mut peer, _) = listener.accept().await?;
                ensure!(matches!(
                    receive::<Command>(&mut peer).await?,
                    Command::Check
                ));
                if let Some(event) = response {
                    send(&mut peer, &event).await?;
                }
                Ok::<_, anyhow::Error>(())
            };
            let (result, sent) = tokio::join!(check(&path), reply);
            sent?;
            assert_eq!(result.is_ok(), healthy);
        }
        Ok(())
    }

    #[tokio::test]
    async fn result_does_not_wait_for_vm_cleanup() -> Result<()> {
        let (stream, mut peer) = UnixStream::pair()?;
        let (release, wait) = oneshot::channel();
        let controller = tokio::spawn(async move {
            assert_eq!(bytes(&mut peer, MESSAGE).await.unwrap(), b"{}");
            send(&mut peer, &Event::Result).await.unwrap();
            send_bytes(&mut peer, b"{}").await.unwrap();
            wait.await.unwrap();
        });
        let attempt = Attempt {
            stream,
            hot: true,
            build: false,
        };
        let result = timeout(Duration::from_secs(1), attempt.execute(b"{}", ())).await??;
        assert_eq!(result, b"{}");
        assert!(!controller.is_finished());
        release.send(()).unwrap();
        controller.await?;
        Ok(())
    }
    #[tokio::test]
    async fn fail_closed_on_unexpected_and_truncated_frames() -> Result<()> {
        for event in [
            Event::Call,
            Event::Installed,
            Event::Result,
            Event::Error("guest failed".into()),
            Event::Ready { hot: false },
        ] {
            let (stream, mut peer) = UnixStream::pair()?;
            let controller = tokio::spawn(async move {
                bytes(&mut peer, MESSAGE).await.unwrap();
                send(&mut peer, &event).await.unwrap();
            });
            let attempt = Attempt {
                stream,
                hot: false,
                build: true,
            };
            assert!(attempt.execute(b"{}", ()).await.is_err());
            controller.await?;
        }
        Ok(())
    }
    #[test]
    fn guest_cannot_set_its_actor() {
        assert!(
            serde_json::from_str::<crate::engine::Invocation>(
                r#"{"name":"state.get_nested","context":{}}"#
            )
            .is_err()
        );
    }
}
