#!/usr/bin/env bash
# DESC: Lint without edits, then the test suite (the gate; CI runs exactly this)
source "$(dirname "$0")/lib/dev.sh"

main() {
    local verbose=0
    for arg in "$@"; do
        case "$arg" in
            -v|--verbose) verbose=1 ;;
            --help|-h) echo "Usage: ./dev check [-v]"; exit 0 ;;
        esac
    done

    cd "$PROJECT_ROOT"

    if [ $verbose -eq 1 ]; then
        bash "$PROJECT_ROOT/scripts/lint.sh"
        run_uv pytest tests/ -v --tb=short
    else
        bash "$PROJECT_ROOT/scripts/lint.sh" || exit 1
        step "Tests"
        run_uv pytest tests/ -q --tb=line > /dev/null 2>&1 && ok || { fail; run_uv pytest tests/ -q --tb=short; exit 1; }
    fi

    echo -e "\n${GREEN}All checks passed${NC}"
}

main "$@"
