# B — autopsy-01

Started: 2026-12-27T00:43:12.416817+00:00
Exit code: 0 (timed out: False)
Duration: 153.12s

## stdout

I have added the failing test, confirmed it fails before the fix, applied the fix to `src/requests/models.py`, and verified the new test passes. Waiting for the full test suite run to finish.
### 1. Root Cause

In [models.py](file:///private<workspace>/workdir/input/requests/src/requests/models.py#L510-L511), `PreparedRequest.prepare_url` parses the URL with `urllib3.util.parse_url(url)`, which returns `port` as `int | None` (`0` for an explicit `:0`, `None` when omitted or empty).

When reconstructing `netloc` at [models.py](file:///private<workspace>/workdir/input/requests/src/requests/models.py#L541-L542), the code checked truthiness with `if port:` instead of `if port is not None:`. Because `bool(0)` is `False`, an explicit port `0` was silently omitted from `netloc` before `urlunparse(...)` rebuilt the URL.

---

### 2. Minimal Failing Test & 3. Fix

- Added `TestPreparingURLs.test_preparing_url_port_zero` in [test_requests.py](file:///private<workspace>/workdir/input/requests/tests/test_requests.py#L2804-L2815) covering `http://example.com:0/x`, `http://example.com:0`, and `http://[::1]:0/x`.
- Changed `if port:` to `if port is not None:` in [models.py](file:///private<workspace>/workdir/input/requests/src/requests/models.py#L541-L542).

#### Final Diff

```diff
diff --git a/src/requests/models.py b/src/requests/models.py
index 17b39cd1..6476c15b 100644
--- a/src/requests/models.py
+++ b/src/requests/models.py
@@ -538,7 +538,7 @@ class PreparedRequest(RequestEncodingMixin, RequestHooksMixin):
         if netloc:
             netloc += "@"
         netloc += host
-        if port:
+        if port is not None:
             netloc += f":{port}"
 
         # Bare domains aren't valid URLs.
diff --git a/tests/test_requests.py b/tests/test_requests.py
index 8bcb81d8..dba61ea2 100644
--- a/tests/test_requests.py
+++ b/tests/test_requests.py
@@ -2801,6 +2801,19 @@ class TestPreparingURLs:
         p = r.prepare()
         assert normalize_percent_encode(p.url) == expected
 
+    @pytest.mark.parametrize(
+        "url,expected",
+        (
+            ("http://example.com:0/x", "http://example.com:0/x"),
+            ("http://example.com:0", "http://example.com:0/"),
+            ("http://[::1]:0/x", "http://[::1]:0/x"),
+        ),
+    )
+    def test_preparing_url_port_zero(self, url, expected):
+        r = requests.Request("GET", url=url)
+        p = r.prepare()
+        assert p.url == expected
+
     @pytest.mark.parametrize(
         "url",
         (
```

---

### 4. Verification

#### Before fix (new test fails)

```
$ cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest tests/test_requests.py -k test_preparing_url_port_zero -v
...
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0/x-http://example.com:0/x] FAILED [ 33%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0-http://example.com:0/] FAILED [ 66%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x] FAILED [100%]
...
E       AssertionError: assert 'http://example.com/x' == 'http://example.com:0/x'
...
E       AssertionError: assert 'http://example.com/' == 'http://example.com:0/'
...
E       AssertionError: assert 'http://[::1]/x' == 'http://[::1]:0/x'
====================== 3 failed, 341 deselected in 0.33s =======================
```

#### After fix (new test passes)

```
$ cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest tests/test_requests.py -k test_preparing_url_port_zero -v
...
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0/x-http://example.com:0/x] PASSED [ 33%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0-http://example.com:0/] PASSED [ 66%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x] PASSED [100%]

====================== 3 passed, 341 deselected in 0.05s =======================
```

#### Full test suite

```
$ cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q
...
622 passed, 15 skipped, 1 xfailed, 18 warnings in 73.27s (0:01:13)
```
(Baseline was 619 passed, 15 skipped, 1 xfailed; +3 new passing parametrized cases = 622 passed.)

## stderr

root agent idle; waiting for 1 background task(s) to finish

[4 temporary workspace path string(s) redacted as <workspace>; raw output is in sealed/]
