"""Recreation.gov campgrounds (US national parks, forests, lakes...).

params:
  campground  the number in https://www.recreation.gov/camping/campgrounds/<id>
  nights      optional, default 1: a site counts only if free for this many nights in a row
              starting on the watched date (1-14)
  sites       optional list of site names, e.g. ["A012", "A014"]
  loops       optional list of loop names
Items observed: campsite names free for the whole stay.
"""
import threading
from datetime import timedelta

from ..net import get_json
from ._params import require
from .base import observation

NAME = "recgov"
NEEDS_DATE = True
API = "https://www.recreation.gov/api/camps/availability/campground"
_cache, _lock = {}, threading.Lock()  # (campground, month) -> campsites, for one round


def validate(params):
    out = {"campground": require(params, "campground", int), "nights": require(params, "nights", int, 1)}
    if not 1 <= out["nights"] <= 14:
        raise ValueError("param 'nights' must be between 1 and 14")
    for key in ("sites", "loops"):
        value = params.get(key) or []
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"param {key!r} must be a list of strings")
        out[key] = value
    return out


def new_round():
    """Called at the start of each round: one request per month per round, never stale data."""
    with _lock:
        _cache.clear()


def _month(campground, first_day):
    key = (campground, first_day)
    with _lock:
        if key in _cache:
            return _cache[key]
    data = get_json(f"{API}/{campground}/month?start_date={first_day:%Y-%m-01}T00%3A00%3A00.000Z")["campsites"]
    with _lock:
        _cache[key] = data
    return data


def observe(params, day):
    nights = [day + timedelta(n) for n in range(params["nights"])]
    status, info = {}, {}
    for first in sorted({d.replace(day=1) for d in nights}):
        for cid, s in _month(params["campground"], first).items():
            info[cid] = s
            status.setdefault(cid, {}).update(s["availabilities"])
    total, free = 0, []
    for cid, s in info.items():
        if (params["sites"] and s["site"] not in params["sites"]) or (params["loops"] and s["loop"] not in params["loops"]):
            continue
        total += 1
        if all(status[cid].get(f"{d:%Y-%m-%d}T00:00:00Z") == "Available" for d in nights):
            free.append((s["site"], None))
    return observation(sorted(free), total=total)


def link(params, day):
    return f"https://www.recreation.gov/camping/campgrounds/{params['campground']}"


def site(params):
    return "www.recreation.gov"
