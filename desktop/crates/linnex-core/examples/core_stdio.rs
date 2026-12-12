//! Драйвер ядра для e2e окна (`tests/ui/desktop/harness.py`): JSON Lines на stdin/stdout.
//!
//! Мок `window.__TAURI__` пересылает сюда команды, которые в приложении исполняет Rust:
//! вход, сессию, рабочую папку, агентов, волны локальных инструментов и подхват волн
//! браузера. Ответ — одна строка JSON; во время волны строки `{"approval": ...}` и
//! `{"open_url": ...}` просят тест ответить решением карточки или открыть страницу входа.
//! Хранилище входа и настройки — файлы из `LINNEX_CREDENTIALS_FILE` и `LINNEX_CONFIG_DIR`.

use std::cell::{Cell, RefCell};
use std::io::{self, BufRead, Lines, StdinLock, Write};
use std::path::PathBuf;
use std::time::Duration;

use linnex_core::auth_store;
use linnex_core::contract::ClientToolCallSpec;
use linnex_core::file_transfer::FileTransferClient;
use linnex_core::login::{self, LoginError};
use linnex_core::permission::PermissionMode;
use linnex_core::platform_client::{PlatformApi, PlatformConnection};
use linnex_core::wave::{execute_wave, Approval, ApprovalDecision, ApprovalRequest, WaveHost};
use linnex_core::error::{CoreError, CoreResult};
use linnex_core::{prefs, routing};
use serde::Deserialize;
use serde_json::{json, Value};

type Stdin = RefCell<Lines<StdinLock<'static>>>;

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
    Workspace,
    SetWorkspace {
        path: PathBuf,
    },
    ListAgents,
    Wave {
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

fn next_line(stdin: &Stdin) -> CoreResult<Option<String>> {
    match stdin.borrow_mut().next() {
        Some(line) => line.map(Some).map_err(CoreError::from),
        None => Ok(None),
    }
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
        let line = next_line(self.stdin)
            .map_err(|err| err.to_string())?
            .ok_or("stdin closed while awaiting approval")?;
        let parsed: DecisionLine =
            serde_json::from_str(&line).map_err(|err| format!("decision line: {err}"))?;
        Ok(Approval::Decided(parsed.decision))
    }
}

async fn handle(request: Request, stdin: &Stdin) -> CoreResult<Value> {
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
        Request::Workspace => Ok(json!(prefs::workspace()?.map(|(info, _)| info))),
        Request::SetWorkspace { path } => Ok(json!(prefs::set_workspace(&path)?)),
        Request::ListAgents => {
            let agents = PlatformApi::new(PlatformConnection::stored()?)?
                .list_flows()
                .await?;
            Ok(json!(agents))
        }
        Request::Wave {
            flow_id,
            context_id,
            permission_mode,
            calls,
        } => {
            let session_id = format!("{flow_id}:{context_id}");
            let transfer =
                FileTransferClient::new(PlatformConnection::stored()?, flow_id, session_id)?;
            let workspace = prefs::workspace()?;
            let host = StdioHost {
                mode: Cell::new(permission_mode),
                stdin,
            };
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
            let workspace = prefs::workspace()?;
            let host = StdioHost {
                mode: Cell::new(permission_mode),
                stdin,
            };
            let dispatched = routing::dispatch_pending(
                &api,
                &host,
                workspace.as_ref().and_then(|(_, jail)| jail.as_ref()),
                &device_name,
            )
            .await?;
            Ok(json!({ "dispatched": dispatched, "permission_mode": host.mode.get() }))
        }
    }
}

fn main() -> CoreResult<()> {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    let stdin: Stdin = RefCell::new(io::stdin().lock().lines());
    while let Some(line) = next_line(&stdin)? {
        let request: Request = serde_json::from_str(&line)?;
        // Конверт ошибки типизирован: kind — машинная классификация для поверхности
        // (unauthorized → повторный вход), message — человекочитаемая диагностика.
        let reply = match runtime.block_on(handle(request, &stdin)) {
            Ok(value) => json!({ "ok": value }),
            Err(err) => json!({ "error": { "kind": err.kind(), "message": err.to_string() } }),
        };
        emit(&reply)?;
    }
    Ok(())
}
