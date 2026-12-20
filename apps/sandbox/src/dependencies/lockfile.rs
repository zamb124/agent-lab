use super::{Dependencies, Files, bundler, cargo, npm, uv};
use anyhow::{Context, Result, ensure};
use pep508_rs::PackageName;
use serde::Deserialize;

#[derive(Deserialize)]
#[serde(tag = "file", deny_unknown_fields)]
pub(crate) enum Lockfile {
    #[serde(rename = "uv.lock")]
    Uv { roots: Vec<PackageName> },
    #[serde(rename = "package-lock.json")]
    Npm {},
    #[serde(rename = "Cargo.lock")]
    Cargo {},
    #[serde(rename = "Gemfile.lock")]
    Bundler {},
}

impl Lockfile {
    pub(crate) fn prepare(
        self,
        language: &str,
        arch: &str,
        files: &mut Files,
        deps: &mut Dependencies,
    ) -> Result<Vec<String>> {
        let (name, env, dirs): (_, _, &[&str]) = match &self {
            Self::Uv { .. } => ("uv.lock", "python", &["wheels", "vendor"]),
            Self::Npm {} => (
                "package-lock.json",
                "node",
                &["npm-archives", "node_modules"],
            ),
            Self::Bundler {} => ("Gemfile.lock", "ruby", &["vendor"]),
            Self::Cargo {} => ("Cargo.lock", "rust", &["crate-archives", "vendor"]),
        };
        ensure!(language == env, "{name} requires a {env} project");
        for path in files.keys().chain(deps.keys()) {
            ensure!(
                !dirs.contains(&path.split('/').next().unwrap_or_default()),
                "{name} reserves path {path}"
            );
        }
        let missing = || format!("missing {name} in project root");
        let step = match self {
            Self::Uv { roots } => {
                uv::install(files.get(name).with_context(missing)?, arch, &roots, deps)
            }
            Self::Npm {} => {
                ensure!(files.contains_key("package.json"), "missing package.json");
                npm::install(files.get_mut(name).with_context(missing)?, arch, deps)
            }
            Self::Bundler {} => {
                ensure!(files.contains_key("Gemfile"), "missing Gemfile");
                bundler::install(files.get(name).with_context(missing)?, deps)
            }
            Self::Cargo {} => cargo::install(files, deps),
        };
        step.map_err(|e| anyhow::anyhow!("{name}: {e}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use base64::{Engine, engine::general_purpose::STANDARD};
    use serde_json::json;
    use sha2::{Digest, Sha512};

    #[test]
    fn lockfiles_are_bound_to_language_and_reserved_paths() {
        for raw in [
            r#"file="unknown""#,
            "file='Cargo.lock'\nroots=['demo']",
            "file='package-lock.json'\nroots=[]",
            "file='uv.lock'",
        ] {
            assert!(toml::from_str::<Lockfile>(raw).is_err());
        }
        for (language, path) in [
            ("rust", "index.js"),
            ("node", "node_modules/a"),
            ("node", "npm-archives/a.tgz"),
        ] {
            let mut files = Files::from([
                ("package.json".into(), vec![]),
                (
                    "package-lock.json".into(),
                    br#"{"lockfileVersion":3,"packages":{"":{}}}"#.to_vec(),
                ),
                (path.into(), vec![]),
            ]);
            assert!(
                Lockfile::Npm {}
                    .prepare(language, "amd64", &mut files, &mut Dependencies::new())
                    .is_err()
            );
        }
    }

    #[test]
    fn npm_verifies_shared_tarballs_and_filters_optional_targets() -> Result<()> {
        let digest = STANDARD.encode(Sha512::digest(b"pkg"));
        let package = json!({"resolved":"https://registry.npmjs.org/a/-/a.tgz","integrity":format!("sha512-{digest}")});
        let mut other = package.clone();
        other["cpu"] = json!(["!arm64"]);
        other["optional"] = json!(true);
        other["resolved"] = json!("https://registry.npmjs.org/b/-/b.tgz");
        let mut lock = json!({"lockfileVersion":3,"packages":{
            "":{}, "node_modules/a":package, "node_modules/b/node_modules/a":package, "node_modules/b":other
        }});
        let mut deps = Dependencies::new();
        let mut raw = serde_json::to_vec(&lock)?;
        npm::install(&mut raw, "arm64", &mut deps)?;
        assert_eq!(deps.len(), 1);
        let (name, pkg) = deps.first_key_value().unwrap();
        pkg.checksum.verify(b"pkg")?;
        assert!(pkg.checksum.verify(b"corrupt").is_err());
        let result: serde_json::Value = serde_json::from_slice(&raw)?;
        assert_eq!(
            result["packages"]["node_modules/a"]["resolved"],
            format!("file:{name}")
        );
        for (key, value) in [
            ("resolved", json!("https://example.org/a.tgz")),
            ("integrity", json!("sha512-invalid")),
            (
                "integrity",
                json!(format!("sha512-{}", STANDARD.encode([1; 64]))),
            ),
            ("link", json!(true)),
            ("os", json!(["darwin"])),
        ] {
            let mut bad = lock.clone();
            bad["packages"]["node_modules/a"][key] = value;
            assert!(
                npm::install(
                    &mut serde_json::to_vec(&bad)?,
                    "arm64",
                    &mut Dependencies::new()
                )
                .is_err()
            );
        }
        lock["packages"]["node_modules/../bad"] = package;
        assert!(
            npm::install(
                &mut serde_json::to_vec(&lock)?,
                "arm64",
                &mut Dependencies::new()
            )
            .is_err()
        );
        Ok(())
    }

    #[test]
    fn cargo_accepts_only_pinned_registry_crates() -> Result<()> {
        let lock = format!(
            r#"version=4
[[package]]
name="demo"
version="1.0.0"
source="registry+https://github.com/rust-lang/crates.io-index"
checksum="{}"
"#,
            "a".repeat(64)
        );
        let prepare = |text: String| {
            let mut files = Files::from([
                ("Cargo.toml".into(), vec![]),
                ("Cargo.lock".into(), text.into_bytes()),
            ]);
            let mut deps = Dependencies::new();
            Lockfile::Cargo {}.prepare("rust", "arm64", &mut files, &mut deps)?;
            Ok::<_, anyhow::Error>(deps)
        };
        let deps = prepare(lock.clone())?;
        assert_eq!(
            deps["crate-archives/demo-1.0.0.crate"].url,
            "https://static.crates.io/crates/demo/demo-1.0.0.crate"
        );
        for invalid in [
            lock.replace("demo", "../demo"),
            lock.replace("github.com", "example.org"),
            lock.replace("checksum", "missing"),
            lock.replace(&"a".repeat(64), "bad"),
            lock.replace("version=4", "version=2"),
        ] {
            assert!(prepare(invalid).is_err());
        }
        Ok(())
    }
}
