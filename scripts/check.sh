#!/bin/sh
# The one check command. CI runs this same script, so "passes here" means "passes there".
#
#   scripts/check.sh            everything
#   scripts/check.sh python     format, lint, types, imports and tests
#   scripts/check.sh rust       format, lint, tests and dependencies
#   scripts/check.sh repo       guards, commits, licences, advisories and secrets
#   scripts/check.sh wheels     build the wheels and test them in clean environments
#
# Several parts can be named at once. On Windows, run it in Git Bash.
# The Rust and repo parts need the tools from scripts/install_tools.sh.
set -eu
cd "$(dirname "$0")/.."
PATH="$PWD/.tools/bin:$PATH"
export PATH

step() {
  printf '\n== %s\n' "$*"
  "$@"
}

need() {
  command -v "$1" >/dev/null || {
    echo "$1 is not installed. Run scripts/install_tools.sh first." >&2
    exit 1
  }
}

check_python() {
  step uv lock --check
  step uv sync --quiet --locked --all-packages
  step uv run --no-sync ruff format --check .
  step uv run --no-sync ruff check .
  step uv run --no-sync scripts/check_types.py
  step uv run --no-sync lint-imports
  HYPOTHESIS_PROFILE=ci step uv run --no-sync pytest
}

check_rust() {
  need cargo-deny
  step cargo fmt --all --check
  step cargo clippy --workspace --all-targets --locked -- -D warnings
  step cargo test --workspace --locked --quiet
  step cargo-deny --all-features --locked check
}

check_repo() {
  need gitleaks
  step uv sync --quiet --locked --all-packages
  step uv run --no-sync scripts/lint_escape_hatches.py
  step uv run --no-sync scripts/check_test_count.py
  step uv run --no-sync scripts/check_commits.py message
  step uv run --no-sync scripts/check_licences.py
  requirements=$(mktemp)
  trap 'rm -f "$requirements"' EXIT
  uv export --quiet --frozen --all-packages --no-emit-workspace --output-file "$requirements" >/dev/null
  step uv run --no-sync pip-audit --strict --disable-pip --requirement "$requirements"
  step gitleaks git --no-banner --redact .
}

check_wheels() {
  case "$(uname -s)" in
    Linux) step uv run --no-project --python 3.12 scripts/check_wheels.py ;;
    # The Rust package is built for Linux only.
    *) step uv run --no-project --python 3.12 scripts/check_wheels.py --no-native ;;
  esac
}

[ $# -gt 0 ] || set -- python rust repo wheels
for part in "$@"; do
  case "$part" in
    python | rust | repo | wheels) "check_$part" ;;
    *)
      echo "unknown part: $part" >&2
      exit 2
      ;;
  esac
done
printf '\nAll checks passed: %s\n' "$*"
