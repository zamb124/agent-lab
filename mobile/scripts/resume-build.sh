#!/bin/bash
# Build isolated debug copies. Never change the checked-in trust policy or product origins.
set -euo pipefail
cd "$(dirname "$0")/../.."
platform=$1
dir=${LINNEX_SIM_DIR:?}
device=$(cat "$dir/udid")
"$(brew --prefix openssl@3)/bin/openssl" req -x509 -newkey rsa:2048 -nodes -keyout "$dir/key.pem" \
    -out "$dir/cert.pem" -days 1 -subj '/CN=ui-gw0.lvh.me' \
    -addext 'subjectAltName=DNS:ui-gw0.lvh.me' -addext 'extendedKeyUsage=serverAuth'
if [[ $platform == ios ]]; then
    xcrun simctl keychain "$device" add-root-cert "$dir/cert.pem"
fi
for product in linnex agents; do
    work=$(TMPDIR="$dir" node mobile/scripts/prepare.ts "$product" "$platform")
    ln -s "$PWD/mobile/node_modules" "$work/node_modules"
    (
        cd "$work"
        node --input-type=module - "$platform" <<'JS'
import fs from 'node:fs';
const config = JSON.parse(fs.readFileSync('capacitor.config.json', 'utf8'));
const origin = new URL('https://ui-gw0.lvh.me:19483');
const shell = config.plugins.LinnexShell;
config.server.allowNavigation.push(origin.hostname);
if (process.argv[2] === 'android') {
    config.server.allowNavigation.push(origin.host);
    config.android.webContentsDebuggingEnabled = true;
    const manifest = 'android/app/src/main/AndroidManifest.xml';
    fs.writeFileSync(manifest, fs.readFileSync(manifest, 'utf8').replace('<application', '<application android:networkSecurityConfig="@xml/test_network"'));
}
const local = text => text.replaceAll(shell.origin, origin.origin)
    .replaceAll(encodeURIComponent(shell.origin), encodeURIComponent(origin.origin));
fs.writeFileSync('www/index.html', local(fs.readFileSync('www/index.html', 'utf8')));
shell.entry = local(shell.entry);
shell.origin = origin.origin;
fs.writeFileSync('capacitor.config.json', JSON.stringify(config));
JS
        if [[ $platform == ios ]]; then
            if [[ ${LINNEX_SIM_FILES:-0} == 1 ]]; then
                for key in UIFileSharingEnabled LSSupportsOpeningDocumentsInPlace; do
                    plutil -replace "$key" -bool YES ios/App/App/Info.plist
                done
            fi
            npm run cap:ios:sync
            xcodebuild -quiet -workspace ios/App/App.xcworkspace -scheme App -configuration Debug -jobs 4 \
                -sdk iphonesimulator -destination "id=$device" -derivedDataPath "$work/build" CODE_SIGNING_ALLOWED=NO build
            xcrun simctl install "$device" "$work/build/Build/Products/Debug-iphonesimulator/App.app"
        else
            mkdir -p android/app/src/main/res/raw
            cp "$dir/cert.pem" android/app/src/main/res/raw/test_root.pem
            cat > android/app/src/main/res/xml/test_network.xml <<'XML'
<network-security-config>
    <domain-config>
        <domain>ui-gw0.lvh.me</domain>
        <trust-anchors><certificates src="@raw/test_root"/></trust-anchors>
    </domain-config>
</network-security-config>
XML
            npm run cap:android:sync
            cd android
            bash gradlew --max-workers=3 :app:assembleDebug
            cp app/build/outputs/apk/debug/app-debug.apk "$dir/$product.apk"
        fi
    )
done
