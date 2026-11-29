//! `linnex-agent install` — регистрация агента в IDE пользователя.
//!
//! ACP-клиенты не находят внешние агенты автоматически: бинарь надо прописать
//! в конфигурации редактора. Ручная правка settings.json — кривая входа продукта,
//! поэтому инсталлятор делает это сам: insertion-only правка JSONC (комментарии
//! и форматирование пользователя не трогаются), бэкап перед записью, идемпотентно.

use std::path::PathBuf;

/// Имя агента в конфигурации IDE — совпадает с брендом продукта.
const AGENT_KEY: &str = "linnex";

#[derive(Debug)]
pub enum InstallError {
    Io(std::io::Error),
    Homeless,
}

impl std::fmt::Display for InstallError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            InstallError::Io(e) => write!(f, "io: {e}"),
            InstallError::Homeless => write!(f, "не найден домашний каталог пользователя"),
        }
    }
}

impl From<std::io::Error> for InstallError {
    fn from(e: std::io::Error) -> Self {
        InstallError::Io(e)
    }
}

/// Путь settings.json Zed: XDG-стиль на unix (включая macOS), Roaming на Windows.
pub fn zed_settings_path() -> Result<PathBuf, InstallError> {
    #[cfg(windows)]
    {
        if let Ok(appdata) = std::env::var("APPDATA") {
            return Ok(PathBuf::from(appdata).join("Zed").join("settings.json"));
        }
        return Err(InstallError::Homeless);
    }
    #[cfg(not(windows))]
    {
        if let Ok(xdg) = std::env::var("XDG_CONFIG_HOME") {
            if !xdg.is_empty() {
                return Ok(PathBuf::from(xdg).join("zed").join("settings.json"));
            }
        }
        let home = std::env::var("HOME").map_err(|_| InstallError::Homeless)?;
        Ok(PathBuf::from(home)
            .join(".config")
            .join("zed")
            .join("settings.json"))
    }
}

/// Лексический сканер JSONC: позиции структурных элементов с учётом строк
/// и комментариев. Возвращает (позиция конца корневого '{', позиция '{' блока agent_servers).
fn scan_jsonc(src: &str) -> (Option<usize>, Option<usize>) {
    let bytes = src.as_bytes();
    let mut i = 0;
    let mut depth = 0i32;
    let mut root_open_end: Option<usize> = None;
    let mut agent_servers_open: Option<usize> = None;
    // Ключ, который сейчас ждёт своего значения на depth 1.
    let mut pending_key: Option<String> = None;

    while i < bytes.len() {
        let c = bytes[i];
        // Строки: пропускаем целиком, но ключи depth 1 запоминаем.
        if c == b'"' {
            let start = i + 1;
            i += 1;
            while i < bytes.len() {
                if bytes[i] == b'\\' {
                    i += 2;
                    continue;
                }
                if bytes[i] == b'"' {
                    break;
                }
                i += 1;
            }
            let end = i;
            // Ключ — строка, за которой (пропуская whitespace) идёт ':'.
            let mut j = i + 1;
            while j < bytes.len() && (bytes[j] as char).is_whitespace() {
                j += 1;
            }
            if j < bytes.len() && bytes[j] == b':' && depth == 1 {
                pending_key = Some(String::from_utf8_lossy(&bytes[start..end]).to_string());
            }
            i += 1;
            continue;
        }
        // Комментарии.
        if c == b'/' && i + 1 < bytes.len() && bytes[i + 1] == b'/' {
            while i < bytes.len() && bytes[i] != b'\n' {
                i += 1;
            }
            continue;
        }
        if c == b'/' && i + 1 < bytes.len() && bytes[i + 1] == b'*' {
            i += 2;
            while i + 1 < bytes.len() && !(bytes[i] == b'*' && bytes[i + 1] == b'/') {
                i += 1;
            }
            i += 2;
            continue;
        }
        if c == b'{' {
            depth += 1;
            if depth == 1 && root_open_end.is_none() {
                root_open_end = Some(i + 1);
            }
            if depth == 2 {
                if let Some(key) = pending_key.take() {
                    if key == "agent_servers" {
                        agent_servers_open = Some(i + 1);
                    }
                }
            }
            i += 1;
            continue;
        }
        if c == b'}' {
            depth -= 1;
            i += 1;
            continue;
        }
        i += 1;
    }
    (root_open_end, agent_servers_open)
}

/// JSON-фрагмент регистрации агента. Хвостовая запятая легальна в JSONC —
/// фрагмент валиден и в пустом, и в непустом объекте.
fn agent_entry(binary: &str) -> String {
    format!(
        "\n    \"{AGENT_KEY}\": {{\n      \"type\": \"custom\",\n      \"command\": {},\n      \"args\": [],\n      \"env\": {{}}\n    }},",
        serde_json::to_string(binary).unwrap_or_else(|_| format!("\"{binary}\""))
    )
}


/// Стабильный путь установленного бинаря: ~/.local/bin на unix,
/// %LOCALAPPDATA%\linnex\bin на Windows. Регистрация всегда указывает сюда —
/// распакованная во временный каталог копия не устаревает при её удалении.
pub fn stable_binary_path() -> Result<PathBuf, InstallError> {
    #[cfg(windows)]
    {
        let base = std::env::var("LOCALAPPDATA").map_err(|_| InstallError::Homeless)?;
        return Ok(PathBuf::from(base).join("linnex").join("bin").join("linnex-agent.exe"));
    }
    #[cfg(not(windows))]
    {
        let home = std::env::var("HOME").map_err(|_| InstallError::Homeless)?;
        Ok(PathBuf::from(home).join(".local").join("bin").join("linnex-agent"))
    }
}

/// Копирует текущий exe в стабильный путь, если запущен не из него.
/// Переустановка/обновление тем самым перезаписывает тот же файл —
/// регистрация в IDE никогда не устаревает.
pub fn ensure_stable_binary() -> Result<PathBuf, InstallError> {
    let stable = stable_binary_path()?;
    let current = std::env::current_exe()?;
    // Canonicalize обе стороны: /tmp/x/./linnex-agent и /tmp/x/linnex-agent — один файл.
    let same = current.canonicalize().ok().zip(stable.canonicalize().ok())
        .map(|(a, b)| a == b).unwrap_or(false);
    if same {
        return Ok(stable);
    }
    if let Some(dir) = stable.parent() {
        std::fs::create_dir_all(dir)?;
    }
    // macOS убивает (Killed: 9) исполняемый файл, перезаписанный на том же inode:
    // ядро кэширует проверку подписи по inode и in-place overwrite инвалидирует
    // проверку. Копия атомарна: temp в той же директории + rename — новый inode.
    // rename поверх существующего атомарен на unix; на Windows цель удаляем заранее.
    let tmp = stable.with_extension("linnex-tmp");
    std::fs::copy(&current, &tmp)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o755));
    }
    if stable.exists() {
        std::fs::remove_file(&stable)?;
    }
    std::fs::rename(&tmp, &stable)?;
    Ok(stable)
}


/// Спан значения строки `"command"` внутри объекта ключа linnex в agent_servers.
/// (start, end) — позиции внутренности строки без кавычек, готовые к splice.
fn find_command_value_span(src: &str) -> Option<(usize, usize)> {
    let (_, open) = scan_jsonc(src);
    let open = open?;
    let bytes = src.as_bytes();
    // Ищем строку-ключ "linnex" на depth 1 блока agent_servers, затем внутри её объекта — "command".
    let mut depth = 1i32;
    let mut i = open;
    let mut in_linnex = false;
    let mut linnex_depth = 0i32;
    while i < bytes.len() {
        let c = bytes[i];
        if c == b'/' && i + 1 < bytes.len() && bytes[i + 1] == b'/' {
            while i < bytes.len() && bytes[i] != b'\n' { i += 1; }
            continue;
        }
        if c == b'"' {
            let start = i + 1;
            i += 1;
            while i < bytes.len() {
                if bytes[i] == b'\\' { i += 2; continue; }
                if bytes[i] == b'"' { break; }
                i += 1;
            }
            let end = i;
            let text = &src[start..end];
            // Ключ ли это — смотрим ':' впереди.
            let mut j = i + 1;
            while j < bytes.len() && (bytes[j] as char).is_whitespace() { j += 1; }
            let is_key = j < bytes.len() && bytes[j] == b':';
            if is_key && !in_linnex && depth == 1 && text == AGENT_KEY {
                in_linnex = true;
            } else if is_key && in_linnex && depth == linnex_depth + 1 && text == "command" {
                // Значение-строка после ':'
                let mut k = j + 1;
                while k < bytes.len() && (bytes[k] as char).is_whitespace() { k += 1; }
                if k < bytes.len() && bytes[k] == b'"' {
                    let vstart = k + 1;
                    let mut m = vstart;
                    while m < bytes.len() {
                        if bytes[m] == b'\\' { m += 2; continue; }
                        if bytes[m] == b'"' { break; }
                        m += 1;
                    }
                    return Some((vstart, m));
                }
                return None;
            }
            i += 1;
            continue;
        }
        if c == b'{' {
            depth += 1;
            if in_linnex && linnex_depth == 0 { linnex_depth = depth - 1; }
            i += 1;
            continue;
        }
        if c == b'}' {
            if in_linnex && depth == linnex_depth + 1 { return None; }
            depth -= 1;
            if depth == 0 { return None; }
            i += 1;
            continue;
        }
        i += 1;
    }
    None
}

/// Идемпотентная регистрация в settings.json Zed.
/// Возвращает описание выполненного действия для вывода пользователю.
pub fn install_zed(binary_path: &str) -> Result<String, InstallError> {
    let path = zed_settings_path()?;
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }

    if !path.exists() {
        let content = format!("{{\n  \"agent_servers\": {{{}}}\n}}\n", agent_entry(binary_path));
        std::fs::write(&path, content)?;
        return Ok(format!("создан {} — агент зарегистрирован", path.display()));
    }

    let src = std::fs::read_to_string(&path)?;
    // Идемпотентность честная: ключ есть и путь совпадает — ничего не изменено.
    // Ключ есть, но путь устарел (debug-сборка, удалённая распаковка) — обновляем
    // значение command хирургически, остальной файл не трогается.
    if agent_servers_block_contains(&src, AGENT_KEY) {
        if let Some((vstart, vend)) = find_command_value_span(&src) {
            if &src[vstart..vend] == binary_path {
                return Ok(format!(
                    "агент уже зарегистрирован в {} — ничего не изменено",
                    path.display()
                ));
            }
            let backup = path.with_extension("json.linnex-backup");
            std::fs::write(&backup, &src)?;
            let patched = format!("{}{}{}", &src[..vstart], binary_path, &src[vend..]);
            std::fs::write(&path, patched)?;
            return Ok(format!(
                "путь агента обновлён в {} (бэкап: {})",
                path.display(),
                backup.display()
            ));
        }
    }

    let (root_open, agent_open) = scan_jsonc(&src);
    let entry = agent_entry(binary_path);
    let patched = if let Some(pos) = agent_open {
        // Вставка сразу после '{' существующего agent_servers.
        format!("{}{}{}", &src[..pos], entry, &src[pos..])
    } else if let Some(pos) = root_open {
        // Нет блока agent_servers — создаём его первым ключом корня.
        let block = format!("\n  \"agent_servers\": {{{}}},", entry);
        format!("{}{}{}", &src[..pos], block, &src[pos..])
    } else {
        // Нет корневого объекта — файл пуст или мусор: не трогаем, честно падаем.
        return Err(InstallError::Io(std::io::Error::new(
            std::io::ErrorKind::InvalidData,
            format!(
                "{} не содержит JSON-объекта — исправьте файл вручную или удалите его",
                path.display()
            ),
        )));
    };

    // Бэкап до записи — insertion-only правка, но настройки пользователя священны.
    let backup = path.with_extension("json.linnex-backup");
    std::fs::write(&backup, &src)?;
    std::fs::write(&path, patched)?;
    Ok(format!(
        "агент зарегистрирован в {} (бэкап: {})",
        path.display(),
        backup.display()
    ))
}

/// Проверка наличия ключа внутри блока agent_servers — лексическая, не regex.
fn agent_servers_block_contains(src: &str, key: &str) -> bool {
    let (_, open) = scan_jsonc(src);
    let Some(open) = open else { return false };
    // Сканируем открывающийся блок до его закрытия на том же уровне.
    let bytes = src.as_bytes();
    let mut depth = 1i32;
    let mut i = open;
    let needle = format!("\"{key}\"");
    while i < bytes.len() && depth > 0 {
        match bytes[i] {
            b'"' => {
                let start = i;
                i += 1;
                while i < bytes.len() {
                    if bytes[i] == b'\\' {
                        i += 2;
                        continue;
                    }
                    if bytes[i] == b'"' {
                        break;
                    }
                    i += 1;
                }
                if depth == 1 && src[start..=i.min(bytes.len() - 1)] == needle {
                    return true;
                }
            }
            b'/' if i + 1 < bytes.len() && bytes[i + 1] == b'/' => {
                while i < bytes.len() && bytes[i] != b'\n' {
                    i += 1;
                }
            }
            b'{' => depth += 1,
            b'}' => depth -= 1,
            _ => {}
        }
        i += 1;
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_config_gets_agent_servers_block() {
        let src = "{\n  \"theme\": \"One Dark\"\n}\n";
        assert!(!agent_servers_block_contains(src, "linnex"));
        let (root, agents) = scan_jsonc(src);
        assert!(root.is_some());
        assert!(agents.is_none());
    }

    #[test]
    fn existing_agent_servers_detected() {
        let src = "{\n  \"agent_servers\": {\n    \"claude\": {\"type\": \"registry\"}\n  }\n}\n";
        let (_, agents) = scan_jsonc(src);
        assert!(agents.is_some());
    }

    #[test]
    fn comments_do_not_confuse_scanner() {
        let src = "// agent_servers: nope\n{\n  /* \"agent_servers\": {} */\n  \"agent_servers\": {\n    // комментарий\n    \"x\": {}\n  }\n}\n";
        let (_, agents) = scan_jsonc(src);
        assert!(agents.is_some());
        // Позиция — у реального блока, не у комментария.
        let pos = agents.unwrap();
        assert!(src[pos..].starts_with("\n    // комментарий"));
    }

    #[test]
    fn string_containing_braces_not_counted() {
        let src = "{\n  \"x\": \"}}}\"\n}\n";
        let (root, _) = scan_jsonc(src);
        assert!(root.is_some());
    }

    #[test]
    fn idempotency_detection() {
        let src = "{\n  \"agent_servers\": {\n    \"linnex\": {\"type\": \"custom\"}\n  }\n}\n";
        assert!(agent_servers_block_contains(src, "linnex"));
        assert!(!agent_servers_block_contains(src, "other"));
    }

    #[test]
    fn command_value_span_found_in_linnex_block() {
        let src = "{\n  \"agent_servers\": {\n    \"linnex\": {\"type\": \"custom\", \"command\": \"/old/path\", \"args\": []}\n  }\n}\n";
        let (s, e) = find_command_value_span(src).expect("span");
        assert_eq!(&src[s..e], "/old/path");
    }

    #[test]
    fn command_value_span_ignores_other_agents() {
        let src = "{\n  \"agent_servers\": {\n    \"other\": {\"command\": \"/x\"},\n    \"linnex\": {\"command\": \"/y\"}\n  }\n}\n";
        let (s, e) = find_command_value_span(src).expect("span");
        assert_eq!(&src[s..e], "/y");
    }

    #[test]
    fn command_value_span_escaped_quote_in_path() {
        let src = "{\n  \"agent_servers\": {\"linnex\": {\"command\": \"C:\\\\weird \\\\\\\" path\"}}\n}\n";
        let span = find_command_value_span(src);
        assert!(span.is_some());
    }

    #[test]
    fn command_value_span_absent_without_linnex() {
        let src = "{\n  \"agent_servers\": {\"other\": {\"command\": \"/x\"}}\n}\n";
        assert!(find_command_value_span(src).is_none());
    }

    #[test]
    fn update_splice_preserves_rest_of_file() {
        let src = "{\n  \"theme\": \"One Dark\",\n  \"agent_servers\": {\n    \"linnex\": {\"type\": \"custom\", \"command\": \"/tmp/stale\", \"args\": [], \"env\": {}}\n  }\n}\n";
        let (s, e) = find_command_value_span(src).expect("span");
        let patched = format!("{}{}{}", &src[..s], "/Users/u/.local/bin/linnex-agent", &src[e..]);
        assert!(patched.contains("\"theme\": \"One Dark\""));
        assert!(patched.contains("/Users/u/.local/bin/linnex-agent"));
        assert!(!patched.contains("/tmp/stale"));
        // Хирургия точечная: длина изменилась ровно на разницу путей.
        assert_eq!(
            patched.len() as isize - src.len() as isize,
            "/Users/u/.local/bin/linnex-agent".len() as isize - "/tmp/stale".len() as isize
        );
    }

    #[test]
    fn insertion_produces_valid_jsonc() {
        let src = "{\n  \"theme\": \"One Dark\",\n  \"agent_servers\": {\n    \"claude-acp\": {\n      \"type\": \"registry\"\n    }\n  }\n}\n";
        let (_, open) = scan_jsonc(src);
        let pos = open.unwrap();
        let entry = agent_entry("/usr/local/bin/linnex-agent");
        let patched = format!("{}{}{}", &src[..pos], entry, &src[pos..]);
        // Патч содержит и старые ключи, и новый.
        assert!(patched.contains("claude-acp"));
        assert!(patched.contains("\"linnex\""));
        assert!(patched.contains("/usr/local/bin/linnex-agent"));
        assert!(agent_servers_block_contains(&patched, "linnex"));
    }
}
