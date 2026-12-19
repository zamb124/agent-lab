//! Вход через браузер: PKCE S256 и loopback-редирект (RFC 8252) — один путь для окна и IDE-агента.
//!
//! Клиент открывает страницу подтверждения платформы, ждёт редирект браузера на
//! `127.0.0.1:{port}`, сверяет `state` и обменивает одноразовый код на ключ устройства.
//! Адрес платформы — тот, по которому клиент сам ходил: сервер его не возвращает.

use std::time::Duration;

use base64::Engine as _;
use sha2::Digest as _;
use thiserror::Error;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

use crate::auth_store::{self, Credentials};
use crate::contract::DesktopAuthExchanged;
use crate::{brand, device, http};

const APPROVE_PATH: &str = "desktop-auth";
const EXCHANGE_PATH: &str = "frontend/api/desktop-auth/exchange";
const CALLBACK_PATH: &str = "/auth/callback";

#[derive(Debug, Error)]
pub enum LoginError {
    #[error("browser: {0}")]
    Browser(String),
    #[error("loopback: {0}")]
    Io(#[from] std::io::Error),
    #[error("login timed out waiting for browser approval")]
    Timeout,
    #[error("platform host unreachable: {0}")]
    HostUnreachable(String),
    #[error("malformed callback: {0}")]
    MalformedCallback(String),
    #[error("callback state mismatch")]
    StateMismatch,
    #[error("{0}")]
    Exchange(String),
    #[error(transparent)]
    Store(#[from] auth_store::AuthStoreError),
}

/// Пара PKCE: verifier (64 символа) и challenge = base64url(sha256(verifier)) без паддинга.
pub fn pkce_pair() -> (String, String) {
    let verifier: String = format!(
        "{}{}",
        uuid::Uuid::new_v4().as_simple(),
        uuid::Uuid::new_v4().as_simple()
    );
    let challenge = base64::engine::general_purpose::URL_SAFE_NO_PAD
        .encode(sha2::Sha256::digest(verifier.as_bytes()));
    (verifier, challenge)
}

pub fn handoff_state() -> String {
    uuid::Uuid::new_v4().as_simple().to_string()
}

/// Pre-flight перед открытием браузера: любой HTTP-ответ — хост жив (даже 404/500),
/// транспортная ошибка или таймаут — быстрый явный отказ вместо минут мёртвого ожидания.
async fn probe_host_reachable(host: &str) -> Result<(), LoginError> {
    let client = http::client().map_err(|err| LoginError::Exchange(err.to_string()))?;
    // Landing may render a catalog backed by other services. Probe only the gateway.
    let probe = || {
        client
            .get(format!("{host}/health"))
            .timeout(Duration::from_secs(2))
            .send()
    };
    let result = match probe().await {
        Err(err) if err.is_timeout() || err.is_connect() => probe().await,
        outcome => outcome,
    };
    match result {
        Ok(_) => Ok(()),
        Err(err) => {
            tracing::warn!(host, error = %err, "login: platform host unreachable, refusing to open browser");
            Err(LoginError::HostUnreachable(format!("{host}: {err}")))
        }
    }
}

/// Вход с системным браузером и именем этого устройства.
pub async fn browser_login(host: &str, timeout: Duration) -> Result<Credentials, LoginError> {
    browser_login_with_opener(host, &device::device_name(), timeout, open_browser).await
}

/// Системный браузер для CLI и провайдеров, требующих внешний вход.
pub fn open_browser(url: &str) -> Result<(), LoginError> {
    webbrowser::open(url).map_err(|err| LoginError::Browser(err.to_string()))
}

/// Цикл входа с внедрённым открытием браузера: тесты играют роль пользователя.
pub async fn browser_login_with_opener(
    host: &str,
    device_name: &str,
    timeout: Duration,
    open: impl FnOnce(&str) -> Result<(), LoginError>,
) -> Result<Credentials, LoginError> {
    let host = host.trim_end_matches('/');
    probe_host_reachable(host).await?;
    let (verifier, challenge) = pkce_pair();
    let state = handoff_state();
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let port = listener.local_addr()?.port();
    let approve_url = format!(
        "{host}/{APPROVE_PATH}?challenge={}&state={}&callback_port={port}&device_name={}",
        urlencoding::encode(&challenge),
        urlencoding::encode(&state),
        urlencoding::encode(device_name),
    );
    open(&approve_url)?;
    tracing::info!(port, "login: browser opened, waiting for loopback callback");

    let handoff_code = tokio::time::timeout(timeout, accept_callback(listener, &state))
        .await
        .map_err(|_| LoginError::Timeout)??;

    let account = exchange(host, &handoff_code, &verifier)
        .await
        .map_err(|err| LoginError::Exchange(err.to_string()))?;
    let credentials = Credentials {
        host: host.to_string(),
        account,
    };
    auth_store::save(&credentials)?;
    Ok(credentials)
}

async fn exchange(
    host: &str,
    handoff_code: &str,
    verifier: &str,
) -> crate::error::CoreResult<DesktopAuthExchanged> {
    let response = http::client()?
        .post(format!("{host}/{EXCHANGE_PATH}"))
        .json(&serde_json::json!({ "handoff_code": handoff_code, "code_verifier": verifier }))
        .send()
        .await
        .map_err(|err| http::transport(err, "desktop auth exchange"))?;
    http::ensure_success(response, "desktop auth exchange")
        .await?
        .json()
        .await
        .map_err(|err| crate::error::CoreError::MalformedResponse {
            operation: "desktop auth exchange".into(),
            detail: err.to_string(),
        })
}

async fn accept_callback(
    listener: tokio::net::TcpListener,
    expected_state: &str,
) -> Result<String, LoginError> {
    let (mut socket, _) = listener.accept().await?;
    let mut buffer = vec![0u8; 8192];
    // A browser callback can span several TCP reads, including inside state.
    let mut read = 0;
    while !buffer[..read].contains(&b'\n') {
        let n = socket.read(&mut buffer[read..]).await?;
        if n == 0 {
            return Err(LoginError::MalformedCallback(
                "incomplete request line".into(),
            ));
        }
        read += n;
    }
    let head = String::from_utf8_lossy(&buffer[..read]).to_string();
    let parsed = parse_callback(&head, expected_state);
    let page = match &parsed {
        Ok(_) => callback_page(
            "Возвращаемся в приложение · Returning to the app",
            &format!(
                "Завершите вход в {product}. Вкладку можно закрыть. You can close this tab.",
                product = brand::PRODUCT_NAME
            ),
        ),
        Err(err) => callback_page("Вход не выполнен · Sign-in failed", &err.to_string()),
    };
    let response = format!(
        "HTTP/1.1 200 OK\r\ncontent-type: text/html; charset=utf-8\r\ncache-control: no-store\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{page}",
        page.len()
    );
    socket.write_all(response.as_bytes()).await?;
    parsed
}

fn callback_page(title: &str, text: &str) -> String {
    format!(
        "<!doctype html><meta charset=utf-8><title>{product}</title>\
         <body style=\"font-family:system-ui;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0\">\
         <div style=text-align:center><h1>{title}</h1><p>{text}</p></div>",
        product = brand::PRODUCT_NAME
    )
}

/// Первая строка loopback-запроса `GET /auth/callback?code=...&state=... HTTP/1.1`.
fn parse_callback(head: &str, expected_state: &str) -> Result<String, LoginError> {
    let target = head
        .lines()
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .ok_or_else(|| LoginError::MalformedCallback("no request target".into()))?;
    let (path, query) = target
        .split_once('?')
        .ok_or_else(|| LoginError::MalformedCallback("no query".into()))?;
    if path != CALLBACK_PATH {
        return Err(LoginError::MalformedCallback(format!(
            "unexpected path {path}"
        )));
    }
    let mut code = None;
    let mut state = None;
    for pair in query.split('&') {
        let Some((key, raw)) = pair.split_once('=') else {
            continue;
        };
        let value = urlencoding::decode(raw)
            .map_err(|err| LoginError::MalformedCallback(format!("{key}: {err}")))?
            .into_owned();
        match key {
            "code" => code = Some(value),
            "state" => state = Some(value),
            _ => {}
        }
    }
    let state = state.ok_or_else(|| LoginError::MalformedCallback("no state".into()))?;
    if state != expected_state {
        return Err(LoginError::StateMismatch);
    }
    code.ok_or_else(|| LoginError::MalformedCallback("no code".into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pkce_challenge_is_sha256_of_verifier() {
        let (verifier, challenge) = pkce_pair();
        assert_eq!(verifier.len(), 64);
        let expected = base64::engine::general_purpose::URL_SAFE_NO_PAD
            .encode(sha2::Sha256::digest(verifier.as_bytes()));
        assert_eq!(challenge, expected);
        assert!(!challenge.contains('='));
    }

    #[test]
    fn callback_code_parsed_and_decoded() {
        let head = "GET /auth/callback?code=a%20b&state=xyz HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n";
        assert_eq!(parse_callback(head, "xyz").unwrap(), "a b");
    }

    #[test]
    fn callback_state_mismatch_rejected() {
        let head = "GET /auth/callback?code=abc&state=evil HTTP/1.1\r\n\r\n";
        assert!(matches!(
            parse_callback(head, "xyz"),
            Err(LoginError::StateMismatch)
        ));
    }

    #[test]
    fn callback_foreign_path_rejected() {
        let head = "GET /favicon.ico?code=abc&state=xyz HTTP/1.1\r\n\r\n";
        assert!(matches!(
            parse_callback(head, "xyz"),
            Err(LoginError::MalformedCallback(_))
        ));
    }

    /// Полный цикл против mock-платформы с формой ответа сервера (`DesktopAuthExchanged` без host):
    /// opener играет роль браузера — берёт callback_port и state из approve URL и шлёт редирект.
    /// Тест синхронный: guard окружения не должен жить через `await`.
    #[test]
    fn browser_login_full_cycle_against_mock() {
        let _env = crate::test_env::guard();
        std::env::set_var("NO_PROXY", "127.0.0.1,localhost");
        let server = tiny_http::Server::http("127.0.0.1:0").unwrap();
        let port = server.server_addr().to_ip().unwrap().port();
        let (body_tx, body_rx) = std::sync::mpsc::channel::<String>();
        std::thread::spawn(move || {
            // pre-flight probe до открытия браузера — тоже запрос к моку: обслуживаем циклом,
            // любой ответ probe значит «хост жив»; account уходит только exchange.
            for mut request in server.incoming_requests() {
                let mut body = String::new();
                request.as_reader().read_to_string(&mut body).unwrap();
                if !request.url().contains("/desktop-auth/exchange") {
                    assert_eq!(request.url(), "/health");
                    request.respond(tiny_http::Response::empty(200)).unwrap();
                    continue;
                }
                body_tx.send(format!("{} {}", request.url(), body)).unwrap();
                let account = serde_json::json!({
                    "api_key": "hum_test_key",
                    "company_id": "co-1",
                    "company_name": "Test Co",
                    "company_subdomain": "test",
                    "user_id": "u-1",
                    "user_name": "Tester"
                });
                let header =
                    tiny_http::Header::from_bytes("content-type", "application/json").unwrap();
                request
                    .respond(
                        tiny_http::Response::from_string(account.to_string()).with_header(header),
                    )
                    .unwrap();
                return;
            }
        });

        let host = format!("http://127.0.0.1:{port}/");
        let runtime = tokio::runtime::Runtime::new().unwrap();
        let credentials = runtime
            .block_on(browser_login_with_opener(
                &host,
                "Linnex Agent · test · box",
                Duration::from_secs(10),
                |url| {
                    let query = url.split_once('?').unwrap().1;
                    let params: std::collections::HashMap<String, String> = query
                        .split('&')
                        .filter_map(|pair| pair.split_once('='))
                        .map(|(k, v)| (k.to_string(), urlencoding::decode(v).unwrap().into_owned()))
                        .collect();
                    assert_eq!(params["device_name"], "Linnex Agent · test · box");
                    let callback_port = params["callback_port"].clone();
                    let state = params["state"].clone();
                    std::thread::spawn(move || {
                        use std::io::Write;
                        let mut stream =
                            std::net::TcpStream::connect(format!("127.0.0.1:{callback_port}"))
                                .unwrap();
                        stream
                            .write_all(b"GET /auth/callback?code=handoff-1&state=")
                            .unwrap();
                        std::thread::sleep(Duration::from_millis(20));
                        write!(stream, "{state} HTTP/1.1\r\nHost: x\r\n\r\n").unwrap();
                    });
                    Ok(())
                },
            ))
            .expect("login must succeed");

        assert_eq!(credentials.host, format!("http://127.0.0.1:{port}"));
        assert_eq!(credentials.account.company_name, "Test Co");
        assert_eq!(auth_store::load().unwrap(), Some(credentials));
        let exchange = body_rx.recv_timeout(Duration::from_secs(2)).unwrap();
        assert!(exchange.starts_with("/frontend/api/desktop-auth/exchange "));
        assert!(exchange.contains("\"handoff_code\":\"handoff-1\""));
    }
}
