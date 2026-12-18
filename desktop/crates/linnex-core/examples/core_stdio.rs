//! Драйвер ядра для e2e окна (`tests/ui/desktop/harness.py`): JSON Lines на stdin/stdout.
//!
//! Мок `window.__TAURI__` пересылает сюда команды, которые в приложении исполняет Rust:
//! вход, сессию, рабочую папку, агентов, волны локальных инструментов и подхват волн
//! браузера. Ответ — одна строка JSON; во время волны строки `{"approval": ...}` и
//! `{"open_url": ...}` просят тест ответить решением карточки или открыть страницу входа.
//! Хранилище входа и настройки — файлы из `LINNEX_CREDENTIALS_FILE` и `LINNEX_CONFIG_DIR`.

use std::cell::Cell;
use std::io::{self, BufRead, Write};
use std::path::PathBuf;
use std::time::Duration;

use linnex_core::auth_store;
use linnex_core::contract::ClientToolCallSpec;
use linnex_core::error::{CoreError, CoreResult};
use linnex_core::execution::{Execution, LocalWaves};
use linnex_core::login::{self, LoginError};
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{PlatformApi, PlatformConnection};
use linnex_core::routing::PumpTracker;
use linnex_core::wave::{Approval, ApprovalDecision, ApprovalRequest, WaveHost};
use linnex_core::{prefs, routing};
use serde::Deserialize;
use serde_json::{json, Value};

/// Источник строк stdin: выделенный OS-поток перекачивает строки в канал — блокирующее
/// чтение не морозит async-исполнение, и approve может отменяться таймаутом, как в окне.
type Stdin = tokio::sync::Mutex<tokio::sync::mpsc::UnboundedReceiver<String>>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StopLine {
    cancel_lease: String,
}

fn stdin_channel(waves: std::sync::Arc<LocalWaves>) -> Stdin {
    let (tx, rx) = tokio::sync::mpsc::unbounded_channel::<String>();
    std::thread::spawn(move || {
        for line in io::stdin().lock().lines() {
            let Ok(line) = line else { return };
            if let Ok(stop) = serde_json::from_str::<StopLine>(&line) {
                waves.cancel(&stop.cancel_lease);
                continue;
            }
            if tx.send(line).is_err() {
                return;
            }
        }
    });
    tokio::sync::Mutex::new(rx)
}

/// Grace-окно подхвата self-bound волн: production 30s (routing), тест сжимает через env.
fn pump_grace() -> Duration {
    std::env::var("LINNEX_PUMP_GRACE_SECS")
        .ok()
        .and_then(|raw| raw.parse::<u64>().ok())
        .map_or(routing::SELF_BOUND_GRACE, Duration::from_secs)
}

/// Дедлайн карточки в драйвере: production ждёт 300s (host.rs), тест сжимает через env.
fn approval_timeout() -> Duration {
    std::env::var("LINNEX_APPROVAL_TIMEOUT_SECS")
        .ok()
        .and_then(|raw| raw.parse::<u64>().ok())
        .map_or(Duration::from_secs(300), Duration::from_secs)
}

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Session,
    Login {
        host: String,
        device_name: String,
        timeout_secs: u64,
    },
    Logout,
    Workspace {
        project_id: Option<String>,
    },
    RevokeWorkspace {
        project_id: Option<String>,
        revision: String,
    },
    WorkspaceRepository {
        project_id: Option<String>,
        revision: String,
        action: linnex_core::repository::RepositoryAction,
    },
    SetWorkspace {
        project_id: Option<String>,
        path: PathBuf,
    },
    ListAgents,
    Wave {
        lease: Option<(String, String)>,
        task_id: String,
        project_id: Option<String>,
        flow_id: String,
        context_id: String,
        permission_mode: PermissionMode,
        calls: Vec<ClientToolCallSpec>,
    },
    DispatchPending {
        device_name: String,
        permission_mode: PermissionMode,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DecisionLine {
    decision: ApprovalDecision,
}

fn emit(value: &Value) -> CoreResult<()> {
    let mut stdout = io::stdout().lock();
    writeln!(stdout, "{value}")?;
    stdout.flush().map_err(CoreError::from)
}

async fn next_line(stdin: &Stdin) -> Option<String> {
    stdin.lock().await.recv().await
}

/// Карточка подтверждения уходит тесту строкой `approval`, решение приходит следующей строкой.
struct StdioHost<'a> {
    mode: Cell<PermissionMode>,
    stdin: &'a Stdin,
}

impl WaveHost for StdioHost<'_> {
    fn permission_mode(&self, _revision: Option<&str>) -> PermissionMode {
        self.mode.get()
    }

    fn set_permission_mode(&self, _revision: Option<&str>, mode: PermissionMode) {
        self.mode.set(mode);
    }

    fn dismiss_approval(&self, request: &ApprovalRequest) -> Result<(), String> {
        emit(&json!({ "approval_expired": { "approval_id": request.approval_id } }))
            .map_err(|err| err.to_string())
    }

    async fn approve(&self, request: &ApprovalRequest) -> Result<Approval, String> {
        // WaveHost::approve строков по контракту: исход approval — данные для волны,
        // включая срыв IPC-механики. Внутри механика типизирована, адаптер — здесь.
        emit(&json!({ "approval": request })).map_err(|err| err.to_string())?;
        let line = match tokio::time::timeout(approval_timeout(), next_line(self.stdin)).await {
            Ok(Some(line)) => line,
            Ok(None) => return Err("stdin closed while awaiting approval".into()),
            Err(_) => {
                // Фиделити окну (GuiHost в host.rs): карточка без ответа — отмена вызова,
                // агент узнаёт, что вызов не исполнен; тест снимает карточку по сигналу.
                self.dismiss_approval(request)?;
                return Ok(Approval::Cancelled);
            }
        };
        let parsed: DecisionLine =
            serde_json::from_str(&line).map_err(|err| format!("decision line: {err}"))?;
        Ok(Approval::Decided(parsed.decision))
    }
}

async fn handle(
    request: Request,
    stdin: &Stdin,
    tracker: &mut PumpTracker,
    waves: &LocalWaves,
) -> CoreResult<Value> {
    match request {
        Request::Session => Ok(json!(auth_store::load()?)),
        Request::Login {
            host,
            device_name,
            timeout_secs,
        } => {
            let credentials = login::browser_login_with_opener(
                &host,
                &device_name,
                Duration::from_secs(timeout_secs),
                |url| {
                    emit(&json!({ "open_url": url }))
                        .map_err(|err| LoginError::Browser(err.to_string()))
                },
            )
            .await?;
            Ok(json!(credentials))
        }
        Request::Logout => {
            auth_store::clear()?;
            Ok(Value::Null)
        }
        Request::Workspace { project_id } => Ok(json!(prefs::WorkspaceScope::current(
            project_id.as_deref()
        )?
        .info()?)),
        Request::SetWorkspace { path, project_id } => Ok(json!(prefs::WorkspaceScope::current(
            project_id.as_deref()
        )?
        .select(&path)?)),
        Request::RevokeWorkspace {
            project_id,
            revision,
        } => {
            prefs::WorkspaceScope::current(project_id.as_deref())?.revoke(&revision)?;
            Ok(Value::Null)
        }
        Request::WorkspaceRepository {
            project_id,
            revision,
            action,
        } => {
            let scope = prefs::WorkspaceScope::current(project_id.as_deref())?;
            Ok(json!(scope.repository(&revision, action).await?))
        }
        Request::ListAgents => {
            let agents = PlatformApi::new(PlatformConnection::stored()?)?
                .list_flows()
                .await?;
            Ok(json!(agents))
        }
        Request::Wave {
            lease,
            task_id,
            project_id,
            flow_id,
            context_id,
            permission_mode,
            calls,
        } => {
            let session_id = format!("{flow_id}:{context_id}");
            let task = Execution::open(
                &PlatformConnection::stored()?,
                project_id.as_deref(),
                &flow_id,
                &session_id,
                &task_id,
            )?;
            let host = StdioHost {
                mode: Cell::new(permission_mode),
                stdin,
            };
            let results = match lease {
                Some((device, id)) => task.run_claimed(&host, &calls, waves, &id, &device).await?,
                // Самостоятельные тесты файлового ядра не создают задачу Flows.
                None => task.run(&host, &calls).await,
            };
            Ok(json!({ "results": results, "permission_mode": host.mode.get() }))
        }
        Request::DispatchPending {
            device_name,
            permission_mode,
        } => {
            let api = PlatformApi::new(PlatformConnection::stored()?)?;
            let host = StdioHost {
                mode: Cell::new(permission_mode),
                stdin,
            };
            let dispatched = routing::dispatch_pending(&api, &host, &device_name, tracker).await?;
            Ok(json!({ "dispatched": dispatched, "permission_mode": host.mode.get() }))
        }
    }
}

fn main() -> CoreResult<()> {
    #[cfg(target_os = "macos")]
    linnex_core::os_sandbox::run_session_helper();
    // Playwright maps the test tenant to loopback. Keep the same Host and port
    // in the Rust driver without depending on the system or public wildcard DNS.
    if let Some(host) = std::env::args().nth(1) {
        let builder = reqwest::Client::builder()
            .no_proxy()
            .resolve(&host, ([127, 0, 0, 1], 0).into());
        linnex_core::http::init_client(builder)?;
    }
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    let waves = std::sync::Arc::new(LocalWaves::default());
    let stdin: Stdin = stdin_channel(waves.clone());
    // Трекер живёт между запросами: grace-окно self-bound волн измеряется через проходы pump'а.
    let mut tracker = PumpTracker::with_grace(pump_grace());
    while let Some(line) = runtime.block_on(next_line(&stdin)) {
        let request: Request = serde_json::from_str(&line)?;
        // Конверт ошибки типизирован: kind — машинная классификация для поверхности
        // (unauthorized → повторный вход), message — человекочитаемая диагностика.
        let reply = match runtime.block_on(handle(request, &stdin, &mut tracker, &waves)) {
            Ok(value) => json!({ "ok": value }),
            Err(err) => json!({ "error": { "kind": err.kind(), "message": err.to_string() } }),
        };
        emit(&reply)?;
    }
    Ok(())
}
