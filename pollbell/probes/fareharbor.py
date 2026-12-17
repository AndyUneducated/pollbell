"""FareHarbor: booking system used by thousands of tour and activity operators.

params: company (shortname) and item (number), both in the operator's booking link:
https://fareharbor.com/embeds/book/<company>/items/<item>/ . To list a company's items:
`python3 -m pollbell fareharbor-items <company>`.
Items observed: start times that can be booked that day.
"""
from ..net import get_json
from ._params import require, slug
from .base import observation

NAME = "fareharbor"
NEEDS_DATE = True
API = "https://fareharbor.com/api/v1/companies"


def validate(params):
    return {"company": slug(params, "company"), "item": require(params, "item", int)}


def list_items(company):
    return [(i["pk"], i["name"]) for i in get_json(f"{API}/{company}/items/")["items"]]


def observe(params, day):
    data = get_json(f"{API}/{params['company']}/items/{params['item']}/availabilities/date/"
                    f"{day:%Y-%m-%d}/?allow_grouped=yes&bookable_only=no")["availabilities"]
    # Only is_bookable is reliable: approximate_available_capacity reads 0 even for open slots.
    # Index (not .get) so that an API change fails loudly instead of looking "full".
    open_ = [(s["start_at"][11:16], None) for s in sorted(data, key=lambda s: s["start_at"]) if s["is_bookable"]]
    return observation(open_, total=len(data))


def link(params, day):
    return (f"https://fareharbor.com/embeds/book/{params['company']}/items/{params['item']}"
            f"/calendar/{day:%Y/%m}/?full-items=yes")


def site(params):
    return "fareharbor.com"
