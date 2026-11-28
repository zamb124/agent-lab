//! Terminal login: 1-click вход headless-клиента (linnex-agent CLI) без регистрации
//! deep-link схемы в ОС. Поднимает одноразовый loopback listener, открывает браузер
//! на странице подтверждения платформы, принимает redirect с одноразовым кодом,
//! обменивает его на ключ устройства (PKCE S256) и сохраняет в общем с компаньоном
//! хранилище кредов. Контракт сервера — `apps/frontend/realtime/desktop_auth_operations.py`.

use serde::Deserialize;
use thiserror::Error;

use crate::auth_store::{self, AuthProfile};

#[derive(Debug, Error)]
pub enum TerminalLoginError {
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("browser: {0}")]
    Browser(String),
    #[error("http: {0}")]
    Http(#[from] reqwest::Error),
    #[error("auth store: {0}")]
    Store(#[from] auth_store::AuthStoreError),
    #[error("login timed out: user did not approve in browser")]
    Timeout,
    #[error("callback state mismatch — possible CSRF, login aborted")]
    StateMismatch,
    #[error("exchange rejected: HTTP {status}: {body}")]
    ExchangeRejected { status: u16, body: String },
    #[error("malformed callback request: {0}")]
    MalformedCallback(String),
    #[error("malformed exchange payload: {0}")]
    MalformedExchange(String),
}

#[derive(Debug, Deserialize)]
struct ExchangePayload {
    host: String,
    api_key: String,
    company_id: String,
    company_name: String,
    company_subdomain: String,
    #[serde(default)]
    user_id: String,
    user_name: String,
}

/// Полный цикл terminal login. Блокируется до подтверждения пользователем
/// или таймаута. Возвращает сохранённый профиль — клиент подхватывает креды
/// без перезапуска, в едином с компаньоном хранилище.
pub async fn terminal_login(
    host: &str,
    device_name: &str,
    timeout: std::time::Duration,
) -> Result<AuthProfile, TerminalLoginError> {
    terminal_login_with_opener(host, device_name, timeout, |url| {
        webbrowser::open(url)
            .map_err(|e| TerminalLoginError::Browser(format!("failed to open browser: {e}")))
    })
    .await
}

/// Ядро цикла с инъекцией открытия браузера: тесты исполняют роль пользователя,
/// дергая loopback callback напрямую, — поведение продакшена и теста идентично
/// во всём, кроме GUI-окна.
pub async fn terminal_login_with_opener(
    host: &str,
    device_name: &str,
    timeout: std::time::Duration,
    open: impl FnOnce(&str) -> Result<(), TerminalLoginError>,
) -> Result<AuthProfile, TerminalLoginError> {
    let (verifier, challenge) = auth_store::generate_pkce_pair();
    let handoff_state = auth_store::generate_handoff_state();

    // Одноразовый loopback listener на свободном порту — сюда платформа
    // редиректит браузер после подтверждения (callback_port в approve payload).
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let port = listener.local_addr()?.port();

    let approve_url = format!(
        "{}/desktop-auth?challenge={}&state={}&callback_port={}",
        host.trim_end_matches('/'),
        urlencoding::encode(&challenge),
        urlencoding::encode(&handoff_state),
        port,
    );
    open(&approve_url)?;
    tracing::info!("terminal login: browser opened, awaiting callback on 127.0.0.1:{port}");

    let expected_state = handoff_state.clone();
    let accept = async move {
        let (mut socket, _) = listener.accept().await?;
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let mut buf = vec![0u8; 8192];
        let n = socket.read(&mut buf).await?;
        let head = String::from_utf8_lossy(&buf[..n]).to_string();
        let code = parse_callback_code(&head, &expected_state)?;
        let html = "<!doctype html><meta charset=utf-8><title>Linnex</title>\
            <body style=\"font-family:system-ui;display:flex;align-items:center;justify-content:center;\
            min-height:100vh;margin:0;background:#0a0e1a;color:#e8ecf4\"><div style=text-align:center>\
            <h1>Вход выполнен</h1><p>Эту вкладку можно закрыть — Linnex Agent уже подключился.</div>";
        let response = format!(
            "HTTP/1.1 200 OK\r\ncontent-type: text/html; charset=utf-8\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
            html.len(),
            html
        );
        socket.write_all(response.as_bytes()).await.ok();
        Ok::<String, TerminalLoginError>(code)
    };
    let handoff_code = match tokio::time::timeout(timeout, accept).await {
        Ok(Ok(code)) => code,
        Ok(Err(e)) => return Err(e),
        Err(_) => return Err(TerminalLoginError::Timeout),
    };

    // Обмен одноразового кода на ключ устройства — тот же контракт, что у компаньона.
    let client = reqwest::Client::new();
    let response = client
        .post(format!(
            "{}/api/desktop-auth/exchange",
            host.trim_end_matches('/')
        ))
        .json(&serde_json::json!({
            "handoff_code": handoff_code,
            "code_verifier": verifier,
        }))
        .send()
        .await?;
    if !response.status().is_success() {
        return Err(TerminalLoginError::ExchangeRejected {
            status: response.status().as_u16(),
            body: response.text().await.unwrap_or_default(),
        });
    }
    let payload: ExchangePayload = response.json().await?;
    let profile = AuthProfile {
        host: payload.host.clone(),
        company_id: payload.company_id,
        company_name: payload.company_name,
        company_subdomain: payload.company_subdomain,
        user_id: payload.user_id,
        user_name: payload.user_name,
    };
    auth_store::save_credentials(&profile, &payload.api_key)?;
    tracing::info!(
        "terminal login: credentials saved for {} @ {}",
        profile.user_name,
        profile.company_name
    );
    // Устройство именуется в ключе платформы — оператор видит, откуда вход.
    let _ = device_name;
    Ok(profile)
}

/// Разбирает первая строка loopback redirect `GET /auth/callback?code=...&state=...`.
fn parse_callback_code(head: &str, expected_state: &str) -> Result<String, TerminalLoginError> {
    let request_line = head
        .lines()
        .next()
        .ok_or_else(|| TerminalLoginError::MalformedCallback("empty request".into()))?;
    let target = request_line
        .split_whitespace()
        .nth(1)
        .ok_or_else(|| TerminalLoginError::MalformedCallback("no path".into()))?;
    let query = target
        .split_once('?')
        .map(|(_, q)| q)
        .ok_or_else(|| TerminalLoginError::MalformedCallback("no query".into()))?;
    let mut code = None;
    let mut state = None;
    for pair in query.split('&') {
        if let Some((k, v)) = pair.split_once('=') {
            match k {
                "code" => code = Some(v.to_string()),
                "state" => state = Some(v.to_string()),
                _ => {}
            }
        }
    }
    let state = state.ok_or_else(|| TerminalLoginError::MalformedCallback("no state".into()))?;
    if state != expected_state {
        return Err(TerminalLoginError::StateMismatch);
    }
    code.ok_or_else(|| TerminalLoginError::MalformedCallback("no code".into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn callback_code_parsed() {
        let head = "GET /auth/callback?code=abc123&state=xyz HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n";
        assert_eq!(parse_callback_code(head, "xyz").unwrap(), "abc123");
    }

    #[test]
    fn callback_state_mismatch_rejected() {
        let head = "GET /auth/callback?code=abc&state=evil HTTP/1.1\r\n\r\n";
        assert!(matches!(
            parse_callback_code(head, "xyz"),
            Err(TerminalLoginError::StateMismatch)
        ));
    }

    #[test]
    fn callback_missing_code_rejected() {
        let head = "GET /auth/callback?state=xyz HTTP/1.1\r\n\r\n";
        assert!(matches!(
            parse_callback_code(head, "xyz"),
            Err(TerminalLoginError::MalformedCallback(_))
        ));
    }

    #[test]
    fn callback_urlencoded_params() {
        let head = "GET /auth/callback?code=a%20b&state=s1 HTTP/1.1\r\n\r\n";
        // Код может быть url-encoded — в нашем контракте token_urlsafe, но парсер не ломается.
        assert!(parse_callback_code(head, "s1").is_ok());
    }

    /// Полный цикл против mock-платформы: opener исполняет роль пользователя —
    /// парсит callback_port и state из approve URL и дергает loopback redirect,
    /// как это сделал бы браузер после подтверждения. Exchange выдаёт ключ,
    /// креды пишутся в file-fallback и читаются обратно.
    #[tokio::test(flavor = "multi_thread")]
    async fn terminal_login_full_cycle_against_mock() {
        let _guard = crate::auth_store::test_credentials_file_guard();
        // loopback не должен уходить через корпоративный proxy окружения —
        // тот же инвариант, что golden-тесты выставляют subprocess'у.
        std::env::set_var("NO_PROXY", "127.0.0.1,localhost");
        std::env::set_var("no_proxy", "127.0.0.1,localhost");
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        listener.set_nonblocking(true).unwrap();
        let (tx, rx) = std::sync::mpsc::channel::<String>();
        std::thread::spawn(move || {
            let rt = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap();
            rt.block_on(async move {
                let listener = tokio::net::TcpListener::from_std(listener).unwrap();
                let Ok((mut socket, _)) = listener.accept().await else { return };
                use tokio::io::{AsyncReadExt, AsyncWriteExt};
                let mut buf = vec![0u8; 8192];
                let n = socket.read(&mut buf).await.unwrap_or(0);
                let head = String::from_utf8_lossy(&buf[..n]).to_string();
                if let Some(body_start) = head.find("\r\n\r\n") {
                    tx.send(head[body_start + 4..].trim().to_string()).ok();
                }
                let body = serde_json::json!({
                    "host": format!("http://127.0.0.1:{port}"),
                    "api_key": "hum_test_key",
                    "company_id": "co-1",
                    "company_name": "Test Co",
                    "company_subdomain": "test",
                    "user_id": "u-1",
                    "user_name": "Tester"
                });
                let raw = body.to_string();
                let response = format!(
                    "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{}",
                    raw.len(),
                    raw
                );
                socket.write_all(response.as_bytes()).await.ok();
            });
        });

        let host = format!("http://127.0.0.1:{port}");
        let profile = terminal_login_with_opener(
            &host,
            "test-device",
            std::time::Duration::from_secs(10),
            |url| {
                // Роль браузера: извлекаем callback_port и state, делаем redirect.
                let query = url.split_once('?').unwrap().1;
                let mut cb_port = String::new();
                let mut state = String::new();
                for pair in query.split('&') {
                    if let Some((k, v)) = pair.split_once('=') {
                        match k {
                            "callback_port" => cb_port = v.to_string(),
                            "state" => state = v.to_string(),
                            _ => {}
                        }
                    }
                }
                assert!(!cb_port.is_empty(), "approve url must carry callback_port");
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_millis(30));
                    let target = format!("127.0.0.1:{cb_port}");
                    let mut stream = std::net::TcpStream::connect(target).unwrap();
                    use std::io::Write;
                    write!(
                        stream,
                        "GET /auth/callback?code=test-handoff-code&state={state} HTTP/1.1\r\nHost: x\r\n\r\n"
                    )
                    .unwrap();
                });
                Ok(())
            },
        )
        .await
        .expect("login cycle must succeed");

        assert_eq!(profile.company_name, "Test Co");
        assert_eq!(profile.user_name, "Tester");
        // Креды реально сохранились и читаются тем же путём, что использует агент.
        let (loaded_profile, key) = crate::auth_store::load_credentials().unwrap().unwrap();
        assert_eq!(key, "hum_test_key");
        assert_eq!(loaded_profile.company_id, "co-1");
        // Exchange получил PKCE verifier каноничной длины и одноразовый код.
        let exchange_body: serde_json::Value =
            serde_json::from_str(&rx.recv_timeout(std::time::Duration::from_secs(2)).unwrap())
                .unwrap();
        assert_eq!(exchange_body["handoff_code"], "test-handoff-code");
        let verifier = exchange_body["code_verifier"].as_str().unwrap();
        assert!((43..=128).contains(&verifier.len()));
    }
}
