//! Гибридное исполнение локальных инструментов: когда IDE объявила fs/terminal
//! capabilities, операции выполняются нативно в редакторе (diff виньяетки,
//! видимость в open buffers), иначе — в workspace jail ядра. Поведение и
//! jail-валидация путей идентичны в обоих путях — различается только исполнитель.

use agent_client_protocol as acp;
use linnex_core::WorkspaceJail;

use agent_client_protocol::Client as _;
use crate::ClientCaps;

/// fs/terminal-операции, которые IDE умеет исполнять нативно. Остальное — jail ядра:
/// search/edit либо не имеют прямого маппинга v1, либо требуют jail-семантики.
fn ide_delegable(name: &str, caps: ClientCaps) -> bool {
    match name {
        "local_read" => caps.fs_read,
        "local_write" => caps.fs_write,
        "local_shell" => caps.terminal,
        _ => false,
    }
}

/// Исполнение одного вызова: нативно в IDE при capability, иначе в jail.
/// Контракт результата идентичен `dispatch::execute_one` — вызывающий код
/// не различает пути исполнения (ноль дублирования обработки).
pub async fn execute_one_hybrid(
    conn: Option<&acp::AgentSideConnection>,
    session_id: &acp::SessionId,
    caps: ClientCaps,
    jail: &WorkspaceJail,
    cancel: std::rc::Rc<std::cell::Cell<bool>>,
    name: &str,
    args: &serde_json::Value,
) -> Result<String, String> {
    let can_delegate = conn.is_some() && ide_delegable(name, caps);
    if !can_delegate {
        return linnex_core::dispatch::execute_one(jail, name, args);
    }
    let conn = conn.expect("checked above");

    // Shell — отдельная ветка: нет path-аргумента, исполнение через живой
    // terminal IDE с тем же shell-resolve, что использует jail (ноль дублирования).
    if name == "local_shell" {
        let command = args.get("command").and_then(|v| v.as_str()).unwrap_or("");
        if command.is_empty() {
            return Err("local_shell: missing command".to_string());
        }
        let timeout_secs = args
            .get("timeout_seconds")
            .and_then(|v| v.as_u64())
            .unwrap_or(60)
            .clamp(1, 600);
        return execute_shell_via_terminal(conn, session_id, jail, cancel, command, timeout_secs).await;
    }

    // Путь валидируется ядром ДО делегирования: escape-семантика jail одинакова
    // независимо от того, кто исполняет — IDE или ядро.
    let raw_path = args.get("path").and_then(|v| v.as_str()).unwrap_or("");
    let resolved = match jail.resolve(raw_path, false) {
        Ok(p) => p,
        Err(err) => return Err(format!("{err}")),
    };
    if jail.is_sensitive(&resolved) {
        return Err(format!("access to sensitive path denied: {raw_path}"));
    }

    match name {
        "local_write" => {
            let content = args
                .get("content")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let request = acp::WriteTextFileRequest::new(session_id.clone(), resolved.clone(), content.clone());
            match conn.write_text_file(request).await {
                Ok(_) => Ok(format!(
                    "written {} bytes to {} (via IDE)",
                    content.len(),
                    resolved.display()
                )),
                Err(err) => Err(format!("IDE write_text_file failed: {err}")),
            }
        }
        "local_read" => {
            let request = acp::ReadTextFileRequest::new(session_id.clone(), resolved.clone());
            match conn.read_text_file(request).await {
                Ok(response) => Ok(response.content),
                Err(err) => Err(format!("IDE read_text_file failed: {err}")),
            }
        }
        _ => linnex_core::dispatch::execute_one(jail, name, args),
    }
}

/// Исполнение shell-команды живым терминалом IDE: create → wait_exit(с timeout+kill) →
/// output → release. Пользователь видит выполнение в нативной терминальной панели
/// редактора — ключевое отличие от слепого jail. Shell-resolve общий с jail ядром.
async fn execute_shell_via_terminal(
    conn: &acp::AgentSideConnection,
    session_id: &acp::SessionId,
    jail: &WorkspaceJail,
    cancel: std::rc::Rc<std::cell::Cell<bool>>,
    command: &str,
    timeout_secs: u64,
) -> Result<String, String> {
    use linnex_core::os_sandbox::{resolve_shell, ShellKind};

    let (shell, prefix_args) = resolve_shell(ShellKind::Auto);
    let mut term_args: Vec<String> = prefix_args;
    term_args.push(command.to_string());

    let create = acp::CreateTerminalRequest::new(
        session_id.clone(),
        shell.to_string_lossy().to_string(),
    )
    .args(term_args)
    .cwd(jail.root().to_path_buf());
    let terminal = conn
        .create_terminal(create)
        .await
        .map_err(|e| format!("IDE create_terminal failed: {e}"))?;
    let terminal_id = terminal.terminal_id.clone();

    // Ожидание выхода с честным timeout: интерактивная команда (ждёт stdin)
    // не вешает волну вечно — kill и диагностика, корнер-кейс #9 матрицы.
    let wait_req = acp::WaitForTerminalExitRequest::new(session_id.clone(), terminal_id.clone());
    let wait = conn.wait_for_terminal_exit(wait_req);
    tokio::pin!(wait);
    // Тройной исход ожидания: выход процесса / отмена turn'а / timeout.
    // Отмена и timeout сходятся в kill — на машине пользователя не остаётся
    // осиротевших процессов никогда, это инвариант уровня лучших агентов.
    enum WaitOutcome {
        Exited,
        Failed(String),
        KilledByCancel,
        KilledByTimeout,
    }
    let outcome = tokio::select! {
        r = tokio::time::timeout(std::time::Duration::from_secs(timeout_secs), &mut wait) => {
            match r {
                Ok(Ok(_)) => WaitOutcome::Exited,
                Ok(Err(err)) => WaitOutcome::Failed(format!("IDE wait_for_terminal_exit failed: {err}")),
                Err(_) => WaitOutcome::KilledByTimeout,
            }
        }
        _ = crate::agent::watch_cancel(cancel) => WaitOutcome::KilledByCancel,
    };
    let outcome = match outcome {
        WaitOutcome::Failed(err) => {
            let _ = conn
                .release_terminal(acp::ReleaseTerminalRequest::new(session_id.clone(), terminal_id.clone()))
                .await;
            return Err(err);
        }
        other => other,
    };
    if matches!(outcome, WaitOutcome::KilledByCancel | WaitOutcome::KilledByTimeout) {
        let kill = acp::KillTerminalRequest::new(session_id.clone(), terminal_id.clone());
        if let Err(err) = conn.kill_terminal(kill).await {
            log::warn!("terminal kill failed: {err}");
        }
    }
    let timed_out = matches!(outcome, WaitOutcome::KilledByTimeout);
    let cancelled = matches!(outcome, WaitOutcome::KilledByCancel);

    let output_req = acp::TerminalOutputRequest::new(session_id.clone(), terminal_id.clone());
    let outcome = conn.terminal_output(output_req).await;
    let _ = conn
        .release_terminal(acp::ReleaseTerminalRequest::new(session_id.clone(), terminal_id))
        .await;
    let output = outcome.map_err(|e| format!("IDE terminal_output failed: {e}"))?;

    // Терминал по природе смешивает stdout/stderr — честно не разделяем.
    let mut text = output.output;
    if timed_out {
        text.push_str(&format!("\n[timeout {timeout_secs}s: процесс убит в терминале IDE]"));
    }
    if cancelled {
        text.push_str("\n[cancelled: выполнение прервано пользователем, процесс убит]");
    }
    let exit_code = output
        .exit_status
        .as_ref()
        .and_then(|s| s.exit_code)
        .map(|c| c.to_string())
        .unwrap_or_else(|| "unknown".into());
    if text.is_empty() {
        text = format!("[exit {exit_code}]");
    } else {
        text.push_str(&format!("\n[exit {exit_code}]"));
    }
    Ok(text)
}
