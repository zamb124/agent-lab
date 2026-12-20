//! Prepare a directory source for the guest's native Cargo.
use super::{Checksum, Dependencies, Files, MAX_PACKAGES, Package};
use anyhow::{Context, Result, ensure};
use serde::Deserialize;

#[derive(Deserialize)]
struct Lock {
    version: u8,
    package: Vec<Crate>,
}
#[derive(Deserialize)]
struct Crate {
    name: String,
    version: String,
    source: Option<String>,
    checksum: Option<String>,
}

// The shell receives no source text from the lock. Only already verified
// archives are visible in this reserved directory inside the build VM.
const INSTALL: &str = r#"mkdir vendor
for file in crate-archives/*.crate; do
    name=${file##*/}
    dir=vendor/${name%.crate}
    mkdir "$dir"
    tar -xzf "$file" -C "$dir" --strip-components=1
    cp "${file%.crate}.json" "$dir/.cargo-checksum.json"
    rm "$file"
done"#;

pub(super) fn install(files: &mut Files, deps: &mut Dependencies) -> Result<Vec<String>> {
    ensure!(files.contains_key("Cargo.toml"), "missing Cargo.toml");
    let lock: Lock = toml::from_str(std::str::from_utf8(
        files.get("Cargo.lock").context("missing Cargo.lock")?,
    )?)?;
    ensure!(
        matches!(lock.version, 3 | 4) && lock.package.len() <= MAX_PACKAGES + 1,
        "unsupported Cargo.lock version or size"
    );
    let mut count = 0;
    for item in lock.package {
        let Some(source) = item.source else { continue };
        ensure!(
            source == "registry+https://github.com/rust-lang/crates.io-index",
            "expected crates.io source for {}",
            item.name
        );
        ensure!(
            !item.name.is_empty()
                && item.name.len() <= 64
                && item
                    .name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_')),
            "invalid crate name"
        );
        ensure!(
            !item.version.is_empty()
                && item
                    .version
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'+')),
            "invalid crate version"
        );
        let checksum = item.checksum.context("missing crate checksum")?;
        ensure!(sandbox_protocol::hex(&checksum), "invalid crate checksum");
        let stem = format!("{}-{}", item.name, item.version);
        let base = format!("crate-archives/{stem}");
        let url = format!("https://static.crates.io/crates/{}/{stem}.crate", item.name);
        let data = serde_json::to_vec(&serde_json::json!({"package":checksum,"files":{}}))?;
        files.insert(format!("{base}.json"), data);
        ensure!(
            deps.insert(
                format!("{base}.crate"),
                Package {
                    url,
                    checksum: Checksum::Sha256(checksum),
                    size: None
                }
            )
            .is_none(),
            "duplicate crate {stem}"
        );
        count += 1;
    }
    ensure!(count > 0, "no registry crates in lock");
    ensure!(
        !files.contains_key(".cargo/config") && !files.contains_key(".cargo/config.toml"),
        "Cargo.lock installation owns .cargo/config.toml"
    );
    files.insert(
        ".cargo/config.toml".into(),
        br#"[source.crates-io]
replace-with = "vendored"
[source.vendored]
directory = "vendor"
[net]
offline = true
"#
        .to_vec(),
    );
    Ok(vec!["sh".into(), "-ec".into(), INSTALL.into()])
}
