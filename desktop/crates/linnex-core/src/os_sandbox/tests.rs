use super::*;
use tempfile::TempDir;

fn run(command: &str, dir: &Path, read_only: bool, timeout: Duration) -> ShellOutcome {
    run_shell(&ShellRequest {
        command,
        cwd: dir,
        workspace_root: dir,
        read_only,
        timeout,
        cancel: None,
    })
    .unwrap()
}

#[test]
fn running_shell_is_stopped_after_suspend() {
    let dir = TempDir::new().unwrap();
    let root = dir.path();
    let flag = CancelFlag::default();
    assert!(flag.set_lease(Some(LeaseClock::start())));
    // Дочерняя команда сама замечает скачок часов. Запись первой метки
    // измеряет гонку с планировщиком ОС, вторая проверяет остановку дерева.
    #[cfg(unix)]
    let script = r#"start=$(date +%s)
echo ready > ready
while [ "$(date +%s)" -lt "$((start + 6))" ] && [ ! -f finish ]; do sleep 0.05; done
echo first > first
sleep 1
echo late > late"#;
    #[cfg(windows)]
    let script = r#"$start = [DateTime]::UtcNow
echo ready > ready
while (([DateTime]::UtcNow - $start).TotalSeconds -lt 6 -and !(Test-Path finish)) { Start-Sleep -Milliseconds 50 }
echo first > first
Start-Sleep -Seconds 1
echo late > late"#;
    std::thread::scope(|scope| {
        let worker = scope.spawn(|| {
            run_shell(&ShellRequest {
                command: script,
                cwd: root,
                workspace_root: root,
                read_only: false,
                timeout: Duration::from_secs(30),
                cancel: Some(&flag),
            })
        });
        let started = Instant::now();
        while !root.join("ready").is_file() {
            assert!(!worker.is_finished() && started.elapsed() < Duration::from_secs(15));
            std::thread::sleep(Duration::from_millis(10));
        }
        flag.suspend_during_lease();
        let result = worker.join().unwrap();
        assert!(
            matches!(result, Err(SandboxError::Message(ref message)) if message == "shell cancelled"),
            "{result:?}"
        );
    });
    assert!(!flag.set_lease(None));
    std::fs::write(root.join("finish"), "").unwrap();
    std::thread::sleep(Duration::from_millis(1250));
    println!("FIRST_WRITE={}", root.join("first").is_file());
    assert!(
        !root.join("late").exists(),
        "process continued after cancellation"
    );
}

#[test]
fn owner_crash_stops_shell_and_grandchild() {
    const PROBE: &str = "LINNEX_TEST_SHELL_OWNER";
    if let Some(dir) = std::env::var_os(PROBE) {
        #[cfg(target_os = "macos")]
        let script = r#"echo ready > owner
/usr/bin/python3 - <<'PYTHON'
import os
child = os.posix_spawn('/bin/sh', ['sh', '-c', 'echo ready > nested; sleep 2; echo orphan > leak'], os.environ, setpgroup=0)
assert os.getpgid(child) != os.getpgrp() and os.getsid(child) == os.getsid(0)
session = os.posix_spawn('/bin/sh', ['sh', '-c', 'echo ready > session; sleep 2; echo orphan > session-leak'], os.environ, setsid=True)
assert os.getsid(session) == session
open('new-group', 'w').close()
os.waitpid(child, 0)
os.waitpid(session, 0)
PYTHON
echo orphan > parent-leak"#;
        #[cfg(target_os = "linux")]
        let script = "echo ready > owner; /bin/sh -c 'echo ready > nested; sleep 2; echo orphan > leak' & wait; echo orphan > parent-leak";
        #[cfg(windows)]
        let script = r#"echo ready > owner; powershell.exe -NoProfile -NonInteractive -Command "echo ready > nested; Start-Sleep -Seconds 2; echo orphan > leak"; echo orphan > parent-leak"#;
        let _outcome = run(script, Path::new(&dir), false, Duration::from_secs(30));
        panic!("probe owner survived");
    }
    let dir = TempDir::new().unwrap();
    // Параллельная команда в другом задании должна пережить аварию.
    let other = dir.path().to_owned();
    let sibling = std::thread::spawn(move || {
        #[cfg(unix)]
        let script =
            "echo ready > sibling; while [ ! -f finish ]; do sleep 0.1; done; echo survived";
        #[cfg(windows)]
        let script = "echo ready > sibling; while (!(Test-Path finish)) { Start-Sleep -Milliseconds 100 }; echo survived";
        run(script, &other, false, Duration::from_secs(30))
    });
    let mut owner = Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "os_sandbox::tests::owner_crash_stops_shell_and_grandchild",
            "--nocapture",
        ])
        .env(PROBE, dir.path())
        .spawn()
        .unwrap();
    let start = Instant::now();
    while !dir.path().join("nested").is_file()
        || !dir.path().join("sibling").is_file()
        || (cfg!(target_os = "macos")
            && (!dir.path().join("new-group").is_file() || !dir.path().join("session").is_file()))
    {
        assert!(owner.try_wait().unwrap().is_none(), "probe exited early");
        if start.elapsed() > Duration::from_secs(15) {
            owner.kill().unwrap();
            let _status = owner.wait().unwrap();
            panic!("grandchild did not start");
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    assert!(dir.path().join("owner").is_file());
    owner.kill().unwrap();
    let _status = owner.wait().unwrap();
    std::thread::sleep(Duration::from_millis(2500));
    std::fs::write(dir.path().join("finish"), "").unwrap();
    let control = sibling.join().unwrap();
    assert_eq!(control.exit_code, Some(0));
    assert_eq!(control.stdout.trim(), "survived");
    assert!(!dir.path().join("leak").exists(), "grandchild survived");
    assert!(!dir.path().join("parent-leak").exists(), "shell survived");
    assert!(
        !dir.path().join("session-leak").exists(),
        "new session survived"
    );
}

#[cfg(unix)]
#[test]
#[allow(unsafe_code)]
fn sandbox_rejects_group_and_session_changes() {
    const PROBE: &str = "LINNEX_GROUP_PROBE";
    if std::env::var_os(PROBE).is_some() {
        // SAFETY: оба вызова затрагивают только отдельный тестовый процесс.
        assert_eq!(unsafe { libc::setsid() }, -1);
        assert_eq!(
            std::io::Error::last_os_error().raw_os_error(),
            Some(libc::EPERM)
        );
        assert_eq!(unsafe { libc::setpgid(0, 0) }, -1);
        assert_eq!(
            std::io::Error::last_os_error().raw_os_error(),
            Some(libc::EPERM)
        );
        return;
    }
    let dir = TempDir::new().unwrap();
    let executable = std::env::current_exe().unwrap();
    std::os::unix::fs::symlink(executable, dir.path().join("probe")).unwrap();
    let script = format!(
        "{PROBE}=1 ./probe --exact os_sandbox::tests::sandbox_rejects_group_and_session_changes --nocapture"
    );
    let outcome = run(&script, dir.path(), false, Duration::from_secs(15));
    assert_eq!(outcome.exit_code, Some(0), "{outcome:?}");
    assert!(outcome.stdout.contains("1 passed"), "{outcome:?}");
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
    assert_eq!(outcome.sandbox, platform::SANDBOX_LABEL);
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

#[cfg(unix)]
#[test]
fn timeout_covers_pipes_held_by_background_child() {
    let dir = TempDir::new().unwrap();
    let started = Instant::now();
    let outcome = run(
        "sleep 5 & exit 0",
        dir.path(),
        false,
        Duration::from_millis(500),
    );
    assert!(outcome.timed_out);
    assert!(started.elapsed() < Duration::from_secs(4));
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

#[cfg(unix)]
#[test]
fn temporary_workspace_is_not_a_shared_write_exception() {
    let dir = TempDir::new().unwrap();
    let outcome = run(
        r#"echo blocked > blocked.txt; echo ok > "$TMPDIR/test" && cat "$TMPDIR/test" && echo "$TMPDIR""#,
        dir.path(),
        true,
        Duration::from_secs(10),
    );
    assert!(!dir.path().join("blocked.txt").exists());
    assert_eq!(outcome.exit_code, Some(0), "{}", outcome.stderr);
    let mut lines = outcome.stdout.lines();
    assert_eq!(lines.next(), Some("ok"));
    let scratch = Path::new(lines.next().unwrap());
    assert!(scratch.is_absolute() && !scratch.exists());
}

#[cfg(windows)]
#[test]
fn powershell_preserves_script_and_clears_transport_environment() {
    let dir = TempDir::new().unwrap();
    let outcome = run(
        "if ($env:LINNEX_SHELL_SCRIPT) { exit 42 }\nWrite-Output '\"Привет\" $x'\nexit 7",
        dir.path(),
        false,
        Duration::from_secs(15),
    );
    assert_eq!(outcome.exit_code, Some(7), "{outcome:?}");
    assert_eq!(outcome.stdout.trim(), "\"Привет\" $x");
}

#[cfg(windows)]
#[test]
fn unsupported_read_only_is_rejected() {
    assert!(check_shell_mode(true).is_err());
    assert!(check_shell_mode(false).is_ok());
}

#[test]
fn output_format_names_exit_code() {
    let outcome = ShellOutcome {
        exit_code: Some(0),
        stdout: String::new(),
        stderr: String::new(),
        timed_out: false,
        sandbox: platform::SANDBOX_LABEL,
    };
    assert_eq!(
        format_shell_output(&outcome, Duration::from_secs(1)),
        "[exit 0]"
    );
}
