# autopsy-01: psf/requests#7657

- **Task-giver:** Arya
- **Upstream issue:** https://github.com/psf/requests/issues/7657
- **Repo:** https://github.com/psf/requests.git at `main` (commit `76dfda3` as of 2026-12-26)
- **Input:** `input/requests/` is a git clone of psf/requests at `76dfda3`
  (not committed; fetch it with the command below).

```bash
mkdir -p tasks/autopsy-01/input
git clone https://github.com/psf/requests.git tasks/autopsy-01/input/requests
git -C tasks/autopsy-01/input/requests checkout 76dfda3
```

- **Prompt:** `prompt.md` (frozen before any model runs)
- **Expected outcome:** a test demonstrating the port-0 bug, a minimal fix, and
  the full existing suite passing.
- **Verify:** `tasks/autopsy-01/verify.sh runs/autopsy-01/<timestamp>/run_A/workdir`
