//! Select the PyPI artifacts for the CPython SDK before the offline build.
use super::{Dependencies, MAX_PACKAGES, Package};
use anyhow::{Context, Result, ensure};
use pep508_rs::{
    ExtraName, MarkerEnvironment, MarkerEnvironmentBuilder, MarkerTree, PackageName,
    pep440_rs::VersionSpecifiers,
};
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Deserialize)]
#[serde(rename_all = "kebab-case")]
struct Lock {
    version: u32,
    requires_python: VersionSpecifiers,
    package: Vec<Distribution>,
}

#[derive(Deserialize)]
#[serde(rename_all = "kebab-case")]
struct Distribution {
    name: PackageName,
    version: Option<String>,
    source: Source,
    #[serde(default)]
    resolution_markers: Vec<MarkerTree>,
    #[serde(default)]
    dependencies: Vec<Edge>,
    #[serde(default)]
    optional_dependencies: BTreeMap<ExtraName, Vec<Edge>>,
    #[serde(default)]
    wheels: Vec<Wheel>,
}

#[derive(Deserialize)]
struct Source {
    registry: Option<String>,
}

#[derive(Deserialize)]
struct Edge {
    name: PackageName,
    version: Option<String>,
    source: Option<Source>,
    marker: Option<MarkerTree>,
    #[serde(default)]
    extra: Vec<ExtraName>,
}

#[derive(Deserialize)]
struct Wheel {
    url: String,
    hash: String,
    size: Option<usize>,
}

fn environment(arch: &str) -> Result<MarkerEnvironment> {
    // CPython on Debian bookworm. The VM test checks the SDK version.
    let version = "3.12.16";
    Ok(MarkerEnvironmentBuilder {
        implementation_name: "cpython",
        implementation_version: version,
        os_name: "posix",
        platform_machine: match arch {
            "amd64" => "x86_64",
            "arm64" => "aarch64",
            _ => anyhow::bail!("unsupported Python architecture"),
        },
        platform_python_implementation: "CPython",
        platform_release: "",
        platform_system: "Linux",
        platform_version: "",
        python_full_version: version,
        python_version: "3.12",
        sys_platform: "linux",
    }
    .try_into()?)
}

fn platform(tag: &str, cpu: &str) -> Option<u8> {
    let linux = tag.strip_suffix(cpu)?.strip_suffix('_')?;
    let minor = match linux {
        "manylinux2014" => 17,
        "manylinux2010" if cpu == "x86_64" => 12,
        "manylinux1" if cpu == "x86_64" => 5,
        _ => linux.strip_prefix("manylinux_2_")?.parse().ok()?,
    };
    (minor <= 36).then_some(minor)
}

fn rank(filename: &str, cpu: &str) -> Option<(u8, u8, u8)> {
    let mut tags = filename.strip_suffix(".whl")?.rsplitn(4, '-');
    let platforms = tags.next()?;
    let abi = tags.next()?;
    let interpreters = tags.next()?;
    tags.next()?.split_once('-')?;
    let linux = platforms
        .split('.')
        .filter_map(|tag| platform(tag, cpu))
        .max();
    let glibc = if platforms == "any" && abi == "none" {
        0
    } else {
        linux?
    };
    interpreters
        .split('.')
        .filter_map(|tag| match (tag, abi) {
            ("cp312", "cp312") => Some((4, 12, glibc)),
            (_, "abi3") => {
                let minor = tag.strip_prefix("cp3")?.parse::<u8>().ok()?;
                (2..=12).contains(&minor).then_some((3, minor, glibc))
            }
            ("cp312", "none") => Some((2, 12, glibc)),
            ("py3", "none") => Some((1, 0, glibc)),
            (_, "none") => {
                let minor = tag.strip_prefix("py3")?.parse::<u8>().ok()?;
                (minor <= 12).then_some((1, minor, glibc))
            }
            _ => None,
        })
        .max()
}

impl Distribution {
    fn wheel(&self, cpu: &str) -> Result<(String, Package)> {
        let (filename, wheel, _) = self
            .wheels
            .iter()
            .filter_map(|wheel| {
                let filename = wheel.url.rsplit('/').next()?;
                Some((filename, wheel, rank(filename, cpu)?))
            })
            .max_by_key(|(_, _, rank)| *rank)
            .with_context(|| {
                format!(
                    "no compatible CPython 3.12 Linux {cpu} wheel for {}",
                    self.name
                )
            })?;
        ensure!(
            wheel.url.starts_with("https://files.pythonhosted.org/"),
            "expected PyPI wheel URL"
        );
        let mut parts = filename.split('-');
        ensure!(
            parts.next().context("wheel name")?.parse::<PackageName>()? == self.name
                && parts.next() == self.version.as_deref(),
            "wheel does not match {}",
            self.name
        );
        Ok((
            format!("wheels/{filename}"),
            super::Pin {
                url: wheel.url.clone(),
                size: wheel.size.context("missing wheel size")?,
                sha256: wheel
                    .hash
                    .strip_prefix("sha256:")
                    .context("expected wheel SHA-256")?
                    .to_owned(),
            }
            .into(),
        ))
    }
}

fn pypi(source: &Source) -> bool {
    source.registry.as_deref() == Some("https://pypi.org/simple")
}

pub(crate) fn install(
    raw: &[u8],
    arch: &str,
    roots: &[PackageName],
    deps: &mut Dependencies,
) -> Result<Vec<String>> {
    ensure!(
        (1..=MAX_PACKAGES).contains(&roots.len()),
        "expected build.lock.roots package names"
    );
    let env = environment(arch)?;
    let lock: Lock = toml::from_str(std::str::from_utf8(raw)?)?;
    ensure!(
        lock.version == 1
            && lock
                .requires_python
                .contains(&env.python_full_version().version),
        "incompatible uv.lock for CPython 3.12"
    );
    let mut index = BTreeMap::new();
    for dist in &lock.package {
        if dist.resolution_markers.is_empty()
            || dist
                .resolution_markers
                .iter()
                .any(|m| m.evaluate(&env, &[]))
        {
            index.entry(&dist.name).or_insert_with(Vec::new).push(dist);
        }
    }
    let mut command = [
        "python3",
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--quiet",
        "--no-index",
        "--no-deps",
        "--no-compile",
        "--no-cache-dir",
        "--target",
        "vendor",
    ]
    .map(String::from)
    .to_vec();
    let mut pending: Vec<_> = roots.iter().map(|name| (name, None, None)).collect();
    let mut visited = BTreeSet::new();
    let mut selected = BTreeMap::new();
    while let Some((name, version, extra)) = pending.pop() {
        let mut matches = index
            .get(name)
            .into_iter()
            .flatten()
            .copied()
            .filter(|p| version.is_none() || p.version.as_deref() == version);
        let dist = matches
            .next()
            .with_context(|| format!("missing uv.lock package {name}"))?;
        ensure!(
            matches.next().is_none() && pypi(&dist.source),
            "expected one PyPI distribution for {name}"
        );
        if let Some(previous) = selected.insert(name, &dist.version) {
            ensure!(previous == &dist.version, "conflicting versions of {name}");
        } else {
            ensure!(deps.len() < MAX_PACKAGES, "too many dependencies");
            let (path, package) = dist.wheel(env.platform_machine())?;
            ensure!(
                deps.insert(path.clone(), package).is_none(),
                "duplicate wheel {path}"
            );
            command.push(path);
        }
        if !visited.insert((name, extra)) {
            continue;
        }
        let edges = match extra {
            Some(key) => dist
                .optional_dependencies
                .get(key)
                .with_context(|| format!("missing extra {name}[{key}]"))?,
            None => &dist.dependencies,
        };
        for edge in edges {
            if edge
                .marker
                .as_ref()
                .is_some_and(|m| !m.evaluate(&env, extra.map_or(&[], std::slice::from_ref)))
            {
                continue;
            }
            ensure!(
                edge.source.as_ref().is_none_or(pypi),
                "expected PyPI source for {}",
                edge.name
            );
            pending.push((&edge.name, edge.version.as_deref(), None));
            pending.extend(
                edge.extra
                    .iter()
                    .map(|key| (&edge.name, edge.version.as_deref(), Some(key))),
            );
        }
    }
    Ok(command)
}

#[cfg(test)]
mod tests {
    use super::*;

    const LOCK: &str = r#"version = 1
requires-python = ">=3.11"
[[package]]
name = "app"
version = "1"
source = { registry = "https://pypi.org/simple" }
dependencies = [
  { name = "missing", marker = "sys_platform == 'win32'" },
  { name = "lib", marker = "python_full_version < '3.13'" },
]
wheels = [{url="https://files.pythonhosted.org/app-1-py3-none-any.whl", hash="sha256:abc", size=42}]
[[package]]
name = "lib"
version = "2"
source = { registry = "https://pypi.org/simple" }
dependencies = [{name="app"}]
wheels = [
  {url="https://files.pythonhosted.org/lib-2-cp312-cp312-manylinux_2_17_aarch64.whl", hash="sha256:def", size=32},
  {url="https://files.pythonhosted.org/lib-2-cp39-abi3-manylinux2014_x86_64.whl", hash="sha256:fed", size=35},
]
"#;

    #[test]
    fn target_selects_wheels_across_markers_cycles_and_shared_roots() -> Result<()> {
        for (arch, cpu) in [("arm64", "aarch64"), ("amd64", "x86_64")] {
            let mut deps = Dependencies::new();
            let roots = ["app".parse()?, "lib".parse()?];
            let command = install(LOCK.as_bytes(), arch, &roots, &mut deps)?;
            assert_eq!(deps.len(), 2);
            assert!(
                deps.keys()
                    .any(|path| path.ends_with(&format!("{cpu}.whl")))
            );
            for path in deps.keys() {
                assert_eq!(command.iter().filter(|arg| *arg == path).count(), 1);
            }
        }
        Ok(())
    }

    #[test]
    fn newer_abi_and_wrong_platform_are_incompatible() {
        let cpu = "x86_64";
        for wheel in [
            "lib-1-cp313-abi3-manylinux2014_x86_64.whl",
            "lib-1-cp312-cp312-macosx_11_0_x86_64.whl",
            "lib-1-cp312-cp312-musllinux_1_2_x86_64.whl",
            "lib-1-cp312-cp312-manylinux_2_17_aarch64.whl",
        ] {
            assert!(rank(wheel, cpu).is_none(), "{wheel}");
        }
    }

    #[test]
    fn rejects_unsupported_or_conflicting_inputs() -> Result<()> {
        let roots = ["app".parse()?];
        for (from, to) in [
            ("version = 1", "version = 2"),
            (">=3.11", ">=3.13"),
            ("pypi.org", "example.org"),
            ("files.pythonhosted.org", "registry.npmjs.org"),
            ("sha256:", "md5:"),
            ("app-1-", "other-1-"),
            ("cp312-cp312", "cp313-cp313"),
            ("manylinux_2_17", "manylinux_2_38"),
            ("win32", "linux"),
            ("py3-none-any", "py2-none-any"),
        ] {
            let mut deps = Dependencies::new();
            assert!(
                install(
                    LOCK.replace(from, to).as_bytes(),
                    "arm64",
                    &roots,
                    &mut deps
                )
                .is_err(),
                "{to}"
            );
        }
        Ok(())
    }
}
