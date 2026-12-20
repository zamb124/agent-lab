use crate::cache::Cache;
use anyhow::{Context, Result, bail, ensure};
use containerd_client::{
    Client,
    services::v1::{self as rpc, snapshots as snap},
    tonic::{Code, Request, Status},
    types,
};
use sandbox_protocol::{
    BLOB_CHUNK, Descriptor, Event, Image, MANIFEST, Manifest, bytes, hash, send,
};
use serde_json::Value;
use std::{collections::HashMap, sync::Arc};
use tokio::{
    io::{AsyncRead, AsyncReadExt},
    net::UnixStream,
    sync::mpsc,
};
use tokio_stream::wrappers::ReceiverStream;
use uuid::Uuid;

pub const SNAPSHOTTER: &str = "overlayfs";
pub const MAX_IMAGE_BYTES: u64 = 1 << 30;
const META: usize = 4 << 20;

pub struct Runtime {
    pub parent: String,
    pub env: Vec<String>,
}

pub struct Store {
    pub client: Arc<Client>,
    pub ns: String,
    lease: Option<String>,
}
impl Store {
    pub fn new(client: Arc<Client>, ns: String) -> Self {
        Self {
            client,
            ns,
            lease: None,
        }
    }
    pub fn req<T>(&self, value: T) -> Result<Request<T>> {
        let mut r = Request::new(value);
        r.metadata_mut()
            .insert("containerd-namespace", self.ns.parse()?);
        if let Some(lease) = &self.lease {
            r.metadata_mut().insert("containerd-lease", lease.parse()?);
        }
        Ok(r)
    }
    pub async fn hold(&mut self, id: String) -> Result<()> {
        self.client
            .leases()
            .create(self.req(rpc::CreateRequest {
                id: id.clone(),
                ..Default::default()
            })?)
            .await?;
        self.lease = Some(id);
        Ok(())
    }
    pub async fn release(&mut self) -> Result<()> {
        if let Some(id) = self.lease.take() {
            absent_ok(
                self.client
                    .leases()
                    .delete(self.req(rpc::DeleteRequest { id, sync: false })?)
                    .await,
            )?;
        }
        Ok(())
    }

    async fn read(&self, digest: &str) -> Result<Vec<u8>> {
        let mut stream = self
            .client
            .content()
            .read(self.req(rpc::ReadContentRequest {
                digest: digest.into(),
                size: META as i64 + 1,
                offset: 0,
            })?)
            .await?
            .into_inner();
        let mut raw = Vec::new();
        while let Some(chunk) = stream.message().await? {
            ensure!(
                chunk.offset == raw.len() as i64 && raw.len() + chunk.data.len() <= META,
                "invalid content metadata"
            );
            raw.extend(chunk.data);
        }
        ensure!(hash(&raw) == digest, "content digest mismatch");
        Ok(raw)
    }

    async fn snapshot(&self, key: &str) -> Result<bool> {
        let response = self
            .client
            .snapshots()
            .stat(self.req(snap::StatSnapshotRequest {
                snapshotter: SNAPSHOTTER.into(),
                key: key.into(),
            })?)
            .await;
        match response {
            Ok(r) => Ok(
                r.into_inner().info.context("missing snapshot")?.kind() == snap::Kind::Committed
            ),
            Err(e) if e.code() == Code::NotFound => Ok(false),
            Err(e) => Err(e.into()),
        }
    }

    pub async fn lookup(&self, image: &Image) -> Result<Option<Runtime>> {
        let response = self
            .client
            .images()
            .get(self.req(rpc::GetImageRequest {
                name: image.reference(),
            })?)
            .await;
        let record = match response {
            Ok(r) => r.into_inner().image.context("missing image")?,
            Err(e) if e.code() == Code::NotFound => return Ok(None),
            Err(e) => return Err(e.into()),
        };
        let target = record.target.context("missing image target")?;
        ensure!(
            target.digest == image.digest && target.media_type == MANIFEST,
            "unexpected image target"
        );
        let manifest: Manifest = serde_json::from_slice(&self.read(&image.digest).await?)?;
        manifest.validate()?;
        let parent = manifest.chain()?;
        if !self.snapshot(&parent).await? {
            return Ok(None);
        }
        let config: Value = serde_json::from_slice(&self.read(&manifest.config.digest).await?)?;
        let arch = match std::env::consts::ARCH {
            "x86_64" => "amd64",
            "aarch64" => "arm64",
            _ => bail!("unsupported architecture"),
        };
        ensure!(
            config["os"] == "linux" && config["architecture"] == arch,
            "unexpected program platform"
        );
        ensure!(
            config["rootfs"]["type"] == "layers"
                && config["rootfs"]["diff_ids"]
                    == serde_json::json!(
                        manifest
                            .layers
                            .iter()
                            .map(|l| &l.digest)
                            .collect::<Vec<_>>()
                    ),
            "invalid program rootfs"
        );
        let process = &config["config"];
        ensure!(
            process["Entrypoint"] == serde_json::json!(["/src/.linnex-shim", "--task"])
                && process["WorkingDir"] == "/src"
                && process["Cmd"] == serde_json::json!([]),
            "invalid program entrypoint"
        );
        let env = match process.get("Env") {
            Some(v) => serde_json::from_value::<Vec<String>>(v.clone())?,
            None => vec![],
        };
        Ok(Some(Runtime { parent, env }))
    }

    async fn has(&self, d: &Descriptor) -> Result<bool> {
        let result = self
            .client
            .content()
            .info(self.req(rpc::InfoRequest {
                digest: d.digest.clone(),
            })?)
            .await;
        match result {
            Ok(r) => {
                let info = r.into_inner().info.context("missing blob")?;
                ensure!(
                    info.size == d.size as i64 && info.digest == d.digest,
                    "mismatched content"
                );
                Ok(true)
            }
            Err(e) if e.code() == Code::NotFound => Ok(false),
            Err(e) => Err(e.into()),
        }
    }

    async fn push(
        &self,
        d: &Descriptor,
        source: &mut (impl AsyncRead + Unpin),
        labels: HashMap<String, String>,
    ) -> Result<()> {
        let id = format!("linnex-{}", Uuid::new_v4().simple());
        let (tx, rx) = mpsc::channel(2);
        let upload = async {
            let mut pos = 0;
            while pos < d.size {
                let n = (d.size - pos).min(BLOB_CHUNK as u64) as usize;
                let mut data = vec![0; n];
                source.read_exact(&mut data).await?;
                let last = pos + n as u64 == d.size;
                let action = if last {
                    rpc::WriteAction::Commit
                } else {
                    rpc::WriteAction::Write
                };
                tx.send(rpc::WriteContentRequest {
                    action: action as i32,
                    r#ref: id.clone(),
                    total: d.size as i64,
                    expected: d.digest.clone(),
                    offset: pos as i64,
                    data,
                    labels: if last { labels.clone() } else { HashMap::new() },
                })
                .await
                .context("upload interrupted")?;
                pos += n as u64;
            }
            drop(tx);
            Ok::<_, anyhow::Error>(())
        };
        let persist = async {
            let mut response = self
                .client
                .content()
                .write(self.req(ReceiverStream::new(rx))?)
                .await?
                .into_inner();
            while let Some(ack) = response.message().await? {
                if ack.action() == rpc::WriteAction::Commit {
                    ensure!(
                        ack.digest == d.digest && ack.offset == d.size as i64,
                        "failed content commit"
                    );
                    return Ok(());
                }
            }
            bail!("missing content commit")
        };
        if let Err(error) = tokio::try_join!(upload, persist) {
            let _ = self
                .client
                .content()
                .abort(self.req(rpc::AbortRequest { r#ref: id })?)
                .await;
            return Err(error);
        }
        Ok(())
    }

    pub async fn remove_snapshot(&self, key: &str) -> Result<()> {
        absent_ok(
            self.client
                .snapshots()
                .remove(self.req(snap::RemoveSnapshotRequest {
                    snapshotter: SNAPSHOTTER.into(),
                    key: key.into(),
                })?)
                .await,
        )
    }

    async fn unpack(&self, manifest: &Manifest) -> Result<String> {
        let mut parent = String::new();
        for layer in &manifest.layers {
            let name = if parent.is_empty() {
                layer.digest.clone()
            } else {
                hash(format!("{parent} {}", layer.digest).as_bytes())
            };
            if !self.snapshot(&name).await? {
                let key = format!("unpack-{}", Uuid::new_v4().simple());
                let mounts = self
                    .client
                    .snapshots()
                    .prepare(self.req(snap::PrepareSnapshotRequest {
                        snapshotter: SNAPSHOTTER.into(),
                        key: key.clone(),
                        parent,
                        ..Default::default()
                    })?)
                    .await?
                    .into_inner()
                    .mounts;
                let result = async {
                    let raw = self
                        .client
                        .diff()
                        .apply(self.req(rpc::ApplyRequest {
                            diff: Some(descriptor(layer)),
                            mounts,
                            sync_fs: true,
                            ..Default::default()
                        })?)
                        .await?
                        .into_inner()
                        .applied
                        .context("empty layer")?;
                    ensure!(
                        raw.digest == layer.digest && raw.size == layer.size as i64,
                        "layer verification failed"
                    );
                    self.client
                        .snapshots()
                        .commit(self.req(snap::CommitSnapshotRequest {
                            snapshotter: SNAPSHOTTER.into(),
                            key: key.clone(),
                            name: name.clone(),
                            ..Default::default()
                        })?)
                        .await?;
                    Ok::<_, anyhow::Error>(())
                }
                .await;
                if result.is_err() {
                    self.remove_snapshot(&key).await?;
                }
                result?;
            }
            parent = name;
        }
        Ok(parent)
    }

    pub async fn install(
        &mut self,
        image: &Image,
        peer: &mut UnixStream,
        cache: &Cache,
    ) -> Result<()> {
        send(peer, &Event::Missing).await?;
        let raw = bytes(peer, META).await?;
        ensure!(hash(&raw) == image.digest, "manifest hash mismatch");
        let manifest: Manifest = serde_json::from_slice(&raw)?;
        manifest.validate()?;
        let total = manifest
            .blobs()
            .try_fold(raw.len() as u64, |size, blob| size.checked_add(blob.size));
        ensure!(
            total.is_some_and(|size| size <= MAX_IMAGE_BYTES),
            "image too large"
        );
        cache.make_room(&self.client, image).await?;
        self.hold(format!("install-{}", Uuid::new_v4().simple()))
            .await?;
        let mut labels = HashMap::new();
        for (i, d) in manifest.blobs().enumerate() {
            if !self.has(d).await? {
                send(peer, &Event::Blob(i as u16)).await?;
                self.push(d, peer, HashMap::new()).await?;
            }
            labels.insert(
                format!("containerd.io/gc.ref.content.{i}"),
                d.digest.clone(),
            );
        }
        let parent = self.unpack(&manifest).await?;
        labels.insert(
            format!("containerd.io/gc.ref.snapshot.{SNAPSHOTTER}"),
            parent,
        );
        let target = Descriptor {
            digest: image.digest.clone(),
            media_type: MANIFEST.into(),
            size: raw.len() as u64,
            annotations: Default::default(),
        };
        if !self.has(&target).await? {
            self.push(&target, &mut raw.as_slice(), labels.clone())
                .await?;
        }
        let record = rpc::Image {
            name: image.reference(),
            target: Some(descriptor(&target)),
            labels,
            ..Default::default()
        };
        let request = self.req(rpc::CreateImageRequest {
            image: Some(record.clone()),
            ..Default::default()
        })?;
        if let Err(e) = self.client.images().create(request).await {
            if e.code() != Code::AlreadyExists {
                return Err(e.into());
            }
            self.client
                .images()
                .update(self.req(rpc::UpdateImageRequest {
                    image: Some(record),
                    ..Default::default()
                })?)
                .await?;
        }
        ensure!(
            self.lookup(image).await?.is_some(),
            "incomplete image installation"
        );
        Ok(())
    }
}

pub fn absent_ok<T>(result: Result<T, Status>) -> Result<()> {
    match result {
        Ok(_) => Ok(()),
        Err(e) if e.code() == Code::NotFound => Ok(()),
        Err(e) => Err(e.into()),
    }
}
fn descriptor(d: &Descriptor) -> types::Descriptor {
    types::Descriptor {
        media_type: d.media_type.clone(),
        digest: d.digest.clone(),
        size: d.size as i64,
        ..Default::default()
    }
}
