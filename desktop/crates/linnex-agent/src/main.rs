//! linnex-agent — Linnex Agent для IDE.
//!
//! Без аргументов IDE запускает бинарь подпроцессом в папке проекта и говорит ACP по stdio;
//! команды `login`, `logout`, `install`, `uninstall`, `doctor` — для человека.
//! Логи — только в stderr: stdout — канал протокола, любой шум в нём ломает разбор.

use std::io::IsTerminal as _;
use std::process::ExitCode;
use std::rc::Rc;
use std::time::Duration;

use agent_client_protocol as acp;
use linnex_agent::agent::{env_connection, IdeSlot, LinnexAcpAgent};
use linnex_agent::install;
use linnex_agent::notifier::{self, Notifier};
use linnex_core::{auth_store, brand, login, os_sandbox};
use tokio_util::compat::{TokioAsyncReadCompatExt as _, TokioAsyncWriteCompatExt as _};
use tracing_subscriber::filter::{EnvFilter, LevelFilter};

const CLI_LOGIN_TIMEOUT: Duration = Duration::from_secs(300);
const SANDBOX_PROBE_TIMEOUT: Duration = Duration::from_secs(10);

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    #[cfg(target_os = "macos")]
    linnex_core::os_sandbox::run_session_helper();
    if let Err(err) = init_tracing() {
        eprintln!("error: {err}");
        return ExitCode::FAILURE;
    }
    let command = match std::env::args_os().nth(1).map(|arg| arg.into_string()) {
        None => None,
        Some(Ok(command)) => Some(command),
        Some(Err(arg)) => {
            eprintln!(
                "error: command is not valid unicode: {}",
                arg.to_string_lossy()
            );
            return ExitCode::from(2);
        }
    };
    let outcome = match command.as_deref() {
        None => run_acp().await.map_err(|err| err.to_string()),
        Some("login") => cmd_login().await,
        Some("logout") => cmd_logout(),
        Some("install") => cmd_install(),
        Some("uninstall") => cmd_uninstall(),
        Some("doctor") => cmd_doctor(),
        Some("--version" | "-V") => {
            println!("{} {}", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        Some("--help" | "-h") => {
            print_usage();
            Ok(())
        }
        Some(other) => {
            eprintln!("unknown command: {other}\n");
            print_usage();
            return ExitCode::from(2);
        }
    };
    match outcome {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("error: {err}");
            ExitCode::FAILURE
        }
    }
}

/// Уровень по умолчанию — info; `RUST_LOG` с ошибкой — ошибка запуска, а не тихий info.
fn init_tracing() -> Result<(), String> {
    let filter = EnvFilter::builder()
        .with_default_directive(LevelFilter::INFO.into())
        .from_env()
        .map_err(|err| format!("RUST_LOG: {err}"))?;
    tracing_subscriber::fmt()
        .with_env_filter(filter)
        .with_writer(std::io::stderr)
        .with_ansi(std::io::stderr().is_terminal())
        .try_init()
        .map_err(|err| format!("tracing: {err}"))
}

fn print_usage() {
    let bin = env!("CARGO_PKG_NAME");
    eprintln!(
        "{bin} — {product} для IDE по протоколу ACP\n\
         \n\
         ИСПОЛЬЗОВАНИЕ:\n\
         \x20 {bin}             агент для IDE по stdio (запускает IDE)\n\
         \x20 {bin} login       вход через браузер; ключ — в системном хранилище\n\
         \x20 {bin} logout      удалить ключ устройства\n\
         \x20 {bin} install     зарегистрировать агента в Zed и JetBrains IDE\n\
         \x20 {bin} uninstall   снять регистрацию и удалить установленный бинарь\n\
         \x20 {bin} doctor      версия, платформа, вход и песочница shell\n",
        product = brand::PRODUCT_NAME
    );
}

async fn run_acp() -> acp::Result<()> {
    let local = tokio::task::LocalSet::new();
    local
        .run_until(async {
            let (notifier, updates) = Notifier::channel();
            let ide = IdeSlot::default();
            let agent =
                LinnexAcpAgent::new(linnex_agent::new_shared_state(), notifier, ide.clone());
            let (connection, io) = acp::AgentSideConnection::new(
                agent,
                tokio::io::stdout().compat_write(),
                tokio::io::stdin().compat(),
                |future| {
                    tokio::task::spawn_local(future);
                },
            );
            let connection = Rc::new(connection);
            if ide.set(Rc::clone(&connection)).is_err() {
                return Err(acp::Error::internal_error()
                    .data(serde_json::json!({ "reason": "IDE connection is set twice" })));
            }
            tokio::task::spawn_local(async move { notifier::deliver(&*connection, updates).await });
            io.await
        })
        .await
}

async fn cmd_login() -> Result<(), String> {
    let host = brand::platform_host();
    println!("Вход в {host}: открываю браузер для подтверждения…");
    let credentials = login::browser_login(&host, CLI_LOGIN_TIMEOUT)
        .await
        .map_err(|err| format!("login: {err}"))?;
    println!(
        "Вход выполнен: {} · {}. Ключ устройства сохранён в системном хранилище — IDE подхватит его сама.",
        credentials.account.user_name, credentials.account.company_name
    );
    Ok(())
}

fn cmd_logout() -> Result<(), String> {
    auth_store::clear().map_err(|err| format!("logout: {err}"))?;
    println!("Ключ устройства удалён из системного хранилища.");
    Ok(())
}

fn cmd_install() -> Result<(), String> {
    let mut report = Vec::new();
    let installed = install::install(&mut report);
    for line in &report {
        println!("{line}");
    }
    installed?;
    println!(
        "Перезапустите IDE — {} появится в панели агентов.",
        brand::PRODUCT_NAME
    );
    Ok(())
}

fn cmd_uninstall() -> Result<(), String> {
    let mut report = Vec::new();
    let removed = install::uninstall(&mut report);
    for line in &report {
        println!("{line}");
    }
    removed
}

/// Диагностика: что за сборка, к какой платформе агент пойдёт, есть ли вход и какая
/// песочница исполнит `local_shell` — песочница проверяется настоящим запуском команды.
fn cmd_doctor() -> Result<(), String> {
    println!("{} {}", brand::PRODUCT_NAME, env!("CARGO_PKG_VERSION"));
    let credentials = auth_store::load().map_err(|err| format!("credentials: {err}"))?;
    match (env_connection()?, &credentials) {
        (Some(connection), _) => {
            println!(
                "Платформа: {} (LINNEX_HOST, ключ из LINNEX_API_KEY)",
                connection.host
            )
        }
        (None, Some(credentials)) => println!("Платформа: {}", credentials.host),
        (None, None) => println!("Платформа: {}", brand::platform_host()),
    }
    match &credentials {
        Some(credentials) => println!(
            "Вход: есть — {} · {}",
            credentials.account.user_name, credentials.account.company_name
        ),
        None => println!("Вход: нет — выполните `{} login`", env!("CARGO_PKG_NAME")),
    }
    let workspace = std::env::temp_dir();
    let probe = os_sandbox::run_shell(&os_sandbox::ShellRequest {
        command: "echo sandbox-probe",
        cwd: &workspace,
        workspace_root: &workspace,
        read_only: !cfg!(windows),
        cancel: None,
        timeout: SANDBOX_PROBE_TIMEOUT,
    })
    .map_err(|err| format!("shell sandbox: {err}"))?;
    if probe.exit_code != Some(0) {
        return Err(format!(
            "shell sandbox {}: probe failed: {}",
            probe.sandbox,
            os_sandbox::format_shell_output(&probe, SANDBOX_PROBE_TIMEOUT)
        ));
    }
    println!("Песочница shell: {}", probe.sandbox);
    Ok(())
}
