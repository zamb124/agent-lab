//! Ограничения для Unix-оболочки на Linux. Применяются только к потоку запуска и его потомкам.
use super::SandboxError;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};

pub(super) fn spawn(mut command: Command, writable: Vec<PathBuf>) -> Result<Child, SandboxError> {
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
