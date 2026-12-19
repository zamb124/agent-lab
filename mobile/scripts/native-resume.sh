#!/bin/bash
# Disposable test device only. Never install on a user device, reuse its data or change global trust.
set -euo pipefail
cd "$(dirname "$0")/../.."
platform=${1:?ios or android}
export UI_E2E_USE_LVH_ME=1 LINNEX_SIM_DIR
LINNEX_SIM_DIR=$(mktemp -d "${TMPDIR:-/tmp}/linnex-resume.XXXXXX")
dir=$LINNEX_SIM_DIR
device=
runner=
cleanup() {
    if [[ -n $runner ]]; then kill "$runner" 2>/dev/null || true; fi
    if [[ $platform == ios && -n $device ]]; then
        xcrun simctl shutdown "$device" || true
        xcrun simctl delete "$device"
    fi
    if [[ -n $runner ]]; then wait "$runner" || true; fi
    rm -rf "$dir"
}
trap cleanup EXIT
if [[ $platform == ios ]]; then
    device=$(xcrun simctl create LinnexResumeQA "iPhone 17" "com.apple.CoreSimulator.SimRuntime.iOS-26-3")
    xcrun simctl boot "$device"
    xcrun simctl bootstatus "$device"
    xcrun simctl spawn "$device" defaults write com.apple.WebInspector RemoteInspectionEnabled -bool YES
    xcrun simctl spawn "$device" defaults write com.apple.mobilesafari WebKitDeveloperExtrasEnabledPreferenceKey -bool YES
    xcrun simctl spawn "$device" launchctl kickstart -k user/501/com.apple.webinspectord
    if [[ ${LINNEX_SIM_FILES:-0} == 1 ]]; then
        if lsof -nP -iTCP:18106 -sTCP:LISTEN >/dev/null; then echo 'XCTest port 18106 is busy' >&2; exit 1; fi
        npm install --prefix "$dir" --no-save --ignore-scripts --no-audit --no-fund appium-webdriveragent@17.4.0
        TEST_RUNNER_USE_PORT=18106 TEST_RUNNER_USE_IP=127.0.0.1 TEST_RUNNER_MJPEG_SERVER_PORT=0 \
            xcodebuild -quiet -project "$dir/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj" \
            -scheme WebDriverAgentRunner -destination "id=$device" -derivedDataPath "$dir/wda-dd" -jobs 4 test CODE_SIGNING_ALLOWED=NO &
        runner=$!
    fi
elif [[ $platform == android ]]; then
    export ANDROID_HOME=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
    export PATH="$ANDROID_HOME/platform-tools:$PATH"
    export JAVA_HOME=${JAVA_HOME:-"/Applications/Android Studio.app/Contents/jbr/Contents/Home"}
    export ANDROID_AVD_HOME="$dir/avd"
    api=${LINNEX_ANDROID_API:-35}
    [[ $api == 35 || $api == 36 ]] || { echo "Use Android API 35 or 36" >&2; exit 1; }
    image="system-images/android-$api/default/arm64-v8a"
    sdk=${LINNEX_EMULATOR_SDK:-$ANDROID_HOME}
    if [[ -z ${LINNEX_EMULATOR_SDK:-} && ! -f "$sdk/$image/system.img" ]]; then
        sdk="$HOME/Library/Caches/Linnex/android-sdk"
    fi
    if [[ ! -x "$sdk/emulator/emulator" || ! -f "$sdk/$image/system.img" ]]; then
        echo "Set LINNEX_EMULATOR_SDK to the SDK with emulator and system-images;android-$api;default;arm64-v8a" >&2
        exit 1
    fi
    device=emulator-5586
    if adb devices | grep -q "^$device"; then echo "$device is busy" >&2; exit 1; fi
    mkdir -p "$ANDROID_AVD_HOME/LinnexQA.avd"
    printf 'path=%s/LinnexQA.avd\ntarget=android-%s\n' "$ANDROID_AVD_HOME" "$api" > "$ANDROID_AVD_HOME/LinnexQA.ini"
    cat > "$ANDROID_AVD_HOME/LinnexQA.avd/config.ini" <<AVD
abi.type=arm64-v8a
hw.cpu.arch=arm64
hw.cpu.ncore=4
hw.ramSize=3072
hw.lcd.width=720
hw.lcd.height=1600
hw.lcd.density=280
hw.keyboard=yes
hw.mainKeys=no
disk.dataPartition.size=4096M
image.sysdir.1=$image/
tag.id=default
AVD
    ANDROID_HOME="$sdk" ANDROID_SDK_ROOT="$sdk" "$sdk/emulator/emulator" -avd LinnexQA -port 5586 \
        -no-window -no-audio -no-snapshot -gpu swiftshader -no-boot-anim &
    runner=$!
else
    exit 2
fi
printf '%s\n' "$device" > "$dir/udid"
bash mobile/scripts/resume-build.sh "$platform"
deadline=$((SECONDS+240))
if [[ $platform == android ]]; then
    until [[ $(adb -s "$device" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; do
        kill -0 "$runner" && (( SECONDS < deadline )) || exit 1
        sleep 1
    done
    adb -s "$device" reverse tcp:19483 tcp:19483
    adb -s "$device" reverse tcp:8000 tcp:8000
    for product in linnex agents; do adb -s "$device" install "$dir/$product.apk"; done
elif [[ -n $runner ]]; then
    until curl --noproxy '*' -fsS --max-time 3 http://127.0.0.1:18106/status >/dev/null 2>&1; do
        kill -0 "$runner" && (( SECONDS < deadline )) || exit 1
        # Xcode may leave its runner suspended while waiting for the simulator's
        # Instruments service. Only resume this simulator's stopped XCTest process.
        pid=$(xcrun simctl spawn "$device" launchctl list | awk '/UIKitApplication:com.facebook.WebDriverAgentRunner.xctrunner/ {print $1}')
        if [[ $pid =~ ^[0-9]+$ && $(ps -p "$pid" -o stat=) == T* ]]; then
            kill -CONT "$pid"
        fi
        sleep 1
    done
fi
suite=native_resume
if [[ ${LINNEX_SIM_COMPANY:-0} == 1 ]]; then suite=native_company; fi
uv run pytest --wait-for-stack -n0 --reruns 0 -q "tests/ui/e2e/$suite.py"
