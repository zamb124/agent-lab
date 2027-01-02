//! Only a route from a verified, pinned publication can be opened. No outbound
//! provider call takes place until the corresponding DB claim has committed.
use super::{Failure, UNAVAILABLE};
use base64::{Engine, engine::general_purpose::URL_SAFE};
use linnex_capabilities::PublicationScope;
use ring::aead::{AES_256_GCM, Aad, LessSafeKey, Nonce, UnboundKey};
use serde_json::Value;
use std::env;
use zeroize::Zeroizing;

pub(super) struct PublicationKeys {
    current: LessSafeKey,
    previous: Option<LessSafeKey>,
}

fn read_key(name: &str) -> Result<Option<LessSafeKey>, &'static str> {
    let invalid = "Invalid Router publication key";
    if env::var_os(name).is_none() {
        return Ok(None);
    }
    let encoded = Zeroizing::new(env::var(name).map_err(|_| invalid)?);
    let bytes = Zeroizing::new(URL_SAFE.decode(encoded.as_bytes()).map_err(|_| invalid)?);
    if name == "ROUTER_PUBLICATION_PREVIOUS_KEY"
        && env::var("ROUTER_PUBLICATION_KEY").is_ok_and(|value| value == *encoded)
    {
        return Err(invalid);
    }
    for role in [
        "ROUTER_IDENTITY_PRIVATE_KEY",
        "ROUTER_RECEIPT_PRIVATE_KEY",
        "ROUTER_RECEIPT_PREVIOUS_PRIVATE_KEY",
        "ROUTER_PERMIT_PRIVATE_KEY",
        "ROUTER_CONTROL_TOKEN",
        "ROUTER_INFERENCE_TOKEN",
    ] {
        if let Ok(value) = env::var(role)
            && (value == *encoded
                || value.as_bytes() == bytes.as_slice()
                || URL_SAFE.decode(value.as_bytes()).is_ok_and(|v| v == *bytes))
        {
            return Err(invalid);
        }
    }
    Ok(Some(LessSafeKey::new(
        UnboundKey::new(&AES_256_GCM, &bytes).map_err(|_| invalid)?,
    )))
}

impl PublicationKeys {
    pub(super) fn configured() -> Result<Option<Self>, &'static str> {
        let current = read_key("ROUTER_PUBLICATION_KEY")?;
        let previous = read_key("ROUTER_PUBLICATION_PREVIOUS_KEY")?;
        match current {
            Some(current) => Ok(Some(Self { current, previous })),
            None if previous.is_none() => Ok(None),
            None => Err("Missing active Router publication key"),
        }
    }

    pub(super) fn open(
        &self,
        encoded: &str,
        scope: PublicationScope<'_>,
    ) -> Result<Value, Failure> {
        if encoded.len() > 65536 {
            return Err(UNAVAILABLE);
        }
        let aad = scope.encode().map_err(|_| UNAVAILABLE)?;
        let bytes = URL_SAFE
            .decode(encoded.as_bytes())
            .map_err(|_| UNAVAILABLE)?;
        let (prefix, ciphertext) = bytes.split_at_checked(12).ok_or(UNAVAILABLE)?;
        for key in std::iter::once(&self.current).chain(&self.previous) {
            let nonce = Nonce::try_assume_unique_for_key(prefix).map_err(|_| UNAVAILABLE)?;
            let mut buffer = Zeroizing::new(ciphertext.to_owned());
            if let Ok(plain) = key.open_in_place(nonce, Aad::from(&aad), &mut buffer) {
                return serde_json::from_slice(plain).map_err(|_| UNAVAILABLE);
            }
        }
        Err(UNAVAILABLE)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn published_before_upgrade_is_readable_during_rotation() {
        // Generated once by RoutePublisher at 1c72d223f with bytes(range(32)).
        // These are wire fixtures. Never re-encode them with the current writer.
        const PROOF: &str = "u5X4qibXha9zgDBv70eLUV8-DnEMWppFvf-IKALOjPR97kbhUtQZDbzu";
        const ROUTE: &str =
            "akuNiHfG1IEyE6aURp2dHRVj4V5bv7hNlZoS388aACESxzFIWI2YgtCu_MI8LSaWCzrbfskGR7OP03Q=";
        let key = |bytes: &[u8]| LessSafeKey::new(UnboundKey::new(&AES_256_GCM, bytes).unwrap());
        let keys = PublicationKeys {
            current: key(&[99; 32]),
            previous: Some(key(&(0..32).collect::<Vec<_>>())),
        };
        let route = |company| PublicationScope::Route {
            company,
            project: "demo",
            principal: "actor",
            release: "v1",
            model: "test/chat",
            method: "chat/completions",
            target: "target",
            revision: "r1",
        };
        assert_eq!(
            keys.open(PROOF, PublicationScope::Readiness { release: "v1" })
                .ok(),
            Some(json!({"ready": true}))
        );
        assert_eq!(
            keys.open(ROUTE, route("tenant")).ok(),
            Some(json!({"provider": "demo", "version": 1}))
        );
        assert!(keys.open(ROUTE, route("other")).is_err());
        assert!(keys.open(PROOF, route("tenant")).is_err());
        let retired = PublicationKeys {
            previous: None,
            ..keys
        };
        assert!(retired.open(ROUTE, route("tenant")).is_err());
    }
}
