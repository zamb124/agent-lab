//! Linnex Agent — ACP-адаптер платформы: единый агент для всех IDE по открытому протоколу.
//!
//! Тонкая поверхность над linnex-core: адаптирует JSON-RPC протокол ACP к вызовам ядра
//! и платформы. Не содержит логики исполнения — она вся в core и на сервере.

pub mod agent;
pub mod client_tools;
pub mod ide_exec;
pub mod slash_commands;

use std::cell::RefCell;
use std::collections::HashMap;
use std::rc::Rc;

use agent_client_protocol as acp;

/// Состояние одной ACP-сессии: рабочая папка из `session/new` (cwd проекта IDE).
pub struct SessionState {
    pub cwd: std::path::PathBuf,
    /// Агент платформы, выбранный для сессии (Lara по умолчанию).
    pub flow_id: Option<String>,
    /// durable-привязка сессии платформы: context+task продолжают один разговор
    /// сквозь IDE/браузер/компаньон — уникальная кросс-поверхностная семантика.
    pub context_id: Option<String>,
    pub task_id: Option<String>,
    /// Режим подтверждений сессии — разделяет семантику ядра с компаньоном.
    /// Разделяемая ячейка — single source of truth режима: set_session_mode из IDE,
    /// wave-исполнение и allow_always-флип пишут и читают одну ячейку, поэтому
    /// смена режима mid-turn применяется со следующего tool call (явная семантика протокола).
    pub permission_mode: std::rc::Rc<std::cell::RefCell<linnex_core::permission::PermissionMode>>,
    /// Кооперативная отмена turn'а: session/cancel выставляет флаг, исполнение
    /// проверяет на границах (стрим, каждый tool call, ожидание терминала).
    pub cancelled: std::rc::Rc<std::cell::Cell<bool>>,
    /// Идёт ли turn прямо сейчас: cancel вне активного turn'а отбрасывается
    /// конструктивно — stale cancel прошлого turn'а не может убить новый.
    pub turn_active: std::rc::Rc<std::cell::Cell<bool>>,
    /// Поколение turn'а: перебивание новым prompt'ом инкрементирует, guard старого
    /// turn'а при выходе НЕ снимает turn_active, если уже начался более новый —
    /// иначе выход перебитого turn'а гасил бы активность перебивающего.
    pub turn_generation: std::rc::Rc<std::cell::Cell<u64>>,
}

/// Зафиксированные возможности IDE-клиента из initialize — основа гибридного
/// исполнения: IDE с fs/terminal получает нативные diff и живой терминал.
#[derive(Debug, Clone, Copy, Default)]
pub struct ClientCaps {
    pub fs_read: bool,
    pub fs_write: bool,
    pub terminal: bool,
}

/// Разделяемое состояние агента между вызовами протокола.
pub struct AgentState {
    pub sessions: HashMap<String, SessionState>,
    pub next_session_seq: u64,
    /// Ключ платформы из keychain (компаньон уже залогинен → ноль сложности).
    pub api_key: Option<String>,
    pub host: Option<String>,
    /// Кэш discovery агентов компании (flow_id выбранного по умолчанию).
    pub default_flow_id: Option<String>,
    /// Пользователь платформы из профиля входа — приватные фильтры API
    /// (session/list показывает только СВОИ разговоры, не компании).
    pub user_id: Option<String>,
    /// Capabilities клиента из initialize — фиксируются один раз на процесс.
    pub client_caps: ClientCaps,
}

pub type SharedState = Rc<RefCell<AgentState>>;

pub fn new_shared_state() -> SharedState {
    Rc::new(RefCell::new(AgentState {
        sessions: HashMap::new(),
        next_session_seq: 0,
        api_key: None,
        host: None,
        default_flow_id: None,
        user_id: None,
        client_caps: ClientCaps::default(),
    }))
}

/// Извлечение текстового содержимого промпта из блоков контента ACP.
pub fn prompt_text(prompt: &[acp::ContentBlock]) -> String {
    let mut out = String::new();
    for block in prompt {
        if let acp::ContentBlock::Text(text) = block {
            if !out.is_empty() {
                out.push('\n');
            }
            out.push_str(&text.text);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prompt_text_concatenates_text_blocks() {
        let blocks = vec![
            acp::ContentBlock::Text(acp::TextContent::new("hello".to_string())),
            acp::ContentBlock::Text(acp::TextContent::new("world".to_string())),
        ];
        assert_eq!(prompt_text(&blocks), "hello\nworld");
    }

    #[test]
    fn prompt_text_ignores_non_text_blocks() {
        let blocks = vec![acp::ContentBlock::Image(acp::ImageContent::new(
            "aGVsbG8=".to_string(),
            "image/png".to_string(),
        ))];
        assert_eq!(prompt_text(&blocks), "");
    }
}
pub mod install;
