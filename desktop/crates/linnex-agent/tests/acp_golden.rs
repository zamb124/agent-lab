//! Golden-тесты протокола ACP: живой subprocess linnex-agent, точные JSON-RPC кадры.
//! Это reference-client уровня 1 матрицы тестирования — гарантирует корректность
//! для всех IDE разом (они говорят одним протоколом), без IDE на машине разработчика.

use std::io::Write;
use std::process::{Command, Stdio};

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
        // Изоляция от keychain машины разработчика: file-fallback в несуществующий
        // путь — кредов гарантированно нет, залогиненный компаньон не влияет на тесты.
        let isolated_creds = std::env::temp_dir()
            .join(format!("linnex-golden-no-creds-{}", std::process::id()))
            .join("credentials.json");
        let mut cmd = Command::new(bin);
        cmd.env("LINNEX_CREDENTIALS_FILE", isolated_creds.to_string_lossy().to_string());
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
                        ("200 OK", serde_json::json!({"items":[{"flow_id":"lara-flow","name":"Lara"}]}).to_string())
                    } else if first_line.contains("/flows/api/v1/lara-flow") {
                        let frames = [
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"task":{"id":"task-1","contextId":"ctx-1","status":{"state":"working"}}}}),
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"artifactUpdate":{"taskId":"task-1","contextId":"ctx-1","artifact":{"parts":[{"kind":"text","text":"Ответ платформы"}]}}}}),
                            serde_json::json!({"jsonrpc":"2.0","id":"r","result":{"statusUpdate":{"taskId":"task-1","contextId":"ctx-1","final":true,"status":{"state":"completed"}}}}),
                        ];
                        let sse: String = frames.iter().map(|f| format!("data: {}\n\n", serde_json::to_string(f).unwrap())).collect();
                        ("200 OK", sse)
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
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let mut child = Command::new(bin)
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

    send(initialize_frame(1));
    // initialize → discovery → session → prompt — читаем до финального prompt-ответа
    use std::io::BufRead;
    let mut session_id = String::new();
    let mut saw_platform_text = false;
    let mut prompt_answered = false;
    let mut frames_read = 0;
    // Фаза session/new после initialize
    let mut sent_session = false;
    let mut sent_prompt = false;
    while frames_read < 60 && !prompt_answered {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };
        if frame.get("id").and_then(|v| v.as_u64()) == Some(1) && !sent_session {
            sent_session = true;
            let dir = tempfile::tempdir().unwrap();
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 2, "method": "session/new",
                "params": { "cwd": dir.path().to_string_lossy(), "mcpServers": [] }
            }));
            std::mem::forget(dir);
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && !sent_prompt {
            session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
            sent_prompt = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "расскажи статус" }] }
            }));
            continue;
        }
        if frame["method"] == "session/update" {
            let update = serde_json::to_string(&frame).unwrap_or_default();
            if update.contains("Ответ платформы") {
                saw_platform_text = true;
            }
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_answered = true;
            assert_eq!(frame["result"]["stopReason"], "end_turn");
        }
    }
    let _ = child.kill();
    assert!(prompt_answered, "prompt must complete within frame budget");
    assert!(saw_platform_text, "IDE must receive platform response text as stream");
}


// ---------- Capstone фазы 3: client-tools wave → permission → исполнение в jail ----------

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
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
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
                        let record = serde_json::json!({
                            "items": [{
                                "record": {
                                    "task_id": "task-1", "context_id": "ctx-1",
                                    "session_id": "s-1", "flow_id": "lara-flow",
                                    "calls": calls,
                                    "created_at": "2026-01-01T00:00:00Z"
                                },
                                "claimed_by": null
                            }]
                        });
                        ("200 OK", record.to_string())
                    } else if first_line.contains("/client-tools/claim") {
                        claimed.store(true, std::sync::atomic::Ordering::SeqCst);
                        ("200 OK", serde_json::json!({"granted": true}).to_string())
                    } else if first_line.contains("/flows/api/v1/flows") {
                        ("200 OK", serde_json::json!({"items":[{"flow_id":"lara-flow","name":"Lara"}]}).to_string())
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
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let mut child = Command::new(bin)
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
    let mut continuation_streamed = false;
    let mut prompt_done = false;
    let mut sent_session = false;
    let mut sent_prompt = false;
    let mut frames_read = 0;
    let cwd = workspace.path().to_string_lossy().to_string();
    let mut session_id = String::new();

    // Клиент без fs capabilities: исполнение обязано уйти в jail ядра.
    send(initialize_frame_with_fs(1, false));
    while frames_read < 120 && !prompt_done {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };

        // Отвечаем на permission-запросы как IDE: разрешаем однократно.
        if frame["method"] == "session/request_permission" {
            permission_requested = true;
            let id = frame["id"].clone();
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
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
        if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && !sent_prompt {
            session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
            sent_prompt = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "создай файл" }] }
            }));
            continue;
        }
        if frame["method"] == "session/update" {
            let update = serde_json::to_string(&frame).unwrap_or_default();
            if update.contains("Файл создан") {
                continuation_streamed = true;
            }
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    let _ = child.kill();

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(permission_requested, "IDE must receive session/request_permission for local_write");
    assert!(
        workspace.path().join("wave-created.txt").exists(),
        "wave must execute in jail: file created in workspace cwd"
    );
    assert_eq!(
        std::fs::read_to_string(workspace.path().join("wave-created.txt")).unwrap(),
        "wave-executed"
    );
    assert!(continuation_streamed, "wave continuation must stream into IDE");
}

/// Гибридное исполнение: когда IDE объявляет fs.write — local_write делегируется
/// в редактор (нативные diff), а НЕ в jail. Harness исполняет роль файловой системы
/// IDE: файл на диске появляться НЕ должен, но платформа получает успешный результат.
#[test]
fn golden_hybrid_write_delegates_to_ide_when_capable() {
    let workspace = tempfile::tempdir().unwrap();
    let port = spawn_wave_mock_platform(workspace.path());
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let isolated_creds = std::env::temp_dir()
        .join(format!("linnex-golden-no-creds-{}", std::process::id()))
        .join("credentials.json");
    let mut child = Command::new(bin)
        .env("LINNEX_HOST", format!("http://127.0.0.1:{port}"))
        .env("LINNEX_API_KEY", "test-key")
        .env("LINNEX_CREDENTIALS_FILE", isolated_creds.to_string_lossy().to_string())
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
    let cwd = workspace.path().to_string_lossy().to_string();
    let mut ide_write_received = false;
    let mut prompt_done = false;
    let mut sent_session = false;
    let mut sent_prompt = false;
    let mut session_id = String::new();
    let mut frames_read = 0;

    send(initialize_frame(1));
    while frames_read < 120 && !prompt_done {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };

        // Отвечаем как IDE на все клиентские запросы агента.
        if frame["method"] == "session/request_permission" {
            let id = frame["id"].clone();
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": id,
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame["method"] == "fs/write_text_file" {
            ide_write_received = true;
            // Контракт: путь абсолютный внутри workspace проекта, контент из вызова.
            assert!(
                frame["params"]["path"].as_str().unwrap_or("").contains("wave-created.txt"),
                "IDE write must carry resolved workspace path: {frame}"
            );
            assert_eq!(frame["params"]["content"], "wave-executed");
            let id = frame["id"].clone();
            send(serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": {} }));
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
        if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && !sent_prompt {
            session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
            sent_prompt = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "создай файл" }] }
            }));
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    let _ = child.kill();

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(ide_write_received, "write must be delegated to IDE when fs capability is on");
    // Ключевой инвариант гибрида: исполнитель — IDE, jail файл НЕ создаёт.
    assert!(
        !workspace.path().join("wave-created.txt").exists(),
        "jail must NOT write when IDE executes — single executor semantics"
    );
}

/// Terminal-делегирование: local_shell при caps.terminal исполняется живым терминалом
/// IDE — create/wait/output/release цикл. Harness исполняет роль терминала редактора.
#[test]
fn golden_hybrid_shell_delegates_to_ide_terminal() {
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([{ "tool_call_id": "tc-sh", "name": "local_shell", "arguments": {
        "command": "echo hello-from-ide", "timeout_seconds": 10
    } }]);
    let port = spawn_wave_mock_with_calls(workspace.path(), calls);
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let isolated_creds = std::env::temp_dir()
        .join(format!("linnex-golden-no-creds-{}", std::process::id()))
        .join("credentials.json");
    let mut child = Command::new(bin)
        .env("LINNEX_HOST", format!("http://127.0.0.1:{port}"))
        .env("LINNEX_API_KEY", "test-key")
        .env("LINNEX_CREDENTIALS_FILE", isolated_creds.to_string_lossy().to_string())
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
    let cwd = workspace.path().to_string_lossy().to_string();
    let mut terminal_created = false;
    let mut output_requested = false;
    let mut released = false;
    let mut prompt_done = false;
    let mut sent_session = false;
    let mut sent_prompt = false;
    let mut session_id = String::new();
    let mut frames_read = 0;

    send(initialize_frame(1)); // fs+terminal caps on
    while frames_read < 160 && !prompt_done {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };
        let method = frame["method"].as_str().unwrap_or("");
        let id = frame["id"].clone();

        match method {
            "session/request_permission" => {
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
                }));
            }
            "terminal/create" => {
                terminal_created = true;
                let cmd = frame["params"]["command"].as_str().unwrap_or("");
                assert!(cmd.contains("sh") || cmd.contains("bash") || cmd.contains("powershell"),
                    "shell resolve must produce platform shell, got: {cmd}");
                let args_str = serde_json::to_string(&frame["params"]["args"]).unwrap_or_default();
                assert!(args_str.contains("echo hello-from-ide"), "user command in args: {args_str}");
                assert!(frame["params"]["cwd"].as_str().unwrap_or("").len() > 1, "cwd must be set");
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "terminalId": "term-1" }
                }));
            }
            "terminal/wait_for_exit" => {
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "exitStatus": { "exitCode": 0, "signal": null } }
                }));
            }
            "terminal/output" => {
                output_requested = true;
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "output": "hello-from-ide\n", "truncated": false,
                                "exitStatus": { "exitCode": 0, "signal": null } }
                }));
            }
            "terminal/release" => {
                released = true;
                send(serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": {} }));
            }
            _ => {}
        }
        if method.is_empty() {
            if frame.get("id").and_then(|v| v.as_u64()) == Some(1) && !sent_session {
                sent_session = true;
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": 2, "method": "session/new",
                    "params": { "cwd": cwd, "mcpServers": [] }
                }));
                continue;
            }
            if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && !sent_prompt {
                session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
                sent_prompt = true;
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                    "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "выполни команду" }] }
                }));
                continue;
            }
            if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
                prompt_done = true;
            }
        }
    }
    let _ = child.kill();

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(terminal_created, "shell must create IDE terminal when caps.terminal");
    assert!(output_requested, "output must be read back from IDE terminal");
    assert!(released, "terminal must be released — no resource leak in IDE");
}

/// Интерактивная команда, вечно ждущая stdin (корнер-кейс #9): waitForExit не отвечает,
/// timeout срабатывает, агент шлёт kill — волна не висит. Честный timeout вместо
/// вечного ожидания — там, где конкуренты молча зависают.
#[test]
fn golden_hybrid_shell_timeout_kills_terminal() {
    let workspace = tempfile::tempdir().unwrap();
    let calls = serde_json::json!([{ "tool_call_id": "tc-hang", "name": "local_shell", "arguments": {
        "command": "read x", "timeout_seconds": 1
    } }]);
    let port = spawn_wave_mock_with_calls(workspace.path(), calls);
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let isolated_creds = std::env::temp_dir()
        .join(format!("linnex-golden-no-creds-{}", std::process::id()))
        .join("credentials.json");
    let mut child = Command::new(bin)
        .env("LINNEX_HOST", format!("http://127.0.0.1:{port}"))
        .env("LINNEX_API_KEY", "test-key")
        .env("LINNEX_CREDENTIALS_FILE", isolated_creds.to_string_lossy().to_string())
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
    let cwd = workspace.path().to_string_lossy().to_string();
    let mut kill_sent = false;
    let mut prompt_done = false;
    let mut sent_session = false;
    let mut sent_prompt = false;
    let mut session_id = String::new();
    let mut frames_read = 0;

    send(initialize_frame(1));
    while frames_read < 160 && !prompt_done {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };
        let method = frame["method"].as_str().unwrap_or("");
        let id = frame["id"].clone();

        match method {
            "session/request_permission" => {
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
                }));
            }
            "terminal/create" => {
                send(serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": { "terminalId": "term-hang" } }));
            }
            "terminal/wait_for_exit" => {
                // Намеренно НЕ отвечаем — процесс «висит», как интерактивная команда.
            }
            "terminal/kill" => {
                kill_sent = true;
                send(serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": {} }));
            }
            "terminal/output" => {
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": id,
                    "result": { "output": "", "truncated": false, "exitStatus": null }
                }));
            }
            "terminal/release" => {
                send(serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": {} }));
            }
            _ => {}
        }
        if method.is_empty() {
            if frame.get("id").and_then(|v| v.as_u64()) == Some(1) && !sent_session {
                sent_session = true;
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": 2, "method": "session/new",
                    "params": { "cwd": cwd, "mcpServers": [] }
                }));
                continue;
            }
            if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && !sent_prompt {
                session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
                sent_prompt = true;
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                    "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "выполни" }] }
                }));
                continue;
            }
            if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
                prompt_done = true;
            }
        }
    }
    let _ = child.kill();

    assert!(prompt_done, "wave must NOT hang on interactive command — timeout path, frames={frames_read}");
    assert!(kill_sent, "hung terminal must be killed after timeout");
}


// ---------- Фаза 4: session modes — проекция PermissionMode в нативный переключатель IDE ----------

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
    let mut child = Command::new(bin)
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
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };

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
            session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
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
        if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    let _ = child.kill();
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
    assert!(run.permission_requested, "first call in ask mode must still ask");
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
        updated.as_array().map(|a| a.iter().any(|o| o["id"] == "mode" && o["currentValue"] == "allow_all")).unwrap_or(false),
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
    assert!(resp["error"].is_object(), "unknown config option must error, got: {resp}");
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
    let bin = env!("CARGO_BIN_EXE_linnex-agent");
    let mut child = Command::new(bin)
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
    let mut permission_count = 0;
    let mut mode_switch_sent = false;
    let mut mode_switch_confirmed = false;
    let mut prompt_done = false;
    let mut sent_session = false;
    let mut sent_prompt = false;
    let mut frames_read = 0;
    let cwd = workspace.path().to_string_lossy().to_string();
    let mut session_id = String::new();
    let mut pending_permission: Option<serde_json::Value> = None;

    send(initialize_frame_with_fs(1, false));
    while frames_read < 140 && !prompt_done {
        let mut line = String::new();
        if stdout.read_line(&mut line).unwrap_or(0) == 0 { break; }
        frames_read += 1;
        let Ok(frame) = serde_json::from_str::<serde_json::Value>(line.trim()) else { continue };

        if frame["method"] == "session/request_permission" {
            permission_count += 1;
            if !mode_switch_sent {
                // Mid-turn переключение: шлём set_mode ДО ответа на permission и ждём
                // его подтверждения — детерминированный порядок записи в ячейку.
                mode_switch_sent = true;
                pending_permission = Some(frame["id"].clone());
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": 5, "method": "session/set_mode",
                    "params": { "sessionId": session_id, "modeId": "allow_all" }
                }));
                continue;
            }
            // Permission для второго вызова — нарушение семантики: allow_all уже активен.
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": frame["id"],
                "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
            }));
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(5) {
            // Режим записан — теперь отвечаем на первый permission.
            mode_switch_confirmed = true;
            if let Some(perm_id) = pending_permission.take() {
                send(serde_json::json!({
                    "jsonrpc": "2.0", "id": perm_id,
                    "result": { "outcome": { "outcome": "selected", "optionId": "allow_once" } }
                }));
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
        if frame.get("id").and_then(|v| v.as_u64()) == Some(2) && !sent_prompt {
            session_id = frame["result"]["sessionId"].as_str().unwrap_or("").to_string();
            sent_prompt = true;
            send(serde_json::json!({
                "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                "params": { "sessionId": session_id, "prompt": [{ "type": "text", "text": "выполни" }] }
            }));
            continue;
        }
        if frame.get("id").and_then(|v| v.as_u64()) == Some(3) {
            prompt_done = true;
        }
    }
    let _ = child.kill();

    assert!(prompt_done, "prompt must complete, frames={frames_read}");
    assert!(mode_switch_confirmed, "mid-turn set_mode must be processed during wave");
    assert_eq!(
        permission_count, 1,
        "exactly the first call must ask — second call executes under allow_all from mid-turn switch"
    );
    assert!(workspace.path().join("wave-created.txt").exists(), "first file written");
    assert!(workspace.path().join("second.txt").exists(), "second file written without asking");
}
