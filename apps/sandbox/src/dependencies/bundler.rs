//! Stage the exact RubyGems archives. Only the guest evaluates the Gemfile.
use super::{Checksum, Dependencies, MAX_PACKAGES, Package};
use anyhow::{Context, Result, bail, ensure};
use std::collections::BTreeSet;

fn archive(spec: &str) -> Result<String> {
    let (name, version) = spec
        .strip_suffix(')')
        .and_then(|s| s.split_once(" ("))
        .context("expected a locked gem name and version")?;
    for field in [name, version] {
        ensure!(
            !field.is_empty()
                && field.len() <= 200
                && field
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.')),
            "invalid RubyGems coordinate"
        );
    }
    Ok(format!("{name}-{version}.gem"))
}

pub(super) fn install(raw: &[u8], deps: &mut Dependencies) -> Result<Vec<String>> {
    let mut entries = BTreeSet::new();
    let mut sections = BTreeSet::new();
    let mut section = "";
    let mut registry = false;
    let mut specs = false;
    let mut verified = 0;
    for line in std::str::from_utf8(raw)?.lines().filter(|s| !s.is_empty()) {
        if !line.starts_with(' ') {
            ensure!(
                matches!(
                    line,
                    "GEM"
                        | "CHECKSUMS"
                        | "PLATFORMS"
                        | "DEPENDENCIES"
                        | "RUBY VERSION"
                        | "BUNDLED WITH"
                ) && sections.insert(line),
                "unexpected Bundler section"
            );
            section = line;
        } else if section == "GEM" {
            match line {
                "  remote: https://rubygems.org/" if !registry => registry = true,
                "  specs:" if registry && !specs => specs = true,
                _ if specs && line.starts_with("      ") => continue,
                _ if specs && line.starts_with("    ") => {
                    ensure!(
                        entries.len() < MAX_PACKAGES && entries.insert(archive(&line[4..])?),
                        "duplicate or excessive gems"
                    );
                }
                _ => bail!("expected a single RubyGems source"),
            }
        } else if section == "CHECKSUMS" {
            let (spec, digest) = line
                .strip_prefix("  ")
                .and_then(|s| s.split_once(" sha256="))
                .context("expected SHA-256 for every gem")?;
            let filename = archive(spec)?;
            ensure!(
                sandbox_protocol::hex(digest) && entries.remove(&filename),
                "invalid or unexpected checksum for {filename}"
            );
            deps.insert(
                format!("vendor/cache/{filename}"),
                Package {
                    url: format!("https://rubygems.org/gems/{filename}"),
                    checksum: Checksum::Sha256(digest.to_owned()),
                    size: None,
                },
            );
            verified += 1;
        }
    }
    ensure!(
        verified > 0 && entries.is_empty(),
        "missing gem checksums, run bundle lock --add-checksums"
    );
    Ok([
        "env",
        "BUNDLE_IGNORE_CONFIG=true",
        "BUNDLE_DISABLE_VERSION_CHECK=true",
        "BUNDLE_VERSION=system",
        "BUNDLE_PATH=vendor/bundle",
        "BUNDLE_FROZEN=true",
        "bundle",
        "install",
        "--local",
        "--standalone",
        "--no-cache",
    ]
    .map(String::from)
    .to_vec())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_gem_has_one_verified_registry_archive() -> Result<()> {
        let raw = format!(
            "GEM\n  remote: https://rubygems.org/\n  specs:\n    demo (1.0)\n      lib\n    lib (2.0)\n\nCHECKSUMS\n  demo (1.0) sha256={}\n  lib (2.0) sha256={}",
            "a".repeat(64),
            "b".repeat(64)
        );
        let mut deps = Dependencies::new();
        let command = install(raw.as_bytes(), &mut deps)?;
        assert!(command.iter().any(|s| s == "--local"));
        assert_eq!(deps.len(), 2);
        assert_eq!(
            deps["vendor/cache/lib-2.0.gem"].url,
            "https://rubygems.org/gems/lib-2.0.gem"
        );
        for bad in [
            raw.replace("rubygems.org", "example.com"),
            raw.replace("demo", "../demo"),
            raw.replace("lib (2.0) sha256=", "lib (3.0) sha256="),
            raw.replace("sha256=", "sha1="),
            raw.replace(&"b".repeat(64), "1234"),
            raw.replace("CHECKSUMS", "PATH"),
            raw.replace("GEM\n", "GIT\n"),
            raw.lines().take(9).collect::<Vec<_>>().join("\n"),
            format!("{raw}\n  lib (2.0) sha256={}", "b".repeat(64)),
        ] {
            assert!(install(bad.as_bytes(), &mut Dependencies::new()).is_err());
        }
        Ok(())
    }
}
