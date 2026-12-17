"""Generic HTTP probe: any URL, any method, then pick out what matters.

params:
  url          required; may contain {date} (watches with dates), formatted with date_format
  method       GET (default) or POST
  headers      optional {"Name": "value"}
  body         optional request body: a string, or an object sent as JSON ({date} works in strings)
  date_format  optional, default %Y-%m-%d

What counts as an item (pick at most one):
  regex        each distinct match is an item (group 1 if the pattern has a group)
  json         a path into a JSON response, e.g. "data.price", "items[0].stock", "products[*].name";
               each value found is an item. Narrow it with one of:
                 equals / not_equals / contains (text) / above / below (numbers)
  (neither)    the whole response is one item, a fingerprint of its content: use with
               trigger "change" to ring when the page changes at all

  allow_missing optional, default false: with json, a path that finds nothing is an error
               (so a renamed field cannot silently look like "nothing"); true allows it
  invert       optional, default false: the item is "nothing matched", so it rings when the
               pattern or value goes away (e.g. regex "Sold out")
  require      optional regex the response must contain to count as the real page; otherwise the
               round counts as an error. Use it with invert, so a maintenance page or a bot
               challenge cannot look like "Sold out disappeared"
  link         optional page to open when it rings; sent with notifications. Default: url, but
               only for GET without a query string (a query may contain a key)
"""
import hashlib
import json
import re
from datetime import date

from ..net import host, request
from ._params import http_url, require
from .base import observation

NAME = "http"
NEEDS_DATE = False
CONDITIONS = ("equals", "not_equals", "contains", "above", "below")
_TOKEN = re.compile(r"([^.\[\]]+)|\[(-?\d+|\*)\]")


def _path(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("param 'json' must be a path like data.items[0].price")
    tokens = []
    for part in text.split("."):
        pos, found = 0, False
        for m in _TOKEN.finditer(part):
            if m.start() != pos:
                break
            tokens.append(m.group(1) if m.group(1) is not None else
                          ("*" if m.group(2) == "*" else int(m.group(2))))
            pos, found = m.end(), True
        if not found or pos != len(part):
            raise ValueError(f"param 'json': cannot read path segment {part!r}")
    return tokens


def validate(params):
    out = {"url": http_url(params, "url"),
           "method": require(params, "method", str, "GET").upper(),
           "headers": params.get("headers", {}),
           "body": params.get("body"),
           "date_format": require(params, "date_format", str, "%Y-%m-%d"),
           "invert": require(params, "invert", bool, False),
           "allow_missing": require(params, "allow_missing", bool, False)}
    try:
        date(2000, 1, 1).strftime(out["date_format"])
    except (ValueError, TypeError):
        raise ValueError("param 'date_format' is not a valid strftime format") from None
    if out["method"] not in ("GET", "POST"):
        raise ValueError("param 'method' must be GET or POST")
    if not isinstance(out["headers"], dict) or not all(
            isinstance(k, str) and isinstance(v, str) and not any(c in k + v for c in "\r\n")
            for k, v in out["headers"].items()):
        raise ValueError("param 'headers' must map names to single-line strings")
    if out["body"] is not None and not isinstance(out["body"], (str, dict, list)):
        raise ValueError("param 'body' must be a string or a JSON object")
    if "regex" in params and "json" in params:
        raise ValueError("use either 'regex' or 'json', not both")
    for key in ("regex", "require"):
        if key in params:
            try:
                out[key] = re.compile(require(params, key, str))
            except re.error as e:
                raise ValueError(f"param {key!r} is not a valid regex: {e}") from None
    if "json" in params:
        out["json"] = _path(params["json"])
    conditions = [c for c in CONDITIONS if c in params]
    if conditions and "json" not in params:
        raise ValueError(f"{conditions[0]!r} only works together with 'json'")
    if len(conditions) > 1:
        raise ValueError("use at most one of " + ", ".join(CONDITIONS))
    if conditions:
        out["condition"] = (conditions[0], params[conditions[0]])
        if conditions[0] in ("above", "below") and (
                not isinstance(params[conditions[0]], (int, float)) or isinstance(params[conditions[0]], bool)):
            raise ValueError(f"param {conditions[0]!r} must be a number")
    # Only a plain GET URL is a page to open. A query string may hold a key, and the link is
    # sent to ntfy and webhooks, so it needs an explicit "link" then.
    default_link = out["url"] if out["method"] == "GET" and "?" not in out["url"] else None
    out["link"] = http_url(params, "link") if "link" in params else default_link
    return out


def _fill(value, params, day):
    if day is None:
        return value
    if isinstance(value, str):
        return value.replace("{date}", day.strftime(params["date_format"]))
    if isinstance(value, dict):
        return {k: _fill(v, params, day) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, params, day) for v in value]
    return value


def _walk(value, tokens):
    if not tokens:
        yield value
        return
    head, rest = tokens[0], tokens[1:]
    if head == "*":
        children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
        for child in children:
            yield from _walk(child, rest)
    elif isinstance(head, int):
        if isinstance(value, list) and -len(value) <= head < len(value):
            yield from _walk(value[head], rest)
    elif isinstance(value, dict) and head in value:
        yield from _walk(value[head], rest)


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _keep(value, condition):
    if condition is None:
        return value is not None
    kind, target = condition
    if kind == "equals":
        return value == target or (_number(value) is not None and _number(value) == _number(target))
    if kind == "not_equals":
        return not _keep(value, ("equals", target))
    if kind == "contains":
        return str(target) in (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    number = _number(value)
    return number is not None and (number > target if kind == "above" else number < target)


def _label(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def observe(params, day):
    body = _fill(params["body"], params, day)
    headers = dict(params["headers"])
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, str):
        body = body.encode()
    raw = request(_fill(params["url"], params, day), params["method"], headers, body, accept="*/*")
    text = raw.decode("utf-8", "replace")
    if "require" in params and not params["require"].search(text):
        raise ValueError(f"response from {host(params['url'])} does not contain the 'require' pattern; "
                         "maybe an error page or a bot check")
    if "regex" in params:
        items = [(m.group(1) if params["regex"].groups else m.group(0)) for m in params["regex"].finditer(text)]
    elif "json" in params:
        values = list(_walk(json.loads(text), params["json"]))
        if not values and not params["allow_missing"]:  # a renamed field must not look like "nothing"
            raise ValueError(f"JSON path found nothing in the response from {host(params['url'])}")
        items = [_label(v) for v in values if _keep(v, params.get("condition"))]
    else:
        items = ["content " + hashlib.sha256(raw).hexdigest()[:12]]
    if params["invert"]:
        items = [] if items else ["(no match)"]
    return observation([(i, None) for i in items])


def link(params, day):
    return _fill(params["link"], params, day) if params["link"] else None


def site(params):
    return host(params["url"])
