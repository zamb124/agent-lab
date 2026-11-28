//! Chunked upload/download файлов между локальным workspace и платформенным FilesService.
//! Проводной контракт зеркалит frontend `resolvePlatformFileRefs` + `buildFlowSessionFileCreateSpecJson`:
//! POST {base}/uploads → PUT {base}/uploads/{id}/parts/{n} → POST {base}/uploads/{id}/complete,
//! GET {base}/download/{file_id}. base = {host}/{route_segment}/api/v1/files.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::path::Path;

use crate::workspace_jail::WorkspaceJail;

#[derive(Debug, thiserror::Error)]
pub enum TransferError {
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("http: {0}")]
    Http(#[from] reqwest::Error),
    #[error("server returned {status}: {body}")]
    Server { status: u16, body: String },
    #[error("invalid server response: {0}")]
    InvalidResponse(String),
    #[error("path outside workspace: {0}")]
    OutsideWorkspace(String),
}

#[derive(Debug, Clone)]
pub struct FileTransferClient {
    pub files_api_base: String,
    pub api_key: String,
    pub flow_id: String,
    pub session_id: String,
    pub http: reqwest::Client,
}

/// Тот же JSON, что строит `buildFlowSessionFileCreateSpecJson` на фронтенде.
pub fn flow_session_spec_json(
    flow_id: &str,
    session_id: &str,
    is_public: bool,
) -> serde_json::Value {
    serde_json::json!({
        "source_kind": "flow_session",
        "source_ref": { "session_id": session_id, "flow_id": flow_id },
        "retention": { "kind": "flow_session" },
        "post_create": { "is_public": is_public },
    })
}

#[derive(Debug, Serialize)]
struct InitUploadBody {
    spec: serde_json::Value,
    original_name: String,
    content_type: String,
    file_size: u64,
    content_sha256_hex: String,
}

#[derive(Debug, Deserialize)]
struct InitUploadResult {
    upload_id: String,
    chunk_size_bytes: u64,
}

/// FileRef как возвращает платформа (зеркало core/files FileRef).
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct UploadedFileRef {
    pub file_id: String,
    pub url: String,
    #[serde(default)]
    pub original_name: String,
    #[serde(default)]
    pub content_type: String,
    #[serde(default)]
    pub file_size: u64,
}

/// План чанков: вектор (part_number, offset, len). part_number с 1 — контракт S3 multipart.
pub fn chunk_plan(file_size: u64, chunk_size: u64) -> Vec<(u32, u64, u64)> {
    assert!(chunk_size > 0, "chunk_size must be positive");
    if file_size == 0 {
        return vec![];
    }
    let mut plan = Vec::new();
    let mut offset = 0u64;
    let mut part = 1u32;
    while offset < file_size {
        let len = chunk_size.min(file_size - offset);
        plan.push((part, offset, len));
        offset += len;
        part += 1;
    }
    plan
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    hex_encode(&h.finalize())
}

fn hex_encode(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

pub fn guess_content_type(path: &Path) -> String {
    match path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
    {
        Some(ext) => match ext.as_str() {
            "pdf" => "application/pdf",
            "png" => "image/png",
            "jpg" | "jpeg" => "image/jpeg",
            "gif" => "image/gif",
            "webp" => "image/webp",
            "svg" => "image/svg+xml",
            "txt" | "log" | "md" => "text/plain",
            "csv" => "text/csv",
            "json" => "application/json",
            "xml" => "application/xml",
            "html" | "htm" => "text/html",
            "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "xlsx" => "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "pptx" => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "doc" => "application/msword",
            "xls" => "application/vnd.ms-excel",
            "zip" => "application/zip",
            "mp3" => "audio/mpeg",
            "wav" => "audio/wav",
            "ogg" => "audio/ogg",
            "mp4" => "video/mp4",
            _ => "application/octet-stream",
        },
        None => "application/octet-stream",
    }
    .to_string()
}

impl FileTransferClient {
    fn authed(&self, req: reqwest::RequestBuilder) -> reqwest::RequestBuilder {
        req.header("Authorization", format!("Bearer {}", self.api_key))
    }

    /// Загружает локальный файл из workspace в платформу чанками. Возвращает FileRef.
    pub async fn upload_file(
        &self,
        jail: &WorkspaceJail,
        rel_path: &str,
    ) -> Result<UploadedFileRef, TransferError> {
        let abs = jail
            .resolve(rel_path, true)
            .map_err(|_| TransferError::OutsideWorkspace(rel_path.to_string()))?;
        let meta = std::fs::metadata(&abs)?;
        if !meta.is_file() {
            return Err(TransferError::InvalidResponse(format!(
                "not a file: {rel_path}"
            )));
        }
        let bytes = tokio::fs::read(&abs).await?;
        let sha = sha256_hex(&bytes);
        let original_name = abs
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("file")
            .to_string();
        let content_type = guess_content_type(&abs);
        let body = InitUploadBody {
            spec: flow_session_spec_json(&self.flow_id, &self.session_id, false),
            original_name: original_name.clone(),
            content_type: content_type.clone(),
            file_size: bytes.len() as u64,
            content_sha256_hex: sha,
        };
        let init_url = format!("{}/uploads", self.files_api_base.trim_end_matches('/'));
        let resp = self
            .authed(self.http.post(&init_url))
            .json(&body)
            .send()
            .await?;
        if !resp.status().is_success() {
            return Err(TransferError::Server {
                status: resp.status().as_u16(),
                body: resp.text().await.unwrap_or_default(),
            });
        }
        let init: InitUploadResult = resp
            .json()
            .await
            .map_err(|e| TransferError::InvalidResponse(e.to_string()))?;
        for (part_number, offset, len) in chunk_plan(bytes.len() as u64, init.chunk_size_bytes) {
            let slice = bytes[offset as usize..(offset + len) as usize].to_vec();
            let part_url = format!(
                "{}/uploads/{}/parts/{}",
                self.files_api_base.trim_end_matches('/'),
                init.upload_id,
                part_number
            );
            let part_resp = self
                .authed(self.http.put(&part_url))
                .header("Content-Type", "application/octet-stream")
                .body(slice)
                .send()
                .await?;
            if !part_resp.status().is_success() {
                // best-effort abort, чтобы не копить осиротевшие multipart-сессии
                let abort_url = format!(
                    "{}/uploads/{}",
                    self.files_api_base.trim_end_matches('/'),
                    init.upload_id
                );
                let _ = self.authed(self.http.delete(&abort_url)).send().await;
                return Err(TransferError::Server {
                    status: part_resp.status().as_u16(),
                    body: part_resp.text().await.unwrap_or_default(),
                });
            }
        }
        let complete_url = format!(
            "{}/uploads/{}/complete",
            self.files_api_base.trim_end_matches('/'),
            init.upload_id
        );
        let complete_resp = self.authed(self.http.post(&complete_url)).send().await?;
        if !complete_resp.status().is_success() {
            return Err(TransferError::Server {
                status: complete_resp.status().as_u16(),
                body: complete_resp.text().await.unwrap_or_default(),
            });
        }
        let file_ref: UploadedFileRef = complete_resp
            .json()
            .await
            .map_err(|e| TransferError::InvalidResponse(e.to_string()))?;
        Ok(file_ref)
    }

    /// Скачивает файл платформы в workspace. Возвращает относительный путь записанного файла.
    pub async fn download_file(
        &self,
        jail: &WorkspaceJail,
        file_id: &str,
        target_rel_path: &str,
    ) -> Result<String, TransferError> {
        let url = format!(
            "{}/download/{}",
            self.files_api_base.trim_end_matches('/'),
            file_id
        );
        let resp = self.authed(self.http.get(&url)).send().await?;
        if !resp.status().is_success() {
            return Err(TransferError::Server {
                status: resp.status().as_u16(),
                body: resp.text().await.unwrap_or_default(),
            });
        }
        let bytes = resp.bytes().await?;
        let abs = jail
            .resolve(target_rel_path, false)
            .map_err(|_| TransferError::OutsideWorkspace(target_rel_path.to_string()))?;
        if let Some(parent) = abs.parent() {
            std::fs::create_dir_all(parent)?;
        }
        std::fs::write(&abs, &bytes)?;
        Ok(target_rel_path.to_string())
    }
}

/// Извлекает file_id из URL вида .../download/{file_id} или принимает голый id.
pub fn file_id_from_url_or_id(input: &str) -> &str {
    input
        .rsplit("/download/")
        .next()
        .unwrap_or(input)
        .trim_matches('/')
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;
    use std::sync::{Arc, Mutex};

    #[test]
    fn chunk_plan_exact_multiple() {
        let plan = chunk_plan(10, 5);
        assert_eq!(plan, vec![(1, 0, 5), (2, 5, 5)]);
    }

    #[test]
    fn chunk_plan_remainder() {
        let plan = chunk_plan(11, 5);
        assert_eq!(plan, vec![(1, 0, 5), (2, 5, 5), (3, 10, 1)]);
    }

    #[test]
    fn chunk_plan_single_small_file() {
        assert_eq!(chunk_plan(3, 1024), vec![(1, 0, 3)]);
    }

    #[test]
    fn chunk_plan_empty_file() {
        assert!(chunk_plan(0, 1024).is_empty());
    }

    #[test]
    fn sha256_hex_known_vector() {
        // sha256("abc") — общеизвестный вектор
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert_eq!(
            sha256_hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
    }

    #[test]
    fn content_type_by_extension() {
        assert_eq!(guess_content_type(Path::new("a.pdf")), "application/pdf");
        assert_eq!(
            guess_content_type(Path::new("a.xlsx")),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        );
        assert_eq!(
            guess_content_type(Path::new("a.unknownext")),
            "application/octet-stream"
        );
        assert_eq!(
            guess_content_type(Path::new("noext")),
            "application/octet-stream"
        );
        assert_eq!(guess_content_type(Path::new("A.PNG")), "image/png");
    }

    #[test]
    fn spec_json_matches_frontend_contract() {
        let spec = flow_session_spec_json("flow-1", "flow-1:ctx-1", false);
        assert_eq!(spec["source_kind"], "flow_session");
        assert_eq!(spec["source_ref"]["session_id"], "flow-1:ctx-1");
        assert_eq!(spec["source_ref"]["flow_id"], "flow-1");
        assert_eq!(spec["retention"]["kind"], "flow_session");
        assert_eq!(spec["post_create"]["is_public"], false);
    }

    #[test]
    fn file_id_extraction() {
        assert_eq!(file_id_from_url_or_id("abc-1"), "abc-1");
        assert_eq!(
            file_id_from_url_or_id("/flows/api/v1/files/download/abc-1"),
            "abc-1"
        );
        assert_eq!(
            file_id_from_url_or_id("https://h/flows/api/v1/files/download/abc-1"),
            "abc-1"
        );
    }

    /// Мок FilesService на tiny_http — эмулирует контракт chunked upload/download платформы.
    struct MockFilesServer {
        base: String,
        received: Arc<Mutex<Vec<(String, Vec<u8>)>>>,
    }

    impl MockFilesServer {
        fn start() -> Self {
            let server = tiny_http::Server::http("127.0.0.1:0").unwrap();
            let port = match server.server_addr() {
                tiny_http::ListenAddr::IP(addr) => addr.port(),
                other => panic!("unexpected addr: {:?}", other),
            };
            let received: Arc<Mutex<Vec<(String, Vec<u8>)>>> = Arc::new(Mutex::new(vec![]));
            let recv = received.clone();
            std::thread::spawn(move || {
                for mut request in server.incoming_requests() {
                    let mut body = Vec::new();
                    let _ = request.as_reader().read_to_end(&mut body);
                    let first_line = format!("{} {}", request.method(), request.url());
                    recv.lock().unwrap().push((first_line.clone(), body));
                    let response = tiny_response(&first_line);
                    let _ = request.respond(response);
                }
            });
            Self {
                base: format!("http://127.0.0.1:{port}/flows/api/v1/files"),
                received,
            }
        }
    }

    fn tiny_response(first_line: &str) -> tiny_http::Response<std::io::Cursor<Vec<u8>>> {
        use tiny_http::{Header, Response, StatusCode};
        let json = |status: u16, body: &str| -> Response<std::io::Cursor<Vec<u8>>> {
            Response::from_string(body.to_string())
                .with_status_code(StatusCode(status))
                .with_header(
                    Header::from_bytes(&b"Content-Type"[..], &b"application/json"[..]).unwrap(),
                )
        };
        if first_line == "POST /flows/api/v1/files/uploads" {
            return json(
                200,
                r#"{"upload_id":"up-1","file_id":"file-1","chunk_size_bytes":4,"file_size":10}"#,
            );
        }
        if first_line.starts_with("PUT /flows/api/v1/files/uploads/up-1/parts/") {
            return json(200, r#"{"part_number":1,"etag":"x"}"#);
        }
        if first_line == "POST /flows/api/v1/files/uploads/up-1/complete" {
            return json(
                200,
                r#"{"file_id":"file-1","url":"/flows/api/v1/files/download/file-1","original_name":"hello.txt","content_type":"text/plain","file_size":10}"#,
            );
        }
        if first_line == "GET /flows/api/v1/files/download/file-1" {
            return Response::from_data(b"downloaded-bytes".to_vec())
                .with_status_code(StatusCode(200));
        }
        json(404, r#"{"detail":"no route"}"#)
    }

    fn make_client(base: &str) -> FileTransferClient {
        FileTransferClient {
            files_api_base: base.to_string(),
            api_key: "hum_test".to_string(),
            flow_id: "flow-1".to_string(),
            session_id: "flow-1:ctx-1".to_string(),
            http: reqwest::Client::builder().no_proxy().build().unwrap(),
        }
    }

    fn temp_workspace() -> (tempfile::TempDir, WorkspaceJail) {
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        (dir, jail)
    }

    #[tokio::test]
    async fn upload_sends_init_parts_complete_in_order() {
        let server = MockFilesServer::start();
        let (_dir, jail) = temp_workspace();
        std::fs::write(jail.root().join("hello.txt"), b"0123456789").unwrap();
        let client = make_client(&server.base);
        let file_ref = client.upload_file(&jail, "hello.txt").await.unwrap();
        assert_eq!(file_ref.file_id, "file-1");
        assert_eq!(file_ref.url, "/flows/api/v1/files/download/file-1");
        let calls = server.received.lock().unwrap();
        let init = calls
            .iter()
            .find(|(l, _)| l == "POST /flows/api/v1/files/uploads")
            .unwrap();
        let init_json: serde_json::Value = serde_json::from_slice(&init.1).unwrap();
        assert_eq!(init_json["file_size"], 10);
        assert_eq!(init_json["content_sha256_hex"], sha256_hex(b"0123456789"));
        assert_eq!(init_json["spec"]["source_kind"], "flow_session");
        // chunk_size=4 → 3 части: 4+4+2, part_number с 1
        let parts: Vec<&(String, Vec<u8>)> = calls
            .iter()
            .filter(|(l, _)| l.contains("/parts/"))
            .collect();
        assert_eq!(parts.len(), 3);
        assert!(parts[0].0.contains("/parts/1"));
        assert_eq!(parts[0].1, b"0123");
        assert_eq!(parts[1].1, b"4567");
        assert_eq!(parts[2].1, b"89");
        assert!(calls.iter().any(|(l, _)| l.contains("/complete")));
    }

    #[tokio::test]
    async fn upload_rejects_path_outside_workspace() {
        let server = MockFilesServer::start();
        let (_dir, jail) = temp_workspace();
        let client = make_client(&server.base);
        let err = client
            .upload_file(&jail, "../etc/passwd")
            .await
            .unwrap_err();
        assert!(matches!(err, TransferError::OutsideWorkspace(_)));
    }

    #[tokio::test]
    async fn download_writes_bytes_into_workspace() {
        let server = MockFilesServer::start();
        let (_dir, jail) = temp_workspace();
        let client = make_client(&server.base);
        let rel = client
            .download_file(&jail, "file-1", "out/result.bin")
            .await
            .unwrap();
        assert_eq!(rel, "out/result.bin");
        assert_eq!(
            std::fs::read(jail.root().join("out/result.bin")).unwrap(),
            b"downloaded-bytes"
        );
    }

    #[tokio::test]
    async fn download_rejects_escape_path() {
        let server = MockFilesServer::start();
        let (_dir, jail) = temp_workspace();
        let client = make_client(&server.base);
        let err = client
            .download_file(&jail, "file-1", "../../evil.bin")
            .await
            .unwrap_err();
        assert!(matches!(err, TransferError::OutsideWorkspace(_)));
    }

    #[tokio::test]
    async fn upload_propagates_server_error() {
        // сервер без маршрута uploads → 404 должен стать TransferError::Server
        let server = MockFilesServer::start();
        let (_dir, jail) = temp_workspace();
        std::fs::write(jail.root().join("x.txt"), b"data").unwrap();
        let mut client = make_client(&server.base);
        client.files_api_base = format!("{}/nonexistent", server.base);
        let err = client.upload_file(&jail, "x.txt").await.unwrap_err();
        assert!(matches!(err, TransferError::Server { status: 404, .. }));
    }
}
