//! Песочница `local_shell`: чтение везде, запись только в рабочую папку и временные каталоги.
//!
//! - macOS — `sandbox-exec` с профилем seatbelt; без `sandbox-exec` команда отклоняется.
//! - Linux — Landlock на потоке, который запускает процесс (ограничение наследует всё дерево);
//!   ядро без Landlock — команда отклоняется.
//! - Windows — Job Object: дерево процессов живёт в задании и убивается по таймауту;
//!   файловую систему Job Object не ограничивает, поэтому shell всегда идёт через подтверждение.
//!
//! `read_only` снимает и запись в рабочую папку.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use thiserror::Error;

use crate::local_tools::MAX_SHELL_OUTPUT_BYTES;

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

/// Shell платформы: PowerShell на Windows, `/bin/sh` на Unix.
pub fn shell_program() -> (PathBuf, Vec<String>) {
    #[cfg(windows)]
    {
        (
            PathBuf::from("powershell.exe"),
            vec![
                "-NoProfile".into(),
                "-NonInteractive".into(),
                "-ExecutionPolicy".into(),
                "Bypass".into(),
                "-Command".into(),
            ],
        )
    }
    #[cfg(not(windows))]
    {
        (PathBuf::from("/bin/sh"), vec!["-c".into()])
    }
}

/// Команда в форме для shell: PowerShell переводит консоль в UTF-8, чтобы кириллица дошла целой.
pub fn shell_command_text(command: &str) -> String {
    #[cfg(windows)]
    {
        format!(
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $OutputEncoding = [System.Text.Encoding]::UTF8; {command}"
        )
    }
    #[cfg(not(windows))]
    {
        command.to_string()
    }
}

pub fn run_shell(request: &ShellRequest<'_>) -> Result<ShellOutcome, SandboxError> {
    let started = Instant::now();
    let mut command = sandboxed_command(request)?;
    command
        .current_dir(request.cwd)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("LANG", "en_US.UTF-8");

    let mut spawned = spawn_isolated(command, request)?;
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
        if let Some(status) = spawned.child.try_wait()? {
            break status;
        }
        if started.elapsed() > request.timeout {
            timed_out = true;
            spawned.kill_tree()?;
            break spawned.child.wait()?;
        }
        std::thread::sleep(Duration::from_millis(15));
    };
    let stdout_bytes = join_reader(stdout_reader)?;
    let stderr_bytes = join_reader(stderr_reader)?;

    Ok(ShellOutcome {
        exit_code: status.code(),
        stdout: decode_console_output(&stdout_bytes),
        stderr: decode_console_output(&stderr_bytes),
        timed_out,
        sandbox: SANDBOX_LABEL,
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

// ---------- macOS: seatbelt ----------

#[cfg(target_os = "macos")]
const SANDBOX_LABEL: &str = "seatbelt";

#[cfg(target_os = "macos")]
const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

#[cfg(target_os = "macos")]
fn sandboxed_command(request: &ShellRequest<'_>) -> Result<Command, SandboxError> {
    if !Path::new(SANDBOX_EXEC).exists() {
        return Err(SandboxError::Unavailable(format!(
            "{SANDBOX_EXEC} not found"
        )));
    }
    let (shell, shell_args) = shell_program();
    let mut command = Command::new(SANDBOX_EXEC);
    command
        .arg("-p")
        .arg(seatbelt_profile(request.workspace_root, !request.read_only))
        .arg(shell)
        .args(shell_args)
        .arg(shell_command_text(request.command));
    Ok(command)
}

/// Профиль: чтение везде, запись — во временные каталоги и, если разрешено, в рабочую папку.
/// Временный каталог macOS — symlink `/var` → `/private/var`, поэтому в профиль идут оба пути.
#[cfg(target_os = "macos")]
fn seatbelt_profile(workspace: &Path, writable: bool) -> String {
    let mut roots = vec![workspace.to_string_lossy().to_string()];
    if let Ok(canonical) = std::fs::canonicalize(workspace) {
        let canonical = canonical.to_string_lossy().to_string();
        if !roots.contains(&canonical) {
            roots.push(canonical);
        }
    }
    let workspace_rules = if writable {
        roots
            .iter()
            .map(|root| {
                format!(
                    " (subpath \"{}\")",
                    root.replace('\\', "\\\\").replace('"', "\\\"")
                )
            })
            .collect::<String>()
    } else {
        String::new()
    };
    format!(
        "(version 1)\n(deny default)\n(allow process-exec)\n(allow process-fork)\n(allow file-read*)\n\
         (allow file-write*{workspace_rules} (regex #\"^/dev/\") (regex #\"^/private/tmp/\") (regex #\"^/tmp/\") (regex #\"^/private/var/folders/\"))\n\
         (allow sysctl-read)\n(allow mach-lookup)\n(allow ipc-posix-shm-read*)\n(allow network-outbound)\n"
    )
}

// ---------- Linux: Landlock ----------

#[cfg(target_os = "linux")]
const SANDBOX_LABEL: &str = "landlock";

#[cfg(target_os = "linux")]
fn sandboxed_command(request: &ShellRequest<'_>) -> Result<Command, SandboxError> {
    let (shell, shell_args) = shell_program();
    let mut command = Command::new(shell);
    command
        .args(shell_args)
        .arg(shell_command_text(request.command));
    Ok(command)
}

/// Ограничение текущего потока: процесс, запущенный с него, наследует его вместе с потомками.
#[cfg(target_os = "linux")]
fn restrict_current_thread(workspace: &Path, writable: bool) -> Result<(), SandboxError> {
    use landlock::{
        path_beneath_rules, Access, AccessFs, Ruleset, RulesetAttr, RulesetCreatedAttr,
        RulesetStatus, ABI,
    };
    let abi = ABI::V3;
    let mut writable_roots: Vec<&Path> = vec![Path::new("/tmp"), Path::new("/dev")];
    if writable {
        writable_roots.push(workspace);
    }
    let status = Ruleset::default()
        .handle_access(AccessFs::from_all(abi))
        .map_err(|err| SandboxError::Unavailable(format!("landlock: {err}")))?
        .create()
        .map_err(|err| SandboxError::Unavailable(format!("landlock: {err}")))?
        .add_rules(path_beneath_rules(
            [Path::new("/")],
            AccessFs::from_read(abi),
        ))
        .map_err(|err| SandboxError::Unavailable(format!("landlock: {err}")))?
        .add_rules(path_beneath_rules(writable_roots, AccessFs::from_all(abi)))
        .map_err(|err| SandboxError::Unavailable(format!("landlock: {err}")))?
        .restrict_self()
        .map_err(|err| SandboxError::Unavailable(format!("landlock: {err}")))?;
    if status.ruleset == RulesetStatus::NotEnforced {
        return Err(SandboxError::Unavailable(
            "Linux kernel does not support Landlock".into(),
        ));
    }
    Ok(())
}

// ---------- Windows: Job Object ----------

#[cfg(windows)]
const SANDBOX_LABEL: &str = "job-object";

#[cfg(windows)]
fn sandboxed_command(request: &ShellRequest<'_>) -> Result<Command, SandboxError> {
    let (shell, shell_args) = shell_program();
    let mut command = Command::new(shell);
    command
        .args(shell_args)
        .arg(shell_command_text(request.command));
    Ok(command)
}

// ---------- Дерево процессов ----------

struct SpawnedProcess {
    child: Child,
    #[cfg(windows)]
    job: JobHandle,
}

#[cfg(unix)]
fn spawn_isolated(
    mut command: Command,
    request: &ShellRequest<'_>,
) -> Result<SpawnedProcess, SandboxError> {
    use std::os::unix::process::CommandExt as _;
    // Своя группа процессов: таймаут убивает всё дерево, а не только верхний shell.
    command.process_group(0);
    #[cfg(target_os = "linux")]
    {
        let workspace = request.workspace_root.to_path_buf();
        let writable = !request.read_only;
        let child = std::thread::spawn(move || -> Result<Child, SandboxError> {
            restrict_current_thread(&workspace, writable)?;
            Ok(command.spawn()?)
        })
        .join()
        .map_err(|_| SandboxError::Message("sandbox spawn thread panicked".into()))??;
        Ok(SpawnedProcess { child })
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = request.read_only;
        Ok(SpawnedProcess {
            child: command.spawn()?,
        })
    }
}

#[cfg(unix)]
impl SpawnedProcess {
    #[allow(unsafe_code)]
    fn kill_tree(&mut self) -> Result<(), SandboxError> {
        extern "C" {
            fn kill(pid: i32, sig: i32) -> i32;
        }
        const SIGKILL: i32 = 9;
        let group = i32::try_from(self.child.id())
            .map_err(|_| SandboxError::Message("child pid out of range".into()))?;
        // SAFETY: kill(2) с отрицательным pid — сигнал группе, созданной process_group(0).
        let killed = unsafe { kill(-group, SIGKILL) };
        if killed != 0 {
            let err = std::io::Error::last_os_error();
            // Группа уже завершилась сама — убивать нечего.
            if err.raw_os_error() != Some(3) {
                return Err(err.into());
            }
        }
        Ok(())
    }
}

#[cfg(windows)]
struct JobHandle(windows_sys::Win32::Foundation::HANDLE);

#[cfg(windows)]
impl Drop for JobHandle {
    #[allow(unsafe_code)]
    fn drop(&mut self) {
        // SAFETY: handle задания создан CreateJobObjectW и закрывается ровно один раз;
        // KILL_ON_JOB_CLOSE завершает оставшиеся процессы дерева.
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.0);
        }
    }
}

#[cfg(windows)]
#[allow(unsafe_code)]
fn spawn_isolated(
    mut command: Command,
    request: &ShellRequest<'_>,
) -> Result<SpawnedProcess, SandboxError> {
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_ACTIVE_PROCESS, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    let _ = request.read_only;
    // SAFETY: вызовы WinAPI с корректными указателями; handle задания владеет JobHandle.
    let job = JobHandle(unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) });
    if job.0.is_null() {
        return Err(SandboxError::Io(std::io::Error::last_os_error()));
    }
    let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = unsafe { std::mem::zeroed() };
    info.BasicLimitInformation.LimitFlags =
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_ACTIVE_PROCESS;
    info.BasicLimitInformation.ActiveProcessLimit = 64;
    let configured = unsafe {
        SetInformationJobObject(
            job.0,
            JobObjectExtendedLimitInformation,
            std::ptr::addr_of!(info).cast(),
            u32::try_from(std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>())
                .map_err(|_| SandboxError::Message("job info size".into()))?,
        )
    };
    if configured == 0 {
        return Err(SandboxError::Io(std::io::Error::last_os_error()));
    }
    let mut child = command.spawn()?;
    let assigned = unsafe { AssignProcessToJobObject(job.0, child.as_raw_handle() as _) };
    if assigned == 0 {
        let err = std::io::Error::last_os_error();
        child.kill()?;
        return Err(SandboxError::Io(err));
    }
    Ok(SpawnedProcess { child, job })
}

#[cfg(windows)]
impl SpawnedProcess {
    #[allow(unsafe_code)]
    fn kill_tree(&mut self) -> Result<(), SandboxError> {
        use windows_sys::Win32::System::JobObjects::TerminateJobObject;
        // SAFETY: handle задания жив, пока жив SpawnedProcess.
        let terminated = unsafe { TerminateJobObject(self.job.0, 1) };
        if terminated == 0 {
            return Err(SandboxError::Io(std::io::Error::last_os_error()));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    fn run(command: &str, dir: &Path, read_only: bool, timeout: Duration) -> ShellOutcome {
        run_shell(&ShellRequest {
            command,
            cwd: dir,
            workspace_root: dir,
            read_only,
            timeout,
        })
        .unwrap()
    }

    #[test]
    fn shell_echo_runs() {
        let dir = TempDir::new().unwrap();
        let outcome = run(
            "echo hello-jail",
            dir.path(),
            false,
            Duration::from_secs(10),
        );
        assert_eq!(outcome.exit_code, Some(0), "stderr: {}", outcome.stderr);
        assert!(outcome.stdout.contains("hello-jail"));
        assert!(!outcome.timed_out);
        assert_eq!(outcome.sandbox, SANDBOX_LABEL);
    }

    #[test]
    fn shell_exit_code_propagates() {
        let dir = TempDir::new().unwrap();
        let outcome = run("exit 3", dir.path(), false, Duration::from_secs(10));
        assert_eq!(outcome.exit_code, Some(3));
    }

    #[test]
    fn shell_timeout_kills_tree() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let command = "sleep 30";
        #[cfg(windows)]
        let command = "Start-Sleep -Seconds 30";
        let started = Instant::now();
        let outcome = run(command, dir.path(), false, Duration::from_millis(500));
        assert!(outcome.timed_out);
        assert!(started.elapsed() < Duration::from_secs(10));
        assert!(format_shell_output(&outcome, Duration::from_millis(500)).contains("[timeout"));
    }

    #[test]
    fn shell_stderr_captured() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let command = "echo errline 1>&2";
        #[cfg(windows)]
        let command = "[Console]::Error.WriteLine('errline')";
        let outcome = run(command, dir.path(), false, Duration::from_secs(10));
        assert!(
            outcome.stderr.contains("errline"),
            "stderr: {}",
            outcome.stderr
        );
    }

    #[test]
    fn unicode_output_survives() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let command = "echo Привет-кириллица";
        #[cfg(windows)]
        let command = "Write-Output 'Привет-кириллица'";
        let outcome = run(command, dir.path(), false, Duration::from_secs(10));
        assert!(
            outcome.stdout.contains("Привет"),
            "stdout: {}",
            outcome.stdout
        );
    }

    #[cfg(not(windows))]
    #[test]
    fn write_inside_workspace_allowed() {
        let dir = TempDir::new().unwrap();
        let outcome = run(
            "echo x > inside.txt",
            dir.path(),
            false,
            Duration::from_secs(10),
        );
        assert_eq!(outcome.exit_code, Some(0), "stderr: {}", outcome.stderr);
        assert!(dir.path().join("inside.txt").exists());
    }

    #[cfg(not(windows))]
    #[test]
    fn write_outside_workspace_denied() {
        let dir = TempDir::new().unwrap();
        let outside = TempDir::new_in(crate::paths::home_dir().unwrap()).unwrap();
        let target = outside.path().join("escape.txt");
        let command = format!("echo x > '{}'", target.to_string_lossy());
        let outcome = run(&command, dir.path(), false, Duration::from_secs(10));
        assert!(
            !target.exists(),
            "sandbox escaped (exit {:?}, stderr {})",
            outcome.exit_code,
            outcome.stderr
        );
    }

    #[cfg(not(windows))]
    #[test]
    fn read_only_denies_workspace_write() {
        let dir = TempDir::new_in(crate::paths::home_dir().unwrap()).unwrap();
        let outcome = run(
            "echo x > blocked.txt",
            dir.path(),
            true,
            Duration::from_secs(10),
        );
        assert!(
            !dir.path().join("blocked.txt").exists(),
            "read-only must deny workspace write (exit {:?})",
            outcome.exit_code
        );
    }

    #[test]
    fn output_format_names_exit_code() {
        let outcome = ShellOutcome {
            exit_code: Some(0),
            stdout: String::new(),
            stderr: String::new(),
            timed_out: false,
            sandbox: SANDBOX_LABEL,
        };
        assert_eq!(
            format_shell_output(&outcome, Duration::from_secs(1)),
            "[exit 0]"
        );
    }
}
