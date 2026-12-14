#!/usr/bin/env bash
# Build one signed variant. Only "internal" sends it to TestFlight or Play internal.
set +x
set -euo pipefail
umask 077
if [[ $# != 5 || ( $5 != build && $5 != internal ) ]]; then
  echo 'Usage: bash mobile/scripts/internal.sh <product> <ios|android> <version> <build-number> <build|internal>' >&2
  exit 2
fi
os=$2
mode=$5
if [[ $os == android && $mode == internal ]]; then
  export REQUIRE_PUSH=1
  PLAY_JSON=${PLAY_JSON:-"$HOME/.android-keys/linnex-mobile-releases/play-testing.json"}
  [[ $PLAY_JSON == /* && -f $PLAY_JSON && -r $PLAY_JSON ]] || { echo 'Set PLAY_JSON to the absolute service account JSON path' >&2; exit 2; }
  command -v fastlane >/dev/null
  export FASTLANE_SKIP_UPDATE_CHECK=1 FASTLANE_OPT_OUT=1
fi
if [[ $os == ios && -n ${ASC_P8:-}${ASC_KEY_ID:-}${ASC_ISSUER_ID:-} ]]; then
  : "${ASC_KEY_ID:?}" "${ASC_ISSUER_ID:?}"
  [[ ${ASC_P8:-} == /* && -r ${ASC_P8:-} ]] || { echo 'Set ASC_P8 to an absolute path' >&2; exit 2; }
fi
if [[ $os == android && -z ${ANDROID_GOOGLE_SERVICES_JSON_BASE64:-} ]]; then
  id=$(node -p 'require("./mobile/config/products.json")[process.argv[1]].android' "$1")
  firebase="$HOME/.android-keys/$id/google-services.json"
  if [[ -r $firebase ]]; then
    ANDROID_GOOGLE_SERVICES_JSON_BASE64=$(base64 < "$firebase")
    export ANDROID_GOOGLE_SERVICES_JSON_BASE64
  fi
fi
work=$(node "$(dirname "$0")/prepare.ts" "$1" "$os" "$3" "$4")
unset ANDROID_GOOGLE_SERVICES_JSON_BASE64
cd "$work"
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
  echo "$aab"
  if [[ $mode == internal ]]; then
    fastlane supply --package_name "$id" --json_key "$PLAY_JSON" --aab "$aab" \
      --track internal --release_status completed --skip_upload_apk --skip_upload_metadata \
      --skip_upload_images --skip_upload_screenshots --skip_upload_changelogs
  fi
else
  auth=(-allowProvisioningUpdates)
  if [[ -n ${ASC_P8:-} ]]; then
    auth+=(-authenticationKeyPath "$ASC_P8" -authenticationKeyID "$ASC_KEY_ID" -authenticationKeyIssuerID "$ASC_ISSUER_ID")
  fi
  xcodebuild -workspace ios/App/App.xcworkspace -scheme App -configuration Release \
    -destination 'generic/platform=iOS' -archivePath "$work/App.xcarchive" "${auth[@]}" archive
  echo "$work/App.xcarchive"
  if [[ $mode == internal ]]; then
    plutil -create xml1 export.plist
    plutil -insert method -string app-store-connect export.plist
    plutil -insert destination -string upload export.plist
    plutil -insert manageAppVersionAndBuildNumber -bool NO export.plist
    xcodebuild -exportArchive -archivePath "$work/App.xcarchive" -exportOptionsPlist export.plist \
      -exportPath "$work/export" "${auth[@]}"
  fi
fi
