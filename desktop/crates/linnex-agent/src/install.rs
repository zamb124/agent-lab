//! `linnex-agent install` / `uninstall`: регистрация агента в установленных IDE.
//!
//! ACP-клиенты не находят внешних агентов сами — бинарь прописывается в их конфигурации:
//! Zed — `agent_servers` в settings.json (JSONC: комментарии пользователя сохраняются),
//! JetBrains — `agent_servers` в `~/.jetbrains/acp.json`. Регистрация указывает на стабильную
//! копию бинаря, поэтому не устаревает, когда распакованный архив удаляют.

use std::path::{Path, PathBuf};

use linnex_core::paths;

const AGENT_SERVERS: &str = "agent_servers";
const COMMAND: &str = "command";
const BACKUP_SUFFIX: &str = concat!(".", env!("CARGO_PKG_NAME"), "-backup");

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Change {
    Created,
    Added,
    Updated,
    Unchanged,
    Removed,
    Absent,
}

/// Регистрирует агента во всех найденных IDE. Нет ни одной IDE — ошибка до копирования бинаря.
pub fn install(report: &mut Vec<String>) -> Result<(), String> {
    let zed_dir = zed_config_dir()?;
    let jetbrains_dir = jetbrains_config_dir()?;
    let zed = dir_exists(&zed_dir)?;
    let jetbrains = dir_exists(&jetbrains_dir)?;
    if !zed && !jetbrains {
        return Err(format!(
            "IDE не найдены: нет {} (Zed) и {} (JetBrains)",
            zed_dir.display(),
            jetbrains_dir.display()
        ));
    }
    let binary = install_binary(report)?;
    let command = binary
        .to_str()
        .ok_or_else(|| format!("путь бинаря не в UTF-8: {}", binary.display()))?;
    report.push(format!("бинарь: {command}"));
    if zed {
        let settings = zed_dir.join("settings.json");
        report.push(describe(
            "Zed",
            zed::register(&settings, command)?,
            &settings,
        ));
    } else {
        report.push(format!("Zed: не найден ({})", zed_dir.display()));
    }
    if jetbrains {
        let config = jetbrains_acp_path()?;
        report.push(describe(
            "JetBrains",
            jetbrains::register(&config, command)?,
            &config,
        ));
    } else {
        report.push(format!(
            "JetBrains: не найден ({})",
            jetbrains_dir.display()
        ));
    }
    Ok(())
}

/// Снимает регистрацию из обеих IDE и удаляет стабильный бинарь.
pub fn uninstall(report: &mut Vec<String>) -> Result<(), String> {
    let settings = zed_config_dir()?.join("settings.json");
    report.push(describe("Zed", zed::unregister(&settings)?, &settings));
    let config = jetbrains_acp_path()?;
    report.push(describe(
        "JetBrains",
        jetbrains::unregister(&config)?,
        &config,
    ));
    remove_binary(report)
}

fn describe(ide: &str, change: Change, path: &Path) -> String {
    let what = match change {
        Change::Created => "создан конфиг, агент зарегистрирован",
        Change::Added => "агент зарегистрирован",
        Change::Updated => "путь агента обновлён",
        Change::Unchanged => "агент уже зарегистрирован, без изменений",
        Change::Removed => "регистрация удалена",
        Change::Absent => "регистрации нет",
    };
    format!("{ide}: {what} — {}", path.display())
}

// ---------- Пути ----------

fn path_error(err: paths::PathsError) -> String {
    err.to_string()
}

/// Каталог конфигурации Zed: `~/.config/zed` на macOS, XDG на Linux, `%APPDATA%\Zed` на Windows.
fn zed_config_dir() -> Result<PathBuf, String> {
    #[cfg(windows)]
    {
        Ok(paths::roaming_dir().map_err(path_error)?.join("Zed"))
    }
    #[cfg(target_os = "macos")]
    {
        Ok(paths::home_dir()
            .map_err(path_error)?
            .join(".config")
            .join("zed"))
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        Ok(xdg_config_home()?.join("zed"))
    }
}

/// Каталог настроек IDE JetBrains: его наличие и означает, что IDE установлена.
fn jetbrains_config_dir() -> Result<PathBuf, String> {
    #[cfg(windows)]
    {
        Ok(paths::roaming_dir().map_err(path_error)?.join("JetBrains"))
    }
    #[cfg(target_os = "macos")]
    {
        Ok(paths::home_dir()
            .map_err(path_error)?
            .join("Library")
            .join("Application Support")
            .join("JetBrains"))
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        Ok(xdg_config_home()?.join("JetBrains"))
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
fn xdg_config_home() -> Result<PathBuf, String> {
    match std::env::var_os("XDG_CONFIG_HOME").filter(|value| !value.is_empty()) {
        Some(dir) => Ok(PathBuf::from(dir)),
        None => Ok(paths::home_dir().map_err(path_error)?.join(".config")),
    }
}

/// Реестр ACP-агентов JetBrains — общий для всех IDE платформы.
fn jetbrains_acp_path() -> Result<PathBuf, String> {
    Ok(paths::home_dir()
        .map_err(path_error)?
        .join(".jetbrains")
        .join("acp.json"))
}

/// Стабильный путь бинаря, на который указывают регистрации в IDE.
pub fn stable_binary_path() -> Result<PathBuf, String> {
    #[cfg(windows)]
    {
        Ok(paths::local_data_dir()
            .map_err(path_error)?
            .join(linnex_core::brand::IDENTIFIER)
            .join("bin")
            .join(concat!(env!("CARGO_PKG_NAME"), ".exe")))
    }
    #[cfg(not(windows))]
    {
        Ok(paths::home_dir()
            .map_err(path_error)?
            .join(".local")
            .join("bin")
            .join(env!("CARGO_PKG_NAME")))
    }
}

fn dir_exists(path: &Path) -> Result<bool, String> {
    match std::fs::metadata(path) {
        Ok(metadata) => Ok(metadata.is_dir()),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(err) => Err(format!("{}: {err}", path.display())),
    }
}

fn file_exists(path: &Path) -> Result<bool, String> {
    path.try_exists()
        .map_err(|err| format!("{}: {err}", path.display()))
}

// ---------- Файлы конфигурации ----------

fn read_optional(path: &Path) -> Result<Option<String>, String> {
    match std::fs::read_to_string(path) {
        Ok(contents) => Ok(Some(contents)),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(format!("{}: {err}", path.display())),
    }
}

/// Запись на месте, а не rename: settings.json часто — симлинк из dotfiles пользователя.
fn write_config(path: &Path, contents: &str) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|err| format!("{}: {err}", parent.display()))?;
    }
    std::fs::write(path, contents).map_err(|err| format!("{}: {err}", path.display()))
}

/// Копия прежнего конфига рядом с ним: правка точечная, но настройки пользователя дороже.
fn backup(path: &Path, contents: &str) -> Result<(), String> {
    let mut name = path
        .file_name()
        .ok_or_else(|| format!("{}: not a file path", path.display()))?
        .to_os_string();
    name.push(BACKUP_SUFFIX);
    let backup = path.with_file_name(name);
    std::fs::write(&backup, contents).map_err(|err| format!("{}: {err}", backup.display()))
}

fn json_string(value: &str) -> Result<String, String> {
    serde_json::to_string(value).map_err(|err| format!("json string: {err}"))
}

// ---------- Бинарь ----------

/// Копирует запущенный бинарь в стабильный путь, если запущен не он сам.
fn install_binary(report: &mut Vec<String>) -> Result<PathBuf, String> {
    let stable = stable_binary_path()?;
    let current = std::env::current_exe()
        .and_then(std::fs::canonicalize)
        .map_err(|err| format!("current executable: {err}"))?;
    if file_exists(&stable)? {
        let installed =
            std::fs::canonicalize(&stable).map_err(|err| format!("{}: {err}", stable.display()))?;
        if installed == current {
            return Ok(stable);
        }
    }
    let dir = stable
        .parent()
        .ok_or_else(|| format!("{}: no parent directory", stable.display()))?;
    std::fs::create_dir_all(dir).map_err(|err| format!("{}: {err}", dir.display()))?;
    let staged = sibling(&stable, "new")?;
    std::fs::copy(&current, &staged).map_err(|err| format!("{}: {err}", staged.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&staged, std::fs::Permissions::from_mode(0o755))
            .map_err(|err| format!("{}: {err}", staged.display()))?;
    }
    replace_binary(&staged, &stable, report)?;
    Ok(stable)
}

fn sibling(path: &Path, suffix: &str) -> Result<PathBuf, String> {
    let mut name = path
        .file_name()
        .ok_or_else(|| format!("{}: not a file path", path.display()))?
        .to_os_string();
    name.push(".");
    name.push(suffix);
    Ok(path.with_file_name(name))
}

/// rename поверх старого файла атомарен, а новый inode не ломает кэш проверки подписи macOS,
/// который убивает бинарь, перезаписанный на месте.
#[cfg(not(windows))]
fn replace_binary(staged: &Path, stable: &Path, _report: &mut Vec<String>) -> Result<(), String> {
    std::fs::rename(staged, stable).map_err(|err| format!("{}: {err}", stable.display()))
}

/// Windows не даёт удалить или перезаписать запущенный exe, но даёт его переименовать:
/// старая копия уходит в сторону до появления новой и возвращается, если замена не удалась.
#[cfg(windows)]
fn replace_binary(staged: &Path, stable: &Path, report: &mut Vec<String>) -> Result<(), String> {
    let aside = sibling(stable, "old")?;
    if file_exists(&aside)? {
        std::fs::remove_file(&aside).map_err(|err| {
            format!(
                "{} занят запущенным агентом прошлой версии ({err}): закройте IDE и повторите",
                aside.display()
            )
        })?;
    }
    let had_previous = file_exists(stable)?;
    if had_previous {
        std::fs::rename(stable, &aside).map_err(|err| format!("{}: {err}", stable.display()))?;
    }
    if let Err(err) = std::fs::rename(staged, stable) {
        if had_previous {
            if let Err(restore) = std::fs::rename(&aside, stable) {
                return Err(format!(
                    "{}: {err}; прежний бинарь остался в {} ({restore})",
                    stable.display(),
                    aside.display()
                ));
            }
        }
        return Err(format!("{}: {err}", stable.display()));
    }
    if had_previous {
        if let Err(err) = std::fs::remove_file(&aside) {
            report.push(format!(
                "прежняя копия {} занята запущенным агентом ({err}) — удалится при следующей установке",
                aside.display()
            ));
        }
    }
    Ok(())
}

fn remove_binary(report: &mut Vec<String>) -> Result<(), String> {
    let stable = stable_binary_path()?;
    #[cfg(windows)]
    {
        let aside = sibling(&stable, "old")?;
        if file_exists(&aside)? {
            std::fs::remove_file(&aside).map_err(|err| format!("{}: {err}", aside.display()))?;
        }
    }
    match std::fs::remove_file(&stable) {
        Ok(()) => {
            report.push(format!("бинарь удалён: {}", stable.display()));
            Ok(())
        }
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {
            report.push(format!("бинаря нет: {}", stable.display()));
            Ok(())
        }
        Err(err) => Err(format!("{}: {err}", stable.display())),
    }
}

// ---------- Zed: settings.json (JSONC) ----------

mod zed {
    use std::path::Path;

    use linnex_core::brand;

    use super::{backup, json_string, read_optional, write_config, Change, AGENT_SERVERS, COMMAND};

    /// Отступ членов корня и `agent_servers`: файл, который создаёт сам Zed, отформатирован так же.
    const ROOT_INDENT: &str = "  ";
    const SERVERS_INDENT: &str = "    ";

    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    pub(super) enum Token {
        Open,
        Close,
        OpenArray,
        CloseArray,
        Colon,
        Comma,
        Str,
        Literal,
    }

    /// Лексема JSONC и её байтовый диапазон в исходном тексте.
    #[derive(Debug, Clone, Copy)]
    pub(super) struct Lexeme {
        pub(super) token: Token,
        pub(super) start: usize,
        pub(super) end: usize,
    }

    /// Член объекта: индексы лексем ключа, начала значения и первой лексемы после значения.
    #[derive(Debug, Clone, Copy)]
    struct Member {
        key: usize,
        value: usize,
        after: usize,
    }

    /// Лексер JSONC: строки, комментарии `//` и `/* */`, структурные символы и литералы.
    pub(super) fn lex(src: &str) -> Result<Vec<Lexeme>, String> {
        let bytes = src.as_bytes();
        let mut lexemes = Vec::new();
        let mut index = 0;
        while index < bytes.len() {
            let start = index;
            let token = match bytes[start] {
                b' ' | b'\t' | b'\r' | b'\n' => {
                    index += 1;
                    continue;
                }
                b'/' if bytes.get(start + 1) == Some(&b'/') => {
                    while index < bytes.len() && bytes[index] != b'\n' {
                        index += 1;
                    }
                    continue;
                }
                b'/' if bytes.get(start + 1) == Some(&b'*') => {
                    let close = src[start + 2..]
                        .find("*/")
                        .ok_or_else(|| format!("unterminated comment at byte {start}"))?;
                    index = start + 2 + close + 2;
                    continue;
                }
                b'"' => {
                    index += 1;
                    loop {
                        match bytes.get(index) {
                            None => return Err(format!("unterminated string at byte {start}")),
                            Some(b'\\') => index += 2,
                            Some(b'"') => break,
                            Some(_) => index += 1,
                        }
                    }
                    index += 1;
                    Token::Str
                }
                b'{' => single(&mut index, Token::Open),
                b'}' => single(&mut index, Token::Close),
                b'[' => single(&mut index, Token::OpenArray),
                b']' => single(&mut index, Token::CloseArray),
                b':' => single(&mut index, Token::Colon),
                b',' => single(&mut index, Token::Comma),
                _ => {
                    while index < bytes.len() && !is_delimiter(bytes[index]) {
                        index += 1;
                    }
                    if index == start {
                        return Err(format!("unexpected character at byte {start}"));
                    }
                    Token::Literal
                }
            };
            lexemes.push(Lexeme {
                token,
                start,
                end: index,
            });
        }
        Ok(lexemes)
    }

    fn single(index: &mut usize, token: Token) -> Token {
        *index += 1;
        token
    }

    fn is_delimiter(byte: u8) -> bool {
        matches!(
            byte,
            b' ' | b'\t' | b'\r' | b'\n' | b'{' | b'}' | b'[' | b']' | b':' | b',' | b'"' | b'/'
        )
    }

    /// Разобранный settings.json: правки — вставки и замены диапазонов исходного текста,
    /// всё остальное (комментарии, форматирование) остаётся как было.
    struct Document<'a> {
        src: &'a str,
        lexemes: Vec<Lexeme>,
    }

    impl<'a> Document<'a> {
        fn parse(src: &'a str) -> Result<Self, String> {
            let document = Self {
                src,
                lexemes: lex(src)?,
            };
            if document.token(0) != Some(Token::Open) {
                return Err("settings.json does not contain a JSON object".into());
            }
            if document.skip_value(0)? != document.lexemes.len() {
                return Err("unexpected content after the root object".into());
            }
            Ok(document)
        }

        fn token(&self, index: usize) -> Option<Token> {
            self.lexemes.get(index).map(|lexeme| lexeme.token)
        }

        /// Индекс лексемы сразу после значения, которое начинается с `start`.
        fn skip_value(&self, start: usize) -> Result<usize, String> {
            match self.token(start) {
                Some(Token::Str | Token::Literal) => Ok(start + 1),
                Some(Token::Open | Token::OpenArray) => {
                    let mut depth = 0usize;
                    for (index, lexeme) in self.lexemes.iter().enumerate().skip(start) {
                        match lexeme.token {
                            Token::Open | Token::OpenArray => depth += 1,
                            Token::Close | Token::CloseArray => {
                                depth -= 1;
                                if depth == 0 {
                                    return Ok(index + 1);
                                }
                            }
                            _ => {}
                        }
                    }
                    Err("unterminated object or array".into())
                }
                _ => Err("expected a value".into()),
            }
        }

        /// Члены объекта, открытого лексемой `open`; висячая запятая JSONC допустима.
        fn members(&self, open: usize) -> Result<Vec<Member>, String> {
            if self.token(open) != Some(Token::Open) {
                return Err("expected an object".into());
            }
            let mut members = Vec::new();
            let mut index = open + 1;
            loop {
                match self.token(index) {
                    Some(Token::Close) => return Ok(members),
                    Some(Token::Str) => {
                        if self.token(index + 1) != Some(Token::Colon) {
                            return Err("expected ':' after an object key".into());
                        }
                        let value = index + 2;
                        let after = self.skip_value(value)?;
                        members.push(Member {
                            key: index,
                            value,
                            after,
                        });
                        index = match self.token(after) {
                            Some(Token::Comma) => after + 1,
                            Some(Token::Close) => after,
                            _ => return Err("expected ',' or '}' after an object member".into()),
                        };
                    }
                    _ => return Err("expected an object key".into()),
                }
            }
        }

        fn string(&self, index: usize) -> Result<String, String> {
            let lexeme = self.lexemes[index];
            serde_json::from_str(&self.src[lexeme.start..lexeme.end])
                .map_err(|err| format!("string at byte {}: {err}", lexeme.start))
        }

        fn find(&self, members: &[Member], key: &str) -> Result<Option<usize>, String> {
            for (position, member) in members.iter().enumerate() {
                if self.string(member.key)? == key {
                    return Ok(Some(position));
                }
            }
            Ok(None)
        }

        /// Объект-значение члена `key` объекта `open`: `None` — такого члена нет.
        fn object_member(&self, open: usize, key: &str) -> Result<Option<usize>, String> {
            let members = self.members(open)?;
            let Some(position) = self.find(&members, key)? else {
                return Ok(None);
            };
            let value = members[position].value;
            if self.token(value) != Some(Token::Open) {
                return Err(format!("{key} is not an object"));
            }
            Ok(Some(value))
        }

        /// Вставка первым членом объекта; закрывающая скобка пустого объекта встаёт на отступ выше.
        fn insert_first(
            &self,
            open: usize,
            key: &str,
            value: &str,
            indent: &str,
        ) -> Result<String, String> {
            let at = self.lexemes[open].end;
            let tail = if self.members(open)?.is_empty() {
                format!("\n{}", &indent[ROOT_INDENT.len()..])
            } else {
                ",".to_string()
            };
            Ok(format!(
                "{}\n{indent}{}: {value}{tail}{}",
                &self.src[..at],
                json_string(key)?,
                &self.src[at..]
            ))
        }

        /// Удаление члена вместе с его запятой: файл остаётся валидным JSONC.
        fn remove(&self, open: usize, key: &str) -> Result<Option<String>, String> {
            let members = self.members(open)?;
            let Some(position) = self.find(&members, key)? else {
                return Ok(None);
            };
            let member = members[position];
            let value_end = self.lexemes[member.after - 1].end;
            let (start, end) = if self.token(member.after) == Some(Token::Comma) {
                // Пробелы после запятой уходят вместе с членом, комментарий следующего — остаётся.
                let comma_end = self.lexemes[member.after].end;
                let rest = &self.src[comma_end..];
                let spaces = rest.len()
                    - rest
                        .trim_start_matches(|c: char| c.is_ascii_whitespace())
                        .len();
                (self.lexemes[member.key].start, comma_end + spaces)
            } else if position > 0 {
                (self.lexemes[members[position - 1].after].start, value_end)
            } else {
                (self.lexemes[open].end, value_end)
            };
            Ok(Some(format!("{}{}", &self.src[..start], &self.src[end..])))
        }
    }

    /// Значение записи агента; `indent` — отступ строки её ключа.
    fn entry(command: &str, indent: &str) -> Result<String, String> {
        Ok(format!(
            "{{\n{indent}  \"type\": \"custom\",\n{indent}  \"{COMMAND}\": {},\n{indent}  \"args\": [],\n{indent}  \"env\": {{}}\n{indent}}}",
            json_string(command)?
        ))
    }

    fn servers_block(command: &str) -> Result<String, String> {
        Ok(format!(
            "{{\n{SERVERS_INDENT}{}: {}\n{ROOT_INDENT}}}",
            json_string(brand::PRODUCT_NAME)?,
            entry(command, SERVERS_INDENT)?
        ))
    }

    pub(super) fn register(settings: &Path, command: &str) -> Result<Change, String> {
        let Some(src) = read_optional(settings)? else {
            write_config(
                settings,
                &format!(
                    "{{\n{ROOT_INDENT}{}: {}\n}}\n",
                    json_string(AGENT_SERVERS)?,
                    servers_block(command)?
                ),
            )?;
            return Ok(Change::Created);
        };
        let (patched, change) =
            registered(&src, command).map_err(|err| format!("{}: {err}", settings.display()))?;
        if change != Change::Unchanged {
            backup(settings, &src)?;
            write_config(settings, &patched)?;
        }
        Ok(change)
    }

    /// Текст с регистрацией: команда сравнивается и пишется через JSON-кодек, поэтому обратные
    /// слэши путей Windows остаются валидной JSON-строкой.
    pub(super) fn registered(src: &str, command: &str) -> Result<(String, Change), String> {
        let document = Document::parse(src)?;
        let Some(servers) = document.object_member(0, AGENT_SERVERS)? else {
            let patched =
                document.insert_first(0, AGENT_SERVERS, &servers_block(command)?, ROOT_INDENT)?;
            return Ok((patched, Change::Added));
        };
        let Some(agent) = document.object_member(servers, brand::PRODUCT_NAME)? else {
            let patched = document.insert_first(
                servers,
                brand::PRODUCT_NAME,
                &entry(command, SERVERS_INDENT)?,
                SERVERS_INDENT,
            )?;
            return Ok((patched, Change::Added));
        };
        let fields = document.members(agent)?;
        let Some(position) = document.find(&fields, COMMAND)? else {
            return Err(format!(
                "{} entry has no {COMMAND}: fix it manually or remove it",
                brand::PRODUCT_NAME
            ));
        };
        let value = fields[position].value;
        if document.token(value) != Some(Token::Str) {
            return Err(format!("{} {COMMAND} is not a string", brand::PRODUCT_NAME));
        }
        if document.string(value)? == command {
            return Ok((src.to_string(), Change::Unchanged));
        }
        let literal = document.lexemes[value];
        let patched = format!(
            "{}{}{}",
            &src[..literal.start],
            json_string(command)?,
            &src[literal.end..]
        );
        Ok((patched, Change::Updated))
    }

    pub(super) fn unregister(settings: &Path) -> Result<Change, String> {
        let Some(src) = read_optional(settings)? else {
            return Ok(Change::Absent);
        };
        let Some(patched) =
            unregistered(&src).map_err(|err| format!("{}: {err}", settings.display()))?
        else {
            return Ok(Change::Absent);
        };
        backup(settings, &src)?;
        write_config(settings, &patched)?;
        Ok(Change::Removed)
    }

    pub(super) fn unregistered(src: &str) -> Result<Option<String>, String> {
        let document = Document::parse(src)?;
        let Some(servers) = document.object_member(0, AGENT_SERVERS)? else {
            return Ok(None);
        };
        document.remove(servers, brand::PRODUCT_NAME)
    }
}

// ---------- JetBrains: ~/.jetbrains/acp.json ----------

mod jetbrains {
    use std::path::Path;

    use linnex_core::brand;

    use super::{backup, read_optional, write_config, Change, AGENT_SERVERS, COMMAND};

    type JsonObject = serde_json::Map<String, serde_json::Value>;

    fn parse(path: &Path, src: &str) -> Result<JsonObject, String> {
        match serde_json::from_str(src).map_err(|err| format!("{}: {err}", path.display()))? {
            serde_json::Value::Object(config) => Ok(config),
            _ => Err(format!("{}: root is not a JSON object", path.display())),
        }
    }

    fn servers<'a>(
        path: &Path,
        config: &'a mut JsonObject,
    ) -> Result<Option<&'a mut JsonObject>, String> {
        match config.get_mut(AGENT_SERVERS) {
            None => Ok(None),
            Some(serde_json::Value::Object(servers)) => Ok(Some(servers)),
            Some(_) => Err(format!(
                "{}: {AGENT_SERVERS} is not an object",
                path.display()
            )),
        }
    }

    fn save(path: &Path, previous: Option<&str>, config: JsonObject) -> Result<(), String> {
        if let Some(previous) = previous {
            backup(path, previous)?;
        }
        let mut text = serde_json::to_string_pretty(&serde_json::Value::Object(config))
            .map_err(|err| format!("{}: {err}", path.display()))?;
        text.push('\n');
        write_config(path, &text)
    }

    fn entry(command: &str) -> serde_json::Value {
        let mut entry = JsonObject::new();
        entry.insert(COMMAND.into(), command.into());
        entry.insert("args".into(), serde_json::Value::Array(Vec::new()));
        entry.insert("env".into(), serde_json::Value::Object(JsonObject::new()));
        serde_json::Value::Object(entry)
    }

    pub(super) fn register(path: &Path, command: &str) -> Result<Change, String> {
        let previous = read_optional(path)?;
        let mut config = match &previous {
            Some(src) => parse(path, src)?,
            None => JsonObject::new(),
        };
        let servers = match config
            .entry(AGENT_SERVERS)
            .or_insert_with(|| serde_json::Value::Object(JsonObject::new()))
        {
            serde_json::Value::Object(servers) => servers,
            _ => {
                return Err(format!(
                    "{}: {AGENT_SERVERS} is not an object",
                    path.display()
                ))
            }
        };
        let change = match servers.get_mut(brand::PRODUCT_NAME) {
            None => {
                servers.insert(brand::PRODUCT_NAME.into(), entry(command));
                if previous.is_some() {
                    Change::Added
                } else {
                    Change::Created
                }
            }
            Some(serde_json::Value::Object(existing)) => match existing.get(COMMAND) {
                Some(serde_json::Value::String(current)) if current == command => {
                    return Ok(Change::Unchanged);
                }
                Some(serde_json::Value::String(_)) => {
                    existing.insert(COMMAND.into(), command.into());
                    Change::Updated
                }
                _ => {
                    return Err(format!(
                        "{}: {} entry has no string {COMMAND}: fix it manually or remove it",
                        path.display(),
                        brand::PRODUCT_NAME
                    ));
                }
            },
            Some(_) => {
                return Err(format!(
                    "{}: {} entry is not an object",
                    path.display(),
                    brand::PRODUCT_NAME
                ));
            }
        };
        save(path, previous.as_deref(), config)?;
        Ok(change)
    }

    pub(super) fn unregister(path: &Path) -> Result<Change, String> {
        let Some(previous) = read_optional(path)? else {
            return Ok(Change::Absent);
        };
        let mut config = parse(path, &previous)?;
        let Some(servers) = servers(path, &mut config)? else {
            return Ok(Change::Absent);
        };
        if servers.shift_remove(brand::PRODUCT_NAME).is_none() {
            return Ok(Change::Absent);
        }
        save(path, Some(&previous), config)?;
        Ok(Change::Removed)
    }
}

#[cfg(test)]
mod tests {
    use linnex_core::brand;

    use super::zed::{lex, Token};
    use super::*;

    /// JSONC → JSON для проверки результата: без комментариев и висячих запятых.
    fn jsonc_value(src: &str) -> serde_json::Value {
        let lexemes = lex(src).unwrap();
        let mut json = String::new();
        for (index, lexeme) in lexemes.iter().enumerate() {
            let closes_next = matches!(
                lexemes.get(index + 1).map(|next| next.token),
                Some(Token::Close | Token::CloseArray)
            );
            if lexeme.token == Token::Comma && closes_next {
                continue;
            }
            json.push_str(&src[lexeme.start..lexeme.end]);
        }
        serde_json::from_str(&json).unwrap()
    }

    fn agent_command(value: &serde_json::Value) -> &str {
        value[AGENT_SERVERS][brand::PRODUCT_NAME][COMMAND]
            .as_str()
            .unwrap()
    }

    const USER_SETTINGS: &str = "// Zed settings\n{\n  /* тема */\n  \"theme\": \"One Dark\",\n  \"agent_servers\": {\n    // чужой агент\n    \"claude-acp\": { \"type\": \"registry\" },\n  },\n}\n";

    #[test]
    fn new_settings_file_is_plain_json() {
        let dir = tempfile::tempdir().unwrap();
        let settings = dir.path().join("zed").join("settings.json");
        assert_eq!(
            zed::register(&settings, "/opt/la").unwrap(),
            Change::Created
        );
        let written: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(&settings).unwrap()).unwrap();
        assert_eq!(agent_command(&written), "/opt/la");
        assert_eq!(
            written[AGENT_SERVERS][brand::PRODUCT_NAME]["type"],
            "custom"
        );
    }

    #[test]
    fn registration_keeps_comments_and_other_agents() {
        let (patched, change) = zed::registered(USER_SETTINGS, "/home/u/.local/bin/la").unwrap();
        assert_eq!(change, Change::Added);
        assert!(patched.contains("// чужой агент") && patched.contains("/* тема */"));
        let value = jsonc_value(&patched);
        assert_eq!(value["theme"], "One Dark");
        assert_eq!(value[AGENT_SERVERS]["claude-acp"]["type"], "registry");
        assert_eq!(agent_command(&value), "/home/u/.local/bin/la");
        let (_, again) = zed::registered(&patched, "/home/u/.local/bin/la").unwrap();
        assert_eq!(again, Change::Unchanged);
    }

    #[test]
    fn agent_servers_block_is_created_when_missing() {
        for src in ["{}", "{\n  \"theme\": \"One Dark\"\n}\n"] {
            let (patched, change) = zed::registered(src, "/bin/la").unwrap();
            assert_eq!(change, Change::Added);
            assert_eq!(agent_command(&jsonc_value(&patched)), "/bin/la");
        }
    }

    #[test]
    fn windows_paths_stay_valid_json_and_compare_decoded() {
        let old = r"C:\Users\u\Downloads\la.exe";
        let new = r"C:\Users\u\AppData\Local\com.linnex.agent\bin\la.exe";
        let (installed, _) = zed::registered(USER_SETTINGS, old).unwrap();
        let (updated, change) = zed::registered(&installed, new).unwrap();
        assert_eq!(change, Change::Updated);
        assert_eq!(agent_command(&jsonc_value(&updated)), new);
        assert!(updated.contains(r#""C:\\Users\\u\\AppData\\Local"#));
        assert_eq!(zed::registered(&updated, new).unwrap().1, Change::Unchanged);
    }

    #[test]
    fn unregister_removes_only_our_entry() {
        let (installed, _) = zed::registered(USER_SETTINGS, "/bin/la").unwrap();
        let removed = zed::unregistered(&installed).unwrap().unwrap();
        let value = jsonc_value(&removed);
        assert!(value[AGENT_SERVERS].get(brand::PRODUCT_NAME).is_none());
        assert_eq!(value[AGENT_SERVERS]["claude-acp"]["type"], "registry");
        assert!(removed.contains("// чужой агент"));
        assert_eq!(zed::unregistered(&removed).unwrap(), None);

        let (only, _) = zed::registered("{}", "/bin/la").unwrap();
        let emptied = zed::unregistered(&only).unwrap().unwrap();
        assert_eq!(jsonc_value(&emptied)[AGENT_SERVERS], serde_json::json!({}));

        let last = format!(
            "{{\"agent_servers\": {{\"x\": 1, \"{}\": {{\"command\": \"/bin/la\"}}}}}}",
            brand::PRODUCT_NAME
        );
        let trimmed = zed::unregistered(&last).unwrap().unwrap();
        assert_eq!(
            jsonc_value(&trimmed)[AGENT_SERVERS],
            serde_json::json!({"x": 1})
        );
    }

    #[test]
    fn malformed_settings_are_errors_and_file_stays_untouched() {
        let dir = tempfile::tempdir().unwrap();
        let settings = dir.path().join("settings.json");
        let broken = "{ \"agent_servers\": { \"Linnex Agent\": ";
        std::fs::write(&settings, broken).unwrap();
        assert!(zed::register(&settings, "/bin/la").is_err());
        assert_eq!(std::fs::read_to_string(&settings).unwrap(), broken);
        assert!(zed::registered("// only a comment\n", "/bin/la").is_err());
        assert!(zed::registered("{\"agent_servers\": []}", "/bin/la").is_err());
    }

    #[test]
    fn jetbrains_registry_roundtrip() {
        let dir = tempfile::tempdir().unwrap();
        let config = dir.path().join(".jetbrains").join("acp.json");
        assert_eq!(
            jetbrains::register(&config, "/bin/la").unwrap(),
            Change::Created
        );
        assert_eq!(
            jetbrains::register(&config, "/bin/la").unwrap(),
            Change::Unchanged
        );
        let text = std::fs::read_to_string(&config).unwrap();
        let with_other = text.replace(
            "\"agent_servers\": {",
            "\"default_mcp_settings\": {},\n  \"agent_servers\": {\n    \"Gemini CLI\": {\"command\": \"gemini\"},",
        );
        std::fs::write(&config, &with_other).unwrap();
        assert_eq!(
            jetbrains::register(&config, r"C:\bin\la.exe").unwrap(),
            Change::Updated
        );
        let value: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(&config).unwrap()).unwrap();
        assert_eq!(agent_command(&value), r"C:\bin\la.exe");
        assert_eq!(value[AGENT_SERVERS]["Gemini CLI"]["command"], "gemini");
        let keys: Vec<&String> = value.as_object().unwrap().keys().collect();
        assert_eq!(keys, ["default_mcp_settings", AGENT_SERVERS]);

        assert_eq!(jetbrains::unregister(&config).unwrap(), Change::Removed);
        assert_eq!(jetbrains::unregister(&config).unwrap(), Change::Absent);
        let value: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(&config).unwrap()).unwrap();
        assert_eq!(value[AGENT_SERVERS]["Gemini CLI"]["command"], "gemini");
    }

    #[test]
    fn jetbrains_parse_failure_leaves_file_untouched() {
        let dir = tempfile::tempdir().unwrap();
        let config = dir.path().join("acp.json");
        std::fs::write(&config, "{ not json").unwrap();
        assert!(jetbrains::register(&config, "/bin/la").is_err());
        assert!(jetbrains::unregister(&config).is_err());
        assert_eq!(std::fs::read_to_string(&config).unwrap(), "{ not json");
    }
}
