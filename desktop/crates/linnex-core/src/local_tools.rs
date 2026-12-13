//! Нативные исполнители локальных инструментов поверх `WorkspaceJail`.
//!
//! Семантика аргументов — схемы `local_*` платформы (`contract.gen.rs`): строки читаются с 1,
//! поиск идёт от корня `path`. Никаких внешних утилит: std::fs, ignore/globset, движок ripgrep, similar.

use std::fs;
use std::io::Read as _;
use std::path::{Path, PathBuf};

use globset::{GlobBuilder, GlobMatcher};
use grep_matcher::Matcher as _;
use grep_regex::RegexMatcherBuilder;
use ignore::WalkBuilder;
use similar::TextDiff;
use thiserror::Error;

use crate::workspace_jail::{JailError, WorkspaceJail};

pub const MAX_READ_BYTES: usize = 512 * 1024;
pub const MAX_GREP_OUTPUT_BYTES: usize = 256 * 1024;
pub const MAX_LISTED_ENTRIES: usize = 2000;
pub const MAX_SHELL_OUTPUT_BYTES: usize = 256 * 1024;
const MAX_GREP_FILE_BYTES: u64 = 4 * 1024 * 1024;
const NOISE_DIRS: &[&str] = &[".git", "node_modules", "target", "__pycache__"];

#[derive(Debug, Error)]
pub enum ToolError {
    #[error("{0}")]
    Jail(#[from] JailError),
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("{0}")]
    Message(String),
}

pub type ToolResult = Result<String, ToolError>;

fn is_noise(name: &str) -> bool {
    NOISE_DIRS.contains(&name)
}

fn relative(root: &Path, path: &Path) -> String {
    path.strip_prefix(root)
        .unwrap_or(path)
        .to_string_lossy()
        .replace('\\', "/")
}

// ---------- local_read ----------

/// Строки файла с номерами с `offset` (с 1) по `limit` штук; бинарный файл — ошибка с подсказкой.
pub fn execute_read(
    jail: &WorkspaceJail,
    path: &str,
    offset: u64,
    limit: u64,
    sensitive_confirmed: bool,
) -> ToolResult {
    let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
    if resolved.is_dir() {
        return Err(ToolError::Message(format!(
            "path is a directory, use local_list_dir: {path}"
        )));
    }
    let mut buffer = Vec::new();
    fs::File::open(&resolved)?
        .take((MAX_READ_BYTES + 1) as u64)
        .read_to_end(&mut buffer)?;
    let truncated = buffer.len() > MAX_READ_BYTES;
    buffer.truncate(MAX_READ_BYTES);
    let text = decode_text(&buffer);
    if text.contains('\u{0}') {
        return Err(ToolError::Message(
            "file looks binary; use local_upload_file to pass it to platform tools".into(),
        ));
    }
    let lines: Vec<&str> = text.lines().collect();
    let total = lines.len();
    let start = usize::try_from(offset.saturating_sub(1))
        .map_err(|_| ToolError::Message("offset out of range".into()))?
        .min(total);
    let count =
        usize::try_from(limit).map_err(|_| ToolError::Message("limit out of range".into()))?;
    let end = start.saturating_add(count).min(total);
    let mut output = String::new();
    for (index, line) in lines[start..end].iter().enumerate() {
        output.push_str(&format!("{:>6} {}\n", start + index + 1, line));
    }
    if end < total || start > 0 || truncated {
        output.push_str(&format!("\n[lines {}–{} of {}]", start + 1, end, total));
    }
    Ok(output)
}

/// UTF-8, UTF-8 с BOM, иначе windows-1251: кириллица бухгалтерских файлов не теряется.
pub fn decode_text(bytes: &[u8]) -> String {
    if let Some(rest) = bytes.strip_prefix(b"\xef\xbb\xbf") {
        return String::from_utf8_lossy(rest).into_owned();
    }
    match std::str::from_utf8(bytes) {
        Ok(text) => text.to_string(),
        Err(_) => encoding_rs::WINDOWS_1251.decode(bytes).0.into_owned(),
    }
}

// ---------- local_write ----------

/// Что окажется на диске после записи: превью подтверждения показывает ровно это.
pub struct WritePlan {
    pub resolved: PathBuf,
    pub old_text: Option<String>,
    pub new_text: String,
}

pub fn compute_write(
    jail: &WorkspaceJail,
    path: &str,
    content: &str,
    sensitive_confirmed: bool,
) -> Result<WritePlan, ToolError> {
    let resolved = jail.check_file_access(path, false, sensitive_confirmed)?;
    let old_text = if resolved.exists() {
        Some(decode_text(&fs::read(&resolved)?))
    } else {
        None
    };
    Ok(WritePlan {
        resolved,
        old_text,
        new_text: content.to_string(),
    })
}

pub fn execute_write(
    jail: &WorkspaceJail,
    path: &str,
    content: &str,
    sensitive_confirmed: bool,
) -> ToolResult {
    let plan = compute_write(jail, path, content, sensitive_confirmed)?;
    if let Some(parent) = plan.resolved.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::write(&plan.resolved, plan.new_text.as_bytes())?;
    Ok(format!("written {} bytes to {path}", plan.new_text.len()))
}

// ---------- local_edit ----------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LineEnding {
    Lf,
    Crlf,
}

impl LineEnding {
    /// Преобладающее окончание строк файла: правка его сохраняет.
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

/// Точечная правка: итоговый текст и число вхождений.
pub struct EditPlan {
    pub resolved: PathBuf,
    pub old_text: String,
    pub final_text: String,
    pub occurrences: usize,
    pub had_bom: bool,
}

/// Замена `search_text` на `replacement_text` без записи: одна семантика для исполнения и превью.
pub fn compute_edit(
    jail: &WorkspaceJail,
    path: &str,
    search_text: &str,
    replacement_text: &str,
    replace_all: bool,
    sensitive_confirmed: bool,
) -> Result<EditPlan, ToolError> {
    if search_text.is_empty() {
        return Err(ToolError::Message("search_text must not be empty".into()));
    }
    let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
    let original_bytes = fs::read(&resolved)?;
    let had_bom = original_bytes.starts_with(b"\xef\xbb\xbf");
    let old_text = decode_text(&original_bytes);
    let ending = LineEnding::detect(&old_text);

    let normalized_old = search_text.replace("\r\n", "\n");
    let haystack = old_text.replace("\r\n", "\n");
    let occurrences = haystack.matches(&normalized_old).count();
    if occurrences == 0 {
        return Err(ToolError::Message(
            "search_text not found in file; re-read the file and retry".into(),
        ));
    }
    if occurrences > 1 && !replace_all {
        return Err(ToolError::Message(format!(
            "search_text occurs {occurrences} times; pass replace_all=true or make it unique"
        )));
    }
    let normalized_new = replacement_text.replace("\r\n", "\n");
    let replaced = if replace_all {
        haystack.replace(&normalized_old, &normalized_new)
    } else {
        haystack.replacen(&normalized_old, &normalized_new, 1)
    };
    let final_text = match ending {
        LineEnding::Crlf => replaced.replace('\n', "\r\n"),
        LineEnding::Lf => replaced,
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
    search_text: &str,
    replacement_text: &str,
    replace_all: bool,
    sensitive_confirmed: bool,
) -> ToolResult {
    let plan = compute_edit(
        jail,
        path,
        search_text,
        replacement_text,
        replace_all,
        sensitive_confirmed,
    )?;
    let mut bytes = Vec::new();
    if plan.had_bom {
        bytes.extend_from_slice(b"\xef\xbb\xbf");
    }
    bytes.extend_from_slice(plan.final_text.as_bytes());
    fs::write(&plan.resolved, bytes)?;
    Ok(format!(
        "edited {path}: {} occurrence(s) replaced",
        plan.occurrences
    ))
}

/// Unified diff; пустой для одинаковых текстов.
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
    depth: u64,
    include_hidden: bool,
) -> ToolResult {
    let resolved = jail.resolve(path, true)?;
    if !resolved.is_dir() {
        return Err(ToolError::Message(format!("not a directory: {path}")));
    }
    let max_depth =
        usize::try_from(depth).map_err(|_| ToolError::Message("depth out of range".into()))?;
    let mut entries: Vec<String> = Vec::new();
    collect_dir(
        &resolved,
        &resolved,
        1,
        max_depth,
        include_hidden,
        &mut entries,
    )?;
    let truncated = entries.len() > MAX_LISTED_ENTRIES;
    entries.truncate(MAX_LISTED_ENTRIES);
    if truncated {
        entries.push(format!("[truncated to {MAX_LISTED_ENTRIES} entries]"));
    }
    Ok(entries.join("\n"))
}

fn collect_dir(
    root: &Path,
    dir: &Path,
    level: usize,
    max_depth: usize,
    include_hidden: bool,
    out: &mut Vec<String>,
) -> Result<(), ToolError> {
    let mut items = fs::read_dir(dir)?
        .map(|entry| entry.map(|entry| entry.path()))
        .collect::<Result<Vec<PathBuf>, std::io::Error>>()?;
    items.sort();
    for item in items {
        if out.len() > MAX_LISTED_ENTRIES {
            return Ok(());
        }
        let name = item
            .file_name()
            .map(|name| name.to_string_lossy().to_string())
            .ok_or_else(|| ToolError::Message(format!("entry without name: {}", item.display())))?;
        if (!include_hidden && name.starts_with('.')) || is_noise(&name) {
            continue;
        }
        let rel = relative(root, &item);
        if item.is_dir() {
            out.push(format!("{rel}/"));
            if level < max_depth {
                collect_dir(root, &item, level + 1, max_depth, include_hidden, out)?;
            }
        } else {
            let size = fs::symlink_metadata(&item)?.len();
            out.push(format!("{rel} ({size} b)"));
        }
    }
    Ok(())
}

// ---------- local_glob ----------

/// Glob с семантикой оболочки: `*` не переходит границу каталога, `**` — переходит.
fn glob_matcher(pattern: &str) -> Result<GlobMatcher, ToolError> {
    GlobBuilder::new(pattern)
        .literal_separator(true)
        .build()
        .map(|glob| glob.compile_matcher())
        .map_err(|err| ToolError::Message(format!("invalid glob {pattern:?}: {err}")))
}

/// Фильтр файлов поиска: шаблон без `/` сверяется с именем файла, как у ripgrep `-g`.
struct FileFilter {
    matcher: GlobMatcher,
    by_name: bool,
}

impl FileFilter {
    fn new(pattern: &str) -> Result<Self, ToolError> {
        Ok(Self {
            matcher: glob_matcher(pattern)?,
            by_name: !pattern.contains('/'),
        })
    }

    fn accepts(&self, path: &Path, rel: &str) -> bool {
        if self.by_name {
            path.file_name()
                .is_some_and(|name| self.matcher.is_match(name))
        } else {
            self.matcher.is_match(rel)
        }
    }
}

fn walker(root: &Path) -> ignore::Walk {
    WalkBuilder::new(root)
        .hidden(false)
        .git_ignore(true)
        .git_exclude(true)
        .filter_entry(|entry| !is_noise(&entry.file_name().to_string_lossy()))
        .build()
}

/// Файлы под `path`, совпавшие с glob относительно этого корня; свежие изменения первыми.
pub fn execute_glob(jail: &WorkspaceJail, path: &str, pattern: &str) -> ToolResult {
    let root = jail.resolve(path, true)?;
    let matcher = glob_matcher(pattern)?;
    let mut matches: Vec<(std::time::SystemTime, String)> = Vec::new();
    for entry in walker(&root) {
        let entry = entry.map_err(|err| ToolError::Message(format!("walk: {err}")))?;
        if entry.file_type().is_some_and(|kind| kind.is_dir()) {
            continue;
        }
        let rel = relative(&root, entry.path());
        if !matcher.is_match(&rel) {
            continue;
        }
        let modified = entry
            .metadata()
            .map_err(|err| ToolError::Message(format!("metadata {rel}: {err}")))?
            .modified()?;
        matches.push((modified, rel));
        if matches.len() >= MAX_LISTED_ENTRIES {
            break;
        }
    }
    if matches.is_empty() {
        return Ok(format!("no files match pattern: {pattern}"));
    }
    matches.sort_by_key(|(modified, _)| std::cmp::Reverse(*modified));
    Ok(matches
        .into_iter()
        .map(|(_, rel)| rel)
        .collect::<Vec<_>>()
        .join("\n"))
}

// ---------- local_grep ----------

pub struct GrepQuery<'a> {
    pub path: &'a str,
    pub pattern: &'a str,
    pub glob_pattern: Option<&'a str>,
    pub case_insensitive: bool,
    pub context_lines: u64,
    pub max_results: u64,
}

/// Совпадения регулярного выражения в файлах под `path`: `файл:строка: текст` с контекстом.
pub fn execute_grep(jail: &WorkspaceJail, query: &GrepQuery<'_>) -> ToolResult {
    let root = jail.resolve(query.path, true)?;
    let matcher = RegexMatcherBuilder::new()
        .case_insensitive(query.case_insensitive)
        .build(query.pattern)
        .map_err(|err| ToolError::Message(format!("invalid regex: {err}")))?;
    let file_filter = query.glob_pattern.map(FileFilter::new).transpose()?;
    let context = usize::try_from(query.context_lines)
        .map_err(|_| ToolError::Message("context_lines out of range".into()))?;
    let limit = usize::try_from(query.max_results)
        .map_err(|_| ToolError::Message("max_results out of range".into()))?;

    let mut output = String::new();
    let mut hits = 0usize;
    let mut unreadable = 0usize;
    'files: for entry in walker(&root) {
        let entry = entry.map_err(|err| ToolError::Message(format!("walk: {err}")))?;
        if !entry.file_type().is_some_and(|kind| kind.is_file()) {
            continue;
        }
        let rel = relative(&root, entry.path());
        if file_filter
            .as_ref()
            .is_some_and(|filter| !filter.accepts(entry.path(), &rel))
        {
            continue;
        }
        let bytes = match fs::metadata(entry.path()) {
            Ok(meta) if meta.len() > MAX_GREP_FILE_BYTES => continue,
            Ok(_) => match fs::read(entry.path()) {
                Ok(bytes) => bytes,
                Err(_) => {
                    unreadable += 1;
                    continue;
                }
            },
            Err(_) => {
                unreadable += 1;
                continue;
            }
        };
        if bytes.contains(&0u8) {
            continue;
        }
        let text = decode_text(&bytes);
        let lines: Vec<&str> = text.lines().collect();
        for (index, line) in lines.iter().enumerate() {
            let found = matcher
                .find(line.as_bytes())
                .map_err(|err| ToolError::Message(format!("regex: {err}")))?;
            if found.is_none() {
                continue;
            }
            hits += 1;
            let from = index.saturating_sub(context);
            let to = (index + context + 1).min(lines.len());
            for (number, text_line) in lines.iter().enumerate().take(to).skip(from) {
                output.push_str(&format!("{rel}:{}: {text_line}\n", number + 1));
            }
            if output.len() > MAX_GREP_OUTPUT_BYTES {
                output.push_str("[output truncated]\n");
                break 'files;
            }
            if hits >= limit {
                output.push_str("[match limit reached]\n");
                break 'files;
            }
        }
    }
    if unreadable > 0 {
        output.push_str(&format!("[{unreadable} unreadable file(s) skipped]\n"));
    }
    if hits == 0 {
        output.insert_str(0, &format!("no matches for pattern: {}\n", query.pattern));
    }
    Ok(output)
}

// ---------- local_move / local_delete / local_mkdir ----------

pub fn execute_move(
    jail: &WorkspaceJail,
    from: &str,
    to: &str,
    sensitive_confirmed: bool,
) -> ToolResult {
    let source = jail.check_file_access(from, true, sensitive_confirmed)?;
    let target = jail.check_file_access(to, false, sensitive_confirmed)?;
    if target.exists() {
        return Err(ToolError::Message(format!("target already exists: {to}")));
    }
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::rename(&source, &target)?;
    Ok(format!("moved {from} → {to}"))
}

pub fn execute_delete(
    jail: &WorkspaceJail,
    path: &str,
    recursive: bool,
    sensitive_confirmed: bool,
) -> ToolResult {
    recycle(jail, path, recursive, sensitive_confirmed, |item| {
        trash::delete(item)
            .map_err(|err| ToolError::Message(format!("cannot move to system trash: {err}")))
    })
}

fn recycle(
    jail: &WorkspaceJail,
    path: &str,
    recursive: bool,
    sensitive_confirmed: bool,
    move_to_trash: impl FnOnce(&Path) -> Result<(), ToolError>,
) -> ToolResult {
    let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
    if resolved == jail.root() {
        return Err(ToolError::Message(
            "refusing to delete the workspace root".into(),
        ));
    }
    if resolved.is_dir() && !recursive {
        return Err(ToolError::Message(
            "path is a directory; pass recursive=true after user confirmation".into(),
        ));
    }
    // Never remove permanently when the platform cannot provide a recycle bin.
    move_to_trash(&resolved)?;
    Ok(format!("moved {path} to system trash"))
}

pub fn execute_mkdir(jail: &WorkspaceJail, path: &str) -> ToolResult {
    let resolved = jail.resolve(path, false)?;
    fs::create_dir_all(&resolved)?;
    Ok(format!("created directory {path}"))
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

    fn grep(jail: &WorkspaceJail, pattern: &str, glob: Option<&str>, case: bool) -> String {
        execute_grep(
            jail,
            &GrepQuery {
                path: ".",
                pattern,
                glob_pattern: glob,
                case_insensitive: case,
                context_lines: 0,
                max_results: 100,
            },
        )
        .unwrap()
    }

    #[test]
    fn read_numbers_lines_from_one() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "one\ntwo\nthree\n").unwrap();
        let out = execute_read(&jail, "a.txt", 1, 400, false).unwrap();
        assert!(out.contains("     1 one"));
        assert!(out.contains("     3 three"));
        assert!(!out.contains("[lines"));
    }

    #[test]
    fn read_offset_is_one_based() {
        let (dir, jail) = setup();
        let text: String = (1..=100).map(|i| format!("line{i}\n")).collect();
        fs::write(dir.path().join("big.txt"), text).unwrap();
        let out = execute_read(&jail, "big.txt", 11, 5, false).unwrap();
        assert!(out.contains("    11 line11"));
        assert!(out.contains("    15 line15"));
        assert!(!out.contains("line16"));
        assert!(out.contains("[lines 11–15 of 100]"));
    }

    #[test]
    fn read_binary_rejected() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("bin.dat"), [0u8, 1, 2, 159, 146, 150]).unwrap();
        let err = execute_read(&jail, "bin.dat", 1, 400, false).unwrap_err();
        assert!(err.to_string().contains("binary"));
    }

    #[test]
    fn read_windows1251_and_bom_decoded() {
        let (dir, jail) = setup();
        let (cp1251, _, _) = encoding_rs::WINDOWS_1251.encode("Привет");
        fs::write(dir.path().join("legacy.txt"), cp1251.as_ref()).unwrap();
        fs::write(dir.path().join("bom.txt"), b"\xef\xbb\xbfhello").unwrap();
        assert!(execute_read(&jail, "legacy.txt", 1, 10, false)
            .unwrap()
            .contains("Привет"));
        let bom = execute_read(&jail, "bom.txt", 1, 10, false).unwrap();
        assert!(bom.contains("     1 hello"));
    }

    #[test]
    fn write_creates_file_and_parents() {
        let (dir, jail) = setup();
        let out = execute_write(&jail, "deep/nested/f.txt", "hello\n", false).unwrap();
        assert!(out.contains("written 6 bytes"));
        assert_eq!(
            fs::read_to_string(dir.path().join("deep/nested/f.txt")).unwrap(),
            "hello\n"
        );
    }

    #[test]
    fn compute_write_reports_previous_text() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "old").unwrap();
        let plan = compute_write(&jail, "a.txt", "new", false).unwrap();
        assert_eq!(plan.old_text.as_deref(), Some("old"));
        assert!(compute_write(&jail, "b.txt", "x", false)
            .unwrap()
            .old_text
            .is_none());
    }

    #[test]
    fn edit_unique_ambiguous_and_missing() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("e.txt"), "alpha beta x x").unwrap();
        execute_edit(&jail, "e.txt", "beta", "BETA", false, false).unwrap();
        assert!(fs::read_to_string(dir.path().join("e.txt"))
            .unwrap()
            .contains("BETA"));
        assert!(execute_edit(&jail, "e.txt", "x", "y", false, false).is_err());
        execute_edit(&jail, "e.txt", "x", "y", true, false).unwrap();
        assert_eq!(
            fs::read_to_string(dir.path().join("e.txt")).unwrap(),
            "alpha BETA y y"
        );
        assert!(execute_edit(&jail, "e.txt", "zzz", "y", false, false).is_err());
    }

    #[test]
    fn edit_preserves_crlf_and_bom() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("crlf.txt"), "a\r\nb\r\nc\r\n").unwrap();
        execute_edit(&jail, "crlf.txt", "b", "B", false, false).unwrap();
        assert_eq!(
            fs::read(dir.path().join("crlf.txt")).unwrap(),
            b"a\r\nB\r\nc\r\n"
        );
        fs::write(dir.path().join("bom.txt"), b"\xef\xbb\xbfabc").unwrap();
        execute_edit(&jail, "bom.txt", "abc", "abd", false, false).unwrap();
        assert_eq!(
            fs::read(dir.path().join("bom.txt")).unwrap(),
            b"\xef\xbb\xbfabd"
        );
    }

    #[test]
    fn glob_matches_relative_to_root() {
        let (dir, jail) = setup();
        fs::create_dir_all(dir.path().join("src/inner")).unwrap();
        fs::write(dir.path().join("src/main.rs"), "fn main(){}").unwrap();
        fs::write(dir.path().join("src/inner/lib.rs"), "").unwrap();
        fs::write(dir.path().join("readme.md"), "").unwrap();
        let all = execute_glob(&jail, ".", "**/*.rs").unwrap();
        assert!(all.contains("src/main.rs") && all.contains("src/inner/lib.rs"));
        let scoped = execute_glob(&jail, "src", "*.rs").unwrap();
        assert_eq!(scoped, "main.rs");
        assert!(execute_glob(&jail, ".", "**/*.none")
            .unwrap()
            .starts_with("no files"));
    }

    #[test]
    fn grep_content_with_filters() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.rs"), "fn main\nHello world\n").unwrap();
        fs::write(dir.path().join("a.txt"), "fn main\n").unwrap();
        fs::write(dir.path().join("bin.dat"), [0u8, 159, 146]).unwrap();
        let out = grep(&jail, "fn main", Some("*.rs"), false);
        assert!(out.contains("a.rs:1: fn main"));
        assert!(!out.contains("a.txt"));
        assert!(grep(&jail, "hello", None, true).contains("a.rs:2: Hello world"));
        assert!(grep(&jail, "hello", None, false).starts_with("no matches"));
    }

    #[test]
    fn grep_scoped_path_and_context() {
        let (dir, jail) = setup();
        fs::create_dir_all(dir.path().join("docs")).unwrap();
        fs::write(dir.path().join("docs/n.md"), "before\nneedle\nafter\n").unwrap();
        fs::write(dir.path().join("root.md"), "needle\n").unwrap();
        let out = execute_grep(
            &jail,
            &GrepQuery {
                path: "docs",
                pattern: "needle",
                glob_pattern: None,
                case_insensitive: false,
                context_lines: 1,
                max_results: 10,
            },
        )
        .unwrap();
        assert!(out.contains("n.md:1: before") && out.contains("n.md:3: after"));
        assert!(!out.contains("root.md"));
    }

    #[test]
    fn grep_invalid_regex_error() {
        let (_dir, jail) = setup();
        let err = execute_grep(
            &jail,
            &GrepQuery {
                path: ".",
                pattern: "([",
                glob_pattern: None,
                case_insensitive: false,
                context_lines: 0,
                max_results: 10,
            },
        )
        .unwrap_err();
        assert!(err.to_string().contains("invalid regex"));
    }

    #[test]
    fn list_dir_depth_hidden_and_noise() {
        let (dir, jail) = setup();
        fs::create_dir_all(dir.path().join("a/b/c")).unwrap();
        fs::write(dir.path().join("a/b/c/f.txt"), "12345").unwrap();
        fs::create_dir_all(dir.path().join("node_modules/x")).unwrap();
        fs::write(dir.path().join(".hidden"), "").unwrap();
        let shallow = execute_list_dir(&jail, ".", 1, false).unwrap();
        assert!(shallow.contains("a/") && !shallow.contains("a/b/"));
        let deep = execute_list_dir(&jail, ".", 4, false).unwrap();
        assert!(deep.contains("a/b/c/f.txt (5 b)"));
        assert!(!deep.contains("node_modules") && !deep.contains(".hidden"));
        assert!(execute_list_dir(&jail, ".", 1, true)
            .unwrap()
            .contains(".hidden"));
    }

    #[test]
    fn move_delete_mkdir() {
        let (dir, jail) = setup();
        fs::write(dir.path().join("a.txt"), "x").unwrap();
        execute_move(&jail, "a.txt", "moved/b.txt", false).unwrap();
        assert!(dir.path().join("moved/b.txt").exists());
        fs::write(dir.path().join("c.txt"), "x").unwrap();
        assert!(execute_move(&jail, "c.txt", "moved/b.txt", false).is_err());
        execute_mkdir(&jail, "d/e").unwrap();
        assert!(execute_delete(&jail, "d", false, false).is_err());
        let bin = tempfile::tempdir().unwrap();
        let saved = bin.path().join("d");
        assert!(recycle(&jail, "d", true, false, |_| Err(ToolError::Message(
            "offline".into()
        )))
        .is_err());
        assert!(dir.path().join("d/e").exists());
        recycle(&jail, "d", true, false, |item| {
            Ok(fs::rename(item, &saved)?)
        })
        .unwrap();
        assert!(!dir.path().join("d").exists());
        assert!(saved.join("e").exists());
        assert!(execute_delete(&jail, ".", true, false).is_err());
    }

    #[test]
    fn jail_escape_rejected_in_all_tools() {
        let (_dir, jail) = setup();
        assert!(execute_read(&jail, "../x", 1, 10, false).is_err());
        assert!(execute_write(&jail, "../x", "y", false).is_err());
        assert!(execute_edit(&jail, "../x", "a", "b", false, false).is_err());
        assert!(execute_move(&jail, "../x", "y", false).is_err());
        assert!(execute_delete(&jail, "../x", false, false).is_err());
        assert!(execute_mkdir(&jail, "../x").is_err());
        assert!(execute_glob(&jail, "..", "*").is_err());
    }

    #[test]
    fn sensitive_file_requires_confirmation() {
        let (dir, jail) = setup();
        fs::write(dir.path().join(".env"), "SECRET=1").unwrap();
        assert!(execute_read(&jail, ".env", 1, 10, false).is_err());
        assert!(execute_read(&jail, ".env", 1, 10, true).is_ok());
        assert!(execute_write(&jail, ".env.local", "x", false).is_err());
        assert!(execute_move(&jail, ".env", "plain.txt", false).is_err());
    }
}
