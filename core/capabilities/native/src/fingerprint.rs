//! Length-prefixed fields bind the purpose, order and exact bytes of a signed request.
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

pub fn turn_body_digest(body: &[u8]) -> String {
    let mut digest = Fingerprint::new(b"router-flow-body-v1");
    digest.add(body);
    digest.finish()
}

pub fn inference_digest(content_type: &str, body: &[u8]) -> String {
    let mut digest = Fingerprint::new(b"router-inference-v1");
    digest.add(content_type.as_bytes());
    digest.add(body);
    digest.finish()
}

/// One cache namespace per tenant, project and exact deployed model.
pub fn rerank_scope(
    company: &str,
    project: &str,
    model: &str,
    generation: &str,
    revision: &str,
) -> String {
    let mut digest = Fingerprint::new(b"router-rerank-scope-v1");
    for field in [company, project, model, generation, revision] {
        digest.add(field.as_bytes());
    }
    digest.finish()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rerank_namespaces_are_independent() {
        let scope = rerank_scope("a", "bc", "model", "g", "r");
        for changed in [
            rerank_scope("ab", "c", "model", "g", "r"),
            rerank_scope("a", "bc", "other", "g", "r"),
            rerank_scope("a", "bc", "model", "new", "r"),
            rerank_scope("a", "bc", "model", "g", "updated"),
        ] {
            assert_ne!(scope, changed);
        }
    }

    #[test]
    fn framing_separates_fields_and_purposes() {
        assert_ne!(inference_digest("ab", b"c"), inference_digest("a", b"bc"));
        assert_ne!(inference_digest("", b""), turn_body_digest(b""));
        assert_ne!(turn_body_digest(b"a"), turn_body_digest(b"a "));
    }
}
