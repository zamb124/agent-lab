//! Project Git operations are bound to a local folder. No path or patch comes from chat.
mod branches;
use crate::prefs::WorkspaceScope;
use crate::workspace::WorkspaceInfo;
use crate::CoreResult;
use branches::{BranchActions, BranchOperation};
use serde::{Deserialize, Serialize};
use std::io::{Error, Seek, Write};
use std::path::Path;
use std::process::Stdio;
use std::time::Duration;
use tokio::io::AsyncReadExt;
use tokio::process::Command;

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub enum RepositoryAction {
    Inspect,
    Branch {
        head: String,
        branch: String,
        operation: BranchOperation,
    },
    Isolate {
        base: String,
    },
    Switch,
    Checkpoint {
        head: String,
        previous: Option<String>,
    },
    Compare {
        checkpoint: String,
    },
    Restore {
        base: String,
        id: String,
        hunk: Option<u32>,
    },
    Transfer {
        base: String,
        id: String,
        hunk: Option<u32>,
    },
}

#[derive(Serialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct RepositoryReview {
    pub workspace: WorkspaceInfo,
    pub alternate: Option<String>,
    pub head: String,
    pub status: String,
    pub checkpoint: Option<String>,
    pub base: String,
    pub changes: Vec<RepositoryChange>,
    pub branches: BranchActions,
    pub published: Option<String>,
    pub truncated: bool,
}

#[derive(Serialize)]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub struct RepositoryChange {
    pub id: String,
    pub label: String,
    pub header: String,
    pub hunks: Vec<String>,
    pub editable: bool,
}

impl RepositoryChange {
    fn patch(&self, hunk: Option<u32>) -> CoreResult<String> {
        let body = match hunk {
            Some(index) => self
                .hunks
                .get(index as usize)
                .ok_or_else(|| Error::other("unknown hunk"))?
                .to_owned(),
            None => self.hunks.concat(),
        };
        Ok(format!("{}{body}", self.header))
    }
}

const LIMIT: usize = 128 * 1024;

async fn git(root: &Path, args: &[&str]) -> CoreResult<(String, bool)> {
    let (out, truncated) = run_git(root, args, Stdio::null()).await?;
    Ok((out.trim_end().to_owned(), truncated))
}

async fn run_git(root: &Path, args: &[&str], input: Stdio) -> CoreResult<(String, bool)> {
    let mut cmd = Command::new("git");
    cmd.args(["--no-pager", "--no-optional-locks"]);
    if !matches!(args.first(), Some(&"push" | &"merge" | &"commit")) {
        cmd.args(["-c", "core.hooksPath=/dev/null"]);
    }
    cmd.args([
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.quotePath=false",
        "-c",
        "color.ui=false",
    ])
    .args(args);
    run_command(root, cmd, input).await
}

async fn run_command(root: &Path, mut cmd: Command, input: Stdio) -> CoreResult<(String, bool)> {
    for (key, _) in std::env::vars_os() {
        if key.to_string_lossy().starts_with("GIT_") {
            cmd.env_remove(key);
        }
    }
    let mut child = cmd
        .current_dir(root)
        .env("GIT_TERMINAL_PROMPT", "0")
        .env("GIT_NO_LAZY_FETCH", "1")
        .stdin(input)
        .stderr(Stdio::null())
        .stdout(Stdio::piped())
        .kill_on_drop(true)
        .spawn()?;
    let mut out = child
        .stdout
        .take()
        .ok_or_else(|| Error::other("git stdout unavailable"))?;
    let read = async {
        let mut bytes = Vec::new();
        (&mut out)
            .take((LIMIT + 1) as u64)
            .read_to_end(&mut bytes)
            .await?;
        let truncated = bytes.len() > LIMIT;
        if truncated {
            // A long merge summary must not interrupt Git or mask its exit status.
            tokio::io::copy(&mut out, &mut tokio::io::sink()).await?;
            bytes.truncate(LIMIT);
        }
        if !child.wait().await?.success() {
            return Err(Error::other(
                "Repository operation failed. Check the repository and refresh.",
            ));
        }
        Ok((
            String::from_utf8_lossy(&bytes).into_owned(),
            truncated || std::str::from_utf8(&bytes).is_err(),
        ))
    };
    Ok(tokio::time::timeout(Duration::from_secs(60), read)
        .await
        .map_err(|_| Error::other("Git timed out"))??)
}

async fn head(root: &Path) -> CoreResult<String> {
    if !root.join(".git").exists()
        || !git(root, &["rev-parse", "--show-prefix"])
            .await?
            .0
            .is_empty()
    {
        return Err(Error::other("select the repository root").into());
    }
    let commit = git(root, &["rev-parse", "--verify", "HEAD^{commit}"])
        .await?
        .0;
    if !matches!(commit.len(), 40 | 64) || !commit.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(Error::other("expected a commit").into());
    }
    Ok(commit)
}

async fn changes(root: &Path, base: &str) -> CoreResult<(Vec<RepositoryChange>, bool)> {
    let (diff, clipped) = run_git(
        root,
        &[
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--full-index",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--ignore-submodules=dirty",
            base,
            "--",
        ],
        Stdio::null(),
    )
    .await?;
    let mut files = Vec::new();
    // Unified diff prefixes every hunk line, including lines starting with "diff --git".
    let mut starts = diff
        .match_indices("diff --git ")
        .filter_map(|(i, _)| (i == 0 || diff.as_bytes()[i - 1] == b'\n').then_some(i))
        .chain(std::iter::once(diff.len()))
        .peekable();
    while let (Some(start), Some(&end)) = (starts.next(), starts.peek()) {
        let patch = &diff[start..end];
        let label = patch
            .lines()
            .find_map(|line| line.strip_prefix("+++ b/"))
            .or_else(|| patch.lines().find_map(|line| line.strip_prefix("--- a/")))
            .or_else(|| patch.lines().next())
            .unwrap_or_default()
            .trim_end();
        let mut boundaries = patch
            .match_indices("\n@@ ")
            .map(|(i, _)| i + 1)
            .chain(std::iter::once(patch.len()))
            .peekable();
        let header = &patch[..*boundaries.peek().unwrap_or(&patch.len())];
        let mut hunks = Vec::new();
        while let (Some(a), Some(&b)) = (boundaries.next(), boundaries.peek()) {
            hunks.push(patch[a..b].to_owned());
        }
        let editable = !clipped
            && !hunks.is_empty()
            && !header.contains(" 120000")
            && !header.contains(" 160000")
            && !header.contains("mode ");
        files.push(RepositoryChange {
            id: crate::sha256_hex(patch.as_bytes()),
            label: label.into(),
            header: header.to_owned(),
            hunks,
            editable,
        });
    }
    Ok((files, clipped))
}

async fn checkpoint(root: &Path, reference: &str) -> CoreResult<Option<String>> {
    let (sha, _) = git(root, &["for-each-ref", "--format=%(objectname)", reference]).await?;
    Ok((!sha.is_empty()).then_some(sha))
}

async fn save_checkpoint(
    root: &Path,
    reference: &str,
    commit: &str,
    previous: Option<&str>,
) -> CoreResult<()> {
    let (tree, _) = git(
        root,
        &[
            "-c",
            "user.name=Linnex",
            "-c",
            "user.email=linnex@localhost",
            "stash",
            "create",
            "Linnex checkpoint",
        ],
    )
    .await?;
    let snapshot = if tree.is_empty() { commit } else { &tree };
    git(
        root,
        &[
            "update-ref",
            "--create-reflog",
            reference,
            snapshot,
            previous.unwrap_or(""),
        ],
    )
    .await?;
    Ok(())
}

async fn apply(root: &Path, patch: &str, reverse: bool) -> CoreResult<()> {
    let mut input = tempfile::tempfile()?;
    input.write_all(patch.as_bytes())?;
    input.rewind()?;
    let mut args = vec!["apply", "--whitespace=nowarn"];
    if reverse {
        args.push("--reverse");
    }
    run_git(root, &args, input.into()).await?;
    Ok(())
}

impl WorkspaceScope {
    pub async fn repository(
        &self,
        revision: &str,
        action: RepositoryAction,
    ) -> CoreResult<RepositoryReview> {
        let binding = self
            .binding()?
            .filter(|b| b.revision == revision)
            .ok_or_else(|| Error::other("project folder changed"))?;
        let root = &binding.folder;
        let reference = |path: &Path| -> CoreResult<String> {
            let key = crate::sha256_hex(&serde_json::to_vec(&(
                &self.profile,
                &self.project_id,
                path,
            ))?);
            Ok(format!("refs/linnex/checkpoints/{key}"))
        };
        let ensure_current = || -> CoreResult<()> {
            if self.binding()?.as_ref() != Some(&binding)
                || Self::current(self.project_id.as_deref())? != *self
            {
                return Err(Error::other("project folder changed").into());
            }
            Ok(())
        };
        let mut compare = None;
        let mut published = None;
        let target = match action {
            RepositoryAction::Inspect => root.clone(),
            RepositoryAction::Branch {
                head,
                branch,
                operation,
            } => {
                published =
                    branches::perform(root, &head, &branch, operation, ensure_current).await?;
                root.clone()
            }
            RepositoryAction::Compare { checkpoint } => {
                compare = Some(checkpoint);
                root.clone()
            }
            RepositoryAction::Checkpoint {
                head: expected,
                previous,
            } => {
                let commit = head(root).await?;
                if commit != expected || previous != checkpoint(root, &reference(root)?).await? {
                    return Err(Error::other("HEAD changed").into());
                }
                ensure_current()?;
                save_checkpoint(root, &reference(root)?, &commit, previous.as_deref()).await?;
                root.clone()
            }
            RepositoryAction::Restore {
                ref base,
                ref id,
                hunk,
            }
            | RepositoryAction::Transfer {
                ref base,
                ref id,
                hunk,
            } => {
                let restore = matches!(action, RepositoryAction::Restore { .. });
                let commit = head(root).await?;
                if *base != commit {
                    if checkpoint(root, &reference(root)?).await?.as_ref() != Some(base) {
                        return Err(Error::other("checkpoint changed").into());
                    }
                    compare = Some(base.clone());
                }
                let destination = if restore {
                    root
                } else {
                    let other = binding
                        .alternate
                        .as_ref()
                        .ok_or_else(|| Error::other("no linked workspace"))?;
                    if head(other).await? != commit
                        || git(
                            other,
                            &["rev-parse", "--path-format=absolute", "--git-common-dir"],
                        )
                        .await?
                            != git(
                                root,
                                &["rev-parse", "--path-format=absolute", "--git-common-dir"],
                            )
                            .await?
                    {
                        return Err(Error::other("worktrees diverged").into());
                    }
                    other
                };
                // Rebuild the exact patch locally. The UI supplies no path, patch bytes or Git options.
                let (files, _) = changes(root, base).await?;
                let file = files
                    .into_iter()
                    .find(|f| f.editable && f.id == *id)
                    .ok_or_else(|| Error::other("diff changed"))?;
                ensure_current()?;
                apply(destination, &file.patch(hunk)?, restore).await?;
                root.clone()
            }
            RepositoryAction::Switch => binding
                .alternate
                .clone()
                .ok_or_else(|| Error::other("no linked workspace"))?,
            RepositoryAction::Isolate { base } => {
                if binding.alternate.is_some() || head(root).await? != base {
                    return Err(Error::other(
                        "repository changed, refresh before creating a worktree",
                    )
                    .into());
                }
                let parent = root
                    .parent()
                    .ok_or_else(|| Error::other("no parent folder"))?;
                let id = uuid::Uuid::new_v4().simple().to_string();
                let folder = format!("linnex-{}", &id[..12]);
                let target = parent.join(&folder);
                let dest = target
                    .to_str()
                    .ok_or_else(|| Error::other("invalid worktree path"))?;
                git(
                    root,
                    &[
                        "worktree",
                        "add",
                        "--quiet",
                        "-b",
                        &format!("linnex/{}", &id[..12]),
                        dest,
                        &base,
                    ],
                )
                .await?;
                target
            }
        };
        let commit = head(&target).await?;
        let (branch, _) = git(&target, &["rev-parse", "--abbrev-ref", "HEAD"]).await?;
        let (status, clipped) = git(
            &target,
            &[
                "status",
                "--short",
                "--untracked-files=normal",
                "--ignore-submodules=dirty",
            ],
        )
        .await?;
        let checkpoint = checkpoint(&target, &reference(&target)?).await?;
        if compare.is_some() && compare != checkpoint {
            return Err(Error::other("checkpoint changed").into());
        }
        let base = compare.unwrap_or_else(|| commit.clone());
        let (changes, clipped_patch) = changes(&target, &base).await?;
        let branches =
            branches::inspect(&target, &branch, &changes, base == commit && !clipped_patch).await?;
        let (mut workspace, alternate) = if target == *root {
            ensure_current()?;
            (
                crate::workspace::workspace_info(root, binding.revision),
                binding.alternate,
            )
        } else {
            (self.bind(&target, Some(&binding))?, Some(root.clone()))
        };
        workspace.git_branch = Some(branch);
        Ok(RepositoryReview {
            workspace,
            head: commit,
            status,
            base,
            checkpoint,
            branches,
            published,
            changes,
            truncated: clipped || clipped_patch,
            alternate: alternate.map(|p| p.to_string_lossy().into_owned()),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn two_projects_keep_independent_checkouts_and_preserve_dirty_files() {
        let _guard = crate::test_env::guard();
        crate::test_env::login();
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("основной проект");
        fs::create_dir(&root).unwrap();
        let rt = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        rt.block_on(async {
            git(&root, &["init", "-q"]).await.unwrap();
            fs::write(root.join("notes.txt"), "initial\n").unwrap();
            let lines = (0..30).map(|i| format!("line {i}\n")).collect::<String>();
            fs::write(root.join("pieces.txt"), &lines).unwrap();
            fs::write(root.join("second file.txt"), "unchanged\n").unwrap();
            git(
                &root,
                &["add", "notes.txt", "second file.txt", "pieces.txt"],
            )
            .await
            .unwrap();
            git(
                &root,
                &[
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.test",
                    "commit",
                    "--no-gpg-sign",
                    "-qm",
                    "initial",
                ],
            )
            .await
            .unwrap();
            fs::write(root.join("notes.txt"), "uncommitted\n").unwrap();
            let mut paths = Vec::new();
            for id in ["red", "blue"] {
                let scope = WorkspaceScope::current(Some(id)).unwrap();
                let before = scope.select(&root).unwrap();
                let review = scope
                    .repository(&before.revision, RepositoryAction::Inspect)
                    .await
                    .unwrap();
                assert!(review.changes[0]
                    .patch(None)
                    .unwrap()
                    .contains("+uncommitted"));
                assert!(review.status.contains("notes.txt"));
                assert!(scope
                    .repository(
                        &before.revision,
                        RepositoryAction::Isolate { base: "old".into() }
                    )
                    .await
                    .is_err());
                let isolated = scope
                    .repository(
                        &before.revision,
                        RepositoryAction::Isolate { base: review.head },
                    )
                    .await
                    .unwrap();
                assert!(isolated.status.is_empty());
                assert_ne!(isolated.workspace.revision, before.revision);
                let path = Path::new(&isolated.workspace.workspace_folder).join("notes.txt");
                assert_eq!(fs::read_to_string(&path).unwrap(), "initial\n");
                fs::write(&path, id).unwrap();
                paths.push(path);
                assert!(scope
                    .repository(&before.revision, RepositoryAction::Switch)
                    .await
                    .is_err());
                let original = scope
                    .repository(&isolated.workspace.revision, RepositoryAction::Switch)
                    .await
                    .unwrap();
                assert_eq!(original.workspace.workspace_folder, before.workspace_folder);
                let back = scope
                    .repository(&original.workspace.revision, RepositoryAction::Switch)
                    .await
                    .unwrap();
                assert_eq!(
                    back.workspace.workspace_folder,
                    isolated.workspace.workspace_folder
                );
                assert!(back.changes[0]
                    .patch(None)
                    .unwrap()
                    .contains(&format!("+{id}")));
                if id == "red" {
                    let rev = &back.workspace.revision;
                    let save = || RepositoryAction::Checkpoint {
                        head: back.head.clone(),
                        previous: None,
                    };
                    let snapshot = scope
                        .repository(rev, save())
                        .await
                        .unwrap()
                        .checkpoint
                        .unwrap();
                    assert!(scope.repository(rev, save()).await.is_err());
                    let file = Path::new(&back.workspace.workspace_folder).join("second file.txt");
                    fs::write(&file, "chosen\n").unwrap();
                    let delta = scope
                        .repository(
                            rev,
                            RepositoryAction::Compare {
                                checkpoint: snapshot.clone(),
                            },
                        )
                        .await
                        .unwrap();
                    assert_eq!(delta.changes.len(), 1);
                    let change = &delta.changes[0];
                    assert_eq!(change.label, "second file.txt");
                    assert!(change.editable);
                    let transfer = || RepositoryAction::Transfer {
                        base: snapshot.clone(),
                        id: change.id.clone(),
                        hunk: None,
                    };
                    scope.repository(rev, transfer()).await.unwrap();
                    assert_eq!(
                        fs::read_to_string(root.join("second file.txt")).unwrap(),
                        "chosen\n"
                    );
                    assert!(scope.repository(rev, transfer()).await.is_err());
                    let undo = || RepositoryAction::Restore {
                        base: snapshot.clone(),
                        id: change.id.clone(),
                        hunk: None,
                    };
                    fs::write(&file, "edited during review").unwrap();
                    assert!(scope.repository(rev, undo()).await.is_err());
                    assert_eq!(fs::read_to_string(&file).unwrap(), "edited during review");
                    fs::write(&file, "chosen\n").unwrap();
                    let restored = scope.repository(rev, undo()).await.unwrap();
                    assert!(restored.changes.is_empty());
                    let pieces = file.with_file_name("pieces.txt");
                    let first = lines.replace("line 2\n", "modified\n");
                    let last = lines.replace("line 25\n", "end\n");
                    fs::write(&pieces, first.replace("line 25\n", "end\n")).unwrap();
                    let diff = scope
                        .repository(
                            rev,
                            RepositoryAction::Compare {
                                checkpoint: snapshot.clone(),
                            },
                        )
                        .await
                        .unwrap();
                    assert_eq!(diff.changes[0].hunks.len(), 2);
                    let id = diff.changes[0].id.clone();
                    let send = |hunk| RepositoryAction::Transfer {
                        base: snapshot.clone(),
                        id: id.clone(),
                        hunk: Some(hunk),
                    };
                    assert!(scope.repository(rev, send(2)).await.is_err());
                    scope.repository(rev, send(1)).await.unwrap();
                    assert_eq!(fs::read_to_string(root.join("pieces.txt")).unwrap(), last);
                    scope
                        .repository(
                            rev,
                            RepositoryAction::Restore {
                                base: snapshot,
                                id,
                                hunk: Some(1),
                            },
                        )
                        .await
                        .unwrap();
                    assert_eq!(fs::read_to_string(pieces).unwrap(), first);
                    assert_eq!(fs::read_to_string(&file).unwrap(), "unchanged\n");
                    assert_eq!(
                        fs::read_to_string(root.join("notes.txt")).unwrap(),
                        "uncommitted\n"
                    );
                }
            }
            assert_ne!(paths[0], paths[1]);
            assert_eq!(fs::read_to_string(&paths[0]).unwrap(), "red");
            assert_eq!(fs::read_to_string(&paths[1]).unwrap(), "blue");
            assert_eq!(
                fs::read_to_string(root.join("notes.txt")).unwrap(),
                "uncommitted\n"
            );
        });
    }
}
