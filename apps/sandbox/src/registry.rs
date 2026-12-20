use crate::oci::{Inventory, Publication, digest_hex, hash};
use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use std::{collections::BTreeMap, fmt::Write, fs::File, io::BufReader, path::Path};

#[derive(Deserialize, serde::Serialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Program {
    pub company_id: String,
    pub program_id: String,
    pub build_key: String,
    pub architecture: String,
    pub manifest_digest: String,
    pub image_bytes: u64,
    pub source_digest: String,
    pub is_function: bool,
    pub runtime_digest: String,
    pub builder_digest: Option<String>,
    pub shim_digest: String,
}

pub fn identity(company: &str, key: &str) -> Result<String> {
    ensure!(!company.trim().is_empty(), "missing company");
    digest_hex(key)?;
    Ok(digest_hex(&hash(format!("{company}:{key}").as_bytes()))?.to_owned())
}

impl Program {
    pub fn key(&self, task: &str) -> Result<String> {
        for id in [&self.source_digest, &self.runtime_digest, &self.shim_digest]
            .into_iter()
            .chain(&self.builder_digest)
        {
            digest_hex(id)?;
        }
        let json = serde_json::to_string(&(
            &self.source_digest,
            self.is_function,
            &self.architecture,
            &self.runtime_digest,
            &self.builder_digest,
            &self.shim_digest,
            task,
        ))?;
        // The build key uses compact ASCII JSON, including UTF-16 surrogate pairs.
        let mut canonical = String::with_capacity(json.len());
        for unit in json.encode_utf16() {
            if unit < 127 {
                canonical.push(unit as u8 as char);
            } else {
                write!(&mut canonical, "\\u{unit:04x}")?;
            }
        }
        Ok(hash(canonical.as_bytes()))
    }

    fn publication<'a>(&self, arch: &str, inventory: &'a Inventory) -> Result<&'a Publication> {
        ensure!(
            self.program_id == identity(&self.company_id, &self.build_key)?,
            "inconsistent program identity"
        );
        ensure!(self.architecture == arch, "unexpected architecture");
        digest_hex(&self.manifest_digest)?;
        let scope = digest_hex(&hash(self.company_id.as_bytes()))?.to_owned();
        let publication = inventory
            .images
            .get(&(scope, self.manifest_digest.clone()))
            .context("missing company publication")?;
        ensure!(
            publication.size == self.image_bytes,
            "incorrect publication size"
        );
        Ok(publication)
    }

    fn verify(&self, arch: &str, inventory: &Inventory) -> Result<()> {
        let task = self.publication(arch, inventory)?.task(&self.shim_digest)?;
        ensure!(self.key(&task)? == self.build_key, "inconsistent build key");
        Ok(())
    }
}

pub fn verified(
    snapshot: &Path,
    arch: &str,
    inventory: &Inventory,
) -> Result<BTreeMap<String, Program>> {
    let input = BufReader::new(File::open(snapshot)?);
    let mut programs = BTreeMap::new();
    for (n, program) in serde_json::Deserializer::from_reader(input)
        .into_iter::<Program>()
        .enumerate()
    {
        let program = program?;
        program
            .verify(arch, inventory)
            .with_context(|| format!("publication {}", n + 1))?;
        ensure!(
            programs
                .insert(program.program_id.clone(), program)
                .is_none(),
            "duplicate publication"
        );
    }
    ensure!(!programs.is_empty(), "empty registry snapshot");
    Ok(programs)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_existing_program_identifiers() -> Result<()> {
        let key = format!("sha256:{}", "1".repeat(64));
        assert_eq!(
            identity("system", &key)?,
            "0405c6203a22823233f21b01599604614ba7c38907d86c988bdd5062ef8d3607"
        );
        assert_eq!(
            identity("клиент", &key)?,
            "e53afb7404ee3881fad56983cf04b16c28757c4cb9e82d794e966229e92f6a2a"
        );
        assert!(identity("", &key).is_err());
        assert!(identity("system", "invalid").is_err());
        Ok(())
    }

    #[test]
    fn refuses_cross_company_references_and_incorrect_quota() -> Result<()> {
        let key = hash(b"source");
        let mut row = Program {
            company_id: "acme".into(),
            program_id: identity("acme", &key)?,
            build_key: key,
            architecture: "arm64".into(),
            manifest_digest: hash(b"image"),
            image_bytes: 10,
            source_digest: format!("sha256:{}", "0".repeat(64)),
            runtime_digest: format!("sha256:{}", "1".repeat(64)),
            builder_digest: None,
            is_function: true,
            shim_digest: format!("sha256:{}", "2".repeat(64)),
        };
        let mut inventory = Inventory::default();
        inventory.images.insert(
            (
                digest_hex(&hash(b"acme"))?.into(),
                row.manifest_digest.clone(),
            ),
            Publication {
                size: 10,
                layer: Default::default(),
            },
        );
        assert_eq!(
            row.key(r#"{"argv":["тест🧪"]}"#)?,
            "sha256:3a498bb488f06db5016fae680ff6d1cd7cd06d4b5df7a69306693c48406e1fb3"
        );
        row.publication("arm64", &inventory)?;
        assert!(row.publication("amd64", &inventory).is_err());
        row.image_bytes = 11;
        assert!(row.publication("arm64", &inventory).is_err());
        row.image_bytes = 10;
        row.company_id = "other".into();
        row.program_id = identity("other", &row.build_key)?;
        assert!(row.publication("arm64", &inventory).is_err());
        Ok(())
    }
}
