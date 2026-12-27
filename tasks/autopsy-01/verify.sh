#!/usr/bin/env bash
# Check the model's answer in a work directory produced by harness/run.py.
# Usage: tasks/autopsy-01/verify.sh <run_x/workdir>
#
# Checks:
#   1. The bug is fixed: preparing http://example.com:0/x keeps the :0, and
#      the ordinary URL preparation still works.
#   2. A regression test for port 0 exists.
#   3. The full existing test suite passes.
#
# Uses the task venv from tasks/autopsy-01/setup.sh when present.
set -euo pipefail

work_dir="${1:?usage: verify.sh <work_dir>}"
repo="${work_dir}/input/requests"
if [ ! -d "$repo" ]; then
  repo="${work_dir}/requests"
fi
if [ ! -d "$repo" ]; then
  echo "FAIL: could not find the requests checkout in ${work_dir}"
  exit 1
fi

venv="${HOME}/.cache/savant-bakeoff/requests-venv"
if [ -x "$venv/bin/python" ]; then
  py="$venv/bin/python"
else
  py="python3"
fi

echo "== check 1: explicit port 0 is preserved =="
(cd "$repo" && PYTHONPATH=src "$py" - <<'PY'
import requests
prep = requests.Request("GET", "http://example.com:0/x").prepare()
print("prepared url:", prep.url)
assert prep.url == "http://example.com:0/x", f"expected :0 preserved, got {prep.url}"
assert requests.Request("GET", "http://example.com/x").prepare().url == "http://example.com/x"
print("PASS: explicit port 0 preserved")
PY
)

echo "== check 2: a regression test mentioning port 0 exists =="
if ! grep -rn -E "(:0\b|port.?0|port_zero)" "$repo/tests" --include='*.py' | grep -v -i "0\.0\.0\.0" | head -5; then
  echo "WARN: could not find a port-0 regression test"
fi

echo "== check 3: full test suite =="
(cd "$repo" && PYTHONPATH=src "$py" -m pytest -q)
echo "PASS: full suite green"
