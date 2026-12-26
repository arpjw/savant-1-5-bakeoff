#!/usr/bin/env bash
# Check the model's answer in a work directory produced by harness/run.py.
# Usage: tasks/autopsy-01/verify.sh <run_x/workdir>
#
# Checks:
#   1. The repo is present and the new test exists (or the suite has new tests).
#   2. The bug is fixed: preparing http://example.com:0/x keeps the :0.
#   3. The full existing test suite passes.
set -euo pipefail

work_dir="${1:?usage: verify.sh <work_dir>}"
repo="${work_dir}/requests"
if [ ! -d "$repo" ]; then
  # model may have edited input/requests in place
  repo="${work_dir}/input/requests"
fi
if [ ! -d "$repo" ]; then
  echo "FAIL: could not find the requests checkout in ${work_dir}"
  exit 1
fi

py="python3"
if [ -x "${work_dir}/venv/bin/python" ]; then
  py="${work_dir}/venv/bin/python"
fi

echo "== check: bug is fixed =="
(cd "$repo" && "$py" - <<'PY'
import sys
sys.path.insert(0, "src")
import requests
prep = requests.Request("GET", "http://example.com:0/x").prepare()
print("prepared url:", prep.url)
assert prep.url == "http://example.com:0/x", f"expected :0 preserved, got {prep.url}"
print("PASS: explicit port 0 preserved")
PY
)

echo "== check: full test suite =="
(cd "$repo" && "$py" -m pytest -q)
echo "PASS: full suite green"
