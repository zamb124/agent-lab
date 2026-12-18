//! Отдельная группа на каждую команду и независимый наблюдатель за владельцем.
use super::{SandboxError, SpawnedProcess};
#[cfg(target_os = "macos")]
use std::path::Path;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};

#[cfg(target_os = "linux")]
pub(super) const SANDBOX_LABEL: &str = "landlock";

#[cfg(target_os = "macos")]
pub(super) const SANDBOX_LABEL: &str = "seatbelt";

#[cfg(target_os = "macos")]
const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

#[cfg(target_os = "macos")]
fn seatbelt_profile(writable: &[PathBuf]) -> String {
    let workspace_rules = writable
        .iter()
        .map(|path| {
            let root = path.to_string_lossy();
            format!(
                " (subpath \"{}\")",
                root.replace('\\', "\\\\").replace('"', "\\\"")
            )
        })
        .collect::<String>();
    format!(
        "(version 1)\n(deny default)\n(allow process-exec)\n(allow process-fork)\n\
         (deny syscall-unix (syscall-number SYS_setsid) (syscall-number SYS_setpgid))\n\
         (allow file-read*)\n\
         (allow file-write*{workspace_rules} (regex #\"^/dev/\"))\n\
         (allow sysctl-read)\n(allow mach-lookup)\n(allow ipc-posix-shm-read*)\n(allow network-outbound)\n"
    )
}

/// Независимый лидер группы. Только Desktop держит входную трубу открытой.
/// При аварийном завершении владельца ядро закрывает её даже без Drop.
/// Команда никогда не получает ни эту трубу, ни окружение наблюдателя.
pub(super) struct Guard(Child);

impl Guard {
    fn start(command: &mut Command) -> Result<Self, SandboxError> {
        use std::os::unix::process::CommandExt as _;
        // Статический сценарий, без подстановки пользовательских аргументов.
        // Нулевая группа в kill — собственная группа наблюдателя.
        let guard = Command::new("/bin/sh")
            .env_clear()
            .current_dir("/")
            .args(["-c", "trap '' HUP INT TERM; read -r unused; kill -KILL 0"])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .process_group(0)
            .spawn()?;
        let group = Self(guard);
        command.process_group(
            i32::try_from(group.0.id())
                .map_err(|_| SandboxError::Message("group pid out of range".into()))?,
        );
        Ok(group)
    }

    #[allow(unsafe_code)]
    pub(super) fn kill(&self) -> Result<(), SandboxError> {
        let group = i32::try_from(self.0.id())
            .map_err(|_| SandboxError::Message("group pid out of range".into()))?;
        // SAFETY: отрицательный PID адресует только созданную нами группу.
        // Лидер не собран до Drop, поэтому его PID не может быть переиспользован.
        if unsafe { libc::kill(-group, libc::SIGKILL) } != 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() != Some(libc::ESRCH) {
                return Err(err.into());
            }
        }
        Ok(())
    }
}

impl Drop for Guard {
    fn drop(&mut self) {
        // В том числе при ошибке spawn и выходе shell с фоновыми потомками.
        if let Err(err) = self.kill() {
            tracing::warn!(%err, "could not terminate shell group");
        }
        if let Err(err) = self.0.wait() {
            tracing::warn!(%err, "could not reap shell guard");
        }
    }
}

pub(super) fn spawn_isolated(
    script: &str,
    writable: Vec<PathBuf>,
    configure: impl FnOnce(&mut Command),
) -> Result<SpawnedProcess, SandboxError> {
    #[cfg(target_os = "macos")]
    let mut command = {
        if !Path::new(SANDBOX_EXEC).exists() {
            return Err(SandboxError::Unavailable(format!(
                "{SANDBOX_EXEC} not found"
            )));
        }
        let mut profile = Command::new(SANDBOX_EXEC);
        profile
            .arg("-p")
            .arg(seatbelt_profile(&writable))
            .arg("/bin/sh");
        profile
    };
    #[cfg(target_os = "linux")]
    let mut command = Command::new("/bin/sh");
    command.arg("-c").arg(script);
    configure(&mut command);
    let guard = Guard::start(&mut command)?;
    #[cfg(target_os = "linux")]
    let child = super::linux::spawn(command, writable)?;
    #[cfg(target_os = "macos")]
    let child = command.spawn()?;
    Ok(SpawnedProcess { child, guard })
}
