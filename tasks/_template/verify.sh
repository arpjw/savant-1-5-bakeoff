#!/usr/bin/env bash
# Optional verification script. Exit 0 if the answer is correct.
# Receives the model's working directory as $1.
set -euo pipefail

work_dir="${1:?usage: verify.sh <work_dir>}"
echo "verify: nothing to check yet in ${work_dir}"
exit 1
