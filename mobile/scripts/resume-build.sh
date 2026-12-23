#!/bin/bash
# Build isolated debug copies. Never change the checked-in trust policy or product origins.
set -euo pipefail
cd "$(dirname "$0")/../.."
platform=$1
shift
(( $# > 0 )) || exit 1
dir=${LINNEX_SIM_DIR:?}
export UI_E2E_WORKER=${UI_E2E_WORKER:-gw0}
export LINNEX_SIM_PORT=${LINNEX_SIM_PORT:-19483}
[[ $UI_E2E_WORKER =~ ^[a-z0-9]+$ && $LINNEX_SIM_PORT =~ ^[0-9]+$ ]] || exit 2
host="ui-$UI_E2E_WORKER"
device=$(cat "$dir/udid")
"$(brew --prefix openssl@3)/bin/openssl" req -x509 -newkey rsa:2048 -nodes -keyout "$dir/key.pem" \
    -out "$dir/cert.pem" -days 1 -subj "/CN=$host.lvh.me" \
    -addext "subjectAltName=DNS:lvh.me,DNS:$host.lvh.me,DNS:$host-c2.lvh.me" -addext 'extendedKeyUsage=serverAuth'
# Each device lane runs sequentially. Share only the native project and
# incremental compiler outputs within this run, never a device or its state.
lane=$platform
if [[ $platform == android && ${LINNEX_SIM_PUSH:-} == fcm ]]; then lane=android-fcm; fi
for product in "$@"; do
    [[ $product == linnex || $product == agents ]] || exit 2
    root=${LINNEX_TEST_RESOURCE_DIR:-$dir}
    work="$root/$lane-$product"
    if [[ ! -d $work ]]; then
        project=$(TMPDIR="$root" node mobile/scripts/prepare.ts "$product" "$platform")
        mv "$project" "$work"
        ln -s "$PWD/mobile/node_modules" "$work/node_modules"
        cp "$work/capacitor.config.json" "$work/base-config.json"
        cp "$work/www/index.html" "$work/base-index.html"
        if [[ $platform == ios ]]; then
            cp "$work/ios/App/App/Info.plist" "$work/base-info.plist"
        fi
    elif [[ ! -f $work/.synced ]]; then
        echo "Incomplete native project for $lane/$product" >&2
        exit 1
    fi
    (
        cd "$work"
        node --input-type=module - "$platform" <<'JS'
import fs from 'node:fs';
const config = JSON.parse(fs.readFileSync('base-config.json', 'utf8'));
const company = process.env.LINNEX_SIM_COMPANY === '1';
const host = 'ui-' + process.env.UI_E2E_WORKER;
const origin = new URL('https://' + (company ? '' : host + '.') + 'lvh.me:' + process.env.LINNEX_SIM_PORT);
const shell = config.plugins.LinnexShell;
const hosts = company ? [origin.hostname, host + '.lvh.me', host + '-c2.lvh.me'] : [origin.hostname];
config.server.allowNavigation.push(...hosts);
if (process.argv[2] === 'android') {
    config.server.allowNavigation.push(...hosts.map(host => host + ':' + origin.port));
    config.android.webContentsDebuggingEnabled = true;
    const manifest = 'android/app/src/main/AndroidManifest.xml';
    if (!fs.existsSync('.synced')) fs.writeFileSync(manifest, fs.readFileSync(manifest, 'utf8').replace('<application', '<application android:networkSecurityConfig="@xml/test_network"'));
}
const local = text => text.replaceAll(shell.origin, origin.origin)
    .replaceAll(encodeURIComponent(shell.origin), encodeURIComponent(origin.origin));
// Transport acceptance runs only the native bridge, without a gateway or a user session.
fs.writeFileSync('www/index.html', process.env.LINNEX_SIM_DELIVERY === '1'
    ? '<!doctype html><meta charset="utf-8"><title>Push delivery</title>'
    : local(fs.readFileSync('base-index.html', 'utf8')));
shell.entry = local(shell.entry);
shell.origin = origin.origin;
fs.writeFileSync('capacitor.config.json', JSON.stringify(config));
JS
        if [[ $platform == ios ]]; then
            cp base-info.plist ios/App/App/Info.plist
            # The disposable simulator uses the local gateway instead of a production host.
            /usr/libexec/PlistBuddy -c 'Add :WKAppBoundDomains: string lvh.me' ios/App/App/Info.plist
            if [[ ${LINNEX_SIM_FILES:-0} == 1 ]]; then
                for key in UIFileSharingEnabled LSSupportsOpeningDocumentsInPlace; do
                    plutil -replace "$key" -bool YES ios/App/App/Info.plist
                done
            fi
        else
            mkdir -p android/app/src/main/res/raw
            cp "$dir/cert.pem" android/app/src/main/res/raw/test_root.pem
            cat > android/app/src/main/res/xml/test_network.xml <<XML
<network-security-config>
    <domain-config>
        <domain>lvh.me</domain>
        <domain>$host.lvh.me</domain>
        <domain>$host-c2.lvh.me</domain>
        <trust-anchors><certificates src="@raw/test_root"/></trust-anchors>
    </domain-config>
</network-security-config>
XML
        fi
        if [[ -f .synced ]]; then
            npm run cap:copy -- "$platform"
        else
            npm run "cap:$platform:sync"
            touch .synced
        fi
        if [[ $platform == ios ]]; then
            xcodebuild -quiet -workspace ios/App/App.xcworkspace -scheme App -configuration Debug -jobs 4 \
                -sdk iphonesimulator -destination "id=$device" -derivedDataPath "$work/build" build
            # Simulator builds need Xcode's simulated entitlements to register with sandbox APNs.
            entitlements="$work/build/Build/Intermediates.noindex/App.build/Debug-iphonesimulator/App.build/App.app-Simulated.xcent"
            if [[ $(plutil -extract aps-environment raw -o - "$entitlements") != development ]]; then
                echo "Missing sandbox APNs entitlement for $product" >&2
                exit 1
            fi
            ln -s "$work/build/Build/Products/Debug-iphonesimulator/App.app" "$dir/$product.app"
        else
            cd android
            tasks=(:app:assembleDebug)
            if [[ ${LINNEX_SIM_TIMER_REPLAY:-0} == 1 ]]; then tasks+=(:app:assembleDebugAndroidTest); fi
            bash gradlew --build-cache --max-workers=3 "${tasks[@]}"
            if [[ ${LINNEX_SIM_TIMER_REPLAY:-0} == 1 ]]; then
                cp app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk "$dir/$product-test.apk"
            fi
            cp app/build/outputs/apk/debug/app-debug.apk "$dir/$product.apk"
        fi
    )
done
