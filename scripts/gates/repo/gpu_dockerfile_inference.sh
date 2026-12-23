#!/usr/bin/env bash
# Native inference dependencies belong only to the dedicated image.
set -euo pipefail

root="$(cd "$(dirname "$0")/../../.." && pwd)"
if ! grep -Fq -- '--group inference' "$root/Dockerfile.base.gpu" ||
   grep -Fq -- '--group inference' "$root/Dockerfile.base"; then
  echo 'check-gpu-dockerfile-inference failed. Check the dependency groups in the base images.' >&2
  exit 1
fi
echo 'check-gpu-dockerfile-inference OK'
