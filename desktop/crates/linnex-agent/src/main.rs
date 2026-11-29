//! linnex-agent — headless ACP-агент платформы.
//!
//! IDE запускает бинарь подпроцессом в папке проекта и говорит JSON-RPC по stdio.
//! Логи — только в stderr: stdout — канал протокола, любой шум в нём ломает парсинг.

use agent_client_protocol::{self as acp, Client as _};
use tokio_util::compat::{TokioAsyncReadCompatExt as _, TokioAsyncWriteCompatExt as _};

mod agent_impl_entry {
    pub use linnex_agent::agent::LinnexAcpAgent;
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> acp::Result<()> {
    // Логи в stderr, stdout зарезервирован под JSON-RPC.
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .target(env_logger::Target::Stderr)
        .init();

    // CLI-субкоманды для человека; без аргументов — ACP stdio для IDE.
    let argv: Vec<String> = std::env::args().collect();
    match argv.get(1).map(|s| s.as_str()) {
        None => run_acp_stdio().await,
        Some("login") => exit_with(cmd_login().await),
        Some("logout") => exit_with(cmd_logout()),
        Some("install") => exit_with(cmd_install()),
        Some("doctor") => exit_with(cmd_doctor().await),
        Some("--version") | Some("-V") => {
            println!("linnex-agent {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        Some("--help") | Some("-h") => {
            print_usage();
            Ok(())
        }
        Some(other) => {
            eprintln!("unknown command: {other}\n");
            print_usage();
            std::process::exit(2);
        }
    }
}

fn print_usage() {
    eprintln!(
        "linnex-agent — агент платформы Linnex для IDE (протокол ACP)\n\
        \n\
        ИСПОЛЬЗОВАНИЕ:\n\
        \x20 linnex-agent            запуск агента (вызывается IDE, не человеком)\n\
        \x20 linnex-agent login      вход через браузер — один клик, ключ в системном хранилище\n\
        \x20 linnex-agent install    регистрация агента в IDE (Zed) — идемпотентно, с бэкапом конфига\n\
        \x20 linnex-agent logout     удаление ключа устройства\n\
        \x20 linnex-agent doctor     диагностика подключения и окружения\n"
    );
}

fn exit_with(result: Result<(), String>) -> acp::Result<()> {
    match result {
        Ok(()) => Ok(()),
        Err(err) => {
            eprintln!("error: {err}");
            std::process::exit(1);
        }
    }
}

/// Разрешение хоста платформы: env-оверрайд (CI/on-prem) → профиль в хранилище → продовый дефолт.
fn resolve_host() -> String {
    if let Ok(h) = std::env::var("LINNEX_HOST") {
        if !h.is_empty() {
            return h;
        }
    }
    if let Ok(Some(profile)) = linnex_core::auth_store::load_profile() {
        if !profile.host.is_empty() {
            return profile.host;
        }
    }
    "https://linnex.io".to_string()
}

/// Регистрация агента в IDE пользователя. Бинарь сначала копирует себя
/// в стабильный путь (~/.local/bin / %LOCALAPPDATA%) — регистрация не устаревает
/// при удалении распакованного архива, а обновление перезаписывает тот же файл.
fn cmd_install() -> Result<(), String> {
    let binary = linnex_agent::install::ensure_stable_binary()
        .map_err(|e| format!("не удалось установить бинарь: {e}"))?
        .display()
        .to_string();
    let msg = linnex_agent::install::install_zed(&binary).map_err(|e| e.to_string())?;
    println!("{msg}");
    println!("Перезапустите IDE — Linnex появится в панели агентов.");
    Ok(())
}

async fn cmd_login() -> Result<(), String> {
    let host = resolve_host();
    println!("Вход в {host} — открываю браузер для подтверждения…");
    let device = linnex_agent::client_tools::device_name();
    let profile = linnex_core::terminal_login::terminal_login(
        &host,
        &device,
        std::time::Duration::from_secs(300),
    )
    .await
    .map_err(|e| format!("login failed: {e}"))?;
    println!(
        "Вход выполнен: {} @ {}. Ключ сохранён в системном хранилище —\nIDE подхватит его без дополнительных действий.",
        profile.user_name, profile.company_subdomain
    );
    Ok(())
}

fn cmd_logout() -> Result<(), String> {
    linnex_core::auth_store::clear_credentials().map_err(|e| format!("logout failed: {e}"))?;
    println!("Ключ устройства удалён из системного хранилища.");
    Ok(())
}

async fn cmd_doctor() -> Result<(), String> {
    println!("linnex-agent doctor\n");

    // 1. Креды: источник, профиль, наличие ключа (маскировано — секрет не светится).
    let env_key = std::env::var("LINNEX_API_KEY").ok().filter(|v| !v.is_empty());
    let stored = linnex_core::auth_store::load_credentials().ok().flatten();
    match (&env_key, &stored) {
        (Some(_), _) => println!("[ok] credentials: env LINNEX_API_KEY (CI/headless режим)"),
        (None, Some((profile, key))) => {
            let masked = if key.len() > 8 { "present" } else { "suspiciously short" };
            println!(
                "[ok] credentials: {} @ {} (key {masked}, shared store)",
                profile.user_name, profile.company_subdomain
            );
        }
        (None, None) => {
            println!("[fail] credentials: нет — выполните `linnex-agent login`");
        }
    }

    // 2. Хост и прокси-окружение (корпоративные прокси — частая причина отказов).
    let host = resolve_host();
    println!("[..] host: {host}");
    for var in ["HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "no_proxy"] {
        if let Ok(v) = std::env::var(var) {
            println!("[..] proxy: {var}={v}");
        }
    }

    // 3. Достижимость и валидность ключа — тот же discovery-вызов, что делает агент
    // при старте сессии: диагностика проверяет ровно продакшен-путь, не его копию.
    let key = env_key.or_else(|| stored.map(|(_, k)| k));
    match key {
        None => println!("[skip] reachability: нет ключа — нечем аутентифицироваться"),
        Some(key) => {
            let conn = linnex_core::platform_client::PlatformConnection::new(host.clone(), key);
            let client = linnex_core::platform_client::A2aClient::new(conn, "doctor");
            match tokio::time::timeout(std::time::Duration::from_secs(10), client.list_flows()).await {
                Ok(Ok(flows)) => {
                    println!("[ok] reachability: платформа отвечает, ключ валиден, агентов: {}", flows.len());
                }
                Ok(Err(err)) if err.contains("401") => {
                    println!("[fail] reachability: ключ отклонён (401) — выполните login заново");
                }
                Ok(Err(err)) => println!("[fail] reachability: {err}"),
                Err(_) => println!("[fail] reachability: timeout 10s — сеть или прокси"),
            }
        }
    }

    // 4. Shell-резолв для терминального делегирования.
    let (shell, _) = linnex_core::os_sandbox::resolve_shell(linnex_core::os_sandbox::ShellKind::Auto);
    println!("[ok] shell: {}", shell.to_string_lossy());

    println!("\nГотово.");
    Ok(())
}

async fn run_acp_stdio() -> acp::Result<()> {
    let outgoing = tokio::io::stdout().compat_write();
    let incoming = tokio::io::stdin().compat();

    let local_set = tokio::task::LocalSet::new();
    local_set
        .run_until(async move {
            use agent_impl_entry::LinnexAcpAgent;
            let conn_slot: linnex_agent::agent::ConnSlot =
                std::rc::Rc::new(std::cell::RefCell::new(None));
            let (agent, tx) =
                LinnexAcpAgent::with_conn_slot(linnex_agent::new_shared_state(), std::rc::Rc::clone(&conn_slot));
            let (conn, handle_io) =
                acp::AgentSideConnection::new(agent, outgoing, incoming, |fut| {
                    tokio::task::spawn_local(fut);
                });
            let conn = std::rc::Rc::new(conn);
            *conn_slot.borrow_mut() = Some(std::rc::Rc::clone(&conn));
            tokio::task::spawn_local(async move {
                let mut rx = tx;
                while let Some((notification, ack)) = rx.recv().await {
                    if let Err(err) = conn.session_notification(notification).await {
                        log::error!("session notification failed: {err}");
                        break;
                    }
                    let _ = ack.send(());
                }
            });
            handle_io.await
        })
        .await
}
