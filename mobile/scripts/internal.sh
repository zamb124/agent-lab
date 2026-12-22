#!/usr/bin/env bash
# Build one signed variant. Only "internal" sends it to TestFlight or Play internal.
set +x
set -euo pipefail
umask 077
if [[ $# != 5 || ( $5 != build && $5 != internal && $5 != rustore ) ]]; then
  echo 'Usage: bash mobile/scripts/internal.sh <product> <ios|android|aurora> <version> <build-number> <build|internal|rustore>' >&2
  exit 2
fi
os=$2
mode=$5
if [[ $os == aurora && ( $mode != build || -n ${ASO_DRAFT:-} ) ]]; then
  echo 'Для Авроры доступна только mobile-build без ASO_DRAFT. Подача RPM выполняется в консоли.' >&2
  exit 2
fi
if [[ $mode == rustore ]]; then
  [[ $os == android && -n $3 && -n $4 ]] || { echo 'RuStore requires Android, VERSION and BUILD' >&2; exit 2; }
  export ANDROID_STORE=rustore
else
  unset ANDROID_STORE
fi
if [[ -n ${ASO_DRAFT:-} && $mode != build ]]; then
  echo 'Используйте ASO_DRAFT только с mobile-build. Рассылка отключена.' >&2
  exit 2
fi
if [[ $os == android && $mode != build ]]; then
  export REQUIRE_PUSH=1
  PLAY_JSON=${PLAY_JSON:-"$HOME/.android-keys/linnex-mobile-releases/play-testing.json"}
  [[ $PLAY_JSON == /* && -f $PLAY_JSON && -r $PLAY_JSON ]] || { echo 'Set PLAY_JSON to the absolute service account JSON path' >&2; exit 2; }
  if [[ $mode == internal ]]; then command -v fastlane >/dev/null; fi
  export FASTLANE_SKIP_UPDATE_CHECK=1 FASTLANE_OPT_OUT=1
fi
if [[ $os == ios && -n ${ASC_P8:-}${ASC_KEY_ID:-}${ASC_ISSUER_ID:-} ]]; then
  : "${ASC_KEY_ID:?}" "${ASC_ISSUER_ID:?}"
  [[ ${ASC_P8:-} == /* && -r ${ASC_P8:-} ]] || { echo 'Set ASC_P8 to an absolute path' >&2; exit 2; }
fi
if [[ $os == android ]]; then export LINNEX_LOCAL_FIREBASE=1; fi
scripts=$(cd "$(dirname "$0")" && pwd)
work=$(node "$scripts/prepare.ts" "$1" "$os" "$3" "$4")
unset ANDROID_GOOGLE_SERVICES_JSON_BASE64
cd "$work"
if [[ $os == aurora ]]; then
  node "$scripts/aso.ts" "$1" "$os" "$work"
  exec bash "$scripts/aurora.sh" "$3" "$4"
fi
id=$(node -p 'require("./capacitor.config.json").appId')
echo "$id $3 ($4) $work"
if [[ $os == android ]]; then
  export JAVA_HOME="${JAVA_HOME:-/Applications/Android Studio.app/Contents/jbr/Contents/Home}"
  export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}" PATH="$JAVA_HOME/bin:$PATH"
  keys="$HOME/.android-keys/$id"
  [[ -r $keys/upload.p12 && -r $keys/upload.password && -r $keys/upload-certificate.pem ]] || { echo "Missing upload key for $id" >&2; exit 2; }
fi
npm ci
npm run "cap:$os:sync"
if [[ $os == android ]]; then
  cd android
  (
    export ANDROID_KEYSTORE_PATH="$keys/upload.p12" ANDROID_KEY_ALIAS=upload
    ANDROID_KEYSTORE_PASSWORD=$(cat "$keys/upload.password")
    export ANDROID_KEYSTORE_PASSWORD ANDROID_KEY_PASSWORD="$ANDROID_KEYSTORE_PASSWORD"
    ./gradlew --no-daemon bundleRelease
  )
  aab="$PWD/app/build/outputs/bundle/release/app-release.aab"
  jarsigner -verify "$aab"
  keytool -printcert -rfc -jarfile "$aab" | openssl x509 -outform DER > "$work/bundle.der"
  openssl x509 -in "$keys/upload-certificate.pem" -outform DER | cmp - "$work/bundle.der"
  binary="$aab"
else
  auth=(-allowProvisioningUpdates)
  if [[ -n ${ASC_P8:-} ]]; then
    auth+=(-authenticationKeyPath "$ASC_P8" -authenticationKeyID "$ASC_KEY_ID" -authenticationKeyIssuerID "$ASC_ISSUER_ID")
  fi
  xcodebuild -workspace ios/App/App.xcworkspace -scheme App -configuration Release \
    -destination 'generic/platform=iOS' -archivePath "$work/App.xcarchive" "${auth[@]}" archive
  binary="$work/App.xcarchive"
fi

node "$scripts/aso.ts" "$1" "$os" "$work"
echo "$binary"
if [[ $mode == rustore ]]; then
  cd "$scripts/../.."
  PLAY_JSON="$PLAY_JSON" uv run python mobile/scripts/play_apk.py "$1" "$4" "$HOME/Downloads/RuStore" --bundle "$aab"
  exit 0
fi
[[ $mode == internal ]] || exit 0
if [[ $os == android ]]; then
  fastlane supply --package_name "$id" --json_key "$PLAY_JSON" --aab "$aab" \
    --track internal --release_status completed --skip_upload_apk --skip_upload_metadata \
    --skip_upload_images --skip_upload_screenshots --skip_upload_changelogs
else
  plutil -create xml1 export.plist
  plutil -insert method -string app-store-connect export.plist
  plutil -insert destination -string upload export.plist
  plutil -insert manageAppVersionAndBuildNumber -bool NO export.plist
  xcodebuild -exportArchive -archivePath "$work/App.xcarchive" -exportOptionsPlist export.plist \
    -exportPath "$work/export" "${auth[@]}"
fi
