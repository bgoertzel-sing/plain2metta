#!/usr/bin/env bash
# Self-check of the release gate's portability properties.  Each check fails
# with a message naming what is wrong:
#   1. the repository's tests package wins over an installed "tests" package;
#   2. the toolchain check fails closed, naming the tool, when one is missing;
#   3. no absolute host path appears outside the toolchain manifest.
set -euo pipefail

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_dir"
export PYTHONPATH=src

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
failures=0
fail() { printf 'release-gate self-check FAILED: %s\n' "$1" >&2; failures=$((failures + 1)); }

# 1. A regular "tests" package later on sys.path must not shadow ours.
mkdir -p "$scratch/shadow/tests"
printf '"""shadowing tests package"""\n' > "$scratch/shadow/tests/__init__.py"
if ! PYTHONPATH="src:$scratch/shadow" python3 - <<'PY'
import pathlib, sys
import tests
found = [pathlib.Path(p).resolve() for p in tests.__path__]
expected = pathlib.Path("tests").resolve()
if found != [expected]:
    sys.exit(f"import tests resolved to {[str(p) for p in found]}, expected {expected}")
PY
then
  fail "the repository's tests/ is shadowed by another 'tests' package on sys.path"
fi

# 2. A missing pinned tool fails the toolchain check and is named.
if output=$(PLAIN2METTA_TOOL_Z3="$scratch/absent/z3" python3 -m specatom_hs.toolchain check 2>&1); then
  fail "toolchain check passed with z3 pointing at a missing file"
elif ! grep -q 'FAILED: tool ' <<<"$output"; then
  fail "toolchain check failed without naming a tool: $output"
fi

# 3. Host paths live only in the toolchain manifest.
if hits=$(git grep -n -I --untracked -E '/(home|Users|root|opt)/' -- . ':!toolchain/manifest.json'); then
  fail "absolute host paths outside toolchain/manifest.json:
$hits"
fi

if [[ "$failures" -ne 0 ]]; then
  exit 1
fi
echo 'release-gate self-check: ok (tests package isolated, missing tool named, no host paths)'
