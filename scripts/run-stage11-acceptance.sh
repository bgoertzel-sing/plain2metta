#!/usr/bin/env bash
# Stage 11 release gate.  Tool locations and pins come from the toolchain
# manifest (toolchain/manifest.json; see src/specatom_hs/toolchain.py for the
# overrides).  The gate fails closed: a missing or mismatched tool, a Lean
# warm-up failure, a failing or skipped test, or a hygiene finding exits
# non-zero with a message naming it.
set -euo pipefail

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_dir"

export PYTHONPATH=src
started=$(date +%s)
step() { printf '== gate: %s (t+%ss)\n' "$1" "$(( $(date +%s) - started ))"; }
die() { printf 'gate FAILED: %s\n' "$1" >&2; exit 1; }
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT

step "self-check"
bash scripts/check-release-gate.sh || die "release-gate self-check"

step "toolchain"
python3 -m specatom_hs.toolchain check || die "pinned toolchain unavailable (see 'toolchain: FAILED' above)"

# The kernel package takes mathlib and its dependency packages from the pinned,
# pre-built checkout, so a clean clone only builds its own two modules.
step "lean warm-up"
python3 -m specatom_hs.toolchain prepare-lean
lean_bin=$(python3 -m specatom_hs.toolchain path lean)
warmup_timeout=$(python3 -m specatom_hs.toolchain lean-warmup-timeout)
(
  cd lean/Plain2MeTTaSemanticKernel
  PATH="$lean_bin:/usr/bin:/bin" LEAN_NUM_THREADS=1 timeout "$warmup_timeout" "$lean_bin/lake" build
) || die "Lean warm-up did not finish within ${warmup_timeout}s (manifest lean_warmup_timeout_seconds or PLAIN2METTA_LEAN_WARMUP_TIMEOUT)"

# run_suite NAME ARGS...: run unittest, require success and no skipped tests.
run_suite() {
  local name=$1; shift
  local log="$logs/$name.log"
  python3 -m unittest "$@" 2>&1 | tee "$log" || die "$name tests failed"
  local ran
  ran=$(sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in .*/\1/p' "$log" | tail -n 1)
  [[ -n "$ran" ]] || die "$name: no unittest summary"
  if grep -Eq '^OK \(.*skipped=' "$log"; then
    die "$name: tests were skipped ($(grep -E '^OK \(' "$log" | tail -n 1)); the gate requires every test to run"
  fi
  printf 'gate: %s: %s tests passed, 0 skipped\n' "$name" "$ran"
}

step "focused real-route tests"
run_suite focused \
  tests.test_semantic_artifacts \
  tests.test_contract_calculus \
  tests.test_validation_plan \
  tests.test_hypothesis_backend \
  tests.test_tlc_backend \
  tests.test_smt_backend \
  tests.test_lean_backend \
  tests.test_verdict_composition \
  tests.test_semantic_api \
  tests.test_evaluation_web \
  tests.test_vertical_acceptance

step "provider-free suite"
run_suite provider-free discover -s tests -t . -p 'test_*.py'

step "hygiene"
python3 -m compileall -q src tests
git diff --check

if git grep -n -I --untracked -E \
  '(BEGIN (RSA|OPENSSH|EC|DSA) PRIVATE KEY|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,})' \
  -- . ':!*.pdf' ':!*.png' ':!*.jpg'; then
  die 'credential-like material found'
fi

large=$(find . -type f \
  -not -path './.git/*' \
  -not -path './lean/Plain2MeTTaSemanticKernel/.lake/*' \
  -size +5M -print)
if [[ -n "$large" ]]; then
  die "unexpected files larger than 5 MiB:
$large"
fi

unexpected=$(git ls-files --others --exclude-standard)
if [[ -n "$unexpected" ]]; then
  die "unexpected untracked files:
$unexpected"
fi

step "PASS"
