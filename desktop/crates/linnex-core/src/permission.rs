//! Режимы подтверждений и реестр ожидающих решений — единая семантика для всех
//! поверхностей (компаньон, linnex-agent/ACP). Сессионный in-memory по дизайну:
//! перезапуск процесса сбрасывает режим в Ask.

use std::collections::HashMap;
use std::sync::Mutex;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PermissionMode {
    Ask,
    AutoEdit,
    /// «Разрешить всегда»: пользователь снял все подтверждения до конца сессии
    /// приложения (in-memory, перезапуск сбрасывает) — режим виден в UI постоянно.
    AllowAll,
}

impl PermissionMode {
    pub fn parse(mode: &str) -> Result<Self, String> {
        match mode {
            "ask" => Ok(Self::Ask),
            "auto_edit" => Ok(Self::AutoEdit),
            "allow_all" => Ok(Self::AllowAll),
            other => Err(format!("unknown permission mode: {other}")),
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Ask => "ask",
            Self::AutoEdit => "auto_edit",
            Self::AllowAll => "allow_all",
        }
    }
}

/// Инструменты, исполняемые без подтверждения в режиме auto_edit.
const WRITE_TOOLS: &[&str] = &[
    "local_write",
    "local_edit",
    "local_move",
    "local_delete",
    "local_mkdir",
    "local_shell",
];

/// Инструменты, всегда требующие подтверждения (деструктивные/исполнение).
const ALWAYS_CONFIRM_TOOLS: &[&str] = &["local_shell", "local_delete"];

pub fn tool_requires_confirmation(name: &str, mode: PermissionMode) -> bool {
    if mode == PermissionMode::AllowAll {
        return false;
    }
    if ALWAYS_CONFIRM_TOOLS.contains(&name) {
        return true;
    }
    if mode == PermissionMode::Ask && WRITE_TOOLS.contains(&name) {
        return true;
    }
    false
}

/// Реестр ожидающих решений пользователя: tool_call_id → канал решения.
pub type ApprovalRegistry = Mutex<HashMap<String, tokio::sync::oneshot::Sender<bool>>>;

/// Ожидание решения по подтверждению: регистрирует oneshot, ждёт до `timeout`,
/// подчищает реестр в любом исходе. Таймаут и потеря отправителя — отказ (fail-closed).
pub async fn await_approval_decision(
    approvals: &ApprovalRegistry,
    tool_call_id: &str,
    timeout: std::time::Duration,
) -> Result<bool, String> {
    let (tx, rx) = tokio::sync::oneshot::channel::<bool>();
    {
        let mut guard = approvals.lock().map_err(|_| "approvals lock poisoned")?;
        guard.insert(tool_call_id.to_string(), tx);
    }
    let decision = match tokio::time::timeout(timeout, rx).await {
        Ok(Ok(value)) => value,
        _ => false,
    };
    {
        let mut guard = approvals.lock().map_err(|_| "approvals lock poisoned")?;
        guard.remove(tool_call_id);
    }
    Ok(decision)
}

/// Завершение ожидания решением пользователя. Возвращает false, если ожидание уже неактивно.
pub fn settle_approval_decision(
    approvals: &ApprovalRegistry,
    tool_call_id: &str,
    approved: bool,
) -> Result<bool, String> {
    let sender = {
        let mut guard = approvals.lock().map_err(|_| "approvals lock poisoned")?;
        guard.remove(tool_call_id)
    };
    match sender {
        Some(tx) => {
            let _ = tx.send(approved);
            Ok(true)
        }
        None => Ok(false),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn write_tools_matrix() {
        assert!(tool_requires_confirmation(
            "local_shell",
            PermissionMode::AutoEdit
        ));
        assert!(tool_requires_confirmation(
            "local_delete",
            PermissionMode::AutoEdit
        ));
        assert!(!tool_requires_confirmation(
            "local_write",
            PermissionMode::AutoEdit
        ));
        assert!(tool_requires_confirmation(
            "local_write",
            PermissionMode::Ask
        ));
        assert!(tool_requires_confirmation(
            "local_edit",
            PermissionMode::Ask
        ));
        assert!(!tool_requires_confirmation(
            "local_read",
            PermissionMode::Ask
        ));
        assert!(!tool_requires_confirmation(
            "local_grep",
            PermissionMode::Ask
        ));
    }

    #[test]
    fn allow_all_bypasses_every_confirmation() {
        // Сессионный «разрешить всегда»: ни один инструмент не требует подтверждения,
        // включая деструктивные ALWAYS_CONFIRM — это явное обещание режима пользователю.
        for name in [
            "local_shell",
            "local_delete",
            "local_write",
            "local_edit",
            "local_mkdir",
            "local_move",
            "local_upload_file",
            "local_download_file",
            "local_read",
        ] {
            assert!(
                !tool_requires_confirmation(name, PermissionMode::AllowAll),
                "{name} must not require confirmation in allow_all"
            );
        }
        assert!(!tool_requires_confirmation(
            "local_glob",
            PermissionMode::AutoEdit
        ));
        assert!(!tool_requires_confirmation(
            "local_list_dir",
            PermissionMode::Ask
        ));
    }

    #[test]
    fn mode_roundtrip() {
        for mode in [
            PermissionMode::Ask,
            PermissionMode::AutoEdit,
            PermissionMode::AllowAll,
        ] {
            assert_eq!(PermissionMode::parse(mode.as_str()).unwrap(), mode);
        }
        assert!(PermissionMode::parse("bogus").is_err());
    }

    #[tokio::test]
    async fn approval_decision_approve_roundtrip() {
        use std::sync::Arc;
        let approvals = Arc::new(ApprovalRegistry::new(HashMap::new()));
        let waiter = Arc::clone(&approvals);
        let wait = tokio::spawn(async move {
            await_approval_decision(&waiter, "tc-1", std::time::Duration::from_secs(5)).await
        });
        // даём регистрации произойти
        tokio::time::sleep(std::time::Duration::from_millis(20)).await;
        assert!(settle_approval_decision(&approvals, "tc-1", true).unwrap());
        let approved = wait.await.unwrap().unwrap();
        assert!(approved);
    }

    #[tokio::test]
    async fn approval_decision_reject_roundtrip() {
        let approvals = ApprovalRegistry::new(HashMap::new());
        let (tx, rx) = tokio::sync::oneshot::channel::<bool>();
        approvals.lock().unwrap().insert("tc-2".into(), tx);
        assert!(settle_approval_decision(&approvals, "tc-2", false).unwrap());
        assert_eq!(rx.await.unwrap(), false);
        // повторное settle — уже неактивно
        assert!(!settle_approval_decision(&approvals, "tc-2", true).unwrap());
    }

    #[tokio::test]
    async fn approval_timeout_fails_closed() {
        let approvals = ApprovalRegistry::new(HashMap::new());
        let approved = await_approval_decision(
            &approvals,
            "tc-timeout",
            std::time::Duration::from_millis(30),
        )
        .await
        .unwrap();
        assert!(!approved, "timeout must be treated as rejection");
        // реестр подчищен
        assert!(approvals.lock().unwrap().is_empty());
    }

    #[tokio::test]
    async fn approval_registry_cleaned_after_decision() {
        let approvals = ApprovalRegistry::new(HashMap::new());
        let (tx, _rx) = tokio::sync::oneshot::channel::<bool>();
        approvals.lock().unwrap().insert("tc-3".into(), tx);
        assert!(settle_approval_decision(&approvals, "tc-3", true).unwrap());
        assert!(approvals.lock().unwrap().is_empty());
    }
}
