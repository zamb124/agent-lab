//! Песочница `local_shell`: чтение везде, запись только в рабочую папку и отдельный каталог команды.
//!
//! - macOS — `sandbox-exec` с профилем seatbelt; без `sandbox-exec` команда отклоняется.
//! - Linux — Landlock на потоке, который запускает процесс (ограничение наследует всё дерево);
//!   ядро без Landlock — команда отклоняется.
//! - Windows — Job Object: дерево процессов живёт в задании и убивается по таймауту;
//!   файловую систему Job Object не ограничивает, поэтому shell всегда идёт через подтверждение.
//!
//! На Windows режим запрета записи в проект недоступен.

use std::io::Read;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use thiserror::Error;

use crate::cancellation::{CancelFlag, LeaseClock};
use crate::local_tools::MAX_SHELL_OUTPUT_BYTES;

#[cfg(target_os = "linux")]
mod linux;
#[cfg(target_os = "macos")]
mod macos;
mod power;
#[cfg(target_os = "macos")]
pub use macos::run_session_helper;
#[cfg(windows)]
mod windows;
#[cfg(target_os = "linux")]
use linux as platform;
#[cfg(target_os = "macos")]
use macos as platform;
#[cfg(windows)]
use windows as platform;
#[cfg(test)]
mod tests;

struct SpawnedProcess {
    child: Child,
    guard: platform::Guard,
}

#[derive(Debug, Error)]
pub enum SandboxError {
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("sandbox unavailable: {0}")]
    Unavailable(String),
    #[error("{0}")]
    Message(String),
}

/// Запуск команды: каталог исполнения внутри рабочей папки, граница записи и таймаут.
pub struct ShellRequest<'a> {
    pub command: &'a str,
    pub cwd: &'a Path,
    pub workspace_root: &'a Path,
    pub read_only: bool,
    pub timeout: Duration,
    pub cancel: Option<&'a CancelFlag>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ShellOutcome {
    pub exit_code: Option<i32>,
    pub stdout: String,
    pub stderr: String,
    pub timed_out: bool,
    pub sandbox: &'static str,
}

/// Текст результата для агента: вывод, stderr, таймаут и код выхода — один формат для ядра и IDE.
pub fn format_shell_output(outcome: &ShellOutcome, timeout: Duration) -> String {
    let mut text = outcome.stdout.clone();
    if !outcome.stderr.is_empty() {
        if !text.is_empty() {
            text.push('\n');
        }
        text.push_str("[stderr]\n");
        text.push_str(&outcome.stderr);
    }
    if outcome.timed_out {
        text.push_str(&format!(
            "\n[timeout {}s: process tree killed]",
            timeout.as_secs()
        ));
    }
    let exit = match outcome.exit_code {
        Some(code) => format!("[exit {code}]"),
        None => "[exit: killed by signal]".to_string(),
    };
    if text.is_empty() {
        exit
    } else {
        format!("{text}\n{exit}")
    }
}

pub(crate) fn check_shell_mode(read_only: bool) -> Result<(), SandboxError> {
    if cfg!(windows) && read_only {
        return Err(SandboxError::Unavailable(
            "Windows shell cannot enforce read_only. Use local_read, local_glob or local_grep."
                .into(),
        ));
    }
    Ok(())
}

pub fn run_shell(request: &ShellRequest<'_>) -> Result<ShellOutcome, SandboxError> {
    check_shell_mode(request.read_only)?;
    let cancel = request.cancel.cloned().unwrap_or_default();
    let _active = power::register(cancel.clone())?;
    let mut last_check = LeaseClock::start();
    let mut cancelled = || cancel.shell_stopped(&mut last_check);
    let started = Instant::now();
    let scratch = tempfile::tempdir()?;
    let temporary = scratch.path().canonicalize()?;
    let mut writable = vec![temporary.clone()];
    if !request.read_only {
        writable.push(request.workspace_root.canonicalize()?);
    }
    let configure = |command: &mut Command| {
        // Только пути поиска программ и профиля. Ключи Linnex, переменные сборки,
        // прокси с паролями и сокеты агентов не передаются из процесса клиента.
        let paths = [
            "PATH",
            "HOME",
            "USERPROFILE",
            "SystemRoot",
            "WINDIR",
            "PATHEXT",
            "APPDATA",
            "LOCALAPPDATA",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "ProgramData",
            "ComSpec",
            "PSModulePath",
        ];
        command
            .env_clear()
            .envs(
                paths
                    .into_iter()
                    .filter_map(|name| std::env::var_os(name).map(|value| (name, value))),
            )
            .env("TMPDIR", &temporary)
            .env("TEMP", &temporary)
            .env("TMP", &temporary)
            .current_dir(request.cwd)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .env("LANG", "en_US.UTF-8");
    };

    if cancelled() {
        return Err(SandboxError::Message("shell cancelled".into()));
    }
    let mut spawned = platform::spawn_isolated(request.command, writable, configure)?;
    let stdout = spawned
        .child
        .stdout
        .take()
        .ok_or_else(|| SandboxError::Message("no stdout pipe".into()))?;
    let stderr = spawned
        .child
        .stderr
        .take()
        .ok_or_else(|| SandboxError::Message("no stderr pipe".into()))?;
    // Чтение вывода — в потоках: блокирующий read не должен откладывать таймаут.
    let stdout_reader = std::thread::spawn(move || read_capped(stdout));
    let stderr_reader = std::thread::spawn(move || read_capped(stderr));

    let mut timed_out = false;
    let status = loop {
        // Порождённый процесс может держать stdout после выхода оболочки.
        // Пока открыта хотя бы одна труба, сохраняем группу и её таймаут.
        if stdout_reader.is_finished() && stderr_reader.is_finished() {
            #[cfg(target_os = "macos")]
            spawned.guard.output_drained()?;
            if let Some(status) = spawned.child.try_wait()? {
                break status;
            }
        }
        let stopped = cancelled();
        if stopped || started.elapsed() > request.timeout {
            timed_out = !stopped;
            spawned.guard.kill()?;
            break spawned.child.wait()?;
        }
        std::thread::sleep(Duration::from_millis(15));
    };
    // Потомок мог отделиться от группы. Не зависаем в join при унаследованном дескрипторе.
    let drain_started = Instant::now();
    while !stdout_reader.is_finished() || !stderr_reader.is_finished() {
        if drain_started.elapsed() > Duration::from_secs(1) {
            return Err(SandboxError::Message(
                "shell output pipes remained open after termination".into(),
            ));
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    let stdout_bytes = join_reader(stdout_reader)?;
    let stderr_bytes = join_reader(stderr_reader)?;

    if cancelled() {
        return Err(SandboxError::Message("shell cancelled".into()));
    }
    Ok(ShellOutcome {
        exit_code: status.code(),
        stdout: decode_console_output(&stdout_bytes),
        stderr: decode_console_output(&stderr_bytes),
        timed_out,
        sandbox: platform::SANDBOX_LABEL,
    })
}

fn join_reader(
    handle: std::thread::JoinHandle<std::io::Result<Vec<u8>>>,
) -> Result<Vec<u8>, SandboxError> {
    let mut bytes = handle
        .join()
        .map_err(|_| SandboxError::Message("output reader thread panicked".into()))??;
    bytes.truncate(MAX_SHELL_OUTPUT_BYTES);
    Ok(bytes)
}

fn read_capped<R: Read>(mut reader: R) -> std::io::Result<Vec<u8>> {
    let mut buffer = Vec::new();
    let mut chunk = [0u8; 8192];
    loop {
        let read = reader.read(&mut chunk)?;
        if read == 0 {
            return Ok(buffer);
        }
        // Вывод сверх лимита дочитывается и отбрасывается: процесс не блокируется на полной трубе.
        if buffer.len() < MAX_SHELL_OUTPUT_BYTES {
            buffer.extend_from_slice(&chunk[..read]);
        }
    }
}

fn decode_console_output(bytes: &[u8]) -> String {
    if bytes.starts_with(b"\xff\xfe") {
        return encoding_rs::UTF_16LE.decode(bytes).0.into_owned();
    }
    match std::str::from_utf8(bytes) {
        Ok(text) => text.to_string(),
        Err(_) => {
            #[cfg(windows)]
            {
                encoding_rs::WINDOWS_1251.decode(bytes).0.into_owned()
            }
            #[cfg(not(windows))]
            {
                String::from_utf8_lossy(bytes).into_owned()
            }
        }
    }
}
