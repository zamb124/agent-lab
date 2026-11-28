//! Хранение подключения и API-ключа в штатном keychain ОС:
//! Windows Credential Manager / macOS Keychain / Linux Secret Service — crate `keyring`.

use serde::{Deserialize, Serialize};
use thiserror::Error;

const SERVICE_NAME: &str = "com.linnex.desktop";
const KEY_ACCOUNT: &str = "linnex-api-key";
const PROFILE_ACCOUNT: &str = "linnex-profile";

#[derive(Debug, Error)]
pub enum AuthStoreError {
    #[error("keyring: {0}")]
    Keyring(#[from] keyring::Error),
    #[error("serde: {0}")]
    Serde(#[from] serde_json::Error),
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AuthProfile {
    pub host: String,
    pub company_id: String,
    pub company_name: String,
    pub company_subdomain: String,
    pub user_id: String,
    pub user_name: String,
}

pub fn save_credentials(profile: &AuthProfile, api_key: &str) -> Result<(), AuthStoreError> {
    let key_entry = keyring::Entry::new(SERVICE_NAME, KEY_ACCOUNT)?;
    key_entry.set_password(api_key)?;
    let profile_entry = keyring::Entry::new(SERVICE_NAME, PROFILE_ACCOUNT)?;
    profile_entry.set_password(&serde_json::to_string(profile)?)?;
    Ok(())
}

pub fn load_credentials() -> Result<Option<(AuthProfile, String)>, AuthStoreError> {
    let key_entry = keyring::Entry::new(SERVICE_NAME, KEY_ACCOUNT)?;
    let profile_entry = keyring::Entry::new(SERVICE_NAME, PROFILE_ACCOUNT)?;
    let key = match key_entry.get_password() {
        Ok(k) => k,
        Err(keyring::Error::NoEntry) => return Ok(None),
        Err(e) => return Err(e.into()),
    };
    let raw = match profile_entry.get_password() {
        Ok(p) => p,
        Err(keyring::Error::NoEntry) => return Ok(None),
        Err(e) => return Err(e.into()),
    };
    let profile: AuthProfile = serde_json::from_str(&raw)?;
    Ok(Some((profile, key)))
}

pub fn load_profile() -> Result<Option<AuthProfile>, AuthStoreError> {
    Ok(load_credentials()?.map(|(p, _)| p))
}

pub fn load_api_key() -> Result<Option<String>, AuthStoreError> {
    Ok(load_credentials()?.map(|(_, k)| k))
}

pub fn clear_credentials() -> Result<(), AuthStoreError> {
    for account in [KEY_ACCOUNT, PROFILE_ACCOUNT] {
        let entry = keyring::Entry::new(SERVICE_NAME, account)?;
        match entry.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => {}
            Err(e) => return Err(e.into()),
        }
    }
    Ok(())
}

// ---------- PKCE ----------

pub fn generate_pkce_pair() -> (String, String) {
    use base64::Engine as _;
    use sha2::Digest as _;
    let verifier_raw = uuid::Uuid::new_v4().as_simple().to_string()
        + &uuid::Uuid::new_v4().as_simple().to_string();
    let verifier: String = verifier_raw.chars().take(64).collect();
    let digest = sha2::Sha256::digest(verifier.as_bytes());
    let challenge = base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(digest);
    (verifier, challenge)
}

pub fn generate_handoff_state() -> String {
    uuid::Uuid::new_v4().as_simple().to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pkce_verifier_and_challenge_format() {
        let (verifier, challenge) = generate_pkce_pair();
        assert!(verifier.len() >= 43);
        assert!(verifier.len() <= 128);
        assert!(
            !challenge.contains('='),
            "challenge must be unpadded base64url"
        );
        assert!(!challenge.contains('+'));
        assert!(!challenge.contains('/'));
    }

    #[test]
    fn pkce_pairs_are_unique() {
        let a = generate_pkce_pair();
        let b = generate_pkce_pair();
        assert_ne!(a.0, b.0);
        assert_ne!(a.1, b.1);
    }

    #[test]
    fn pkce_challenge_is_sha256_of_verifier() {
        use base64::Engine as _;
        use sha2::Digest as _;
        let (verifier, challenge) = generate_pkce_pair();
        let digest = sha2::Sha256::digest(verifier.as_bytes());
        let expected = base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(digest);
        assert_eq!(challenge, expected);
    }

    #[test]
    fn state_is_uuid_hex() {
        let state = generate_handoff_state();
        assert_eq!(state.len(), 32);
        assert!(state.chars().all(|c| c.is_ascii_hexdigit()));
    }
}
