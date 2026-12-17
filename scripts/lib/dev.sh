#!/usr/bin/env bash

set -euo pipefail

_LIB_DIR="$(dirname "${BASH_SOURCE[0]}")"
source "$_LIB_DIR/paths.sh"

if [ -t 1 ]; then
    RED=$'\033[0;31m'
    GREEN=$'\033[0;32m'
    YELLOW=$'\033[0;33m'
    BLUE=$'\033[0;34m'
    BOLD=$'\033[1m'
    DIM=$'\033[2m'
    NC=$'\033[0m'
else
    RED='' GREEN='' YELLOW='' BLUE='' BOLD='' DIM='' NC=''
fi

ok()   { echo -e "${GREEN}ok${NC}"; }
fail() { echo -e "${RED}failed${NC}"; }
step() { printf "%s... " "$1"; }

# CI sets UV_PYTHON to the matrix cell's Python (setup-uv's python-version). Locally it is unset,
# so 3.12 runs. No --no-sync: a fresh CI checkout has no environment until uv run makes one.
run_uv() {
    uv run --python "${UV_PYTHON:-3.12}" "$@"
}
