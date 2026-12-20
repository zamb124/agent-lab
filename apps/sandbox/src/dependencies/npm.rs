//! Preserve npm's dependency tree and replace only its tarball locations for offline CI.
use super::{Checksum, Dependencies, MAX_PACKAGES, Package};
use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::Value;
use sha2::{Digest, Sha256};

fn matches_target(entry: &Value, field: &str, target: &str) -> Result<bool> {
    let Some(values) = entry.get(field) else {
        return Ok(true);
    };
    let values = values.as_array().context("invalid npm target list")?;
    let mut positive = false;
    let mut matched = false;
    for item in values {
        let value = item.as_str().context("invalid npm target")?;
        if let Some(banned) = value.strip_prefix('!') {
            if banned == target {
                return Ok(false);
            }
        } else {
            positive = true;
            matched |= value == target || value == "any";
        }
    }
    Ok(!positive || matched)
}

pub(super) fn install(
    raw: &mut Vec<u8>,
    arch: &str,
    deps: &mut Dependencies,
) -> Result<Vec<String>> {
    let mut lock: Value = serde_json::from_slice(raw)?;
    ensure!(
        lock["lockfileVersion"] == 3,
        "expected npm lockfileVersion 3"
    );
    let packages = lock["packages"]
        .as_object_mut()
        .context("missing packages")?;
    ensure!(
        packages.contains_key("") && packages.len() <= MAX_PACKAGES + 1,
        "invalid npm package count or missing root"
    );
    let cpu = match arch {
        "amd64" => "x64",
        "arm64" => "arm64",
        _ => anyhow::bail!("unsupported npm architecture"),
    };
    for (location, entry) in packages {
        if location.is_empty() {
            continue;
        }
        ensure!(
            location.starts_with("node_modules/")
                && sandbox_protocol::valid_path(location)
                && entry.get("link").is_none(),
            "expected registry package at {location}"
        );
        let url = entry["resolved"]
            .as_str()
            .with_context(|| format!("missing resolved URL for {location}"))?;
        ensure!(
            url.starts_with("https://registry.npmjs.org/") && url.ends_with(".tgz"),
            "expected npm registry tarball at {location}"
        );
        super::registry_url(url)?;
        let integrity = entry["integrity"]
            .as_str()
            .and_then(|s| s.strip_prefix("sha512-"))
            .with_context(|| format!("expected SHA-512 integrity for {location}"))?;
        ensure!(integrity.len() == 88, "invalid SHA-512 for {location}");
        let digest: [u8; 64] = STANDARD
            .decode(integrity)?
            .try_into()
            .map_err(|_| anyhow::anyhow!("invalid SHA-512 for {location}"))?;
        let path = format!("npm-archives/{:x}.tgz", Sha256::digest(url.as_bytes()));
        if matches_target(entry, "os", "linux")?
            && matches_target(entry, "cpu", cpu)?
            && matches_target(entry, "libc", "glibc")?
        {
            let package = Package {
                url: url.to_owned(),
                checksum: Checksum::Sha512(digest),
                size: None,
            };
            if let Some(old) = deps.get(&path) {
                ensure!(old == &package, "conflicting npm integrity for {location}");
            } else {
                deps.insert(path.clone(), package);
            }
        } else {
            ensure!(
                entry["optional"] == true,
                "incompatible required npm package {location}"
            );
        }
        entry["resolved"] = Value::String(format!("file:{path}"));
    }
    *raw = serde_json::to_vec(&lock)?;
    Ok([
        "npm",
        "ci",
        "--offline",
        "--no-audit",
        "--no-fund",
        "--no-bin-links",
        "--update-notifier=false",
    ]
    .map(String::from)
    .to_vec())
}
