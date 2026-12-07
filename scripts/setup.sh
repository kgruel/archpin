#!/usr/bin/env bash
# DESC: Create the Python 3.12 environment with the dev dependencies (uv sync)
# Usage: ./dev setup
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    step "Sync"
    uv sync --python 3.12 > /dev/null 2>&1 && ok || { fail; uv sync --python 3.12; exit 1; }
}

main "$@"
