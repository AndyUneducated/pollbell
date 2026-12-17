"""Small HTTP helpers shared by probes (standard library only)."""
import json
import urllib.error
import urllib.parse
import urllib.request

from . import __version__

USER_AGENT = f"pollbell/{__version__} (+https://github.com/AndyUneducated/pollbell)"
TIMEOUT = 30
MAX_BYTES = 10 * 1024 * 1024
RATE_LIMIT_CODES = (403, 429)


class RateLimited(Exception):
    """The site refused us (HTTP 403/429). The monitor slows down when it sees this."""

    def __init__(self, url, code):
        super().__init__(f"HTTP {code} from {host(url)}")
        self.url, self.code = url, code


class NotFound(Exception):
    """HTTP 404, with the response body so probes can tell "nothing that day" from a bad id."""

    def __init__(self, url, body):
        super().__init__(f"HTTP 404 from {host(url)}")
        self.url, self.body = url, body


def host(url):
    return urllib.parse.urlsplit(url).hostname or url


def request(url, method="GET", headers=None, data=None, accept="application/json"):
    """Send a request and return the body as bytes. Raises on HTTP errors and on oversized bodies."""
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Accept": accept, "User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in RATE_LIMIT_CODES:
            raise RateLimited(url, e.code) from None
        if e.code == 404:
            raise NotFound(url, e.read(65536)) from None
        raise
    if len(body) > MAX_BYTES:  # never judge a cut-off page
        raise ValueError(f"response from {host(url)} is larger than {MAX_BYTES // 1048576} MB")
    return body


def get_json(url, headers=None):
    return json.loads(request(url, headers=headers))


def local_opener():
    """An opener that ignores http_proxy, for talking to our own 127.0.0.1 server."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))
