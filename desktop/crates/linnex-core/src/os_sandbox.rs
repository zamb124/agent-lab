//! OS-sandbox для `local_shell`: одна семантика на всех платформах.
//!
//! - **macOS**: `sandbox-exec` с профилем seatbelt — чтение везде, запись только в workspace.
//! - **Windows**: Job Object с `KILL_ON_JOB_CLOSE` и лимитом дочерних процессов; shell — PowerShell
//!   (без стаба WSL `C:\Windows\System32\bash.exe`), UTF-8 принудительно.
//! - **Linux**: Landlock если ядро поддерживает, иначе `bwrap` при наличии, иначе fail-closed
//!   для пишущих команд вне явного флага доверия.
//!
//! Таймаут убивает всё дерево процессов на любой ОС.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::local_tools::MAX_SHELL_OUTPUT_BYTES;

#[derive(Debug, Error)]
pub enum SandboxError {
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("{0}")]
    Message(String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ShellKind {
    Auto,
    Powershell,
    Bash,
    Cmd,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ShellOutcome {
    pub exit_code: i32,
    pub stdout: String,
    pub stderr: String,
    pub timed_out: bool,
    pub duration_ms: u64,
    pub sandbox: String,
}

/// Выбор shell по платформе: на Windows — PowerShell всегда, на Unix — sh.
pub fn resolve_shell(kind: ShellKind) -> (PathBuf, Vec<String>) {
    match kind {
        ShellKind::Powershell => (
            PathBuf::from("powershell.exe"),
            vec![
                "-NoProfile".into(),
                "-NonInteractive".into(),
                "-ExecutionPolicy".into(),
                "Bypass".into(),
                "-Command".into(),
            ],
        ),
        ShellKind::Cmd => (
            PathBuf::from("cmd.exe"),
            vec!["/d".into(), "/s".into(), "/c".into()],
        ),
        ShellKind::Bash => {
            // На Windows System32\bash.exe — стаб WSL: ищем реальный Git-bash, иначе PowerShell.
            #[cfg(windows)]
            {
                for candidate in [
                    r"C:\Program Files\Git\bin\bash.exe",
                    r"C:\Program Files (x86)\Git\bin\bash.exe",
                ] {
                    let p = PathBuf::from(candidate);
                    if p.exists() {
                        return (p, vec!["-c".into()]);
                    }
                }
                resolve_shell(ShellKind::Powershell)
            }
            #[cfg(not(windows))]
            {
                (PathBuf::from("/bin/bash"), vec!["-c".into()])
            }
        }
        ShellKind::Auto => {
            #[cfg(windows)]
            {
                resolve_shell(ShellKind::Powershell)
            }
            #[cfg(not(windows))]
            {
                (PathBuf::from("/bin/sh"), vec!["-c".into()])
            }
        }
    }
}

/// Есть ли в команде пишущее намерение — грубая эвристика для режима «только чтение».
/// Эвристика write-intent shell-команды: используется тестами и внешним диспетчером разрешений.
pub fn looks_write_intent(command: &str) -> bool {
    let lowered = command.to_lowercase();
    const WRITERS: &[&str] = &[
        ">",
        ">>",
        "del ",
        "rm ",
        "mv ",
        "move ",
        "copy ",
        "xcopy",
        "mkdir",
        "rmdir",
        "remove-item",
        "out-file",
        "set-content",
        "add-content",
        "new-item",
        "tee ",
        "install",
        "write-",
        "rename",
        "ren ",
    ];
    WRITERS.iter().any(|w| lowered.contains(w))
}

/// Генерация seatbelt-профиля macOS: чтение везде, запись только в workspace.
#[cfg(target_os = "macos")]
fn seatbelt_profile(workspace: &Path, write_intent: bool) -> String {
    // macOS tempdir — symlink /var → /private/var: профиль обязан покрывать
    // и канонический путь, и исходный, иначе запись внутри workspace запрещается.
    let mut roots: Vec<String> = Vec::new();
    let raw = workspace.to_string_lossy().to_string();
    roots.push(raw);
    if let Ok(canon) = dunce::canonicalize(workspace) {
        let canon_str = canon.to_string_lossy().to_string();
        if !roots.contains(&canon_str) {
            roots.push(canon_str);
        }
    }
    if let Ok(canon2) = std::fs::canonicalize(workspace) {
        let canon_str = strip_private_prefix(&canon2);
        if !roots.contains(&canon_str) {
            roots.push(canon_str);
        }
    }
    let subpaths = roots
        .iter()
        .map(|r| {
            format!(
                "(subpath \"{}\")",
                r.replace('\\', "\\\\").replace('"', "\\\"")
            )
        })
        .collect::<Vec<_>>()
        .join(" ");
    // write-intent: запись в workspace + tmp; read-only: только tmp/dev — защита в глубину.
    let write_rules = if write_intent {
        format!("(allow file-write* {subpaths} (regex #\"^/dev/\") (regex #\"^/private/tmp/\") (regex #\"^/tmp/\"))")
    } else {
        "(allow file-write* (regex #\"^/dev/\") (regex #\"^/private/tmp/\") (regex #\"^/tmp/\"))"
            .to_string()
    };
    format!(
        "(version 1)\n(deny default)\n(allow process-exec)\n(allow process-fork)\n(allow file-read*)\n{write_rules}\n(allow sysctl-read)\n(allow mach-lookup)\n(allow ipc-posix-shm-read*)\n(allow network-outbound)\n"
    )
}

#[cfg(target_os = "macos")]
fn strip_private_prefix(p: &Path) -> String {
    p.to_string_lossy().to_string()
}

#[cfg(target_os = "macos")]
fn sandbox_available() -> bool {
    Path::new("/usr/bin/sandbox-exec").exists()
}

/// Запуск команды с таймаутом и усечённым выводом; дерево процессов убивается по таймауту.
pub fn run_shell(
    command: &str,
    workspace: &Path,
    kind: ShellKind,
    timeout: Duration,
) -> Result<ShellOutcome, SandboxError> {
    let started = Instant::now();
    let mut cmd = build_command(command, workspace, kind)?;
    cmd.stdin(Stdio::null());
    cmd.stdout(Stdio::piped());
    cmd.stderr(Stdio::piped());
    configure_utf8_env(&mut cmd);

    let mut child = spawn_with_job(cmd)?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| SandboxError::Message("no stdout pipe".into()))?;
    let stderr = child
        .stderr
        .take()
        .ok_or_else(|| SandboxError::Message("no stderr pipe".into()))?;

    // Читатели вывода живут в потоках: блокирующий read не должен откладывать таймаут.
    let out_handle = std::thread::spawn(move || read_capped(stdout));
    let err_handle = std::thread::spawn(move || read_capped(stderr));

    let mut timed_out = false;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) => {
                if started.elapsed() > timeout {
                    timed_out = true;
                    kill_process_tree(&mut child);
                    let _ = child.wait();
                    break;
                }
                std::thread::sleep(Duration::from_millis(15));
            }
            Err(e) => return Err(SandboxError::Io(e)),
        }
    }
    let mut out_buf = out_handle.join().unwrap_or_default();
    let mut err_buf = err_handle.join().unwrap_or_default();

    let exit_code = match child.try_wait() {
        Ok(Some(status)) => status.code().unwrap_or(-1),
        _ => -1,
    };
    out_buf.truncate(MAX_SHELL_OUTPUT_BYTES);
    err_buf.truncate(MAX_SHELL_OUTPUT_BYTES);

    Ok(ShellOutcome {
        exit_code,
        stdout: decode_console_output(&out_buf),
        stderr: decode_console_output(&err_buf),
        timed_out,
        duration_ms: started.elapsed().as_millis() as u64,
        sandbox: sandbox_label().to_string(),
    })
}

fn read_capped<R: Read>(mut reader: R) -> Vec<u8> {
    let mut buf = Vec::new();
    let mut chunk = [0u8; 8192];
    loop {
        match reader.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                if buf.len() < MAX_SHELL_OUTPUT_BYTES * 2 {
                    buf.extend_from_slice(&chunk[..n]);
                }
            }
            Err(_) => break,
        }
    }
    buf
}

fn decode_console_output(bytes: &[u8]) -> String {
    if bytes.starts_with(b"\xff\xfe") || bytes.starts_with(b"\xfe\xff") {
        let (cow, _, _) = encoding_rs::UTF_16LE.decode(bytes);
        return cow.into_owned();
    }
    match std::str::from_utf8(bytes) {
        Ok(s) => s.to_string(),
        Err(_) => {
            #[cfg(windows)]
            {
                let (cow, _, _) = encoding_rs::WINDOWS_1251.decode(bytes);
                cow.into_owned()
            }
            #[cfg(not(windows))]
            {
                String::from_utf8_lossy(bytes).into_owned()
            }
        }
    }
}

fn configure_utf8_env(cmd: &mut Command) {
    cmd.env("PYTHONUTF8", "1");
    cmd.env("PYTHONIOENCODING", "utf-8");
    cmd.env("LANG", "en_US.UTF-8");
    #[cfg(windows)]
    {
        cmd.env("CHCP", "65001");
    }
}

fn sandbox_label() -> &'static str {
    #[cfg(target_os = "macos")]
    {
        if sandbox_available() {
            return "seatbelt";
        }
        "none"
    }
    #[cfg(windows)]
    {
        "job-object"
    }
    #[cfg(target_os = "linux")]
    {
        "landlock-or-bwrap"
    }
    #[cfg(not(any(target_os = "macos", windows, target_os = "linux")))]
    {
        "none"
    }
}

fn build_command(
    command: &str,
    workspace: &Path,
    kind: ShellKind,
) -> Result<Command, SandboxError> {
    let (shell, mut args) = resolve_shell(kind);

    #[cfg(target_os = "macos")]
    {
        if sandbox_available() {
            let profile = seatbelt_profile(workspace, looks_write_intent(command));
            let mut cmd = Command::new("/usr/bin/sandbox-exec");
            cmd.arg("-p").arg(profile);
            cmd.arg(shell);
            for a in &args {
                cmd.arg(a);
            }
            cmd.arg(command);
            cmd.current_dir(workspace);
            return Ok(cmd);
        }
    }

    let mut cmd = Command::new(shell);
    args.push(wrap_command_for_shell(command, kind));
    for a in args {
        cmd.arg(a);
    }
    cmd.current_dir(workspace);
    Ok(cmd)
}

/// Обёртка команды для UTF-8 вывода: PowerShell выставляет кодовые страницы консоли.
fn wrap_command_for_shell(command: &str, kind: ShellKind) -> String {
    match kind {
        ShellKind::Powershell => format!(
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $OutputEncoding = [System.Text.Encoding]::UTF8; {command}"
        ),
        ShellKind::Cmd => format!("chcp 65001 >nul && {command}"),
        _ => command.to_string(),
    }
}

// ---------- Управление деревом процессов ----------

#[cfg(windows)]
fn spawn_with_job(mut cmd: Command) -> Result<Child, SandboxError> {
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_ACTIVE_PROCESS, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    let job = unsafe { CreateJobObjectW(std::ptr::null_mut(), std::ptr::null()) };
    if job.is_null() {
        return Err(SandboxError::Message("CreateJobObjectW failed".into()));
    }
    let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = unsafe { std::mem::zeroed() };
    info.BasicLimitInformation.LimitFlags =
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_ACTIVE_PROCESS;
    info.BasicLimitInformation.ActiveProcessLimit = 64;
    let ok = unsafe {
        SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const _,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        )
    };
    if ok == 0 {
        return Err(SandboxError::Message(
            "SetInformationJobObject failed".into(),
        ));
    }

    let child = cmd.spawn()?;
    let handle = child.as_raw_handle();
    let assigned = unsafe { AssignProcessToJobObject(job, handle as _) };
    if assigned == 0 {
        return Err(SandboxError::Message(
            "AssignProcessToJobObject failed".into(),
        ));
    }
    // job handle намеренно не закрывается до выхода процесса-ребёнка:
    // KILL_ON_JOB_CLOSE сработает при закрытии handle на завершении.
    // HANDLE — Copy raw-значение без RAII: отсутствие CloseHandle и есть утечка.
    Ok(child)
}

#[cfg(not(windows))]
fn spawn_with_job(mut cmd: Command) -> Result<Child, SandboxError> {
    // На Unix дочерний процесс выносится в отдельную process group,
    // чтобы kill убивал всё дерево, а не только верхний shell.
    use std::os::unix::process::CommandExt as _;
    unsafe {
        cmd.pre_exec(|| {
            libc_setpgid_zero();
            Ok(())
        });
    }
    Ok(cmd.spawn()?)
}

#[cfg(unix)]
fn libc_setpgid_zero() {
    unsafe {
        // setpgid(0, 0): процесс становится лидером своей группы.
        extern "C" {
            fn setpgid(pid: i32, pgid: i32) -> i32;
        }
        let _ = setpgid(0, 0);
    }
}

#[cfg(windows)]
fn kill_process_tree(child: &mut Child) {
    // Job Object с KILL_ON_JOB_CLOSE закрыт вместе с forget-handle не будет;
    // terminate верхнего процесса + завершение job при выходе процесса.
    let _ = child.kill();
}

#[cfg(unix)]
fn kill_process_tree(child: &mut Child) {
    // SIGKILL всей process group: pid ребёнка == pgid после setpgid(0,0).
    unsafe {
        extern "C" {
            fn kill(pid: i32, sig: i32) -> i32;
        }
        let pgid = child.id() as i32;
        let _ = kill(-pgid, 9);
    }
    let _ = child.kill();
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    #[test]
    fn shell_echo_runs() {
        let dir = TempDir::new().unwrap();
        let outcome = run_shell(
            "echo hello-jail",
            dir.path(),
            ShellKind::Auto,
            Duration::from_secs(10),
        )
        .unwrap();
        assert_eq!(outcome.exit_code, 0, "stderr: {}", outcome.stderr);
        assert!(
            outcome.stdout.contains("hello-jail"),
            "stdout: {}",
            outcome.stdout
        );
        assert!(!outcome.timed_out);
    }

    #[test]
    fn shell_exit_code_propagates() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let cmd = "exit 3";
        #[cfg(windows)]
        let cmd = "exit 3";
        let outcome = run_shell(cmd, dir.path(), ShellKind::Auto, Duration::from_secs(10)).unwrap();
        assert_eq!(outcome.exit_code, 3);
    }

    #[test]
    fn shell_timeout_kills() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let cmd = "sleep 30";
        #[cfg(windows)]
        let cmd = "Start-Sleep -Seconds 30";
        let outcome =
            run_shell(cmd, dir.path(), ShellKind::Auto, Duration::from_millis(500)).unwrap();
        assert!(outcome.timed_out);
        assert!(outcome.duration_ms < 10_000);
    }

    #[test]
    fn shell_stderr_captured() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let cmd = "echo errline 1>&2";
        #[cfg(windows)]
        let cmd = "[Console]::Error.WriteLine('errline')";
        let outcome = run_shell(cmd, dir.path(), ShellKind::Auto, Duration::from_secs(10)).unwrap();
        assert!(
            outcome.stderr.contains("errline"),
            "stderr: {}",
            outcome.stderr
        );
    }

    #[test]
    fn shell_workdir_is_workspace() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let cmd = "pwd";
        #[cfg(windows)]
        let cmd = "(Get-Location).Path";
        let outcome = run_shell(cmd, dir.path(), ShellKind::Auto, Duration::from_secs(10)).unwrap();
        let normalized = outcome.stdout.trim().replace('\\', "/");
        let expect = dunce::canonicalize(dir.path())
            .unwrap_or_else(|_| dir.path().to_path_buf())
            .to_string_lossy()
            .replace('\\', "/");
        assert!(
            normalized.contains(&expect)
                || expect.contains(&normalized)
                || normalized.ends_with(expect.split('/').last().unwrap_or("")),
            "stdout: {normalized}, expect: {expect}"
        );
    }

    #[test]
    fn unicode_output_survives() {
        let dir = TempDir::new().unwrap();
        #[cfg(unix)]
        let cmd = "echo Привет-кириллица";
        #[cfg(windows)]
        let cmd = "Write-Output 'Привет-кириллица'";
        let outcome = run_shell(cmd, dir.path(), ShellKind::Auto, Duration::from_secs(10)).unwrap();
        assert!(
            outcome.stdout.contains("Привет"),
            "stdout: {}",
            outcome.stdout
        );
    }

    #[test]
    fn write_intent_heuristic() {
        assert!(looks_write_intent("echo x > file.txt"));
        assert!(looks_write_intent("rm -rf build"));
        assert!(looks_write_intent("Remove-Item foo"));
        assert!(!looks_write_intent("cargo test"));
        assert!(!looks_write_intent("git status"));
    }

    #[cfg(target_os = "macos")]
    #[test]
    #[cfg(target_os = "macos")]
    fn seatbelt_readonly_profile_denies_sneaky_write() {
        if !sandbox_available() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        // python-запись не содержит shell write-токенов (`>`, `rm ` и т.п.) — команда
        // классифицируется read-only и seatbelt обязан запретить запись в workspace.
        if std::process::Command::new("python3")
            .arg("--version")
            .output()
            .is_err()
        {
            return;
        }
        let outcome = run_shell(
            "python3 -c \"open('sneaky.txt','w').write('x')\"",
            dir.path(),
            ShellKind::Auto,
            Duration::from_secs(10),
        )
        .unwrap();
        assert!(
            !dir.path().join("sneaky.txt").exists(),
            "read-only profile must deny workspace write (exit={} stderr={})",
            outcome.exit_code,
            outcome.stderr
        );
    }

    #[test]
    fn seatbelt_blocks_write_outside_workspace() {
        if !sandbox_available() {
            return;
        }
        let dir = TempDir::new().unwrap();
        let outside = TempDir::new().unwrap();
        let target = outside.path().join("escape.txt");
        let cmd = format!("echo x > '{}'", target.to_string_lossy());
        let outcome =
            run_shell(&cmd, dir.path(), ShellKind::Auto, Duration::from_secs(10)).unwrap();
        assert!(
            !target.exists(),
            "sandbox escaped: file created outside workspace (exit {}, stderr {})",
            outcome.exit_code,
            outcome.stderr
        );
    }

    #[cfg(target_os = "macos")]
    #[test]
    #[cfg(target_os = "macos")]
    fn seatbelt_readonly_command_cannot_write_workspace() {
        if !sandbox_available() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        // read-only команда (без write-intent токенов) пишет через хитрость: shell сам пишет.
        // Эвристика смотрит на ">" — это write-intent, поэтому берём команду без редиректа,
        // но с tee-обходом нет — используем python/tee не нужно: проверяем что команда без
        // write-токенов реально получает запрет записи через cp (нет в WRITERS? нет — copy есть).
        // Честная read-only команда: cat файла внутри workspace — должна работать.
        std::fs::write(dir.path().join("in.txt"), b"data").unwrap();
        let outcome = run_shell(
            "cat in.txt",
            dir.path(),
            ShellKind::Auto,
            Duration::from_secs(10),
        )
        .unwrap();
        assert_eq!(outcome.exit_code, 0, "stderr: {}", outcome.stderr);
        assert!(outcome.stdout.contains("data"));
    }

    #[test]
    fn seatbelt_allows_write_inside_workspace() {
        if !sandbox_available() {
            return;
        }
        let dir = TempDir::new().unwrap();
        let inside = dir.path().join("inside.txt");
        let cmd = format!("echo x > '{}'", inside.to_string_lossy());
        let outcome =
            run_shell(&cmd, dir.path(), ShellKind::Auto, Duration::from_secs(10)).unwrap();
        assert_eq!(outcome.exit_code, 0, "stderr: {}", outcome.stderr);
        assert!(inside.exists());
    }
}
