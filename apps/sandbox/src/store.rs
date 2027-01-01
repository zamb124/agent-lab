use crate::oci;
use anyhow::{Context, Result, ensure};
use sandbox_protocol::{CONFIG, Descriptor, Image, LAYER, MANIFEST, Manifest, digest_hex, hash};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{self, Read},
    path::{Path, PathBuf},
    sync::OnceLock,
};

pub type Files = BTreeMap<String, Vec<u8>>;

#[derive(Clone)]
pub struct Store {
    root: PathBuf,
    scope: String,
    limit: u64,
    directories: OnceLock<()>,
}
pub use sandbox_protocol::valid_path;
impl Store {
    pub fn new(root: &Path, company: &str, limit: u64) -> Result<Self> {
        ensure!(!company.trim().is_empty(), "missing company");
        let scope = digest_hex(&hash(company.as_bytes()))?.to_string();
        let root = root.join(&scope);
        Ok(Self {
            root,
            scope,
            limit,
            directories: OnceLock::new(),
        })
    }
    // A controller cache hit only needs the image identity. Check each directory
    // before descending into it on the first actual access to the OCI store.
    fn directory(&self) -> Result<&Path> {
        if self.directories.get().is_none() {
            for path in [
                &self.root,
                &self.root.join("blobs"),
                &self.root.join("blobs/sha256"),
                &self.root.join("published"),
            ] {
                fs::create_dir_all(path)?;
                ensure!(path.symlink_metadata()?.is_dir(), "unsafe store directory");
            }
            let _ = self.directories.set(());
        }
        Ok(&self.root)
    }
    pub fn image(&self, digest: &str) -> Result<Image> {
        digest_hex(digest)?;
        Ok(Image {
            scope: self.scope.clone(),
            digest: digest.into(),
        })
    }
    pub fn blob(&self, id: &str) -> Result<PathBuf> {
        let digest = digest_hex(id)?;
        Ok(self.directory()?.join("blobs/sha256").join(digest))
    }
    pub fn pin(&self, id: &str) -> Result<PathBuf> {
        let digest = digest_hex(id)?;
        Ok(self.directory()?.join("published").join(digest))
    }
    fn put(&self, id: &str, size: u64, mut source: impl Read) -> Result<()> {
        let path = self.blob(id)?;
        ensure!(size > 0 && size <= self.limit, "blob exceeds limit");
        if !path.try_exists()? {
            let parent = path.parent().context("missing directory")?;
            let mut tmp = tempfile::NamedTempFile::new_in(parent)?;
            ensure!(
                io::copy(&mut source, &mut tmp)? == size,
                "invalid blob length"
            );
            tmp.as_file().sync_all()?;
            match tmp.persist_noclobber(&path) {
                Ok(_) => File::open(parent)?.sync_all()?,
                Err(e) if e.error.kind() == io::ErrorKind::AlreadyExists => (),
                Err(e) => return Err(e.into()),
            }
        }
        let meta = path.symlink_metadata()?;
        ensure!(meta.is_file() && meta.len() == size, "invalid cached blob");
        Ok(())
    }
    fn bytes(&self, media: &str, raw: &[u8]) -> Result<Descriptor> {
        let digest = hash(raw);
        let size = raw.len() as u64;
        self.put(&digest, size, raw)?;
        Ok(Descriptor {
            digest,
            size,
            media_type: media.into(),
            annotations: Default::default(),
        })
    }
    fn publish(&self, id: &str) -> Result<()> {
        let path = self.pin(id)?;
        match fs::hard_link(self.blob(id)?, &path) {
            Ok(()) => {
                File::open(path.parent().context("missing publication directory")?)?.sync_all()?
            }
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
            Err(e) => return Err(e.into()),
        }
        ensure!(
            path.symlink_metadata()?.is_file() && hash(&fs::read(path)?) == id,
            "invalid pin"
        );
        Ok(())
    }
    fn metadata(&self, id: &str) -> Result<Vec<u8>> {
        let path = self.blob(id)?;
        let meta = path.symlink_metadata()?;
        ensure!(meta.is_file() && meta.len() <= 4 << 20, "invalid metadata");
        let raw = fs::read(path)?;
        ensure!(hash(&raw) == id, "corrupt metadata");
        Ok(raw)
    }
    pub fn base(&self, path: &Path, id: &str, arch: &str) -> Result<()> {
        let pin = self.pin(id)?;
        if pin.try_exists()? {
            ensure!(pin.symlink_metadata()?.is_file(), "invalid pin");
            let manifest: Manifest = serde_json::from_slice(&self.metadata(id)?)?;
            oci::validate_config(&manifest, &self.metadata(&manifest.config.digest)?, arch)?;
        } else {
            oci::ingest(path, id, arch, |digest, size, data| {
                self.put(digest, size, data)
            })?;
            self.publish(id)?;
        }
        Ok(())
    }
    pub fn compose(
        &self,
        base: &str,
        files: Files,
        exec: &BTreeSet<String>,
    ) -> Result<(String, u64)> {
        self.compose_program(base, files, exec, None)
    }

    /// The map is part of the content-addressed image, outside the guest filesystem.
    pub(crate) fn source_map(&self, image: &str) -> Result<Value> {
        let manifest: Manifest = serde_json::from_slice(&self.metadata(image)?)?;
        manifest.validate()?;
        let mut config: Value = serde_json::from_slice(&self.metadata(&manifest.config.digest)?)?;
        let map = config["io.linnex.source"].take();
        ensure!(map.is_object(), "missing program source map");
        Ok(map)
    }

    pub(crate) fn compose_program(
        &self,
        base: &str,
        files: Files,
        exec: &BTreeSet<String>,
        source: Option<&Value>,
    ) -> Result<(String, u64)> {
        let mut manifest: Manifest = serde_json::from_slice(&self.metadata(base)?)?;
        manifest.validate()?;
        let mut config: Value = serde_json::from_slice(&self.metadata(&manifest.config.digest)?)?;
        let mut layer = tar::Builder::new(Vec::new());
        for (name, data) in files {
            ensure!(
                valid_path(&name) || matches!(name.as_str(), ".linnex-shim" | ".linnex-task.json"),
                "unsafe source path"
            );
            let mut header = tar::Header::new_gnu();
            header.set_size(data.len() as u64);
            header.set_mode(if exec.contains(&name) { 0o755 } else { 0o644 });
            header.set_mtime(0);
            header.set_cksum();
            layer.append_data(&mut header, format!("src/{name}"), data.as_slice())?;
        }
        let data = layer.into_inner()?;
        manifest.layers.push(self.bytes(LAYER, &data)?);
        config
            .as_object_mut()
            .context("invalid configuration")?
            .remove("history");
        config["config"]["Entrypoint"] = json!(["/src/.linnex-shim", "--task"]);
        config["config"]["Cmd"] = json!([]);
        config["config"]["WorkingDir"] = json!("/src");
        config["rootfs"] = json!({"type":"layers","diff_ids":manifest.layers.iter().map(|d|&d.digest).collect::<Vec<_>>()});
        if let Some(source) = source {
            config["io.linnex.source"] = source.clone();
        }
        let bytes = serde_json::to_vec(&config)?;
        ensure!(bytes.len() <= 4 << 20, "oversized program metadata");
        manifest.config = self.bytes(CONFIG, &bytes)?;
        manifest.validate()?;
        let target = self.bytes(MANIFEST, &serde_json::to_vec(&manifest)?)?;
        let mut unique = BTreeMap::new();
        for d in manifest.blobs().chain([&target]) {
            let meta = self.blob(&d.digest)?.symlink_metadata()?;
            ensure!(meta.is_file() && meta.len() == d.size, "incomplete image");
            unique.insert(&d.digest, d.size);
        }
        let size = unique
            .into_values()
            .try_fold(0u64, u64::checked_add)
            .context("invalid image size")?;
        ensure!(size <= self.limit, "image too large");
        self.publish(&target.digest)?;
        Ok((target.digest, size))
    }
}

pub(crate) fn validate_layout<'a>(files: impl Iterator<Item = (&'a String, usize)>) -> Result<()> {
    let mut paths = BTreeSet::new();
    let mut remaining = sandbox_protocol::PROJECT_BYTES;
    for (path, size) in files {
        ensure!(
            valid_path(path) && paths.insert(path.as_str()),
            "invalid or duplicate source file {path}"
        );
        remaining = remaining
            .checked_sub(size)
            .context("project and dependencies exceed 64 MiB")?;
    }
    ensure!(
        (1..=sandbox_protocol::PROJECT_FILES).contains(&paths.len()),
        "invalid source count"
    );
    for path in &paths {
        for parent in Path::new(path).ancestors().skip(1) {
            ensure!(
                !paths.contains(parent.to_str().context("invalid path")?),
                "file used as directory"
            );
        }
    }
    Ok(())
}

pub fn snapshot(files: &Files) -> Result<String> {
    validate_layout(files.iter().map(|(path, data)| (path, data.len())))?;
    let mut digest = Sha256::new();
    for (path, data) in files {
        digest.update((path.len() as u64).to_be_bytes());
        digest.update(path.as_bytes());
        digest.update(Sha256::digest(data));
    }
    Ok(format!("sha256:{:x}", digest.finalize()))
}

impl Store {
    /// Write a complete OCI archive, verifying every exported blob before publication.
    pub(crate) fn export(&self, id: &str, arch: &str, path: &Path) -> Result<()> {
        let raw = self.metadata(id)?;
        let manifest: Manifest = serde_json::from_slice(&raw)?;
        manifest.validate()?;
        let reference = Descriptor {
            digest: id.to_owned(),
            size: raw.len() as u64,
            media_type: MANIFEST.into(),
            annotations: Default::default(),
        };
        let index = serde_json::to_vec(&json!({
            "schemaVersion":2, "mediaType":"application/vnd.oci.image.index.v1+json",
            "manifests":[reference]
        }))?;
        let mut archive = tar::Builder::new(File::create_new(path)?);
        let mut add = |name: &str, size: u64, input: &mut dyn Read| -> Result<()> {
            let mut header = tar::Header::new_gnu();
            header.set_size(size);
            header.set_mode(0o644);
            header.set_mtime(0);
            header.set_cksum();
            archive.append_data(&mut header, name, input)?;
            Ok(())
        };
        let layout = br#"{"imageLayoutVersion":"1.0.0"}"#;
        add("oci-layout", layout.len() as u64, &mut layout.as_slice())?;
        add("index.json", index.len() as u64, &mut index.as_slice())?;
        let mut seen = BTreeSet::new();
        for item in manifest.blobs().chain([&reference]) {
            if seen.insert(&item.digest) {
                let path = self.blob(&item.digest)?;
                ensure!(path.symlink_metadata()?.is_file(), "invalid OCI blob");
                add(
                    &format!("blobs/sha256/{}", digest_hex(&item.digest)?),
                    item.size,
                    &mut File::open(path)?,
                )?;
            }
        }
        archive.into_inner()?.sync_all()?;
        oci::archive(path, id, arch)
    }
}

#[cfg(test)]
pub(crate) fn fixture(root: &Path) -> Result<(Store, String)> {
    let store = Store::new(root, "first", 1 << 20)?;
    let layer = store.bytes(LAYER, b"payload")?;
    let config = store.bytes(
        CONFIG,
        &serde_json::to_vec(&json!({
            "architecture":"arm64","os":"linux",
            "rootfs":{"type":"layers","diff_ids":[layer.digest]}
        }))?,
    )?;
    let manifest = store.bytes(
        MANIFEST,
        &serde_json::to_vec(&json!({
            "schemaVersion":2,"mediaType":MANIFEST,"config":config,"layers":[layer]
        }))?,
    )?;
    store.publish(&manifest.digest)?;
    Ok((store, manifest.digest))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn resolving_images_never_touches_the_oci_directory() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let path = temp.path().join("programs");
        let store = Store::new(&path, "company", 1 << 20)?;
        let id = hash(b"published");
        for _ in 0..1024 {
            assert_eq!(store.image(&id)?.digest, id);
        }
        assert!(!path.exists());
        assert!(store.pin("invalid").is_err());
        assert!(!path.exists());
        assert!(!store.pin(&id)?.exists());
        assert!(store.root.join("published").is_dir());
        Ok(())
    }

    #[cfg(unix)]
    #[test]
    fn a_store_symlink_is_rejected_before_descending() -> Result<()> {
        let root = tempfile::tempdir()?;
        let outside = tempfile::tempdir()?;
        let store = Store::new(root.path(), "company", 1 << 20)?;
        fs::create_dir(&store.root)?;
        std::os::unix::fs::symlink(outside.path(), store.root.join("blobs"))?;
        assert!(store.blob(&hash(b"data")).is_err());
        assert!(!outside.path().join("sha256").exists());
        Ok(())
    }

    #[test]
    fn concurrent_ingest_offline_restore_and_tenant_isolation() -> Result<()> {
        let root = tempfile::tempdir()?;
        let (first, id) = fixture(root.path())?;
        let tar = root.path().join("base.tar");
        first.export(&id, "arm64", &tar)?;
        let second = Store::new(root.path(), "second", 1 << 20)?;
        assert!(
            second
                .export(&id, "arm64", &root.path().join("other.tar"))
                .is_err()
        );
        std::thread::scope(|scope| {
            for _ in 0..8 {
                scope.spawn(|| second.base(&tar, &id, "arm64").unwrap());
            }
        });
        fs::remove_file(&tar)?;
        let cold = Store::new(root.path(), "second", 1 << 20)?;
        cold.export(&id, "arm64", &tar)?;
        assert!(cold.base(&tar, &id, "amd64").is_err());
        assert_eq!(fs::read_dir(cold.root.join("blobs/sha256"))?.count(), 3);
        let good = fs::read(&tar)?;
        fs::write(cold.blob(&hash(b"payload"))?, b"corrupt")?;
        assert!(
            cold.export(&id, "arm64", &root.path().join("bad.tar"))
                .is_err()
        );
        assert!(cold.export(&id, "arm64", &tar).is_err());
        assert_eq!(fs::read(&tar)?, good);
        Ok(())
    }

    #[test]
    fn deterministic_layers_and_invalid_paths() -> Result<()> {
        let root = tempfile::tempdir()?;
        let (store, id) = fixture(root.path())?;
        let manifest: Manifest = serde_json::from_slice(&store.metadata(&id)?)?;
        let mut config: Value = serde_json::from_slice(&store.metadata(&manifest.config.digest)?)?;
        config["rootfs"]["diff_ids"] = json!([hash(b"wrong")]);
        assert!(oci::validate_config(&manifest, &serde_json::to_vec(&config)?, "arm64").is_err());
        let files = Files::from([("a".into(), vec![1]), ("b".into(), vec![2])]);
        let build = || store.compose(&id, files.clone(), &BTreeSet::new());
        let (base, size) = build()?;
        assert_eq!(build()?, (base.clone(), size));
        assert_ne!(
            store.compose(&id, files, &BTreeSet::from(["a".into()]))?.0,
            base
        );
        for key in [
            ".linnex-shim",
            "../test",
            ".wh.file",
            "a/../test",
            "/abs",
            "a/b",
        ] {
            assert!(
                snapshot(&Files::from([("a".into(), vec![1]), (key.into(), vec![2])])).is_err()
            );
        }
        Ok(())
    }
}
