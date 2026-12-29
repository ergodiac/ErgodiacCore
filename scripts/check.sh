#!/bin/sh
# The one check command. CI runs this same script, so "passes here" means "passes there".
#
#   scripts/check.sh            everything
#   scripts/check.sh python     format, lint, types, imports and tests
#   scripts/check.sh rust       format, lint, tests and dependencies
#   scripts/check.sh repo       guards, commits, licences, advisories and secrets
#   scripts/check.sh wheels     build the wheels and test them in clean environments
#   scripts/check.sh supervisor run the engine and command tests with the Rust supervisor (Linux)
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
  ERGODIAC_SUPERVISOR=python HYPOTHESIS_PROFILE=ci step uv run --no-sync pytest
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

check_supervisor() (
  if [ "$(uname -s)" != Linux ]; then
    echo "The Rust supervisor check needs Linux." >&2
    exit 1
  fi
  # Keep the optional wheel out of the developer's usual environment.
  mkdir -p .tools
  work=$(mktemp -d "$PWD/.tools/supervisor.XXXXXX")
  trap 'rm -rf "$work"' EXIT
  export UV_PROJECT_ENVIRONMENT="$work/venv" ERGODIAC_SUPERVISOR=rust
  step uv sync --quiet --locked --all-packages
  step uv build --wheel --out-dir "$work" packages/native
  step uv pip install --no-deps --python "$UV_PROJECT_ENVIRONMENT/bin/python" \
    "$work"/ergodiac_native-*.whl
  implementation=$(uv run --no-sync python -c '
from ergodiac.engine.supervisor import PlainLauncher, make_supervisor
print(make_supervisor([], PlainLauncher()).report["implementation"])
')
  if [ "$implementation" != rust ]; then
    echo "Expected the Rust supervisor, got $implementation." >&2
    exit 1
  fi
  printf 'Supervisor implementation: %s\n' "$implementation"
  HYPOTHESIS_PROFILE=ci step uv run --no-sync pytest tests/engine tests/cli
)

if [ "$#" -eq 0 ]; then
  set -- python rust repo wheels
  case "$(uname -s)" in
    Linux) set -- "$@" supervisor ;;
    *) echo "The Rust supervisor check is only run on Linux." ;;
  esac
fi
for part in "$@"; do
  case "$part" in
    python | rust | repo | wheels | supervisor) "check_$part" ;;
    *)
      echo "unknown part: $part" >&2
      exit 2
      ;;
  esac
done
printf '\nAll checks passed: %s\n' "$*"
