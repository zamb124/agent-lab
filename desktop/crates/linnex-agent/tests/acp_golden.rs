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
        let bin = env!("CARGO_BIN_EXE_linnex-agent");
        let mut child = Command::new(bin)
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
    serde_json::json!({
        "jsonrpc": "2.0",
        "id": id,
        "method": "initialize",
        "params": {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": { "readTextFile": true, "writeTextFile": true },
                "terminal": true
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
fn golden_session_new_and_prompt_roundtrip() {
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
    assert!(!session_id.is_empty());

    h.send(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "session/prompt",
        "params": {
            "sessionId": session_id,
            "prompt": [{ "type": "text", "text": "ping" }]
        }
    }));
    let (resp, notifications) = h.read_response(3);
    assert_eq!(resp["result"]["stopReason"], "end_turn");
    // Потоковые чанки ответа должны прийти как нотификации до финального ответа.
    let chunks: Vec<_> = notifications
        .iter()
        .filter(|f| f["method"] == "session/update")
        .collect();
    assert!(
        !chunks.is_empty(),
        "agent must stream session/update notifications"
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
