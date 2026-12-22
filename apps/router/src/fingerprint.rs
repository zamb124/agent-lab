//! Bind retries to the normalized operation. Neither multipart boundaries nor client
//! filenames identify a request. Distinct fields and adjacent files must not collide.
use axum::http::HeaderMap;
use ring::digest::{Context, SHA256};
use std::fmt::Write;

pub struct Fingerprint(Context);

impl Fingerprint {
    pub fn new(domain: &[u8]) -> Self {
        let mut result = Self(Context::new(&SHA256));
        result.add(domain);
        result
    }

    pub fn add(&mut self, bytes: &[u8]) {
        self.0.update(&(bytes.len() as u64).to_be_bytes());
        self.0.update(bytes);
    }

    pub fn finish(self) -> String {
        let mut hex = String::with_capacity(64);
        for byte in self.0.finish().as_ref() {
            write!(&mut hex, "{byte:02x}").expect("writing to String cannot fail");
        }
        hex
    }
}

pub fn retry_key(headers: &HeaderMap) -> Result<Option<String>, ()> {
    let mut values = headers.get_all("idempotency-key").iter();
    let Some(value) = values.next() else {
        return Ok(None);
    };
    let bytes = value.as_bytes();
    if values.next().is_some()
        || !(1..=255).contains(&bytes.len())
        || !bytes.iter().all(|b| b.is_ascii_graphic() && *b != b',')
    {
        return Err(());
    }
    let mut hash = Fingerprint::new(b"router-key-v1");
    hash.add(bytes);
    Ok(Some(hash.finish()))
}
