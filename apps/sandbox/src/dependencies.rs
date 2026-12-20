//! Verified registry inputs for the lock command and offline publication.
mod bundler;
mod cargo;
mod lockfile;
mod npm;
mod uv;
use crate::store::{Files, validate_layout};
use anyhow::{Context, Result, ensure};
pub(crate) use lockfile::Lockfile;
use reqwest::{Client, StatusCode, Url, redirect::Policy};
use sandbox_protocol::{PROJECT_BYTES, hash, hex};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, VecDeque},
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
    time::Duration,
};
use tokio::sync::{Mutex, OnceCell, OwnedSemaphorePermit, Semaphore};
use tokio::task::JoinSet;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Pin {
    url: String,
    sha256: String,
    size: usize,
}

#[derive(Clone, PartialEq, Eq)]
enum Checksum {
    Sha256(String),
    Sha512([u8; 64]),
}

impl Checksum {
    fn verify(&self, bytes: &[u8]) -> Result<()> {
        use sha2::{Digest, Sha512};
        match self {
            Self::Sha256(value) => ensure!(hash(bytes)[7..] == *value, "SHA-256 mismatch"),
            Self::Sha512(value) => {
                ensure!(Sha512::digest(bytes)[..] == value[..], "SHA-512 mismatch")
            }
        }
        Ok(())
    }
}

#[derive(Clone, Deserialize, PartialEq, Eq)]
#[serde(from = "Pin")]
pub(crate) struct Package {
    url: String,
    checksum: Checksum,
    size: Option<usize>,
}

impl From<Pin> for Package {
    fn from(pin: Pin) -> Self {
        Self {
            url: pin.url,
            checksum: Checksum::Sha256(pin.sha256),
            size: Some(pin.size),
        }
    }
}

pub(crate) type Dependencies = BTreeMap<String, Package>;
const MAX_PACKAGES: usize = 1024;

fn registry_url(raw: &str) -> Result<()> {
    ensure!(
        raw.len() <= 2048 && raw.trim() == raw && !raw.chars().any(char::is_control),
        "invalid dependency URL"
    );
    let url = Url::parse(raw)?;
    ensure!(
        url.scheme() == "https"
            && url.username().is_empty()
            && url.password().is_none()
            && url.port().is_none()
            && url.query().is_none()
            && url.fragment().is_none()
            && url.as_str().len() <= 2048
            && !url.path().ends_with('/')
            && matches!(
                url.host_str(),
                Some(
                    "files.pythonhosted.org"
                        | "registry.npmjs.org"
                        | "static.crates.io"
                        | "proxy.golang.org"
                        | "repo.maven.apache.org"
                        | "api.nuget.org"
                        | "rubygems.org"
                        | "codeload.github.com"
                        | "dl-cdn.alpinelinux.org"
                )
            ),
        "expected a direct HTTPS download from a supported registry"
    );
    Ok(())
}

impl Package {
    fn validate(&self) -> Result<()> {
        registry_url(&self.url)?;
        ensure!(
            self.size != Some(0)
                && match &self.checksum {
                    Checksum::Sha256(digest) => hex(digest),
                    Checksum::Sha512(_) => true,
                },
            "invalid dependency checksum or byte size"
        );
        Ok(())
    }

    async fn download(&self, registry: &Registry, budget: &AtomicUsize) -> Result<Vec<u8>> {
        let bytes = match self.size {
            Some(size) => self.sized_download(registry, size).await?,
            None => registry.whole(&self.url, budget).await?,
        };
        self.checksum.verify(&bytes)?;
        Ok(bytes)
    }

    async fn sized_download(&self, registry: &Registry, size: usize) -> Result<Vec<u8>> {
        let chunk = size.div_ceil(8).max(512 << 10).min(size);
        // The first response determines whether this registry supports byte ranges.
        let first = registry.request(&self.url, 0, chunk, size).await?;
        let bytes = if first.0.status() == StatusCode::OK {
            read_part(first, 0, size, size).await?
        } else {
            let mut downloads = JoinSet::new();
            for start in (chunk..size).step_by(chunk) {
                let end = (start + chunk).min(size);
                let owner = registry.clone();
                let url = self.url.clone();
                downloads.spawn(async move {
                    let request = owner.request(&url, start, end, size).await?;
                    Ok::<_, anyhow::Error>((start, read_part(request, start, end, size).await?))
                });
            }
            let mut bytes = read_part(first, 0, chunk, size).await?;
            bytes.resize(size, 0);
            while let Some(done) = downloads.join_next().await {
                let (start, part) = done??;
                bytes[start..start + part.len()].copy_from_slice(&part);
            }
            bytes
        };
        Ok(bytes)
    }
}

type Download = (reqwest::Response, OwnedSemaphorePermit);

async fn read_part(
    (mut response, _permit): Download,
    start: usize,
    end: usize,
    size: usize,
) -> Result<Vec<u8>> {
    check_range(
        response.status(),
        response
            .headers()
            .get("content-range")
            .and_then(|s| s.to_str().ok()),
        start,
        end,
        size,
    )?;
    let len = end - start;
    ensure!(
        response.content_length().is_none_or(|n| n == len as u64),
        "size mismatch"
    );
    let part = read_limited(&mut response, &AtomicUsize::new(len)).await?;
    ensure!(part.len() == len, "truncated download");
    Ok(part)
}

fn charge(budget: &AtomicUsize, bytes: usize) -> Result<()> {
    budget
        .try_update(Ordering::Relaxed, Ordering::Relaxed, |left| {
            left.checked_sub(bytes)
        })
        .map_err(|_| anyhow::anyhow!("project and dependencies exceed 64 MiB"))?;
    Ok(())
}

async fn read_limited(response: &mut reqwest::Response, budget: &AtomicUsize) -> Result<Vec<u8>> {
    let size = response.content_length().unwrap_or_default();
    ensure!(
        size <= budget.load(Ordering::Relaxed) as u64,
        "dependency exceeds byte budget"
    );
    let mut data = Vec::new();
    while let Some(chunk) = response.chunk().await? {
        charge(budget, chunk.len())?;
        data.extend_from_slice(&chunk);
    }
    Ok(data)
}

fn check_range(
    status: StatusCode,
    range: Option<&str>,
    start: usize,
    end: usize,
    size: usize,
) -> Result<()> {
    if end - start == size {
        ensure!(
            status == StatusCode::OK && range.is_none(),
            "registry returned {status}"
        );
    } else {
        ensure!(
            status == StatusCode::PARTIAL_CONTENT
                && range.is_some_and(|r| r == format!("bytes {start}-{}/{size}", end - 1)),
            "invalid registry byte range ({status})"
        );
    }
    Ok(())
}

pub(crate) fn validate(deps: &Dependencies, files: &Files) -> Result<()> {
    if deps.is_empty() {
        return Ok(());
    }
    ensure!(deps.len() <= MAX_PACKAGES, "too many dependencies");
    validate_layout(
        files.iter().map(|(path, data)| (path, data.len())).chain(
            deps.iter()
                .map(|(path, package)| (path, package.size.unwrap_or(0))),
        ),
    )?;
    for (path, package) in deps {
        package
            .validate()
            .map_err(|e| anyhow::anyhow!("dependency {path}: {e}"))?;
    }
    Ok(())
}

type DownloadSlot = Arc<OnceCell<Vec<u8>>>;
type Cache = VecDeque<(Package, DownloadSlot)>;

/// Only verified public registry artifacts. The cache never contains project sources.
#[derive(Clone)]
pub(crate) struct Registry {
    client: Client,
    slots: Arc<Semaphore>,
    entries: Arc<Mutex<Cache>>,
}

impl Registry {
    pub(crate) fn new() -> Result<Self> {
        Ok(Self {
            client: Client::builder()
                .https_only(true)
                .redirect(Policy::none())
                .connect_timeout(Duration::from_secs(15))
                .read_timeout(Duration::from_secs(30))
                .build()?,
            entries: Default::default(),
            slots: Arc::new(Semaphore::new(12)),
        })
    }

    async fn request(&self, url: &str, start: usize, end: usize, size: usize) -> Result<Download> {
        let permit = self.slots.clone().acquire_owned().await?;
        let mut request = self.client.get(url);
        if end - start < size {
            request = request.header("Range", format!("bytes={start}-{}", end - 1));
        }
        let response = request.send().await?;
        ensure!(
            matches!(
                response.status(),
                StatusCode::OK | StatusCode::PARTIAL_CONTENT
            ),
            "registry returned {}",
            response.status()
        );
        Ok((response, permit))
    }

    async fn whole(&self, url: &str, budget: &AtomicUsize) -> Result<Vec<u8>> {
        let (mut response, _permit) = self.request(url, 0, PROJECT_BYTES, PROJECT_BYTES).await?;
        ensure!(
            response.status() == StatusCode::OK
                && !response.headers().contains_key("content-range"),
            "expected complete registry file"
        );
        let bytes = read_limited(&mut response, budget).await?;
        ensure!(!bytes.is_empty(), "empty dependency");
        Ok(bytes)
    }

    // A concurrent download can finish while we hold the queue lock.
    // Read each OnceCell just once to get a consistent weight for that entry.
    fn trim(entries: &mut Cache) {
        let mut total = 0;
        let keep = entries
            .iter()
            .rev()
            .take(MAX_PACKAGES)
            .take_while(|(key, slot)| {
                total += key
                    .size
                    .or_else(|| slot.get().map(Vec::len))
                    .unwrap_or_default();
                total <= PROJECT_BYTES
            })
            .count();
        entries.drain(..entries.len() - keep);
    }

    async fn slot(&self, package: &Package) -> Result<DownloadSlot> {
        ensure!(
            package.size.is_none_or(|size| size <= PROJECT_BYTES),
            "package exceeds registry cache size"
        );
        let mut entries = self.entries.lock().await;
        if let Some((_, slot)) = entries.iter().find(|(key, _)| key == package) {
            return Ok(slot.clone());
        }
        let slot = Arc::new(OnceCell::new());
        entries.push_back((package.clone(), slot.clone()));
        Self::trim(&mut entries);
        Ok(slot)
    }

    async fn resolve(&self, package: Package, budget: &AtomicUsize) -> Result<Vec<u8>> {
        let slot = self.slot(&package).await?;
        let mut downloaded = false;
        let bytes = slot
            .get_or_try_init(|| async {
                downloaded = true;
                package.download(self, budget).await
            })
            .await?;
        if package.size.is_none() {
            if downloaded {
                Self::trim(&mut *self.entries.lock().await);
            } else {
                charge(budget, bytes.len())?;
            }
        }
        Ok(bytes.clone())
    }

    pub(crate) async fn fetch(&self, deps: Dependencies, files: &mut Files) -> Result<()> {
        let remaining = files
            .values()
            .map(Vec::len)
            .chain(deps.values().filter_map(|item| item.size))
            .try_fold(PROJECT_BYTES, |left, size| left.checked_sub(size))
            .context("project and dependencies exceed 64 MiB")?;
        let budget = Arc::new(AtomicUsize::new(remaining));
        let mut by_size = deps.into_iter().collect::<Vec<_>>();
        by_size.sort_unstable_by_key(|(_, pkg)| std::cmp::Reverse(pkg.size));
        let mut queue = by_size.into_iter();
        let mut tasks = JoinSet::new();
        loop {
            while tasks.len() < 8 {
                let Some((name, package)) = queue.next() else {
                    break;
                };
                let registry = self.clone();
                let budget = budget.clone();
                tasks.spawn(async move {
                    let data = registry.resolve(package, &budget).await.map_err(|e| {
                        if e.is::<reqwest::Error>() {
                            e.context(format!("dependency {name}"))
                        } else {
                            anyhow::anyhow!("dependency {name}: {e}")
                        }
                    })?;
                    Ok::<_, anyhow::Error>((name, data))
                });
            }
            let Some(result) = tasks.join_next().await else {
                break;
            };
            let (name, data) = result??;
            files.insert(name, data);
        }
        Ok(())
    }
}

/// Print a pasteable TOML section without mutating the author's project.
/// Publication accepts only fully pinned dependencies, never mutable URLs.
pub async fn lock(phase: &str, sources: Vec<(&str, &str)>) -> Result<String> {
    ensure!(
        matches!(phase, "build" | "runtime"),
        "expected build or runtime"
    );
    ensure!(
        (1..=MAX_PACKAGES).contains(&sources.len()),
        "expected 1 to {MAX_PACKAGES} dependencies"
    );
    let mut entries = BTreeMap::new();
    for (name, url) in sources {
        registry_url(url)?;
        ensure!(
            entries.insert(name.to_owned(), url).is_none(),
            "duplicate dependency {name}"
        );
    }
    validate_layout(entries.keys().map(|path| (path, 0)))?;
    let registry = Registry::new()?;
    let budget = AtomicUsize::new(PROJECT_BYTES);
    let mut packages = BTreeMap::new();
    for (name, url) in entries {
        let data = registry
            .whole(url, &budget)
            .await
            .with_context(|| name.clone())?;
        packages.insert(
            name,
            Pin {
                url: url.to_owned(),
                size: data.len(),
                sha256: hash(&data)[7..].to_owned(),
            },
        );
    }
    Ok(toml::to_string(&BTreeMap::from([(
        phase,
        BTreeMap::from([("dependencies", packages)]),
    )]))?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn cached_archives_charge_each_publication_by_actual_size() -> Result<()> {
        let registry = Registry::new()?;
        let data = b"archive".to_vec();
        let input = Package {
            checksum: Checksum::Sha256(hash(&data)[7..].into()),
            size: None,
            ..package()
        };
        input.checksum.verify(&data)?;
        registry.slot(&input).await?.set(data.clone())?;
        for _ in 0..2 {
            let budget = AtomicUsize::new(data.len());
            assert_eq!(registry.resolve(input.clone(), &budget).await?, data);
            assert!(registry.resolve(input.clone(), &budget).await.is_err());
            assert_eq!(budget.load(Ordering::Relaxed), 0);
        }
        Ok(())
    }

    #[test]
    fn explicit_dependencies_still_require_size() {
        let raw = format!(
            r#"url = "https://registry.npmjs.org/test.tgz"
sha256 = "{}""#,
            "0".repeat(64)
        );
        assert!(toml::from_str::<Package>(&raw).is_err());
    }

    #[tokio::test]
    async fn lock_validates_the_whole_recipe_before_network_io() {
        let url = "https://dl-cdn.alpinelinux.org/alpine/package.apk";
        assert!(registry_url(url).is_ok());
        assert!(lock("other", vec![("lib", url)]).await.is_err());
        assert!(lock("build", vec![]).await.is_err());
        for bad in ["lib", "lib/data", "../file", ".linnex-shim"] {
            assert!(lock("build", vec![("lib", url), (bad, url)]).await.is_err());
        }
        assert!(
            lock("runtime", vec![("lib", url), ("bad", "http://localhost/")])
                .await
                .is_err()
        );
    }

    #[test]
    fn validates_exact_registry_response() {
        assert!(check_range(StatusCode::OK, None, 0, 12, 12).is_ok());
        assert!(check_range(StatusCode::PARTIAL_CONTENT, Some("bytes 3-5/12"), 3, 6, 12).is_ok());
        for wrong in [
            None,
            Some("bytes 3-6/12"),
            Some("bytes 0-2/12"),
            Some("bytes 3-5/13"),
        ] {
            assert!(check_range(StatusCode::PARTIAL_CONTENT, wrong, 3, 6, 12).is_err());
        }
        assert!(check_range(StatusCode::OK, None, 3, 6, 12).is_err());
    }

    fn package() -> Package {
        Package {
            url: "https://files.pythonhosted.org/packages/demo.whl".into(),
            size: Some(4),
            checksum: Checksum::Sha256(hash(b"data")[7..].to_string()),
        }
    }

    #[tokio::test]
    async fn shared_downloads_bind_origin_size_and_digest_within_budget() -> Result<()> {
        let registry = Registry::new()?;
        let input = package();
        let (a, b) = tokio::try_join!(registry.slot(&input), registry.slot(&input))?;
        assert!(Arc::ptr_eq(&a, &b));
        for other in [
            Package {
                url: "https://registry.npmjs.org/file".into(),
                ..package()
            },
            Package {
                size: Some(5),
                ..package()
            },
            Package {
                checksum: Checksum::Sha256("1".repeat(64)),
                ..package()
            },
        ] {
            assert!(!Arc::ptr_eq(&a, &registry.slot(&other).await?));
        }
        registry
            .slot(&Package {
                size: Some(PROJECT_BYTES),
                ..package()
            })
            .await?;
        assert_eq!(registry.entries.lock().await.len(), 1);
        assert!(!Arc::ptr_eq(&a, &registry.slot(&input).await?));
        Ok(())
    }

    #[test]
    fn rejects_non_registry_sources_before_io() {
        assert!(package().validate().is_ok());
        for url in [
            "http://registry.npmjs.org/demo",
            "https://127.0.0.1/demo",
            "https://registry.npmjs.org.test/demo",
            "https://files.pythonhosted.org:9000/a",
            "https://user@files.pythonhosted.org/a",
            "https://files.pythonhosted.org/a?q=1",
            "https://files.pythonhosted.org/a#fragment",
        ] {
            assert!(
                Package {
                    url: url.into(),
                    ..package()
                }
                .validate()
                .is_err(),
                "{url}"
            );
        }
        assert!(
            Package {
                checksum: Checksum::Sha256("bad".into()),
                ..package()
            }
            .validate()
            .is_err()
        );
        assert!(
            Package {
                size: Some(0),
                ..package()
            }
            .validate()
            .is_err()
        );
    }

    #[test]
    fn validates_combined_tree_and_byte_budget() {
        let sources = Files::from([("main.py".into(), vec![1]), ("dir/data".into(), vec![1])]);
        for name in [
            "main.py",
            "main.py/data",
            "dir",
            "/root",
            "../path",
            ".linnex-task.json",
        ] {
            assert!(validate(&Dependencies::from([(name.into(), package())]), &sources).is_err());
        }
        let large = Package {
            size: Some(64 << 20),
            ..package()
        };
        assert!(validate(&Dependencies::from([("file".into(), large)]), &sources).is_err());
        assert!(
            validate(
                &Dependencies::from([("dir/wheel".into(), package())]),
                &sources
            )
            .is_ok()
        );
    }
}
