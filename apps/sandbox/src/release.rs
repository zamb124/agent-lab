use crate::oci;
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    os::unix::fs::{PermissionsExt, symlink},
    path::Path,
};

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Image {
    pub digest: String,
    pub packages: BTreeSet<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Environment {
    pub architecture: String,
    pub runtime: Image,
    pub builder: Option<Image>,
    pub shim_digest: String,
}

fn guest(target: &Path, arch: &str) -> Result<Vec<u8>> {
    let (machine, triple) = match arch {
        "arm64" => (183, "aarch64"),
        "amd64" => (62, "x86_64"),
        _ => anyhow::bail!("unsupported architecture"),
    };
    let data = fs::read(target.join(format!("{triple}-unknown-linux-musl/release/sandbox-guest")))?;
    ensure!(
        data.len() >= 64 && data.starts_with(b"\x7fELF\x02\x01\x01"),
        "expected a 64-bit ELF binary"
    );
    let word = |i: usize| u16::from_le_bytes([data[i], data[i + 1]]);
    ensure!(
        matches!(word(16), 2 | 3) && word(18) == machine,
        "guest architecture mismatch"
    );
    let offset = usize::try_from(u64::from_le_bytes(data[32..40].try_into()?))?;
    let size = usize::from(word(54));
    let count = usize::from(word(56));
    ensure!(
        size == 56
            && count != 0
            && offset >= 64
            && offset <= data.len()
            && size * count <= data.len() - offset,
        "invalid ELF program headers"
    );
    let mut executable = false;
    for p in data[offset..offset + size * count].chunks_exact(size) {
        let ty = u32::from_le_bytes(p[..4].try_into()?);
        ensure!(ty != 3, "guest requires a dynamic loader");
        executable |= ty == 1 && p[4] & 1 == 1;
    }
    ensure!(executable, "no executable segment");
    Ok(data)
}

pub fn prepare(source: &Path, target: &Path, dest: &Path) -> Result<()> {
    let source = source.canonicalize()?;
    let parent = dest.parent().context("missing destination parent")?;
    let parent = if parent.as_os_str().is_empty() {
        Path::new(".")
    } else {
        parent
    };
    ensure!(
        !dest.try_exists()? && !dest.is_symlink(),
        "destination already exists"
    );
    fs::create_dir_all(parent)?;
    ensure!(
        !parent.canonicalize()?.starts_with(&source),
        "destination inside source"
    );
    let mut catalog = BTreeMap::new();
    let mut aliases = BTreeMap::new();
    for entry in source.read_dir()? {
        let entry = entry?;
        let path = entry.path();
        if entry.file_type()?.is_symlink() {
            aliases.insert(entry.file_name(), path.canonicalize()?);
        } else {
            ensure!(entry.file_type()?.is_dir(), "unexpected SDK entry");
            let manifest = path.join("environment.json");
            ensure!(
                manifest.symlink_metadata()?.is_file() && manifest.metadata()?.len() <= 4 << 20,
                "invalid environment metadata"
            );
            let env: Environment = serde_json::from_slice(&fs::read(manifest)?)?;
            oci::digest_hex(&env.shim_digest)?;
            catalog.insert(path, env);
        }
    }
    let arch = catalog
        .values()
        .next()
        .context("empty SDK catalog")?
        .architecture
        .clone();
    ensure!(
        catalog.values().all(|env| env.architecture == arch),
        "mixed architectures"
    );
    let bytes = guest(target, &arch)?;
    let digest = oci::hash(&bytes);
    let workspace = tempfile::tempdir_in(parent)?;
    let stage = workspace.path().join("catalog");
    fs::create_dir(&stage)?;
    let binary = workspace.path().join(format!("task-{arch}"));
    fs::write(&binary, bytes)?;
    fs::set_permissions(&binary, fs::Permissions::from_mode(0o555))?;
    for (alias, path) in aliases {
        ensure!(catalog.contains_key(&path), "unknown SDK alias");
        symlink(
            path.file_name().context("invalid alias")?,
            stage.join(alias),
        )?;
    }
    for (folder, mut env) in catalog {
        let out = stage.join(folder.file_name().context("invalid environment")?);
        fs::create_dir(&out)?;
        let copy = |name: &str, image: &Image| -> Result<()> {
            let input = folder.join(name);
            ensure!(input.symlink_metadata()?.is_file(), "invalid archive");
            let path = out.join(name);
            fs::copy(&input, &path)?;
            oci::archive(&path, &image.digest, &arch).with_context(|| input.display().to_string())
        };
        copy("runtime.tar", &env.runtime)?;
        if let Some(builder) = &env.builder
            && builder.digest != env.runtime.digest
        {
            copy("builder.tar", builder)?;
        }
        fs::hard_link(&binary, out.join(format!("task-{arch}")))?;
        env.shim_digest.clone_from(&digest);
        fs::write(out.join("environment.json"), serde_json::to_vec(&env)?)?;
    }
    fs::rename(stage, dest)?;
    println!("{digest}");
    Ok(())
}

fn collect_packages(
    root: &Path,
    dir: &Path,
    files: &mut crate::store::Files,
    exec: &mut BTreeSet<String>,
    remaining: &mut u64,
) -> Result<()> {
    for item in fs::read_dir(dir)? {
        let path = item?.path();
        let meta = path.symlink_metadata()?;
        if meta.is_dir() {
            collect_packages(root, &path, files, exec, remaining)?;
            continue;
        }
        let name = path
            .strip_prefix(root)?
            .to_str()
            .context("non-UTF8 package path")?;
        ensure!(
            meta.is_file() && crate::store::valid_path(name),
            "invalid package entry {name}"
        );
        *remaining = remaining
            .checked_sub(meta.len())
            .context("package layer exceeds 1 GiB")?;
        if meta.permissions().mode() & 0o111 != 0 {
            exec.insert(name.to_owned());
        }
        files.insert(name.to_owned(), fs::read(path)?);
    }
    Ok(())
}

/// Freeze locally installed dependencies into an offline runtime using the program store.
pub fn bundle(base: &Path, packages: &Path, destination: &Path) -> Result<()> {
    let mut env: Environment = serde_json::from_slice(&fs::read(base.join("environment.json"))?)?;
    ensure!(
        matches!(env.architecture.as_str(), "arm64" | "amd64"),
        "invalid architecture"
    );
    let shim = format!("task-{}", env.architecture);
    let guest = fs::read(base.join(&shim))?;
    ensure!(
        !guest.is_empty() && oci::hash(&guest) == env.shim_digest,
        "invalid guest digest"
    );
    let parent = destination.parent().context("missing destination parent")?;
    fs::create_dir_all(parent)?;
    ensure!(!destination.try_exists()?, "destination already exists");
    let staging = tempfile::tempdir_in(parent)?;
    let release = staging.path().join("release");
    fs::create_dir(&release)?;
    ensure!(
        packages.symlink_metadata()?.is_dir(),
        "invalid package directory"
    );
    let mut files = crate::store::Files::new();
    let mut exec = BTreeSet::new();
    let mut remaining = 1 << 30;
    collect_packages(packages, packages, &mut files, &mut exec, &mut remaining)?;
    ensure!(!files.is_empty(), "empty package layer");
    let store = crate::store::Store::open(staging.path(), "environment", 1 << 30)?;
    let runtime = &env.runtime.digest;
    store.base(&base.join("runtime.tar"), runtime, &env.architecture)?;
    let (id, _) = store.compose(runtime, files, &exec)?;
    store.export(&id, &env.architecture, &release.join("runtime.tar"))?;
    if let Some(builder) = &mut env.builder {
        if builder.digest == *runtime {
            builder.digest = id.clone();
        } else {
            let path = release.join("builder.tar");
            fs::copy(base.join("builder.tar"), &path)?;
            oci::archive(&path, &builder.digest, &env.architecture)?;
        }
    }
    env.runtime.digest = id;
    fs::write(release.join(&shim), guest)?;
    fs::set_permissions(release.join(shim), fs::Permissions::from_mode(0o555))?;
    fs::write(release.join("environment.json"), serde_json::to_vec(&env)?)?;
    fs::rename(release, destination)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::fixture;
    use serde_json::json;

    fn kit(root: &Path) -> Result<String> {
        let (store, id) = fixture(root)?;
        store.export(&id, "arm64", &root.join("runtime.tar"))?;
        fs::write(root.join("task-arm64"), b"guest")?;
        let image = json!({"digest":id,"packages":[]});
        fs::write(
            root.join("environment.json"),
            serde_json::to_vec(&json!({
                "architecture":"arm64","shim_digest":oci::hash(b"guest"),
                "runtime":image,"builder":image
            }))?,
        )?;
        fs::create_dir(root.join("packages"))?;
        fs::write(root.join("packages/installed.py"), b"answer = 42")?;
        Ok(id)
    }

    #[test]
    fn repeatable_offline_sdk_and_atomic_publication() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let root = temp.path();
        let id = kit(root)?;
        let packages = root.join("packages");
        let out = root.join("out");
        bundle(root, &packages, &out)?;
        let env: Environment = serde_json::from_slice(&fs::read(out.join("environment.json"))?)?;
        assert_ne!(env.runtime.digest, id);
        assert_eq!(env.builder.unwrap().digest, env.runtime.digest);
        assert_eq!(fs::read(out.join("task-arm64"))?, b"guest");
        let raw = fs::read(out.join("runtime.tar"))?;
        assert!(raw.windows(16).any(|w| w == b"src/installed.py"));
        assert!(bundle(root, &packages, &out).is_err());
        bundle(root, &packages, &root.join("again"))?;
        assert_eq!(raw, fs::read(root.join("again/runtime.tar"))?);
        bundle(&out, &packages, &root.join("roundtrip"))?;
        symlink(root.join("environment.json"), packages.join("invalid"))?;
        assert!(bundle(root, &packages, &root.join("bad")).is_err());
        assert!(!root.join("bad").exists());
        fs::remove_file(packages.join("invalid"))?;
        fs::write(root.join("task-arm64"), b"wrong")?;
        assert!(bundle(root, &packages, &root.join("bad")).is_err());
        assert!(!root.join("bad").exists());
        Ok(())
    }

    #[test]
    fn invalid_archives_are_never_published() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let root = temp.path();
        let id = kit(root)?;
        let image = root.join("runtime.tar");
        let raw = fs::read(&image)?;
        let target = crate::store::Store::open(root, "target", 1 << 20)?;
        assert!(target.base(&image, &id, "amd64").is_err());
        assert!(target.base(&image, &oci::hash(b"wrong"), "arm64").is_err());
        for defect in ["missing", "duplicate", "path"] {
            let mut out = tar::Builder::new(fs::File::create(&image)?);
            for entry in tar::Archive::new(raw.as_slice()).entries()? {
                let mut entry = entry?;
                if defect == "missing"
                    && entry
                        .path()?
                        .ends_with(oci::digest_hex(&oci::hash(b"payload"))?)
                {
                    continue;
                }
                out.append(&entry.header().clone(), &mut entry)?;
            }
            if defect != "missing" {
                let mut header = tar::Header::new_gnu();
                let name = if defect == "path" {
                    b"../outside"
                } else {
                    b"index.json"
                };
                header.as_mut_bytes()[..name.len()].copy_from_slice(name);
                header.set_size(0);
                header.set_cksum();
                out.append(&header, std::io::empty())?;
            }
            out.into_inner()?.sync_all()?;
            assert!(target.base(&image, &id, "arm64").is_err(), "{defect}");
            assert!(!target.pin(&id)?.exists());
            assert!(!root.join("outside").exists());
        }
        Ok(())
    }
}
