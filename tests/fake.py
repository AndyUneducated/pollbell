"""A fake probe the monitor tests can script."""
from pollbell.probes.base import observation

NAME = "fake"
NEEDS_DATE = False
script = {}   # day (or None) -> list of (label, detail), or an exception
calls = []
rounds = []


def validate(params):
    return params


def observe(params, day):
    calls.append(day)
    value = script.get(day, [])
    if isinstance(value, Exception):
        raise value
    return observation(value, total=2)


def link(params, day):
    return f"https://example.com/{day}"


def site(params):
    return params.get("site", "example.com")


def new_round():
    rounds.append(1)
