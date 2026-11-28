//! linnex-core — единое незыблемое Rust-ядро исполнения и интеграций с машиной пользователя.
//!
//! Потребители — тонкие поверхности без своей логики: компаньон (Tauri GUI),
//! linnex-agent (headless CLI, ACP для IDE), тесты. Исправление в ядре действует
//! сразу на все поверхности; parity-тесты в CI это гарантируют.
//!
//! Ядро НЕ содержит мозга агента: LLM ReAct-цикл, skills, durable-сессии и платформенные
//! тулы живут на сервере платформы — ядро ходит в него через platform_client.

pub mod auth_store;
pub mod terminal_login;
pub mod dispatch;
pub mod file_transfer;
pub mod local_tools;
pub mod os_sandbox;
pub mod permission;
pub mod platform_client;
pub mod session_registry;
pub mod workspace;
pub mod workspace_jail;

pub use dispatch::{
    execute_one, preview_diff, ApprovalRequestWire, LocalToolCallWire, LocalToolResultWire,
    CLIENT_TOOL_USER_REJECTED_CONTENT,
};
pub use permission::{
    await_approval_decision, settle_approval_decision, tool_requires_confirmation,
    ApprovalRegistry, PermissionMode,
};
pub use workspace::{workspace_info, WorkspaceInfo};
pub use workspace_jail::WorkspaceJail;
