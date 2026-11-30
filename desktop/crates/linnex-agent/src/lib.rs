//! Linnex Agent для IDE: протокол ACP поверх stdio.
//!
//! Вход, клиент платформы, волна `local_*`, подтверждения, песочница и настройки живут
//! в linnex-core; мозг агента — на платформе. Здесь только перевод ACP в вызовы ядра.

pub mod agent;
pub mod client_tools;
pub mod forwarder;
pub mod ide_exec;
pub mod install;
pub mod model_option;
pub mod notifier;
pub mod slash_commands;

use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::path::PathBuf;
use std::rc::Rc;

use agent_client_protocol as acp;
use linnex_core::contract::LLMSelection;
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{CancelFlag, PlatformConnection};
use linnex_core::WorkspaceJail;

use crate::model_option::ModelChoice;

/// Состояние ACP-сессии.
pub struct SessionState {
    /// Корень проекта в том виде, в каком его прислала IDE: ключ привязок `session_registry`.
    pub cwd: PathBuf,
    pub jail: WorkspaceJail,
    pub flow_id: Option<String>,
    /// Разговор платформы: context и task продолжают его сквозь IDE, браузер и окно.
    pub context_id: Option<String>,
    pub task_id: Option<String>,
    /// Режим подтверждений. set_mode, config option, `/mode` и «разрешить всегда» пишут одну
    /// ячейку, поэтому смена режима посреди хода действует со следующего вызова.
    pub permission_mode: Rc<Cell<PermissionMode>>,
    /// Модели компании для опции `model`; пусто, пока устройство не вошло на платформу.
    pub model_choices: Vec<ModelChoice>,
    /// Модель ходов сессии; `None` — модель компании по умолчанию.
    pub llm_selection: Option<LLMSelection>,
    /// Отмена текущего хода. Каждый ход получает свой флаг: отмена перебитого хода
    /// не задевает перебивающий.
    pub cancel: CancelFlag,
    /// Номер идущего хода; `None` — хода нет, и запоздалая отмена отбрасывается.
    pub active_turn: Rc<Cell<Option<u64>>>,
    pub turns_started: u64,
}

impl SessionState {
    pub fn new(
        cwd: PathBuf,
        jail: WorkspaceJail,
        model_choices: Vec<ModelChoice>,
        llm_selection: Option<LLMSelection>,
    ) -> Self {
        Self {
            cwd,
            jail,
            flow_id: None,
            context_id: None,
            task_id: None,
            permission_mode: Rc::new(Cell::new(PermissionMode::Ask)),
            model_choices,
            llm_selection,
            cancel: CancelFlag::default(),
            active_turn: Rc::new(Cell::new(None)),
            turns_started: 0,
        }
    }
}

/// Возможности IDE из initialize: с fs и terminal чтение, запись и shell исполняет сама IDE.
#[derive(Debug, Clone, Copy, Default)]
pub struct ClientCaps {
    pub fs_read: bool,
    pub fs_write: bool,
    pub terminal: bool,
}

pub struct AgentState {
    pub sessions: HashMap<String, SessionState>,
    /// Платформа и ключ устройства: вход из `auth_store` или `LINNEX_HOST` + `LINNEX_API_KEY`.
    pub connection: Option<PlatformConnection>,
    /// Агент компании для сессий без явного выбора (`/agent`).
    pub default_flow_id: Option<String>,
    pub client_caps: ClientCaps,
}

pub type SharedState = Rc<RefCell<AgentState>>;

pub fn new_shared_state() -> SharedState {
    Rc::new(RefCell::new(AgentState {
        sessions: HashMap::new(),
        connection: None,
        default_flow_id: None,
        client_caps: ClientCaps::default(),
    }))
}

/// Текст промпта: текстовые блоки через перевод строки, остальные блоки платформе не уходят.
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
