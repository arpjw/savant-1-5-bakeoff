# autopsy-01: psf/requests#7657

- **Task-giver:** Arya
- **Upstream issue:** https://github.com/psf/requests/issues/7657
- **Repo:** https://github.com/psf/requests.git at `main` (commit `76dfda3` as of 2026-12-26)
- **Prompt:** `prompt.md` (frozen before any model runs)
- **Setup:**
  ```bash
  tasks/autopsy-01/setup.sh
  ```
  Clones the checkout into `tasks/autopsy-01/input/requests` at `76dfda3` and
  creates a test venv at `~/.cache/savant-bakeoff/requests-venv` with the
  requests dev dependencies (pytest, pytest-httpbin, httpbin, trustme, etc.).
  Baseline: 619 passed, 15 skipped, 1 xfailed.
- **Expected outcome:** a test demonstrating the port-0 bug, a minimal fix, and
  the full existing suite passing.
- **Verify:** `tasks/autopsy-01/verify.sh runs/autopsy-01/<timestamp>/run_A/workdir`
