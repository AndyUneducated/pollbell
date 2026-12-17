# Writing a probe

Try the generic `http` probe first: with `regex`, `json` and a condition it covers most
public pages and JSON APIs without any code. Write a probe when a site needs real logic,
for example combining several fields, reading a month at once, or knowing what an odd
field means.

A probe sends one request and turns the answer into **items**. Scheduling, triggers,
notifications, rate limiting, the log and the page are shared.

## The interface

Create `pollbell/probes/<name>.py`:

```python
"""One line on what site this is, and what each param means."""
from ..net import get_json
from ._params import require, slug
from .base import observation

NAME = "mysite"          # the "probe" value in configs
NEEDS_DATE = True        # True: watches must list dates; observe() always gets a date


def validate(params):
    """Check and normalise params. Raise ValueError with a clear message."""
    return {"venue": slug(params, "venue"), "party": require(params, "party", int, 2)}


def observe(params, day):
    """Return what is there right now. day is a date, or None for undated watches."""
    data = get_json(f"https://api.mysite.example/venues/{params['venue']}/{day:%Y-%m-%d}")
    slots = data["slots"]                       # index, don't .get(): fail loudly
    return observation([(s["time"], s.get("left")) for s in slots if s["available"]],
                       total=len(slots))


def link(params, day):
    return f"https://mysite.example/{params['venue']}?date={day:%Y-%m-%d}"


def site(params):
    return "api.mysite.example"                # used to skip a rate-limiting site for a round


def new_round():                               # optional: clear per-round caches
    pass
```

Then add it to `REGISTRY` in `pollbell/probes/__init__.py`.

`observation(items, total)` takes `(label, detail)` pairs. The label is what the user
sees and what triggers compare; the detail is `None`, an int ("N left") or a short
string. Labels are cut to 200 characters and items to 50.

## Rules

1. **Public data only.** Use what the site's own pages load for any visitor. No accounts,
   cookies, keys lifted from someone else's app, or paid APIs used against their terms.
2. **Never bypass protections.** A CAPTCHA, a Cloudflare challenge or bot detection means
   the site is not supported. Do not fake browsers or rotate IP addresses.
3. **Fail loudly.** If the answer does not look as expected, raise. A wrong "nothing found"
   is worse than an error: errors are logged and, after 3 rounds, notified.
4. **Use `pollbell.net`.** `request` / `get_json` set the User-Agent and timeout, reject
   answers over 10 MB, and turn HTTP 403/429 into `RateLimited` so pollbell backs off.
5. **One request per target at most.** If an API returns a whole month, cache it for the
   round and clear the cache in `new_round()`, as `recgov.py` does.
6. **Write the site's quirks down** in comments, e.g. "`dd` is seats booked, not left".

## Testing

Save a small, trimmed real answer in `tests/fixtures/` (remove anything personal), patch
`get_json` and assert on the observation; see `tests/test_probes.py`. Then run it live:

```bash
python3 -m pollbell check my-config.json
```
