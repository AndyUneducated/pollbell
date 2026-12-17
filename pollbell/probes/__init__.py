"""Probes send one request and describe what they saw as an Observation.

A probe is a module with:

    NAME: str                                      # the "probe" value in configs
    NEEDS_DATE: bool                               # True: the watch must list dates
    validate(params) -> dict                       # check and normalise params (raise ValueError)
    observe(params, day) -> Observation            # day is a date, or None for undated watches
    link(params, day) -> str | None                # page to open when it rings
    site(params) -> str                            # host name, for per-site rate limiting
    new_round() -> None                            # optional: drop per-round caches

observe() may raise pollbell.net.RateLimited (the monitor slows down and skips that site for
the rest of the round) or any other exception (logged; the next round retries).
See docs/writing-a-probe.md.
"""
from . import fareharbor, http, nativeamericantours, recgov
from .base import Observation, observation  # noqa: F401  (re-exported)

REGISTRY = {m.NAME: m for m in (http, fareharbor, nativeamericantours, recgov)}


def get(name):
    try:
        return REGISTRY[name]
    except (KeyError, TypeError):
        raise ValueError(f"unknown probe {name!r}; known: {', '.join(sorted(REGISTRY))}") from None
