//! Нативные исполнители локальных инструментов платформы.
//!
//! Каждая функция — чистая логика поверх `WorkspaceJail`, одинаковая на Windows/macOS/Linux:
//! никаких внешних утилит (bash, git, rg) — файловые операции на std::fs,
//! glob на ignore/globset, grep на движке ripgrep как библиотеки, diff на similar.

use std::fs;
use std::io::Read as _;
use std::path::{Path, PathBuf};

use globset::{Glob, GlobSetBuilder};
use grep_matcher::Matcher as _;
use grep_regex::RegexMatcherBuilder;
use ignore::WalkBuilder;
use serde::{Deserialize, Serialize};
use similar::TextDiff;
use thiserror::Error;

use crate::workspace_jail::{JailError, WorkspaceJail};

pub const MAX_READ_BYTES: usize = 512 * 1024;
pub const MAX_GREP_OUTPUT_BYTES: usize = 256 * 1024;
pub const MAX_GLOB_ENTRIES: usize = 2000;
pub const MAX_SHELL_OUTPUT_BYTES: usize = 256 * 1024;

#[derive(Debug, Error)]
pub enum ToolError {
    #[error("{0}")]
    Jail(#[from] JailError),
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("{0}")]
    Message(String),
}

impl From<&str> for ToolError {
    fn from(value: &str) -> Self {
        ToolError::Message(value.to_string())
    }
}

impl From<String> for ToolError {
    fn from(value: String) -> Self {
        ToolError::Message(value)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LocalToolOutcome {
    pub content: String,
    #[serde(default)]
    pub diff: Option<String>,
    #[serde(default)]
    pub files: Vec<OutcomeFile>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OutcomeFile {
    pub path: String,
    pub original_name: String,
    pub content_type: String,
}

fn ok(content: impl Into<String>) -> Result<LocalToolOutcome, ToolError> {
    Ok(LocalToolOutcome {
        content: content.into(),
        diff: None,
        files: vec![],
    })
}

// ---------- local_read ----------

/// Чтение текстового файла с диапазоном строк; бинарник — ошибка с подсказкой про upload.
pub fn execute_read(
    jail: &WorkspaceJail,
    path: &str,
    offset: usize,
    limit: usize,
    sensitive_confirmed: bool,
) -> Result<LocalToolOutcome, ToolError> {
    let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
    if resolved.is_dir() {
        return Err(ToolError::Message(format!(
            "path is a directory, use local_list_dir: {}",
            path
        )));
    }
    let file = fs::File::open(&resolved)?;
    let mut buf = Vec::new();
    file.take((MAX_READ_BYTES + 1) as u64)
        .read_to_end(&mut buf)?;
    let truncated_bytes = buf.len() > MAX_READ_BYTES;
    buf.truncate(MAX_READ_BYTES);

    let text = decode_text(&buf);
    if text.contains('\u{0}') {
        return Err(ToolError::Message(
            "file looks binary; use local_upload_file to pass it to platform tools".to_string(),
        ));
    }

    let lines: Vec<&str> = text.lines().collect();
    let total = lines.len();
    let start = offset.min(total);
    let end = if limit == 0 {
        total
    } else {
        (start + limit).min(total)
    };
    let mut out = String::new();
    for (idx, line) in lines[start..end].iter().enumerate() {
        out.push_str(&format!("{:>6} {}\n", start + idx + 1, line));
    }
    if end < total || truncated_bytes {
        out.push_str(&format!(
            "\n[показаны строки {}–{} из {}]",
            start + 1,
            end,
            total
        ));
    }
    ok(out)
}

/// Декодирование текста: UTF-8 → UTF-8-BOM → windows-1251 (кириллические файлы бухгалтерии)
/// — потери символов недопустимы в рабочем инструменте.
pub fn decode_text(bytes: &[u8]) -> String {
    if bytes.starts_with(b"\xef\xbb\xbf") {
        return String::from_utf8_lossy(&bytes[3..]).into_owned();
    }
    match std::str::from_utf8(bytes) {
        Ok(s) => s.to_string(),
        Err(_) => {
            let (cow, _, _) = encoding_rs::WINDOWS_1251.decode(bytes);
            cow.into_owned()
        }
    }
}

// ---------- local_write ----------

/// Запись файла целиком: возвращает unified diff для карточки подтверждения.
/// План записи файла — что будет на диске после execute_write.
pub struct WritePlan {
    pub resolved: PathBuf,
    /// Старое содержимое; пустое для нового файла — existed различает случаи.
    pub old_text: String,
    pub existed: bool,
    pub new_text: String,
}

/// Чистое вычисление записи без побочных эффектов — единая логика для исполнения
/// и diff-превью в permission-карточке: превью показывает ровно то, что запишется.
pub fn compute_write(
    jail: &WorkspaceJail,
    path: &str,
    content: &str,
    line_ending: LineEnding,
    sensitive_confirmed: bool,
) -> Result<WritePlan, ToolError> {
    let resolved = jail.check_file_access(path, false, sensitive_confirmed)?;
    let existed = resolved.exists();
    let old_text = if existed {
        decode_text(&fs::read(&resolved)?)
    } else {
        String::new()
    };
    let new_text = line_ending.apply(content);
    Ok(WritePlan {
        resolved,
        old_text,
        existed,
        new_text,
    })
}

pub fn execute_write(
    jail: &WorkspaceJail,
    path: &str,
    content: &str,
    line_ending: LineEnding,
    sensitive_confirmed: bool,
) -> Result<LocalToolOutcome, ToolError> {
    let plan = compute_write(jail, path, content, line_ending, sensitive_confirmed)?;
    let diff = unified_diff(&plan.old_text, &plan.new_text, path);
    if let Some(parent) = plan.resolved.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::write(&plan.resolved, plan.new_text.as_bytes())?;
    Ok(LocalToolOutcome {
        content: format!("written {} bytes to {}", plan.new_text.len(), path),
        diff: Some(diff),
        files: vec![],
    })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum LineEnding {
    Lf,
    Crlf,
    Preserve,
}

impl LineEnding {
    pub fn apply(self, content: &str) -> String {
        match self {
            LineEnding::Lf => content.replace("\r\n", "\n"),
            LineEnding::Crlf => content.replace("\r\n", "\n").replace('\n', "\r\n"),
            LineEnding::Preserve => content.to_string(),
        }
    }

    /// Определить преобладающее окончание строк существующего файла.
    pub fn detect(existing: &str) -> LineEnding {
        let crlf = existing.matches("\r\n").count();
        let lf = existing.replace("\r\n", "").matches('\n').count();
        if crlf > lf {
            LineEnding::Crlf
        } else {
            LineEnding::Lf
        }
    }
}

// ---------- local_edit ----------

/// Точная замена `old_string` на `new_string`; при неуникальном вхождении — ошибка
/// с числом вхождений (контракт передовых coding-агентов).
/// План точечной правки — итоговый текст и метаданные замены.
pub struct EditPlan {
    pub resolved: PathBuf,
    pub old_text: String,
    pub final_text: String,
    pub occurrences: usize,
    pub had_bom: bool,
}

/// Чистое вычисление замены без записи — единая логика семантики edit
/// (нормализация окончаний строк, уникальность вхождения) для исполнения и превью.
pub fn compute_edit(
    jail: &WorkspaceJail,
    path: &str,
    old_string: &str,
    new_string: &str,
    replace_all: bool,
    sensitive_confirmed: bool,
) -> Result<EditPlan, ToolError> {
    if old_string.is_empty() {
        return Err(ToolError::Message("old_string must not be empty".into()));
    }
    let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
    let original_bytes = fs::read(&resolved)?;
    let had_bom = original_bytes.starts_with(b"\xef\xbb\xbf");
    let old_text = decode_text(&original_bytes);
    let ending = LineEnding::detect(&old_text);

    let normalized_old = old_string.replace("\r\n", "\n");
    let haystack = old_text.replace("\r\n", "\n");
    let occurrences = haystack.matches(&normalized_old).count();
    if occurrences == 0 {
        return Err(ToolError::Message(
            "old_string not found in file; re-read the file and retry".into(),
        ));
    }
    if occurrences > 1 && !replace_all {
        return Err(ToolError::Message(format!(
            "old_string occurs {occurrences} times; pass replace_all=true or make it unique"
        )));
    }

    let normalized_new = new_string.replace("\r\n", "\n");
    let replaced = if replace_all {
        haystack.replace(&normalized_old, &normalized_new)
    } else {
        haystack.replacen(&normalized_old, &normalized_new, 1)
    };
    let final_text = if ending == LineEnding::Crlf {
        replaced.replace('\n', "\r\n")
    } else {
        replaced
    };
    Ok(EditPlan {
        resolved,
        old_text,
        final_text,
        occurrences,
        had_bom,
    })
}

pub fn execute_edit(
    jail: &WorkspaceJail,
    path: &str,
    old_string: &str,
    new_string: &str,
    replace_all: bool,
    sensitive_confirmed: bool,
) -> Result<LocalToolOutcome, ToolError> {
    let plan = compute_edit(jail, path, old_string, new_string, replace_all, sensitive_confirmed)?;
    let diff = unified_diff(&plan.old_text, &plan.final_text, path);

    let mut bytes = plan.final_text.into_bytes();
    if plan.had_bom {
        let mut with_bom = b"\xef\xbb\xbf".to_vec();
        with_bom.append(&mut bytes);
        bytes = with_bom;
    }
    fs::write(&plan.resolved, bytes)?;
    Ok(LocalToolOutcome {
        content: format!(
            "edited {}: {} occurrence(s){}",
            path,
            plan.occurrences,
            if replace_all { " replaced" } else { "" }
        ),
        diff: Some(diff),
        files: vec![],
    })
}

/// Unified diff через similar; пустой для идентичных текстов.
pub fn unified_diff(old: &str, new: &str, path: &str) -> String {
    if old == new {
        return String::new();
    }
    TextDiff::from_lines(old, new)
        .unified_diff()
        .context_radius(3)
        .header(&format!("a/{path}"), &format!("b/{path}"))
        .to_string()
}

// ---------- local_list_dir ----------

pub fn execute_list_dir(
    jail: &WorkspaceJail,
    path: &str,
    depth: usize,
    include_hidden: bool,
) -> Result<LocalToolOutcome, ToolError> {
    let resolved = jail.resolve(path, true)?;
    if !resolved.is_dir() {
        return Err(ToolError::Message(format!("not a directory: {path}")));
    }
    let mut entries: Vec<String> = Vec::new();
    let depth = depth.max(1);
    collect_dir(&resolved, &resolved, 1, depth, include_hidden, &mut entries)?;
    entries.sort();
    if entries.len() > MAX_GLOB_ENTRIES {
        entries.truncate(MAX_GLOB_ENTRIES);
        entries.push(format!("[обрезано до {MAX_GLOB_ENTRIES} записей]"));
    }
    ok(entries.join("\n"))
}

fn collect_dir(
    root: &Path,
    dir: &Path,
    level: usize,
    max_depth: usize,
    include_hidden: bool,
    out: &mut Vec<String>,
) -> Result<(), ToolError> {
    if out.len() > MAX_GLOB_ENTRIES {
        return Ok(());
    }
    let mut items: Vec<PathBuf> = fs::read_dir(dir)?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .collect();
    items.sort();
    for item in items {
        let name = item
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_default();
        if !include_hidden && name.starts_with('.') {
            continue;
        }
        if name == "node_modules" || name == ".git" || name == "target" || name == "__pycache__" {
            continue;
        }
        let rel = item
            .strip_prefix(root)
            .unwrap_or(&item)
            .to_string_lossy()
            .to_string();
        if item.is_dir() {
            out.push(format!("{rel}/"));
            if level < max_depth {
                collect_dir(root, &item, level + 1, max_depth, include_hidden, out)?;
            }
        } else {
            let size = item.metadata().map(|m| m.len()).unwrap_or(0);
            out.push(format!("{rel} ({size} b)"));
        }
        if out.len() > MAX_GLOB_ENTRIES {
            break;
        }
    }
    Ok(())
}

// ---------- local_glob ----------

pub fn execute_glob(
    jail: &WorkspaceJail,
    pattern: &str,
    limit: usize,
) -> Result<LocalToolOutcome, ToolError> {
    if pattern.trim().is_empty() {
        return Err(ToolError::Message("glob pattern must not be empty".into()));
    }
    let glob = Glob::new(pattern).map_err(|e| ToolError::Message(format!("invalid glob: {e}")))?;
    let mut builder = GlobSetBuilder::new();
    builder.add(glob);
    let set = builder
        .build()
        .map_err(|e| ToolError::Message(format!("invalid glob: {e}")))?;

    let mut matches: Vec<(u64, String)> = Vec::new();
    let walker = WalkBuilder::new(jail.root())
        .hidden(false)
        .git_ignore(true)
        .git_exclude(true)
        .filter_entry(|e| {
            let name = e.file_name().to_string_lossy();
            name != ".git" && name != "node_modules" && name != "target"
        })
        .build();
    for entry in walker.flatten() {
        if entry.file_type().map(|t| t.is_dir()).unwrap_or(false) {
            continue;
        }
        let rel = match entry.path().strip_prefix(jail.root()) {
            Ok(r) => r.to_string_lossy().replace('\\', "/"),
            Err(_) => continue,
        };
        if set.is_match(&rel) {
            let modified = entry
                .metadata()
                .ok()
                .and_then(|m| m.modified().ok())
                .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                .map(|d| d.as_secs())
                .unwrap_or(0);
            matches.push((modified, rel));
        }
        if matches.len() >= MAX_GLOB_ENTRIES {
            break;
        }
    }
    matches.sort_by_key(|m| std::cmp::Reverse(m.0));
    let cap = limit.clamp(1, MAX_GLOB_ENTRIES);
    matches.truncate(cap);
    let lines: Vec<String> = matches.into_iter().map(|(_, p)| p).collect();
    if lines.is_empty() {
        return ok(format!("no files match pattern: {pattern}"));
    }
    ok(lines.join("\n"))
}

// ---------- local_grep ----------

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum GrepOutputMode {
    Content,
    FilesWithMatches,
    Count,
}

pub fn execute_grep(
    jail: &WorkspaceJail,
    pattern: &str,
    include_glob: Option<&str>,
    mode: GrepOutputMode,
    case_insensitive: bool,
    context_lines: usize,
    limit: usize,
) -> Result<LocalToolOutcome, ToolError> {
    if pattern.is_empty() {
        return Err(ToolError::Message("grep pattern must not be empty".into()));
    }
    let regex = RegexMatcherBuilder::new()
        .case_insensitive(case_insensitive)
        .build(pattern)
        .map_err(|e| ToolError::Message(format!("invalid regex: {e}")))?;

    let include_set = match include_glob {
        Some(g) if !g.trim().is_empty() => {
            let glob =
                Glob::new(g).map_err(|e| ToolError::Message(format!("invalid glob: {e}")))?;
            let mut b = GlobSetBuilder::new();
            b.add(glob);
            Some(
                b.build()
                    .map_err(|e| ToolError::Message(format!("invalid glob: {e}")))?,
            )
        }
        _ => None,
    };

    let mut out = String::new();
    let mut files_matched: Vec<String> = Vec::new();
    let mut total_bytes = 0usize;
    let cap = limit.clamp(1, 500);

    'walk: for entry in WalkBuilder::new(jail.root())
        .hidden(false)
        .git_ignore(true)
        .filter_entry(|e| {
            let name = e.file_name().to_string_lossy();
            name != ".git" && name != "node_modules" && name != "target"
        })
        .build()
        .flatten()
    {
        if entry.file_type().map(|t| !t.is_file()).unwrap_or(true) {
            continue;
        }
        if entry
            .metadata()
            .map(|m| m.len() > 4 * 1024 * 1024)
            .unwrap_or(false)
        {
            continue;
        }
        let rel = match entry.path().strip_prefix(jail.root()) {
            Ok(r) => r.to_string_lossy().replace('\\', "/"),
            Err(_) => continue,
        };
        if let Some(set) = &include_set {
            if !set.is_match(&rel) {
                continue;
            }
        }
        let bytes = match fs::read(entry.path()) {
            Ok(b) => b,
            Err(_) => continue,
        };
        if bytes.contains(&0u8) {
            continue;
        }
        let text = decode_text(&bytes);

        match mode {
            GrepOutputMode::FilesWithMatches => {
                if regex.find(text.as_bytes()).ok().flatten().is_some() {
                    files_matched.push(rel);
                    if files_matched.len() >= cap {
                        break 'walk;
                    }
                }
            }
            GrepOutputMode::Count => {
                let mut count = 0usize;
                let mut at = 0usize;
                while let Ok(Some(m)) = regex.find_at(text.as_bytes(), at) {
                    count += 1;
                    at = if m.end() > m.start() {
                        m.end()
                    } else {
                        m.end() + 1
                    };
                    if at >= text.len() {
                        break;
                    }
                }
                if count > 0 {
                    let line = format!("{rel}:{count}\n");
                    total_bytes += line.len();
                    out.push_str(&line);
                }
            }
            GrepOutputMode::Content => {
                let mut file_hits = 0usize;
                let lines: Vec<&str> = text.lines().collect();
                for (idx, line) in lines.iter().enumerate() {
                    if regex.find(line.as_bytes()).ok().flatten().is_none() {
                        continue;
                    }
                    file_hits += 1;
                    let ctx_start = idx.saturating_sub(context_lines);
                    let ctx_end = (idx + context_lines + 1).min(lines.len());
                    for (n, line_text) in lines.iter().enumerate().take(ctx_end).skip(ctx_start) {
                        let chunk = format!("{rel}:{}: {}\n", n + 1, line_text);
                        total_bytes += chunk.len();
                        out.push_str(&chunk);
                        if total_bytes > MAX_GREP_OUTPUT_BYTES {
                            out.push_str("[output truncated]\n");
                            break 'walk;
                        }
                    }
                    if file_hits >= cap {
                        out.push_str("[match limit reached]\n");
                        break 'walk;
                    }
                }
            }
        }
    }

    match mode {
        GrepOutputMode::FilesWithMatches => {
            if files_matched.is_empty() {
                return ok(format!("no files contain pattern: {pattern}"));
            }
            ok(files_matched.join("\n"))
        }
        _ => {
            if out.is_empty() {
                return ok(format!("no matches for pattern: {pattern}"));
            }
            ok(out)
        }
    }
}

// ---------- local_move / local_delete / local_mkdir ----------

pub fn execute_move(
    jail: &WorkspaceJail,
    from: &str,
    to: &str,
    sensitive_confirmed: bool,
) -> Result<LocalToolOutcome, ToolError> {
    let src = jail.check_file_access(from, true, sensitive_confirmed)?;
    let dst = jail.resolve(to, false)?;
    if dst.exists() {
        return Err(ToolError::Message(format!("target already exists: {to}")));
    }
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::rename(&src, &dst)?;
    ok(format!("moved {from} → {to}"))
}

pub fn execute_delete(
    jail: &WorkspaceJail,
    path: &str,
    recursive: bool,
    sensitive_confirmed: bool,
) -> Result<LocalToolOutcome, ToolError> {
    let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
    if resolved == jail.root() {
        return Err(ToolError::Message(
            "refusing to delete the workspace root".into(),
        ));
    }
    if resolved.is_dir() {
        if !recursive {
            return Err(ToolError::Message(
                "path is a directory; pass recursive=true after user confirmation".into(),
            ));
        }
        fs::remove_dir_all(&resolved)?;
    } else {
        fs::remove_file(&resolved)?;
    }
    ok(format!("deleted {path}"))
}

pub fn execute_mkdir(jail: &WorkspaceJail, path: &str) -> Result<LocalToolOutcome, ToolError> {
    let resolved = jail.resolve(path, false)?;
    fs::create_dir_all(&resolved)?;
    ok(format!("created directory {path}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    fn setup() -> (TempDir, WorkspaceJail) {
        let dir = TempDir::new().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        (dir, jail)
    }

    #[test]
    fn read_numbered_lines() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "one\ntwo\nthree\n").unwrap();
        let out = execute_read(&jail, "a.txt", 0, 0, false).unwrap();
        assert!(out.content.contains("1 one"));
        assert!(out.content.contains("3 three"));
    }

    #[test]
    fn read_line_range() {
        let (dir, jail) = setup();
        let text: String = (1..=100).map(|i| format!("line{i}\n")).collect();
        fs::write(dir.path().join("big.txt"), text).unwrap();
        let out = execute_read(&jail, "big.txt", 10, 5, false).unwrap();
        assert!(out.content.contains("line11"));
        assert!(!out.content.contains("line20\n"));
        assert!(out.content.contains("из 100"));
    }

    #[test]
    fn read_binary_rejected() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("bin.dat"), [0u8, 1, 2, 159, 146, 150]).unwrap();
        let err = execute_read(&jail, "bin.dat", 0, 0, false).unwrap_err();
        assert!(err.to_string().contains("binary"));
    }

    #[test]
    fn read_windows1251_decoded() {
        let (dir, jail) = setup();
        // "Привет" в windows-1251
        let bytes: Vec<u8> = vec![0xCF, 0xF0, 0xE8, 0xE2, 0xE5, 0xF2];
        fs::write(dir.path().join("legacy.txt"), &bytes).unwrap();
        let out = execute_read(&jail, "legacy.txt", 0, 0, false).unwrap();
        assert!(out.content.contains("Привет"), "got: {}", out.content);
    }

    #[test]
    fn read_utf8_bom() {
        let (dir, jail) = setup();
        let mut bytes = b"\xef\xbb\xbfhello".to_vec();
        fs::write(dir.path().join("bom.txt"), &bytes).unwrap();
        let out = execute_read(&jail, "bom.txt", 0, 0, false).unwrap();
        assert!(out.content.contains("hello"));
        bytes.clear();
    }

    #[test]
    fn write_creates_file_with_diff() {
        let (dir, jail) = setup();
        let out = execute_write(&jail, "new.txt", "hello\nworld\n", LineEnding::Lf, false).unwrap();
        assert!(out.diff.as_ref().unwrap().contains("+hello"));
        assert_eq!(
            fs::read_to_string(dir.path().join("new.txt")).unwrap(),
            "hello\nworld\n"
        );
    }

    #[test]
    fn write_creates_parent_dirs() {
        let (dir, jail) = setup();
        execute_write(&jail, "deep/nested/f.txt", "x", LineEnding::Lf, false).unwrap();
        assert!(dir.path().join("deep/nested/f.txt").exists());
    }

    #[test]
    fn write_crlf() {
        let (dir, jail) = setup();
        execute_write(&jail, "win.txt", "a\nb\n", LineEnding::Crlf, false).unwrap();
        assert_eq!(
            fs::read_to_string(dir.path().join("win.txt")).unwrap(),
            "a\r\nb\r\n"
        );
    }

    #[test]
    fn line_ending_detect() {
        assert_eq!(LineEnding::detect("a\r\nb\r\nc"), LineEnding::Crlf);
        assert_eq!(LineEnding::detect("a\nb\nc"), LineEnding::Lf);
    }

    #[test]
    fn edit_unique_replacement() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("e.txt"), "alpha beta gamma").unwrap();
        let out = execute_edit(&jail, "e.txt", "beta", "BETA", false, false).unwrap();
        assert_eq!(
            fs::read_to_string(dir.path().join("e.txt")).unwrap(),
            "alpha BETA gamma"
        );
        assert!(out.diff.unwrap().contains("-alpha beta gamma"));
    }

    #[test]
    fn edit_ambiguous_rejected() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("e.txt"), "x x x").unwrap();
        let err = execute_edit(&jail, "e.txt", "x", "y", false, false).unwrap_err();
        assert!(err.to_string().contains("3 times"));
    }

    #[test]
    fn edit_replace_all() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("e.txt"), "x x x").unwrap();
        execute_edit(&jail, "e.txt", "x", "y", true, false).unwrap();
        assert_eq!(
            fs::read_to_string(dir.path().join("e.txt")).unwrap(),
            "y y y"
        );
    }

    #[test]
    fn edit_missing_old_string() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("e.txt"), "abc").unwrap();
        let err = execute_edit(&jail, "e.txt", "zzz", "y", false, false).unwrap_err();
        assert!(err.to_string().contains("not found"));
    }

    #[test]
    fn edit_preserves_crlf() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("e.txt"), "a\r\nb\r\nc\r\n").unwrap();
        execute_edit(&jail, "e.txt", "b", "B", false, false).unwrap();
        let result = fs::read(dir.path().join("e.txt")).unwrap();
        let text = String::from_utf8(result).unwrap();
        assert!(text.contains("a\r\nB\r\nc\r\n"), "got: {:?}", text);
    }

    #[test]
    fn edit_preserves_bom() {
        let (dir, jail) = setup();
        let mut bytes = b"\xef\xbb\xbfabc".to_vec();
        fs::write(dir.path().join("e.txt"), &bytes).unwrap();
        execute_edit(&jail, "e.txt", "abc", "abd", false, false).unwrap();
        let result = fs::read(dir.path().join("e.txt")).unwrap();
        assert!(result.starts_with(b"\xef\xbb\xbf"));
        bytes.clear();
    }

    #[test]
    fn glob_matches_pattern() {
        let (dir, jail) = setup();
        fs::create_dir_all(dir.path().join("src")).unwrap();
        fs::write(dir.path().join("src/main.rs"), "fn main(){}").unwrap();
        fs::write(dir.path().join("README.md"), "hi").unwrap();
        let out = execute_glob(&jail, "**/*.rs", 100).unwrap();
        assert!(out.content.contains("src/main.rs"));
        assert!(!out.content.contains("README.md"));
    }

    #[test]
    fn glob_no_matches() {
        let (_dir, jail) = setup();
        let out = execute_glob(&jail, "**/*.nonexistent", 100).unwrap();
        assert!(out.content.contains("no files match"));
    }

    #[test]
    fn grep_content_mode() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "hello world\nbye\n").unwrap();
        let out =
            execute_grep(&jail, "hello", None, GrepOutputMode::Content, false, 0, 100).unwrap();
        assert!(out.content.contains("a.txt:1: hello world"));
    }

    #[test]
    fn grep_files_with_matches() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "needle here").unwrap();
        fs::write(dir.path().join("b.txt"), "nothing").unwrap();
        let out = execute_grep(
            &jail,
            "needle",
            None,
            GrepOutputMode::FilesWithMatches,
            false,
            0,
            100,
        )
        .unwrap();
        assert!(out.content.contains("a.txt"));
        assert!(!out.content.contains("b.txt"));
    }

    #[test]
    fn grep_count_mode() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "x x x").unwrap();
        let out = execute_grep(&jail, "x", None, GrepOutputMode::Count, false, 0, 100).unwrap();
        assert!(out.content.contains("a.txt:3"));
    }

    #[test]
    fn grep_case_insensitive() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "Hello HELLO hello").unwrap();
        let out = execute_grep(&jail, "hello", None, GrepOutputMode::Count, true, 0, 100).unwrap();
        assert!(out.content.contains("a.txt:3"));
    }

    #[test]
    fn grep_include_glob_filter() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.rs"), "fn main").unwrap();
        fs::write(dir.path().join("a.txt"), "fn main").unwrap();
        let out = execute_grep(
            &jail,
            "fn",
            Some("*.rs"),
            GrepOutputMode::FilesWithMatches,
            false,
            0,
            100,
        )
        .unwrap();
        assert!(out.content.contains("a.rs"));
        assert!(!out.content.contains("a.txt"));
    }

    #[test]
    fn grep_skips_binary() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("bin.dat"), [b'h', b'i', 0u8, b'x']).unwrap();
        let out = execute_grep(
            &jail,
            "hi",
            None,
            GrepOutputMode::FilesWithMatches,
            false,
            0,
            100,
        )
        .unwrap();
        assert!(out.content.contains("no files contain"));
    }

    #[test]
    fn grep_invalid_regex_error() {
        let (_dir, jail) = setup();
        let err =
            execute_grep(&jail, "([", None, GrepOutputMode::Content, false, 0, 100).unwrap_err();
        assert!(err.to_string().contains("invalid regex"));
    }

    #[test]
    fn list_dir_depth_and_sizes() {
        let (dir, jail) = setup();
        fs::create_dir_all(dir.path().join("src/inner")).unwrap();
        fs::write(dir.path().join("src/main.rs"), "12345").unwrap();
        fs::write(dir.path().join("src/inner/deep.rs"), "x").unwrap();
        let shallow = execute_list_dir(&jail, ".", 1, false).unwrap();
        assert!(shallow.content.contains("src/"));
        assert!(!shallow.content.contains("deep.rs"));
        let deep = execute_list_dir(&jail, ".", 3, false).unwrap();
        assert!(deep.content.contains("inner/deep.rs"));
        assert!(deep.content.contains("main.rs (5 b)"));
    }

    #[test]
    fn list_dir_skips_hidden_and_noise() {
        let (dir, jail) = setup();
        fs::create_dir_all(dir.path().join(".git")).unwrap();
        fs::create_dir_all(dir.path().join("node_modules")).unwrap();
        fs::write(dir.path().join(".hidden"), "x").unwrap();
        fs::write(dir.path().join("visible.txt"), "x").unwrap();
        let out = execute_list_dir(&jail, ".", 2, false).unwrap();
        assert!(!out.content.contains(".hidden"));
        assert!(!out.content.contains(".git"));
        assert!(!out.content.contains("node_modules"));
        assert!(out.content.contains("visible.txt"));
    }

    #[test]
    fn move_file() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "x").unwrap();
        execute_move(&jail, "a.txt", "b.txt", false).unwrap();
        assert!(!dir.path().join("a.txt").exists());
        assert!(dir.path().join("b.txt").exists());
    }

    #[test]
    fn move_to_existing_rejected() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "x").unwrap();
        fs::write(dir.path().join("b.txt"), "y").unwrap();
        assert!(execute_move(&jail, "a.txt", "b.txt", false).is_err());
    }

    #[test]
    fn delete_file_and_dir() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "x").unwrap();
        execute_delete(&jail, "a.txt", false, false).unwrap();
        assert!(!dir.path().join("a.txt").exists());
        fs::create_dir_all(dir.path().join("d/inner")).unwrap();
        assert!(execute_delete(&jail, "d", false, false).is_err());
        execute_delete(&jail, "d", true, false).unwrap();
        assert!(!dir.path().join("d").exists());
    }

    #[test]
    fn delete_root_refused() {
        let (_dir, jail) = setup();
        let err = execute_delete(&jail, ".", true, false).unwrap_err();
        assert!(err.to_string().contains("workspace root") || err.to_string().contains("escape"));
    }

    #[test]
    fn mkdir_nested() {
        let (dir, jail) = setup();
        execute_mkdir(&jail, "a/b/c").unwrap();
        assert!(dir.path().join("a/b/c").is_dir());
    }

    #[test]
    fn jail_escape_rejected_in_all_tools() {
        let (_dir, jail) = setup();
        assert!(execute_read(&jail, "../x", 0, 0, false).is_err());
        assert!(execute_write(&jail, "../x", "y", LineEnding::Lf, false).is_err());
        assert!(execute_edit(&jail, "../x", "a", "b", false, false).is_err());
        assert!(execute_move(&jail, "../x", "y", false).is_err());
        assert!(execute_delete(&jail, "../x", false, false).is_err());
        assert!(execute_mkdir(&jail, "../x").is_err());
    }

    #[test]
    fn sensitive_file_requires_confirmation() {
        let (dir, jail) = setup();
        fs::write(dir.path().join(".env"), "S=1").unwrap();
        assert!(execute_read(&jail, ".env", 0, 0, false).is_err());
        assert!(execute_read(&jail, ".env", 0, 0, true).is_ok());
        assert!(execute_write(&jail, ".env.local", "x", LineEnding::Lf, false).is_err());
    }
}
