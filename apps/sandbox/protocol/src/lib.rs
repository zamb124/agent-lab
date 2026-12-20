use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use sha2::{Digest, Sha256};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};

pub const MESSAGE: usize = 1 << 20;
pub const ARTIFACT: usize = 128 << 20;
pub const BLOB_CHUNK: usize = 256 << 10;
pub const MANIFEST: &str = "application/vnd.oci.image.manifest.v1+json";
pub const CONFIG: &str = "application/vnd.oci.image.config.v1+json";
pub const LAYER: &str = "application/vnd.oci.image.layer.v1.tar";

pub const PROJECT_BYTES: usize = 64 << 20;
pub const PROJECT_FILES: usize = 10_000;

pub fn valid_path(name: &str) -> bool {
    !name.starts_with(".linnex-")
        && !name.contains(['\\', '\0'])
        && name.len() <= 4096
        && name
            .split('/')
            .all(|s| !matches!(s, "" | "." | "..") && !s.starts_with(".wh.") && s.len() <= 255)
}

/// A trailing slash declares a tree, while a file is always an exact path.
pub fn output_path(name: &str) -> &str {
    name.strip_suffix('/').unwrap_or(name)
}

pub fn hash(data: &[u8]) -> String {
    format!("sha256:{:x}", Sha256::digest(data))
}
pub fn hex(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
}
pub fn digest_hex(value: &str) -> Result<&str> {
    value
        .strip_prefix("sha256:")
        .filter(|s| hex(s))
        .context("invalid OCI digest")
}

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq, Eq, Hash)]
#[serde(deny_unknown_fields)]
pub struct Image {
    pub scope: String,
    pub digest: String,
}

impl Image {
    pub fn validate(&self) -> Result<()> {
        ensure!(hex(&self.scope), "invalid company scope");
        digest_hex(&self.digest)?;
        Ok(())
    }
    pub fn namespace(&self) -> String {
        format!("linnex-{}", self.scope)
    }
    pub fn reference(&self) -> String {
        format!("localhost/linnex/program@{}", self.digest)
    }
}

#[derive(Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Operation {
    Install,
    Build,
    Run,
    Warm,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub image: Image,
    pub operation: Operation,
    pub seconds: u16,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum Command {
    Check,
    #[serde(untagged)]
    Job(Request),
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum Event {
    Healthy,
    Missing,
    Blob(u16),
    Installed,
    Ready { hot: bool },
    Rejected(String),
    Call,
    Result,
    Error(String),
}

pub async fn bytes(reader: &mut (impl AsyncRead + Unpin), max: usize) -> Result<Vec<u8>> {
    let n = reader.read_u32().await? as usize;
    ensure!(n > 0 && n <= max, "invalid message length");
    let mut data = vec![0; n];
    reader.read_exact(&mut data).await?;
    Ok(data)
}
pub async fn send_bytes(writer: &mut (impl AsyncWrite + Unpin), data: &[u8]) -> Result<()> {
    ensure!(
        !data.is_empty() && data.len() <= ARTIFACT,
        "invalid frame size"
    );
    writer.write_u32(u32::try_from(data.len())?).await?;
    writer.write_all(data).await?;
    writer.flush().await?;
    Ok(())
}
pub async fn receive<T: DeserializeOwned>(reader: &mut (impl AsyncRead + Unpin)) -> Result<T> {
    Ok(serde_json::from_slice(&bytes(reader, 16384).await?)?)
}
pub async fn send(writer: &mut (impl AsyncWrite + Unpin), event: &impl Serialize) -> Result<()> {
    send_bytes(writer, &serde_json::to_vec(event)?).await
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Descriptor {
    pub media_type: String,
    pub digest: String,
    pub size: u64,
    #[serde(default, skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub annotations: std::collections::BTreeMap<String, String>,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Manifest {
    pub schema_version: u8,
    pub media_type: String,
    pub config: Descriptor,
    pub layers: Vec<Descriptor>,
}
impl Manifest {
    pub fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == 2
                && self.media_type == MANIFEST
                && (1..=128).contains(&self.layers.len()),
            "invalid image manifest"
        );
        for d in self.blobs() {
            digest_hex(&d.digest)?;
            ensure!(
                d.size > 0 && d.annotations.is_empty(),
                "invalid layer descriptor"
            );
        }
        ensure!(
            self.config.media_type == CONFIG
                && self.config.size <= 4 << 20
                && self.layers.iter().all(|l| l.media_type == LAYER),
            "unsupported image format"
        );
        Ok(())
    }
    pub fn blobs(&self) -> impl Iterator<Item = &Descriptor> {
        std::iter::once(&self.config).chain(&self.layers)
    }
    pub fn chain(&self) -> Result<String> {
        self.layers
            .iter()
            .map(|l| l.digest.clone())
            .reduce(|p, d| hash(format!("{p} {d}").as_bytes()))
            .context("empty rootfs")
    }
}
