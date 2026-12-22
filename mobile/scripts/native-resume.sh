#!/bin/bash
# Disposable test device only. Never install on a user device, reuse its data or change global trust.
set -euo pipefail
cd "$(dirname "$0")/../.."
platform=${1:?ios or android}
export LINNEX_SIM_DIR
LINNEX_SIM_DIR=$(mktemp -d "${TMPDIR:-/tmp}/linnex-resume.XXXXXX")
dir=$LINNEX_SIM_DIR
device=
runner=
checkin=
cleanup() {
    if [[ -n $checkin ]]; then
        kill "$checkin" 2>/dev/null || true
        wait "$checkin" 2>/dev/null || true
    fi
    if [[ -n $runner ]]; then kill "$runner" 2>/dev/null || true; fi
    if [[ $platform == ios && -n $device ]]; then
        xcrun simctl shutdown "$device" || true
        xcrun simctl delete "$device"
    fi
    if [[ -n $runner ]]; then wait "$runner" || true; fi
    rm -rf "$dir"
}
trap cleanup EXIT
# Compile the production token request once for both devices before starting a simulator.
if [[ ${LINNEX_SIM_PUSH:-} == apns || ${LINNEX_SIM_PUSH:-} == fcm ]]; then
    node_modules/.bin/esbuild core/frontend/static/lib/pwa/native-token.ts --format=iife \
        --global-name=registration --target=es2022 --outfile="$dir/registration.js"
fi
if [[ $platform == ios ]]; then
    device=$(xcrun simctl create LinnexResumeQA "iPhone 17" "com.apple.CoreSimulator.SimRuntime.iOS-26-3")
    xcrun simctl boot "$device"
    xcrun simctl bootstatus "$device"
    if [[ ${LINNEX_SIM_TIMER_REPLAY:-0} == 1 ]]; then
        LINNEX_IOS_SIMULATOR="$device" uv run python -m tests.ui.e2e.ios_timer_replay
        exit 0
    fi
    xcrun simctl spawn "$device" defaults write com.apple.WebInspector RemoteInspectionEnabled -bool YES
    xcrun simctl spawn "$device" defaults write com.apple.mobilesafari WebKitDeveloperExtrasEnabledPreferenceKey -bool YES
    xcrun simctl spawn "$device" launchctl kickstart -k user/501/com.apple.webinspectord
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
            export LINNEX_TEST_FIREBASE_DIR="$(uv run python -c 'from mobile.scripts.firebase_profile import TEST_ROOT; print(TEST_ROOT)')"
        else
            unset LINNEX_TEST_FIREBASE_DIR
        fi
        unset ANDROID_GOOGLE_SERVICES_JSON_BASE64 PRODUCT
        export REQUIRE_PUSH=1 LINNEX_LOCAL_FIREBASE=1
        make mobile-push-check PUSH_CHECK_OAUTH=1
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
if [[ ${LINNEX_SIM_CALENDAR:-0} == 1 ]]; then
    [[ ${LINNEX_SIM_COMPANY:-0} == 1 && ${LINNEX_SIM_PUSH:-} =~ ^(apns|fcm)$ ]] || exit 1
    products=(linnex)
fi
bash mobile/scripts/resume-build.sh "$platform" "${products[@]}"
if [[ $platform == android ]]; then
    # A fresh AVD boots in parallel with Gradle. This limit only covers provisioning, before app launch.
    boot_timeout=${LINNEX_ANDROID_BOOT_TIMEOUT:-600}
    [[ $boot_timeout =~ ^[1-9][0-9]*$ ]] || exit 2
    deadline=$((SECONDS+boot_timeout))
    until [[ $(adb -s "$device" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; do
        if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
            echo "Android $api failed to boot before app installation" >&2
            exit 1
        fi
        sleep 1
    done
    if [[ $tag == google_apis ]]; then
        adb -s "$device" shell pm path com.google.android.gms | grep -q '^package:'
        # This AVD has only the emulated access point. A new image can still be offline at boot_completed.
        until adb -s "$device" shell 'svc wifi enable && cmd wifi status' | grep "^Wifi is enabled" >/dev/null; do
            if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
                echo "Android Wi-Fi did not start" >&2
                exit 1
            fi
            sleep 2
        done
        adb -s "$device" shell cmd wifi connect-network AndroidWifi open
        # Wait before installing APKs. Package verification itself needs Play Services on a fresh image.
        deadline=$((SECONDS+boot_timeout))
        # A new Google APIs image can have a validated network before Play Services
        # has checked in. Wait for its own success signal before requesting an FCM token.
        status=
        while true; do
            ready=$(adb -s "$device" shell '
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
    if [[ ${LINNEX_SIM_DELIVERY:-0} != 1 ]]; then adb -s "$device" reverse "tcp:${LINNEX_SIM_PORT:-19483}" "tcp:${LINNEX_SIM_PORT:-19483}"; fi
    for product in "${products[@]}"; do adb -s "$device" install "$dir/$product.apk"; done
    if [[ ${LINNEX_SIM_TIMER_REPLAY:-0} == 1 ]]; then
        for product in "${products[@]}"; do
            app=$(node -p "require('./mobile/config/products.json')['$product'].android")
            adb -s "$device" install "$dir/$product-test.apk"
            adb -s "$device" shell pm grant "$app" android.permission.POST_NOTIFICATIONS
            thread=$(openssl rand -hex 32)
            for restart in 0 1; do
                adb -s "$device" shell am force-stop "$app"
                echo "Timer replay $product restart=$restart"
                adb -s "$device" shell am instrument -w -e class io.linnex.app.TimerActionTest \
                    -e thread "$thread" -e restart "$restart" "$app.test/androidx.test.runner.AndroidJUnitRunner" \
                    | tr -d '\r' | tee "$dir/result"
                grep -Fxq 'OK (1 test)' "$dir/result"
            done
        done
        exit 0
    fi
elif [[ ${LINNEX_SIM_FILES:-0} == 1 ]]; then
    # The controller owns one serial iOS queue per run. Only WDA build
    # products are reusable. Each device gets its own runner and keychain.
    wda_dir="${LINNEX_TEST_RESOURCE_DIR:-$dir}/webdriveragent"
    wda=(-quiet -project "$wda_dir/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj"
        -scheme WebDriverAgentRunner -destination "id=$device" -derivedDataPath "$wda_dir/build" -jobs 2 CODE_SIGNING_ALLOWED=NO)
    if mkdir "$wda_dir" 2>/dev/null; then
        npm install --prefix "$wda_dir" --no-save --ignore-scripts --no-audit --no-fund appium-webdriveragent@17.4.0
        xcodebuild "${wda[@]}" build-for-testing
        touch "$wda_dir/ready"
    elif [[ ! -f $wda_dir/ready ]]; then
        echo "WebDriverAgent build unavailable in $wda_dir" >&2
        exit 1
    fi
    if lsof -nP -iTCP:18106 -sTCP:LISTEN >/dev/null; then echo 'XCTest port 18106 is busy' >&2; exit 1; fi
    TEST_RUNNER_USE_PORT=18106 TEST_RUNNER_USE_IP=127.0.0.1 TEST_RUNNER_MJPEG_SERVER_PORT=0 \
        xcodebuild "${wda[@]}" test-without-building &
    runner=$!
    deadline=$((SECONDS+240))
    until curl --noproxy '*' -fsS --max-time 3 http://127.0.0.1:18106/status >/dev/null 2>&1; do
        if ! kill -0 "$runner" || (( SECONDS >= deadline )); then
            echo "WebDriverAgent did not become ready on the temporary simulator" >&2
            exit 1
        fi
        # Xcode may leave its runner suspended while waiting for the simulator's
        # Instruments service. Only resume this simulator's stopped XCTest process.
        # Inspect the host process table. simctl spawn itself can block on a stalled simulator.
        pid=$(ps -axww -o pid=,stat=,comm= | awk -v device="/Devices/$device/data/" '
            $2 ~ /^T/ && index($0, device) && /\/WebDriverAgentRunner-Runner[.]app\/WebDriverAgentRunner-Runner$/ {print $1}')
        if [[ $pid =~ ^[0-9]+$ ]]; then kill -CONT "$pid"; fi
        sleep 1
    done
fi
if [[ ${LINNEX_SIM_DELIVERY:-0} == 1 ]]; then
    uv run python -m tests.ui.e2e.native_delivery
    if [[ $platform == ios && ${LINNEX_SIM_SLOW:-0} == 1 ]]; then
        LINNEX_PREVIEW_SIMULATOR="$device" uv run python -m mobile.scripts.check_preview
    fi
    exit 0
fi
suites=(tests/ui/e2e/native_resume.py)
if [[ ${LINNEX_SIM_CALENDAR:-0} == 1 ]]; then
    suites=(tests/ui/e2e/native_calendar.py)
elif [[ ${LINNEX_SIM_COMPANY:-0} == 1 ]]; then
    suites=(tests/ui/e2e/native_company.py)
    if [[ ${LINNEX_SIM_SLOW:-0} == 1 && -z ${LINNEX_SIM_PUSH:-} ]]; then
        suites=(tests/ui/e2e/native_retry.py "${suites[@]}")
    fi
fi
args=(--wait-for-stack -n0 --reruns 0 -q)
if [[ -n ${LINNEX_PYTEST_PYTHON:-} ]]; then
    args+=(-p scripts.testing.evidence --evidence-dir "${TEST_RUN_DIR:?}" --junitxml "$TEST_RUN_DIR/junit.xml" -o "cache_dir=$TEST_RUN_DIR/cache")
    "$LINNEX_PYTEST_PYTHON" -m pytest "${args[@]}" "${suites[@]}"
else
    uv run pytest "${args[@]}" "${suites[@]}"
fi
