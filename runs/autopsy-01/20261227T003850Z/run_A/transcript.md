# A — autopsy-01

Started: 2026-12-27T00:38:51.264085+00:00
Exit code: 0 (timed out: False)
Duration: 260.716s

## stdout

I found the exact code path. Let me confirm the baseline and then add a failing test first.
Now the failing test (before the fix), added to `TestPreparingURLs`:
The full suite passes. Now let me verify that the port actually reaches the transport layer (not just the string) so the fix is complete end-to-end.
Done.

## 1. Root cause

`PreparedRequest.prepare_url` in `input/requests/src/requests/models.py` unpacks the URL with urllib3's `parse_url` at line 511:

```python
scheme, auth, host, port, path, query, fragment = parse_url(url)
```

`parse_url("http://example.com:0/x").port` is the integer `0` (urllib3 preserves it: `ParsedUrl(scheme='http', ..., port=0)`), while an omitted port is `None`. The netloc is rebuilt afterwards, and the port was appended only when truthy:

- `input/requests/src/requests/models.py:541-542` (before the fix):

```python
        netloc += host
        if port:
            netloc += f":{port}"
```

`0` is falsy, so `:0` is silently dropped and the URL becomes `http://example.com/x` (default port 80). Note `if port:` was otherwise equivalent to `is not None` for urllib3's parser, since `parse_url` returns either an `int` in `0..65535` or `None` (e.g. `:99999` raises `LocationParseError` → `InvalidURL` at `models.py:512-513`, and an empty `:` yields `port=None`), so the only value affected is `0`.

No other layer drops it: `_urllib3_request_context` (`input/requests/src/requests/adapters.py:95`) does `port = parsed_request_url.port` and passes `0` through, and `urllib3.PoolManager.connection_from_host` only substitutes the scheme default when `port is None`, so once `prepare_url` keeps `:0` the connection pool gets `port=0` (verified: `HTTPConnectionPool(host='example.com', port=0)`; without the port it's `port=80`).

## 2. Minimal failing test

Added `TestPreparingURLs.test_preparing_url_port_zero` in `input/requests/tests/test_requests.py` (covers plain host, https, no path, userinfo, and IPv6 literal). Before the fix:

```
$ cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0/x-http://example.com:0/x]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[https://example.com:0/x-https://example.com:0/x]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0-http://example.com:0/]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://user:pass@example.com:0/x-http://user:pass@example.com:0/x]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x]
5 failed in 0.35s
```

(e.g. `assert 'http://example.com/x' == 'http://example.com:0/x'`)

## 3. Fix

One-line change in `input/requests/src/requests/models.py`:

```diff
@@ -538,7 +538,7 @@ class PreparedRequest(RequestEncodingMixin, RequestHooksMixin):
         if netloc:
             netloc += "@"
         netloc += host
-        if port:
+        if port is not None:
             netloc += f":{port}"
```

## 4. Verification

New test after the fix:

```
$ cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -v tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0/x-http://example.com:0/x] PASSED [ 20%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[https://example.com:0/x-https://example.com:0/x] PASSED [ 40%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0-http://example.com:0/] PASSED [ 60%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://user:pass@example.com:0/x-http://user:pass@example.com:0/x] PASSED [ 80%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x] PASSED [100%]
============================== 5 passed in 0.03s ===============================
```

Full existing suite (baseline was 619 passed, 15 skipped, 1 xfailed; +5 new passing cases = 624):

```
$ cd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q
624 passed, 15 skipped, 1 xfailed, 18 warnings in 73.18s (0:01:13)
```

Manual before/after check:

```
$ PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "import requests; print(requests.Request('GET', 'http://example.com:0/x').prepare().url)"
before: http://example.com/x
after:  http://example.com:0/x
```
And other cases unchanged: `http://example.com/x -> http://example.com/x`, `http://example.com:/x -> http://example.com/x`, `http://example.com:99999/x -> InvalidURL Failed to parse: http://example.com:99999/x`.

Final diff:

```diff
diff --git a/src/requests/models.py b/src/requests/models.py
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
--- a/tests/test_requests.py
+++ b/tests/test_requests.py
@@ -2801,6 +2801,22 @@ class TestPreparingURLs:
         p = r.prepare()
         assert normalize_percent_encode(p.url) == expected
 
+    @pytest.mark.parametrize(
+        "url,expected",
+        (
+            ("http://example.com:0/x", "http://example.com:0/x"),
+            ("https://example.com:0/x", "https://example.com:0/x"),
+            ("http://example.com:0", "http://example.com:0/"),
+            ("http://user:pass@example.com:0/x", "http://user:pass@example.com:0/x"),
+            ("http://[::1]:0/x", "http://[::1]:0/x"),
+        ),
+    )
+    def test_preparing_url_port_zero(self, url, expected):
+        # An explicit port 0 must not be dropped (see issue #7657)
+        r = requests.Request("GET", url=url)
+        p = r.prepare()
+        assert p.url == expected
+
     @pytest.mark.parametrize(
         "url",
         (
```

## stderr

[0m
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 380,500p src/requests/models.py
containing the exact bytes that will be sent to the server.

    Instances are generated from a :class:`Request <Request>` object, and
    should not be instantiated manually; doing so may produce undesirable
    effects.

    Usage::

      >>> import requests
      >>> req = requests.Request('GET', 'https://httpbin.org/get')
      >>> r = req.prepare()
      >>> r
      <PreparedRequest [GET]>

      >>> s = requests.Session()
      >>> s.send(r)
      <Response [200]>
    """

    method: str | None
    url: str | None
    headers: CaseInsensitiveDict[str | bytes]
    _cookies: RequestsCookieJar | CookieJar | None
    body: _t.BodyType
    hooks: dict[str, list[_t.HookType]]
    _body_position: int | object | None

    def __init__(self) -> None:
        #: HTTP verb to send to the server.
        self.method = None
        #: HTTP URL to send the request to.
        self.url = None
        #: dictionary of HTTP headers.
        self.headers = None  # type: ignore[assignment]
        # The `CookieJar` used to create the Cookie header will be stored here
        # after prepare_cookies is called
        self._cookies = None
        #: request body to send to the server.
        self.body = None
        #: dictionary of callback hooks, for internal usage.
        self.hooks = default_hooks()
        #: integer denoting starting position of a readable file-like body.
        self._body_position = None

    def prepare(
        self,
        method: str | None = None,
        url: _t.UriType | None = None,
        headers: Mapping[str, str | bytes] | None = None,
        files: _t.FilesType = None,
        data: _t.DataType = None,
        params: _t.ParamsType = None,
        auth: _t.AuthType = None,
        cookies: RequestsCookieJar | CookieJar | dict[str, str] | None = None,
        hooks: _t.HooksInputType | None = None,
        json: _t.JsonType = None,
    ) -> None:
        """Prepares the entire request with the given parameters."""

        url = cast("_t.UriType", url)
        self.prepare_method(method)
        self.prepare_url(url, params)
        self.prepare_headers(headers)
        self.prepare_cookies(cookies)
        self.prepare_body(data, files, json)
        self.prepare_auth(auth, url)

        # Note that prepare_auth must be last to enable authentication schemes
        # such as OAuth to work on a fully prepared request.

        # This MUST go after prepare_auth. Authenticators could add a hook
        self.prepare_hooks(hooks)

    def __repr__(self) -> str:
        return f"<PreparedRequest [{self.method}]>"

    def copy(self) -> PreparedRequest:
        p = PreparedRequest()
        p.method = self.method
        p.url = self.url
        p.headers = self.headers.copy() if self.headers is not None else None  # type: ignore[assignment]
        p._cookies = _copy_cookie_jar(self._cookies)
        p.body = self.body
        p.hooks = self.hooks
        p._body_position = self._body_position
        return p

    def prepare_method(self, method: str | None) -> None:
        """Prepares the given HTTP method."""
        self.method = method
        if self.method is not None:
            self.method = to_native_string(self.method.upper())

    @staticmethod
    def _get_idna_encoded_host(host: str) -> str:
        import idna

        try:
            host = idna.encode(host, uts46=True).decode("utf-8")
        except idna.IDNAError:
            raise UnicodeError
        return host

    def prepare_url(
        self,
        url: _t.UriType,
        params: _t.ParamsType,
    ) -> None:
        """Prepares the given HTTP URL."""
        #: Accept objects that have string representations.
        #: We're unable to blindly call unicode/str functions
        #: as this will include the bytestring indicator (b'')
        #: on python 3.x.
        #: https://github.com/psf/requests/pull/2238
        if isinstance(url, bytes):
            url = url.decode("utf8")
        else:
            url = str(url)

        # Remove leading whitespaces from url
        url = url.lstrip()
[0m$ [0mcd input/requests && git status --short && grep -n "port" src/requests/models.py | head -60
8:from __future__ import annotations
10:import datetime
12:# Import encoding now, to avoid implicit import later.
13:# Implicit import within threads may cause LookupError when standard library is in a ZIP,
15:import encodings.idna  # noqa: F401
16:from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
17:from io import UnsupportedOperation
18:from typing import (
27:from urllib3.exceptions import (
34:from urllib3.fields import RequestField
35:from urllib3.filepost import encode_multipart_formdata
36:from urllib3.util import parse_url
38:from . import _types as _t
39:from ._internal_utils import to_native_string, unicode_is_ascii
40:from .auth import HTTPBasicAuth
41:from .compat import (
51:from .compat import json as complexjson
52:from .cookies import (
57:from .exceptions import (
67:from .exceptions import JSONDecodeError as RequestsJSONDecodeError
68:from .exceptions import SSLError as RequestsSSLError
69:from .hooks import default_hooks
70:from .status_codes import codes
71:from .structures import CaseInsensitiveDict
72:from .utils import (
86:    from http.cookiejar import CookieJar
88:    from typing_extensions import Self
90:    from .adapters import HTTPAdapter
91:    from .cookies import RequestsCookieJar
143:        data: _t.SupportsRead[str | bytes],
144:    ) -> _t.SupportsRead[str | bytes]: ...
153:    ) -> str | bytes | _t.SupportsRead[str | bytes]:
222:            # support for explicit filename
263:            raise ValueError(f'Unsupported event specified, with event name "{event}"')
306:      >>> import requests
388:      >>> import requests
475:        import idna
509:        # Support for unicode domain names and paths.
511:            scheme, auth, host, port, path, query, fragment = parse_url(url)
541:        if port:
542:            netloc += f":{port}"
606:            except (TypeError, AttributeError, UnsupportedOperation):
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 500,580p src/requests/models.py
url = url.lstrip()

        # Don't do any URL preparation for non-HTTP schemes like `mailto`,
        # `data` etc to work around exceptions from `url_parse`, which
        # handles RFC 3986 only.
        if ":" in url and not url.lower().startswith("http"):
            self.url = url
            return

        # Support for unicode domain names and paths.
        try:
            scheme, auth, host, port, path, query, fragment = parse_url(url)
        except LocationParseError as e:
            raise InvalidURL(*e.args)

        if not scheme:
            raise MissingSchema(
                f"Invalid URL {url!r}: No scheme supplied. "
                f"Perhaps you meant https://{url}?"
            )

        if not host:
            raise InvalidURL(f"Invalid URL {url!r}: No host supplied")

        # In general, we want to try IDNA encoding the hostname if the string contains
        # non-ASCII characters. This allows users to automatically get the correct IDNA
        # behaviour. For strings containing only ASCII characters, we need to also verify
        # it doesn't start with a wildcard (*), before allowing the unencoded hostname.
        if not unicode_is_ascii(host):
            try:
                host = self._get_idna_encoded_host(host)
            except UnicodeError:
                raise InvalidURL("URL has an invalid label.")
        elif host.startswith(("*", ".")):
            raise InvalidURL("URL has an invalid label.")

        # Carefully reconstruct the network location
        netloc = auth or ""
        if netloc:
            netloc += "@"
        netloc += host
        if port:
            netloc += f":{port}"

        # Bare domains aren't valid URLs.
        if not path:
            path = "/"

        if isinstance(params, (str, bytes)):
            params = to_native_string(params)

        if params is not None:
            enc_params = self._encode_params(params)
        else:
            enc_params = ""

        if enc_params:
            if query:
                query = f"{query}&{enc_params}"
            else:
                query = enc_params

        url = requote_uri(urlunparse((scheme, netloc, path, "", query, fragment)))
        self.url = url

    def prepare_headers(self, headers: Mapping[str, str | bytes] | None) -> None:
        """Prepares the given HTTP headers."""

        self.headers = CaseInsensitiveDict()
        if headers:
            for header in headers.items():
                # Raise exception on invalid header value.
                check_header_validity(header)
                name, value = header
                self.headers[to_native_string(name)] = value

    def prepare_body(
        self, data: _t.DataType, files: _t.FilesType, json: _t.JsonType = None
    ) -> None:
        """Prepares the given HTTP body data."""
[0m$ [0mcd input/requests && ls tests && grep -rn "prepare_url\|:0\|port" tests/test_requests.py | head -40
__init__.py
certs
compat.py
conftest.py
test_adapters.py
test_help.py
test_hooks.py
test_lowlevel.py
test_packages.py
test_requests.py
test_structures.py
test_testserver.py
test_utils.py
testserver
utils.py
tests/test_requests.py:3:import collections
tests/test_requests.py:4:import contextlib
tests/test_requests.py:5:import io
tests/test_requests.py:6:import json
tests/test_requests.py:7:import os
tests/test_requests.py:8:import pickle
tests/test_requests.py:9:import re
tests/test_requests.py:10:import tempfile
tests/test_requests.py:11:import threading
tests/test_requests.py:12:import warnings
tests/test_requests.py:13:from unittest import mock
tests/test_requests.py:15:import pytest
tests/test_requests.py:16:import urllib3
tests/test_requests.py:17:from urllib3.util import Timeout as Urllib3Timeout
tests/test_requests.py:19:import requests
tests/test_requests.py:20:from requests.adapters import HTTPAdapter
tests/test_requests.py:21:from requests.auth import HTTPDigestAuth, _basic_auth_str
tests/test_requests.py:22:from requests.compat import (
tests/test_requests.py:32:from requests.cookies import cookiejar_from_dict, morsel_to_cookie
tests/test_requests.py:33:from requests.exceptions import (
tests/test_requests.py:51:from requests.exceptions import SSLError as RequestsSSLError
tests/test_requests.py:52:from requests.hooks import default_hooks
tests/test_requests.py:53:from requests.models import PreparedRequest, urlencode
tests/test_requests.py:54:from requests.sessions import SessionRedirectMixin
tests/test_requests.py:55:from requests.structures import CaseInsensitiveDict
tests/test_requests.py:57:from . import SNIMissingWarning
tests/test_requests.py:58:from .compat import StringIO
tests/test_requests.py:59:from .testserver.server import TLSServer, consume_socket_content
tests/test_requests.py:60:from .utils import override_environ
tests/test_requests.py:63:# listening on that port)
tests/test_requests.py:70:    from ssl import SSLContext
tests/test_requests.py:74:except ImportError:
tests/test_requests.py:97:        from requests.packages.urllib3.poolmanager import PoolManager  # noqa:F401
tests/test_requests.py:402:            params={"Set-Cookie": "foo=deleted; expires=Thu, 01-Jan-1970 00:00:01 GMT"},
tests/test_requests.py:587:            # Connecting to an invalid port should raise a ConnectionError
tests/test_requests.py:1036:        host, port, ca_bundle = nosan_server
tests/test_requests.py:1048:            requests.get(f"https://localhost:{port}/", verify=ca_bundle)
tests/test_requests.py:1647:    def test_transport_adapter_ordering(self):
tests/test_requests.py:1863:        the base bytes/str classes, this is not supported.
tests/test_requests.py:1961:        # Non-standard ports should trigger stripping
> build · [model]/[model]
[0m$ [0mcd input/requests && grep -n "def test.*url\|prepare_url" tests/test_requests.py | head -40 && sed -n 1930,2000p tests/test_requests.py
111:    def test_invalid_url(self, exception, url):
163:    def test_params_are_added_before_fragment(self, url, expected):
190:    def test_whitespaces_are_removed_from_url(self):
593:    def test_errors(self, url, exception):
604:    def test_proxy_error_on_bad_url(self, httpbin, httpbin_secure):
956:    def test_unicode_get(self, httpbin, url, params):
1068:    def test_urlencoded_get_query_multivalued_param(self, httpbin):
1256:    def test_prepare_request_with_bytestring_url(self):
1770:    def test_long_authinfo_in_url(self):
2679:def test_proxy_env_vars_override_default(var, url, proxy):
2740:def test_urllib3_retries(httpbin):
2750:def test_urllib3_pool_connection_closed(httpbin):
2792:    def test_preparing_url(self, url, expected):
2814:    def test_preparing_bad_url(self, url):
2820:    def test_redirecting_to_bad_url(self, httpbin, url, exception):
2849:    def test_url_mutation(self, input, expected):
        assert r.history[0].request.headers["Authorization"]
        assert "Authorization" not in r.request.headers

    def test_auth_is_retained_for_redirect_on_host(self, httpbin):
        r = requests.get(httpbin("redirect/1"), auth=("user", "pass"))
        h1 = r.history[0].request.headers["Authorization"]
        h2 = r.request.headers["Authorization"]

        assert h1 == h2

    def test_should_strip_auth_host_change(self):
        s = requests.Session()
        assert s.should_strip_auth(
            "http://example.com/foo", "http://another.example.com/"
        )

    def test_should_strip_auth_http_downgrade(self):
        s = requests.Session()
        assert s.should_strip_auth("https://example.com/foo", "http://example.com/bar")

    def test_should_strip_auth_https_upgrade(self):
        s = requests.Session()
        assert not s.should_strip_auth(
            "http://example.com/foo", "https://example.com/bar"
        )
        assert not s.should_strip_auth(
            "http://example.com:80/foo", "https://example.com/bar"
        )
        assert not s.should_strip_auth(
            "http://example.com/foo", "https://example.com:443/bar"
        )
        # Non-standard ports should trigger stripping
        assert s.should_strip_auth(
            "http://example.com:8080/foo", "https://example.com/bar"
        )
        assert s.should_strip_auth(
            "http://example.com/foo", "https://example.com:8443/bar"
        )

    def test_should_strip_auth_port_change(self):
        s = requests.Session()
        assert s.should_strip_auth(
            "http://example.com:1234/foo", "https://example.com:4321/bar"
        )

    @pytest.mark.parametrize(
        "old_uri, new_uri",
        (
            ("https://example.com:443/foo", "https://example.com/bar"),
            ("http://example.com:80/foo", "http://example.com/bar"),
            ("https://example.com/foo", "https://example.com:443/bar"),
            ("http://example.com/foo", "http://example.com:80/bar"),
        ),
    )
    def test_should_strip_auth_default_port(self, old_uri, new_uri):
        s = requests.Session()
        assert not s.should_strip_auth(old_uri, new_uri)

    def test_manual_redirect_with_partial_body_read(self, httpbin):
        s = requests.Session()
        r1 = s.get(httpbin("redirect/2"), allow_redirects=False, stream=True)
        assert r1.is_redirect
        rg = s.resolve_redirects(r1, r1.request, stream=True)

        # read only the first eight bytes of the response body,
        # then follow the redirect
        r1.iter_content(8)
        r2 = next(rg)
        assert r2.is_redirect

        # read all of the response via iter_content,
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
from urllib3.util import parse_url
for u in ['http://example.com:0/x','http://example.com/x','http://example.com:80/x','http://example.com:/x','http://example.com:99999/x','http://user:pass@example.com:0/x']:
    try:
        print(u, parse_url(u))
    except Exception as e:
        print(u, type(e), e)
import requests
for u in ['http://example.com:0/x','http://example.com/x','http://example.com:80/x','http://example.com:/x','http://example.com:99999/x','http://user:pass@example.com:0/x']:
    try:
        print(u, '->', requests.Request('GET', u).prepare().url)
    except Exception as e:
        print(u, type(e), e)
"
http://example.com:0/x http://example.com:0/x
http://example.com/x http://example.com/x
http://example.com:80/x http://example.com:80/x
http://example.com:/x http://example.com/x
http://example.com:99999/x <class 'urllib3.exceptions.LocationParseError'> Failed to parse: http://example.com:99999/x
http://user:pass@example.com:0/x http://user:pass@example.com:0/x
http://example.com:0/x -> http://example.com/x
http://example.com/x -> http://example.com/x
http://example.com:80/x -> http://example.com:80/x
http://example.com:/x -> http://example.com/x
http://example.com:99999/x <class 'requests.exceptions.InvalidURL'> Failed to parse: http://example.com:99999/x
http://user:pass@example.com:0/x -> http://user:pass@example.com/x
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 2770,2865p tests/test_requests.py && git log -1 --oneline
"http://straße.de/straße".encode(),
                "http://xn--strae-oqa.de/stra%C3%9Fe",
            ),
            (
                "http://Königsgäßchen.de/straße",
                "http://xn--knigsgchen-b4a3dun.de/stra%C3%9Fe",
            ),
            (
                "http://Königsgäßchen.de/straße".encode(),
                "http://xn--knigsgchen-b4a3dun.de/stra%C3%9Fe",
            ),
            (b"http://xn--n3h.net/", "http://xn--n3h.net/"),
            (
                b"http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
            ),
            (
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
            ),
        ),
    )
    def test_preparing_url(self, url, expected):
        def normalize_percent_encode(x):
            # Helper function that normalizes equivalent
            # percent-encoded bytes before comparisons
            for c in re.findall(r"%[a-fA-F0-9]{2}", x):
                x = x.replace(c, c.upper())
            return x

        r = requests.Request("GET", url=url)
        p = r.prepare()
        assert normalize_percent_encode(p.url) == expected

    @pytest.mark.parametrize(
        "url",
        (
            b"http://*.google.com",
            b"http://*",
            "http://*.google.com",
            "http://*",
            "http://☃.net/",
        ),
    )
    def test_preparing_bad_url(self, url):
        r = requests.Request("GET", url=url)
        with pytest.raises(requests.exceptions.InvalidURL):
            r.prepare()

    @pytest.mark.parametrize("url, exception", (("http://:1", InvalidURL),))
    def test_redirecting_to_bad_url(self, httpbin, url, exception):
        with pytest.raises(exception):
            requests.get(httpbin("redirect-to"), params={"url": url})

    @pytest.mark.parametrize(
        "input, expected",
        (
            (
                b"http+unix://%2Fvar%2Frun%2Fsocket/path%7E",
                "http+unix://%2Fvar%2Frun%2Fsocket/path~",
            ),
            (
                "http+unix://%2Fvar%2Frun%2Fsocket/path%7E",
                "http+unix://%2Fvar%2Frun%2Fsocket/path~",
            ),
            (
                b"mailto:user@example.org",
                "mailto:user@example.org",
            ),
            (
                "mailto:user@example.org",
                "mailto:user@example.org",
            ),
            (
                b"data:SSDimaUgUHl0aG9uIQ==",
                "data:SSDimaUgUHl0aG9uIQ==",
            ),
        ),
    )
    def test_url_mutation(self, input, expected):
        """
        This test validates that we correctly exclude some URLs from
        preparation, and that we handle others. Specifically, it tests that
        any URL whose scheme doesn't begin with "http" is left alone, and
        those whose scheme *does* begin with "http" are mutated.
        """
        r = requests.Request("GET", url=input)
        p = r.prepare()
        assert p.url == expected

    @pytest.mark.parametrize(
        "input, params, expected",
        (
            (
                b"http+unix://%2Fvar%2Frun%2Fsocket/path",
                {"key": "value"},
76dfda3d Bump the actions group with 2 updates (#7640)
[0m$ [0mcd input/requests && grep -rn "if port\|port is not None\|:0" src/requests tests | head -40
src/requests/auth.py:231:        ncvalue = f"{self._thread_local.nonce_count:08x}"
src/requests/models.py:541:        if port:
tests/test_requests.py:402:            params={"Set-Cookie": "foo=deleted; expires=Thu, 01-Jan-1970 00:00:01 GMT"},
tests/test_requests.py:2489:        morsel["expires"] = "Thu, 01-Jan-1970 00:00:01 GMT"
tests/test_requests.py:2783:                b"http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
tests/test_requests.py:2784:                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
tests/test_requests.py:2787:                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
tests/test_requests.py:2788:                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 1,220p tests/test_requests.py
"""Tests for Requests."""

import collections
import contextlib
import io
import json
import os
import pickle
import re
import tempfile
import threading
import warnings
from unittest import mock

import pytest
import urllib3
from urllib3.util import Timeout as Urllib3Timeout

import requests
from requests.adapters import HTTPAdapter
from requests.auth import HTTPDigestAuth, _basic_auth_str
from requests.compat import (
    JSONDecodeError,
    Morsel,
    MutableMapping,
    builtin_str,
    cookielib,
    getproxies,
    is_urllib3_1,
    urlparse,
)
from requests.cookies import cookiejar_from_dict, morsel_to_cookie
from requests.exceptions import (
    ChunkedEncodingError,
    ConnectionError,
    ConnectTimeout,
    ContentDecodingError,
    InvalidHeader,
    InvalidProxyURL,
    InvalidSchema,
    InvalidURL,
    MissingSchema,
    ProxyError,
    ReadTimeout,
    RequestException,
    RetryError,
    Timeout,
    TooManyRedirects,
    UnrewindableBodyError,
)
from requests.exceptions import SSLError as RequestsSSLError
from requests.hooks import default_hooks
from requests.models import PreparedRequest, urlencode
from requests.sessions import SessionRedirectMixin
from requests.structures import CaseInsensitiveDict

from . import SNIMissingWarning
from .compat import StringIO
from .testserver.server import TLSServer, consume_socket_content
from .utils import override_environ

# Requests to this URL should always fail with a connection timeout (nothing
# listening on that port)
TARPIT = "http://10.255.255.1"

# This is to avoid waiting the timeout of using TARPIT
INVALID_PROXY = "http://localhost:1"

try:
    from ssl import SSLContext

    del SSLContext
    HAS_MODERN_SSL = True
except ImportError:
    HAS_MODERN_SSL = False

try:
    requests.pyopenssl
    HAS_PYOPENSSL = True
except AttributeError:
    HAS_PYOPENSSL = False


class TestRequests:
    digest_auth_algo = ("MD5", "SHA-256", "SHA-512")

    def test_entry_points(self):
        requests.session
        requests.session().get
        requests.session().head
        requests.get
        requests.head
        requests.put
        requests.patch
        requests.post
        # Not really an entry point, but people rely on it.
        from requests.packages.urllib3.poolmanager import PoolManager  # noqa:F401

    @pytest.mark.parametrize(
        "exception, url",
        (
            (MissingSchema, "hiwpefhipowhefopw"),
            (InvalidSchema, "localhost:3128"),
            (InvalidSchema, "localhost.localdomain:3128/"),
            (InvalidSchema, "10.122.1.1:3128/"),
            (InvalidURL, "http://"),
            (InvalidURL, "http://*example.com"),
            (InvalidURL, "http://.example.com"),
        ),
    )
    def test_invalid_url(self, exception, url):
        with pytest.raises(exception):
            requests.get(url)

    def test_basic_building(self):
        req = requests.Request()
        req.url = "http://kennethreitz.org/"
        req.data = {"life": "42"}

        pr = req.prepare()
        assert pr.url == req.url
        assert pr.body == "life=42"

    @pytest.mark.parametrize("method", ("GET", "HEAD"))
    def test_no_content_length(self, httpbin, method):
        req = requests.Request(method, httpbin(method.lower())).prepare()
        assert "Content-Length" not in req.headers

    @pytest.mark.parametrize("method", ("POST", "PUT", "PATCH", "OPTIONS"))
    def test_no_body_content_length(self, httpbin, method):
        req = requests.Request(method, httpbin(method.lower())).prepare()
        assert req.headers["Content-Length"] == "0"

    @pytest.mark.parametrize("method", ("POST", "PUT", "PATCH", "OPTIONS"))
    def test_empty_content_length(self, httpbin, method):
        req = requests.Request(method, httpbin(method.lower()), data="").prepare()
        assert req.headers["Content-Length"] == "0"

    def test_override_content_length(self, httpbin):
        headers = {"Content-Length": "not zero"}
        r = requests.Request("POST", httpbin("post"), headers=headers).prepare()
        assert "Content-Length" in r.headers
        assert r.headers["Content-Length"] == "not zero"

    def test_path_is_not_double_encoded(self):
        request = requests.Request("GET", "http://0.0.0.0/get/test case").prepare()

        assert request.path_url == "/get/test%20case"

    @pytest.mark.parametrize(
        "url, expected",
        (
            (
                "http://example.com/path#fragment",
                "http://example.com/path?a=b#fragment",
            ),
            (
                "http://example.com/path?key=value#fragment",
                "http://example.com/path?key=value&a=b#fragment",
            ),
        ),
    )
    def test_params_are_added_before_fragment(self, url, expected):
        request = requests.Request("GET", url, params={"a": "b"}).prepare()
        assert request.url == expected

    def test_params_original_order_is_preserved_by_default(self):
        param_ordered_dict = collections.OrderedDict(
            (("z", 1), ("a", 1), ("k", 1), ("d", 1))
        )
        session = requests.Session()
        request = requests.Request(
            "GET", "http://example.com/", params=param_ordered_dict
        )
        prep = session.prepare_request(request)
        assert prep.url == "http://example.com/?z=1&a=1&k=1&d=1"

    def test_params_bytes_are_encoded(self):
        request = requests.Request(
            "GET", "http://example.com", params=b"test=foo"
        ).prepare()
        assert request.url == "http://example.com/?test=foo"

    def test_binary_put(self):
        request = requests.Request(
            "PUT", "http://example.com", data="ööö".encode()
        ).prepare()
        assert isinstance(request.body, bytes)

    def test_whitespaces_are_removed_from_url(self):
        # Test for issue #3696
        request = requests.Request("GET", " http://example.com").prepare()
        assert request.url == "http://example.com/"

    @pytest.mark.parametrize("scheme", ("http://", "HTTP://", "hTTp://", "HttP://"))
    def test_mixed_case_scheme_acceptable(self, httpbin, scheme):
        s = requests.Session()
        s.proxies = getproxies()
        parts = urlparse(httpbin("get"))
        url = scheme + parts.netloc + parts.path
        r = requests.Request("GET", url)
        r = s.send(r.prepare())
        assert r.status_code == 200, f"failed for scheme {scheme}"

    def test_HTTP_200_OK_GET_ALTERNATIVE(self, httpbin):
        r = requests.Request("GET", httpbin("get"))
        s = requests.Session()
        s.proxies = getproxies()

        r = s.send(r.prepare())

        assert r.status_code == 200

    def test_HTTP_302_ALLOW_REDIRECT_GET(self, httpbin):
        r = requests.get(httpbin("redirect", "1"))
        assert r.status_code == 200
        assert r.history[0].status_code == 302
        assert r.history[0].is_redirect

    def test_redirect_history_no_self_reference(self, httpbin):
[0m$ [0mcd input/requests && ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
import urllib3, inspect
print(urllib3.__version__)
from urllib3.util import parse_url
print(parse_url('http://example.com/x'))
print(parse_url('http://example.com:0/x'))
" && grep -rn "port or\|or port\|port is not None" ~/.cache/savant-bakeoff/requests-venv/lib/python*/site-packages/urllib3/connection.py ~/.cache/savant-bakeoff/requests-venv/lib/python*/site-packages/urllib3/util/url.py | head -30
2.8.1
http://example.com/x
http://example.com:0/x
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connection.py:823:        if self._tunnel_host is not None and self._tunnel_port is not None:
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/util/url.py:207:        if self.port is not None:
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/util/url.py:248:        if port is not None:
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/util/url.py:545:            raise LocationParseError(f"{host_port!r} is not a valid host or port")
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/util/url.py:554:    if port is not None:
> build · [model]/[model]
[0m$ [0mcd input/requests && grep -rn "\.port\b\|port" src/requests/*.py | grep -v "^src/requests/models.py:.*import"
src/requests/__init__.py:13:   >>> import requests
src/requests/__init__.py:34:The other HTTP methods are supported - see `requests.api`. Full documentation
src/requests/__init__.py:41:from __future__ import annotations
src/requests/__init__.py:43:import warnings
src/requests/__init__.py:45:import urllib3
src/requests/__init__.py:47:from .exceptions import RequestsDependencyWarning
src/requests/__init__.py:50:    from charset_normalizer import __version__ as charset_normalizer_version
src/requests/__init__.py:51:except ImportError:
src/requests/__init__.py:55:    from chardet import __version__ as chardet_version
src/requests/__init__.py:56:except ImportError:
src/requests/__init__.py:68:    # Sometimes, urllib3 only reports its version as 16.1.
src/requests/__init__.py:111:# Check imported dependencies for compatibility.
src/requests/__init__.py:122:        "doesn't match a supported version!",
src/requests/__init__.py:126:# Attempt to enable urllib3's fallback for SNI support
src/requests/__init__.py:127:# if the standard library doesn't support SNI or the
src/requests/__init__.py:131:        import ssl
src/requests/__init__.py:132:    except ImportError:
src/requests/__init__.py:136:        from urllib3.contrib import pyopenssl
src/requests/__init__.py:141:        from cryptography import (
src/requests/__init__.py:146:except ImportError:
src/requests/__init__.py:150:from urllib3.exceptions import DependencyWarning
src/requests/__init__.py:155:import logging
src/requests/__init__.py:156:from logging import NullHandler
src/requests/__init__.py:158:from . import packages, utils
src/requests/__init__.py:159:from .__version__ import (
src/requests/__init__.py:171:from .api import delete, get, head, options, patch, post, put, request
src/requests/__init__.py:172:from .exceptions import (
src/requests/__init__.py:184:from .models import PreparedRequest, Request, Response
src/requests/__init__.py:185:from .sessions import Session, session
src/requests/__init__.py:186:from .status_codes import codes
src/requests/_internal_utils.py:9:import re
src/requests/_internal_utils.py:11:from .compat import builtin_str
src/requests/_types.py:10:from __future__ import annotations
src/requests/_types.py:12:from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
src/requests/_types.py:13:from typing import (
src/requests/_types.py:28:class SupportsRead(Protocol[_T_co]):
src/requests/_types.py:32:def has_read(obj: Any) -> TypeIs[SupportsRead[str | bytes]]:
src/requests/_types.py:33:    """Check if obj supports read, including __getattr__ based proxies."""
src/requests/_types.py:34:    return isinstance(obj, SupportsRead) or hasattr(obj, "read")
src/requests/_types.py:38:class SupportsItems(Protocol[_KT_co, _VT_co]):
src/requests/_types.py:56:    from http.cookiejar import CookieJar
src/requests/_types.py:57:    from typing import TypeAlias, TypedDict
src/requests/_types.py:59:    from typing_extensions import (
src/requests/_types.py:64:    from .auth import AuthBase
src/requests/_types.py:65:    from .cookies import RequestsCookieJar
src/requests/_types.py:66:    from .models import PreparedRequest, Response
src/requests/_types.py:67:    from .structures import CaseInsensitiveDict
src/requests/_types.py:78:        url: str  # type: ignore[reportIncompatibleVariableOverride]
src/requests/_types.py:79:        method: str  # type: ignore[reportIncompatibleVariableOverride]
src/requests/_types.py:89:        SupportsItems[_ParamsMappingKeyType, _ParamsMappingValueType]
src/requests/_types.py:97:    KVDataType: TypeAlias = Iterable[tuple[Any, Any]] | SupportsItems[Any, Any]
src/requests/_types.py:100:    StreamDataType: TypeAlias = SupportsRead[str | bytes]
src/requests/_types.py:109:        | SupportsRead[str | bytes]
src/requests/_types.py:114:        bytes | str | Iterable[bytes | str] | SupportsRead[bytes | str] | None
src/requests/_types.py:123:    _FileContent: TypeAlias = SupportsRead[str | bytes] | str | bytes
src/requests/adapters.py:5:This module contains the transport adapters that Requests uses to define
src/requests/adapters.py:9:from __future__ import annotations
src/requests/adapters.py:11:import os.path
src/requests/adapters.py:12:import socket  # noqa: F401
src/requests/adapters.py:13:import typing
src/requests/adapters.py:14:import warnings
src/requests/adapters.py:15:from typing import Any
src/requests/adapters.py:17:from urllib3.exceptions import (
src/requests/adapters.py:27:from urllib3.exceptions import HTTPError as _HTTPError
src/requests/adapters.py:28:from urllib3.exceptions import InvalidHeader as _InvalidHeader
src/requests/adapters.py:29:from urllib3.exceptions import ProxyError as _ProxyError
src/requests/adapters.py:30:from urllib3.exceptions import SSLError as _SSLError
src/requests/adapters.py:31:from urllib3.poolmanager import PoolManager, proxy_from_url
src/requests/adapters.py:32:from urllib3.util import Timeout as TimeoutSauce
src/requests/adapters.py:33:from urllib3.util import parse_url
src/requests/adapters.py:34:from urllib3.util.retry import Retry
src/requests/adapters.py:36:from .auth import _basic_auth_str
src/requests/adapters.py:37:from .compat import basestring, urlparse
src/requests/adapters.py:38:from .cookies import extract_cookies_to_jar
src/requests/adapters.py:39:from .exceptions import (
src/requests/adapters.py:51:from .models import Response
src/requests/adapters.py:52:from .structures import CaseInsensitiveDict
src/requests/adapters.py:53:from .utils import (
src/requests/adapters.py:63:    from urllib3.contrib.socks import SOCKSProxyManager  # type: ignore[assignment]
src/requests/adapters.py:64:except ImportError:
src/requests/adapters.py:67:        raise InvalidSchema("Missing dependencies for SOCKS support.")
src/requests/adapters.py:71:    from urllib3.connectionpool import HTTPConnectionPool
src/requests/adapters.py:72:    from urllib3.poolmanager import PoolManager as _PoolManager
src/requests/adapters.py:74:    from . import _types as _t
src/requests/adapters.py:75:    from .models import PreparedRequest
src/requests/adapters.py:77:from ._types import is_prepared as _is_prepared
src/requests/adapters.py:95:    port = parsed_request_url.port
src/requests/adapters.py:117:        "port": port,
src/requests/adapters.py:123:    """The Base Transport Adapter"""
src/requests/adapters.py:162:    HTTPS urls by implementing the Transport Adapter interface. This class will
src/requests/adapters.py:173:        which we retry a request, import urllib3's ``Retry`` class and pass
src/requests/adapters.py:179:      >>> import requests
src/requests/adapters.py:450:            portion of the Pool Key including scheme, hostname, and port. The
src/requests/adapters.py:571:        be used. Otherwise, we should only use the path portion of the URL.
src/requests/api.py:11:from __future__ import annotations
src/requests/api.py:13:from typing import TYPE_CHECKING
src/requests/api.py:15:from . import sessions
src/requests/api.py:16:from .models import Response
src/requests/api.py:19:    from typing_extensions import Unpack
src/requests/api.py:21:    from . import _types as _t
src/requests/api.py:61:      >>> import requests
src/requests/auth.py:8:from __future__ import annotations
src/requests/auth.py:10:import hashlib
src/requests/auth.py:11:import os
src/requests/auth.py:12:import re
src/requests/auth.py:13:import threading
src/requests/auth.py:14:import time
src/requests/auth.py:15:import warnings
src/requests/auth.py:16:from base64 import b64encode
src/requests/auth.py:17:from typing import TYPE_CHECKING, Any, Final, cast, overload
src/requests/auth.py:19:from ._internal_utils import to_native_string
src/requests/auth.py:20:from .compat import basestring, str, urlparse
src/requests/auth.py:21:from .cookies import extract_cookies_to_jar
src/requests/auth.py:22:from .utils import parse_dict_header
src/requests/auth.py:25:    from http.cookiejar import CookieJar
src/requests/auth.py:26:    from typing import Any
src/requests/auth.py:28:    from .models import PreparedRequest, Response
src/requests/auth.py:46:            "Non-string usernames will no longer be supported in Requests "
src/requests/auth.py:56:            "Non-string passwords will no longer be supported in Requests "
src/requests/auth.py:173:        # lambdas assume digest modules are imported at the top level
src/requests/auth.py:239:            HA1 = hash_utf8(f"{HA1}:{nonce}:{cnonce}")  # type: ignore[reportConstantRedefinition]  # RFC 2617 terminology
src/requests/certs.py:15:from certifi import where
src/requests/compat.py:5:This module previously handled import compatibility issues
src/requests/compat.py:10:# pyright: reportUnusedImport=false
src/requests/compat.py:12:from __future__ import annotations
src/requests/compat.py:14:import importlib
src/requests/compat.py:15:import sys
src/requests/compat.py:16:from types import ModuleType
src/requests/compat.py:17:from typing import TYPE_CHECKING
src/requests/compat.py:22:from urllib3 import __version__ as urllib3_version
src/requests/compat.py:37:    """Find supported character detection libraries."""
src/requests/compat.py:42:                chardet = importlib.import_module(lib)
src/requests/compat.py:43:            except ImportError:
src/requests/compat.py:49:    import chardet
src/requests/compat.py:66:# json/simplejson module import resolution
src/requests/compat.py:69:    import simplejson as json  # type: ignore[import-not-found]
src/requests/compat.py:72:except ImportError:
src/requests/compat.py:73:    import json
src/requests/compat.py:76:    from simplejson import JSONDecodeError  # type: ignore[import-not-found]
src/requests/compat.py:78:    from json import JSONDecodeError
src/requests/compat.py:81:from collections import OrderedDict
src/requests/compat.py:82:from collections.abc import Callable, Mapping, MutableMapping
src/requests/compat.py:83:from http import cookiejar as cookielib
src/requests/compat.py:84:from http.cookies import Morsel
src/requests/compat.py:85:from io import StringIO
src/requests/compat.py:88:# Legacy Imports
src/requests/compat.py:90:from urllib.parse import (
src/requests/compat.py:102:from urllib.request import (
src/requests/cookies.py:7:requests.utils imports from here, so be careful with imports.
src/requests/cookies.py:10:from __future__ import annotations
src/requests/cookies.py:12:import calendar
src/requests/cookies.py:13:import copy
src/requests/cookies.py:14:import time
src/requests/cookies.py:15:from collections.abc import Iterator, MutableMapping
src/requests/cookies.py:16:from http.cookiejar import Cookie, CookieJar, CookiePolicy
src/requests/cookies.py:17:from typing import TYPE_CHECKING, Any, TypeVar, overload
src/requests/cookies.py:19:from ._internal_utils import to_native_string
src/requests/cookies.py:20:from ._types import is_prepared as _is_prepared
src/requests/cookies.py:21:from .compat import Morsel, cookielib, urlparse, urlunparse
src/requests/cookies.py:24:    from _typeshed import SupportsKeysAndGetItem
src/requests/cookies.py:26:    from .models import PreparedRequest
src/requests/cookies.py:28:import threading
src/requests/cookies.py:197:    session.cookies to support dict operations.
src/requests/cookies.py:218:        """Dict-like get() that also supports optional domain and path args in
src/requests/cookies.py:232:        """Dict-like set() that also supports optional domain and path args in
src/requests/cookies.py:236:        # support client code that unsets cookies by assignment of a None value:
src/requests/cookies.py:326:            if cookie.domain is not None and cookie.domain in domains:  # type: ignore[reportUnnecessaryComparison]  # defensive check
src/requests/cookies.py:392:        self, other: CookieJar | SupportsKeysAndGetItem[str, str]
src/requests/cookies.py:479:def _copy_cookie_jar(jar: CookieJar | None) -> CookieJar | None:  # type: ignore[reportUnusedFunction]  # cross-module usage in models.py
src/requests/cookies.py:504:        "port": None,
src/requests/cookies.py:523:    result["port_specified"] = bool(result["port"])
src/requests/cookies.py:551:        port=None,
src/requests/exceptions.py:8:from __future__ import annotations
src/requests/exceptions.py:10:from typing import TYPE_CHECKING, Any
src/requests/exceptions.py:12:from urllib3.exceptions import HTTPError as BaseHTTPError
src/requests/exceptions.py:14:from .compat import JSONDecodeError as CompatJSONDecodeError
src/requests/exceptions.py:17:    from .models import PreparedRequest, Request, Response
src/requests/exceptions.py:115:    """The URL scheme provided is either invalid or unsupported."""
src/requests/exceptions.py:162:    """An imported dependency doesn't match the expected version range."""
src/requests/help.py:1:"""Module containing bug report helper(s)."""
src/requests/help.py:3:import json
src/requests/help.py:4:import platform
src/requests/help.py:5:import ssl
src/requests/help.py:6:import sys
src/requests/help.py:7:from typing import Any
src/requests/help.py:9:import idna
src/requests/help.py:10:import urllib3
src/requests/help.py:12:from . import __version__ as requests_version
src/requests/help.py:15:    import charset_normalizer
src/requests/help.py:16:except ImportError:
src/requests/help.py:20:    import chardet
src/requests/help.py:21:except ImportError:
src/requests/help.py:25:    from urllib3.contrib import pyopenssl
src/requests/help.py:26:except ImportError:
src/requests/help.py:31:    import cryptography
src/requests/help.py:32:    import OpenSSL
src/requests/help.py:52:        implementation_version = f"{pypy.major}.{pypy.minor}.{pypy.micro}"  # pyright: ignore[reportUnknownMemberType]
src/requests/help.py:68:    """Generate information for a bug report."""
src/requests/help.py:106:    system_ssl_info = {"version": f"{system_ssl:x}" if system_ssl is not None else ""}  # type: ignore[reportUnnecessaryComparison]
src/requests/hooks.py:13:from __future__ import annotations
src/requests/hooks.py:15:from collections.abc import Callable, Iterable
src/requests/hooks.py:16:from typing import TYPE_CHECKING, Any
src/requests/hooks.py:19:    from . import _types as _t
src/requests/hooks.py:20:    from .models import Response
src/requests/models.py:143:        data: _t.SupportsRead[str | bytes],
src/requests/models.py:144:    ) -> _t.SupportsRead[str | bytes]: ...
src/requests/models.py:153:    ) -> str | bytes | _t.SupportsRead[str | bytes]:
src/requests/models.py:222:            # support for explicit filename
src/requests/models.py:263:            raise ValueError(f'Unsupported event specified, with event name "{event}"')
src/requests/models.py:509:        # Support for unicode domain names and paths.
src/requests/models.py:511:            scheme, auth, host, port, path, query, fragment = parse_url(url)
src/requests/models.py:541:        if port:
src/requests/models.py:542:            netloc += f":{port}"
src/requests/models.py:606:            except (TypeError, AttributeError, UnsupportedOperation):
src/requests/packages.py:1:import sys
src/requests/packages.py:3:from .compat import chardet
src/requests/packages.py:9:    locals()[package] = __import__(package)
src/requests/packages.py:20:            imported_mod = sys.modules[mod]
src/requests/packages.py:21:            sys.modules[f"requests.packages.{mod}"] = imported_mod
src/requests/packages.py:23:            sys.modules[f"requests.packages.{mod}"] = imported_mod
src/requests/sessions.py:9:from __future__ import annotations
src/requests/sessions.py:11:import os
src/requests/sessions.py:12:import sys
src/requests/sessions.py:13:import time
src/requests/sessions.py:14:from collections import OrderedDict
src/requests/sessions.py:15:from collections.abc import Generator, Mapping, MutableMapping
src/requests/sessions.py:16:from datetime import timedelta
src/requests/sessions.py:17:from typing import TYPE_CHECKING, Any, cast
src/requests/sessions.py:19:from ._internal_utils import to_native_string
src/requests/sessions.py:20:from ._types import is_prepared as _is_prepared
src/requests/sessions.py:21:from .adapters import HTTPAdapter
src/requests/sessions.py:22:from .auth import _basic_auth_str
src/requests/sessions.py:23:from .compat import cookielib, urljoin, urlparse
src/requests/sessions.py:24:from .cookies import (
src/requests/sessions.py:30:from .exceptions import (
src/requests/sessions.py:36:from .hooks import default_hooks, dispatch_hook
src/requests/sessions.py:39:from .models import (  # noqa: F401
src/requests/sessions.py:46:from .status_codes import codes
src/requests/sessions.py:47:from .structures import CaseInsensitiveDict
src/requests/sessions.py:48:from .utils import (  # noqa: F401
src/requests/sessions.py:57:    should_bypass_proxies,  # re-export for external consumers
src/requests/sessions.py:62:    from http.cookiejar import CookieJar
src/requests/sessions.py:64:    from typing_extensions import Self, Unpack
src/requests/sessions.py:66:    from . import _types as _t
src/requests/sessions.py:67:    from .adapters import BaseAdapter
src/requests/sessions.py:161:        # ports. This isn't specified by RFC 7235, but is kept to avoid
src/requests/sessions.py:166:            and old_parsed.port in (80, None)
src/requests/sessions.py:168:            and new_parsed.port in (443, None)
src/requests/sessions.py:172:        # Handle default port usage corresponding to scheme.
src/requests/sessions.py:173:        changed_port = old_parsed.port != new_parsed.port
src/requests/sessions.py:175:        default_port = (DEFAULT_PORTS.get(old_parsed.scheme, None), None)
src/requests/sessions.py:178:            and old_parsed.port in default_port
src/requests/sessions.py:179:            and new_parsed.port in default_port
src/requests/sessions.py:184:        return changed_port or changed_scheme
src/requests/sessions.py:402:      >>> import requests
src/requests/status_codes.py:8:    >>> import requests
src/requests/status_codes.py:21:from .structures import LookupDict
src/requests/status_codes.py:38:    208: ("already_reported",),
src/requests/status_codes.py:70:    415: ("unsupported_media_type", "unsupported_media", "media_type"),
src/requests/status_codes.py:98:    505: ("http_version_not_supported", "http_version"),
src/requests/structures.py:8:from __future__ import annotations
src/requests/structures.py:10:from collections import OrderedDict
src/requests/structures.py:11:from collections.abc import Iterable, Iterator, Mapping
src/requests/structures.py:12:from typing import Any, Generic, TypeVar, overload
src/requests/structures.py:14:from .compat import MutableMapping
src/requests/structures.py:82:            other_dict: CaseInsensitiveDict[Any] = CaseInsensitiveDict(other)  # type: ignore[reportUnknownArgumentType]
src/requests/utils.py:9:from __future__ import annotations
src/requests/utils.py:11:import codecs
src/requests/utils.py:12:import contextlib
src/requests/utils.py:13:import io
src/requests/utils.py:14:import os
src/requests/utils.py:15:import re
src/requests/utils.py:16:import socket
src/requests/utils.py:17:import struct
src/requests/utils.py:18:import sys
src/requests/utils.py:19:import tempfile
src/requests/utils.py:20:import warnings
src/requests/utils.py:21:import zipfile
src/requests/utils.py:22:from collections import OrderedDict
src/requests/utils.py:23:from collections.abc import Generator, Iterable
src/requests/utils.py:24:from typing import (
src/requests/utils.py:33:from urllib3.util import make_headers, parse_url
src/requests/utils.py:35:from . import certs
src/requests/utils.py:36:from .__version__ import __version__
src/requests/utils.py:38:# to_native_string is unused here, but imported here for backwards compatibility
src/requests/utils.py:39:from ._internal_utils import (  # noqa: F401
src/requests/utils.py:45:from ._types import SupportsItems as _SupportsItems
src/requests/utils.py:46:from .compat import (
src/requests/utils.py:61:from .compat import parse_http_list as _parse_list_header
src/requests/utils.py:62:from .cookies import cookiejar_from_dict
src/requests/utils.py:63:from .exceptions import (
src/requests/utils.py:69:from .structures import CaseInsensitiveDict
src/requests/utils.py:72:    from http.cookiejar import CookieJar
src/requests/utils.py:73:    from io import BufferedWriter
src/requests/utils.py:75:    from . import _types as _t
src/requests/utils.py:76:    from .models import PreparedRequest, Request, Response
src/requests/utils.py:101:            import winreg
src/requests/utils.py:102:        except ImportError:
src/requests/utils.py:150:    d: _t.SupportsItems[Any, Any] | Iterable[tuple[Any, Any]],
src/requests/utils.py:154:    if isinstance(d, _SupportsItems):
src/requests/utils.py:178:        except (io.UnsupportedOperation, AttributeError):
src/requests/utils.py:195:                        "content-length. In Requests 3.0, support will be removed "
src/requests/utils.py:219:                    # seek back to current position to support
src/requests/utils.py:246:        from netrc import NetrcParseError, netrc
src/requests/utils.py:279:    except (ImportError, AttributeError):
src/requests/utils.py:374:    value: _t.SupportsItems[_KT, _VT] | Iterable[tuple[_KT, _VT]],
src/requests/utils.py:377:    value: _t.SupportsItems[_KT, _VT] | Iterable[tuple[_KT, _VT]] | None,
src/requests/utils.py:401:    if isinstance(value, _SupportsItems):
src/requests/utils.py:653:    if r.content is None:  # type: ignore[reportUnnecessaryComparison]
src/requests/utils.py:836:        # the end of the hostname, both with and without the port.
src/requests/utils.py:849:            host_with_port = hostname
src/requests/utils.py:850:            if parsed.port:
src/requests/utils.py:851:                host_with_port += f":{parsed.port}"
src/requests/utils.py:855:                if hostname == host or host_with_port == host:
src/requests/utils.py:858:                if hostname.endswith(host) or host_with_port.endswith(host):
src/requests/utils.py:1047:    scheme, auth, _host, _port, path, query, fragment = parsed
[0m$ [0mcd input/requests && ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
from urllib3.util import parse_url
for u in ['http://example.com:0/x','http://example.com/x','http://example.com:80/x','http://example.com:/x','http://example.com:00/x','https://example.com:0/x','http://[::1]:0/x','http://[::1]/x']:
    try:
        r = parse_url(u)
        print(repr(u), '->', r, 'port=', repr(r.port))
    except Exception as e:
        print(repr(u), type(e).__name__, e)
"
'http://example.com:0/x' -> http://example.com:0/x port= 0
'http://example.com/x' -> http://example.com/x port= None
'http://example.com:80/x' -> http://example.com:80/x port= 80
'http://example.com:/x' -> http://example.com/x port= None
'http://example.com:00/x' -> http://example.com:0/x port= 0
'https://example.com:0/x' -> https://example.com:0/x port= 0
'http://[::1]:0/x' -> http://[::1]:0/x port= 0
'http://[::1]/x' -> http://[::1]/x port= None
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 800,880p src/requests/utils.py && sed -n 1020,1070p src/requests/utils.py && sed -n 80,125p src/requests/adapters.py
try:
        yield
    finally:
        if value_changed:
            if old_value is None:
                del os.environ[env_name]
            else:
                os.environ[env_name] = old_value


def should_bypass_proxies(url: str, no_proxy: str | None) -> bool:
    """
    Returns whether we should bypass proxies or not.

    :rtype: bool
    """

    # Prioritize lowercase environment variables over uppercase
    # to keep a consistent behaviour with other http projects (curl, wget).
    def get_proxy(key: str) -> str | None:
        return os.environ.get(key) or os.environ.get(key.upper())

    # First check whether no_proxy is defined. If it is, check that the URL
    # we're getting isn't in the no_proxy list.
    no_proxy_arg = no_proxy
    if no_proxy is None:
        no_proxy = get_proxy("no_proxy")
    parsed = urlparse(url)
    hostname = parsed.hostname

    if hostname is None:
        # URLs don't always have hostnames, e.g. file:/// urls.
        return True

    if no_proxy:
        # We need to check whether we match here. We need to see if we match
        # the end of the hostname, both with and without the port.
        no_proxy_hosts = (host for host in no_proxy.replace(" ", "").split(",") if host)

        if is_ipv4_address(hostname):
            for proxy_ip in no_proxy_hosts:
                if is_valid_cidr(proxy_ip):
                    if address_in_network(hostname, proxy_ip):
                        return True
                elif hostname == proxy_ip:
                    # If no_proxy ip was defined in plain IP notation instead of cidr notation &
                    # matches the IP of the index
                    return True
        else:
            host_with_port = hostname
            if parsed.port:
                host_with_port += f":{parsed.port}"

            for host in no_proxy_hosts:
                host = host.lstrip(".")
                if hostname == host or host_with_port == host:
                    return True
                host = "." + host
                if hostname.endswith(host) or host_with_port.endswith(host):
                    return True

    with set_environ("no_proxy", no_proxy_arg):
        try:
            bypass = proxy_bypass(hostname)
        except (TypeError, socket.gaierror):
            bypass = False

    if bypass:
        return True

    return False


def get_environ_proxies(url: str, no_proxy: str | None = None) -> dict[str, str]:
    """
    Return a dict of environment proxies.

    :rtype: dict
    """
    if should_bypass_proxies(url, no_proxy=no_proxy):
        return {}
    if sample[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        return "utf-16"  # BOM included
    nullcount = sample.count(_null)
    if nullcount == 0:
        return "utf-8"
    if nullcount == 2:
        if sample[::2] == _null2:  # 1st and 3rd are null
            return "utf-16-be"
        if sample[1::2] == _null2:  # 2nd and 4th are null
            return "utf-16-le"
        # Did not detect 2 valid UTF-16 ascii-range characters
    if nullcount == 3:
        if sample[:3] == _null3:
            return "utf-32-be"
        if sample[1:] == _null3:
            return "utf-32-le"
        # Did not detect a valid UTF-32 ascii-range character
    return None


def prepend_scheme_if_needed(url: str, new_scheme: str) -> str:
    """Given a URL that may or may not have a scheme, prepend the given scheme.
    Does not replace a present scheme with the one provided as an argument.

    :rtype: str
    """
    parsed = parse_url(url)
    scheme, auth, _host, _port, path, query, fragment = parsed

    # A defect in urlparse determines that there isn't a netloc present in some
    # urls. We previously assumed parsing was overly cautious, and swapped the
    # netloc and path. Due to a lack of tests on the original defect, this is
    # maintained with parse_url for backwards compatibility.
    netloc = parsed.netloc
    if not netloc:
        netloc, path = path, netloc

    if auth:
        # parse_url doesn't provide the netloc with auth
        # so we'll add it ourselves.
        netloc = cast(str, netloc)
        netloc = "@".join([auth, netloc])
    if scheme is None:
        scheme = new_scheme
    if path is None:
        path = ""

    return urlunparse((scheme, netloc, path, "", query, fragment))


def get_auth_from_url(url: str) -> tuple[str, str]:
DEFAULT_POOLSIZE = 10
DEFAULT_RETRIES = 0
DEFAULT_POOL_TIMEOUT = None


def _urllib3_request_context(
    request: PreparedRequest,
    verify: bool | str | None,
    client_cert: tuple[str, str] | str | None,
    poolmanager: PoolManager,
) -> tuple[dict[str, Any], dict[str, Any]]:
    host_params: dict[str, Any] = {}
    pool_kwargs: dict[str, Any] = {}
    parsed_request_url = urlparse(request.url)
    scheme = parsed_request_url.scheme.lower()
    port = parsed_request_url.port

    cert_reqs = "CERT_REQUIRED"
    if verify is False:
        cert_reqs = "CERT_NONE"
    elif isinstance(verify, str):
        if not os.path.isdir(verify):
            pool_kwargs["ca_certs"] = verify
        else:
            pool_kwargs["ca_cert_dir"] = verify
    pool_kwargs["cert_reqs"] = cert_reqs
    if client_cert is not None:
        if isinstance(client_cert, tuple) and len(client_cert) == 2:
            pool_kwargs["cert_file"] = client_cert[0]
            pool_kwargs["key_file"] = client_cert[1]
        else:
            # According to our docs, we allow users to specify just the client
            # cert path
            pool_kwargs["cert_file"] = client_cert
    host_params = {
        "scheme": scheme,
        "host": parsed_request_url.hostname,
        "port": port,
    }
    return host_params, pool_kwargs


class BaseAdapter:
    """The Base Transport Adapter"""

    def __init__(self) -> None:
[0m$ [0mcd input/requests && grep -n "class TestPreparingURLs\|class TestRequests" tests/test_requests.py && grep -n "should_bypass_proxies\|get_auth_from_url\|preparse_url" tests/*.py | head -40
84:class TestRequests:
2760:class TestPreparingURLs:
tests/test_utils.py:22:    get_auth_from_url,
tests/test_utils.py:38:    should_bypass_proxies,
tests/test_utils.py:472:def test_get_auth_from_url(url, auth):
tests/test_utils.py:473:    assert get_auth_from_url(url) == auth
tests/test_utils.py:759:def test_should_bypass_proxies(url, expected, monkeypatch):
tests/test_utils.py:760:    """Tests for function should_bypass_proxies to check if proxy
tests/test_utils.py:771:    assert should_bypass_proxies(url, no_proxy=None) == expected
tests/test_utils.py:787:def test_should_bypass_proxies_pass_only_hostname(url, expected):
tests/test_utils.py:792:        should_bypass_proxies(url, no_proxy=None)
tests/test_utils.py:838:def test_should_bypass_proxies_no_proxy(url, expected, monkeypatch):
tests/test_utils.py:839:    """Tests for function should_bypass_proxies to check if proxy
tests/test_utils.py:844:    assert should_bypass_proxies(url, no_proxy=no_proxy) == expected
tests/test_utils.py:861:def test_should_bypass_proxies_no_proxy_domain_boundary(url, expected):
tests/test_utils.py:867:    assert should_bypass_proxies(url, no_proxy=no_proxy) == expected
tests/test_utils.py:886:def test_should_bypass_proxies_win_registry(url, expected, override, monkeypatch):
tests/test_utils.py:887:    """Tests for function should_bypass_proxies to check if proxy
tests/test_utils.py:920:    assert should_bypass_proxies(url, None) == expected
tests/test_utils.py:924:def test_should_bypass_proxies_win_registry_bad_values(monkeypatch):
tests/test_utils.py:925:    """Tests for function should_bypass_proxies to check if proxy
tests/test_utils.py:953:    assert should_bypass_proxies("http://172.16.1.1/", None) is False
tests/test_utils.py:985:def test_should_bypass_proxies_win_registry_ProxyOverride_value(monkeypatch):
tests/test_utils.py:986:    """Tests for function should_bypass_proxies to check if proxy
tests/test_utils.py:1013:    assert should_bypass_proxies("http://example.com/", None) is False
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 2755,2830p tests/test_requests.py && sed -n 530,550p src/requests/models.py | cat -n
s.get(httpbin("status/200"))
    except ConnectionError as e:
        assert "Pool is closed." in str(e)


class TestPreparingURLs:
    @pytest.mark.parametrize(
        "url,expected",
        (
            ("http://google.com", "http://google.com/"),
            ("http://ジェーピーニック.jp", "http://xn--hckqz9bzb1cyrb.jp/"),
            ("http://xn--n3h.net/", "http://xn--n3h.net/"),
            ("http://ジェーピーニック.jp".encode(), "http://xn--hckqz9bzb1cyrb.jp/"),
            ("http://straße.de/straße", "http://xn--strae-oqa.de/stra%C3%9Fe"),
            (
                "http://straße.de/straße".encode(),
                "http://xn--strae-oqa.de/stra%C3%9Fe",
            ),
            (
                "http://Königsgäßchen.de/straße",
                "http://xn--knigsgchen-b4a3dun.de/stra%C3%9Fe",
            ),
            (
                "http://Königsgäßchen.de/straße".encode(),
                "http://xn--knigsgchen-b4a3dun.de/stra%C3%9Fe",
            ),
            (b"http://xn--n3h.net/", "http://xn--n3h.net/"),
            (
                b"http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
            ),
            (
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
                "http://[1200:0000:ab00:1234:0000:2552:7777:1313]:12345/",
            ),
        ),
    )
    def test_preparing_url(self, url, expected):
        def normalize_percent_encode(x):
            # Helper function that normalizes equivalent
            # percent-encoded bytes before comparisons
            for c in re.findall(r"%[a-fA-F0-9]{2}", x):
                x = x.replace(c, c.upper())
            return x

        r = requests.Request("GET", url=url)
        p = r.prepare()
        assert normalize_percent_encode(p.url) == expected

    @pytest.mark.parametrize(
        "url",
        (
            b"http://*.google.com",
            b"http://*",
            "http://*.google.com",
            "http://*",
            "http://☃.net/",
        ),
    )
    def test_preparing_bad_url(self, url):
        r = requests.Request("GET", url=url)
        with pytest.raises(requests.exceptions.InvalidURL):
            r.prepare()

    @pytest.mark.parametrize("url, exception", (("http://:1", InvalidURL),))
    def test_redirecting_to_bad_url(self, httpbin, url, exception):
        with pytest.raises(exception):
            requests.get(httpbin("redirect-to"), params={"url": url})

    @pytest.mark.parametrize(
        "input, expected",
        (
            (
                b"http+unix://%2Fvar%2Frun%2Fsocket/path%7E",
                "http+unix://%2Fvar%2Frun%2Fsocket/path~",
            ),
     1	                host = self._get_idna_encoded_host(host)
     2	            except UnicodeError:
     3	                raise InvalidURL("URL has an invalid label.")
     4	        elif host.startswith(("*", ".")):
     5	            raise InvalidURL("URL has an invalid label.")
     6	
     7	        # Carefully reconstruct the network location
     8	        netloc = auth or ""
     9	        if netloc:
    10	            netloc += "@"
    11	        netloc += host
    12	        if port:
    13	            netloc += f":{port}"
    14	
    15	        # Bare domains aren't valid URLs.
    16	        if not path:
    17	            path = "/"
    18	
    19	        if isinstance(params, (str, bytes)):
    20	            params = to_native_string(params)
    21
> build · [model]/[model]
[0m$ [0mcd input/requests && grep -rn "port" src/requests/models.py src/requests/utils.py src/requests/adapters.py src/requests/sessions.py | grep -v "^.*#" | grep -n "port"
1:src/requests/models.py:8:from __future__ import annotations
2:src/requests/models.py:10:import datetime
3:src/requests/models.py:16:from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
4:src/requests/models.py:17:from io import UnsupportedOperation
5:src/requests/models.py:18:from typing import (
6:src/requests/models.py:27:from urllib3.exceptions import (
7:src/requests/models.py:34:from urllib3.fields import RequestField
8:src/requests/models.py:35:from urllib3.filepost import encode_multipart_formdata
9:src/requests/models.py:36:from urllib3.util import parse_url
10:src/requests/models.py:38:from . import _types as _t
11:src/requests/models.py:39:from ._internal_utils import to_native_string, unicode_is_ascii
12:src/requests/models.py:40:from .auth import HTTPBasicAuth
13:src/requests/models.py:41:from .compat import (
14:src/requests/models.py:51:from .compat import json as complexjson
15:src/requests/models.py:52:from .cookies import (
16:src/requests/models.py:57:from .exceptions import (
17:src/requests/models.py:67:from .exceptions import JSONDecodeError as RequestsJSONDecodeError
18:src/requests/models.py:68:from .exceptions import SSLError as RequestsSSLError
19:src/requests/models.py:69:from .hooks import default_hooks
20:src/requests/models.py:70:from .status_codes import codes
21:src/requests/models.py:71:from .structures import CaseInsensitiveDict
22:src/requests/models.py:72:from .utils import (
23:src/requests/models.py:86:    from http.cookiejar import CookieJar
24:src/requests/models.py:88:    from typing_extensions import Self
25:src/requests/models.py:90:    from .adapters import HTTPAdapter
26:src/requests/models.py:91:    from .cookies import RequestsCookieJar
27:src/requests/models.py:143:        data: _t.SupportsRead[str | bytes],
28:src/requests/models.py:144:    ) -> _t.SupportsRead[str | bytes]: ...
29:src/requests/models.py:153:    ) -> str | bytes | _t.SupportsRead[str | bytes]:
30:src/requests/models.py:263:            raise ValueError(f'Unsupported event specified, with event name "{event}"')
31:src/requests/models.py:306:      >>> import requests
32:src/requests/models.py:388:      >>> import requests
33:src/requests/models.py:475:        import idna
34:src/requests/models.py:511:            scheme, auth, host, port, path, query, fragment = parse_url(url)
35:src/requests/models.py:541:        if port:
36:src/requests/models.py:542:            netloc += f":{port}"
37:src/requests/models.py:606:            except (TypeError, AttributeError, UnsupportedOperation):
38:src/requests/utils.py:9:from __future__ import annotations
39:src/requests/utils.py:11:import codecs
40:src/requests/utils.py:12:import contextlib
41:src/requests/utils.py:13:import io
42:src/requests/utils.py:14:import os
43:src/requests/utils.py:15:import re
44:src/requests/utils.py:16:import socket
45:src/requests/utils.py:17:import struct
46:src/requests/utils.py:18:import sys
47:src/requests/utils.py:19:import tempfile
48:src/requests/utils.py:20:import warnings
49:src/requests/utils.py:21:import zipfile
50:src/requests/utils.py:22:from collections import OrderedDict
51:src/requests/utils.py:23:from collections.abc import Generator, Iterable
52:src/requests/utils.py:24:from typing import (
53:src/requests/utils.py:33:from urllib3.util import make_headers, parse_url
54:src/requests/utils.py:35:from . import certs
55:src/requests/utils.py:36:from .__version__ import __version__
56:src/requests/utils.py:45:from ._types import SupportsItems as _SupportsItems
57:src/requests/utils.py:46:from .compat import (
58:src/requests/utils.py:61:from .compat import parse_http_list as _parse_list_header
59:src/requests/utils.py:62:from .cookies import cookiejar_from_dict
60:src/requests/utils.py:63:from .exceptions import (
61:src/requests/utils.py:69:from .structures import CaseInsensitiveDict
62:src/requests/utils.py:72:    from http.cookiejar import CookieJar
63:src/requests/utils.py:73:    from io import BufferedWriter
64:src/requests/utils.py:75:    from . import _types as _t
65:src/requests/utils.py:76:    from .models import PreparedRequest, Request, Response
66:src/requests/utils.py:101:            import winreg
67:src/requests/utils.py:102:        except ImportError:
68:src/requests/utils.py:150:    d: _t.SupportsItems[Any, Any] | Iterable[tuple[Any, Any]],
69:src/requests/utils.py:154:    if isinstance(d, _SupportsItems):
70:src/requests/utils.py:178:        except (io.UnsupportedOperation, AttributeError):
71:src/requests/utils.py:195:                        "content-length. In Requests 3.0, support will be removed "
72:src/requests/utils.py:246:        from netrc import NetrcParseError, netrc
73:src/requests/utils.py:279:    except (ImportError, AttributeError):
74:src/requests/utils.py:374:    value: _t.SupportsItems[_KT, _VT] | Iterable[tuple[_KT, _VT]],
75:src/requests/utils.py:377:    value: _t.SupportsItems[_KT, _VT] | Iterable[tuple[_KT, _VT]] | None,
76:src/requests/utils.py:401:    if isinstance(value, _SupportsItems):
77:src/requests/utils.py:849:            host_with_port = hostname
78:src/requests/utils.py:850:            if parsed.port:
79:src/requests/utils.py:851:                host_with_port += f":{parsed.port}"
80:src/requests/utils.py:855:                if hostname == host or host_with_port == host:
81:src/requests/utils.py:858:                if hostname.endswith(host) or host_with_port.endswith(host):
82:src/requests/utils.py:1047:    scheme, auth, _host, _port, path, query, fragment = parsed
83:src/requests/adapters.py:5:This module contains the transport adapters that Requests uses to define
84:src/requests/adapters.py:9:from __future__ import annotations
85:src/requests/adapters.py:11:import os.path
86:src/requests/adapters.py:13:import typing
87:src/requests/adapters.py:14:import warnings
88:src/requests/adapters.py:15:from typing import Any
89:src/requests/adapters.py:17:from urllib3.exceptions import (
90:src/requests/adapters.py:27:from urllib3.exceptions import HTTPError as _HTTPError
91:src/requests/adapters.py:28:from urllib3.exceptions import InvalidHeader as _InvalidHeader
92:src/requests/adapters.py:29:from urllib3.exceptions import ProxyError as _ProxyError
93:src/requests/adapters.py:30:from urllib3.exceptions import SSLError as _SSLError
94:src/requests/adapters.py:31:from urllib3.poolmanager import PoolManager, proxy_from_url
95:src/requests/adapters.py:32:from urllib3.util import Timeout as TimeoutSauce
96:src/requests/adapters.py:33:from urllib3.util import parse_url
97:src/requests/adapters.py:34:from urllib3.util.retry import Retry
98:src/requests/adapters.py:36:from .auth import _basic_auth_str
99:src/requests/adapters.py:37:from .compat import basestring, urlparse
100:src/requests/adapters.py:38:from .cookies import extract_cookies_to_jar
101:src/requests/adapters.py:39:from .exceptions import (
102:src/requests/adapters.py:51:from .models import Response
103:src/requests/adapters.py:52:from .structures import CaseInsensitiveDict
104:src/requests/adapters.py:53:from .utils import (
105:src/requests/adapters.py:64:except ImportError:
106:src/requests/adapters.py:67:        raise InvalidSchema("Missing dependencies for SOCKS support.")
107:src/requests/adapters.py:71:    from urllib3.connectionpool import HTTPConnectionPool
108:src/requests/adapters.py:72:    from urllib3.poolmanager import PoolManager as _PoolManager
109:src/requests/adapters.py:74:    from . import _types as _t
110:src/requests/adapters.py:75:    from .models import PreparedRequest
111:src/requests/adapters.py:77:from ._types import is_prepared as _is_prepared
112:src/requests/adapters.py:95:    port = parsed_request_url.port
113:src/requests/adapters.py:117:        "port": port,
114:src/requests/adapters.py:123:    """The Base Transport Adapter"""
115:src/requests/adapters.py:162:    HTTPS urls by implementing the Transport Adapter interface. This class will
116:src/requests/adapters.py:173:        which we retry a request, import urllib3's ``Retry`` class and pass
117:src/requests/adapters.py:179:      >>> import requests
118:src/requests/adapters.py:450:            portion of the Pool Key including scheme, hostname, and port. The
119:src/requests/adapters.py:571:        be used. Otherwise, we should only use the path portion of the URL.
120:src/requests/sessions.py:9:from __future__ import annotations
121:src/requests/sessions.py:11:import os
122:src/requests/sessions.py:12:import sys
123:src/requests/sessions.py:13:import time
124:src/requests/sessions.py:14:from collections import OrderedDict
125:src/requests/sessions.py:15:from collections.abc import Generator, Mapping, MutableMapping
126:src/requests/sessions.py:16:from datetime import timedelta
127:src/requests/sessions.py:17:from typing import TYPE_CHECKING, Any, cast
128:src/requests/sessions.py:19:from ._internal_utils import to_native_string
129:src/requests/sessions.py:20:from ._types import is_prepared as _is_prepared
130:src/requests/sessions.py:21:from .adapters import HTTPAdapter
131:src/requests/sessions.py:22:from .auth import _basic_auth_str
132:src/requests/sessions.py:23:from .compat import cookielib, urljoin, urlparse
133:src/requests/sessions.py:24:from .cookies import (
134:src/requests/sessions.py:30:from .exceptions import (
135:src/requests/sessions.py:36:from .hooks import default_hooks, dispatch_hook
136:src/requests/sessions.py:46:from .status_codes import codes
137:src/requests/sessions.py:47:from .structures import CaseInsensitiveDict
138:src/requests/sessions.py:62:    from http.cookiejar import CookieJar
139:src/requests/sessions.py:64:    from typing_extensions import Self, Unpack
140:src/requests/sessions.py:66:    from . import _types as _t
141:src/requests/sessions.py:67:    from .adapters import BaseAdapter
142:src/requests/sessions.py:166:            and old_parsed.port in (80, None)
143:src/requests/sessions.py:168:            and new_parsed.port in (443, None)
144:src/requests/sessions.py:173:        changed_port = old_parsed.port != new_parsed.port
145:src/requests/sessions.py:175:        default_port = (DEFAULT_PORTS.get(old_parsed.scheme, None), None)
146:src/requests/sessions.py:178:            and old_parsed.port in default_port
147:src/requests/sessions.py:179:            and new_parsed.port in default_port
148:src/requests/sessions.py:184:        return changed_port or changed_scheme
149:src/requests/sessions.py:402:      >>> import requests
[0m% [0mWebFetch https://github.com/psf/requests/issues/7657 
> build · [model]/[model]
[0m$ [0mcd input/requests && grep -rn "prepend_scheme_if_needed" src/requests/ && grep -n "def requote_uri" -A 30 src/requests/utils.py
Binary file src/requests/__pycache__/adapters.cpython-313.pyc matches
Binary file src/requests/__pycache__/utils.cpython-313.pyc matches
src/requests/utils.py:1040:def prepend_scheme_if_needed(url: str, new_scheme: str) -> str:
src/requests/utils.py:1130:    # see func:`prepend_scheme_if_needed`
src/requests/adapters.py:57:    prepend_scheme_if_needed,
src/requests/adapters.py:493:            proxy = prepend_scheme_if_needed(proxy, "http")
src/requests/adapters.py:538:            proxy = prepend_scheme_if_needed(proxy, "http")
704:def requote_uri(uri: str) -> str:
705-    """Re-quote the given URI.
706-
707-    This function passes the given URI through an unquote/quote cycle to
708-    ensure that it is fully and consistently quoted.
709-
710-    :rtype: str
711-    """
712-    safe_with_percent = "!#$%&'()*+,/:;=?@[]~"
713-    safe_without_percent = "!#$&'()*+,/:;=?@[]~"
714-    try:
715-        # Unquote only the unreserved characters
716-        # Then quote only illegal characters (do not quote reserved,
717-        # unreserved, or '%')
718-        return quote(unquote_unreserved(uri), safe=safe_with_percent)
719-    except InvalidURL:
720-        # We couldn't unquote the given URI, so let's try quoting it, but
721-        # there may be unquoted '%'s in the URI. We need to make sure they're
722-        # properly quoted so they do not cause issues elsewhere.
723-        return quote(uri, safe=safe_without_percent)
724-
725-
726-def address_in_network(ip: str, net: str) -> bool:
727-    """This function allows you to check if an IP belongs to a network subnet
728-
729-    Example: returns True if ip = 192.168.1.1 and net = 192.168.1.0/24
730-             returns False if ip = 192.168.1.1 and net = 192.168.100.0/24
731-
732-    :rtype: bool
733-    """
734-    ipaddr = struct.unpack("=L", socket.inet_aton(ip))[0]
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
import requests
from urllib.parse import urlunparse
print(requests.utils.requote_uri(urlunparse(('http','example.com:0','/x','','',''))))
"
http://example.com:0/x
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 380,560p src/requests/adapters.py
# Make headers case-insensitive.
        response.headers = CaseInsensitiveDict(getattr(resp, "headers", {}))

        # Set encoding.
        response.encoding = get_encoding_from_headers(response.headers)
        response.raw = resp
        response.reason = response.raw.reason

        if isinstance(req.url, bytes):
            response.url = req.url.decode("utf-8")
        else:
            response.url = req.url

        # Add new cookies from the server.
        extract_cookies_to_jar(response.cookies, req, resp)

        # Give the Response some context.
        response.request = req
        response.connection = self

        return response

    def build_connection_pool_key_attributes(
        self, request: PreparedRequest, verify: _t.VerifyType, cert: _t.CertType = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Build the PoolKey attributes used by urllib3 to return a connection.

        This looks at the PreparedRequest, the user-specified verify value,
        and the value of the cert parameter to determine what PoolKey values
        to use to select a connection from a given urllib3 Connection Pool.

        The SSL related pool key arguments are not consistently set. As of
        this writing, use the following to determine what keys may be in that
        dictionary:

        * If ``verify`` is ``True``, ``"ssl_context"`` will be set and will be the
          default Requests SSL Context
        * If ``verify`` is ``False``, ``"ssl_context"`` will not be set but
          ``"cert_reqs"`` will be set
        * If ``verify`` is a string, (i.e., it is a user-specified trust bundle)
          ``"ca_certs"`` will be set if the string is not a directory recognized
          by :py:func:`os.path.isdir`, otherwise ``"ca_cert_dir"`` will be
          set.
        * If ``"cert"`` is specified, ``"cert_file"`` will always be set. If
          ``"cert"`` is a tuple with a second item, ``"key_file"`` will also
          be present

        To override these settings, one may subclass this class, call this
        method and use the above logic to change parameters as desired. For
        example, if one wishes to use a custom :py:class:`ssl.SSLContext` one
        must both set ``"ssl_context"`` and based on what else they require,
        alter the other keys to ensure the desired behaviour.

        :param request:
            The PreparedRequest being sent over the connection.
        :type request:
            :class:`~requests.models.PreparedRequest`
        :param verify:
            Either a boolean, in which case it controls whether
            we verify the server's TLS certificate, or a string, in which case it
            must be a path to a CA bundle to use.
        :param cert:
            (optional) Any user-provided SSL certificate for client
            authentication (a.k.a., mTLS). This may be a string (i.e., just
            the path to a file which holds both certificate and key) or a
            tuple of length 2 with the certificate file path and key file
            path.
        :returns:
            A tuple of two dictionaries. The first is the "host parameters"
            portion of the Pool Key including scheme, hostname, and port. The
            second is a dictionary of SSLContext related parameters.
        """
        return _urllib3_request_context(request, verify, cert, self.poolmanager)

    def get_connection_with_tls_context(
        self,
        request: PreparedRequest,
        verify: _t.VerifyType,
        proxies: dict[str, str] | None = None,
        cert: _t.CertType = None,
    ) -> HTTPConnectionPool:
        """Returns a urllib3 connection for the given request and TLS settings.
        This should not be called from user code, and is only exposed for use
        when subclassing the :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param request:
            The :class:`PreparedRequest <PreparedRequest>` object to be sent
            over the connection.
        :param verify:
            Either a boolean, in which case it controls whether we verify the
            server's TLS certificate, or a string, in which case it must be a
            path to a CA bundle to use.
        :param proxies:
            (optional) The proxies dictionary to apply to the request.
        :param cert:
            (optional) Any user-provided SSL certificate to be used for client
            authentication (a.k.a., mTLS).
        :rtype:
            urllib3.HTTPConnectionPool
        """
        assert _is_prepared(request)

        proxy = select_proxy(request.url, proxies)
        try:
            host_params, pool_kwargs = self.build_connection_pool_key_attributes(
                request,
                verify,
                cert,
            )
        except ValueError as e:
            raise InvalidURL(e, request=request)
        if proxy:
            proxy = prepend_scheme_if_needed(proxy, "http")
            proxy_url = parse_url(proxy)
            if not proxy_url.host:
                raise InvalidProxyURL(
                    "Please check proxy URL. It is malformed "
                    "and could be missing the host."
                )
            proxy_manager = self.proxy_manager_for(proxy)
            conn = proxy_manager.connection_from_host(
                **host_params, pool_kwargs=pool_kwargs
            )
        else:
            # Only scheme should be lower case
            conn = self.poolmanager.connection_from_host(
                **host_params, pool_kwargs=pool_kwargs
            )

        return conn

    def get_connection(
        self, url: str, proxies: dict[str, str] | None = None
    ) -> HTTPConnectionPool:
        """DEPRECATED: Users should move to `get_connection_with_tls_context`
        for all subclasses of HTTPAdapter using Requests>=2.32.2.

        Returns a urllib3 connection for the given URL. This should not be
        called from user code, and is only exposed for use when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param url: The URL to connect to.
        :param proxies: (optional) A Requests-style dictionary of proxies used on this request.
        :rtype: urllib3.HTTPConnectionPool
        """
        warnings.warn(
            (
                "`get_connection` has been deprecated in favor of "
                "`get_connection_with_tls_context`. Custom HTTPAdapter subclasses "
                "will need to migrate for Requests>=2.32.2. Please see "
                "https://github.com/psf/requests/pull/6710 for more details."
            ),
            DeprecationWarning,
        )
        proxy = select_proxy(url, proxies)

        if proxy:
            proxy = prepend_scheme_if_needed(proxy, "http")
            proxy_url = parse_url(proxy)
            if not proxy_url.host:
                raise InvalidProxyURL(
                    "Please check proxy URL. It is malformed "
                    "and could be missing the host."
                )
            proxy_manager = self.proxy_manager_for(proxy)
            conn = proxy_manager.connection_from_url(url)
        else:
            # Only scheme should be lower case
            parsed = urlparse(url)
            url = parsed.geturl()
            conn = self.poolmanager.connection_from_url(url)

        return conn

    def close(self) -> None:
        """Disposes of any internal state.

        Currently, this closes the PoolManager and any active ProxyManager,
        which closes any pooled connections.
        """
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
from urllib3.util import parse_url
from urllib.parse import urlparse
import requests
for u in ['http://proxy.example.com:0','http://127.0.0.1:0/x','http://[::1]:0/x']:
    p = parse_url(u)
    print(u, p, p.port, urlparse(u), urlparse(u).port)
print(requests.utils.prepend_scheme_if_needed('proxy.example.com:0','http'))
print(requests.utils.prepend_scheme_if_needed('http://proxy.example.com:0','http'))
"
http://proxy.example.com:0 http://proxy.example.com:0 0 ParseResult(scheme='http', netloc='proxy.example.com:0', path='', params='', query='', fragment='') 0
http://127.0.0.1:0/x http://127.0.0.1:0/x 0 ParseResult(scheme='http', netloc='127.0.0.1:0', path='/x', params='', query='', fragment='') 0
http://[::1]:0/x http://[::1]:0/x 0 ParseResult(scheme='http', netloc='[::1]:0', path='/x', params='', query='', fragment='') 0
http://proxy.example.com:0
http://proxy.example.com:0
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 536,546p src/requests/models.py
# Carefully reconstruct the network location
        netloc = auth or ""
        if netloc:
            netloc += "@"
        netloc += host
        if port:
            netloc += f":{port}"

        # Bare domains aren't valid URLs.
        if not path:
            path = "/"
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q tests/test_requests.py::TestPreparingURLs -q 2>&1 | tail -5
tests/test_requests.py::TestPreparingURLs::test_different_connection_pool_for_mtls_settings
  <workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py:1119: InsecureRequestWarning: Unverified HTTPS request is being made to host 'localhost'. Adding certificate verification is strongly advised. See: https://urllib3.readthedocs.io/en/latest/advanced-usage.html#tls-warnings
    warnings.warn(

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
> build · [model]/[model]
[0m← [0mEdit input/requests/tests/test_requests.py
Index: input/requests/tests/test_requests.py
===================================================================
--- input/requests/tests/test_requests.py
+++ input/requests/tests/test_requests.py
@@ -2801,8 +2801,24 @@
         p = r.prepare()
         assert normalize_percent_encode(p.url) == expected
 
     @pytest.mark.parametrize(
+        "url,expected",
+        (
+            ("http://example.com:0/x", "http://example.com:0/x"),
+            ("https://example.com:0/x", "https://example.com:0/x"),
+            ("http://example.com:0", "http://example.com:0/"),
+            ("http://user:pass@example.com:0/x", "http://user:pass@example.com:0/x"),
+            ("http://[::1]:0/x", "http://[::1]:0/x"),
+        ),
+    )
+    def test_preparing_url_port_zero(self, url, expected):
+        # An explicit port 0 must not be dropped (see issue #7657)
+        r = requests.Request("GET", url=url)
+        p = r.prepare()
+        assert p.url == expected
+
+    @pytest.mark.parametrize(
         "url",
         (
             b"http://*.google.com",
             b"http://*",

> build · [model]/[model]
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero 2>&1 | tail -40
E         
E         - http://user:pass@example.com:0/x
E         ?                             --
E         + http://user:pass@example.com/x

tests/test_requests.py:2818: AssertionError
_ TestPreparingURLs.test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x] _

self = <tests.test_requests.TestPreparingURLs object at 0x105b99f10>
url = 'http://[::1]:0/x', expected = 'http://[::1]:0/x'

    @pytest.mark.parametrize(
        "url,expected",
        (
            ("http://example.com:0/x", "http://example.com:0/x"),
            ("https://example.com:0/x", "https://example.com:0/x"),
            ("http://example.com:0", "http://example.com:0/"),
            ("http://user:pass@example.com:0/x", "http://user:pass@example.com:0/x"),
            ("http://[::1]:0/x", "http://[::1]:0/x"),
        ),
    )
    def test_preparing_url_port_zero(self, url, expected):
        # An explicit port 0 must not be dropped (see issue #7657)
        r = requests.Request("GET", url=url)
        p = r.prepare()
>       assert p.url == expected
E       AssertionError: assert 'http://[::1]/x' == 'http://[::1]:0/x'
E         
E         - http://[::1]:0/x
E         ?             --
E         + http://[::1]/x

tests/test_requests.py:2818: AssertionError
=========================== short test summary info ============================
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0/x-http://example.com:0/x]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[https://example.com:0/x-https://example.com:0/x]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0-http://example.com:0/]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://user:pass@example.com:0/x-http://user:pass@example.com:0/x]
FAILED tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x]
5 failed in 0.35s
> build · [model]/[model]
[0m← [0mEdit input/requests/src/requests/models.py
Index: input/requests/src/requests/models.py
===================================================================
--- input/requests/src/requests/models.py
+++ input/requests/src/requests/models.py
@@ -537,9 +537,9 @@
         netloc = auth or ""
         if netloc:
             netloc += "@"
         netloc += host
-        if port:
+        if port is not None:
             netloc += f":{port}"
 
         # Bare domains aren't valid URLs.
         if not path:

> build · [model]/[model]
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
import requests
for u in ['http://example.com:0/x','http://example.com/x','http://example.com:80/x','http://example.com:/x','http://example.com:99999/x','http://user:pass@example.com:0/x','http://[::1]:0/x','http://[::1]/x']:
    try:
        print(u, '->', requests.Request('GET', u).prepare().url)
    except Exception as e:
        print(u, type(e).__name__, e)
"
http://example.com:0/x -> http://example.com:0/x
http://example.com/x -> http://example.com/x
http://example.com:80/x -> http://example.com:80/x
http://example.com:/x -> http://example.com/x
http://example.com:99999/x InvalidURL Failed to parse: http://example.com:99999/x
http://user:pass@example.com:0/x -> http://user:pass@example.com:0/x
http://[::1]:0/x -> http://[::1]:0/x
http://[::1]/x -> http://[::1]/x
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero 2>&1 | tail -10
[2026-12-26 16:40:03,663] WARNING in core: flasgger is not installed; serving the static landing page at / and skipping the Swagger UI and /spec.json.
.....                                                                    [100%]
5 passed in 0.02s
> build · [model]/[model]
[0m$ [0mcd input/requests && grep -rn "netloc\|hostname\|\.port" src/requests/*.py | grep -v "^\s*#"
src/requests/adapters.py:95:    port = parsed_request_url.port
src/requests/adapters.py:116:        "host": parsed_request_url.hostname,
src/requests/adapters.py:450:            portion of the Pool Key including scheme, hostname, and port. The
src/requests/cookies.py:55:        return urlparse(self._r.url).netloc
src/requests/models.py:524:        # In general, we want to try IDNA encoding the hostname if the string contains
src/requests/models.py:527:        # it doesn't start with a wildcard (*), before allowing the unencoded hostname.
src/requests/models.py:537:        netloc = auth or ""
src/requests/models.py:538:        if netloc:
src/requests/models.py:539:            netloc += "@"
src/requests/models.py:540:        netloc += host
src/requests/models.py:542:            netloc += f":{port}"
src/requests/models.py:562:        url = requote_uri(urlunparse((scheme, netloc, path, "", query, fragment)))
src/requests/sessions.py:158:        if old_parsed.hostname != new_parsed.hostname:
src/requests/sessions.py:166:            and old_parsed.port in (80, None)
src/requests/sessions.py:168:            and new_parsed.port in (443, None)
src/requests/sessions.py:173:        changed_port = old_parsed.port != new_parsed.port
src/requests/sessions.py:178:            and old_parsed.port in default_port
src/requests/sessions.py:179:            and new_parsed.port in default_port
src/requests/sessions.py:240:            if not parsed.netloc:
src/requests/sessions.py:472:        #: presented by the server, and will ignore hostname mismatches and/or
src/requests/sessions.py:602:            hostname to the URL of the proxy.
src/requests/sessions.py:611:            the server, and will ignore hostname mismatches and/or expired
src/requests/utils.py:261:        host = ri.hostname
src/requests/utils.py:828:    hostname = parsed.hostname
src/requests/utils.py:830:    if hostname is None:
src/requests/utils.py:831:        # URLs don't always have hostnames, e.g. file:/// urls.
src/requests/utils.py:836:        # the end of the hostname, both with and without the port.
src/requests/utils.py:839:        if is_ipv4_address(hostname):
src/requests/utils.py:842:                    if address_in_network(hostname, proxy_ip):
src/requests/utils.py:844:                elif hostname == proxy_ip:
src/requests/utils.py:849:            host_with_port = hostname
src/requests/utils.py:850:            if parsed.port:
src/requests/utils.py:851:                host_with_port += f":{parsed.port}"
src/requests/utils.py:855:                if hostname == host or host_with_port == host:
src/requests/utils.py:858:                if hostname.endswith(host) or host_with_port.endswith(host):
src/requests/utils.py:863:            bypass = proxy_bypass(hostname)
src/requests/utils.py:893:    if urlparts.hostname is None:
src/requests/utils.py:897:        urlparts.scheme + "://" + urlparts.hostname,
src/requests/utils.py:899:        "all://" + urlparts.hostname,
src/requests/utils.py:1049:    # A defect in urlparse determines that there isn't a netloc present in some
src/requests/utils.py:1051:    # netloc and path. Due to a lack of tests on the original defect, this is
src/requests/utils.py:1053:    netloc = parsed.netloc
src/requests/utils.py:1054:    if not netloc:
src/requests/utils.py:1055:        netloc, path = path, netloc
src/requests/utils.py:1058:        # parse_url doesn't provide the netloc with auth
src/requests/utils.py:1060:        netloc = cast(str, netloc)
src/requests/utils.py:1061:        netloc = "@".join([auth, netloc])
src/requests/utils.py:1067:    return urlunparse((scheme, netloc, path, "", query, fragment))
src/requests/utils.py:1128:    scheme, netloc, path, params, query, _fragment = urlparse(url)
src/requests/utils.py:1131:    if not netloc:
src/requests/utils.py:1132:        netloc, path = path, netloc
src/requests/utils.py:1134:    netloc = netloc.rsplit("@", 1)[-1]
src/requests/utils.py:1136:    return urlunparse((scheme, netloc, path, params, query, ""))
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q 2>&1 | tail -15
tests/test_requests.py::TestPreparingURLs::test_different_connection_pool_for_mtls_settings
  <workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py:1119: InsecureRequestWarning: Unverified HTTPS request is being made to host 'localhost'. Adding certificate verification is strongly advised. See: https://urllib3.readthedocs.io/en/latest/advanced-usage.html#tls-warnings
    warnings.warn(

tests/test_utils.py::TestContentEncodingDetection::test_none
tests/test_utils.py::TestContentEncodingDetection::test_pragmas[<meta charset="UTF-8">]
tests/test_utils.py::TestContentEncodingDetection::test_pragmas[<meta http-equiv="Content-type" content="text/html;charset=UTF-8">]
tests/test_utils.py::TestContentEncodingDetection::test_pragmas[<meta http-equiv="Content-type" content="text/html;charset=UTF-8" />]
tests/test_utils.py::TestContentEncodingDetection::test_pragmas[<?xml version="1.0" encoding="UTF-8"?>]
tests/test_utils.py::TestContentEncodingDetection::test_precedence
  /private<workspace>/workdir/input/requests/src/requests/utils.py:527: DeprecationWarning: In requests 3.0, get_encodings_from_content will be removed. For more information, please see the discussion on issue #2266. (This warning should only appear once.)
    warnings.warn(

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
624 passed, 15 skipped, 1 xfailed, 18 warnings in 73.33s (0:01:13)
> build · [model]/[model]
[0m$ [0mcd input/requests && grep -n "def connection_from_host\|port = port or\|default_port\|port_by_scheme" ~/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py ~/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py | head -30
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py:18:    port_by_scheme,
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py:303:    def connection_from_host(
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py:314:        ``urllib3.connectionpool.port_by_scheme``. If ``pool_kwargs`` is
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py:326:            port = port_by_scheme.get(request_context["scheme"].lower(), 80)
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py:630:            port = port_by_scheme.get(proxy.scheme, 80)
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/poolmanager.py:648:    def connection_from_host(
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py:26:from .connection import port_by_scheme as port_by_scheme
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py:1153:        port = port_by_scheme.get(scheme, 80)
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py:1205:        url_port = port_by_scheme.get(url_scheme)
<workspace>/home/.cache/savant-bakeoff/requests-venv/lib/python3.13/site-packages/urllib3/connectionpool.py:1206:    elif port is None and url_port == port_by_scheme.get(url_scheme):
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
import requests
from requests.adapters import HTTPAdapter
s = requests.Session()
a = HTTPAdapter()
req = requests.Request('GET', 'http://example.com:0/x').prepare()
print('prepared url:', req.url)
print('pool key attrs:', a.build_connection_pool_key_attributes(req, True, None))
pool = a.get_connection_with_tls_context(req, True)
print('pool:', pool, 'pool.port:', pool.port, 'pool.host:', pool.host)
print('get_connection (deprecated) port:', a.poolmanager.connection_from_url(req.url).port)
req2 = requests.Request('GET', 'http://example.com/x').prepare()
print('no-port pool.port:', a.get_connection_with_tls_context(req2, True).port)
try:
    s.send(requests.Request('GET', 'http://127.0.0.1:0/x').prepare(), timeout=2)
except Exception as e:
    print('connect error:', type(e).__name__, str(e)[:200])
"
prepared url: http://example.com:0/x
pool key attrs: ({'scheme': 'http', 'host': 'example.com', 'port': 0}, {'cert_reqs': 'CERT_REQUIRED'})
pool: HTTPConnectionPool(host='example.com', port=0) pool.port: 0 pool.host: example.com
get_connection (deprecated) port: 0
no-port pool.port: 80
connect error: ConnectionError HTTPConnectionPool(host='127.0.0.1', port=0): Max retries exceeded with url: /x (Caused by NewConnectionError("HTTPConnection(host='127.0.0.1', port=0): Failed to establish a new connection: [Errno 49
> build · [model]/[model]
[0m$ [0mcd input/requests && ls ~/.cache/savant-bakeoff/requests-venv/bin | grep -Ei "ruff|black|flake|mypy|pre-commit" ; grep -n "line-length\|\[tool.ruff\]\|\[tool.black\]" pyproject.toml
86:[tool.ruff]
[0m$ [0mcd input/requests && git diff && git status --short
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
index 8bcb81d8..d33cf80b 100644
--- a/tests/test_requests.py
+++ b/tests/test_requests.py
@@ -2801,6 +2801,22 @@ class TestPreparingURLs:
         p = r.prepare()
         assert normalize_percent_encode(p.url) == expected
 
+    @pytest.mark.parametrize(
+        "url,expected",
+        (
+            ("http://example.com:0/x", "http://example.com:0/x"),
+            ("https://example.com:0/x", "https://example.com:0/x"),
+            ("http://example.com:0", "http://example.com:0/"),
+            ("http://user:pass@example.com:0/x", "http://user:pass@example.com:0/x"),
+            ("http://[::1]:0/x", "http://[::1]:0/x"),
+        ),
+    )
+    def test_preparing_url_port_zero(self, url, expected):
+        # An explicit port 0 must not be dropped (see issue #7657)
+        r = requests.Request("GET", url=url)
+        p = r.prepare()
+        assert p.url == expected
+
     @pytest.mark.parametrize(
         "url",
         (
 M src/requests/models.py
 M tests/test_requests.py
> build · [model]/[model]
[0m$ [0mcd input/requests && sed -n 80,110p pyproject.toml && awk 'NR>=2804 && NR<=2820 {print length($0)": "$0}' tests/test_requests.py
[tool.setuptools.dynamic]
version = {attr = "requests.__version__.__version__"}

[tool.setuptools.packages.find]
where = ["src"]

[tool.ruff]
target-version = "py310"
src = ["src/requests", "tests"]
exclude = ["docs/", "ext/"]

[tool.ruff.lint]
select = [
    "E",      # pycodestyle errors
    "W",      # pycodestyle warnings
    "F",      # pyflakes
    "I",      # isort
    "UP",     # pyupgrade
    "T10",    # flake8-debugger (replaces debug-statements hook)
]
ignore = ["E203", "E501", "UP031"]
per-file-ignores = {"src/requests/__init__.py" = ["E402", "F401"], "src/requests/compat.py" = ["E402", "F401"], "tests/compat.py" = ["F401"]}

[tool.ruff.lint.isort]
known-first-party = ["requests"]

[tool.ruff.format]
# Use black-compatible formatting
quote-style = "double"
indent-style = "space"

29:     @pytest.mark.parametrize(
23:         "url,expected",
9:         (
65:             ("http://example.com:0/x", "http://example.com:0/x"),
67:             ("https://example.com:0/x", "https://example.com:0/x"),
62:             ("http://example.com:0", "http://example.com:0/"),
85:             ("http://user:pass@example.com:0/x", "http://user:pass@example.com:0/x"),
53:             ("http://[::1]:0/x", "http://[::1]:0/x"),
10:         ),
5:     )
58:     def test_preparing_url_port_zero(self, url, expected):
66:         # An explicit port 0 must not be dropped (see issue #7657)
44:         r = requests.Request("GET", url=url)
23:         p = r.prepare()
32:         assert p.url == expected
0: 
29:     @pytest.mark.parametrize(
> build · [model]/[model]
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -v tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero 2>&1 | grep -E "PASSED|FAILED|passed|failed|ERROR"
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0/x-http://example.com:0/x] PASSED [ 20%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[https://example.com:0/x-https://example.com:0/x] PASSED [ 40%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://example.com:0-http://example.com:0/] PASSED [ 60%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://user:pass@example.com:0/x-http://user:pass@example.com:0/x] PASSED [ 80%]
tests/test_requests.py::TestPreparingURLs::test_preparing_url_port_zero[http://[::1]:0/x-http://[::1]:0/x] PASSED [100%]
============================== 5 passed in 0.03s ===============================
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -m pytest -q 2>&1 | grep -E "passed|failed|error" | tail -3
/private<workspace>/workdir/input/requests/src/requests/auth.py:45: DeprecationWarning: Non-string usernames will no longer be supported in Requests 3.0.0. Please convert the object you've passed in (None) to a string or bytes object in the near future to avoid problems.
  /private<workspace>/workdir/input/requests/src/requests/auth.py:55: DeprecationWarning: Non-string passwords will no longer be supported in Requests 3.0.0. Please convert the object you've passed in (<class 'NoneType'>) to a string or bytes object in the near future to avoid problems.
624 passed, 15 skipped, 1 xfailed, 18 warnings in 73.18s (0:01:13)
> build · [model]/[model]
[0m$ [0mcd input/requests && PYTHONPATH=src ~/.cache/savant-bakeoff/requests-venv/bin/python -c "
import requests
print(requests.Request('GET', 'http://example.com:0/x').prepare().url)
print(requests.Request('GET', 'http://example.com/x').prepare().url)
print(requests.Request('GET', 'http://example.com:/x').prepare().url)
try:
    requests.Request('GET', 'http://example.com:99999/x').prepare()
except Exception as e:
    print(type(e).__name__, e)
"
http://example.com:0/x
http://example.com/x
http://example.com/x
InvalidURL Failed to parse: http://example.com:99999/x
> build · [model]/[model]

[46 model-identifying string(s) redacted as [model]; raw output is in sealed/]

[20 temporary workspace path string(s) redacted as <workspace>; raw output is in sealed/]
