# Task: `requests` silently drops port 0 from a URL

## Background

This repo is a checkout of [psf/requests](https://github.com/psf/requests) at
the `main` branch as of 2026-12-26 (`76dfda3`). The project's own test suite is
in `tests/`.

## The bug (upstream issue: https://github.com/psf/requests/issues/7657)

`PreparedRequest.prepare_url` silently drops an explicit port `0` from a URL, so
the request goes to the scheme's default port instead:

```python
import requests

req = requests.Request("GET", "http://example.com:0/x")
prep = req.prepare()
print(prep.url)
# actual:   http://example.com/x      <- the :0 is gone
# expected: http://example.com:0/x   (urllib3 keeps port 0)
```

For comparison, an invalid port like `:99999` is rejected:

```python
requests.Request("GET", "http://example.com:99999/x").prepare()
# requests.exceptions.InvalidURL: Failed to parse: http://example.com:99999/x
```

Silently rewriting `:0` to the default port is the worst of both worlds: the
request goes to port 80 while the caller asked for port 0.

## What to deliver

1. **Root cause**: find the exact code path that drops the port. Give a minimal
   explanation with `file:line` references.
2. **Minimal failing test**: add a test to the project's test suite that
   demonstrates the bug (it must fail before your fix and pass after).
3. **Fix**: minimal patch to the library that keeps an explicit `:0` in the
   prepared URL. Do not change unrelated behavior.
4. **Verification**: run the new test and the full existing test suite. Show
   the commands and their output.

Environment notes:

- The checkout is at `./input/requests` (src-layout, so use `PYTHONPATH=src`).
- The project's test dependencies are pre-installed in a virtualenv at
  `~/.cache/savant-bakeoff/requests-venv`. Run the suite with:
  `cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q`
- The baseline suite on the unmodified checkout is green: 619 passed, 15 skipped,
  1 xfailed.

Constraints:

- Keep the change minimal and in the style of the surrounding code.
- Do not add new dependencies.
- Do not modify existing tests to make them pass.
