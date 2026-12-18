//! Отдельная группа на каждую команду и независимый наблюдатель за владельцем.
use super::{SandboxError, SpawnedProcess};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};

pub(super) const SANDBOX_LABEL: &str = "landlock";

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
    let mut command = Command::new("/bin/sh");
    command.arg("-c").arg(script);
    configure(&mut command);
    let guard = Guard::start(&mut command)?;
    let child = spawn(command, writable)?;
    Ok(SpawnedProcess { child, guard })
}

fn spawn(mut command: Command, writable: Vec<PathBuf>) -> Result<Child, SandboxError> {
    std::thread::spawn(move || {
        restrict_current_thread(&writable)?;
        lock_process_group(&mut command)?;
        Ok(command.spawn()?)
    })
    .join()
    .map_err(|_| SandboxError::Message("sandbox spawn thread panicked".into()))?
}

/// Ограничение текущего потока: процесс, запущенный с него, наследует его вместе с потомками.
fn restrict_current_thread(writable: &[PathBuf]) -> Result<(), SandboxError> {
    use landlock::{
        path_beneath_rules, Access, AccessFs, Ruleset, RulesetAttr, RulesetCreatedAttr,
        RulesetStatus, ABI,
    };
    let abi = ABI::V3;
    let writable_roots = writable
        .iter()
        .map(PathBuf::as_path)
        .chain([Path::new("/dev")]);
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

/// Фильтр наследуют все потомки после fork и exec. Устанавливаем его после
/// setpgid самого запускающего процесса, до первой инструкции оболочки.
#[allow(unsafe_code)]
fn lock_process_group(command: &mut Command) -> Result<(), SandboxError> {
    use libc::{seccomp_data, sock_filter, sock_fprog};
    use std::os::unix::process::CommandExt as _;

    // AUDIT_ARCH из linux/audit.h. Другая таблица системных вызовов
    // (в том числе 32-битная совместимость) не должна обойти проверку.
    let arch = match std::env::consts::ARCH {
        "x86_64" => 0xc000_003e,
        "aarch64" => 0xc000_00b7,
        _ => {
            return Err(SandboxError::Unavailable(
                "unsupported seccomp architecture".into(),
            ))
        }
    };
    let op = |code: u32, k, jt, jf| sock_filter {
        code: code as u16,
        jt,
        jf,
        k,
    };
    let load = libc::BPF_LD | libc::BPF_W | libc::BPF_ABS;
    let equal = libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K;
    let deny = op(
        libc::BPF_RET,
        libc::SECCOMP_RET_ERRNO | libc::EPERM as u32,
        0,
        0,
    );
    let mut filter = [
        op(load, std::mem::offset_of!(seccomp_data, arch) as u32, 0, 0),
        op(equal, arch, 1, 0),
        deny,
        op(load, std::mem::offset_of!(seccomp_data, nr) as u32, 0, 0),
        // Нормализация __X32_SYSCALL_BIT.
        op(
            libc::BPF_ALU | libc::BPF_AND | libc::BPF_K,
            !0x4000_0000,
            0,
            0,
        ),
        op(equal, libc::SYS_setsid as u32, 1, 0),
        op(equal, libc::SYS_setpgid as u32, 0, 1),
        deny,
        op(libc::BPF_RET, libc::SECCOMP_RET_ALLOW, 0, 0),
    ];
    // SAFETY: после fork только системный вызов и чтение errno. Ядро
    // копирует программу до возврата, память принадлежит замыканию.
    unsafe {
        command.pre_exec(move || {
            let program = sock_fprog {
                len: filter.len() as u16,
                filter: filter.as_mut_ptr(),
            };
            if libc::prctl(libc::PR_SET_SECCOMP, libc::SECCOMP_MODE_FILTER, &program) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    Ok(())
}
