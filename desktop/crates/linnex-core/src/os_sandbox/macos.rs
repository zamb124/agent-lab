//! Отдельная сессия на команду. Лидер остаётся вне песочницы и живёт
//! до очистки всех групп сессии, в том числе после аварии владельца.
#![allow(unsafe_code)]
use super::{SandboxError, SpawnedProcess};
use std::io::{self, Read, Write};
use std::os::unix::process::CommandExt as _;
use std::path::{Path, PathBuf};
use std::process::{ChildStdin, Command, Stdio};

pub(super) const SANDBOX_LABEL: &str = "seatbelt";
const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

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

const MAX_REQUEST: usize = 1024 * 1024;
const SESSION: &str = "--linnex-shell-session";
pub(super) struct Guard {
    input: Option<ChildStdin>,
    drained: bool,
}

impl Guard {
    pub(super) fn kill(&mut self) -> Result<(), SandboxError> {
        drop(self.input.take());
        Ok(())
    }

    pub(super) fn output_drained(&mut self) -> Result<(), SandboxError> {
        if !self.drained {
            self.drained = true;
            if let Some(input) = &mut self.input {
                if let Err(error) = input.write_all(&[1]) {
                    if error.kind() != io::ErrorKind::BrokenPipe {
                        return Err(error.into());
                    }
                }
            }
        }
        Ok(())
    }
}

pub(super) fn spawn_isolated(
    script: &str,
    writable: Vec<PathBuf>,
    configure: impl FnOnce(&mut Command),
) -> Result<SpawnedProcess, SandboxError> {
    if !Path::new(SANDBOX_EXEC).exists() {
        return Err(SandboxError::Unavailable(format!(
            "{SANDBOX_EXEC} not found"
        )));
    }
    let mut helper = Command::new(std::env::current_exe()?);
    configure(&mut helper);
    #[cfg(not(test))]
    helper.arg(SESSION);
    #[cfg(test)]
    helper
        .args([
            "--exact",
            "os_sandbox::macos::session_helper",
            "--nocapture",
        ])
        .env("LINNEX_SESSION_TEST", "1");
    let request = serde_json::to_vec(&(script, writable)).map_err(io::Error::other)?;
    if request.len() > MAX_REQUEST {
        return Err(SandboxError::Message("oversized session request".into()));
    }
    let mut child = helper.stdin(Stdio::piped()).spawn()?;
    let mut input = child
        .stdin
        .take()
        .ok_or_else(|| io::Error::other("missing session input"))?;
    if let Err(error) = input
        .write_all(&(request.len() as u32).to_be_bytes())
        .and_then(|()| input.write_all(&request))
    {
        drop(input);
        let _status = child.wait();
        return Err(error.into());
    }
    // Только libtest печатает заголовок перед входом в функцию теста.
    #[cfg(test)]
    {
        let out = child.stdout.as_mut().unwrap();
        let mut byte = [0];
        while byte[0] != 1 {
            out.read_exact(&mut byte)?;
        }
    }
    Ok(SpawnedProcess {
        child,
        guard: Guard {
            input: Some(input),
            drained: false,
        },
    })
}

/// Вызывается исполняемыми файлами до запуска UI, ACP и обработки IPC.
pub fn run_session_helper() {
    if std::env::args_os().nth(1).is_some_and(|arg| arg == SESSION) {
        run();
    }
}

#[test]
fn session_helper() {
    if std::env::var_os("LINNEX_SESSION_TEST").is_some() {
        print!("\x01");
        io::stdout().flush().unwrap();
        run();
    }
}

fn run() -> ! {
    std::process::exit(match supervise() {
        Ok(code) => code,
        Err(error) => {
            let _reported = writeln!(io::stderr(), "shell session: {error}");
            125
        }
    })
}

extern "C" {
    static mach_task_self_: u32;
    fn task_name_for_pid(host: u32, pid: i32, name: *mut u32) -> i32;
    fn mach_port_deallocate(host: u32, name: u32) -> i32;
    fn proc_signal_with_audittoken(token: *mut [u32; 8], signal: i32) -> i32;
}

struct Session(i32);

impl Session {
    fn new() -> io::Result<Self> {
        // SAFETY: только собственная новая сессия, идентификатор не приходит из IPC.
        let sid = unsafe { libc::setsid() };
        if sid <= 1 {
            return Err(io::Error::last_os_error());
        }
        Ok(Self(sid))
    }

    fn token(pid: i32) -> Option<[u32; 8]> {
        const TASK_AUDIT_TOKEN: u32 = 15;
        let mut port = 0;
        let mut token = [0u32; 8];
        let mut count = token.len() as u32;
        // SAFETY: получаем только имя задачи. Освобождаем порт после чтения
        // токена, который включает версию PID.
        unsafe {
            let host = mach_task_self_;
            if task_name_for_pid(host, pid, &mut port) != 0 {
                return None;
            }
            let result = libc::task_info(
                port,
                TASK_AUDIT_TOKEN,
                token.as_mut_ptr().cast(),
                &mut count,
            );
            mach_port_deallocate(host, port);
            (result == 0 && count == 8).then_some(token)
        }
    }

    // posix_spawn может создать даже новую сессию. Снимаем родство до
    // остановки оболочки, пока ОС не передала потомков системному процессу.
    fn stop_detached(&self) {
        let Some(root) = Self::token(self.0) else {
            return;
        };
        let mut queue = vec![(self.0, root)];
        let mut seen = std::collections::HashSet::from([self.0]);
        let mut detached = Vec::new();
        let mut children = vec![0i32; 64];
        let started = std::time::Instant::now();
        while let Some((parent, parent_token)) = queue.pop() {
            if started.elapsed() > std::time::Duration::from_millis(100) {
                break;
            }
            // SAFETY: размеры буферов заданы в байтах. До добавления в обход
            // проверяем текущий PPID и версию родителя, после него сигнал
            // адресуется только захваченному экземпляру дочерней задачи.
            unsafe {
                let n = loop {
                    let count = libc::proc_listchildpids(
                        parent,
                        children.as_mut_ptr().cast(),
                        std::mem::size_of_val(children.as_slice()) as i32,
                    )
                    .max(0) as usize;
                    if count < children.len() || children.len() >= 32768 {
                        break count;
                    }
                    children.resize(children.len() * 2, 0);
                };
                for &pid in children.iter().take(n) {
                    if pid <= 1 || !seen.insert(pid) {
                        continue;
                    }
                    let Some(token) = Self::token(pid) else {
                        continue;
                    };
                    let mut info = std::mem::MaybeUninit::<libc::proc_bsdinfo>::uninit();
                    let len = std::mem::size_of_val(&info) as i32;
                    if libc::proc_pidinfo(
                        pid,
                        libc::PROC_PIDTBSDINFO,
                        0,
                        info.as_mut_ptr().cast(),
                        len,
                    ) != len
                        || info.assume_init().pbi_ppid != parent as u32
                        || Self::token(parent) != Some(parent_token)
                    {
                        continue;
                    }
                    if libc::getsid(pid) != self.0 {
                        detached.push(token);
                    }
                    queue.push((pid, token));
                }
            }
        }
        for mut token in detached.into_iter().rev() {
            // SAFETY: токен от ядра получен только для подтверждённого потомка.
            unsafe {
                proc_signal_with_audittoken(&mut token, libc::SIGKILL);
            }
        }
    }

    fn stop_member(&self, pid: i32) -> bool {
        let Some(mut token) = Self::token(pid) else {
            return false;
        };
        // SAFETY: проверяем сессию после получения токена. Версия PID
        // не позволит завершить другую задачу при смене владельца PID.
        unsafe {
            libc::getsid(pid) == self.0
                && proc_signal_with_audittoken(&mut token, libc::SIGKILL) == 0
        }
    }

    fn stop(&self) {
        // SAFETY: Darwin возвращает число PID, а не байтов. Сессия не может
        // быть переиспользована, пока жив её лидер. Чужие сессии пропускаем.
        unsafe {
            let count = libc::proc_listallpids(std::ptr::null_mut(), 0).max(0) as usize;
            let mut pids = vec![0i32; count + 256];
            for _ in 0..4 {
                let size = std::mem::size_of_val(pids.as_slice()) as i32;
                let n = libc::proc_listallpids(pids.as_mut_ptr().cast(), size).max(0) as usize;
                let mut killed = false;
                for &pid in pids.iter().take(n) {
                    if pid > 1 && pid != self.0 && libc::getsid(pid) == self.0 {
                        killed |= self.stop_member(pid);
                    }
                }
                if !killed && n < pids.len() {
                    break;
                }
                if n >= pids.len() {
                    pids.resize(pids.len() * 2, 0);
                }
                std::thread::sleep(std::time::Duration::from_millis(3));
            }
        }
    }
}

fn executable(pid: i32) -> io::Result<Vec<u8>> {
    let mut path = vec![0u8; 4096];
    // SAFETY: libproc пишет не более переданного количества байтов.
    let size = unsafe { libc::proc_pidpath(pid, path.as_mut_ptr().cast(), path.len() as u32) };
    if size <= 0 {
        return Err(io::Error::last_os_error());
    }
    path.truncate(size as usize);
    Ok(path)
}

fn supervise() -> io::Result<i32> {
    // Внутренний режим не должен предоставлять самостоятельный CLI для
    // исполнения команд. Запускающий процесс — тот же Desktop или ACP.
    // SAFETY: запрос идентификаторов текущего процесса и его родителя.
    let (parent, me) = unsafe { (libc::getppid(), libc::getpid()) };
    if parent <= 1 || executable(parent)? != executable(me)? {
        return Err(io::Error::other("unexpected shell session owner"));
    }
    let mut len = [0; 4];
    let mut stdin = io::stdin().lock();
    stdin.read_exact(&mut len)?;
    let mut bytes = Vec::new();
    let size = u32::from_be_bytes(len) as usize;
    if size > MAX_REQUEST {
        return Err(io::Error::other("oversized session request"));
    }
    stdin.take(size as u64).read_to_end(&mut bytes)?;
    if bytes.len() != size {
        return Err(io::Error::other("incomplete session request"));
    }
    let (script, writable): (String, Vec<PathBuf>) = serde_json::from_slice(&bytes)?;
    let session = Session::new()?;
    // Закрытие канала во время загрузки помощника запрещает запуск.
    let mut control = libc::pollfd {
        fd: 0,
        events: libc::POLLIN,
        revents: 0,
    };
    // SAFETY: проверяем единственный канал родителя без ожидания.
    if unsafe { libc::poll(&mut control, 1, 0) } != 0 {
        return Err(io::Error::other("shell owner unavailable"));
    }
    let mut child = Command::new(SANDBOX_EXEC)
        .arg("-p")
        .arg(seatbelt_profile(&writable))
        .args(["/bin/sh", "-c", &script])
        .process_group(0)
        .stdin(Stdio::null())
        .spawn()?;
    // SAFETY: копии стандартных потоков уже принадлежат оболочке. Лидер
    // не должен мешать владельцу увидеть EOF после выхода последнего потомка.
    unsafe {
        libc::close(1);
        libc::close(2);
    }
    let mut drained = false;
    // Keep the group leader unreaped while a background writer holds either pipe.
    // This pins its PID until we can signal the group on timeout, even if sh exited.
    let status = loop {
        if drained {
            if let Some(status) = child.try_wait()? {
                break Some(status);
            }
        }
        // SAFETY: один дескриптор канала владельца, память доступна до возврата.
        let ready = unsafe { libc::poll(&mut control, 1, 15) };
        if ready < 0 && io::Error::last_os_error().kind() == io::ErrorKind::Interrupted {
            continue;
        }
        if ready < 0 || control.revents & (libc::POLLHUP | libc::POLLERR | libc::POLLNVAL) != 0 {
            break None;
        }
        if ready > 0 {
            let mut byte = [0; 1];
            if io::stdin().read_exact(&mut byte).is_err() || byte[0] != 1 {
                break None;
            }
            drained = true;
        }
    };
    if status.is_none() {
        session.stop_detached();
        // SAFETY: несобранный лидер основной группы создан выше.
        unsafe {
            libc::kill(-(child.id() as i32), libc::SIGKILL);
        }
    }
    session.stop();
    let status = match status {
        Some(s) => s,
        None => child.wait()?,
    };
    Ok(status.code().unwrap_or(125))
}
