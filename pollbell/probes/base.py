from typing import Dict, NamedTuple, Optional, Union

Detail = Optional[Union[int, str]]  # int: how many are left; str: any short note; None: nothing to add
MAX_ITEMS = 50
MAX_LABEL = 200


class Observation(NamedTuple):
    """What one request saw.

    items: the things that are there right now, e.g. {"14:15": None}, {"Site A012": None},
           {"89.00": None}. "new" triggers ring when a label appears that was not there before;
           "change" triggers ring when the items differ from last time.
    total: optional context, e.g. how many tour times exist that day (shown as "13 checked").
    """
    items: Dict[str, Detail]
    total: Optional[int] = None


def observation(items, total=None):
    """Build an Observation with labels as short strings and a bounded number of items."""
    out = {}
    for label, detail in items:
        label = str(label)[:MAX_LABEL]
        if label not in out:
            out[label] = detail
        if len(out) >= MAX_ITEMS:
            break
    return Observation(out, total)
