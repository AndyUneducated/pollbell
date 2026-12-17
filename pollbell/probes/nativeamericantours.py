"""nativeamericantours.com booking platform (e.g. Ken's Tours at Lower Antelope Canyon).

params: operator (the subdomain, e.g. "kens"), package (tour id; for Ken's 1 = General,
2 = Deluxe), office (optional, default 1).
Items observed: start times with seats left, detail = seats left.
"""
from ..net import NotFound, get_json
from ._params import require, slug
from .base import observation

NAME = "nativeamericantours"
NEEDS_DATE = True


def validate(params):
    return {"operator": slug(params, "operator"), "package": require(params, "package", int),
            "office": require(params, "office", int, 1)}


def observe(params, day):
    url = (f"https://{params['operator']}.nativeamericantours.com/api/v2/tour-slot/"
           f"{day:%Y-%m-%d}/{params['package']}/0")
    try:
        slots = get_json(url)["Time"]
    except NotFound as e:
        if b"Slot Not Found" in e.body:
            return observation([], total=0)
        raise
    # "dd" is seats already booked, not seats left; the site itself shows seats - dd as "N left".
    # bookable_status stays "Open" when a slot is full, so it cannot be used on its own.
    left = {s["slot_time"][:5]: int(s["seats"]) - int(s["dd"])
            for s in slots if s["bookable_status"] == "Open"}
    return observation([(t, n) for t, n in sorted(left.items()) if n > 0], total=len(slots))


def link(params, day):
    return (f"https://book.nativeamericantours.com/?tid={params['operator']}&oid={params['office']}"
            f"&pid={params['package']}&date={day:%Y%m%d}")


def site(params):
    return f"{params['operator']}.nativeamericantours.com"
