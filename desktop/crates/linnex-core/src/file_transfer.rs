//! Передача файлов между рабочей папкой и Files API платформы (chunked upload/download).
//! Контракт — `files.mdc`: POST `uploads` → PUT `uploads/{id}/parts/{n}` → POST `uploads/{id}/complete`,
//! GET `download/{file_id}`. Файл попадает в файлы сессии flow.

use std::io::Write;
use std::path::Path;

use crate::sha256_hex;
use serde::{Deserialize, Serialize};

use crate::contract::{ext_to_mime, FileRef};
use crate::http;
use crate::platform_client::{PlatformConnection, FILES_API};
use crate::workspace_jail::{JailError, WorkspaceJail};

#[derive(Debug, thiserror::Error)]
pub enum TransferError {
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error(transparent)]
    Jail(#[from] JailError),
    #[error("{0}")]
    Platform(String),
}

impl From<TransferError> for crate::local_tools::ToolError {
    fn from(err: TransferError) -> Self {
        match err {
            TransferError::Io(io) => Self::Io(io),
            TransferError::Jail(jail) => Self::Jail(jail),
            TransferError::Platform(message) => Self::Message(message),
        }
    }
}

/// Клиент Files API в контексте сессии flow: загруженный файл виден агенту этой сессии.
#[derive(Debug, Clone)]
pub struct FileTransferClient {
    conn: PlatformConnection,
    flow_id: String,
    session_id: String,
    http: reqwest::Client,
}

#[derive(Debug, Serialize)]
struct InitUploadBody<'a> {
    spec: serde_json::Value,
    original_name: &'a str,
    content_type: &'a str,
    file_size: u64,
    content_sha256_hex: String,
}

#[derive(Debug, Deserialize)]
struct InitUploadResult {
    upload_id: String,
    chunk_size_bytes: u64,
}

/// Спецификация создания файла сессии — та же, что строит `buildFlowSessionFileCreateSpecJson`.
fn flow_session_spec(flow_id: &str, session_id: &str) -> serde_json::Value {
    serde_json::json!({
        "source_kind": "flow_session",
        "source_ref": { "session_id": session_id, "flow_id": flow_id },
        "retention": { "kind": "flow_session" },
        "post_create": { "is_public": false },
    })
}

/// Части загрузки (номер с 1, смещение, длина) — контракт S3 multipart.
fn chunk_plan(file_size: u64, chunk_size: u64) -> Result<Vec<(u32, u64, u64)>, TransferError> {
    if chunk_size == 0 {
        return Err(TransferError::Platform("upload chunk size is zero".into()));
    }
    let mut plan = Vec::new();
    let mut offset = 0u64;
    let mut part = 1u32;
    while offset < file_size {
        let length = chunk_size.min(file_size - offset);
        plan.push((part, offset, length));
        offset += length;
        part += 1;
    }
    Ok(plan)
}

fn content_type(path: &Path) -> &'static str {
    match path.extension().and_then(|extension| extension.to_str()) {
        Some(extension) => ext_to_mime(&format!(".{extension}")),
        None => crate::contract::UNKNOWN_MIME_TYPE,
    }
}

impl FileTransferClient {
    pub fn new(
        conn: PlatformConnection,
        flow_id: impl Into<String>,
        session_id: impl Into<String>,
    ) -> crate::error::CoreResult<Self> {
        Ok(Self::with_http_client(
            conn,
            flow_id,
            session_id,
            http::client()?,
        ))
    }

    pub fn with_http_client(
        conn: PlatformConnection,
        flow_id: impl Into<String>,
        session_id: impl Into<String>,
        http: reqwest::Client,
    ) -> Self {
        Self {
            conn,
            flow_id: flow_id.into(),
            session_id: session_id.into(),
            http,
        }
    }

    fn url(&self, path: &str) -> String {
        self.conn.url(&format!("{FILES_API}/{path}"))
    }

    async fn send(
        &self,
        request: reqwest::RequestBuilder,
        operation: &str,
    ) -> Result<reqwest::Response, TransferError> {
        let response = request
            .header("Authorization", format!("Bearer {}", self.conn.api_key))
            .send()
            .await
            .map_err(|err| TransferError::Platform(format!("{operation}: {err}")))?;
        // Ошибки файлового обмена — данные результата инструмента для модели,
        // а не операционный контроль: типизированная ошибка транспорта сворачивается
        // в текст на границе tool-result контракта.
        http::ensure_success(response, operation)
            .await
            .map_err(|err| TransferError::Platform(err.to_string()))
    }

    /// Загружает файл рабочей папки в платформу и возвращает его `FileRef`.
    pub async fn upload_file(
        &self,
        jail: &WorkspaceJail,
        path: &str,
        sensitive_confirmed: bool,
        approved_hash: &str,
    ) -> Result<FileRef, TransferError> {
        let resolved = jail.check_file_access(path, true, sensitive_confirmed)?;
        if !resolved.is_file() {
            return Err(TransferError::Platform(format!("not a file: {path}")));
        }
        let original_name = resolved
            .file_name()
            .and_then(|name| name.to_str())
            .ok_or_else(|| {
                TransferError::Platform(format!("file name is not valid unicode: {path}"))
            })?;
        let bytes = tokio::fs::read(&resolved).await?;
        let content_sha256_hex = sha256_hex(&bytes);
        if content_sha256_hex != approved_hash {
            return Err(TransferError::Platform(
                "file changed during upload approval".into(),
            ));
        }
        let init: InitUploadResult = self
            .send(
                self.http.post(self.url("uploads")).json(&InitUploadBody {
                    spec: flow_session_spec(&self.flow_id, &self.session_id),
                    original_name,
                    content_type: content_type(&resolved),
                    file_size: bytes.len() as u64,
                    content_sha256_hex,
                }),
                "files upload init",
            )
            .await?
            .json()
            .await
            .map_err(|err| TransferError::Platform(format!("files upload init: {err}")))?;
        for (part, offset, length) in chunk_plan(bytes.len() as u64, init.chunk_size_bytes)? {
            let start = usize::try_from(offset)
                .map_err(|_| TransferError::Platform("upload offset out of range".into()))?;
            let end = usize::try_from(offset + length)
                .map_err(|_| TransferError::Platform("upload length out of range".into()))?;
            let uploaded = self
                .send(
                    self.http
                        .put(self.url(&format!("uploads/{}/parts/{part}", init.upload_id)))
                        .header("Content-Type", "application/octet-stream")
                        .body(bytes[start..end].to_vec()),
                    "files upload part",
                )
                .await;
            if let Err(err) = uploaded {
                // Незавершённая multipart-сессия не должна копиться на сервере.
                self.send(
                    self.http
                        .delete(self.url(&format!("uploads/{}", init.upload_id))),
                    "files upload abort",
                )
                .await?;
                return Err(err);
            }
        }
        self.send(
            self.http
                .post(self.url(&format!("uploads/{}/complete", init.upload_id))),
            "files upload complete",
        )
        .await?
        .json()
        .await
        .map_err(|err| TransferError::Platform(format!("files upload complete: {err}")))
    }

    /// Скачивает файл платформы в рабочую папку.
    pub async fn download_file(
        &self,
        jail: &WorkspaceJail,
        file_id: &str,
        path: &str,
        sensitive_confirmed: bool,
    ) -> Result<(), TransferError> {
        let target = jail.check_file_access(path, false, sensitive_confirmed)?;
        let bytes = self
            .send(
                self.http.get(self.url(&format!("download/{file_id}"))),
                "files download",
            )
            .await?
            .bytes()
            .await
            .map_err(|err| TransferError::Platform(format!("files download: {err}")))?;
        if let Some(parent) = target.parent() {
            tokio::fs::create_dir_all(parent).await?;
        }
        tokio::task::spawn_blocking(move || -> std::io::Result<()> {
            let parent = target.parent().ok_or(std::io::ErrorKind::InvalidInput)?;
            let mut staged = tempfile::NamedTempFile::new_in(parent)?;
            staged.write_all(&bytes)?;
            staged.as_file().sync_all()?;
            staged.persist_noclobber(target).map_err(|err| err.error)?;
            Ok(())
        })
        .await
        .map_err(std::io::Error::other)??;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use std::sync::{Arc, Mutex};

    use super::*;

    #[test]
    fn chunk_plan_parts_and_remainder() {
        assert_eq!(
            chunk_plan(11, 5).unwrap(),
            vec![(1, 0, 5), (2, 5, 5), (3, 10, 1)]
        );
        assert!(chunk_plan(0, 1024).unwrap().is_empty());
        assert!(chunk_plan(10, 0).is_err());
    }

    #[test]
    fn sha256_and_content_type_from_registry() {
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert_eq!(content_type(Path::new("a.PDF")), "application/pdf");
        assert_eq!(
            content_type(Path::new("a.unknownext")),
            crate::contract::UNKNOWN_MIME_TYPE
        );
        assert_eq!(
            content_type(Path::new("noext")),
            crate::contract::UNKNOWN_MIME_TYPE
        );
    }

    /// Запросы к mock-серверу: строка `METHOD url` и тело.
    type ReceivedRequests = Arc<Mutex<Vec<(String, Vec<u8>)>>>;

    struct MockFiles {
        base: String,
        received: ReceivedRequests,
    }

    fn start_mock(fail_parts: bool) -> MockFiles {
        use tiny_http::{Header, Response, StatusCode};
        let server = tiny_http::Server::http("127.0.0.1:0").unwrap();
        let port = server.server_addr().to_ip().unwrap().port();
        let received = Arc::new(Mutex::new(Vec::new()));
        let log = received.clone();
        std::thread::spawn(move || {
            for mut request in server.incoming_requests() {
                let mut body = Vec::new();
                request.as_reader().read_to_end(&mut body).unwrap();
                let line = format!("{} {}", request.method(), request.url());
                log.lock().unwrap().push((line.clone(), body));
                let json = |status: u16, body: &str| {
                    Response::from_string(body.to_string())
                        .with_status_code(StatusCode(status))
                        .with_header(
                            Header::from_bytes("Content-Type", "application/json").unwrap(),
                        )
                };
                let response = if line == "POST /flows/api/v1/files/uploads" {
                    json(
                        200,
                        r#"{"upload_id":"up-1","file_id":"file-1","chunk_size_bytes":4}"#,
                    )
                } else if line.starts_with("PUT /flows/api/v1/files/uploads/up-1/parts/") {
                    if fail_parts {
                        json(500, "part failed")
                    } else {
                        json(200, "{}")
                    }
                } else if line == "DELETE /flows/api/v1/files/uploads/up-1" {
                    json(200, "{}")
                } else if line == "POST /flows/api/v1/files/uploads/up-1/complete" {
                    json(
                        200,
                        r#"{"file_id":"file-1","url":"/flows/api/v1/files/download/file-1","original_name":"hello.txt","content_type":"text/plain","file_size":10}"#,
                    )
                } else if line == "GET /flows/api/v1/files/download/file-1" {
                    Response::from_string("downloaded-bytes".to_string())
                } else {
                    json(404, r#"{"detail":"no route"}"#)
                };
                request.respond(response).unwrap();
            }
        });
        MockFiles {
            base: format!("http://127.0.0.1:{port}"),
            received,
        }
    }

    fn client(base: &str) -> FileTransferClient {
        FileTransferClient::with_http_client(
            PlatformConnection::new(base, "hum_test"),
            "flow-1",
            "flow-1:ctx-1",
            reqwest::Client::builder().no_proxy().build().unwrap(),
        )
    }

    fn workspace() -> (tempfile::TempDir, WorkspaceJail) {
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        (dir, jail)
    }

    #[tokio::test]
    async fn changed_upload_is_rejected_before_network() {
        let mock = start_mock(false);
        let (_dir, jail) = workspace();
        std::fs::write(jail.root().join("hello.txt"), b"new bytes").unwrap();
        let error = client(&mock.base)
            .upload_file(&jail, "hello.txt", true, &sha256_hex(b"old bytes"))
            .await
            .unwrap_err();
        assert!(error.to_string().contains("file changed"));
        assert!(mock.received.lock().unwrap().is_empty());
    }

    #[tokio::test]
    async fn upload_sends_init_parts_complete() {
        let mock = start_mock(false);
        let (_dir, jail) = workspace();
        std::fs::write(jail.root().join("hello.txt"), b"0123456789").unwrap();
        let file_ref = client(&mock.base)
            .upload_file(&jail, "hello.txt", false, &sha256_hex(b"0123456789"))
            .await
            .unwrap();
        assert_eq!(file_ref.file_id.as_deref(), Some("file-1"));
        let calls = mock.received.lock().unwrap();
        let init: serde_json::Value = serde_json::from_slice(&calls[0].1).unwrap();
        assert_eq!(init["content_type"], "text/plain");
        assert_eq!(init["content_sha256_hex"], sha256_hex(b"0123456789"));
        assert_eq!(init["spec"]["source_ref"]["session_id"], "flow-1:ctx-1");
        let parts: Vec<_> = calls
            .iter()
            .filter(|(line, _)| line.contains("/parts/"))
            .collect();
        assert_eq!(parts.len(), 3);
        assert_eq!(parts[2].1, b"89");
    }

    #[tokio::test]
    async fn failed_part_aborts_upload() {
        let mock = start_mock(true);
        let (_dir, jail) = workspace();
        std::fs::write(jail.root().join("hello.txt"), b"0123456789").unwrap();
        let err = client(&mock.base)
            .upload_file(&jail, "hello.txt", false, &sha256_hex(b"0123456789"))
            .await
            .unwrap_err();
        assert!(err.to_string().contains("500"), "{err}");
        assert!(mock
            .received
            .lock()
            .unwrap()
            .iter()
            .any(|(line, _)| line == "DELETE /flows/api/v1/files/uploads/up-1"));
    }

    #[tokio::test]
    async fn download_writes_into_workspace_and_rejects_escape() {
        let mock = start_mock(false);
        let (_dir, jail) = workspace();
        let transfer = client(&mock.base);
        transfer
            .download_file(&jail, "file-1", "out/result.bin", false)
            .await
            .unwrap();
        assert_eq!(
            std::fs::read(jail.root().join("out/result.bin")).unwrap(),
            b"downloaded-bytes"
        );
        let path = jail.root().join("out/result.bin");
        std::fs::write(&path, b"user changes").unwrap();
        let conflict = transfer
            .download_file(&jail, "file-1", "out/result.bin", false)
            .await;
        assert!(
            matches!(conflict, Err(TransferError::Io(err)) if err.kind() == std::io::ErrorKind::AlreadyExists)
        );
        assert_eq!(std::fs::read(&path).unwrap(), b"user changes");
        assert_eq!(
            std::fs::read_dir(jail.root().join("out")).unwrap().count(),
            1
        );
        assert!(transfer
            .download_file(&jail, "file-1", "../evil.bin", false)
            .await
            .is_err());
        assert!(transfer
            .upload_file(&jail, "../etc/passwd", false, "")
            .await
            .is_err());
    }
}
