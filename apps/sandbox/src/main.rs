use sandbox::{oci, registry, release};

use anyhow::{Context, Result, bail};
use std::{env, path::PathBuf};

#[tokio::main]
async fn main() -> Result<()> {
    let args = env::args_os()
        .skip(1)
        .map(PathBuf::from)
        .collect::<Vec<_>>();
    match args.as_slice() {
        [op] if op == "serve" => sandbox::server::serve().await,
        [op, company, program] if op == "warm" => {
            sandbox::engine::Engine::new(sandbox::server::settings()?)?
                .warm(
                    company.to_str().context("invalid company")?,
                    program.to_str().context("invalid program")?,
                )
                .await
        }
        [op, phase, pairs @ ..] if op == "lock" && pairs.len().is_multiple_of(2) => {
            let entries = pairs
                .as_chunks::<2>()
                .0
                .iter()
                .map(|[name, url]| {
                    Ok((
                        name.to_str().context("expected UTF-8 path")?,
                        url.to_str().context("expected UTF-8 URL")?,
                    ))
                })
                .collect::<Result<Vec<_>>>()?;
            print!(
                "{}",
                sandbox::lock(phase.to_str().context("expected phase")?, entries).await?
            );
            Ok(())
        }
        [op, base, packages, destination] if op == "bundle" => {
            release::bundle(base, packages, destination)
        }
        [op, source, target, destination] if op == "release" => {
            release::prepare(source, target, destination)
        }
        [op, root, arch, extra @ ..] if op == "audit" && extra.len() <= 1 => {
            let arch = arch.to_str().unwrap_or_default();
            let inventory = oci::audit(root, arch)?;
            let programs = extra
                .first()
                .map(|snapshot| {
                    registry::verified(snapshot, arch, &inventory).map(|rows| rows.len())
                })
                .transpose()?;
            println!(
                "{}",
                serde_json::json!({
                    "manifests":inventory.images.len(), "bytes":inventory.bytes,
                    "architecture":arch, "programs":programs
                })
            );
            Ok(())
        }
        _ => {
            bail!(
                "usage: sandbox serve | sandbox warm COMPANY PROGRAM | sandbox lock build|runtime PATH URL [PATH URL ...] | sandbox bundle BASE PACKAGES DESTINATION | sandbox release SOURCE TARGET DESTINATION | sandbox audit PROGRAMS ARCH [REGISTRY]"
            )
        }
    }
}
