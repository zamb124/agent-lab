//! Slash-команды сессии: команды клиента, которые не уходят в LLM платформы.
//!
//! Они меняют состояние клиента (режим подтверждений, агент разговора) или читают платформу
//! через REST-зеркала, отвечают сразу и рекламируются через `available_commands_update` —
//! IDE строит из них автодополнение.

use agent_client_protocol as acp;

/// Команда из первой строки промпта.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SlashCommand {
    /// `/agents` — агенты компании с отметкой текущего.
    Agents,
    /// `/agent <id>` — сменить агента разговора; разговор начнётся заново.
    AgentSwitch(String),
    /// `/mode <ask|auto_edit|allow_all>` — режим подтверждений, как переключатель IDE.
    Mode(String),
    /// `/tasks` — открытые задачи пользователя в worktracker.
    Tasks,
    /// `/task <заголовок>` — создать задачу, не выходя из IDE.
    TaskNew(String),
    /// `/docs` — последние документы.
    Docs,
    /// `/help` и любая неизвестная команда — справка.
    Help,
}

/// Имя, подсказка аргумента и описание каждой команды: один источник для рекламы и справки.
const CATALOG: &[(&str, Option<&str>, &str)] = &[
    ("agents", None, "Список агентов компании — текущий отмечен"),
    (
        "agent",
        Some("<id>"),
        "Переключить агента разговора (новый контекст)",
    ),
    (
        "mode",
        Some("<ask|auto_edit|allow_all>"),
        "Режим подтверждений инструментов",
    ),
    ("tasks", None, "Открытые задачи из платформы"),
    ("task", Some("<заголовок>"), "Создать задачу в платформе"),
    ("docs", None, "Последние документы платформы"),
    ("help", None, "Справка по командам"),
];

/// Команда — только `/` в начале промпта; `/` в середине текста уходит в LLM как есть.
pub fn parse(text: &str) -> Option<SlashCommand> {
    let mut parts = text
        .trim_start()
        .strip_prefix('/')?
        .splitn(2, char::is_whitespace);
    let name = parts.next()?.to_lowercase();
    // Аргумент — весь текст после имени: заголовок задачи состоит из нескольких слов.
    let argument = parts
        .next()
        .map(str::trim)
        .filter(|argument| !argument.is_empty());
    let first_word = argument.and_then(|argument| argument.split_whitespace().next());
    Some(match (name.as_str(), argument, first_word) {
        ("agents", _, _) => SlashCommand::Agents,
        ("agent", _, Some(flow_id)) => SlashCommand::AgentSwitch(flow_id.to_string()),
        ("mode", _, Some(mode)) => SlashCommand::Mode(mode.to_string()),
        ("tasks", _, _) => SlashCommand::Tasks,
        ("task", Some(title), _) => SlashCommand::TaskNew(title.to_string()),
        ("docs", _, _) => SlashCommand::Docs,
        _ => SlashCommand::Help,
    })
}

pub fn advertised() -> Vec<acp::AvailableCommand> {
    CATALOG
        .iter()
        .map(|(name, hint, description)| {
            let command = acp::AvailableCommand::new(*name, *description);
            match hint {
                Some(hint) => command.input(acp::AvailableCommandInput::Unstructured(
                    acp::UnstructuredCommandInput::new(*hint),
                )),
                None => command,
            }
        })
        .collect()
}

pub fn help_text() -> String {
    let mut out = String::from("Команды сессии:\n");
    for (name, hint, description) in CATALOG {
        match hint {
            Some(hint) => out.push_str(&format!("  /{name} {hint} — {description}\n")),
            None => out.push_str(&format!("  /{name} — {description}\n")),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_commands() {
        assert_eq!(parse("/agents"), Some(SlashCommand::Agents));
        assert_eq!(
            parse("/agent lara-flow"),
            Some(SlashCommand::AgentSwitch("lara-flow".into()))
        );
        assert_eq!(
            parse("/mode allow_all"),
            Some(SlashCommand::Mode("allow_all".into()))
        );
        assert_eq!(parse("/help"), Some(SlashCommand::Help));
        assert_eq!(parse("/unknown"), Some(SlashCommand::Help));
        assert_eq!(
            parse("/agent"),
            Some(SlashCommand::Help),
            "без аргумента — справка"
        );
        assert_eq!(parse("/tasks"), Some(SlashCommand::Tasks));
        assert_eq!(
            parse("/task купить молоко и хлеб"),
            Some(SlashCommand::TaskNew("купить молоко и хлеб".into())),
            "заголовок — вся строка, не первое слово"
        );
        assert_eq!(parse("/task"), Some(SlashCommand::Help));
        assert_eq!(parse("/docs"), Some(SlashCommand::Docs));
        assert_eq!(parse("/"), Some(SlashCommand::Help));
    }

    #[test]
    fn plain_text_is_not_command() {
        assert_eq!(parse("привет"), None);
        assert_eq!(
            parse("путь /etc/hosts"),
            None,
            "slash в середине — не команда"
        );
        assert_eq!(parse(""), None);
    }

    #[test]
    fn advertised_commands_carry_argument_hints() {
        let commands = advertised();
        assert_eq!(commands.len(), CATALOG.len());
        let agent = serde_json::to_value(&commands[1]).unwrap();
        assert_eq!(agent["name"], "agent");
        assert_eq!(agent["input"]["hint"], "<id>");
        assert!(help_text().contains("/task <заголовок>"));
    }
}
