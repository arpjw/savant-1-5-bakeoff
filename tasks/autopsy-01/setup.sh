#!/usr/bin/env bash
# One-time task setup: fetch the psf/requests checkout and install the test
# dependencies into a fixed venv that both models see identically.
#
# Usage: tasks/autopsy-01/setup.sh
#
# Both models can run the suite with:
#   PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
input_dir="$here/input/requests"
venv_dir="${HOME}/.cache/savant-bakeoff/requests-venv"

if [ ! -d "$input_dir/.git" ]; then
  mkdir -p "$here/input"
  git clone --quiet https://github.com/psf/requests.git "$input_dir"
fi
git -C "$input_dir" checkout --quiet 76dfda3

# Remove caches that could leak absolute paths from a previous local run.
rm -rf "$input_dir/.pytest_cache" \
       "$input_dir/src/requests/__pycache__" \
       "$input_dir/tests/__pycache__" \
       "$input_dir/tests/testserver/__pycache__"

if [ ! -x "$venv_dir/bin/python" ]; then
  python3 -m venv "$venv_dir"
  "$venv_dir/bin/pip" install --quiet \
    "pytest==9.2.0" "pytest-httpbin==2.1.0" "httpbin~=0.10.0" \
    "pytest-mock" "pytest-xdist" "pytest-cov" "trustme" \
    "urllib3<3" "certifi" "charset_normalizer" "idna" "PySocks"
fi

echo "requests checkout: $input_dir ($(git -C "$input_dir" log --oneline -1))"
echo "test venv:         $venv_dir"
