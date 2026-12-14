#!/usr/bin/env bash
# Canary for a running Plain2MeTTa evaluation service.
#   scripts/canary.sh BASE_URL        e.g. scripts/canary.sh http://127.0.0.1:18081
# Fetches /api/health and /api/examples, evaluates each example, and asserts the
# responses with python3 -m specatom_hs.canary: semantic validation passed, both
# runtimes exited 0, and every requirement verdict has the expected status and
# grade vector (not merely that the keys exist).  Read-only: it only issues GET
# and POST /api/evaluate requests to BASE_URL.
set -euo pipefail
base=${1:?usage: scripts/canary.sh BASE_URL}
repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

curl --fail --silent --show-error "$base/api/health" -o "$work/health.json"
python3 - "$work/health.json" <<'PY'
import json, sys
health = json.load(open(sys.argv[1]))
assert health.get("status") == "ready" and health.get("service") == "plain2metta-v2-evaluation", health
PY
curl --fail --silent --show-error "$base/api/examples" -o "$work/examples.json"

args=()
for name in $(python3 -c 'import json,sys; print(" ".join(sorted(json.load(open(sys.argv[1])))))' "$work/examples.json"); do
  python3 -c 'import json,sys; print(json.dumps({"text": json.load(open(sys.argv[1]))[sys.argv[2]]}))' \
    "$work/examples.json" "$name" >"$work/request-$name.json"
  curl --fail --silent --show-error --max-time 240 -H 'content-type: application/json' \
    --data-binary @"$work/request-$name.json" "$base/api/evaluate" >"$work/response-$name.json"
  args+=("$name=$work/response-$name.json")
done

PYTHONPATH="$repo_dir/src" python3 -m specatom_hs.canary "${args[@]}"
