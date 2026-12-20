#!/bin/sh
# Both linux/amd64 images need native optional packages even if npm exits zero.
set -eu
verify_native() {
  node --input-type=commonjs <<'JS'
const { existsSync } = require("node:fs");
const { packages } = require("./package-lock.json");
const missing = Object.keys(packages).filter(path =>
    /-linux-x64(?:-gnu)?$|\/linux-x64$/.test(path) && !existsSync(path + "/package.json")
);
if (missing.length) {
    console.error("Missing Linux native dependencies:", missing.join(", "));
    process.exit(1);
}
JS
}

for registry in "${NPM_REGISTRY:-https://registry.npmjs.org}" https://npm-mirror.gitverse.ru https://registry.npmjs.org; do
  if npm ci --registry "$registry" --replace-registry-host=npmjs --no-audit --no-fund \
      --prefer-offline --maxsockets=8 --fetch-retries=2 && verify_native; then
    exit 0
  fi
done
exit 1
