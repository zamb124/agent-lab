use crate::process;
use anyhow::{Context, Result, ensure};
use base64::{Engine, prelude::BASE64_STANDARD};
use rustix::fs::{Dir, Mode, OFlags, openat};
use sandbox_protocol::{PROJECT_BYTES, PROJECT_FILES, output_path, valid_path};
use serde_json::{Map, Value, json};
use std::{
    fs::{self, File},
    io::{self, Read},
    os::unix::fs::PermissionsExt,
    path::Path,
};

fn open_file(root: &Path, name: &str) -> Result<File> {
    ensure!(valid_path(name), "invalid output path");
    // Anchor each lookup to its open parent even if a build process renames a directory.
    let mut file = File::open(root)?;
    let mut parts = name.split('/').peekable();
    while let Some(part) = parts.next() {
        let mut flags = OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC;
        if parts.peek().is_some() {
            flags |= OFlags::DIRECTORY;
        }
        file = openat(&file, part, flags, Mode::empty())?.into();
    }
    Ok(file)
}

pub fn prefetch(root: &Path, name: &str) -> Result<()> {
    let file = open_file(root, name)?;
    ensure!(file.metadata()?.is_file(), "expected a regular file");
    io::copy(&mut file.take(8 << 20), &mut io::sink())?;
    Ok(())
}

fn copy_sources(root: &Path, work: &Path, inputs: Vec<String>) -> Result<()> {
    ensure!(inputs.len() <= PROJECT_FILES, "too many build inputs");
    let mut remaining = PROJECT_BYTES as u64;
    for name in inputs {
        let mut source = open_file(root, &name)?;
        let meta = source.metadata()?;
        ensure!(
            meta.is_file() && meta.len() <= remaining,
            "invalid build input {name}"
        );
        remaining -= meta.len();
        let path = work.join(&name);
        fs::create_dir_all(path.parent().context("missing input parent")?)?;
        let mut target = File::create_new(&path)?;
        ensure!(
            io::copy(&mut source, &mut target)? == meta.len(),
            "incomplete build input {name}"
        );
        if meta.permissions().mode() & 0o111 != 0 {
            target.set_permissions(fs::Permissions::from_mode(0o755))?;
        }
    }
    Ok(())
}

pub async fn run(
    root: &Path,
    inputs: Vec<String>,
    steps: Vec<Vec<String>>,
    outputs: Vec<String>,
) -> Result<Value> {
    ensure!(
        !steps.is_empty() && !outputs.is_empty() && outputs.len() <= PROJECT_FILES,
        "build requires steps and outputs"
    );
    let tmp = tempfile::tempdir()?;
    copy_sources(root, tmp.path(), inputs)?;
    for (index, argv) in steps.iter().enumerate() {
        let mut cmd = process::command(argv)?;
        cmd.current_dir(tmp.path())
            .env("HOME", tmp.path())
            .env("TMPDIR", std::env::temp_dir());
        process::run(cmd, None, process::InputStream::Closed, 0, crate::LIMIT)
            .await
            .map_err(|err| anyhow::anyhow!("step {}: {err:#}", index + 1))?;
    }
    let mut files = Map::new();
    let mut executables = Vec::new();
    let mut remaining = PROJECT_BYTES;
    let mut entries = 0;
    for output in outputs {
        let root = output_path(&output);
        let before = files.len();
        let mut pending = vec![root.to_owned()];
        while let Some(name) = pending.pop() {
            let file = open_file(tmp.path(), &name)?;
            let meta = file.metadata()?;
            if name == root {
                ensure!(
                    meta.is_dir() == output.ends_with('/'),
                    "output type mismatch: {output}"
                );
            }
            if meta.is_dir() {
                for entry in Dir::read_from(&file)? {
                    let entry = entry?;
                    let part = entry.file_name().to_str()?;
                    if matches!(part, "." | "..") {
                        continue;
                    }
                    entries += 1;
                    ensure!(entries <= PROJECT_FILES * 2, "too many output entries");
                    pending.push(format!("{name}/{part}"));
                }
                continue;
            }
            ensure!(meta.is_file(), "expected a regular file");
            ensure!(
                files.len() < PROJECT_FILES && !files.contains_key(&name),
                "too many or duplicate build outputs"
            );
            ensure!(
                meta.len() <= remaining as u64,
                "build output limit exceeded"
            );
            let mut data = Vec::new();
            file.take(remaining as u64 + 1).read_to_end(&mut data)?;
            remaining = remaining
                .checked_sub(data.len())
                .ok_or_else(|| anyhow::anyhow!("build output limit exceeded"))?;
            if meta.permissions().mode() & 0o111 != 0 {
                executables.push(name.clone());
            }
            files.insert(name, Value::String(BASE64_STANDARD.encode(data)));
        }
        ensure!(files.len() > before, "empty build output: {output}");
    }
    Ok(json!({"files":files,"executables":executables}))
}
