#!/usr/bin/env bash
# Проверки без отправки сборок. Вызывать через make mobile-check из корня Git.
set +x
set -euo pipefail

fail() { echo "$*" >&2; exit 1; }
require_tool() { command -v "$1" >/dev/null || fail "Не найден $1. См. .cursor/skills/mobile-engineer/release.md"; }
require_file() { [[ -f "$1" && -r "$1" ]] || fail "Нет доступа к файлу $1"; }

case "${PLATFORM:-all}" in all|ios|android) ;; *) fail "PLATFORM=ios или PLATFORM=android" ;; esac
require_tool npm
echo "Node $(node --version), npm $(npm --version)"

if [[ ${PLATFORM:-all} != android ]]; then
  for tool in xcodebuild xcrun pod security; do require_tool "$tool"; done
  xcodebuild -version
  sdk=$(xcrun --sdk iphoneos --show-sdk-version)
  pods=$(pod --version)
  echo "iOS SDK $sdk, CocoaPods $pods"
  if [[ -n ${ASC_P8:-}${ASC_KEY_ID:-}${ASC_ISSUER_ID:-} ]]; then
    : "${ASC_KEY_ID:?}" "${ASC_ISSUER_ID:?}" "${ASC_P8:?}"
    [[ $ASC_P8 == /* ]] || fail "Укажи абсолютный путь ASC_P8"
    require_file "$ASC_P8"
    openssl pkey -in "$ASC_P8" -noout -passin pass: || fail "Проверь ASC_P8"
  elif ! security find-identity -v -p codesigning | grep -E 'Apple (Development|Distribution):' >/dev/null; then
    fail "Нет локальной подписи Apple. Проверь Xcode → Settings → Accounts и сертификаты."
  fi
  echo "Apple — проверены локальные инструменты. Команду, соглашения и номера сверяй в App Store Connect."
fi

if [[ ${PLATFORM:-all} != ios ]]; then
  for tool in fastlane openssl; do require_tool "$tool"; done
  export JAVA_HOME="${JAVA_HOME:-/Applications/Android Studio.app/Contents/jbr/Contents/Home}"
  export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}" PATH="$JAVA_HOME/bin:$PATH"
  require_file "$JAVA_HOME/bin/keytool"
  require_file "$ANDROID_HOME/platforms/android-36/android.jar"
  require_file "$ANDROID_HOME/build-tools/35.0.0/apksigner"
  "$JAVA_HOME/bin/java" -version
  PLAY_JSON=${PLAY_JSON:-"$HOME/.android-keys/linnex-mobile-releases/play-testing.json"}
  [[ $PLAY_JSON == /* ]] || fail "Укажи абсолютный путь PLAY_JSON"
  require_file "$PLAY_JSON"
  export FASTLANE_SKIP_UPDATE_CHECK=1 FASTLANE_OPT_OUT=1 FASTLANE_DISABLE_COLORS=1
  packages=$(node -p 'Object.values(require("./mobile/config/products.json")).map(p=>p.android).join("\n")')
  while IFS= read -r id; do
    echo "$id — проверка upload key и Google Play internal"
    keys="$HOME/.android-keys/$id"
    for f in upload.p12 upload.password upload-certificate.pem; do require_file "$keys/$f"; done
    keytool -exportcert -keystore "$keys/upload.p12" -alias upload -storepass:file "$keys/upload.password" |
      cmp - <(openssl x509 -in "$keys/upload-certificate.pem" -outform DER) || fail "Проверь upload key для $id"
    fastlane run google_play_track_version_codes package_name:"$id" track:internal json_key:"$PLAY_JSON"
  done <<< "$packages"
  echo "Для нового BUILD учитывай также остальные треки и ранее загруженные AAB."
fi
