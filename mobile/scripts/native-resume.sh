#!/bin/bash
# Disposable test device only. Never install on a user device, reuse its data or change global trust.
set -euo pipefail
cd "$(dirname "$0")/../.."
platform=${1:?ios or android}
# Direct mobile targets run the same free-threaded platform as make test.
export PYTHON_GIL=0
python=(uv run python)
if [[ -n ${LINNEX_PYTEST_PYTHON:-} ]]; then
    python=("$LINNEX_PYTEST_PYTHON")
fi
if [[ -z ${LINNEX_TEST_RESOURCE_DIR:-} ]]; then
    "${python[@]}" -m scripts.dev.ui_dependencies --mobile
fi
export LINNEX_SIM_DIR
LINNEX_SIM_DIR=$(mktemp -d "${TMPDIR:-/tmp}/linnex-resume.XXXXXX")
dir=$LINNEX_SIM_DIR
device=
runner=
checkin=
stop_child() {
    local pid=$1 deadline=$((SECONDS+10))
    [[ -n $pid ]] || return 0
    kill "$pid" 2>/dev/null || true
    while kill -0 "$pid" 2>/dev/null; do
        if (( SECONDS >= deadline )); then
            echo "Disposable $platform child $pid did not stop after SIGTERM" >&2
            kill -KILL "$pid" 2>/dev/null || true
            break
        fi
        sleep 0.2
    done
    wait "$pid" 2>/dev/null || true
}
device_command() {
    "${python[@]}" -m tests.ui.e2e.native_device "$@"
}
device_simctl() {
    local timeout=45
    if [[ $1 == bootstatus ]]; then timeout=240; fi
    device_command "$timeout" xcrun simctl "$@"
}
device_adb() {
    device_command 45 adb -s "$device" "$@"
}
cleanup() {
    stop_child "$checkin"
    stop_child "$runner"
    if [[ $platform == ios && -n $device ]]; then
        device_simctl shutdown "$device" || true
        device_simctl delete "$device"
    fi
    rm -rf "$dir"
}
trap cleanup EXIT
if [[ $platform == ios ]]; then
    device=$(device_simctl create LinnexResumeQA "iPhone 17" "com.apple.CoreSimulator.SimRuntime.iOS-26-3")
    device_simctl boot "$device"
    if [[ ${LINNEX_SIM_TIMER_REPLAY:-0} == 1 ]]; then
        device_simctl bootstatus "$device"
        LINNEX_IOS_SIMULATOR="$device" "${python[@]}" -m tests.ui.e2e.ios_timer_replay
        exit 0
    fi
elif [[ $platform == android ]]; then
    export ANDROID_HOME=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
    export PATH="$ANDROID_HOME/platform-tools:$PATH"
    export JAVA_HOME=${JAVA_HOME:-"/Applications/Android Studio.app/Contents/jbr/Contents/Home"}
    export ANDROID_AVD_HOME="$dir/avd"
    api=${LINNEX_ANDROID_API:-35}
    [[ $api == 35 || $api == 36 ]] || { echo "Use Android API 35 or 36" >&2; exit 1; }
    # SwiftShader competes with WebView and the simultaneous iOS build for CPU.
    gpu=${LINNEX_ANDROID_GPU:-}
    if [[ -z $gpu ]]; then
        if [[ $OSTYPE == darwin* && $HOSTTYPE == arm64 ]]; then gpu=host; else gpu=swiftshader; fi
    fi
    [[ $gpu == swiftshader || $gpu == host ]] || { echo "Use swiftshader or host graphics" >&2; exit 1; }
    tag=default
    if [[ ${LINNEX_SIM_PUSH:-} == fcm ]]; then
        tag=google_apis
        if [[ -z ${PUSH_TEST_FCM_FILE:-} ]]; then
            export PUSH_PROFILE=test
            export LINNEX_TEST_FIREBASE_DIR="$("${python[@]}" -c 'from mobile.scripts.firebase_profile import TEST_ROOT; print(TEST_ROOT)')"
        else
            unset LINNEX_TEST_FIREBASE_DIR
        fi
        unset ANDROID_GOOGLE_SERVICES_JSON_BASE64 PRODUCT
        export REQUIRE_PUSH=1 LINNEX_LOCAL_FIREBASE=1
        if [[ ${LINNEX_SIM_FCM_CHECKED:-0} != 1 ]]; then
            make mobile-push-check PUSH_CHECK_OAUTH=1
        fi
    fi
    image="system-images/android-$api/$tag/arm64-v8a"
    sdk=${LINNEX_EMULATOR_SDK:-$ANDROID_HOME}
    if [[ -z ${LINNEX_EMULATOR_SDK:-} && ! -f "$sdk/$image/system.img" ]]; then
        sdk="$HOME/Library/Caches/Linnex/android-sdk"
    fi
    if [[ ! -x "$sdk/emulator/emulator" || ! -f "$sdk/$image/system.img" ]]; then
        echo "Set LINNEX_EMULATOR_SDK to the SDK with emulator and system-images;android-$api;$tag;arm64-v8a" >&2
        exit 1
    fi
    device=emulator-${LINNEX_ANDROID_PORT:-5584}
    devices=$(device_command 45 adb devices)
    if grep -q "^$device" <<< "$devices"; then echo "$device is busy" >&2; exit 1; fi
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
tag.id=$tag
AVD
    ANDROID_HOME="$sdk" ANDROID_SDK_ROOT="$sdk" "$sdk/emulator/emulator" -avd LinnexQA -port "${device#emulator-}" \
        -no-window -no-audio -no-snapshot -gpu "$gpu" -no-boot-anim &
    runner=$!
    if [[ $tag == google_apis ]]; then
        # Capture success from first boot. Gradle and APK installs can outlast the logcat ring buffer.
        adb -s "$device" wait-for-device logcat -b main -s Checkin:I > "$dir/checkin.log" &
        checkin=$!
    fi
else
    exit 2
fi
printf '%s\n' "$device" > "$dir/udid"
products=(linnex agents)
if [[ ${LINNEX_SIM_CALENDAR:-0} == 1 || ${LINNEX_SIM_SUPPORT:-0} == 1 ]]; then
    [[ ${LINNEX_SIM_COMPANY:-0} == 1 && ${LINNEX_SIM_PUSH:-} =~ ^(apns|fcm)$ ]] || exit 1
    products=(linnex)
fi
bash mobile/scripts/resume-build.sh "$platform" "${products[@]}"
if [[ $platform == ios ]]; then
    # First boot migrates a fresh simulator in parallel with the native build.
    device_simctl bootstatus "$device"
    device_simctl spawn "$device" defaults write com.apple.WebInspector RemoteInspectionEnabled -bool YES
    device_simctl spawn "$device" defaults write com.apple.mobilesafari WebKitDeveloperExtrasEnabledPreferenceKey -bool YES
    device_simctl spawn "$device" launchctl kickstart -k user/501/com.apple.webinspectord
    device_simctl keychain "$device" add-root-cert "$dir/cert.pem"
    for product in "${products[@]}"; do device_simctl install "$device" "$dir/$product.app"; done
fi
if [[ $platform == android ]]; then
    # A fresh AVD boots in parallel with Gradle. This limit only covers provisioning, before app launch.
    boot_timeout=${LINNEX_ANDROID_BOOT_TIMEOUT:-600}
    [[ $boot_timeout =~ ^[1-9][0-9]*$ ]] || exit 2
    deadline=$((SECONDS+boot_timeout))
    until [[ $(device_adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; do
        if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
            echo "Android $api failed to boot before app installation" >&2
            exit 1
        fi
        sleep 1
    done
    if [[ $tag == google_apis ]]; then
        device_adb shell pm path com.google.android.gms | grep -q '^package:'
        # This AVD has only the emulated access point. A new image can still be offline at boot_completed.
        until device_adb shell 'svc wifi enable && cmd wifi status' | grep "^Wifi is enabled" >/dev/null; do
            if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
                echo "Android Wi-Fi did not start" >&2
                exit 1
            fi
            sleep 2
        done
        device_adb shell cmd wifi connect-network AndroidWifi open
        # Wait before installing APKs. Package verification itself needs Play Services on a fresh image.
        deadline=$((SECONDS+boot_timeout))
        # A new Google APIs image can have a validated network before Play Services
        # has checked in. Wait for its own success signal before requesting an FCM token.
        status=
        while true; do
            ready=$(device_adb shell '
                dumpsys window | grep mCurrentFocus | grep -i launcher >/dev/null || echo launcher
                # A LISTEN request can mention VALIDATED even with no default network.
                connectivity=$(dumpsys connectivity)
                default=$(echo "$connectivity" | sed -n "s/^Active default network: \([0-9][0-9]*\)$/\1/p")
                if [ -z "$default" ] || ! echo "$connectivity" | grep -F "NetworkAgentInfo{network{$default}" | grep -wq IS_VALIDATED; then
                    echo network
                fi
                echo complete
            ' | tr -d '\r' | tr '\n' ' ') || ready="adb unavailable"
            if ! grep -Fq "Checkin Operation finished with result: SUCCESS" "$dir/checkin.log"; then
                ready="checkin $ready"
            fi
            if [[ "$ready" == "complete " ]]; then
                echo "Android ready: launcher, validated network, Play Services check-in"
                break
            fi
            if [[ "$ready" != "$status" ]]; then
                status=$ready
                echo "Android waiting for ${status%complete }"
            fi
            if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
                echo "Android not ready: ${status%complete }" >&2
                exit 1
            fi
            sleep 2
        done
    fi
    if [[ ${LINNEX_SIM_DELIVERY:-0} != 1 ]]; then device_adb reverse "tcp:${LINNEX_SIM_PORT:-19483}" "tcp:${LINNEX_SIM_PORT:-19483}"; fi
    for product in "${products[@]}"; do device_adb install "$dir/$product.apk"; done
    if [[ ${LINNEX_SIM_TIMER_REPLAY:-0} == 1 ]]; then
        for product in "${products[@]}"; do
            app=$(node -p "require('./mobile/config/products.json')['$product'].android")
            device_adb install "$dir/$product-test.apk"
            device_adb shell pm grant "$app" android.permission.POST_NOTIFICATIONS
            thread=$(openssl rand -hex 32)
            for restart in 0 1; do
                device_adb shell am force-stop "$app"
                echo "Timer replay $product restart=$restart"
                device_command 120 adb -s "$device" shell am instrument -w -e class io.linnex.app.TimerActionTest \
                    -e thread "$thread" -e restart "$restart" "$app.test/androidx.test.runner.AndroidJUnitRunner" \
                    | tr -d '\r' | tee "$dir/result"
                grep -Fxq 'OK (1 test)' "$dir/result"
            done
        done
        exit 0
    fi
elif [[ ${LINNEX_SIM_FILES:-0} == 1 ]]; then
    if [[ -z ${LINNEX_TEST_RESOURCE_DIR:-} ]]; then
        bash mobile/scripts/webdriver.sh build
    fi
    bash mobile/scripts/webdriver.sh "$device" &
    runner=$!
    deadline=$((SECONDS+240))
    until curl --noproxy '*' -fsS --max-time 3 http://127.0.0.1:18106/status >/dev/null 2>&1; do
        if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
            echo "WebDriverAgent did not become ready on the temporary simulator" >&2
            exit 1
        fi
        # Xcode can suspend its XCTest runner. Never enumerate host processes here.
        # This optional probe must not prevent the next WebDriverAgent health check.
        if jobs=$(device_command 3 xcrun simctl spawn "$device" launchctl list); then
            pid=$(awk '$1 ~ /^[0-9]+$/ && $3 ~ /^UIKitApplication:com[.]facebook[.]WebDriverAgentRunner[.]xctrunner\[/ {print $1}' <<< "$jobs")
            if [[ $pid =~ ^[0-9]+$ ]]; then kill -CONT "$pid"; fi
        fi
        sleep 1
    done
fi
if [[ ${LINNEX_SIM_DELIVERY:-0} == 1 ]]; then
    "${python[@]}" -m tests.ui.e2e.native_delivery
    if [[ $platform == ios && ${LINNEX_SIM_SLOW:-0} == 1 ]]; then
        LINNEX_PREVIEW_SIMULATOR="$device" "${python[@]}" -m mobile.scripts.check_preview
    fi
    exit 0
fi
shift
suites=("$@")
if (( ${#suites[@]} == 0 )); then
    # Standalone make targets have no controller to provide the suite.
    paths=$("${python[@]}" -c '
from scripts.testing.profiles import standalone_native_paths
print(*standalone_native_paths())
')
    [[ -n $paths ]] || { echo "Missing native pytest suite" >&2; exit 1; }
    read -r -a suites <<< "$paths"
fi
args=(--wait-for-stack -n0 --reruns 0 -q)
if [[ -n ${LINNEX_PYTEST_PYTHON:-} ]]; then
    args+=(-p scripts.testing.evidence --evidence-dir "${TEST_RUN_DIR:?}" --junitxml "$TEST_RUN_DIR/junit.xml" -o "cache_dir=$TEST_RUN_DIR/cache")
fi
"${python[@]}" -m pytest "${args[@]}" "${suites[@]}"
