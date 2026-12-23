#!/usr/bin/env bash
# Bootstrap missing wheels from locked archives. No builds or unlocked downloads in the final install.
set -euo pipefail
cd "$(dirname "$0")/../../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

uv export --quiet --frozen --no-default-groups --no-emit-local \
  --group platform --group sync \
  --no-annotate --no-header -o "$work/requirements.txt"
env -u UV_NO_SYNC uv run --isolated --locked --only-group wheel-tools \
  python -m scripts.gates.repo.ft_wheels "$work/requirements.txt" > "$work/sources.txt"
uv venv --python "$(cat .python-version)" "$work/venv"
python="$work/venv/bin/python"
if [[ -s $work/sources.txt ]]; then
    echo "Building missing FT wheels: $(cut -d= -f1 "$work/sources.txt" | xargs)"
    UV_CONCURRENT_BUILDS=2 CMAKE_BUILD_PARALLEL_LEVEL=2 \
      CARGO_BUILD_JOBS=2 GRPC_PYTHON_BUILD_EXT_COMPILER_JOBS=2 MAKEFLAGS=-j2 \
      uv pip install --python "$python" --require-hashes --no-deps -r "$work/sources.txt"
fi
uv pip install --python "$python" --require-hashes --only-binary :all: -r "$work/requirements.txt"
uv build --python "$python" --wheel --out-dir "$work/sdk" ./sdk
uv pip install --python "$python" --no-index --only-binary :all: "$work"/sdk/*.whl
uv pip check --python "$python"
echo "check-ft-wheels: OK"
