#!/usr/bin/env bash
# DESC: Run the opt-in parity lane against a siftd checkout (needs SIFTD_SRC and FROZEN)
# Usage: SIFTD_SRC=/path/to/siftd FROZEN=/path/to/frozen ./dev parity [pytest args...]
source "$(dirname "$0")/lib/dev.sh"

main() {
    cd "$PROJECT_ROOT"
    if [ -z "${SIFTD_SRC:-}" ] || [ -z "${FROZEN:-}" ]; then
        echo "SIFTD_SRC (a siftd checkout) and FROZEN (the frozen snapshot) must both be set"
        exit 1
    fi
    # Never write bytecode into the siftd checkout the lane reads.
    PYTHONDONTWRITEBYTECODE=1 run_uv pytest tests/parity/ -p no:cacheprovider -q -rs "$@"
}

main "$@"
