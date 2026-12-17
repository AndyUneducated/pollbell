"""Helpers for validating probe params."""


def require(params, key, kind, default=None):
    if key not in params:
        if default is not None:
            return default
        raise ValueError(f"missing param {key!r}")
    value = params[key]
    if kind is int and isinstance(value, str) and value.isdigit():
        value = int(value)
    if not isinstance(value, kind) or isinstance(value, bool) is not (kind is bool):
        raise ValueError(f"param {key!r} must be {kind.__name__}")
    return value


def slug(params, key):
    value = require(params, key, str)
    if not value or not all(c.isalnum() or c in "-_" for c in value):
        raise ValueError(f"param {key!r} may only contain letters, digits, '-' and '_'")
    return value


def http_url(params, key, default=None):
    value = require(params, key, str, default)
    if not value.startswith(("https://", "http://")):
        raise ValueError(f"param {key!r} must start with http:// or https://")
    return value
