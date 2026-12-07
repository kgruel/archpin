#!/usr/bin/env bash
# DESC: Run the default test suite (pytest passthrough; the parity lane skips unless SIFTD_SRC and FROZEN are set)
# Usage: ./dev test [pytest args...]
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    if [ $# -eq 0 ]; then
        run_uv pytest tests/ -q
    else
        run_uv pytest tests/ "$@"
    fi
}

main "$@"
