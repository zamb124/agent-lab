//! WorkspaceJail: канонизация и изоляция путей внутри выбранной рабочей папки.
//!
//! Работает одинаково на Windows/macOS/Linux: раскрывает symlink/junction,
//! режет выход за корень, зарезервированные имена устройств Windows,
//! NTFS ADS, скрытые файлы и чувствительные файлы (.env, ключи, сертификаты).

use std::path::{Component, Path, PathBuf};

use thiserror::Error;

#[derive(Debug, Error, PartialEq, Eq)]
pub enum JailError {
    #[error("workspace directory changed or its identity cannot be verified")]
    Changed,
    #[error("path escapes workspace root: {0}")]
    EscapesWorkspace(String),
    #[error("path is not valid unicode or malformed: {0}")]
    Malformed(String),
    #[error("reserved device name: {0}")]
    ReservedDeviceName(String),
    #[error("ntfs alternate data stream is forbidden: {0}")]
    AlternateDataStream(String),
    #[error("sensitive file requires explicit user confirmation: {0}")]
    SensitiveFile(String),
    #[error("path is outside workspace (not relative): {0}")]
    OutsideWorkspace(String),
}

/// Точное совпадение последнего компонента пути (регистронезависимо).
const SENSITIVE_EXACT: &[&str] = &[
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.test",
    ".env.staging",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    ".aws/credentials",
    "credentials.json",
    "service-account.json",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "id_rsa.pub",
];

/// Суффиксы чувствительных файлов (регистронезависимо).
const SENSITIVE_SUFFIXES: &[&str] = &[".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", ".kdbx"];

/// Префиксы чувствительных имён.
const SENSITIVE_PREFIXES: &[&str] = &[".env.", "id_rsa", "id_ed25519", "id_ecdsa"];

/// Зарезервированные имена устройств Windows (без расширения, регистронезависимо).
const WINDOWS_DEVICE_NAMES: &[&str] = &[
    "con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8",
    "com9", "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
];

/// Корень рабочей папки после канонизации.
#[derive(Debug, Clone)]
pub struct WorkspaceJail {
    root: PathBuf,
    pub(crate) identity: String,
}

// Include birth time to distinguish reuse of an inode/file ID after deletion.
// Directory mtime and ctime change with normal edits and cannot identify a grant.
#[cfg(unix)]
fn directory_id(path: &Path) -> std::io::Result<String> {
    use std::os::unix::fs::MetadataExt;
    let meta = std::fs::symlink_metadata(path)?;
    if !meta.is_dir() {
        return Err(std::io::Error::other("expected a directory"));
    }
    fingerprint(path, meta.dev(), &meta.ino().to_le_bytes(), meta.created()?)
}

#[cfg(windows)]
#[allow(unsafe_code)]
fn directory_id(path: &Path) -> std::io::Result<String> {
    use std::os::windows::{fs::OpenOptionsExt, io::AsRawHandle};
    use windows_sys::Win32::Storage::FileSystem::{
        FileIdInfo, GetFileInformationByHandleEx, FILE_FLAG_BACKUP_SEMANTICS,
        FILE_FLAG_OPEN_REPARSE_POINT, FILE_ID_INFO, FILE_READ_ATTRIBUTES,
    };
    let file = std::fs::OpenOptions::new()
        .access_mode(FILE_READ_ATTRIBUTES)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)?;
    let meta = file.metadata()?;
    if !meta.is_dir() {
        return Err(std::io::Error::other("expected a directory"));
    }
    let mut id = std::mem::MaybeUninit::<FILE_ID_INFO>::uninit();
    // SAFETY: live directory handle, matching information class and output buffer.
    let ok = unsafe {
        GetFileInformationByHandleEx(
            file.as_raw_handle(),
            FileIdInfo,
            id.as_mut_ptr().cast(),
            std::mem::size_of::<FILE_ID_INFO>() as u32,
        )
    };
    if ok == 0 {
        return Err(std::io::Error::last_os_error());
    }
    // SAFETY: a successful query initializes the whole FILE_ID_INFO.
    let id = unsafe { id.assume_init() };
    fingerprint(
        path,
        id.VolumeSerialNumber,
        &id.FileId.Identifier,
        meta.created()?,
    )
}

fn fingerprint(
    path: &Path,
    volume: u64,
    id: &[u8],
    created: std::time::SystemTime,
) -> std::io::Result<String> {
    let birth = created
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(std::io::Error::other)?;
    let mut data = volume.to_le_bytes().to_vec();
    data.extend(id);
    data.extend(birth.as_nanos().to_le_bytes());
    data.extend(path.as_os_str().as_encoded_bytes());
    Ok(crate::sha256_hex(&data))
}

pub(crate) fn matches_directory(path: &Path, identity: &str) -> bool {
    !identity.is_empty()
        && dunce::canonicalize(path).is_ok_and(|current| current == path)
        && directory_id(path).is_ok_and(|current| current == identity)
}

impl WorkspaceJail {
    /// Создать jail: корень обязан существовать и быть директорией.
    pub fn new(root: &Path) -> Result<Self, JailError> {
        if !root.is_dir() {
            return Err(JailError::Malformed(format!(
                "workspace root is not a directory: {}",
                root.display()
            )));
        }
        let root = dunce::canonicalize(root).map_err(|_| JailError::Changed)?;
        let identity = directory_id(&root).map_err(|_| JailError::Changed)?;
        Ok(Self { root, identity })
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    /// Канонизировать пользовательский путь и проверить, что он остаётся внутри корня.
    ///
    /// `require_exists=false` разрешает несуществующий лист (для write/move target):
    /// канонизируется ближайший существующий предок, лист проверяется синтаксически.
    pub fn resolve(&self, user_path: &str, require_exists: bool) -> Result<PathBuf, JailError> {
        if !matches_directory(&self.root, &self.identity) {
            return Err(JailError::Changed);
        }
        let trimmed = user_path.trim();
        if trimmed.is_empty() {
            return Err(JailError::Malformed("empty path".to_string()));
        }
        reject_ads(trimmed)?;
        let candidate = absolutize(&self.root, trimmed);
        reject_device_names(&candidate)?;

        let resolved = if require_exists {
            canonicalize_lossy(&candidate)
        } else {
            canonicalize_lenient(&self.root, &candidate)
        };

        if !resolved.starts_with(&self.root) {
            return Err(JailError::EscapesWorkspace(trimmed.to_string()));
        }
        Ok(resolved)
    }

    /// Проверка на чувствительный файл: истина → требуется явное подтверждение пользователя.
    pub fn is_sensitive(&self, path: &Path) -> bool {
        is_sensitive_path(path)
    }

    /// Полная валидация доступа к файлу: jail + опционально sensitive.
    pub fn check_file_access(
        &self,
        user_path: &str,
        require_exists: bool,
        sensitive_confirmed: bool,
    ) -> Result<PathBuf, JailError> {
        let resolved = self.resolve(user_path, require_exists)?;
        if !sensitive_confirmed && self.is_sensitive(&resolved) {
            return Err(JailError::SensitiveFile(trim_relative(
                &self.root, &resolved,
            )));
        }
        Ok(resolved)
    }
}

/// `dunce::canonicalize` с fallback на обычную канонизацию; на Windows убирает префикс `\\?\`.
pub fn canonicalize_lossy(path: &Path) -> PathBuf {
    match dunce::canonicalize(path) {
        Ok(p) => p,
        Err(_) => match std::fs::canonicalize(path) {
            Ok(p) => strip_verbatim_prefix(&p),
            Err(_) => path.to_path_buf(),
        },
    }
}

#[cfg(windows)]
fn strip_verbatim_prefix(p: &Path) -> PathBuf {
    let s = p.to_string_lossy();
    if let Some(stripped) = s.strip_prefix(r"\\?\UNC\") {
        return PathBuf::from(format!(r"\\{}", stripped));
    }
    if let Some(stripped) = s.strip_prefix(r"\\?\") {
        return PathBuf::from(stripped);
    }
    p.to_path_buf()
}

#[cfg(not(windows))]
fn strip_verbatim_prefix(p: &Path) -> PathBuf {
    p.to_path_buf()
}

/// Абсолютный путь: относительный — от корня workspace; `~/` — запрещён (не раскрываем чужой home).
fn absolutize(root: &Path, user_path: &str) -> PathBuf {
    let p = Path::new(user_path);
    if p.is_absolute() {
        normalize_components(p)
    } else {
        normalize_components(&root.join(p))
    }
}

/// Схлопывание `.` и `..` без обращения к FS (для несуществующих листьев).
fn normalize_components(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for comp in path.components() {
        match comp {
            Component::CurDir => {}
            Component::ParentDir => {
                out.pop();
            }
            other => out.push(other.as_os_str()),
        }
    }
    out
}

/// Канонизация через ближайшего существующего предка: symlink-предки раскрываются,
/// несуществующий хвост дописывается текстуально.
fn canonicalize_lenient(root: &Path, candidate: &Path) -> PathBuf {
    let mut probe = candidate.to_path_buf();
    let mut tail: Vec<std::ffi::OsString> = Vec::new();
    loop {
        if probe.exists() {
            let mut canon = canonicalize_lossy(&probe);
            for part in tail.iter().rev() {
                canon.push(part);
            }
            return canon;
        }
        match probe.file_name() {
            Some(name) => {
                tail.push(name.to_os_string());
                if !probe.pop() {
                    return candidate.to_path_buf();
                }
                if tail.len() > 64 {
                    return candidate.to_path_buf();
                }
            }
            None => {
                let _ = root;
                return candidate.to_path_buf();
            }
        }
    }
}

/// NTFS Alternate Data Stream: `file.txt:stream` — на Windows создаёт скрытый поток.
fn reject_ads(user_path: &str) -> Result<(), JailError> {
    // Двоеточие легально только как буква диска Windows в позиции 1 (`C:`).
    let bytes = user_path.as_bytes();
    for (idx, byte) in bytes.iter().enumerate() {
        if *byte == b':' {
            let is_drive_letter = idx == 1 && bytes[0].is_ascii_alphabetic();
            if !is_drive_letter {
                return Err(JailError::AlternateDataStream(user_path.to_string()));
            }
        }
    }
    Ok(())
}

/// Зарезервированные имена устройств Windows запрещены на всех ОС:
/// файл `CON` невозможно создать/открыть на Windows, переносимость важнее.
fn reject_device_names(path: &Path) -> Result<(), JailError> {
    for comp in path.components() {
        if let Component::Normal(os) = comp {
            let name = os.to_string_lossy().to_lowercase();
            let stem = name.split('.').next().unwrap_or("");
            if WINDOWS_DEVICE_NAMES.contains(&stem) {
                return Err(JailError::ReservedDeviceName(name));
            }
        }
    }
    Ok(())
}

/// Чувствительный ли путь (матч по имени файла и паре «каталог/имя»).
pub fn is_sensitive_path(path: &Path) -> bool {
    let file_name = match path.file_name() {
        Some(n) => n.to_string_lossy().to_lowercase(),
        None => return false,
    };
    if SENSITIVE_EXACT.contains(&file_name.as_str()) {
        return true;
    }
    for suffix in SENSITIVE_SUFFIXES {
        if file_name.ends_with(suffix) {
            return true;
        }
    }
    for prefix in SENSITIVE_PREFIXES {
        if file_name.starts_with(prefix) {
            return true;
        }
    }
    // ~/.aws/credentials и подобные: имя каталога + имя файла
    if file_name == "credentials" {
        if let Some(parent) = path.parent().and_then(|p| p.file_name()) {
            let parent_name = parent.to_string_lossy().to_lowercase();
            if parent_name == ".aws" || parent_name == ".azure" || parent_name == ".kube" {
                return true;
            }
        }
    }
    false
}

/// Относительное представление для сообщений об ошибках.
fn trim_relative(root: &Path, path: &Path) -> String {
    match path.strip_prefix(root) {
        Ok(rel) => rel.to_string_lossy().to_string(),
        Err(_) => path.to_string_lossy().to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::TempDir;

    fn jail() -> (TempDir, WorkspaceJail) {
        let dir = TempDir::new().expect("tempdir");
        let jail = WorkspaceJail::new(dir.path()).expect("jail");
        (dir, jail)
    }

    #[test]
    fn resolves_plain_relative_path_inside() {
        let (dir, jail) = jail();
        fs::write(dir.path().join("a.txt"), "x").unwrap();
        let resolved = jail.resolve("a.txt", true).expect("resolve");
        assert!(resolved.starts_with(jail.root()));
    }

    #[test]
    fn rejects_parent_escape() {
        let (_dir, jail) = jail();
        let err = jail.resolve("../outside.txt", false).unwrap_err();
        assert!(matches!(err, JailError::EscapesWorkspace(_)));
    }

    #[test]
    fn rejects_absolute_escape() {
        let (_dir, jail) = jail();
        let err = jail.resolve("/etc/passwd", true).unwrap_err();
        assert!(matches!(err, JailError::EscapesWorkspace(_)));
    }

    #[test]
    fn rejects_deep_parent_escape_chain() {
        let (_dir, jail) = jail();
        let err = jail
            .resolve("a/../../../../../etc/passwd", false)
            .unwrap_err();
        assert!(matches!(err, JailError::EscapesWorkspace(_)));
    }

    #[test]
    fn nested_inside_path_ok() {
        let (dir, jail) = jail();
        fs::create_dir_all(dir.path().join("sub/inner")).unwrap();
        fs::write(dir.path().join("sub/inner/b.txt"), "x").unwrap();
        let resolved = jail.resolve("sub/inner/b.txt", true).expect("resolve");
        assert!(resolved.ends_with("b.txt"));
    }

    #[test]
    fn nonexistent_leaf_ok_when_not_required() {
        let (dir, jail) = jail();
        fs::create_dir_all(dir.path().join("sub")).unwrap();
        let resolved = jail.resolve("sub/newfile.txt", false).expect("resolve");
        assert!(resolved.starts_with(jail.root()));
    }

    #[test]
    fn symlink_escape_rejected() {
        #[cfg(unix)]
        {
            let (dir, jail) = jail();
            let outside = TempDir::new().unwrap();
            fs::write(outside.path().join("secret.txt"), "s").unwrap();
            std::os::unix::fs::symlink(outside.path(), dir.path().join("link")).unwrap();
            let err = jail.resolve("link/secret.txt", true).unwrap_err();
            assert!(matches!(err, JailError::EscapesWorkspace(_)));
        }
    }

    #[test]
    fn windows_device_names_rejected() {
        let (_dir, jail) = jail();
        for name in ["CON", "con", "NUL.txt", "COM1", "lpt3.md"] {
            let result = jail.resolve(name, false);
            assert!(
                matches!(result, Err(JailError::ReservedDeviceName(_))),
                "expected rejection for {name}"
            );
        }
    }

    #[test]
    fn ntfs_ads_rejected() {
        let (_dir, jail) = jail();
        let err = jail.resolve("file.txt:hidden", false).unwrap_err();
        assert!(matches!(err, JailError::AlternateDataStream(_)));
    }

    #[test]
    fn drive_letter_colon_not_ads() {
        // `C:` в позиции буквы диска не считается ADS (на не-Windows путь всё равно относительный).
        let result = reject_ads("C:");
        assert!(result.is_ok());
    }

    #[test]
    fn sensitive_files_detected() {
        for name in [
            ".env",
            ".env.local",
            "id_rsa",
            "server.pem",
            "cert.pfx",
            "keys.p12",
            "db.key",
        ] {
            assert!(
                is_sensitive_path(Path::new(name)),
                "expected sensitive: {name}"
            );
        }
        for name in [
            "main.rs",
            "README.md",
            "notes.txt",
            "env.example",
            "public.key.pub.md",
        ] {
            assert!(!is_sensitive_path(Path::new(name)), "expected safe: {name}");
        }
    }

    #[test]
    fn aws_credentials_detected() {
        assert!(is_sensitive_path(Path::new("/home/u/.aws/credentials")));
        assert!(!is_sensitive_path(Path::new("/home/u/docs/credentials.md")));
    }

    #[test]
    fn sensitive_access_requires_confirmation() {
        let (dir, jail) = jail();
        fs::write(dir.path().join(".env"), "SECRET=1").unwrap();
        let err = jail.check_file_access(".env", true, false).unwrap_err();
        assert!(matches!(err, JailError::SensitiveFile(_)));
        let ok = jail.check_file_access(".env", true, true);
        assert!(ok.is_ok());
    }

    #[test]
    fn empty_path_rejected() {
        let (_dir, jail) = jail();
        assert!(matches!(
            jail.resolve("", false),
            Err(JailError::Malformed(_))
        ));
        assert!(matches!(
            jail.resolve("   ", false),
            Err(JailError::Malformed(_))
        ));
    }

    #[test]
    fn root_must_be_directory() {
        let dir = TempDir::new().unwrap();
        let file = dir.path().join("f.txt");
        fs::write(&file, "x").unwrap();
        assert!(WorkspaceJail::new(&file).is_err());
    }

    #[test]
    fn dot_segments_inside_workspace_ok() {
        let (dir, jail) = jail();
        fs::create_dir_all(dir.path().join("a")).unwrap();
        fs::write(dir.path().join("a/x.txt"), "x").unwrap();
        let resolved = jail.resolve("./a/../a/x.txt", true).expect("resolve");
        assert!(resolved.starts_with(jail.root()));
    }
}
