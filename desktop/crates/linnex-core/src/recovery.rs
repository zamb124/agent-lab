//! One authenticated local outcome per call. A reservation with no result is never retried.
use crate::contract::{ClientToolCallSpec, ClientToolResultItem};
use crate::{auth_store, sha256_hex, CoreError, CoreResult};
use ring::{
    aead::{self, Aad, LessSafeKey, Nonce, UnboundKey},
    rand::{SecureRandom, SystemRandom},
};
use std::fs::{self, OpenOptions};
use std::io::{Error, ErrorKind, Read, Write};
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

    pub fn lease(&self) -> Receipt<'_> {
        Receipt {
            path: self.dir.join("ide-lease"),
            key: &self.key,
            aad: self.scope.as_bytes().to_vec(),
        }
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
            Err(err) if err.kind() == ErrorKind::NotFound => {
                if self.path.with_extension("pending").try_exists()? {
                    return Err(uncertain());
                }
                return Ok(None);
            }
            Err(err) => return Err(err.into()),
        };
        if !bytes.is_empty() {
            return self.decode(&mut bytes).map(Some);
        }
        // A crash may have left the authenticated response between sync and rename.
        // Only a verified result can complete an empty reservation.
        let pending = self.path.with_extension("pending");
        match OpenOptions::new().read(true).write(true).open(&pending) {
            Ok(mut file) => {
                file.lock()?;
                file.read_to_end(&mut bytes)?;
                let result = self.decode(&mut bytes)?;
                if pending.try_exists()? {
                    file.sync_all()?;
                    fs::rename(pending, &self.path)?;
                    sync_parent(&self.path)?;
                }
                Ok(Some(result))
            }
            // The publisher may have renamed the file since our first read.
            Err(err) if err.kind() == ErrorKind::NotFound => {
                self.decode(&mut fs::read(&self.path)?).map(Some)
            }
            Err(err) => Err(err.into()),
        }
    }

    pub fn read_lease(&self) -> CoreResult<(String, Option<String>)> {
        self.decode(&mut fs::read(&self.path)?)
    }

    fn decode<T: serde::de::DeserializeOwned>(&self, bytes: &mut [u8]) -> CoreResult<T> {
        if bytes.len() < aead::NONCE_LEN {
            return Err(uncertain());
        }
        let (nonce, payload) = bytes.split_at_mut(aead::NONCE_LEN);
        let nonce = Nonce::try_assume_unique_for_key(nonce).map_err(|_| uncertain())?;
        let plain = self
            .key
            .open_in_place(nonce, Aad::from(&self.aad), payload)
            .map_err(|_| uncertain())?;
        Ok(serde_json::from_slice(plain)?)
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

    pub fn save_lease(self, id: &str, project: Option<&str>) -> CoreResult<()> {
        crate::paths::write_atomic(&self.path, &self.seal(&(id, project))?)?;
        OpenOptions::new()
            .write(true)
            .open(&self.path)?
            .sync_all()?;
        sync_parent(&self.path)
    }

    fn seal(&self, result: &impl serde::Serialize) -> CoreResult<Vec<u8>> {
        let mut nonce = [0; aead::NONCE_LEN];
        SystemRandom::new()
            .fill(&mut nonce)
            .map_err(|_| Error::other("random source unavailable"))?;
        let mut payload = serde_json::to_vec(result)?;
        self.key
            .seal_in_place_append_tag(
                Nonce::assume_unique_for_key(nonce),
                Aad::from(&self.aad),
                &mut payload,
            )
            .map_err(|_| Error::other("could not encrypt local result"))?;
        Ok([nonce.as_slice(), &payload].concat())
    }

    pub fn finish(self, result: &ClientToolResultItem) -> CoreResult<()> {
        let sealed = self.seal(result)?;
        let pending = self.path.with_extension("pending");
        let mut options = OpenOptions::new();
        options.create_new(true).write(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut file = options.open(&pending)?;
        file.lock()?;
        file.write_all(&sealed)?;
        file.sync_all()?;
        fs::rename(pending, &self.path)?;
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
        // Recreate the crash boundary after flushing ciphertext but before publishing.
        let pending = path.with_extension("pending");
        fs::rename(&path, &pending).unwrap();
        fs::File::create_new(&path).unwrap();
        let sealed = fs::read(&pending).unwrap();
        fs::write(&pending, &sealed[..sealed.len() - 1]).unwrap();
        assert!(open("task").receipt(&call).unwrap().recover().is_err());
        assert_eq!(fs::metadata(&path).unwrap().len(), 0);
        fs::write(&pending, &sealed).unwrap();
        assert!(open("other").receipt(&call).unwrap().recover().is_err());
        assert_eq!(fs::metadata(&path).unwrap().len(), 0);
        assert_eq!(
            open("task").receipt(&call).unwrap().recover().unwrap(),
            Some(result)
        );
        assert!(open("other").receipt(&call).unwrap().recover().is_err());
        assert!(!pending.exists());
        let mut bytes = fs::read(&path).unwrap();
        assert!(!String::from_utf8_lossy(&bytes).contains("report"));
        bytes[0] ^= 1;
        fs::write(path, bytes).unwrap();
        assert!(journal.receipt(&call).unwrap().recover().is_err());
    }
}
