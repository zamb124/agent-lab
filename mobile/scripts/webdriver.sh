#!/bin/bash
# One compiled WebDriverAgent per run. Only the XCTest process belongs to a simulator.
set -euo pipefail
cd "$(dirname "$0")/../.."
work="${LINNEX_TEST_RESOURCE_DIR:-${LINNEX_SIM_DIR:?}}/webdriveragent"
project="$work/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj"
args=(-quiet -project "$project" -scheme WebDriverAgentRunner -derivedDataPath "$work/build" -jobs 2 CODE_SIGNING_ALLOWED=NO)
if [[ $1 == build ]]; then
    mkdir "$work"
    ln -s "$PWD/mobile/node_modules" "$work/node_modules"
    xcodebuild "${args[@]}" -destination 'generic/platform=iOS Simulator' build-for-testing
    touch "$work/ready"
    exit 0
fi
[[ -f "$work/ready" ]] || { echo "WebDriverAgent build unavailable in $work" >&2; exit 1; }
if lsof -nP -iTCP:18106 -sTCP:LISTEN >/dev/null; then echo 'XCTest port 18106 is busy' >&2; exit 1; fi
export TEST_RUNNER_USE_PORT=18106 TEST_RUNNER_USE_IP=127.0.0.1 TEST_RUNNER_MJPEG_SERVER_PORT=0
exec xcodebuild "${args[@]}" -destination "id=$1" test-without-building
