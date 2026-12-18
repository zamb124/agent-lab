//! Одна подписка на питание для всех команд процесса. ОС получает
//! подтверждение после выхода исполнителей или по ограниченному таймауту.
use super::{CancelFlag, SandboxError};
use std::collections::HashMap;
use std::sync::{Condvar, Mutex, MutexGuard, OnceLock};
use std::time::Duration;

#[cfg(target_os = "linux")]
mod linux;
#[cfg(target_os = "macos")]
mod macos;
#[cfg(windows)]
mod windows;

const DRAIN: Duration = Duration::from_millis(1200);
static GATE: OnceLock<Gate> = OnceLock::new();
static LISTENER: OnceLock<bool> = OnceLock::new();

#[derive(Default)]
struct State {
    sleeping: bool,
    #[cfg(test)]
    drained_before_ack: u64,
    #[cfg(test)]
    resumes: u64,
    next_id: u64,
    commands: HashMap<u64, CancelFlag>,
}

#[derive(Default)]
struct Gate {
    state: Mutex<State>,
    drained: Condvar,
}

pub(super) struct Active<'a> {
    id: u64,
    gate: &'a Gate,
}

impl Drop for Active<'_> {
    fn drop(&mut self) {
        let mut state = self.gate.lock();
        state.commands.remove(&self.id);
        if state.commands.is_empty() {
            self.gate.drained.notify_all();
        }
    }
}

impl Gate {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn enter(&self, cancel: CancelFlag) -> Result<Active<'_>, SandboxError> {
        let mut state = self.lock();
        if state.sleeping {
            cancel.interrupt();
            return Err(SandboxError::Message("system preparing for sleep".into()));
        }
        state.next_id += 1;
        let id = state.next_id;
        state.commands.insert(id, cancel);
        Ok(Active { gate: self, id })
    }

    fn suspend(&self) {
        let mut state = self.lock();
        #[cfg(test)]
        let had_commands = !state.commands.is_empty();
        state.sleeping = true;
        for cancel in state.commands.values() {
            cancel.interrupt();
        }
        let (state, _) = self
            .drained
            .wait_timeout_while(state, DRAIN, |s| !s.commands.is_empty())
            .unwrap_or_else(|e| e.into_inner());
        #[cfg(test)]
        let state = {
            let mut state = state;
            if had_commands && state.commands.is_empty() && state.sleeping {
                state.drained_before_ack += 1;
            }
            state
        };
        if !state.commands.is_empty() {
            tracing::warn!(
                active = state.commands.len(),
                "shell shutdown pending at sleep deadline"
            );
        }
    }

    fn resume(&self) {
        let mut state = self.lock();
        #[cfg(test)]
        if state.sleeping {
            state.resumes += 1;
        }
        state.sleeping = false;
    }
}

pub(super) fn register(cancel: CancelFlag) -> Result<Active<'static>, SandboxError> {
    let gate = gate();
    LISTENER.get_or_init(|| {
        #[cfg(target_os = "macos")]
        let started = macos::start();
        #[cfg(target_os = "linux")]
        let started = linux::start();
        #[cfg(windows)]
        let started = windows::start();
        if !started {
            tracing::warn!("no pre-sleep notification, checking shell observation gaps only");
        }
        started
    });
    gate.enter(cancel)
}

fn gate() -> &'static Gate {
    GATE.get_or_init(Gate::default)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cancellation::LeaseClock;
    use crate::os_sandbox::{run_shell, ShellRequest};
    use std::io::Write as _;
    use std::time::Instant;

    #[test]
    fn sleep_drains_shell_before_ack_and_blocks_new_launches() {
        // Событие относится ко всему процессу, поэтому не затрагиваем
        // выполняющиеся параллельно команды других тестов.
        const CHILD: &str = "LINNEX_TEST_POWER_CHILD";
        if std::env::var_os(CHILD).is_none() {
            let status = std::process::Command::new(std::env::current_exe().unwrap())
                .args(["--exact","os_sandbox::power::tests::sleep_drains_shell_before_ack_and_blocks_new_launches","--nocapture"])
                .env(CHILD,"1")
                .status().unwrap();
            assert!(status.success());
            return;
        }
        let cycles = std::env::var("LINNEX_TEST_PRE_SLEEP")
            .ok()
            .map(|n| n.parse::<u8>().unwrap());
        assert_ne!(cycles, Some(0));
        for cycle in 1..=cycles.unwrap_or(1) {
            check_cycle(cycles.is_some());
            // A clock gap alone can also cancel the shell. Require both power callbacks.
            let state = gate().lock();
            assert_eq!(state.drained_before_ack, u64::from(cycle));
            assert_eq!(state.resumes, u64::from(cycle));
            println!("POWER_CYCLE_VERIFIED={cycle}");
        }
    }

    fn check_cycle(external: bool) {
        let dir = tempfile::TempDir::new().unwrap();
        let root = dir.path();
        let flag = CancelFlag::default();
        assert!(flag.set_lease(Some(LeaseClock::start())));
        let execute = |command: &str, cancel: &CancelFlag| {
            run_shell(&ShellRequest {
                command,
                cwd: root,
                workspace_root: root,
                read_only: false,
                timeout: Duration::from_secs(30),
                cancel: Some(cancel),
            })
        };
        #[cfg(unix)]
        let command =
            "echo ready > ready; while [ ! -f wake ]; do sleep 0.05; done; echo unwanted > leaked";
        #[cfg(windows)]
        let command = "echo ready > ready; while (!(Test-Path wake)) { Start-Sleep -Milliseconds 50 }; echo unwanted > leaked";
        std::thread::scope(|scope| {
            let worker = scope.spawn(|| execute(command, &flag));
            let start = Instant::now();
            while !root.join("ready").exists() {
                assert!(!worker.is_finished() && start.elapsed() < Duration::from_secs(15));
                std::thread::sleep(Duration::from_millis(10));
            }
            println!("LISTENER_READY={:?}", LISTENER.get());
            #[cfg(windows)]
            assert_eq!(LISTENER.get(), Some(&true), "power registration failed");
            if external {
                assert_eq!(LISTENER.get(), Some(&true));
                println!("SUSPEND_READY");
                std::io::stdout().flush().unwrap();
                while !worker.is_finished() && start.elapsed() < Duration::from_secs(20) {
                    std::thread::sleep(Duration::from_millis(10));
                }
            } else {
                #[cfg(windows)]
                windows::simulate_power_event(true);
                #[cfg(not(windows))]
                gate().suspend();
                assert!(gate().lock().commands.is_empty());
                let next = CancelFlag::default();
                assert!(execute("echo unwanted > leaked", &next).is_err());
                assert!(next.is_cancelled());
            }
            assert!(worker.join().unwrap().is_err());
            assert!(flag.is_cancelled());
            assert!(!flag.set_lease(None));
            println!("SHELL_STOPPED");
            std::io::stdout().flush().unwrap();
            if external {
                while gate().lock().sleeping && start.elapsed() < Duration::from_secs(45) {
                    std::thread::sleep(Duration::from_millis(25));
                }
            } else {
                #[cfg(windows)]
                windows::simulate_power_event(false);
                #[cfg(not(windows))]
                gate().resume();
            }
        });
        std::fs::write(root.join("wake"), "").unwrap();
        let fresh = execute("echo fresh", &CancelFlag::default()).unwrap();
        assert_eq!(fresh.stdout.trim(), "fresh");
        std::thread::sleep(Duration::from_millis(200));
        assert!(!root.join("leaked").exists());
    }
}
