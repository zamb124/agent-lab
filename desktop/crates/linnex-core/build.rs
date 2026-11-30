//! Бренд продукта приходит в ядро из единственных источников:
//! `productName`/`identifier` — манифест Tauri, адрес платформы — `primary_platform_domain` в `conf.json`.

use std::path::Path;

fn read_json(path: &Path) -> serde_json::Value {
    println!("cargo:rerun-if-changed={}", path.display());
    let raw =
        std::fs::read_to_string(path).unwrap_or_else(|err| panic!("{}: {err}", path.display()));
    serde_json::from_str(&raw).unwrap_or_else(|err| panic!("{}: {err}", path.display()))
}

fn require_str<'a>(value: &'a serde_json::Value, key: &str, source: &Path) -> &'a str {
    match value.get(key).and_then(serde_json::Value::as_str) {
        Some(text) if !text.is_empty() => text,
        _ => panic!("{}: обязательная строка {key}", source.display()),
    }
}

fn main() {
    let manifest_dir = std::env::var("CARGO_MANIFEST_DIR")
        .unwrap_or_else(|err| panic!("CARGO_MANIFEST_DIR: {err}"));
    let crate_dir = Path::new(&manifest_dir);
    let tauri_conf = crate_dir.join("../../src-tauri/tauri.conf.json");
    let platform_conf = crate_dir.join("../../../conf.json");

    let tauri = read_json(&tauri_conf);
    let platform = read_json(&platform_conf);
    println!(
        "cargo:rustc-env=LINNEX_PRODUCT_NAME={}",
        require_str(&tauri, "productName", &tauri_conf)
    );
    println!(
        "cargo:rustc-env=LINNEX_IDENTIFIER={}",
        require_str(&tauri, "identifier", &tauri_conf)
    );
    println!(
        "cargo:rustc-env=LINNEX_DEFAULT_HOST=https://{}",
        require_str(&platform, "primary_platform_domain", &platform_conf)
    );
}
