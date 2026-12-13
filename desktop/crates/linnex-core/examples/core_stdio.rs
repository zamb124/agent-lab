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
use linnex_core::file_transfer::FileTransferClient;
use linnex_core::login::{self, LoginError};
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{PlatformApi, PlatformConnection};
use linnex_core::routing::PumpTracker;
use linnex_core::wave::{execute_wave, Approval, ApprovalDecision, ApprovalRequest, WaveHost};
use linnex_core::{prefs, routing};
use serde::Deserialize;
use serde_json::{json, Value};

/// Источник строк stdin: выделенный OS-поток перекачивает строки в канал — блокирующее
/// чтение не морозит async-исполнение, и approve может отменяться таймаутом, как в окне.
type Stdin = tokio::sync::Mutex<tokio::sync::mpsc::UnboundedReceiver<String>>;

fn stdin_channel() -> Stdin {
    let (tx, rx) = tokio::sync::mpsc::unbounded_channel::<String>();
    std::thread::spawn(move || {
        for line in io::stdin().lock().lines() {
            let Ok(line) = line else { return };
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
    SetWorkspace {
        project_id: Option<String>,
        path: PathBuf,
    },
    ListAgents,
    Wave {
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
    fn permission_mode(&self) -> PermissionMode {
        self.mode.get()
    }

    fn set_permission_mode(&self, mode: PermissionMode) {
        self.mode.set(mode);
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
                emit(&json!({ "approval_expired": { "tool_call_id": request.tool_call_id } }))
                    .map_err(|err| err.to_string())?;
                return Ok(Approval::Cancelled);
            }
        };
        let parsed: DecisionLine =
            serde_json::from_str(&line).map_err(|err| format!("decision line: {err}"))?;
        Ok(Approval::Decided(parsed.decision))
    }
}

async fn handle(request: Request, stdin: &Stdin, tracker: &mut PumpTracker) -> CoreResult<Value> {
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
        Request::Workspace { project_id } => Ok(json!(
            prefs::workspace(project_id.as_deref())?.map(|(info, _)| info)
        )),
        Request::SetWorkspace { path, project_id } => {
            Ok(json!(prefs::set_workspace(&path, project_id.as_deref())?))
        }
        Request::ListAgents => {
            let agents = PlatformApi::new(PlatformConnection::stored()?)?
                .list_flows()
                .await?;
            Ok(json!(agents))
        }
        Request::Wave {
            project_id,
            flow_id,
            context_id,
            permission_mode,
            calls,
        } => {
            let session_id = format!("{flow_id}:{context_id}");
            let transfer =
                FileTransferClient::new(PlatformConnection::stored()?, flow_id, session_id)?;
            let host = StdioHost {
                mode: Cell::new(permission_mode),
                stdin,
            };
            let workspace = prefs::workspace(project_id.as_deref())?;
            let results = execute_wave(
                &host,
                workspace.as_ref().and_then(|(_, jail)| jail.as_ref()),
                Some(&transfer),
                &calls,
            )
            .await;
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
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    let stdin: Stdin = stdin_channel();
    // Трекер живёт между запросами: grace-окно self-bound волн измеряется через проходы pump'а.
    let mut tracker = PumpTracker::with_grace(pump_grace());
    while let Some(line) = runtime.block_on(next_line(&stdin)) {
        let request: Request = serde_json::from_str(&line)?;
        // Конверт ошибки типизирован: kind — машинная классификация для поверхности
        // (unauthorized → повторный вход), message — человекочитаемая диагностика.
        let reply = match runtime.block_on(handle(request, &stdin, &mut tracker)) {
            Ok(value) => json!({ "ok": value }),
            Err(err) => json!({ "error": { "kind": err.kind(), "message": err.to_string() } }),
        };
        emit(&reply)?;
    }
    Ok(())
}
