//! Slash-команды сессии — мета-команды клиента, НЕ уходящие в LLM платформы.
//!
//! Архитектурная граница: команды про состояние КЛИЕНТА (режим подтверждений,
//! выбор агента компании) исполняются локально в агенте и отвечают мгновенно;
//! рекламируются протокольно через `available_commands_update` — IDE рисует
//! нативный автокомплит, пользователь не угадывает синтаксис.

use agent_client_protocol as acp;

/// Разобранная команда первой строки prompt'а.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SlashCommand {
    /// `/agents` — список агентов компании с отметкой текущего.
    Agents,
    /// `/agent <id>` — переключить агента разговора (свежий контекст нового flow).
    AgentSwitch(String),
    /// `/mode <ask|auto_edit|allow_all>` — режим подтверждений, parity с set_mode.
    Mode(String),
    /// `/tasks` — открытые задачи пользователя из worktracker платформы.
    Tasks,
    /// `/task <заголовок>` — создать задачу в worktracker, не выходя из IDE.
    TaskNew(String),
    /// `/docs` — последние документы пользователя из office платформы.
    Docs,
    /// `/help` или неизвестная — справка по командам.
    Help,
}

/// Парсинг строго первой строки: `/`-префикс + имя + аргумент.
/// Не-команда (обычный текст, вложенный `/` в середине) — None, уходит в LLM.
pub fn parse(text: &str) -> Option<SlashCommand> {
    let first = text.trim_start();
    if !first.starts_with('/') {
        return None;
    }
    let mut parts = first.split_whitespace();
    let name = parts.next().unwrap_or("").trim_start_matches('/').to_lowercase();
    let arg = parts.next().map(|s| s.to_string());
    match name.as_str() {
        "agents" => Some(SlashCommand::Agents),
        "agent" => Some(match arg {
            Some(id) if !id.is_empty() => SlashCommand::AgentSwitch(id),
            _ => SlashCommand::Help,
        }),
        "mode" => Some(match arg {
            Some(id) if !id.is_empty() => SlashCommand::Mode(id),
            _ => SlashCommand::Help,
        }),
        "tasks" => Some(SlashCommand::Tasks),
        "task" => {
            // Заголовок задачи — вся строка после имени команды, не только первое слово.
            let title = first["/task".len()..].trim().to_string();
            Some(if title.is_empty() { SlashCommand::Help } else { SlashCommand::TaskNew(title) })
        }
        "docs" => Some(SlashCommand::Docs),
        _ => Some(SlashCommand::Help),
    }
}

/// Каталог рекламируемых команд — единый источник и для available_commands_update,
/// и для справки `/help`: расхождение невозможно по построению.
pub fn catalog() -> Vec<(&'static str, &'static str)> {
    vec![
        ("/agents", "Список агентов компании — текущий отмечен"),
        ("/agent <id>", "Переключить агента разговора (новый контекст)"),
        ("/mode <ask|auto_edit|allow_all>", "Режим подтверждений инструментов"),
        ("/tasks", "Открытые задачи из платформы"),
        ("/task <заголовок>", "Создать задачу в платформе"),
        ("/docs", "Последние документы платформы"),
        ("/help", "Справка по командам"),
    ]
}

/// Протокольная реклама — IDE строит автокомплит из этих описаний.
pub fn advertised() -> Vec<acp::AvailableCommand> {
    catalog()
        .iter()
        .map(|(name, desc)| {
            let cmd_name = name.split_whitespace().next().unwrap_or(name).trim_start_matches('/');
            acp::AvailableCommand::new(cmd_name, *desc)
        })
        .collect()
}

/// Текст справки — из того же каталога, что и реклама.
pub fn help_text() -> String {
    let mut out = String::from("Команды сессии:\n");
    for (name, desc) in catalog() {
        out.push_str(&format!("  {name} — {desc}\n"));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_commands() {
        assert_eq!(parse("/agents"), Some(SlashCommand::Agents));
        assert_eq!(parse("/agent lara-flow"), Some(SlashCommand::AgentSwitch("lara-flow".into())));
        assert_eq!(parse("/mode allow_all"), Some(SlashCommand::Mode("allow_all".into())));
        assert_eq!(parse("/help"), Some(SlashCommand::Help));
        assert_eq!(parse("/unknown"), Some(SlashCommand::Help));
        assert_eq!(parse("/agent"), Some(SlashCommand::Help), "без аргумента — справка");
        assert_eq!(parse("/tasks"), Some(SlashCommand::Tasks));
        assert_eq!(
            parse("/task купить молоко и хлеб"),
            Some(SlashCommand::TaskNew("купить молоко и хлеб".into())),
            "заголовок — вся строка, не первое слово"
        );
        assert_eq!(parse("/task"), Some(SlashCommand::Help));
        assert_eq!(parse("/docs"), Some(SlashCommand::Docs));
    }

    #[test]
    fn plain_text_is_not_command() {
        assert_eq!(parse("привет"), None);
        assert_eq!(parse("путь /etc/hosts"), None, "slash в середине — не команда");
        assert_eq!(parse(""), None);
    }

    #[test]
    fn catalog_matches_advertised() {
        assert_eq!(catalog().len(), advertised().len());
    }
}
