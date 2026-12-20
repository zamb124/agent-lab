use anyhow::{Context, Result, ensure};
use serde::{Deserialize, de::DeserializeOwned};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
    io::{Read, Seek, SeekFrom},
    path::{Path, PathBuf},
};

const META: u64 = 4 << 20;
pub use sandbox_protocol::{CONFIG, Descriptor, LAYER, MANIFEST, Manifest, digest_hex, hash, hex};

#[derive(Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Index {
    schema_version: u8,
    media_type: String,
    manifests: [Descriptor; 1],
}

#[derive(Deserialize)]
struct Image {
    architecture: String,
    os: String,
    rootfs: Root,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Root {
    r#type: String,
    diff_ids: Vec<String>,
}

fn regular(path: &Path) -> Result<File> {
    ensure!(
        path.symlink_metadata()?.is_file(),
        "not a regular file: {}",
        path.display()
    );
    Ok(File::open(path)?)
}

fn metadata<T: DeserializeOwned>(input: impl Read, size: u64) -> Result<T> {
    ensure!((1..=META).contains(&size), "invalid OCI metadata size");
    Ok(serde_json::from_reader(input.take(size))?)
}

#[derive(Default)]
struct Verified {
    sizes: BTreeMap<String, u64>,
}

impl Verified {
    fn read(&mut self, mut reader: impl Read, digest: &str, size: u64) -> Result<()> {
        digest_hex(digest)?;
        let mut hasher = Sha256::new();
        let mut buffer = [0; 65536];
        let mut total = 0u64;
        loop {
            let n = reader.read(&mut buffer)?;
            if n == 0 {
                break;
            }
            total += n as u64;
            ensure!(total <= size, "oversized OCI blob");
            hasher.update(&buffer[..n]);
        }
        ensure!(
            total == size && format!("sha256:{:x}", hasher.finalize()) == digest,
            "invalid OCI blob {digest}"
        );
        self.sizes.insert(digest.to_owned(), size);
        Ok(())
    }

    fn check(&self, descriptor: &Descriptor, media: &str) -> Result<()> {
        ensure!(
            descriptor.media_type == media
                && descriptor.size > 0
                && self.sizes.get(&descriptor.digest) == Some(&descriptor.size),
            "missing or mismatched OCI descriptor {}",
            descriptor.digest
        );
        ensure!(
            media == MANIFEST || descriptor.annotations.is_empty(),
            "unexpected annotations"
        );
        Ok(())
    }

    fn closure(&self, manifest: Manifest, image: Image, arch: &str) -> Result<()> {
        self.check(&manifest.config, CONFIG)?;
        for layer in &manifest.layers {
            self.check(layer, LAYER)?;
        }
        image.validate(&manifest, arch)
    }
}

impl Image {
    fn validate(&self, manifest: &Manifest, arch: &str) -> Result<()> {
        manifest.validate()?;
        ensure!(
            self.os == "linux" && self.architecture == arch,
            "expected linux/{arch}"
        );
        ensure!(
            self.rootfs.r#type == "layers"
                && self
                    .rootfs
                    .diff_ids
                    .iter()
                    .eq(manifest.layers.iter().map(|d| &d.digest)),
            "rootfs does not match ordered layers"
        );
        Ok(())
    }
}

pub(crate) fn validate_config(manifest: &Manifest, config: &[u8], arch: &str) -> Result<()> {
    serde_json::from_slice::<Image>(config)?.validate(manifest, arch)
}

pub fn archive(path: &Path, expected: &str, arch: &str) -> Result<()> {
    ingest(path, expected, arch, |_, _, _| Ok(()))
}

pub fn ingest(
    path: &Path,
    expected: &str,
    arch: &str,
    mut store: impl FnMut(&str, u64, &mut dyn Read) -> Result<()>,
) -> Result<()> {
    digest_hex(expected)?;
    let mut file = regular(path)?;
    let mut index = None;
    let mut layout = false;
    let mut positions = BTreeMap::new();
    let mut verified = Verified::default();
    let mut names = BTreeSet::new();
    let mut archive = tar::Archive::new(&mut file);
    for (i, entry) in archive.entries()?.enumerate() {
        ensure!(i < 256, "too many OCI archive entries");
        let entry = entry?;
        let name = String::from_utf8(entry.path_bytes().into_owned())?;
        let ty = entry.header().entry_type();
        if ty.is_dir() && matches!(name.trim_end_matches('/'), "blobs" | "blobs/sha256") {
            continue;
        }
        ensure!(
            ty.is_file() && names.insert(name.clone()),
            "invalid or duplicate archive member {name}"
        );
        let size = entry.size();
        match name.as_str() {
            "repositories" | "manifest.json" => (),
            "index.json" => index = Some(metadata::<Index>(entry, size)?),
            "oci-layout" => {
                layout = metadata::<serde_json::Value>(entry, size)?
                    == serde_json::json!({"imageLayoutVersion":"1.0.0"})
            }
            _ => {
                let id = name
                    .strip_prefix("blobs/sha256/")
                    .filter(|s| hex(s))
                    .context("unexpected OCI path")?;
                let digest = format!("sha256:{id}");
                let offset = entry.raw_file_position();
                verified.read(entry, &digest, size)?;
                positions.insert(digest, offset);
            }
        }
    }
    let index = index.context("missing OCI index")?;
    ensure!(
        layout
            && index.schema_version == 2
            && index.media_type == "application/vnd.oci.image.index.v1+json",
        "invalid OCI index or layout"
    );
    let [reference] = index.manifests;
    ensure!(reference.digest == expected, "unexpected image digest");
    verified.check(&reference, MANIFEST)?;
    file.seek(SeekFrom::Start(positions[expected]))?;
    let manifest: Manifest = metadata(&mut file, reference.size)?;
    verified.check(&manifest.config, CONFIG)?;
    file.seek(SeekFrom::Start(positions[&manifest.config.digest]))?;
    let image = metadata(&mut file, manifest.config.size)?;
    verified.closure(manifest, image, arch)?;
    for (id, offset) in positions {
        let size = verified.sizes[&id];
        file.seek(SeekFrom::Start(offset))?;
        store(&id, size, &mut (&mut file).take(size))?;
    }
    Ok(())
}

fn directory(path: &Path) -> Result<()> {
    ensure!(
        path.symlink_metadata()?.is_dir(),
        "invalid store directory {}",
        path.display()
    );
    Ok(())
}

pub struct Publication {
    pub size: u64,
    pub layer: PathBuf,
}

impl Publication {
    pub fn task(&self, expected_guest: &str) -> Result<String> {
        let mut archive = tar::Archive::new(regular(&self.layer)?);
        let mut guest = false;
        let mut task = None;
        for entry in archive.entries()? {
            let mut entry = entry?;
            let name = entry.path_bytes().into_owned();
            match name.as_slice() {
                b"src/.linnex-task.json" => {
                    ensure!(
                        task.is_none()
                            && entry.header().entry_type().is_file()
                            && entry.size() <= 1 << 20,
                        "invalid task manifest"
                    );
                    let mut raw = String::new();
                    entry.read_to_string(&mut raw)?;
                    task = Some(raw);
                }
                b"src/.linnex-shim" => {
                    ensure!(
                        !guest
                            && entry.header().entry_type().is_file()
                            && entry.header().mode()? & 0o111 != 0,
                        "invalid guest binary"
                    );
                    let size = entry.size();
                    Verified::default().read(entry, expected_guest, size)?;
                    guest = true;
                }
                _ => (),
            }
        }
        ensure!(guest, "missing guest executable");
        task.context("missing task manifest")
    }
}

#[derive(Default)]
pub struct Inventory {
    pub images: BTreeMap<(String, String), Publication>,
    pub bytes: u64,
}

pub fn audit(root: &Path, arch: &str) -> Result<Inventory> {
    ensure!(
        matches!(arch, "arm64" | "amd64"),
        "unsupported architecture"
    );
    directory(root)?;
    let mut inventory = Inventory::default();
    for scope in root.read_dir()? {
        let scope = scope?.path();
        let owner = scope
            .file_name()
            .and_then(|s| s.to_str())
            .filter(|s| hex(s))
            .context("invalid company scope")?;
        directory(&scope)?;
        let published = scope.join("published");
        let blobs = scope.join("blobs/sha256");
        directory(&published)?;
        directory(&scope.join("blobs"))?;
        directory(&blobs)?;
        let mut verified = Verified::default();
        for pin in published.read_dir()? {
            let pin = pin?;
            let name = pin
                .file_name()
                .into_string()
                .map_err(|_| anyhow::anyhow!("invalid pin"))?;
            ensure!(hex(&name), "invalid program pin");
            let digest = format!("sha256:{name}");
            let source = regular(&pin.path())?;
            let size = source.metadata()?.len();
            ensure!(size <= META, "oversized manifest");
            let mut data = Vec::new();
            source.take(META + 1).read_to_end(&mut data)?;
            ensure!(hash(&data) == digest, "invalid publication pin {digest}");
            let manifest: Manifest = metadata(data.as_slice(), size)?;
            verified.read(regular(&blobs.join(name))?, &digest, size)?;
            let mut unique = BTreeMap::from([(digest.as_str(), size)]);
            for descriptor in std::iter::once(&manifest.config).chain(&manifest.layers) {
                unique.insert(&descriptor.digest, descriptor.size);
                let id = digest_hex(&descriptor.digest)?;
                if !verified.sizes.contains_key(&descriptor.digest) {
                    verified.read(
                        regular(&blobs.join(id))?,
                        &descriptor.digest,
                        descriptor.size,
                    )?;
                }
            }
            let image = metadata(
                regular(&blobs.join(digest_hex(&manifest.config.digest)?))?,
                manifest.config.size,
            )?;
            let bytes = unique.into_values().sum();
            let layer = blobs.join(digest_hex(
                &manifest
                    .layers
                    .last()
                    .context("missing image layer")?
                    .digest,
            )?);
            verified.closure(manifest, image, arch)?;
            inventory.images.insert(
                (owner.to_owned(), digest),
                Publication { size: bytes, layer },
            );
        }
        inventory.bytes += verified.sizes.values().sum::<u64>();
    }
    ensure!(!inventory.images.is_empty(), "store has no publications");
    Ok(inventory)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, os::unix::fs::symlink};

    fn store() -> Result<(tempfile::TempDir, std::path::PathBuf)> {
        let root = tempfile::tempdir()?;
        let (store, _) = crate::store::fixture(root.path())?;
        Ok((root, store.blob(&hash(b"payload"))?))
    }

    #[test]
    fn detects_corruption_even_when_size_matches() -> Result<()> {
        let (root, layer) = store()?;
        audit(root.path(), "arm64")?;
        assert!(audit(root.path(), "amd64").is_err());
        fs::write(layer, b"invalid")?;
        assert!(audit(root.path(), "arm64").is_err());
        Ok(())
    }

    #[test]
    fn rejects_missing_or_linked_layers() -> Result<()> {
        let (root, layer) = store()?;
        let other = layer.parent().unwrap().join("external");
        fs::rename(&layer, &other)?;
        assert!(audit(root.path(), "arm64").is_err());
        symlink(&other, &layer)?;
        assert!(audit(root.path(), "arm64").is_err());
        Ok(())
    }

    #[test]
    fn rejects_invalid_digest_before_path_lookup() {
        for value in [
            "",
            "sha256:../layer",
            &"a".repeat(64),
            &format!("sha256:{}", "F".repeat(64)),
        ] {
            assert!(digest_hex(value).is_err());
        }
    }
}
