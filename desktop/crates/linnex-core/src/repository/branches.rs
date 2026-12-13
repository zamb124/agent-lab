//! Local branch operations and explicit publication through the user's configured provider CLI.
use super::{changes, git, head, run_command, RepositoryChange};
use crate::{sha256_hex, CoreResult};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::io::Error;
use std::path::Path;
use std::process::Stdio;
use tokio::process::Command;

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub enum BranchOperation {
    Commit {
        digest: String,
        title: String,
    },
    Merge {
        source: String,
        tip: String,
    },
    Publish {
        destination: String,
        target: String,
        title: String,
    },
}

#[derive(Serialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct BranchActions {
    pub targets: BTreeMap<String, String>,
    pub destinations: Vec<String>,
    pub digest: Option<String>,
    pub subject: String,
}

// A commit must never collect unrelated edits arriving between the review and Git's index lock.
// Only ordinary paths from complete, locally rebuilt patches can be used as literal pathspecs.
fn commit_path(file: &RepositoryChange) -> Option<&str> {
    file.header
        .lines()
        .find_map(|line| line.strip_prefix("+++ b/"))
        .map(|path| path.trim_end_matches('\t'))
        .filter(|path| !path.is_empty())
}

async fn commit_digest(root: &Path, files: &[RepositoryChange]) -> CoreResult<Option<String>> {
    if files.is_empty()
        || files
            .iter()
            .any(|file| !file.editable || commit_path(file).is_none())
    {
        return Ok(None);
    }
    // Never replace a user's separate staged version with the working tree.
    let (staged, clipped) = git(
        root,
        &["diff", "--cached", "--name-only", "--no-ext-diff", "--"],
    )
    .await?;
    if clipped || !staged.is_empty() {
        return Ok(None);
    }
    Ok(Some(sha256_hex(
        files
            .iter()
            .map(|file| file.id.as_str())
            .collect::<String>()
            .as_bytes(),
    )))
}

async fn targets(root: &Path, active: &str) -> CoreResult<BTreeMap<String, String>> {
    let (refs, clipped) = git(
        root,
        &[
            "for-each-ref",
            "--format=%(refname:strip=2) %(objectname)",
            "refs/heads/",
        ],
    )
    .await?;
    let mut result = BTreeMap::new();
    for line in refs.lines() {
        if let Some((name, sha)) = line.split_once(' ') {
            if name != active && !name.starts_with('-') && matches!(sha.len(), 40 | 64) {
                result.insert(name.into(), sha.into());
            }
        }
    }
    if clipped {
        result.clear();
    }
    Ok(result)
}

// Only the public owner/repository identifier crosses IPC. Never display a remote URL with user info.
fn destination(url: &str) -> Option<String> {
    let path = if let Some(scp) = url.strip_prefix("git@") {
        let (host, path) = scp.split_once(':')?;
        format!("{host}/{path}")
    } else {
        url.strip_prefix("https://")
            .or_else(|| url.strip_prefix("ssh://git@"))?
            .into()
    };
    let path = path.trim_end_matches('/');
    let path = path.strip_suffix(".git").unwrap_or(path);
    let mut parts = path.split('/');
    if !matches!(parts.next()?, "github.com" | "gitverse.ru") {
        return None;
    }
    for part in [parts.next()?, parts.next()?] {
        if matches!(part, "" | "." | "..")
            || !part
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
        {
            return None;
        }
    }
    parts.next().is_none().then(|| path.into())
}

async fn destinations(root: &Path) -> CoreResult<BTreeMap<String, String>> {
    let mut result = BTreeMap::new();
    let (remotes, _) = git(root, &["remote"]).await?;
    for remote in remotes.lines().filter(|s| !s.starts_with('-')) {
        let (urls, truncated) =
            git(root, &["remote", "get-url", "--push", "--all", remote]).await?;
        if !truncated {
            for url in urls.lines() {
                if let Some(key) = destination(url) {
                    result.insert(key, url.to_owned());
                }
            }
        }
    }
    Ok(result)
}

pub(super) async fn inspect(
    root: &Path,
    branch: &str,
    files: &[RepositoryChange],
    complete: bool,
) -> CoreResult<BranchActions> {
    let (refs, remotes, subject) = tokio::try_join!(
        targets(root, branch),
        destinations(root),
        git(root, &["log", "-1", "--format=%s"])
    )?;
    Ok(BranchActions {
        targets: refs,
        destinations: remotes.into_keys().collect(),
        digest: if complete {
            commit_digest(root, files).await?
        } else {
            None
        },
        subject: subject.0.chars().take(150).collect(),
    })
}

fn title(value: &str) -> CoreResult<&str> {
    let value = value.trim();
    if value.is_empty() || value.chars().count() > 150 || value.chars().any(char::is_control) {
        return Err(Error::other("invalid title").into());
    }
    Ok(value)
}

async fn verify(root: &Path, expected: &str, branch: &str) -> CoreResult<()> {
    if branch == "HEAD"
        || branch.is_empty()
        || branch.starts_with('-')
        || head(root).await? != expected
        || git(root, &["symbolic-ref", "--short", "HEAD"]).await?.0 != branch
    {
        return Err(Error::other("branch changed").into());
    }
    Ok(())
}

fn gitverse_command() -> Command {
    let mut cmd = Command::new("gvc");
    cmd.arg("--json")
        .env("GITVERSE_BASE_URL", "https://api.gitverse.ru");
    cmd
}

fn require_gitverse_login(status: &str) -> CoreResult<()> {
    // gvc reports an unauthenticated account with exit status zero.
    let account: serde_json::Value = serde_json::from_str(status)?;
    if account["authenticated"] != true {
        return Err(Error::other("Sign in to GitVerse before publishing").into());
    }
    Ok(())
}

fn request_command(repo: &str, source: &str, target: &str, title: &str) -> CoreResult<Command> {
    let (host, slug) = repo
        .split_once('/')
        .ok_or_else(|| Error::other("invalid repository"))?;
    let mut cmd = match host {
        "github.com" => {
            let mut cmd = Command::new("gh");
            cmd.args(["pr", "create", "--draft", "--repo", repo])
                .env("GH_PROMPT_DISABLED", "1");
            cmd
        }
        "gitverse.ru" => {
            let mut cmd = gitverse_command();
            cmd.args(["pr", "create"]).env("GITVERSE_REPO", slug);
            cmd
        }
        _ => return Err(Error::other("unsupported provider").into()),
    };
    cmd.args([
        "--head", source, "--base", target, "--title", title, "--body", "",
    ]);
    Ok(cmd)
}

pub(super) async fn perform(
    root: &Path,
    expected: &str,
    branch: &str,
    operation: BranchOperation,
    ensure_current: impl Fn() -> CoreResult<()>,
) -> CoreResult<Option<String>> {
    verify(root, expected, branch).await?;
    match operation {
        BranchOperation::Commit {
            digest: reviewed,
            title: message,
        } => {
            let (files, clipped) = changes(root, expected).await?;
            if clipped || commit_digest(root, &files).await? != Some(reviewed) {
                return Err(Error::other("changes no longer match review").into());
            }
            let paths: Vec<_> = files
                .iter()
                .filter_map(commit_path)
                .map(|path| format!(":(top,literal){path}"))
                .collect();
            let mut args = vec!["commit", "--only", "-m", title(&message)?, "--"];
            args.extend(paths.iter().map(String::as_str));
            verify(root, expected, branch).await?;
            ensure_current()?;
            git(root, &args).await?;
        }
        BranchOperation::Merge { source, tip } => {
            if targets(root, branch).await?.get(&source) != Some(&tip) || tip == expected {
                return Err(Error::other("merge source changed").into());
            }
            // Detect conflicts without creating a MERGE_HEAD or writing conflict markers.
            if git(root, &["merge-tree", "--write-tree", expected, &tip])
                .await?
                .1
            {
                return Err(Error::other("merge preview too large").into());
            }
            verify(root, expected, branch).await?;
            let (status, clipped) =
                git(root, &["status", "--porcelain", "--untracked-files=normal"]).await?;
            if clipped || !status.is_empty() {
                return Err(Error::other("merge requires a clean worktree").into());
            }
            ensure_current()?;
            git(
                root,
                &[
                    "merge",
                    "--no-edit",
                    "--no-squash",
                    "--no-autostash",
                    "--no-overwrite-ignore",
                    "--ff",
                    &tip,
                ],
            )
            .await?;
        }
        BranchOperation::Publish {
            destination: repo,
            target,
            title: message,
        } => {
            if !targets(root, branch).await?.contains_key(&target) {
                return Err(Error::other("invalid base branch").into());
            }
            let remotes = destinations(root).await?;
            let url = remotes
                .get(&repo)
                .ok_or_else(|| Error::other("remote changed"))?;
            let cmd = request_command(&repo, branch, &target, title(&message)?)?;
            let program = cmd.as_std().get_program().to_owned();
            let mut check = Command::new(&program);
            check.args(["pr", "create", "--help"]);
            run_command(root, check, Stdio::null()).await?;
            if repo.starts_with("github.com/") {
                let mut auth = Command::new(program);
                auth.args(["auth", "status", "--hostname", "github.com"]);
                run_command(root, auth, Stdio::null()).await?;
            } else {
                let mut auth = gitverse_command();
                auth.args(["auth", "status"]);
                let (status, _) = run_command(root, auth, Stdio::null()).await?;
                require_gitverse_login(&status)?;
            }
            verify(root, expected, branch).await?;
            ensure_current()?;
            // A named remote may have multiple push URLs. Push one reviewed SHA to the selected URL only.
            push_branch(root, url, expected, branch).await?;
            ensure_current()?;
            let (output, _) = run_command(root, cmd, Stdio::null()).await?;
            let prefix = format!("https://{repo}/");
            let response = serde_json::from_str::<serde_json::Value>(&output).ok();
            let link = response
                .as_ref()
                .and_then(|pr| pr["html_url"].as_str())
                .or_else(|| output.split_whitespace().next())
                .filter(|s| s.starts_with(&prefix));
            return Ok(Some(
                link.map(str::to_owned)
                    .unwrap_or_else(|| format!("{prefix}pulls")),
            ));
        }
    }
    Ok(None)
}

async fn push_branch(root: &Path, url: &str, expected: &str, branch: &str) -> CoreResult<()> {
    let refspec = format!("{expected}:refs/heads/{branch}");
    git(
        root,
        &[
            "push",
            "--porcelain",
            "--no-follow-tags",
            "--recurse-submodules=no",
            url,
            &refspec,
        ],
    )
    .await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn unauthenticated_gitverse_status_stops_before_push() {
        for status in [r#"{"authenticated":false}"#, "{}", "invalid"] {
            assert!(require_gitverse_login(status).is_err());
        }
        require_gitverse_login(r#"{"authenticated":true}"#).unwrap();
    }

    #[test]
    fn provider_commands_are_scoped_and_never_expose_credentials() {
        assert_eq!(
            destination("git@github.com:team/project.git").unwrap(),
            "github.com/team/project"
        );
        assert_eq!(
            destination("https://gitverse.ru/a/b.git").unwrap(),
            "gitverse.ru/a/b"
        );
        for url in [
            "https://user@github.com/a/b",
            "https://github.com/a/b?query",
            "git@github.com.evil:t/p",
            "/tmp/repo",
        ] {
            assert!(destination(url).is_none());
        }
        for (repo, program) in [
            ("github.com/team/app", "gh"),
            ("gitverse.ru/team/app", "gvc"),
        ] {
            let cmd = request_command(repo, "feature", "main", "PR title").unwrap();
            let native = cmd.as_std();
            assert_eq!(native.get_program(), program);
            let args = native
                .get_args()
                .map(|s| s.to_string_lossy().into_owned())
                .collect::<Vec<_>>();
            assert_eq!(args.iter().any(|a| a == "--draft"), program == "gh");
            assert!(args.ends_with(
                &["--head", "feature", "--base", "main", "--title", "PR title", "--body", ""]
                    .map(str::to_string)
            ));
            if program == "gvc" {
                assert!(native.get_envs().any(
                    |(key, value)| key == "GITVERSE_REPO" && value == Some("team/app".as_ref())
                ));
            }
        }
    }

    #[tokio::test]
    async fn one_remote_can_offer_two_independent_destinations() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path();
        git(root, &["init", "-q"]).await.unwrap();
        let first = "git@github.com:team/app.git";
        let second = "https://gitverse.ru/team/app.git";
        git(root, &["remote", "add", "origin", first])
            .await
            .unwrap();
        for url in [first, second] {
            git(
                root,
                &["remote", "set-url", "--add", "--push", "origin", url],
            )
            .await
            .unwrap();
        }
        assert_eq!(
            destinations(root).await.unwrap(),
            BTreeMap::from([
                ("github.com/team/app".into(), first.into()),
                ("gitverse.ru/team/app".into(), second.into()),
            ])
        );
    }

    #[tokio::test]
    async fn merge_checks_heads_cleanliness_and_conflicts_and_pushes_one_ref() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("work");
        fs::create_dir(&root).unwrap();
        let run = |args| git(&root, args);
        run(&["init", "-q", "-b", "main"]).await.unwrap();
        for (key, value) in [
            ("user.name", "Tests"),
            ("user.email", "test@example.test"),
            ("commit.gpgsign", "false"),
        ] {
            git(&root, &["config", key, value]).await.unwrap();
        }
        let file = root.join("a.txt");
        fs::write(&file, "zero").unwrap();
        let parallel = root.join("parallel.txt");
        fs::write(&parallel, "before").unwrap();
        run(&["add", "a.txt", "parallel.txt"]).await.unwrap();
        run(&["commit", "-qm", "start"]).await.unwrap();
        let base = head(&root).await.unwrap();
        run(&["switch", "-c", "feature"]).await.unwrap();
        fs::write(&file, "one").unwrap();
        let reviewed = commit_digest(&root, &changes(&root, &base).await.unwrap().0)
            .await
            .unwrap()
            .unwrap();
        run(&["add", "a.txt"]).await.unwrap();
        assert!(
            commit_digest(&root, &changes(&root, &base).await.unwrap().0)
                .await
                .unwrap()
                .is_none()
        );
        run(&["restore", "--staged", "a.txt"]).await.unwrap();
        let commit = || BranchOperation::Commit {
            digest: reviewed.clone(),
            title: "feature".into(),
        };
        fs::write(&file, "unexpected").unwrap();
        assert!(perform(&root, &base, "feature", commit(), || Ok(()))
            .await
            .is_err());
        fs::write(&file, "one").unwrap();
        perform(&root, &base, "feature", commit(), || {
            fs::write(&parallel, "concurrent edit")?;
            Ok(())
        })
        .await
        .unwrap();
        assert_eq!(
            run(&["show", "HEAD:parallel.txt"]).await.unwrap().0,
            "before"
        );
        assert_eq!(fs::read_to_string(&parallel).unwrap(), "concurrent edit");
        fs::write(&parallel, "before").unwrap();
        let tip = head(&root).await.unwrap();
        let bare = tmp.path().join("server.git");
        fs::create_dir(&bare).unwrap();
        git(&bare, &["init", "--bare", "-q"]).await.unwrap();
        push_branch(&root, bare.to_str().unwrap(), &tip, "feature")
            .await
            .unwrap();
        assert_eq!(
            git(&bare, &["for-each-ref", "--format=%(refname:short)"])
                .await
                .unwrap()
                .0,
            "feature"
        );
        run(&["switch", "main"]).await.unwrap();
        let merge = || BranchOperation::Merge {
            source: "feature".into(),
            tip: tip.clone(),
        };
        assert!(perform(&root, &tip, "main", merge(), || Ok(()))
            .await
            .is_err());
        fs::write(&file, "local").unwrap();
        assert!(perform(&root, &base, "main", merge(), || Ok(()))
            .await
            .is_err());
        assert_eq!(fs::read_to_string(&file).unwrap(), "local");
        run(&["commit", "-am", "conflicting"]).await.unwrap();
        let conflict = head(&root).await.unwrap();
        assert!(perform(&root, &conflict, "main", merge(), || Ok(()))
            .await
            .is_err());
        assert!(!root.join(".git/MERGE_HEAD").exists());
        assert_eq!(fs::read_to_string(&file).unwrap(), "local");
        git(&root, &["switch", "-c", "target", &base])
            .await
            .unwrap();
        perform(&root, &base, "target", merge(), || Ok(()))
            .await
            .unwrap();
        assert_eq!(head(&root).await.unwrap(), tip);
        assert_eq!(fs::read_to_string(file).unwrap(), "one");
    }
}
