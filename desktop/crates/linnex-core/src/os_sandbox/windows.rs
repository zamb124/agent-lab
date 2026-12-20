//! Системная PowerShell. Выполнение разрешается после назначения в Job Object.
use super::{SandboxError, SpawnedProcess};
use std::path::PathBuf;
use std::process::{Command, Stdio};

pub(super) const SANDBOX_LABEL: &str = "job-object";

/// Не ищем интерпретатор в проекте, PATH или переменных среды.
#[allow(unsafe_code)]
fn system_powershell() -> Result<PathBuf, SandboxError> {
    use std::os::windows::ffi::OsStringExt as _;
    use windows_sys::Win32::System::SystemInformation::GetSystemDirectoryW;

    let mut buffer = vec![0u16; 32768];
    // SAFETY: размер передаётся в элементах UTF-16, буфер жив на время вызова.
    let len = unsafe { GetSystemDirectoryW(buffer.as_mut_ptr(), buffer.len() as u32) } as usize;
    if len == 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if len >= buffer.len() {
        return Err(SandboxError::Unavailable(
            "system directory too long".into(),
        ));
    }
    Ok(PathBuf::from(std::ffi::OsString::from_wide(&buffer[..len]))
        .join(r"WindowsPowerShell\v1.0\powershell.exe"))
}

fn configure_powershell(command: &mut Command, script: &str) {
    use std::os::windows::process::CommandExt as _;
    use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;

    // В командной строке только статический код. Разбор пользовательского
    // текста тоже начинается после назначения в Job. Дочерние процессы не
    // должны получить копию команды через окружение.
    command
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::piped())
        .env("LINNEX_SHELL_SCRIPT", script)
        .args(["-NoLogo", "-NoProfile", "-NonInteractive", "-Command"])
        .arg(
            r#"if ([Console]::OpenStandardInput().ReadByte() -eq 1) {
            try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
            $OutputEncoding = [System.Text.Encoding]::UTF8
            $body = [ScriptBlock]::Create($env:LINNEX_SHELL_SCRIPT)
            $env:LINNEX_SHELL_SCRIPT = $null
            . $body
        } else { exit 125 }"#,
        );
}

pub(super) struct Guard(windows_sys::Win32::Foundation::HANDLE);

impl Drop for Guard {
    #[allow(unsafe_code)]
    fn drop(&mut self) {
        // SAFETY: handle задания создан CreateJobObjectW и закрывается ровно один раз;
        // KILL_ON_JOB_CLOSE завершает оставшиеся процессы дерева.
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.0);
        }
    }
}

#[allow(unsafe_code)]
pub(super) fn spawn_isolated(
    script: &str,
    _writable: Vec<PathBuf>,
    configure: impl FnOnce(&mut Command),
) -> Result<SpawnedProcess, SandboxError> {
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_ACTIVE_PROCESS, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    // SAFETY: вызовы WinAPI с корректными указателями; handle задания владеет Guard.
    let job = Guard(unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) });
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
    // PowerShell ждёт один байт до исполнения команды. Если владелец погибнет
    // до назначения в Job, закрытие трубы вернёт EOF вместо разрешения.
    use std::io::Write;
    let mut command = Command::new(system_powershell()?);
    configure(&mut command);
    configure_powershell(&mut command, script);
    let mut child = command.spawn()?;
    let assigned = unsafe { AssignProcessToJobObject(job.0, child.as_raw_handle() as _) };
    if assigned == 0 {
        let err = std::io::Error::last_os_error();
        // До назначения в Job на его закрытие полагаться нельзя.
        let _killed = child.kill();
        drop(child.stdin.take());
        let _status = child.wait()?;
        return Err(SandboxError::Io(err));
    }
    let mut gate = child
        .stdin
        .take()
        .ok_or_else(|| SandboxError::Message("missing job gate".into()))?;
    gate.write_all(&[1])?;
    Ok(SpawnedProcess { child, guard: job })
}

impl Guard {
    #[allow(unsafe_code)]
    pub(super) fn kill(&self) -> Result<(), SandboxError> {
        use windows_sys::Win32::System::JobObjects::TerminateJobObject;
        // SAFETY: handle задания жив, пока жив SpawnedProcess.
        let terminated = unsafe { TerminateJobObject(self.0, 1) };
        if terminated == 0 {
            return Err(SandboxError::Io(std::io::Error::last_os_error()));
        }
        Ok(())
    }
}

#[cfg(test)]
#[test]
fn powershell_never_parses_command_without_job_permission() {
    let dir = tempfile::TempDir::new().unwrap();
    for permission in [None, Some(0)] {
        let mut command = Command::new(system_powershell().unwrap());
        command.current_dir(dir.path());
        configure_powershell(&mut command, "echo unexpected > leaked");
        let mut child = command.spawn().unwrap();
        if let Some(byte) = permission {
            use std::io::Write as _;
            child.stdin.take().unwrap().write_all(&[byte]).unwrap();
        }
        let output = child.wait_with_output().unwrap();
        assert_eq!(output.status.code(), Some(125), "{output:?}");
        assert!(!dir.path().join("leaked").exists());
    }
}
