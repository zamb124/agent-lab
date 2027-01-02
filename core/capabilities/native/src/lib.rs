//! Ed25519 envelope shared by platform issuers, Router and execution workers.
//! Verify the original encoded segment before decoding or inspecting any claims.
mod fingerprint;
mod publication;
pub use fingerprint::{Fingerprint, inference_digest, rerank_scope, turn_body_digest};
pub use publication::PublicationScope;

use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD as B64};
use ring::signature::{ED25519, Ed25519KeyPair, KeyPair, UnparsedPublicKey};
use zeroize::Zeroizing;

pub struct Issuer(Ed25519KeyPair);

#[derive(Clone, Copy, PartialEq, Eq)]
pub struct Verifier([u8; 32]);

#[derive(Debug, PartialEq)]
pub struct InvalidToken;

impl Issuer {
    pub fn from_seed(seed: &[u8]) -> Result<Self, InvalidToken> {
        Ed25519KeyPair::from_seed_unchecked(seed)
            .map(Self)
            .map_err(|_| InvalidToken)
    }

    pub fn from_encoded(encoded: &str) -> Result<Self, InvalidToken> {
        let seed = Zeroizing::new(B64.decode(encoded).map_err(|_| InvalidToken)?);
        Self::from_seed(&seed)
    }

    pub fn verifier(&self) -> Verifier {
        Verifier(
            self.0
                .public_key()
                .as_ref()
                .try_into()
                .expect("Ed25519 key size"),
        )
    }

    pub fn sign(&self, payload: &[u8]) -> String {
        let mut encoded = B64.encode(payload);
        let signature = self.0.sign(encoded.as_bytes());
        encoded.push('.');
        B64.encode_string(signature.as_ref(), &mut encoded);
        encoded
    }
}

impl Verifier {
    pub fn from_raw(public: &[u8]) -> Result<Self, InvalidToken> {
        Ok(Self(public.try_into().map_err(|_| InvalidToken)?))
    }

    pub fn from_encoded(public: &str) -> Result<Self, InvalidToken> {
        Self::from_raw(&B64.decode(public).map_err(|_| InvalidToken)?)
    }

    pub fn verify(&self, token: &str) -> Result<Vec<u8>, InvalidToken> {
        let (payload, signature) = token.split_once('.').ok_or(InvalidToken)?;
        if signature.len() != 86 || payload.is_empty() {
            return Err(InvalidToken);
        }
        let bytes = B64.decode(signature).map_err(|_| InvalidToken)?;
        UnparsedPublicKey::new(&ED25519, self.0)
            .verify(payload.as_bytes(), &bytes)
            .map_err(|_| InvalidToken)?;
        B64.decode(payload).map_err(|_| InvalidToken)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signatures_are_canonical_and_confined_to_one_issuer() {
        let key = Issuer::from_seed(&[4; 32]).unwrap();
        let other = Issuer::from_seed(&[5; 32]).unwrap();
        let signed = key.sign(b"{ \"test\": 42 }");
        assert_eq!(key.verifier().verify(&signed).unwrap(), b"{ \"test\": 42 }");
        assert!(other.verifier().verify(&signed).is_err());
        for malformed in [
            "no-dot".to_owned(),
            signed.replace('.', ".."),
            format!("{signed}="),
            format!("a{signed}"),
        ] {
            assert!(key.verifier().verify(&malformed).is_err());
        }
        assert!(Issuer::from_seed(&[0; 31]).is_err());
        assert!(Verifier::from_encoded(&B64.encode([0; 33])).is_err());
    }
}
