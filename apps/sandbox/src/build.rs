use crate::{
    dependencies::{self, Dependencies},
    meter::Meter,
    node::Worker,
    registry::{Program, identity},
    release::{Environment, Image},
    store::{Files, snapshot, validate_layout},
};
use anyhow::{Context, Result, bail, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use sandbox_protocol::{MESSAGE, hash, output_path};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::PathBuf,
};

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields, default)]
struct Packages {
    dependencies: Dependencies,
    executables: Vec<String>,
    apt: Vec<String>,
}
#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields, default)]
struct Build {
    lock: Option<dependencies::Lockfile>,
    executables: Vec<String>,
    dependencies: Dependencies,
    apt: Vec<String>,
    steps: Vec<Vec<String>>,
    outputs: Vec<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Recipe {
    language: Option<String>,
    #[serde(default)]
    runtime: Packages,
    #[serde(default)]
    build: Build,
    invoke: Invoke,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Invoke {
    kind: String,
    argv: Vec<String>,
    input: Option<String>,
    output: Option<String>,
    #[serde(default)]
    bootstrap: bool,
    cpu_seconds: Option<u64>,
    output_bytes: Option<u64>,
    listen_port: Option<std::num::NonZeroU16>,
}
#[derive(Serialize)]
struct Cli<'a> {
    bootstrap: bool,
    cpu_seconds: u64,
    output_bytes: u64,
    kind: &'static str,
    argv: &'a [String],
    input: &'a str,
    output: &'a str,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Artifact {
    files: BTreeMap<String, String>,
    executables: BTreeSet<String>,
}

impl Build {
    fn artifacts(&self, raw: &[u8]) -> Result<(Files, BTreeSet<String>)> {
        let artifact: Artifact = serde_json::from_slice(raw)?;
        ensure!(
            artifact
                .executables
                .iter()
                .all(|name| artifact.files.contains_key(name)),
            "unexpected executable"
        );
        let declared: BTreeSet<&str> = self.outputs.iter().map(String::as_str).collect();
        let mut present = BTreeSet::new();
        let mut files = Files::new();
        for (name, value) in artifact.files {
            let owner = std::iter::once(name.as_str())
                .chain(name.match_indices('/').map(|(index, _)| &name[..=index]))
                .find_map(|key| declared.get(key))
                .context("unexpected build output")?;
            present.insert(*owner);
            files.insert(name, STANDARD.decode(value)?);
        }
        ensure!(declared == present, "missing build output");
        validate_layout(files.iter().map(|(path, data)| (path, data.len())))?;
        Ok((files, artifact.executables))
    }
}

fn packages(image: &Image, list: &[String]) -> Result<()> {
    ensure!(
        list.len() <= 64 && list.iter().all(|p| image.packages.contains(p)),
        "unresolved package requirements"
    );
    Ok(())
}
fn command(items: &[String]) -> bool {
    !items.is_empty()
        && items
            .iter()
            .all(|s| !s.trim().is_empty() && !s.contains('\0'))
}
impl Invoke {
    fn task(&self, function: bool) -> Result<String> {
        ensure!(command(&self.argv), "invalid invoke.argv");
        match (self.kind.as_str(), self.listen_port) {
            ("cli", None) => {
                let input = self.input.as_deref().unwrap_or("argv_text");
                let output = self.output.as_deref().unwrap_or("json");
                ensure!(
                    matches!(input, "stdin_json" | "argv_text")
                        && matches!(output, "text" | "json"),
                    "invalid CLI protocol"
                );
                ensure!(
                    if function {
                        input == "stdin_json" && output == "json"
                    } else {
                        !self.bootstrap
                    },
                    "invalid bootstrap"
                );
                let cpu_seconds = self.cpu_seconds.unwrap_or(120);
                let output_bytes = self.output_bytes.unwrap_or(MESSAGE as u64);
                ensure!(
                    cpu_seconds > 0 && output_bytes > 0,
                    "invalid runtime limits"
                );
                Ok(serde_json::to_string(&Cli {
                    bootstrap: self.bootstrap,
                    cpu_seconds,
                    output_bytes,
                    kind: "cli",
                    argv: &self.argv,
                    input,
                    output: if function { "sdk" } else { output },
                })?)
            }
            ("a2a", Some(port))
                if !function
                    && !self.bootstrap
                    && self.input.is_none()
                    && self.output.is_none() =>
            {
                Ok(format!(
                    r#"{{"kind":"a2a","argv":{},"listen_port":{port}}}"#,
                    serde_json::to_string(&self.argv)?
                ))
            }
            _ => bail!("expected explicit CLI or A2A program"),
        }
    }
}

pub struct Plan {
    pub record: Program,
    root: PathBuf,
    files: Files,
    dependencies: Dependencies,
    executables: BTreeSet<String>,
    build: Build,
    task: String,
    source_map: Option<serde_json::Value>,
    shim: Vec<u8>,
}
impl Plan {
    pub fn new(
        root: PathBuf,
        company: String,
        language: &str,
        mut files: Files,
        function: bool,
    ) -> Result<Self> {
        ensure!(
            !language.is_empty()
                && language
                    .bytes()
                    .all(|c| c.is_ascii_lowercase() || c == b'-' || c.is_ascii_digit()),
            "invalid environment"
        );
        let root = root.join(language);
        let env: Environment = serde_json::from_slice(&fs::read(root.join("environment.json"))?)?;
        ensure!(
            matches!(env.architecture.as_str(), "amd64" | "arm64"),
            "invalid architecture"
        );
        let shim = fs::read(root.join(format!("task-{}", env.architecture)))?;
        ensure!(
            !shim.is_empty() && hash(&shim) == env.shim_digest,
            "invalid guest digest"
        );
        let source_digest = snapshot(&files)?;
        let source_map = if function {
            let bytes = files
                .remove(crate::diagnostic::MAP)
                .context("missing SDK source map")?;
            Some(serde_json::from_slice(&bytes)?)
        } else {
            None
        };
        let raw = files.get("sandbox.toml").context("sandbox.toml required")?;
        let recipe: Recipe = toml::from_str(std::str::from_utf8(raw)?)?;
        ensure!(
            recipe.language.as_ref().is_none_or(|v| v == language),
            "conflicting language"
        );
        let mut build = recipe.build;
        if let Some(lock) = build.lock.take() {
            ensure!(!function, "SDK inputs are immutable");
            let install = lock.prepare(
                language,
                &env.architecture,
                &mut files,
                &mut build.dependencies,
            )?;
            build.steps.insert(0, install);
        }
        let dependencies = recipe.runtime.dependencies;
        ensure!(
            !function
                || (dependencies.is_empty()
                    && build.dependencies.is_empty()
                    && build.executables.is_empty()
                    && recipe.runtime.executables.is_empty()),
            "SDK inputs are immutable"
        );
        ensure!(
            !build.steps.is_empty() || build.dependencies.is_empty(),
            "build.dependencies require build steps"
        );
        dependencies::validate(&build.dependencies, &files)?;
        if build.steps.is_empty() {
            dependencies::validate(&dependencies, &files)?;
        } else {
            let roots: Files = build
                .outputs
                .iter()
                .map(|path| (output_path(path).to_owned(), Vec::new()))
                .collect();
            ensure!(roots.len() == build.outputs.len(), "duplicate build output");
            validate_layout(roots.keys().map(|path| (path, 0)))?;
            dependencies::validate(&dependencies, &roots)?;
        }
        files.remove("sandbox.toml");
        let (phase, names, inputs) = if build.steps.is_empty() {
            ensure!(
                build.executables.is_empty(),
                "build.executables require build steps"
            );
            ("runtime", &recipe.runtime.executables, &dependencies)
        } else {
            ensure!(
                recipe.runtime.executables.is_empty(),
                "built executables inherit permissions from build outputs"
            );
            ("build", &build.executables, &build.dependencies)
        };
        let executables: BTreeSet<_> = names.iter().cloned().collect();
        ensure!(
            executables.len() == names.len(),
            "duplicate {phase}.executables"
        );
        for name in &executables {
            ensure!(
                files.contains_key(name) || inputs.contains_key(name),
                "missing {phase} executable: {name}"
            );
        }
        ensure!(
            build.steps.is_empty() == build.outputs.is_empty()
                && build.steps.len() <= 64
                && build.steps.iter().all(|v| command(v)),
            "invalid build steps"
        );
        packages(&env.runtime, &recipe.runtime.apt)?;
        packages(
            if build.steps.is_empty() {
                &env.runtime
            } else {
                env.builder.as_ref().context("builder required")?
            },
            &build.apt,
        )?;
        let task = recipe.invoke.task(function)?;
        let mut record = Program {
            company_id: company,
            source_digest,
            is_function: function,
            architecture: env.architecture,
            runtime_digest: env.runtime.digest,
            builder_digest: env.builder.map(|i| i.digest),
            shim_digest: env.shim_digest,
            image_bytes: 0,
            manifest_digest: String::new(),
            build_key: String::new(),
            program_id: String::new(),
        };
        record.build_key = record.key(&task)?;
        record.program_id = identity(&record.company_id, &record.build_key)?;
        Ok(Self {
            root,
            record,
            files,
            dependencies,
            executables,
            build,
            task,
            source_map,
            shim,
        })
    }

    fn compose(
        &self,
        worker: &Worker,
        digest: &str,
        task: &str,
        mut files: Files,
        mut exec: BTreeSet<String>,
    ) -> Result<(String, u64)> {
        ensure!(task.len() <= MESSAGE, "oversized task");
        let archive = if digest == self.record.runtime_digest {
            "runtime.tar"
        } else {
            "builder.tar"
        };
        worker
            .store
            .base(&self.root.join(archive), digest, &self.record.architecture)?;
        files.insert(".linnex-task.json".into(), task.as_bytes().to_vec());
        files.insert(".linnex-shim".into(), self.shim.clone());
        exec.insert(".linnex-shim".into());
        worker.store.compose_program(
            digest,
            files,
            &exec,
            self.source_map
                .as_ref()
                .filter(|_| digest == self.record.runtime_digest),
        )
    }
    pub async fn deploy(mut self, worker: &Worker, meter: &Meter<'_>) -> Result<Program> {
        let registry = &meter.engine.registry;
        registry
            .fetch(
                std::mem::take(&mut self.build.dependencies),
                &mut self.files,
            )
            .await?;
        let mut exec = std::mem::take(&mut self.executables);
        if !self.build.steps.is_empty() {
            let owner = worker.clone();
            let (plan, digest) = tokio::task::spawn_blocking(move || {
                let source = std::mem::take(&mut self.files);
                let task = serde_json::to_string(&serde_json::json!({
                    "kind": "build", "inputs": source.keys().collect::<Vec<_>>(),
                    "steps": self.build.steps, "outputs": self.build.outputs
                }))?;
                let builder = self
                    .record
                    .builder_digest
                    .as_deref()
                    .context("missing builder")?;
                let (digest, _) = self.compose(&owner, builder, &task, source, exec)?;
                Ok::<_, anyhow::Error>((self, digest))
            })
            .await??;
            self = plan;
            let attempt = worker.reserve(&digest, true).await?;
            let raw = meter.assign("build", attempt.execute(b"{}", ())).await?;
            (self.files, exec) = self.build.artifacts(&raw)?;
            // Only a build can change the file sizes checked by Plan::new.
            dependencies::validate(&self.dependencies, &self.files)?;
        }
        if !self.dependencies.is_empty() {
            registry
                .fetch(std::mem::take(&mut self.dependencies), &mut self.files)
                .await?;
        }
        let owner = worker.clone();
        let record = tokio::task::spawn_blocking(move || {
            let files = std::mem::take(&mut self.files);
            (self.record.manifest_digest, self.record.image_bytes) =
                self.compose(&owner, &self.record.runtime_digest, &self.task, files, exec)?;
            Ok::<_, anyhow::Error>(self.record)
        })
        .await??;
        worker.install(&record.manifest_digest).await?;
        Ok(record)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn artifact_is_exactly_the_declared_output_set() -> Result<()> {
        let build = Build {
            outputs: vec!["bin/report".into()],
            ..Default::default()
        };
        for value in [
            json!({"files":{"other":"b2s="},"executables":[]}),
            json!({"files":{"bin/report":"?"},"executables":[]}),
            json!({"files":{"bin/report":"b2s="},"executables":["other"]}),
            json!({"files":{"bin/report":"b2s=","src/main.c":"Yw=="},"executables":[]}),
        ] {
            assert!(build.artifacts(&serde_json::to_vec(&value)?).is_err());
        }
        let (files, exec) =
            build.artifacts(br#"{"files":{"bin/report":"b2s="},"executables":["bin/report"]}"#)?;
        assert_eq!(files, Files::from([("bin/report".into(), b"ok".to_vec())]));
        assert_eq!(exec, BTreeSet::from(["bin/report".into()]));
        Ok(())
    }

    #[test]
    fn output_directories_require_exact_boundaries_and_real_contents() -> Result<()> {
        let build = Build {
            outputs: vec!["vendor/".into(), "run".into()],
            ..Default::default()
        };
        let good = json!({"files":{"vendor/lib/a":"YQ==","vendor/lib/b":"","run":"Yg=="},"executables":["run"]});
        let (files, _) = build.artifacts(&serde_json::to_vec(&good)?)?;
        assert_eq!(files.len(), 3);
        for invalid in [
            "vendor",
            "vendor-next/a",
            "vendor/../x",
            "vendor/.wh.lib",
            "run/file",
        ] {
            let mut bad = good.clone();
            bad["files"][invalid] = json!("Yw==");
            assert!(
                build.artifacts(&serde_json::to_vec(&bad)?).is_err(),
                "{invalid}"
            );
        }
        assert!(
            build
                .artifacts(br#"{"files":{"run":"YQ=="},"executables":[]}"#)
                .is_err()
        );
        Ok(())
    }

    fn cli_environment() -> Result<tempfile::TempDir> {
        let root = tempfile::tempdir()?;
        let env = root.path().join("cli");
        fs::create_dir(&env)?;
        fs::write(env.join("task-arm64"), b"guest")?;
        fs::write(
            env.join("environment.json"),
            serde_json::to_vec(&json!({
                "architecture":"arm64","shim_digest":hash(b"guest"),
                "runtime":{"digest":hash(b"runtime"),"packages":[]}
            }))?,
        )?;
        Ok(root)
    }

    #[test]
    fn dependencies_and_executables_belong_to_their_declared_phase() -> Result<()> {
        let root = cli_environment()?;
        let plan = |options: &str| {
            let manifest = format!("[invoke]\nkind='cli'\nargv=['./report']\n{options}");
            Plan::new(
                root.path().into(),
                "company".into(),
                "cli",
                Files::from([
                    ("sandbox.toml".into(), manifest.into_bytes()),
                    ("report".into(), b"program".to_vec()),
                ]),
                false,
            )
        };
        let package = format!(
            "url='https://files.pythonhosted.org/project.whl'\nsize=1\nsha256='{}'",
            "0".repeat(64)
        );
        let exec = plan("[runtime]\nexecutables=['report']")?;
        assert!(exec.executables.contains("report"));
        assert!(plan("[runtime]\nexecutables=['missing']").is_err());
        assert!(plan("[runtime]\nexecutables=['report','report']").is_err());
        assert!(plan(&format!("[build.dependencies.lib]\n{package}")).is_err());
        assert!(plan(&format!("[runtime.dependencies.report]\n{package}")).is_err());
        let runtime = plan(&format!("[runtime.dependencies.lib]\n{package}"))?;
        assert!(runtime.build.dependencies.is_empty());
        assert!(runtime.dependencies.contains_key("lib"));
        let env = root.path().join("cli/environment.json");
        let mut metadata: serde_json::Value = serde_json::from_slice(&fs::read(&env)?)?;
        metadata["builder"] = json!({"digest":hash(b"builder"),"packages":[]});
        fs::write(env, serde_json::to_vec(&metadata)?)?;
        let build = format!(
            "[build]\nsteps=[['make']]\noutputs=['report']\n[build.dependencies.lib]\n{package}"
        );
        assert!(plan("[build]\nexecutables=['report']").is_err());
        let using =
            |names: &str| plan(&build.replace("[build]", &format!("[build]\nexecutables={names}")));
        let custom = using("['report', 'lib']")?;
        assert_eq!(
            custom.executables,
            BTreeSet::from(["report".into(), "lib".into()])
        );
        assert!(using("['report','report']").is_err());
        assert!(using("['sandbox.toml']").is_err());
        assert!(using("['missing']").is_err());
        assert!(plan(&format!("{build}\n[runtime]\nexecutables=['report']")).is_err());
        let compiled = plan(&build)?;
        assert_ne!(custom.record.program_id, compiled.record.program_id);
        assert!(compiled.build.dependencies.contains_key("lib"));
        assert!(compiled.dependencies.is_empty());
        assert!(
            plan(&format!(
                "{build}\n[runtime.dependencies.report]\n{package}"
            ))
            .is_err()
        );
        Ok(())
    }

    #[test]
    fn publication_binds_company_source_and_guest_without_implicit_build() -> Result<()> {
        let root = cli_environment()?;
        let env = root.path().join("cli");
        let make = |company: &str, text: &str| {
            Plan::new(
                root.path().into(),
                company.into(),
                "cli",
                Files::from([
                    (
                        "sandbox.toml".into(),
                        b"[invoke]\nkind='cli'\nargv=['./report']".to_vec(),
                    ),
                    ("source.txt".into(), text.as_bytes().to_vec()),
                ]),
                false,
            )
        };
        let first = make("first", "report")?;
        assert!(first.build.steps.is_empty() && first.record.builder_digest.is_none());
        assert_eq!(
            first.record.program_id,
            make("first", "report")?.record.program_id
        );
        assert_ne!(
            first.record.program_id,
            make("second", "report")?.record.program_id
        );
        assert_ne!(
            first.record.program_id,
            make("first", "other")?.record.program_id
        );
        fs::write(env.join("task-arm64"), b"other")?;
        assert!(make("first", "report").is_err());
        Ok(())
    }
}
