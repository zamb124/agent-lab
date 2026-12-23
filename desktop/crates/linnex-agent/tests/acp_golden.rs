//! Golden-тесты протокола ACP: живой subprocess linnex-agent, точные JSON-RPC кадры.
//! Это reference-client уровня 1 матрицы тестирования — гарантирует корректность
//! для всех IDE разом (они говорят одним протоколом), без IDE на машине разработчика.

// Интеграционный тест: clippy.toml разрешает unwrap только в `#[cfg(test)]` модулях крейта.
#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::let_underscore_must_use
)]

use std::io::Write;
use std::process::{Command, Stdio};

/// Канон изоляции тестового агента: каждый spawn — отдельная машина пользователя.
/// Реестр сессий живёт в `LINNEX_CONFIG_DIR`, креды — в `LINNEX_CREDENTIALS_FILE`;
/// без per-spawn изоляции write-through одного теста перебивает биндинги другого
/// в общем файле (пойманная гонка CI: title «выполни» вместо «собери проект»),
/// а на машине разработчика тесты молча портят реальное состояние компаньона.
fn isolate_client_state(cmd: &mut Command, state_dir: &std::path::Path) {
    cmd.env("LINNEX_CONFIG_DIR", state_dir).env(
        "LINNEX_CREDENTIALS_FILE",
        state_dir.join("credentials.json"),
    );
}

/// State-dir, переживающий дочерний процесс: тестовый процесс короткий — leak допустим.
fn leaked_state_dir() -> std::path::PathBuf {
    let state = tempfile::tempdir().unwrap();
    let path = state.path().to_path_buf();
    std::mem::forget(state);
    path
}

/// Прогон JSON-RPC диалога через stdin/stdout бинаря с разбором кадров.
struct AcpHarness {
    child: std::process::Child,
    stdin: std::process::ChildStdin,
    stdout: std::io::BufReader<std::process::ChildStdout>,
}

impl AcpHarness {
    fn spawn() -> Self {
        Self::spawn_with_env(&[])
    }

    fn spawn_with_env(extra_env: &[(&str, String)]) -> Self {
        let bin = env!("CARGO_BIN_EXE_linnex-agent");
        // Изоляция от keychain машины разработчика: свежий state-dir — кредов
        // гарантированно нет, залогиненный компаньон не влияет на тесты; заодно
        // реестр сессий не пишется в реальный конфиг пользователя.
        let state = leaked_state_dir();
        let mut cmd = Command::new(bin);
        isolate_client_state(&mut cmd, &state);
        for (k, v) in extra_env {
            cmd.env(k, v);
        }
        let mut child = cmd
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("linnex-agent must spawn");
        let stdin = child.stdin.take().unwrap();
        let stdout = std::io::BufReader::new(child.stdout.take().unwrap());
        Self {
            child,
            stdin,
            stdout,
        }
    }

    fn send(&mut self, frame: &serde_json::Value) {
        let line = serde_json::to_string(frame).unwrap();
        self.stdin.write_all(line.as_bytes()).unwrap();
        self.stdin.write_all(b"\n").unwrap();
        self.stdin.flush().unwrap();
    }

    /// Читает кадры до ответа с нужным id; нотификации складывает отдельно.
    fn read_response(&mut self, id: u64) -> (serde_json::Value, Vec<serde_json::Value>) {
        use std::io::BufRead;
        let mut notifications = Vec::new();
        loop {
            let mut line = String::new();
            let n = self.stdout.read_line(&mut line).unwrap();
            assert!(n > 0, "agent closed stdout before response id={id}");
            let frame: serde_json::Value =
                serde_json::from_str(line.trim()).expect("valid JSON-RPC frame");
            if frame.get("id").and_then(|v| v.as_u64()) == Some(id) {
                return (frame, notifications);
            }
            notifications.push(frame);
        }
    }
}

impl Drop for AcpHarness {
    fn drop(&mut self) {
        let _ = self.child.kill();
    }
}

fn initialize_frame(id: u64) -> serde_json::Value {
    initialize_frame_with_fs(id, true)
}

/// Клиент без fs capabilities — IDE уровня Vim/минимальных клиентов:
/// единственный честный способ проверить jail fallback ветку гибрида.
fn initialize_frame_with_fs(id: u64, fs_capable: bool) -> serde_json::Value {
    serde_json::json!({
        "jsonrpc": "2.0",
        "id": id,
        "method": "initialize",
        "params": {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": { "readTextFile": fs_capable, "writeTextFile": fs_capable },
                "terminal": fs_capable
            },
            "clientInfo": { "name": "acp-golden-harness", "version": "0.1.0" }
        }
    })
}

#[test]
fn golden_initialize_handshake() {
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    let (resp, _) = h.read_response(1);
    assert_eq!(resp["jsonrpc"], "2.0");
    let result = &resp["result"];
    assert_eq!(result["protocolVersion"], 1, "agent must negotiate v1");
    assert_eq!(result["agentInfo"]["name"], "linnex-agent");
    assert!(
        result["agentCapabilities"].is_object(),
        "capabilities must be present"
    );
}

#[test]
fn golden_initialize_advertises_auth_methods() {
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    let (resp, _) = h.read_response(1);
    let methods = resp["result"]["authMethods"]
        .as_array()
        .expect("authMethods array must be present");
    assert!(
        methods.iter().any(|m| m["id"] == "browser"),
        "browser login method must be advertised, got: {methods:?}"
    );
}

#[test]
fn golden_initialize_without_credential_storage() {
    // A directory cannot be read as a credentials file. Discovery still works,
    // but a session must surface the error rather than silently logging out.
    let dir = tempfile::tempdir().unwrap();
    let mut h = AcpHarness::spawn_with_env(&[
        ("LINNEX_CREDENTIALS_FILE", dir.path().display().to_string()),
        ("LINNEX_API_KEY", String::new()),
    ]);
    h.send(&initialize_frame(1));
    let (resp, _) = h.read_response(1);
    assert_eq!(resp["result"]["authMethods"][0]["id"], "browser");
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 2, "method": "session/new",
        "params": { "cwd": dir.path(), "mcpServers": [] }
    }));
    let (resp, _) = h.read_response(2);
    assert_eq!(resp["error"]["code"], -32603);
    assert!(resp["result"].is_null());
}

#[test]
fn golden_missing_pin_requires_explicit_reset_before_send() {
    let state = tempfile::tempdir().unwrap();
    let cwd = tempfile::tempdir().unwrap();
    let pin = serde_json::json!({"provider":"openai","model":"gone"});
    let prefs = state.path().join("prefs.json");
    std::fs::write(&prefs, serde_json::json!({"llm_selection":pin}).to_string()).unwrap();
    let (port, requests) = spawn_full_mock_platform();
    let mut h = AcpHarness::spawn_with_env(&[
        (
            "LINNEX_CONFIG_DIR",
            state.path().to_string_lossy().into_owned(),
        ),
        ("LINNEX_HOST", format!("http://127.0.0.1:{port}")),
        ("LINNEX_API_KEY", "test-key".into()),
        ("NO_PROXY", "127.0.0.1,localhost".into()),
    ]);
    h.send(&initialize_frame(1));
    h.read_response(1);
    h.send(&serde_json::json!({
        "jsonrpc":"2.0", "id":2, "method":"session/new",
        "params":{"cwd":cwd.path(),"mcpServers":[]}
    }));
    let (opened, _) = h.read_response(2);
    let session = opened["result"]["sessionId"].as_str().unwrap();
    let model = |frame: &serde_json::Value| {
        let options = frame["result"]["configOptions"].as_array().unwrap();
        options.iter().find(|opt| opt["id"] == "model").unwrap()["currentValue"]
            .as_str()
            .unwrap()
            .to_owned()
    };
    assert_eq!(
        serde_json::from_str::<serde_json::Value>(&model(&opened)).unwrap(),
        pin
    );
    let prompt = |id| {
        serde_json::json!({
            "jsonrpc":"2.0", "id":id, "method":"session/prompt",
            "params":{"sessionId":session,"prompt":[{"type":"text","text":"ping"}]}
        })
    };
    h.send(&prompt(3));
    let (blocked, _) = h.read_response(3);
    assert_eq!(blocked["error"]["code"], -32602);
    assert!(blocked["error"]["data"]["reason"]
        .as_str()
        .unwrap()
        .contains("gone"));
    assert!(!requests.try_iter().any(|head| head.starts_with("POST ")));
    h.send(&serde_json::json!({
        "jsonrpc":"2.0", "id":4, "method":"session/set_config_option",
        "params":{"sessionId":session,"configId":"model","value":"null"}
    }));
    assert_eq!(model(&h.read_response(4).0), "null");
    let saved: serde_json::Value = serde_json::from_slice(&std::fs::read(prefs).unwrap()).unwrap();
    assert!(saved.get("llm_selection").is_none());
    h.send(&prompt(5));
    assert_eq!(h.read_response(5).0["result"]["stopReason"], "end_turn");
    assert_eq!(
        requests
            .try_iter()
            .filter(|head| head.starts_with("POST /flows/api/v1/lara-flow"))
            .count(),
        1
    );
}

#[test]
fn golden_prompt_without_credentials_returns_auth_required() {
    // Без кредов prompt обязан вернуть protocol-level ошибку -32000 — IDE показывает
    // нативную кнопку входа и вызывает authenticate. Текстовые заглушки в потоке —
    // нарушение контракта: клиент не сможет отличить их от ответа агента.
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    h.read_response(1);

    let dir = tempfile::tempdir().unwrap();
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "session/new",
        "params": { "cwd": dir.path().to_string_lossy(), "mcpServers": [] }
    }));
    let (resp, _) = h.read_response(2);
    let session_id = resp["result"]["sessionId"]
        .as_str()
        .expect("sessionId string")
        .to_string();

    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "session/prompt",
        "params": {
            "sessionId": session_id,
            "prompt": [{ "type": "text", "text": "ping" }]
        }
    }));
    let (resp, _) = h.read_response(3);
    assert_eq!(
        resp["error"]["code"].as_i64(),
        Some(-32000),
        "unauthenticated prompt must yield auth_required -32000, got: {resp}"
    );
}

#[test]
fn golden_malformed_method_returns_error_not_crash() {
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    h.read_response(1);
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 9,
        "method": "session/nonexistent_method",
        "params": {}
    }));
    let (resp, _) = h.read_response(9);
    assert!(
        resp["error"].is_object(),
        "unknown method must yield JSON-RPC error, got: {resp}"
    );
}
// ---------- Capstone: живая цепочка prompt → платформа → стрим ----------

fn lara_flow_page() -> String {
    serde_json::json!({
        "items": [{"flow_id": "lara-flow", "name": "Lara", "description": null, "hidden": false, "store_card_image_url": null}],
        "offset": 0, "limit": 200, "total": 1
    }).to_string()
}

/// Mock-платформа на tokio: discovery flows + A2A SSE стриминг.
/// Принимает несколько соединений (discovery, затем prompt).
fn spawn_full_mock_platform() -> (u16, std::sync::mpsc::Receiver<String>) {
    let (tx, rx) = std::sync::mpsc::channel::<String>();
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    std::thread::spawn(move || {
        rt.block_on(async move {
            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                let tx = tx.clone();
                tokio::spawn(async move {
                    use tokio::io::{AsyncReadExt, AsyncWriteExt};
                    let mut buf = vec![0u8; 16384];
                    let n = socket.read(&mut buf).await.unwrap_or(0);
                    if n == 0 { return; }
                    let head = String::from_utf8_lossy(&buf[..n]).to_string();
                    let _ = tx.send(head.clone());
                    let first_line = head.lines().next().unwrap_or("").to_string();
                    let (status, body) = if first_line.contains("/flows/api/v1/flows") {
                        ("200 OK", lara_flow_page())
                    } else if first_line.contains("/flows/api/v1/lara-flow") {
                        let frames = [
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}}),
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"task-1","contextId":"ctx-1","artifact":{"parts":[{"kind":"text","text":"Ответ платформы"}]}}}}),
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
                        ];
                        let sse: String = frames.iter().map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap())).collect();
                        ("200 OK", sse)
                    } else if let Some(body) = mock_registry_body(&first_line) {
                        ("200 OK", body)
                    } else {
                        ("404 Not Found", "not found".to_string())
                    };
                    let response = format!(
                        "HTTP/1.1 {}\r\ncontent-type: text/event-stream\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                        status, body.len(), body
                    );
                    socket.write_all(response.as_bytes()).await.ok();
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                });
            }
        });
    });
    (port, rx)
}

#[test]
fn golden_live_platform_roundtrip_streams_to_ide() {
    // ВАЖНО: proxy не должен уводить loopback — в тесте имитируем честное prod-поведение
    // (клиент агента env-proxy-aware, но loopback-мок требует прямого соединения).
    let (port, _rx) = spawn_full_mock_platform();
    let dir = tempfile::tempdir().unwrap();
    let cwd = dir.path().to_path_buf();
    std::mem::forget(dir);
    // Инвариантное boot-рукопожатие harness'а: initialize → session/new → prompt —
    // после него остаются только кадры логики сценария.
    let mut h = start_cancel_harness(port, &cwd, false);

    use std::io::BufRead;
    let mut saw_platform_text = false;
    let mut prompt_answered = false;
    let mut frames_read = 0;
    while frames_read < 60 && !prompt_answered {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = serde_json::to_string(&frame).unwrap_or_default();
            if update.contains("Ответ платформы") {
                saw_platform_text = true;
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_answered = true;
            assert_eq!(frame["result"]["stopReason"], "end_turn");
        }
    }
    assert!(prompt_answered, "prompt must complete within frame budget");
    assert!(
        saw_platform_text,
        "IDE must receive platform response text as stream"
    );
}

// ---------- Capstone фазы 3: client-tools wave → permission → исполнение в jail ----------

/// Каталог моделей пуст: сессия создаётся, пикер показывает модель компании.
fn mock_registry_body(request_line: &str) -> Option<String> {
    if request_line.contains("/registry/providers/values?capability=llm_chat&include_models=true") {
        Some(r#"{"items":[]}"#.to_string())
    } else {
        None
    }
}

/// Pending-ответ контракта `ClientToolPendingItem`: у вызова есть `node_id`, у записи — владелец.
fn pending_wave(mut calls: serde_json::Value) -> serde_json::Value {
    if let Some(items) = calls.as_array_mut() {
        for call in items {
            if let Some(object) = call.as_object_mut() {
                object
                    .entry("node_id")
                    .or_insert_with(|| serde_json::json!("main"));
            }
        }
    }
    serde_json::json!({
        "items": [{
            "record": {
                "task_id": "task-1",
                "context_id": "ctx-1",
                "session_id": "s-1",
                "flow_id": "lara-flow",
                "user_id": "user-1",
                "company_id": "company-1",
                "device_name": linnex_core::device::device_name(),
                "calls": calls,
                "created_at": "2026-01-01T00:00:00Z"
            },
            "claimed_by": null
        }]
    })
}

/// Mock-платформа с припаркованной client-tools волной: первый prompt отвечает
/// input-required, pending отдаёт волну с local_write, после результатов — completed.
fn spawn_wave_mock_platform(wave_path: &std::path::Path) -> u16 {
    spawn_wave_mock_with_calls(
        wave_path,
        serde_json::json!([{ "tool_call_id": "tc-1", "name": "local_write", "arguments": {
            "path": "wave-created.txt", "content": "wave-executed"
        } }]),
    )
}

/// Тот же мок с произвольным составом вызовов волны — сценарии shell/terminal.
fn spawn_wave_mock_with_calls(wave_path: &std::path::Path, calls: serde_json::Value) -> u16 {
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    let target = wave_path.join("wave-created.txt");
    let claimed = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    std::thread::spawn(move || {
        rt.block_on(async move {
            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                let target = target.clone();
                let claimed = claimed.clone();
                let calls = calls.clone();
                tokio::spawn(async move {
                    use tokio::io::{AsyncReadExt, AsyncWriteExt};
                    let mut buf = vec![0u8; 32768];
                    let n = socket.read(&mut buf).await.unwrap_or(0);
                    if n == 0 { return; }
                    let head = String::from_utf8_lossy(&buf[..n]).to_string();
                    let first_line = head.lines().next().unwrap_or("").to_string();
                    let _ = &target;
                    let (status, body) = if first_line.contains("/client-tools/pending") && claimed.load(std::sync::atomic::Ordering::SeqCst) {
                        ("200 OK", serde_json::json!({"items": []}).to_string())
                    } else if first_line.contains("/client-tools/pending") {
                        ("200 OK", pending_wave(calls.clone()).to_string())
                    } else if first_line.contains("/client-tools/claim") {
                        claimed.store(true, std::sync::atomic::Ordering::SeqCst);
                        ("200 OK", serde_json::json!({"granted": true, "project_id": null}).to_string())
                    } else if first_line.contains("/flows/api/v1/flows") {
                        ("200 OK", lara_flow_page())
                    } else if first_line.contains("/flows/api/v1/lara-flow") {
                        let frames = if head.contains("client-tool-results") {
                            // Результаты прибыли — волна завершается.
                            vec![
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"task-1","contextId":"ctx-1","artifact":{"parts":[{"kind":"text","text":"Файл создан на вашем компьютере"}]}}}}),
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
                            ]
                        } else {
                            vec![
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}}),
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"input-required"}}}}),
                            ]
                        };
                        let sse: String = frames.iter().map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap())).collect();
                        ("200 OK", sse)
                    } else if let Some(body) = mock_registry_body(&first_line) {
                        ("200 OK", body)
                    } else {
                        ("404 Not Found", "not found".to_string())
                    };
                    let response = format!(
                        "HTTP/1.1 {}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                        status, body.len(), body
                    );
                    socket.write_all(response.as_bytes()).await.ok();
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                });
            }
        });
    });
    port
}

#[test]
fn golden_client_tools_wave_executed_in_jail_with_permission() {
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_wave_mock_platform(workspace.path());
    // Клиент без fs capabilities: исполнение обязано уйти в jail ядра.
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut permission_requested = false;
    let mut continuation_streamed = false;
    let mut prompt_done = false;
    let mut frames_read = 0;
    while frames_read < 120 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };

        // Отвечаем на permission-запросы как IDE: разрешаем однократно.
        if frame["method"] == "session/request_permission" {
            permission_requested = true;
            let id = frame["id"].clone();
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame["method"] == "session/update" {
            let update = serde_json::to_string(&frame).unwrap_or_default();
            if update.contains("Файл создан") {
                continuation_streamed = true;
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(
        permission_requested,
        "IDE must receive session/request_permission for local_write"
    );
    assert!(
        workspace.path().join("wave-created.txt").exists(),
        "wave must execute in jail: file created in workspace cwd"
    );
    assert_eq!(
        std::fs::read_to_string(workspace.path().join("wave-created.txt")).unwrap(),
        "wave-executed"
    );
    assert!(
        continuation_streamed,
        "wave continuation must stream into IDE"
    );
}

/// Гибридное исполнение: когда IDE объявляет fs.write — local_write делегируется
/// в редактор (нативные diff), а НЕ в jail. Harness исполняет роль файловой системы
/// IDE: файл на диске появляться НЕ должен, но платформа получает успешный результат.
#[test]
fn golden_hybrid_write_delegates_to_ide_when_capable() {
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_wave_mock_platform(workspace.path());
    // IDE с fs-capability: write обязан делегироваться в редактор.
    let mut h = start_cancel_harness(port, workspace.path(), true);

    use std::io::BufRead;
    let mut ide_write_received = false;
    let mut prompt_done = false;
    let mut frames_read = 0;

    while frames_read < 120 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };

        // Отвечаем как IDE на все клиентские запросы агента.
        if frame["method"] == "session/request_permission" {
            let id = frame["id"].clone();
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame["method"] == "fs/write_text_file" {
            ide_write_received = true;
            // Контракт: путь абсолютный внутри workspace проекта, контент из вызова.
            assert!(
                frame["params"]["path"]
                    .as_str()
                    .unwrap_or("")
                    .contains("wave-created.txt"),
                "IDE write must carry resolved workspace path: {frame}"
            );
            assert_eq!(frame["params"]["content"], "wave-executed");
            let id = frame["id"].clone();
            h.send(&serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": {} }));
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(
        ide_write_received,
        "write must be delegated to IDE when fs capability is on"
    );
    // Ключевой инвариант гибрида: исполнитель — IDE, jail файл НЕ создаёт.
    assert!(
        !workspace.path().join("wave-created.txt").exists(),
        "jail must NOT write when IDE executes — single executor semantics"
    );
}

/// Даже при terminal=true редактор не должен исполнять команду вне профиля ядра.
fn shell_frame(h: &mut CancelHarness) -> serde_json::Value {
    use std::io::BufRead;
    let mut line = String::new();
    assert_ne!(h.stdout.read_line(&mut line).unwrap(), 0);
    let frame: serde_json::Value = serde_json::from_str(&line).unwrap();
    let method = frame["method"].as_str().unwrap_or("");
    assert!(
        !method.starts_with("terminal/"),
        "unexpected IDE execution: {method}"
    );
    frame
}

fn approve_shell(h: &mut CancelHarness) {
    for _ in 0..140 {
        let frame = shell_frame(h);
        if frame["method"] == "session/request_permission" {
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": frame["id"],
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            return;
        }
        assert!(!frame["method"].is_null(), "missing approval: {frame}");
    }
    panic!("no approval")
}

fn finish_shell(h: &mut CancelHarness, reason: &str) -> String {
    let mut notifications = String::new();
    for _ in 0..140 {
        let frame = shell_frame(h);
        assert_ne!(
            frame["method"], "session/request_permission",
            "repeat approval"
        );
        if frame["method"].is_null() && frame["id"] == 3 {
            assert_eq!(frame["result"]["stopReason"], reason, "{frame}");
            return notifications;
        }
        notifications.push_str(&frame.to_string());
    }
    panic!("shell prompt did not complete")
}

fn wait_for_start(workspace: &std::path::Path) {
    use std::time::{Duration, Instant};
    let deadline = Instant::now() + Duration::from_secs(8);
    while !workspace
        .join("started.txt")
        .metadata()
        .is_ok_and(|f| f.len() > 0)
    {
        assert!(Instant::now() < deadline, "command did not start");
        std::thread::sleep(Duration::from_millis(10));
    }
}

fn shell_wave(command: &str, read_only: bool, timeout_seconds: u64, cancel: bool) -> String {
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([{ "tool_call_id": "tc-sh", "name": "local_shell", "arguments": {
        "command": command, "timeout_seconds": timeout_seconds, "read_only": read_only
    } }]);
    let (port, commits, _) = spawn_wave_mock_recording([calls]);
    let mut h = start_cancel_harness(port, workspace.path(), true);
    approve_shell(&mut h);
    if cancel {
        wait_for_start(workspace.path());
        let started = std::time::Instant::now();
        h.send_cancel();
        let notices = finish_shell(&mut h, "cancelled");
        assert!(!notices.contains("из-за сна"));
        assert!(started.elapsed() < std::time::Duration::from_secs(5));
    } else {
        finish_shell(&mut h, "end_turn");
    }
    assert!(!workspace.path().join("blocked.txt").exists());
    let bodies = commits.lock().unwrap();
    assert_eq!(bodies.len(), 1);
    bodies[0].split_once("\r\n\r\n").unwrap().1.to_owned()
}

#[test]
fn golden_ide_redelivery_after_restart_preserves_result_and_folder() {
    let state = tempfile::tempdir().unwrap();
    let original = tempfile::tempdir().unwrap();
    let other = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([{ "tool_call_id":"write-once", "name":"local_shell",
        "arguments":{"command":"echo effect >> marker.txt; echo receipt-ok", "timeout_seconds":10, "read_only":false}
    }]);
    let (port, commits, _) = spawn_wave_mock_recording([calls]);
    let deliver =
        |cwd: &std::path::Path| start_prompt(spawn_agent_in(port, state.path()), cwd, true);
    let mut first = deliver(original.path());
    approve_shell(&mut first);
    finish_shell(&mut first, "end_turn");
    drop(first);
    let marker = original.path().join("marker.txt");
    let once = std::fs::read(&marker).unwrap();
    assert!(!once.is_empty());
    finish_shell(&mut deliver(original.path()), "end_turn");
    assert_eq!(std::fs::read(marker).unwrap(), once);
    std::fs::rename(original.path(), other.path().join("old")).unwrap();
    std::fs::create_dir(original.path()).unwrap();
    let replaced = finish_shell(&mut deliver(original.path()), "cancelled");
    assert!(replaced.contains("Не удалось подтвердить результат"));
    assert!(!original.path().join("marker.txt").exists());
    let notice = finish_shell(&mut deliver(other.path()), "cancelled");
    assert!(notice.contains("Не удалось подтвердить результат"));
    assert!(!other.path().join("marker.txt").exists());
    let requests = commits.lock().unwrap();
    assert_eq!(requests.len(), 4);
    let params = |request: &str| {
        let body: serde_json::Value =
            serde_json::from_str(request.split_once("\r\n\r\n").unwrap().1).unwrap();
        assert_eq!(
            body["params"]["metadata"]["device_name"],
            linnex_core::device::device_name()
        );
        assert!(body["params"]["metadata"]
            .get("workspace_revision")
            .is_none());
        body["params"]["message"]["parts"][0]["data"].clone()
    };
    let initial = params(&requests[0]);
    let replay = params(&requests[1]);
    assert_ne!(initial["lease"]["lease_id"], replay["lease"]["lease_id"]);
    assert!(initial["results"][0]["output"]
        .as_str()
        .unwrap()
        .contains("receipt-ok"));
    assert_eq!(initial["results"], replay["results"]);
    for request in &requests[2..] {
        assert!(!request.contains("receipt-ok"));
        assert!(request.contains("workspace changed"));
    }
}

fn load_ide_history(port: u16, state: &std::path::Path, root: &std::path::Path) -> String {
    let _guard = lock_creds_env();
    let mut updates = String::new();
    let mut h = booted_agent(port, state);
    h.send(&serde_json::json!({
        "jsonrpc":"2.0", "id":6, "method":"session/load",
        "params":{"sessionId":"lara-flow:ctx-1","cwd":root,"mcpServers":[]}
    }));
    for _ in 0..80 {
        let frame = shell_frame(&mut h);
        assert_ne!(frame["method"], "session/request_permission");
        if frame["method"].is_null() && frame["id"] == 6 {
            assert!(frame["result"].is_object(), "{frame}");
            return updates;
        }
        updates.push_str(&frame.to_string());
    }
    panic!("history did not load");
}

#[test]
fn golden_ide_load_only_delivers_complete_results_to_the_original_directory() {
    let state = tempfile::tempdir().unwrap();
    let project = tempfile::tempdir().unwrap();
    let root = project.path().join("project");
    let backup = project.path().join("backup");
    std::fs::create_dir(&root).unwrap();
    let calls = serde_json::json!([{ "tool_call_id":"once", "name":"local_shell",
        "arguments":{"command":"echo effect >> marker.txt; echo result-ok", "timeout_seconds":10, "read_only":false}
    }]);
    let (port, commits, _) = spawn_wave_mock_recording([calls]);
    let load = || load_ide_history(port, state.path(), &root);
    load();
    assert!(commits.lock().unwrap().is_empty());
    assert!(!root.join("marker.txt").exists());
    let mut h = start_prompt(spawn_agent_in(port, state.path()), &root, true);
    approve_shell(&mut h);
    finish_shell(&mut h, "end_turn");
    drop(h);
    let once = std::fs::read(root.join("marker.txt")).unwrap();
    assert_eq!(commits.lock().unwrap().len(), 1);
    std::fs::rename(&root, &backup).unwrap();
    std::fs::create_dir(&root).unwrap();
    assert!(load().contains("исходной папке проекта"));
    assert_eq!(commits.lock().unwrap().len(), 1);
    assert!(!root.join("marker.txt").exists());
    std::fs::remove_dir(&root).unwrap();
    std::fs::rename(&backup, &root).unwrap();
    load();
    assert_eq!(std::fs::read(root.join("marker.txt")).unwrap(), once);
    let requests = commits.lock().unwrap();
    assert_eq!(requests.len(), 2);
    assert!(requests[1].contains("result-ok"));
}

#[test]
fn golden_ide_crash_during_shell_blocks_replay_and_follow_up() {
    let state = tempfile::tempdir().unwrap();
    let workspace = tempfile::tempdir().unwrap();
    let cwd = workspace.path();
    #[cfg(unix)]
    let command = "echo start >> started.txt; sleep 2; echo late >> started.txt";
    #[cfg(windows)]
    let command = "echo start >> started.txt; Start-Sleep -Seconds 2; echo late >> started.txt";
    let calls = serde_json::json!([
        {"tool_call_id":"first","name":"local_shell","arguments":{"command":command,"timeout_seconds":10,"read_only":false}},
        {"tool_call_id":"next","name":"local_shell","arguments":{"command":"echo wrong > blocked.txt","timeout_seconds":10,"read_only":false}}
    ]);
    let (port, commits, _) = spawn_wave_mock_recording([calls]);
    let deliver = || start_prompt(spawn_agent_in(port, state.path()), cwd, true);
    let mut first = deliver();
    approve_shell(&mut first);
    wait_for_start(cwd);
    first.child.kill().unwrap();
    first.child.wait().unwrap();
    let marker = cwd.join("started.txt");
    let once = std::fs::read(&marker).unwrap();
    let warning = load_ide_history(port, state.path(), cwd);
    assert!(
        warning.contains("Нет подтверждённого результата"),
        "{warning}"
    );
    assert!(commits.lock().unwrap().is_empty());
    let notice = finish_shell(&mut deliver(), "cancelled");
    assert!(notice.contains("Не удалось подтвердить результат"));
    std::thread::sleep(std::time::Duration::from_millis(2300));
    assert_eq!(std::fs::read(marker).unwrap(), once);
    assert!(!cwd.join("blocked.txt").exists());
    let requests = commits.lock().unwrap();
    assert_eq!(requests.len(), 1);
    assert!(requests[0].contains("local action already started"));
    assert!(requests[0].contains("cancelled"));
}

/// Останавливаем только процесс агента. Внешняя команда и системные часы идут дальше.
#[cfg(unix)]
#[test]
fn golden_ide_resume_after_observation_gap_explains_stop() {
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([{ "tool_call_id":"paused", "name":"local_shell",
        "arguments":{"command":"echo start > started.txt; sleep 8; echo late > blocked.txt",
            "timeout_seconds":15,"read_only":false}
    }]);
    let (port, commits, _) = spawn_wave_mock_recording([calls]);
    let state = tempfile::tempdir().unwrap();
    let deliver = || start_prompt(spawn_agent_in(port, state.path()), workspace.path(), true);
    let mut h = deliver();
    approve_shell(&mut h);
    wait_for_start(workspace.path());
    let pid = h.child.id().to_string();
    let signal = |name: &str| {
        assert!(Command::new("sh")
            .args(["-c", r#"kill "$1" "$2""#, "signal", name, &pid])
            .status()
            .unwrap()
            .success());
    };
    signal("-STOP");
    std::thread::sleep(std::time::Duration::from_millis(5500));
    signal("-CONT");
    let notice = finish_shell(&mut h, "cancelled");
    assert!(
        notice.contains("из-за сна компьютера или длительной паузы"),
        "{notice}"
    );
    assert!(commits.lock().unwrap().is_empty());
    drop(h);
    finish_shell(&mut deliver(), "end_turn");
    let requests = commits.lock().unwrap();
    assert_eq!(requests.len(), 1);
    assert!(requests[0].contains("cancelled"));
    drop(requests);
    std::thread::sleep(std::time::Duration::from_millis(2800));
    assert!(!workspace.path().join("blocked.txt").exists());
}

#[test]
fn golden_hybrid_shell_filters_agent_environment() {
    #[cfg(unix)]
    let command = r#"if [ -n "$LINNEX_API_KEY$LINNEX_HOST$LINNEX_CREDENTIALS_FILE" ]; then exit 13; fi; echo shell-ok"#;
    #[cfg(windows)]
    let command = "if ($env:LINNEX_API_KEY -or $env:LINNEX_HOST -or $env:LINNEX_CREDENTIALS_FILE) { exit 13 }; echo shell-ok";
    let result = shell_wave(command, false, 10, false);
    assert!(
        result.contains("shell-ok") && result.contains("[exit 0]"),
        "{result}"
    );
}

#[cfg(unix)]
#[test]
fn golden_hybrid_shell_respects_read_only() {
    let result = shell_wave("echo attempt > blocked.txt", true, 10, false);
    assert!(
        result.contains("[exit ") && !result.contains("[exit 0]"),
        "{result}"
    );
}

#[test]
fn golden_hybrid_shell_timeout_kills_process() {
    #[cfg(unix)]
    let command = "sleep 10";
    #[cfg(windows)]
    let command = "Start-Sleep -Seconds 10";
    let result = shell_wave(command, false, 1, false);
    assert!(result.contains("[timeout 1s"), "{result}");
}

#[test]
fn golden_cancel_during_shell_execution() {
    #[cfg(unix)]
    let command = "echo partial-output; echo started > started.txt; sleep 12";
    #[cfg(windows)]
    let command = "echo partial-output; echo started > started.txt; Start-Sleep -Seconds 12";
    let result = shell_wave(command, false, 20, true);
    assert!(
        result.contains("cancelled") && !result.contains("partial-output"),
        "{result}"
    );
}

#[test]
fn golden_session_new_advertises_modes() {
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    h.read_response(1);

    let dir = tempfile::tempdir().unwrap();
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "session/new",
        "params": { "cwd": dir.path().to_string_lossy(), "mcpServers": [] }
    }));
    let (resp, _) = h.read_response(2);
    let modes = &resp["result"]["modes"];
    assert!(
        modes.is_object(),
        "session/new must advertise modes for native IDE picker, got: {resp}"
    );
    assert_eq!(modes["currentModeId"], "ask", "default mode is ask");
    let ids: Vec<&str> = modes["availableModes"]
        .as_array()
        .expect("availableModes array")
        .iter()
        .filter_map(|m| m["id"].as_str())
        .collect();
    assert_eq!(
        ids,
        vec!["ask", "auto_edit", "allow_all"],
        "mode ids must be exact parity projection of core PermissionMode"
    );
}

#[test]
fn golden_set_mode_roundtrip_and_invalid_rejected() {
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    h.read_response(1);

    let dir = tempfile::tempdir().unwrap();
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "session/new",
        "params": { "cwd": dir.path().to_string_lossy(), "mcpServers": [] }
    }));
    let (resp, _) = h.read_response(2);
    let session_id = resp["result"]["sessionId"].as_str().unwrap().to_string();

    // Валидный режим принимается.
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "session/set_mode",
        "params": { "sessionId": session_id, "modeId": "allow_all" }
    }));
    let (resp, _) = h.read_response(3);
    assert!(
        resp["error"].is_null() || !resp["error"].is_object(),
        "valid set_mode must succeed, got: {resp}"
    );

    // Невалидный — protocol-level ошибка со списком доступных, а не паника.
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "session/set_mode",
        "params": { "sessionId": session_id, "modeId": "yolo" }
    }));
    let (resp, _) = h.read_response(4);
    assert!(
        resp["error"].is_object(),
        "unknown mode must yield error, got: {resp}"
    );
    let err = serde_json::to_string(&resp["error"]).unwrap_or_default();
    assert!(
        err.contains("available"),
        "error must name available modes for the IDE, got: {err}"
    );

    // Несуществующая сессия — тоже честная ошибка, а не молчаливый no-op.
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 5,
        "method": "session/set_mode",
        "params": { "sessionId": "session-does-not-exist", "modeId": "ask" }
    }));
    let (resp, _) = h.read_response(5);
    assert!(
        resp["error"].is_object(),
        "unknown session must yield error, got: {resp}"
    );
}

/// Общий прогон wave-сценария под управлением режима: возвращает факты —
/// запрашивалось ли разрешение, создан ли файл, пришло ли уведомление о смене режима.
struct WaveModeRun {
    permission_requested: bool,
    mode_update_notification: bool,
    prompt_done: bool,
}

fn run_wave_with_mode(
    workspace: &std::path::Path,
    set_mode_before_prompt: Option<&str>,
    permission_answer: &str,
) -> WaveModeRun {
    let port = spawn_wave_mock_platform(workspace);
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let state = leaked_state_dir();
    let mut cmd = Command::new(bin);
    isolate_client_state(&mut cmd, &state);
    let mut child = cmd
        .env("LINNEX_HOST", format!("http://127.0.0.1:{port}"))
        .env("LINNEX_API_KEY", "test-key")
        .env("NO_PROXY", "127.0.0.1,localhost")
        .env("no_proxy", "127.0.0.1,localhost")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("linnex-agent must spawn");
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = std::io::BufReader::new(child.stdout.take().unwrap());

    let mut send = |frame: serde_json::Value| {
        let line = serde_json::to_string(&frame).unwrap();
        stdin.write_all(line.as_bytes()).unwrap();
        stdin.write_all(b"\n").unwrap();
        stdin.flush().unwrap();
    };

    use std::io::BufRead;
    let mut permission_requested = false;
    let mut mode_update_notification = false;
    let mut prompt_done = false;
    let mut sent_session = false;
    let mut sent_mode = set_mode_before_prompt.is_none();
    let mut sent_prompt = false;
    let mut frames_read = 0;
    let cwd = workspace.to_string_lossy().to_string();
    let mut session_id = String::new();

    // Клиент без fs capabilities: исполнение в jail, разрешения — через permission flow.
    send(initialize_frame_with_fs(1, false));
    while frames_read < 120 && !prompt_done {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };

        if frame["method"] == "session/request_permission" {
            permission_requested = true;
            let id = frame["id"].clone();
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": permission_answer } }
            }));
            continue;
        }
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            if update["sessionUpdate"] == "current_mode_update" {
                mode_update_notification = true;
            }
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(1) && !sent_session {
            sent_session = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 2, "method": "session/new",
                "params": { "cwd": cwd, "mcpServers": [] }
            }));
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(2) {
            session_id = frame["result"]["sessionId"]
                .as_str()
                .unwrap_or("")
                .to_string();
            if !sent_mode {
                sent_mode = true;
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": 4, "method": "session/set_mode",
                    "params": { "sessionId": session_id, "modeId": set_mode_before_prompt.unwrap() }
                }));
                continue;
            }
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(4) && !sent_prompt {
            sent_prompt = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "выполни" }] }
            }));
            continue;
        }
        // Когда режим не задаётся — prompt идёт сразу после session/new.
        if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && sent_mode && !sent_prompt {
            sent_prompt = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "выполни" }] }
            }));
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    let _ = child.kill();
    let _ = child.wait();
    WaveModeRun {
        permission_requested,
        mode_update_notification,
        prompt_done,
    }
}

#[test]
fn golden_allow_all_mode_skips_wave_permissions() {
    // allow_all — контракт «не спрашивать ничего»: волна исполняется без единого
    // permission-запроса, файл появляется в jail. Это режим Claude Code --dangerously-skip-permissions,
    // но per-session и нативно переключаемый в IDE.
    let workspace = tempfile::tempdir().unwrap();
    let run = run_wave_with_mode(workspace.path(), Some("allow_all"), "allow_once");
    assert!(run.prompt_done, "prompt must complete in allow_all mode");
    assert!(
        !run.permission_requested,
        "allow_all mode must NOT ask permissions at all"
    );
    assert!(
        workspace.path().join("wave-created.txt").exists(),
        "wave file must still be written — mode gates confirmations, not execution"
    );
}

#[test]
fn golden_ask_mode_still_requires_permission_baseline() {
    // Контрольный базлайн: без смены режима поведение фазы 3 неизменно —
    // волна спрашивает разрешение и исполняется после allow_once.
    let workspace = tempfile::tempdir().unwrap();
    let run = run_wave_with_mode(workspace.path(), None, "allow_once");
    assert!(run.prompt_done, "prompt must complete in ask mode");
    assert!(run.permission_requested, "ask mode must request permission");
    assert!(workspace.path().join("wave-created.txt").exists());
}

#[test]
fn golden_allow_always_flips_mode_and_notifies_ide() {
    // allow_always в permission-карточке — переход сессии в allow_all:
    // IDE получает нативную current_mode_update нотификацию и обновляет индикатор.
    let workspace = tempfile::tempdir().unwrap();
    let run = run_wave_with_mode(workspace.path(), None, "allow_always");
    assert!(run.prompt_done, "prompt must complete after allow_always");
    assert!(
        run.permission_requested,
        "first call in ask mode must still ask"
    );
    assert!(
        run.mode_update_notification,
        "allow_always flip must emit current_mode_update so IDE refreshes its mode indicator"
    );
    assert!(workspace.path().join("wave-created.txt").exists());
}

#[test]
fn golden_config_options_advertised_and_v2_set_roundtrip() {
    // Forward-compat: v2-механизм configOptions рекламируется рядом с legacy modes,
    // запись через session/set_config_option валидируется тем же резолвером.
    let mut h = AcpHarness::spawn();
    h.send(&initialize_frame(1));
    h.read_response(1);

    let dir = tempfile::tempdir().unwrap();
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "session/new",
        "params": { "cwd": dir.path().to_string_lossy(), "mcpServers": [] }
    }));
    let (resp, _) = h.read_response(2);
    let options = resp["result"]["configOptions"]
        .as_array()
        .expect("configOptions must be advertised for v2 clients");
    let mode_opt = options
        .iter()
        .find(|o| o["id"] == "mode")
        .expect("mode config option must exist");
    assert_eq!(mode_opt["type"], "select", "mode is a select config option");
    assert_eq!(mode_opt["currentValue"], "ask");
    let values: Vec<&str> = mode_opt["options"]
        .as_array()
        .expect("select options array")
        .iter()
        .filter_map(|o| o["value"].as_str())
        .collect();
    assert_eq!(values, vec!["ask", "auto_edit", "allow_all"]);
    let session_id = resp["result"]["sessionId"].as_str().unwrap().to_string();

    // v2-путь записи: ответ несёт полное состояние опций с новым значением (контракт протокола).
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "session/set_config_option",
        "params": { "sessionId": session_id, "configId": "mode", "value": "allow_all" }
    }));
    let (resp, _) = h.read_response(3);
    let updated = &resp["result"]["configOptions"];
    assert!(
        updated
            .as_array()
            .map(|a| a
                .iter()
                .any(|o| o["id"] == "mode" && o["currentValue"] == "allow_all"))
            .unwrap_or(false),
        "set_config_option response must carry updated full state, got: {resp}"
    );

    // Неизвестная опция — честная ошибка со списком доступных.
    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "session/set_config_option",
        "params": { "sessionId": session_id, "configId": "turbo", "value": "x" }
    }));
    let (resp, _) = h.read_response(4);
    assert!(
        resp["error"].is_object(),
        "unknown config option must error, got: {resp}"
    );
}

#[test]
fn golden_mid_turn_mode_switch_applies_from_next_tool_call() {
    // Явная семантика протокола: смена режима mid-turn действует со СЛЕДУЮЩЕГО tool call.
    // Волна из двух пишущих вызовов: первый спрашивает (ask), до ответа на permission
    // переключаем режим в allow_all — второй вызов исполняется уже без вопроса.
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([
        { "tool_call_id": "tc-1", "name": "local_write", "arguments": { "path": "wave-created.txt", "content": "first" } },
        { "tool_call_id": "tc-2", "name": "local_write", "arguments": { "path": "second.txt", "content": "second" } }
    ]);
    let port = spawn_wave_mock_with_calls(workspace.path(), calls);
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut permission_count = 0;
    let mut mode_switch_sent = false;
    let mut mode_switch_confirmed = false;
    let mut prompt_done = false;
    let mut frames_read = 0;
    let mut pending_permission: Option<serde_json::Value> = None;

    while frames_read < 140 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };

        if frame["method"] == "session/request_permission" {
            permission_count += 1;
            if !mode_switch_sent {
                // Mid-turn переключение: шлём set_mode ДО ответа на permission и ждём
                // его подтверждения — детерминированный порядок записи в ячейку.
                mode_switch_sent = true;
                pending_permission = Some(frame["id"].clone());
                h.send(&serde_json::json!({
                    "jsonrpc": "2.0", "id": 5, "method": "session/set_mode",
                    "params": { "sessionId": h.session_id, "modeId": "allow_all" }
                }));
                continue;
            }
            // Permission для второго вызова — нарушение семантики: allow_all уже активен.
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": frame["id"],
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(5) {
            // Режим записан — теперь отвечаем на первый permission.
            mode_switch_confirmed = true;
            if let Some(perm_id) = pending_permission.take() {
                h.send(&serde_json::json!({
                    "jsonrpc": "2.0", "id": perm_id,
                    "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
                }));
            }
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(
        mode_switch_confirmed,
        "mid-turn set_mode must be processed during wave"
    );
    assert_eq!(
        permission_count, 1,
        "exactly the first call must ask — second call executes under allow_all from mid-turn switch"
    );
    assert!(
        workspace.path().join("wave-created.txt").exists(),
        "first file written"
    );
    assert!(
        workspace.path().join("second.txt").exists(),
        "second file written without asking"
    );
}

#[test]
fn golden_permission_card_carries_native_diff_preview() {
    // Diff preview — уровень лучших coding-агентов: карточка разрешения для write/edit
    // несёт oldText/newText, IDE рисует нативный diff. Для существующего файла — оба поля,
    // для нового — только newText (oldText отсутствует по контракту).
    let workspace = tempfile::tempdir().unwrap();
    std::fs::write(workspace.path().join("existing.txt"), "line-old\n").unwrap();
    let calls = serde_json::json!([
        { "tool_call_id": "tc-edit", "name": "local_write", "arguments": {
            "path": "existing.txt", "content": "line-new\n" } },
        { "tool_call_id": "tc-new", "name": "local_write", "arguments": {
            "path": "wave-created.txt", "content": "fresh\n" } }
    ]);
    let port = spawn_wave_mock_with_calls(workspace.path(), calls);
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut diffs: Vec<serde_json::Value> = Vec::new();
    let mut prompt_done = false;
    let mut frames_read = 0;

    while frames_read < 140 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/request_permission" {
            let content = &frame["params"]["toolCall"]["content"];
            if let Some(arr) = content.as_array() {
                for c in arr {
                    if c["type"] == "diff" {
                        diffs.push(c.clone());
                    }
                }
            }
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": frame["id"],
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert_eq!(
        diffs.len(),
        2,
        "both write calls must carry diff preview, got: {diffs:?}"
    );
    let edit_diff = diffs
        .iter()
        .find(|d| d["path"] == "existing.txt")
        .expect("edit diff");
    assert_eq!(
        edit_diff["oldText"], "line-old\n",
        "existing file shows real old content"
    );
    assert_eq!(edit_diff["newText"], "line-new\n");
    let new_diff = diffs
        .iter()
        .find(|d| d["path"] == "wave-created.txt")
        .expect("new-file diff");
    assert_eq!(new_diff["newText"], "fresh\n");
    assert!(
        new_diff.get("oldText").map(|v| v.is_null()).unwrap_or(true),
        "new file must have no oldText — contract of native diff creation"
    );
}

/// Сериализация тестов, зависящих от process-wide env LINNEX_CREDENTIALS_FILE:
/// реестр сессий и креды клиента живут по пути из этой переменной, а дочерний
/// процесс агента наследует снапшот env в момент spawn. Guard обязан держаться
/// весь тест — иначе spawn чужого теста унаследует чужой state-dir.
fn lock_creds_env() -> std::sync::MutexGuard<'static, ()> {
    static LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
    LOCK.lock().unwrap_or_else(|p| p.into_inner())
}

/// Агент с честными кредами в изолированном state-dir: initialize → session/new
/// без prompt — сценарии каталога сессий (list/load) стартуют из чистого состояния.
/// Вызывающий обязан держать lock_creds_env() — env process-wide.
fn booted_agent(port: u16, state_dir: &std::path::Path) -> CancelHarness {
    std::env::set_var(
        "LINNEX_CREDENTIALS_FILE",
        state_dir.join("credentials.json"),
    );
    std::env::set_var("LINNEX_CONFIG_DIR", state_dir);
    let credentials = linnex_core::auth_store::Credentials {
        host: format!("http://127.0.0.1:{port}"),
        account: linnex_core::contract::DesktopAuthExchanged {
            api_key: "test-key".to_string(),
            company_id: "company-1".to_string(),
            company_name: "Test Co".to_string(),
            company_subdomain: Some("test".to_string()),
            user_id: "user-1".to_string(),
            user_name: "Tester".to_string(),
        },
    };
    linnex_core::auth_store::save(&credentials).expect("creds saved");
    // Ребёнку — ЯВНО state-dir теста (не случайный из spawn_agent): catalog-сценарии
    // проверяют shared registry между родительской записью и чтением агента.
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let mut cmd = Command::new(bin);
    isolate_client_state(&mut cmd, state_dir);
    let mut child = cmd
        .env("LINNEX_HOST", format!("http://127.0.0.1:{port}"))
        .env("LINNEX_API_KEY", "test-key")
        .env("NO_PROXY", "127.0.0.1,localhost")
        .env("no_proxy", "127.0.0.1,localhost")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("linnex-agent must spawn");
    let stdin = child.stdin.take().unwrap();
    let stdout = std::io::BufReader::new(child.stdout.take().unwrap());
    let mut h = CancelHarness {
        child,
        stdin,
        stdout,
        session_id: String::new(),
        boot_notifications: Vec::new(),
    };
    h.send(&initialize_frame(1));
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 2, "method": "session/new",
        "params": { "cwd": state_dir.to_string_lossy(), "mcpServers": [] }
    }));
    // Дочитываем boot-кадры: initialize-ответ и session/new-ответ с sessionId.
    use std::io::BufRead;
    let mut frames = 0;
    while frames < 20 {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(2) {
            h.session_id = frame["result"]["sessionId"]
                .as_str()
                .unwrap_or("")
                .to_string();
            break;
        }
    }
    assert!(!h.session_id.is_empty(), "boot must establish session");
    h
}

/// Mock-платформа каталога сессий: discovery Lara + A2A ListTasks строго
/// в протоколе. Тела SendStreamingMessage записываются в sends — верификация
/// continuity binding (contextId+taskId) на стороне теста.
fn spawn_session_catalog_mock() -> (u16, std::sync::Arc<std::sync::Mutex<Vec<String>>>) {
    let sends = std::sync::Arc::new(std::sync::Mutex::new(Vec::<String>::new()));
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    let sends_clone = sends.clone();
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    std::thread::spawn(move || {
        rt.block_on(async move {
            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                let sends = sends_clone.clone();
                tokio::spawn(async move {
                    use tokio::io::{AsyncReadExt, AsyncWriteExt};
                    let mut buf = vec![0u8; 65536];
                    let n = socket.read(&mut buf).await.unwrap_or(0);
                    if n == 0 { return; }
                    let head = String::from_utf8_lossy(&buf[..n]).to_string();
                    let first_line = head.lines().next().unwrap_or("").to_string();
                    // Тело запроса — после пустой строки заголовков.
                    let body_raw = head.split("\r\n\r\n").nth(1).unwrap_or("").to_string();
                    let request = serde_json::from_str::<serde_json::Value>(&body_raw).unwrap_or_default();
                    let method = request["method"].as_str().unwrap_or_default();

                    let (status, content_type, body) = if first_line.contains("/client-tools/pending ") {
                        let mut pending = pending_wave(serde_json::json!([{
                            "tool_call_id":"tc", "name":"local_read", "arguments":{"path":"a.txt"}
                        }]));
                        let item = &mut pending["items"][0];
                        item["record"]["flow_id"] = "workspace".into();
                        item["record"]["context_id"] = "active".into();
                        let mut other = item.clone();
                        other["record"]["device_name"] = "other-device".into();
                        other["record"]["context_id"] = "remote".into();
                        let items = pending["items"].as_array_mut().unwrap();
                        items.push(items[0].clone());
                        items.push(other);
                        ("200 OK", "application/json", pending.to_string())
                    } else if let Some(body) = mock_registry_body(&first_line) {
                        ("200 OK", "application/json", body)
                    } else if first_line.contains("/flows/api/v1/flows") {
                        ("200 OK", "application/json",
                         lara_flow_page())
                    } else if first_line.starts_with("POST") && first_line.contains("/worktracker/api/v1/work-items") {
                        // REST-mirror создания задачи: платформа отвечает объектом WorkItem.
                        let title = serde_json::from_str::<serde_json::Value>(&body_raw)
                            .ok()
                            .and_then(|v| v["title"].as_str().map(|s| s.to_string()))
                            .unwrap_or_default();
                        sends.lock().unwrap().push(format!("create-work-item:{title}"));
                        ("201 Created", "application/json", serde_json::json!({
                            "work_item_id": "wi-42", "title": title, "state": "backlog"
                        }).to_string())
                    } else if first_line.starts_with("GET") && first_line.contains("/worktracker/api/v1/work-items") {
                        ("200 OK", "application/json", serde_json::json!({"items": [
                            {"work_item_id": "wi-1", "title": "Починить CI", "state": "in_progress"},
                            {"work_item_id": "wi-2", "title": "Обновить документацию", "state": "backlog"}
                        ], "total": 2}).to_string())
                    } else if first_line.starts_with("GET") && first_line.contains("/office/api/v1/documents") {
                        ("200 OK", "application/json", serde_json::json!({"items": [
                            {"file_id": "doc-1", "title": "Спецификация API"},
                            {"file_id": "doc-2", "title": "Руководство пользователя"}
                        ]}).to_string())
                    } else if method == "ListTasks" && request["params"]["contextId"] == "ctx-1"
                        && request["params"]["historyLength"].as_u64().unwrap_or(0) > 0 {
                        // История контекста состоит из отдельных ходов. Продолжать нужно последний.
                        ("200 OK", "application/json", serde_json::json!({
                            "jsonrpc": "2.0", "id": request["id"],
                            "result": { "tasks": [
                                { "id": "task-0", "contextId": "ctx-1", "history": [
                                    { "role": "ROLE_USER", "parts": [{ "text": "собери проект" }] },
                                    { "role": "ROLE_AGENT", "parts": [{ "text": "собираю, подождите" }] }
                                ] },
                                { "id": "task-1", "contextId": "ctx-1", "history": [
                                    { "role": "ROLE_USER", "parts": [{ "text": "и тесты тоже" }] },
                                    { "role": "ROLE_AGENT", "parts": [{ "text": "тесты зелёные" }] }
                                ] }
                            ], "nextPageToken": "" }
                        }).to_string())
                    } else if method == "ListTasks" {
                        // Два разговора пользователя: ctx-1 будет привязан на устройстве,
                        // ctx-2 — нет; честная фильтрация клиентом проверяется тестом.
                        ("200 OK", "application/json", serde_json::json!({
                            "jsonrpc": "2.0", "id": "rpc-1",
                            "result": { "tasks": [
                                { "id": "task-1", "contextId": "ctx-1",
                                  "status": { "state": "completed", "timestamp": "2026-01-02T10:00:00Z" } },
                                { "id": "task-2", "contextId": "ctx-2",
                                  "status": { "state": "completed", "timestamp": "2026-01-02T11:00:00Z" } }
                            ], "nextPageToken": "" }
                        }).to_string())
                    } else if method == "SendStreamingMessage" {
                        sends.lock().unwrap().push(body_raw.clone());
                        let frames = [
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}}),
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
                        ];
                        let sse: String = frames.iter().map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap())).collect();
                        ("200 OK", "text/event-stream", sse)
                    } else {
                        ("404 Not Found", "application/json", "not found".to_string())
                    };
                    let response = format!(
                        "HTTP/1.1 {}\r\ncontent-type: {}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                        status, content_type, body.len(), body
                    );
                    socket.write_all(response.as_bytes()).await.ok();
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                });
            }
        });
    });
    (port, sends)
}

#[test]
fn golden_session_list_prioritizes_pending_ide_sessions_on_this_device() {
    let workspace = tempfile::tempdir().unwrap();
    let state_dir = tempfile::tempdir().unwrap();
    let (port, _sends) = spawn_session_catalog_mock();

    // Привязка пишется через реальный механизм реестра с той же изоляцией env.
    // Guard общий для всех creds-зависимых тестов — env process-wide.
    let _guard = lock_creds_env();
    std::env::set_var(
        "LINNEX_CREDENTIALS_FILE",
        state_dir.path().join("credentials.json"),
    );
    std::env::set_var("LINNEX_CONFIG_DIR", state_dir.path());
    linnex_core::session_registry::bind_session("lara-flow:ctx-1", workspace.path(), "1735732800")
        .unwrap();
    linnex_core::session_registry::set_title_once("lara-flow:ctx-1", "собери проект").unwrap();
    for id in ["workspace:active", "workspace:remote"] {
        linnex_core::session_registry::bind_session(id, workspace.path(), "1735732800").unwrap();
    }

    let mut h = booted_agent(port, state_dir.path());
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 5, "method": "session/list",
        "params": { "cwd": workspace.path().to_string_lossy() }
    }));
    use std::io::BufRead;
    let mut frames = 0;
    loop {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            panic!("stdout closed before list response");
        }
        frames += 1;
        if frames > 40 {
            panic!("session/list response never arrived");
        }
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(5) {
            let sessions = frame["result"]["sessions"]
                .as_array()
                .expect("sessions array");
            assert_eq!(
                sessions.len(),
                2,
                "only device-bound sessions listed, got: {sessions:?}"
            );
            assert_eq!(sessions[0]["sessionId"], "workspace:active");
            assert_eq!(sessions[1]["sessionId"], "lara-flow:ctx-1");
            assert_eq!(sessions[1]["title"], "собери проект");
            assert_eq!(sessions[1]["updatedAt"], "2026-01-02T10:00:00Z");
            assert_eq!(
                sessions[0]["cwd"].as_str().unwrap(),
                workspace.path().to_string_lossy().as_ref(),
                "cwd честный — из привязки устройства"
            );
            break;
        }
    }
}

#[test]
fn golden_session_load_replays_history_and_continues_same_context() {
    // session/load — killer-семантика кросс-поверхности: история реиграется в IDE
    // в правильном порядке user→agent, а следующий prompt продолжает ТОТ ЖЕ контекст
    // платформы (contextId+taskId в исходящем теле — верифицируется у мока).
    let _guard = lock_creds_env();
    let workspace = tempfile::tempdir().unwrap();
    let state_dir = tempfile::tempdir().unwrap();
    let (port, sends) = spawn_session_catalog_mock();

    let mut h = booted_agent(port, state_dir.path());
    let load_id = serde_json::json!({
        "jsonrpc": "2.0", "id": 6, "method": "session/load",
        "params": {
            "sessionId": "lara-flow:ctx-1",
            "cwd": workspace.path().to_string_lossy(),
            "mcpServers": []
        }
    });
    h.send(&load_id);

    use std::io::BufRead;
    let mut updates: Vec<(String, String)> = Vec::new();
    let mut load_done = false;
    let mut frames = 0;
    while frames < 60 && !load_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            let kind = update["sessionUpdate"].as_str().unwrap_or("").to_string();
            let text = update["content"]["text"].as_str().unwrap_or("").to_string();
            if kind == "user_message_chunk" || kind == "agent_message_chunk" {
                updates.push((kind, text));
            }
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(6) {
            // Ответ load: режимы присутствуют — parity с новой сессией.
            assert!(
                frame["result"]["modes"]["availableModes"].is_array(),
                "load response must carry modes — parity with session/new, got: {frame}"
            );
            load_done = true;
        }
    }
    assert!(load_done, "session/load must complete, frames={frames}");
    // Replay в порядке разговора: user→agent→user→agent, контент бит-в-бит серверный.
    assert_eq!(
        updates,
        vec![
            (
                "user_message_chunk".to_string(),
                "собери проект".to_string()
            ),
            (
                "agent_message_chunk".to_string(),
                "собираю, подождите".to_string()
            ),
            ("user_message_chunk".to_string(), "и тесты тоже".to_string()),
            (
                "agent_message_chunk".to_string(),
                "тесты зелёные".to_string()
            ),
        ],
        "replay must preserve exact order and content"
    );

    // Continuity: prompt в загруженной сессии продолжает ТОТ ЖЕ контекст платформы.
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 7, "method": "session/prompt",
        "params": { "sessionId": "lara-flow:ctx-1", "prompt": [{ "type": "text", "text": "а теперь деплой" }] }
    }));
    let mut prompt_done = false;
    frames = 0;
    while frames < 60 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(7) {
            assert_eq!(
                frame["result"]["stopReason"], "end_turn",
                "continuation must complete"
            );
            prompt_done = true;
        }
    }
    assert!(
        prompt_done,
        "continuation prompt must complete, frames={frames}"
    );
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(2);
    loop {
        let recorded = sends.lock().unwrap();
        if let Some(body) = recorded.iter().find(|b| b.contains("деплой")) {
            assert!(
                body.contains("\"contextId\":\"ctx-1\"")
                    || body.contains("\"contextId\": \"ctx-1\""),
                "continuation must bind same context — cross-surface invariant violated"
            );
            assert!(
                body.contains("\"taskId\":\"task-1\"") || body.contains("\"taskId\": \"task-1\""),
                "continuation must bind same task — replay restored binding"
            );
            break;
        }
        drop(recorded);
        if std::time::Instant::now() > deadline {
            panic!("continuation message never reached platform");
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

// ---------- Матрица отмены: инварианты once-claimed-always-committed, kill, stale-gating ----------

/// Тела запросов, которые мок-платформа приняла от агента.
type RecordedBodies = std::sync::Arc<std::sync::Mutex<Vec<String>>>;

/// Wave-мок с записью тел коммитов — единственный способ end-to-end проверить
/// инвариант доставки cancelled-результатов, а не только внешние эффекты.
fn spawn_wave_mock_recording<const N: usize>(
    rounds: [serde_json::Value; N],
) -> (u16, RecordedBodies, RecordedBodies) {
    use std::sync::{
        atomic::{AtomicUsize, Ordering},
        Arc,
    };
    // Каждое новое сообщение берёт следующую волну. Повторяем последнюю
    // для проверки повторной доставки при перезапуске процесса.
    let rounds = Arc::new(rounds);
    let turns = Arc::new(AtomicUsize::new(0));
    let commits: std::sync::Arc<std::sync::Mutex<Vec<String>>> =
        std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
    let cancels: std::sync::Arc<std::sync::Mutex<Vec<String>>> =
        std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
    let cancels_writer = cancels.clone();
    let commits_writer = commits.clone();
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    let claimed = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    std::thread::spawn(move || {
        rt.block_on(async move {
            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                let claimed = claimed.clone();
                let rounds = rounds.clone();
                let turns = turns.clone();
                let commits_writer = commits_writer.clone();
                let cancels_writer = cancels_writer.clone();
                tokio::spawn(async move {
                    use tokio::io::{AsyncReadExt, AsyncWriteExt};
                    let mut buf = vec![0u8; 65536];
                    let n = socket.read(&mut buf).await.unwrap_or(0);
                    if n == 0 { return; }
                    let head = String::from_utf8_lossy(&buf[..n]).to_string();
                    let first_line = head.lines().next().unwrap_or("").to_string();
                    let (status, body) = if first_line.contains("/client-tools/pending") && claimed.load(Ordering::SeqCst) {
                        ("200 OK", serde_json::json!({"items": []}).to_string())
                    } else if first_line.contains("/client-tools/pending") {
                        let index = turns.load(Ordering::SeqCst).saturating_sub(1).min(N - 1);
                        ("200 OK", pending_wave(rounds[index].clone()).to_string())
                    } else if first_line.contains("/client-tools/claim") {
                        claimed.store(true, Ordering::SeqCst);
                        ("200 OK", serde_json::json!({"granted": true, "project_id": null}).to_string())
                    } else if first_line.contains("/flows/api/v1/flows") {
                        ("200 OK", lara_flow_page())
                    } else if first_line.contains("/flows/api/v1/lara-flow") && head.contains("ListTasks") {
                        // History reopened after expiration of the first lease.
                        claimed.store(false, Ordering::SeqCst);
                        ("200 OK", serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"tasks":[
                            {"id":"task-1","contextId":"ctx-1","status":{"state":"TASK_STATE_INPUT_REQUIRED"}}
                        ]}}).to_string())
                    } else if first_line.contains("/flows/api/v1/lara-flow") {
                        if head.contains("\"method\":\"CancelTask\"") || head.contains("\"method\": \"CancelTask\"") {
                            // Единая серверная точка отмены — верифицируется end-to-end:
                            // поверхность обязана уведомить платформу, а не только
                            // остановить локальное отображение.
                            cancels_writer.lock().unwrap().push(head.clone());
                            let body = serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"canceled"}}}}).to_string();
                            let response = format!(
                                "HTTP/1.1 200 OK\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                                body.len(), body
                            );
                            socket.write_all(response.as_bytes()).await.ok();
                            return;
                        }
                        if !head.contains("client-tool-results") {
                            // Новое сообщение пользователя = новый прогон flow на платформе:
                            // волна тулов перевыставляется — семантика перебивания сервера.
                            turns.fetch_add(1, Ordering::SeqCst);
                            claimed.store(false, Ordering::SeqCst);
                        }
                        let frames = if head.contains("client-tool-results") {
                            // Инвариант верифицируется здесь: тело коммита записывается.
                            commits_writer.lock().unwrap().push(head.clone());
                            vec![
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
                            ]
                        } else {
                            vec![
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}}),
                                serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"input-required"}}}}),
                            ]
                        };
                        let sse: String = frames.iter().map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap())).collect();
                        ("200 OK", sse)
                    } else if let Some(body) = mock_registry_body(&first_line) {
                        ("200 OK", body)
                    } else {
                        ("404 Not Found", "not found".to_string())
                    };
                    let response = format!(
                        "HTTP/1.1 {}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                        status, body.len(), body
                    );
                    socket.write_all(response.as_bytes()).await.ok();
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                });
            }
        });
    });
    (port, commits, cancels)
}

fn spawn_agent(port: u16) -> std::process::Child {
    spawn_agent_in(port, &leaked_state_dir())
}

fn spawn_agent_in(port: u16, state: &std::path::Path) -> std::process::Child {
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    // Изоляция состояния клиента per-spawn: реестр сессий и креды живут в state-dir
    // из LINNEX_CREDENTIALS_FILE, а все моки сьюта используют одни и те же ctx-id —
    // без изоляции write-through чужого теста перебивает биндинг в общем файле
    // (пойманная гонка: session/list пустел под параллельной нагрузкой сьюта).
    // Каждый агент — как отдельная машина пользователя: своё состояние, ноль пересечений.
    let mut cmd = Command::new(bin);
    isolate_client_state(&mut cmd, state);
    cmd.env("LINNEX_HOST", format!("http://127.0.0.1:{port}"))
        .env("LINNEX_API_KEY", "test-key")
        .env("NO_PROXY", "127.0.0.1,localhost")
        .env("no_proxy", "127.0.0.1,localhost")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    cmd.spawn().expect("linnex-agent must spawn")
}

/// Общая раскладка кадров для cancel-тестов: initialize → session → prompt,
/// дальше поведение управляется замыканиями.
struct CancelHarness {
    child: std::process::Child,
    stdin: std::process::ChildStdin,
    stdout: std::io::BufReader<std::process::ChildStdout>,
    session_id: String,
    /// Нотификации, пришедшие во время boot-рукопожатия (available_commands и пр.) —
    /// boot их не проглатывает молча, сценарии верифицируют рекламу протокола.
    boot_notifications: Vec<serde_json::Value>,
}

impl CancelHarness {
    fn send(&mut self, frame: &serde_json::Value) {
        let line = serde_json::to_string(frame).unwrap();
        self.stdin.write_all(line.as_bytes()).unwrap();
        self.stdin.write_all(b"\n").unwrap();
        self.stdin.flush().unwrap();
    }

    fn send_cancel(&mut self) {
        // session/cancel — нотификация без id: ответа не ожидается никогда.
        self.send(&serde_json::json!({
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": { "sessionId": self.session_id }
        }));
    }

    /// Инвариантное рукопожатие initialize→session/new: единственная реализация
    /// для всех сценариев сьюта — inline-дублирование boot-кадров запрещено.
    /// Возвращается сразу после установления сессии, ДО prompt — variant-часть
    /// (set_mode, свой текст prompt, cancel-инъекции) остаётся за сценарием.
    fn boot_session_only(&mut self, cwd: &str) {
        use std::io::BufRead;
        let mut sent_session = false;
        let mut frames = 0;
        while frames < 30 {
            let mut line = String::new();
            if self.stdout.read_line(&mut line).unwrap_or(0) == 0 {
                break;
            }
            frames += 1;
            let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
                continue;
            };
            if frame.get("method").is_none()
                && frame.get("id").and_then(|v| v.as_u64()) == Some(1)
                && !sent_session
            {
                sent_session = true;
                let cwd = cwd.to_string();
                self.send(&serde_json::json!({
                    "jsonrpc": "2.0", "id": 2, "method": "session/new",
                    "params": { "cwd": cwd, "mcpServers": [] }
                }));
                continue;
            }
            if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(2)
            {
                self.session_id = frame["result"]["sessionId"]
                    .as_str()
                    .unwrap_or("")
                    .to_string();
                // Команды рекламируются следом за ответом: забираем кадр, чтобы он не смешался со сценарием.
                for _ in 0..10 {
                    let mut extra = String::new();
                    if self.stdout.read_line(&mut extra).unwrap_or(0) == 0 {
                        break;
                    }
                    let Ok(note) = serde_json::from_str::<serde_json::Value>(extra.trim()) else {
                        continue;
                    };
                    if note.get("method").is_none() {
                        break;
                    }
                    let advertised = note["params"]["update"]["sessionUpdate"].as_str()
                        == Some("available_commands_update");
                    self.boot_notifications.push(note);
                    if advertised {
                        break;
                    }
                }
                return;
            }
            if frame.get("method").is_some() {
                self.boot_notifications.push(frame);
            }
        }
        panic!("boot handshake did not establish session within {frames} frames");
    }

    /// Стандартный prompt поверх инвариантного рукопожатия.
    fn boot(&mut self, cwd: &str) {
        self.boot_session_only(cwd);
        self.send(&serde_json::json!({
            "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
            "params": { "sessionId": self.session_id, "prompt": [{ "type": "text", "text": "выполни" }] }
        }));
    }
}

impl Drop for CancelHarness {
    fn drop(&mut self) {
        let _ = self.child.kill();
    }
}

fn start_cancel_harness(port: u16, cwd: &std::path::Path, fs_capable: bool) -> CancelHarness {
    start_prompt(spawn_agent(port), cwd, fs_capable)
}

fn start_prompt(
    mut child: std::process::Child,
    cwd: &std::path::Path,
    fs_capable: bool,
) -> CancelHarness {
    let stdin = child.stdin.take().unwrap();
    let stdout = std::io::BufReader::new(child.stdout.take().unwrap());
    let mut h = CancelHarness {
        child,
        stdin,
        stdout,
        session_id: String::new(),
        boot_notifications: Vec::new(),
    };
    h.send(&initialize_frame_with_fs(1, fs_capable));
    h.boot(&cwd.to_string_lossy());
    h
}

/// Harness без prompt: сценарии slash-команд и рекламы — turn под контролем теста.
fn start_harness_no_prompt(port: u16, cwd: &std::path::Path, fs_capable: bool) -> CancelHarness {
    let mut child = spawn_agent(port);
    let stdin = child.stdin.take().unwrap();
    let stdout = std::io::BufReader::new(child.stdout.take().unwrap());
    let mut h = CancelHarness {
        child,
        stdin,
        stdout,
        session_id: String::new(),
        boot_notifications: Vec::new(),
    };
    h.send(&initialize_frame_with_fs(1, fs_capable));
    h.boot_session_only(&cwd.to_string_lossy());
    h
}

#[test]
fn golden_slash_commands_advertised_on_session_new() {
    // Протокольная реклама: IDE получает available_commands_update при создании
    // сессии — автокомплит нативный, синтаксис не угадывается.
    let workspace = tempfile::tempdir().unwrap();
    let (port, _rx) = spawn_full_mock_platform();
    let h = start_harness_no_prompt(port, workspace.path(), false);
    let commands = h
        .boot_notifications
        .iter()
        .find(|f| {
            f["params"]["update"]["sessionUpdate"].as_str() == Some("available_commands_update")
        })
        .unwrap_or_else(|| {
            panic!(
                "available_commands_update must arrive at session creation, got: {:?}",
                h.boot_notifications
            )
        });
    let names: Vec<&str> = commands["params"]["update"]["availableCommands"]
        .as_array()
        .expect("commands array")
        .iter()
        .filter_map(|c| c["name"].as_str())
        .collect();
    for expected in ["agents", "agent", "mode", "help"] {
        assert!(
            names.contains(&expected),
            "command {expected} advertised, got: {names:?}"
        );
    }
}

#[test]
fn golden_slash_mode_switches_and_notifies_without_llm() {
    // /mode allow_all: режим меняется в ячейке сессии, IDE получает current_mode_update,
    // turn завершается end_turn — и всё это БЕЗ единого обращения к LLM платформы.
    let workspace = tempfile::tempdir().unwrap();
    let (port, rx) = spawn_full_mock_platform();
    // Вычитываем boot-запросы из канала — дальнейший анализ чист.
    std::thread::sleep(std::time::Duration::from_millis(150));
    while rx.try_recv().is_ok() {}
    let mut h = start_harness_no_prompt(port, workspace.path(), false);

    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 4, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "/mode allow_all" }] }
    }));
    use std::io::BufRead;
    let mut confirmation = false;
    let mut mode_update = false;
    let mut done = false;
    let mut frames = 0;
    while frames < 40 && !done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            match update["sessionUpdate"].as_str().unwrap_or("") {
                "current_mode_update" => {
                    assert_eq!(update["currentModeId"], "allow_all", "mode id on wire");
                    mode_update = true;
                }
                "agent_message_chunk" => {
                    let text = update["content"]["text"].as_str().unwrap_or("");
                    if text.contains("allow_all") {
                        confirmation = true;
                    }
                }
                _ => {}
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(4) {
            assert_eq!(frame["result"]["stopReason"], "end_turn");
            done = true;
        }
    }
    assert!(done, "slash turn must complete, frames={frames}");
    assert!(confirmation, "user sees confirmation of mode switch");
    assert!(mode_update, "IDE receives protocol current_mode_update");
    // LLM платформы НЕ вызывался: канал запросов пуст — команда исполнена клиентом.
    std::thread::sleep(std::time::Duration::from_millis(150));
    let mut llm_hit = false;
    while let Ok(head) = rx.try_recv() {
        if head.contains("SendStreamingMessage") {
            llm_hit = true;
        }
    }
    assert!(!llm_hit, "slash command must NOT reach platform LLM");
}

#[test]
fn golden_slash_agents_lists_and_unknown_shows_help() {
    // /agents — каталог агентов компании текстом; неведомая команда — справка,
    // а не молчание и не выдумка. Обе завершаются end_turn без LLM.
    let workspace = tempfile::tempdir().unwrap();
    let (port, _rx) = spawn_full_mock_platform();
    let mut h = start_harness_no_prompt(port, workspace.path(), false);

    use std::io::BufRead;
    let mut agents_text = String::new();
    let mut help_text = String::new();
    let mut agents_done = false;
    let mut help_done = false;

    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 4, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "/agents" }] }
    }));
    let mut frames = 0;
    while frames < 40 && !agents_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            if update["sessionUpdate"] == "agent_message_chunk" {
                agents_text.push_str(update["content"]["text"].as_str().unwrap_or(""));
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(4) {
            agents_done = true;
        }
    }
    assert!(agents_done, "/agents must complete, frames={frames}");
    assert!(
        agents_text.contains("lara-flow"),
        "catalog lists Lara, got: {agents_text}"
    );
    assert!(
        agents_text.contains("Lara"),
        "human names shown, got: {agents_text}"
    );

    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 5, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "/несуществующая" }] }
    }));
    frames = 0;
    while frames < 40 && !help_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            if update["sessionUpdate"] == "agent_message_chunk" {
                help_text.push_str(update["content"]["text"].as_str().unwrap_or(""));
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(5) {
            help_done = true;
        }
    }
    assert!(help_done, "unknown command must complete, frames={frames}");
    assert!(
        help_text.contains("/agents"),
        "usage lists commands, got: {help_text}"
    );
}

#[test]
fn golden_slash_agent_switch_rebinds_and_rejects_unknown() {
    // /agent <id>: переключение валидируется против каталога компании — опечатка
    // получает честный список доступных, а не молчаливую поломку следующего prompt'а.
    let workspace = tempfile::tempdir().unwrap();
    let (port, _rx) = spawn_full_mock_platform();
    let mut h = start_harness_no_prompt(port, workspace.path(), false);

    use std::io::BufRead;
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 4, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "/agent несуществующий" }] }
    }));
    let mut rejection = String::new();
    let mut done = false;
    let mut frames = 0;
    while frames < 40 && !done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            if update["sessionUpdate"] == "agent_message_chunk" {
                rejection.push_str(update["content"]["text"].as_str().unwrap_or(""));
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(4) {
            done = true;
        }
    }
    assert!(done, "switch attempt must complete, frames={frames}");
    assert!(
        rejection.contains("не найден"),
        "honest rejection, got: {rejection}"
    );
    assert!(
        rejection.contains("lara-flow"),
        "available agents listed, got: {rejection}"
    );
}

#[test]
fn golden_slash_agent_valid_switch_confirms_and_context_resets() {
    // Валидное переключение: подтверждение именем агента, durable-привязка сброшена —
    // следующий prompt начинает НОВЫЙ контекст (переключение агента = новый разговор,
    // продолжать чужой контекст было бы рассинхроном).
    let workspace = tempfile::tempdir().unwrap();
    let (port, _rx) = spawn_full_mock_platform();
    let mut h = start_harness_no_prompt(port, workspace.path(), false);

    use std::io::BufRead;
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 4, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "/agent lara-flow" }] }
    }));
    let mut confirmation = String::new();
    let mut done = false;
    let mut frames = 0;
    while frames < 40 && !done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            if update["sessionUpdate"] == "agent_message_chunk" {
                confirmation.push_str(update["content"]["text"].as_str().unwrap_or(""));
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(4) {
            assert_eq!(frame["result"]["stopReason"], "end_turn");
            done = true;
        }
    }
    assert!(done, "valid switch must complete, frames={frames}");
    assert!(
        confirmation.contains("Lara"),
        "confirmation names the agent, got: {confirmation}"
    );

    // После переключения обычный prompt идёт в платформу штатно — свежий контекст.
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 5, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "привет" }] }
    }));
    let mut prompt_done = false;
    frames = 0;
    while frames < 60 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(5) {
            assert_eq!(frame["result"]["stopReason"], "end_turn");
            prompt_done = true;
        }
    }
    assert!(
        prompt_done,
        "prompt after switch must complete against platform"
    );
}

/// Mock-платформа со стримом plan-affecting вызовов: metadata tool_calls несёт
/// agent_plan_write дважды — второй кадр идентичен (dedup обязан проглотить),
/// третий кадр — обновлённые статусы шагов (перевод в in_progress/completed).
fn spawn_plan_stream_mock() -> u16 {
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    std::thread::spawn(move || {
        rt.block_on(async move {
            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                tokio::spawn(async move {
                    use tokio::io::{AsyncReadExt, AsyncWriteExt};
                    let mut buf = vec![0u8; 16384];
                    let n = socket.read(&mut buf).await.unwrap_or(0);
                    if n == 0 { return; }
                    let head = String::from_utf8_lossy(&buf[..n]).to_string();
                    let first_line = head.lines().next().unwrap_or("").to_string();
                    let (status, body) = if first_line.contains("/flows/api/v1/flows") {
                        ("200 OK", lara_flow_page())
                    } else if first_line.contains("/flows/api/v1/lara-flow") {
                        // Честный канон сервера: emit_tool_call/emit_tool_result — артефакты
                        // tool_call:{id}/tool_result:{id} с data-part {tool, args|result, tool_call_id}.
                        let plan_v1 = serde_json::json!([
                            {"id": "1", "title": "Прочитать код", "status": "in_progress"},
                            {"id": "2", "title": "Написать тесты", "status": "pending"}
                        ]);
                        let plan_v2 = serde_json::json!([
                            {"id": "1", "title": "Прочитать код", "status": "completed"},
                            {"id": "2", "title": "Написать тесты", "status": "in_progress"}
                        ]);
                        let artifact = |name: &str, data: serde_json::Value| serde_json::json!({
                            "jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{
                                "taskId":"task-1","contextId":"ctx-1","append":false,"lastChunk":true,
                                "artifact":{"artifactId":format!("a-{name}"),"name":name,
                                    "parts":[{"kind":"data","data":data}]}
                            }}
                        });
                        let frames = [
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}}),
                            // План v1 — вызов agent_plan_write с полными args.
                            artifact("tool_call:tc-plan-1", serde_json::json!({
                                "tool":"agent_plan_write","args":{"steps":plan_v1},"tool_call_id":"tc-plan-1","react_role":"standard"
                            })),
                            // Тот же план повторно (второй write с идентичными steps) — dedup проглатывает.
                            artifact("tool_call:tc-plan-2", serde_json::json!({
                                "tool":"agent_plan_write","args":{"steps":plan_v1},"tool_call_id":"tc-plan-2","react_role":"standard"
                            })),
                            // Результат первого write — lifecycle завершается.
                            artifact("tool_result:tc-plan-1", serde_json::json!({
                                "tool":"agent_plan_write","result":{"agent_plan_id":"plan-1","work_item_id":"wi-77"},"tool_call_id":"tc-plan-1"
                            })),
                            // План v2 — прогресс статусов.
                            artifact("tool_call:tc-plan-3", serde_json::json!({
                                "tool":"agent_plan_write","args":{"steps":plan_v2},"tool_call_id":"tc-plan-3","react_role":"standard"
                            })),
                            // Handoff субагенту — вложенность работы видна в IDE человеческим заголовком.
                            artifact("tool_call:tc-handoff-1", serde_json::json!({
                                "tool":"handoff_to_flow","args":{"target_flow_id":"researcher-flow","task":"исследуй конкурентов"},
                                "tool_call_id":"tc-handoff-1","react_role":"standard"
                            })),
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
                        ];
                        let sse: String = frames.iter().map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap())).collect();
                        ("200 OK", sse)
                    } else if let Some(body) = mock_registry_body(&first_line) {
                        ("200 OK", body)
                    } else {
                        ("404 Not Found", "not found".to_string())
                    };
                    let response = format!(
                        "HTTP/1.1 {}\r\ncontent-type: text/event-stream\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                        status, body.len(), body
                    );
                    socket.write_all(response.as_bytes()).await.ok();
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                });
            }
        });
    });
    port
}

#[test]
fn golden_agent_plan_write_streams_native_acp_plan() {
    // Plan integration — протокольный тип: agent_plan_write платформы переводится
    // в нативный ACP Plan, IDE рисует чеклист. Дедуп: повторный accumulated кадр
    // не порождает лишнего update; смена статусов порождает ровно один новый.
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_plan_stream_mock();
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut plans: Vec<serde_json::Value> = Vec::new();
    let mut prompt_done = false;
    let mut frames = 0;
    while frames < 60 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update"
            && frame["params"]["update"]["sessionUpdate"] == "plan"
        {
            plans.push(frame["params"]["update"].clone());
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    assert!(prompt_done, "prompt must complete, frames={frames}");
    assert_eq!(
        plans.len(),
        2,
        "exactly two distinct plans — dedup swallowed the repeat, got: {plans:?}"
    );

    let first = &plans[0]["entries"];
    assert_eq!(first.as_array().unwrap().len(), 2);
    assert_eq!(first[0]["content"], "Прочитать код");
    assert_eq!(first[0]["status"], "in_progress");
    assert_eq!(first[1]["content"], "Написать тесты");
    assert_eq!(first[1]["status"], "pending");

    let second = &plans[1]["entries"];
    assert_eq!(second[0]["status"], "completed", "progress streamed live");
    assert_eq!(second[1]["status"], "in_progress");
}

#[test]
fn golden_server_tool_lifecycle_visible_with_handoff_title() {
    // Видимость серверного исполнения — ключевой UX паритет с веб-чатом: IDE показывает
    // ВСЮ работу агента живьём. artifact tool_call → in_progress с raw_input,
    // artifact tool_result → completed с превью; handoff — человеческий заголовок
    // целевого агента (вложенность субагентов не теряется).
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_plan_stream_mock();
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut calls: Vec<serde_json::Value> = Vec::new();
    let mut updates: Vec<serde_json::Value> = Vec::new();
    let mut prompt_done = false;
    let mut frames = 0;
    while frames < 60 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            match update["sessionUpdate"].as_str().unwrap_or("") {
                "tool_call" => calls.push(update.clone()),
                "tool_call_update" => updates.push(update.clone()),
                _ => {}
            }
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    assert!(prompt_done, "prompt must complete, frames={frames}");
    // Три server-side вызова плана из мока — все видны in_progress с rawInput.
    assert_eq!(
        calls.len(),
        4,
        "every server tool call visible, got: {calls:?}"
    );
    let handoff = calls
        .iter()
        .find(|c| c["toolCallId"] == "srv-tc-handoff-1")
        .expect("handoff card");
    assert!(
        handoff["title"]
            .as_str()
            .unwrap_or("")
            .contains("researcher-flow"),
        "handoff shows target agent humanly, got: {handoff}"
    );
    assert!(
        calls.iter().all(|c| c["status"] == "in_progress"),
        "all start in_progress"
    );
    let first_call = &calls[0];
    assert!(
        first_call["rawInput"]["steps"].is_array(),
        "rawInput carries full args — IDE can render details, got: {first_call}"
    );
    // Один результат в моке — ровно один completed update с превью.
    assert_eq!(
        updates.len(),
        1,
        "result completes lifecycle, got: {updates:?}"
    );
    assert_eq!(updates[0]["status"], "completed");
    assert_eq!(
        updates[0]["toolCallId"], calls[0]["toolCallId"],
        "update addresses the same card — lifecycle paired"
    );
    // _meta.platform — протокольно легальное расширение ACP: provenance + deep-links.
    let first = &calls[0];
    assert!(
        first["_meta"]["platform"]["host"].is_string(),
        "tool call carries platform provenance, got: {first}"
    );
    let links = updates[0]["_meta"]["platform"]["deepLinks"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    assert!(
        links.iter().any(|l| l
            .as_str()
            .unwrap_or("")
            .contains("/worktracker/api/v1/work-items/wi-77")),
        "canonical object deep-link extracted from result, got: {links:?}"
    );
}

#[test]
fn golden_platform_slash_commands_hit_canonical_rest_mirrors() {
    // /tasks, /task, /docs — платформенные команды клиента через canonical REST-mirrors
    // (канон архитектуры: HTTP-зеркала команд существуют именно для SDK/CLI). LLM
    // платформы не вызывается: slash-команды исполняются клиентом целиком.
    let workspace = tempfile::tempdir().unwrap();
    let (port, sends) = spawn_session_catalog_mock();
    let mut h = start_harness_no_prompt(port, workspace.path(), false);

    use std::io::BufRead;
    // Честное ожидание: читаем до ответа именно этого prompt'а, собирая чанки.
    let drain_until = |h: &mut CancelHarness, prompt_id: u64| -> String {
        let mut out = String::new();
        for _ in 0..60 {
            let mut line = String::new();
            if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
                break;
            }
            let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
                continue;
            };
            if frame["method"] == "session/update"
                && frame["params"]["update"]["sessionUpdate"] == "agent_message_chunk"
            {
                out.push_str(
                    frame["params"]["update"]["content"]["text"]
                        .as_str()
                        .unwrap_or(""),
                );
            }
            if frame.get("method").is_none()
                && frame.get("id").and_then(|v| v.as_u64()) == Some(prompt_id)
            {
                break;
            }
        }
        out
    };

    // /tasks — список открытых задач с id и состояниями.
    h.send(&serde_json::json!({"jsonrpc":"2.0","id":10,"method":"session/prompt","params":{"sessionId":h.session_id.clone(),"prompt":[{"type":"text","text":"/tasks"}]}}));
    let joined = drain_until(&mut h, 10);
    assert!(
        joined.contains("Починить CI"),
        "tasks listed, got: {joined}"
    );
    assert!(joined.contains("wi-1"), "task ids visible, got: {joined}");
    assert!(
        joined.contains("in_progress"),
        "states visible, got: {joined}"
    );

    // /task <заголовок> — создание: вся строка заголовок, мок подтверждает canonical POST.
    h.send(&serde_json::json!({"jsonrpc":"2.0","id":11,"method":"session/prompt","params":{"sessionId":h.session_id.clone(),"prompt":[{"type":"text","text":"/task развернуть staging окружение"}]}}));
    let joined = drain_until(&mut h, 11);
    assert!(
        joined.contains("Задача создана"),
        "creation confirmed, got: {joined}"
    );
    assert!(
        joined.contains("wi-42"),
        "new task id surfaced, got: {joined}"
    );
    assert!(
        sends
            .lock()
            .unwrap()
            .iter()
            .any(|s| s == "create-work-item:развернуть staging окружение"),
        "canonical REST-mirror POST with full-line title, got: {:?}",
        sends.lock().unwrap()
    );

    // /docs — последние документы office.
    h.send(&serde_json::json!({"jsonrpc":"2.0","id":12,"method":"session/prompt","params":{"sessionId":h.session_id.clone(),"prompt":[{"type":"text","text":"/docs"}]}}));
    let joined = drain_until(&mut h, 12);
    assert!(
        joined.contains("Спецификация API"),
        "documents listed, got: {joined}"
    );
    assert!(
        joined.contains("doc-1"),
        "document ids visible, got: {joined}"
    );
}

#[test]
fn golden_cancel_during_permission_commits_cancelled_results() {
    // ИНВАРИАНТ end-to-end: отмена на permission-карточке → файл НЕ написан,
    // stop_reason cancelled, а коммит с cancelled-маркером ДОСТАВЛЕН платформе —
    // волна не висит сервером. Это и есть «продуманная один раз» семантика.
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([
        { "tool_call_id": "tc-1", "name": "local_write", "arguments": { "path": "wave-created.txt", "content": "x" } }
    ]);
    let (port, commits, cancels) = spawn_wave_mock_recording([calls]);
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut cancelled_stop = false;
    let mut frames = 0;
    let started = std::time::Instant::now();
    while frames < 120 && !cancelled_stop {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/request_permission" {
            // Не отвечаем на карточку — вместо этого отменяем turn. Агент обязан
            // выйти из ожидания permission САМ по флагу, не дожидаясь резолва IDE.
            h.send_cancel();
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            assert_eq!(
                frame["result"]["stopReason"], "cancelled",
                "spec: stop_reason cancelled обязателен после session/cancel, got: {frame}"
            );
            cancelled_stop = true;
        }
    }
    assert!(
        cancelled_stop,
        "prompt must complete after cancel, frames={frames}"
    );
    assert!(
        started.elapsed() < std::time::Duration::from_secs(10),
        "cancel must be prompt, not hang on permission resolution"
    );
    assert!(
        !workspace.path().join("wave-created.txt").exists(),
        "cancelled write must never touch the disk"
    );
    // Инвариант once-claimed-always-committed — верификация тела коммита.
    let recorded = commits.lock().unwrap();
    assert!(
        recorded.iter().any(|body| body.contains("\"cancelled\"")),
        "platform must receive cancelled results — wave must not hang server-side, commits: {}",
        recorded.len()
    );
    drop(recorded);
    // ЕДИНАЯ ОТМЕНА — ключевой инвариант платформы: сервер обязан получить tasks/cancel,
    // иначе генерация продолжала бы жечь токены после отмены в IDE. Fire-and-forget —
    // ждём доставку коротким опросом.
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(3);
    loop {
        let server_cancels = cancels.lock().unwrap();
        if server_cancels
            .iter()
            .any(|body| body.contains("CancelTask") && body.contains("task-1"))
        {
            break;
        }
        drop(server_cancels);
        if std::time::Instant::now() > deadline {
            panic!(
                "server must receive CancelTask for task-1 — unified cancellation is the platform invariant, got: {}",
                cancels.lock().unwrap().len()
            );
        }
        std::thread::sleep(std::time::Duration::from_millis(25));
    }
}

#[test]
fn golden_interruption_by_new_prompt_cancels_old_turn_and_starts_immediately() {
    // КЕЙС 18a — перебивание новым промптом mid-turn, верхняя планка чатов:
    // пользователь пишет, пока агент ждёт permission. Старый turn обязан честно
    // свернуться (cancelled + серверный CancelTask), новый — стартовать НЕМЕДЛЕННО
    // и довести работу до конца. Пользователь никогда не ждёт «пока освободится».
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([
        { "tool_call_id": "tc-1", "name": "local_write", "arguments": { "path": "wave-created.txt", "content": "x" } }
    ]);
    // Новый запрос — новый вызов. Повтор tc-1 обязан вернуть сохранённую отмену.
    let mut next = calls.clone();
    next[0]["tool_call_id"] = "tc-2".into();
    let (port, _commits, cancels) = spawn_wave_mock_recording([calls, next]);
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut first_cancelled = false;
    let mut second_end_turn = false;
    let mut second_prompt_sent = false;
    let mut first_permission_seen = false;
    let mut frames = 0;
    let started = std::time::Instant::now();
    while frames < 200 && !(first_cancelled && second_end_turn) {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/request_permission" {
            if !first_permission_seen {
                // Первый permission НЕ отвечаем — вместо этого перебиваем новым prompt'ом.
                first_permission_seen = true;
                second_prompt_sent = true;
                h.send(&serde_json::json!({
                    "jsonrpc": "2.0", "id": 4, "method": "session/prompt",
                    "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "стой, лучше сделай по-другому" }] }
                }));
            } else {
                // Permission уже от второго turn'а — разрешаем, работа должна завершиться.
                let id = frame["id"].clone();
                h.send(&serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
                }));
            }
            continue;
        }
        // Ответы на prompt'ы — кадры без method: id 3 — первый turn, id 4 — перебивающий.
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            assert_eq!(
                frame["result"]["stopReason"], "cancelled",
                "перебитый turn обязан завершиться cancelled, got: {frame}"
            );
            first_cancelled = true;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(4) {
            assert_eq!(
                frame["result"]["stopReason"], "end_turn",
                "перебивающий turn обязан довести работу до конца, got: {frame}"
            );
            second_end_turn = true;
        }
    }
    assert!(second_prompt_sent, "scenario must reach interruption");
    assert!(
        first_cancelled,
        "перебитый turn обязан завершиться, frames={frames}"
    );
    assert!(
        second_end_turn,
        "перебивающий turn обязан завершиться end_turn, frames={frames}"
    );
    assert!(
        started.elapsed() < std::time::Duration::from_secs(15),
        "перебивание обязано быть мгновенным — никакого ожидания очереди"
    );
    // Работа выполнена ровно один раз — перебивающим turn'ом, не перебитым.
    assert!(
        workspace.path().join("wave-created.txt").exists(),
        "перебивающий turn обязан выполнить работу после разрешения"
    );
    // Единая серверная отмена: перебитый task получил CancelTask — генерация не жжёт токены.
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(3);
    loop {
        if cancels
            .lock()
            .unwrap()
            .iter()
            .any(|b| b.contains("CancelTask"))
        {
            break;
        }
        if std::time::Instant::now() > deadline {
            panic!(
                "interruption must fire server-side CancelTask — unified cancellation invariant"
            );
        }
        std::thread::sleep(std::time::Duration::from_millis(25));
    }
}

#[test]
fn golden_stale_cancel_outside_turn_is_dropped() {
    // Конструктивная защита от stale cancel: cancel ДО начала turn'а отбрасывается —
    // последующий prompt исполняется полностью, файл пишется, stop end_turn.
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_wave_mock_platform(workspace.path());
    // Variant-сценарий: cancel инъецируется МЕЖДУ установлением сессии и prompt —
    // boot только до session/new, дальше управление вручную.
    let mut child = spawn_agent(port);
    let stdin = child.stdin.take().unwrap();
    let stdout = std::io::BufReader::new(child.stdout.take().unwrap());
    let mut h = CancelHarness {
        child,
        stdin,
        stdout,
        session_id: String::new(),
        boot_notifications: Vec::new(),
    };
    h.send(&initialize_frame_with_fs(1, false));
    h.boot_session_only(&workspace.path().to_string_lossy());
    // Stale cancel: turn ещё не начался — обязан быть отброшен конструктивно.
    h.send_cancel();
    h.send(&serde_json::json!({
        "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
        "params": { "sessionId": h.session_id, "prompt": [{ "type": "text", "text": "выполни" }] }
    }));

    use std::io::BufRead;
    let mut prompt_done = false;
    let mut end_turn = false;
    let mut frames = 0;
    while frames < 120 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/request_permission" {
            let id = frame["id"].clone();
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
            end_turn = frame["result"]["stopReason"] == "end_turn";
        }
    }
    assert!(prompt_done, "prompt must complete, frames={frames}");
    assert!(
        end_turn,
        "stale cancel must NOT kill the turn — end_turn expected"
    );
    assert!(
        workspace.path().join("wave-created.txt").exists(),
        "wave must execute fully — stale cancel is dropped constructively"
    );
}

#[test]
fn golden_double_cancel_is_benign() {
    // Двойной cancel (пользователь жмёт stop дважды, или IDE шлёт повтор) —
    // идемпотентно: тот же корректный исход, никаких паник и рассинхрона.
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([
        { "tool_call_id": "tc-1", "name": "local_write", "arguments": { "path": "wave-created.txt", "content": "x" } }
    ]);
    let (port, _commits, _cancels) = spawn_wave_mock_recording([calls]);
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut cancelled_stop = false;
    let mut frames = 0;
    while frames < 120 && !cancelled_stop {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/request_permission" {
            h.send_cancel();
            h.send_cancel();
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            assert_eq!(frame["result"]["stopReason"], "cancelled", "got: {frame}");
            cancelled_stop = true;
        }
    }
    assert!(
        cancelled_stop,
        "double cancel must resolve cleanly, frames={frames}"
    );
}

#[test]
fn golden_tool_call_status_lifecycle_streamed_to_ide() {
    // Статусная модель исполнения: полный ToolCall in_progress при старте,
    // ToolCallUpdate completed с выводом при завершении — IDE рисует живой лейфайкл.
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_wave_mock_platform(workspace.path());
    let mut h = start_cancel_harness(port, workspace.path(), false);

    use std::io::BufRead;
    let mut saw_in_progress = false;
    let mut saw_completed = false;
    let mut prompt_done = false;
    let mut frames = 0;
    while frames < 140 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame["method"] == "session/request_permission" {
            let id = frame["id"].clone();
            h.send(&serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame["method"] == "session/update" {
            let update = &frame["params"]["update"];
            match update["sessionUpdate"].as_str().unwrap_or("") {
                "tool_call" if update["status"] == "in_progress" => saw_in_progress = true,
                "tool_call_update" if update["status"] == "completed" => saw_completed = true,
                _ => {}
            }
            continue;
        }
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    assert!(prompt_done, "prompt must complete, frames={frames}");
    assert!(
        saw_in_progress,
        "IDE must see tool call start as in_progress"
    );
    assert!(saw_completed, "IDE must see tool call completion");
}

/// Mock-платформа с бесконечным SSE-стримом: первые фреймы уходят, затем тишина —
/// генерация «думает». Единственный способ проверить отмену read-фазы честно.
fn spawn_hanging_stream_mock() -> u16 {
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    listener.set_nonblocking(true).unwrap();
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    std::thread::spawn(move || {
        rt.block_on(async move {
            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                tokio::spawn(async move {
                    use tokio::io::{AsyncReadExt, AsyncWriteExt};
                    let mut buf = vec![0u8; 16384];
                    let n = socket.read(&mut buf).await.unwrap_or(0);
                    if n == 0 { return; }
                    let head = String::from_utf8_lossy(&buf[..n]).to_string();
                    let first_line = head.lines().next().unwrap_or("").to_string();
                    if let Some(body) = mock_registry_body(&first_line) {
                        let response = format!(
                            "HTTP/1.1 200 OK\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                            body.len(), body
                        );
                        socket.write_all(response.as_bytes()).await.ok();
                        return;
                    }
                    if first_line.contains("/flows/api/v1/flows") {
                        let body = lara_flow_page();
                        let response = format!(
                            "HTTP/1.1 200 OK\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                            body.len(), body
                        );
                        socket.write_all(response.as_bytes()).await.ok();
                        return;
                    }
                    // SSE: working + текстовый чанк уходят (в IDE прилетает session/update —
                    // точка инжекции отмены), потом молчание навсегда — сокет НЕ закрывается.
                    let f1 = serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}});
                    let f2 = serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"task-1","contextId":"ctx-1","artifact":{"parts":[{"kind":"text","text":"начало генерации…"}]}}}});
                    let sse = format!("data: {}\n\ndata: {}\n\n", serde_json::to_string(&f1).unwrap(), serde_json::to_string(&f2).unwrap());
                    let response = format!(
                        "HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ntransfer-encoding: chunked\r\n\r\n{:x}\r\n{}\r\n",
                        sse.len(), sse
                    );
                    socket.write_all(response.as_bytes()).await.ok();
                    // Молчим вечно — сокет живёт, генерация «не заканчивается».
                    loop {
                        tokio::time::sleep(std::time::Duration::from_secs(60)).await;
                    }
                });
            }
        });
    });
    port
}

#[test]
fn golden_cancel_during_initial_stream_returns_promptly() {
    // Самый частый кейс отмены: пользователь останавливает долгую генерацию.
    // Read-фаза прерывается по флагу — prompt возвращается быстро с cancelled,
    // а не висит до конца бесконечного стрима. Триггер — первый чанк генерации
    // в IDE: детерминированный маркер активного turn'а, ноль гонок инъекции.
    let port = spawn_hanging_stream_mock();
    let workspace = tempfile::tempdir().unwrap();
    let mut h = start_cancel_harness(port, workspace.path(), false);
    let started = std::time::Instant::now();

    use std::io::BufRead;
    let mut prompt_done = false;
    let mut cancel_sent = false;
    let mut frames = 0;
    while frames < 60 && !prompt_done {
        let mut line = String::new();
        if h.stdout.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        frames += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else {
            continue;
        };
        if frame.get("method").is_none() && frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            assert_eq!(frame["result"]["stopReason"], "cancelled", "got: {frame}");
            prompt_done = true;
            continue;
        }
        // Генерация пошла (чанк в IDE) — отмена попадает точно в активный turn.
        if !cancel_sent
            && frame["method"] == "session/update"
            && frame["params"]["update"]["sessionUpdate"] == "agent_message_chunk"
        {
            cancel_sent = true;
            h.send_cancel();
        }
    }
    assert!(cancel_sent, "test must inject cancel during streaming");
    assert!(
        prompt_done,
        "cancelled prompt must complete — not hang on infinite stream, frames={frames}"
    );
    assert!(
        started.elapsed() < std::time::Duration::from_secs(8),
        "cancel must interrupt generation promptly, took {:?}",
        started.elapsed()
    );
}
