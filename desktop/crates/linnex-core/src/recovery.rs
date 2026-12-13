//! One authenticated local outcome per call. A reservation with no result is never retried.
use crate::contract::{ClientToolCallSpec, ClientToolResultItem};
use crate::{auth_store, sha256_hex, CoreError, CoreResult};
use ring::{
    aead::{self, Aad, LessSafeKey, Nonce, UnboundKey},
    rand::{SecureRandom, SystemRandom},
};
use std::fs::{self, OpenOptions};
use std::io::{Error, ErrorKind, Write};
use std::path::{Path, PathBuf};

pub(crate) struct Journal {
    pub dir: PathBuf,
    key: LessSafeKey,
    scope: String,
}

pub(crate) struct Receipt<'a> {
    path: PathBuf,
    key: &'a LessSafeKey,
    aad: Vec<u8>,
}

fn uncertain() -> CoreError {
    Error::other("local action already started; verify its result before retrying").into()
}

impl Journal {
    pub fn open(dir: PathBuf, scope: String) -> CoreResult<Self> {
        let key = UnboundKey::new(&aead::AES_256_GCM, &auth_store::recovery_key()?)
            .map_err(|_| Error::other("invalid recovery key"))?;
        Ok(Self {
            dir,
            key: LessSafeKey::new(key),
            scope,
        })
    }

    pub fn receipt(&self, call: &ClientToolCallSpec) -> CoreResult<Receipt<'_>> {
        // Transport and JSONB may return the same argument object in a different order.
        let mut identity = serde_json::to_value((&self.scope, call))?;
        identity.sort_all_objects();
        Ok(Receipt {
            path: self.dir.join(sha256_hex(call.tool_call_id.as_bytes())),
            key: &self.key,
            aad: serde_json::to_vec(&identity)?,
        })
    }
}

impl Receipt<'_> {
    pub fn recover(&self) -> CoreResult<Option<ClientToolResultItem>> {
        let mut bytes = match fs::read(&self.path) {
            Ok(bytes) => bytes,
            Err(err) if err.kind() == ErrorKind::NotFound => return Ok(None),
            Err(err) => return Err(err.into()),
        };
        if bytes.len() < aead::NONCE_LEN {
            return Err(uncertain());
        }
        let (nonce, payload) = bytes.split_at_mut(aead::NONCE_LEN);
        let nonce = Nonce::try_assume_unique_for_key(nonce).map_err(|_| uncertain())?;
        let plain = self
            .key
            .open_in_place(nonce, Aad::from(&self.aad), payload)
            .map_err(|_| uncertain())?;
        Ok(Some(serde_json::from_slice(plain)?))
    }

    pub fn reserve(&self) -> CoreResult<()> {
        let file = OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(&self.path)
            .map_err(|err| {
                if err.kind() == ErrorKind::AlreadyExists {
                    uncertain()
                } else {
                    err.into()
                }
            })?;
        file.sync_all()?;
        sync_parent(&self.path)
    }

    pub fn record_decision(self, result: &ClientToolResultItem) -> CoreResult<()> {
        self.reserve()?;
        self.finish(result)
    }

    pub fn finish(self, result: &ClientToolResultItem) -> CoreResult<()> {
        let mut nonce = [0; aead::NONCE_LEN];
        SystemRandom::new()
            .fill(&mut nonce)
            .map_err(|_| Error::other("random source unavailable"))?;
        let mut payload = serde_json::to_vec(result)?;
        self.key
            .seal_in_place_append_tag(
                Nonce::assume_unique_for_key(nonce),
                Aad::from(self.aad),
                &mut payload,
            )
            .map_err(|_| Error::other("could not encrypt local result"))?;
        let mut tmp = tempfile::NamedTempFile::new_in(self.path.parent().ok_or_else(uncertain)?)?;
        tmp.write_all(&nonce)?;
        tmp.write_all(&payload)?;
        tmp.as_file().sync_all()?;
        tmp.persist(&self.path).map_err(|e| e.error)?;
        sync_parent(&self.path)
    }
}

fn sync_parent(_path: &Path) -> CoreResult<()> {
    #[cfg(unix)]
    fs::File::open(_path.parent().ok_or_else(uncertain)?)?.sync_all()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::contract::ClientToolOutcome;

    #[test]
    fn exact_response_survives_restart_but_not_tampering_or_cross_task_reuse() {
        let _env = crate::test_env::guard();
        crate::test_env::login();
        let dir = tempfile::tempdir().unwrap();
        let open = |scope: &str| Journal::open(dir.path().into(), scope.into()).unwrap();
        let call = ClientToolCallSpec {
            name: "local_upload_file".into(),
            tool_call_id: "result".into(),
            arguments: Default::default(),
            node_id: "main".into(),
            workspace_revision: Some("on_device".into()),
        };
        let result = ClientToolResultItem {
            tool_call_id: call.tool_call_id.clone(),
            outcome: ClientToolOutcome::Ok,
            output: "sensitive report".into(),
            files: vec![serde_json::from_value(
                serde_json::json!({"file_id":"doc1","original_name":"report.pdf",
                "file_size":12,"content_type":"application/pdf"}),
            )
            .unwrap()],
        };
        let journal = open("task");
        let receipt = journal.receipt(&call).unwrap();
        let path = receipt.path.clone();
        receipt.reserve().unwrap();
        assert!(receipt.reserve().is_err());
        receipt.finish(&result).unwrap();
        assert_eq!(
            open("task").receipt(&call).unwrap().recover().unwrap(),
            Some(result)
        );
        assert!(open("other").receipt(&call).unwrap().recover().is_err());
        let mut bytes = fs::read(&path).unwrap();
        assert!(!String::from_utf8_lossy(&bytes).contains("report"));
        bytes[0] ^= 1;
        fs::write(path, bytes).unwrap();
        assert!(journal.receipt(&call).unwrap().recover().is_err());
    }
}
