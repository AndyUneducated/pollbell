"""Load and validate a config (JSON). See README "Configuration"."""
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import List, Optional

from . import probes

MIN_INTERVAL = 1      # minutes; be polite to the sites you poll
MAX_RANGE_DAYS = 366
DEFAULT_PORT = 8765
TRIGGERS = ("new", "change")
WEBHOOK_FORMATS = ("json", "slack", "discord")


@dataclass
class Watch:
    id: str
    name: str
    probe: object
    params: dict
    dates: Optional[List[date]] = None   # None: one target, watched until stopped
    trigger: str = "new"
    notify: bool = True                   # push/desktop/webhooks when it triggers
    siren: bool = True                    # also ring the loud alarm


@dataclass
class Webhook:
    url: str
    format: str = "json"


@dataclass
class Config:
    name: str
    watches: List[Watch]
    interval: float = 5
    slow_interval: float = 10
    port: int = DEFAULT_PORT
    language: str = "en"
    ntfy_server: Optional[str] = "https://ntfy.sh"   # None: no phone push
    ntfy_topic: str = ""                              # empty: random, kept in the state file
    desktop: bool = True
    siren_seconds: int = 600
    webhooks: List[Webhook] = field(default_factory=list)
    path: Path = field(default=Path("config.json"))

    @property
    def last_date(self):
        """None if any watch has no dates (then it runs until stopped)."""
        if any(w.dates is None for w in self.watches):
            return None
        return max(d for w in self.watches for d in w.dates)


def parse_dates(value, where):
    """["2026-12-24", "2027-03-01..2027-03-05"] -> sorted unique dates."""
    if not isinstance(value, list) or not value:
        raise ValueError(f"{where}: 'dates' must be a non-empty list")
    out = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{where}: dates must be strings like 2026-12-24")
        try:
            if ".." in item:
                start, end = map(date.fromisoformat, item.split("..", 1))
                if not 0 <= (end - start).days < MAX_RANGE_DAYS:
                    raise ValueError
                out.update(start + timedelta(n) for n in range((end - start).days + 1))
            else:
                out.add(date.fromisoformat(item))
        except ValueError:
            raise ValueError(f"{where}: bad date {item!r} (use YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD)") from None
    return sorted(out)


def _number(raw, key, default, low, high):
    value = raw.get(key, default)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"'{key}' must be a number between {low} and {high}")
    return value


def _bool(raw, key, default, where=""):
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{where}'{key}' must be true or false")
    return value


def _watch(i, w, default_dates, seen):
    where = f"watches[{i}]"
    if not isinstance(w, dict):
        raise ValueError(f"{where} must be an object")
    wid = w.get("id", f"watch{i + 1}")
    if not isinstance(wid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", wid) or wid in seen:
        raise ValueError(f"{where}: 'id' must be unique and use only letters, digits, '-' and '_'")
    seen.add(wid)
    probe = probes.get(w.get("probe"))
    params = w.get("params", {})
    if not isinstance(params, dict):
        raise ValueError(f"{where}: 'params' must be an object")
    try:
        params = probe.validate(params)
    except ValueError as e:
        raise ValueError(f"{where} ({probe.NAME}): {e}") from None
    dates = w.get("dates", default_dates)
    if dates is not None:
        dates = parse_dates(dates, where)
    elif probe.NEEDS_DATE:
        raise ValueError(f"{where}: the {probe.NAME} probe needs 'dates' (here or at the top level)")
    elif "{date}" in json.dumps(w.get("params", {})):
        raise ValueError(f"{where}: '{{date}}' is used but the watch has no 'dates'")
    trigger = w.get("trigger", "new")
    if trigger not in TRIGGERS:
        raise ValueError(f"{where}: 'trigger' must be one of {', '.join(TRIGGERS)}")
    name = w.get("name", wid)
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{where}: 'name' must be text")
    return Watch(wid, name.strip()[:80], probe, params, dates, trigger,
                 _bool(w, "notify", True, where + ": "), _bool(w, "siren", True, where + ": "))


def _notify(notify, out):
    if not isinstance(notify, dict):
        raise ValueError("'notify' must be an object")
    ntfy = notify.get("ntfy", {})
    if ntfy is False:
        out["ntfy_server"] = None
    elif isinstance(ntfy, dict):
        server = ntfy.get("server", "https://ntfy.sh")
        if not isinstance(server, str) or not server.startswith("https://"):
            raise ValueError("'notify.ntfy.server' must be an https:// URL")
        topic = ntfy.get("topic", "")
        if not isinstance(topic, str) or (topic and not re.fullmatch(r"[A-Za-z0-9_-]{12,64}", topic)):
            raise ValueError("'notify.ntfy.topic' must be 12-64 letters, digits, '-' or '_' (it works like a password)")
        out.update(ntfy_server=server.rstrip("/"), ntfy_topic=topic)
    else:
        raise ValueError("'notify.ntfy' must be an object, or false to turn phone push off")
    out["desktop"] = _bool(notify, "desktop", True, "notify.")
    out["siren_seconds"] = int(_number(notify, "siren_seconds", 600, 0, 3600))
    hooks = notify.get("webhooks", [])
    if not isinstance(hooks, list):
        raise ValueError("'notify.webhooks' must be a list")
    out["webhooks"] = []
    for i, h in enumerate(hooks):
        if not isinstance(h, dict) or not isinstance(h.get("url"), str) or not h["url"].startswith("https://"):
            raise ValueError(f"notify.webhooks[{i}]: needs an https:// 'url'")
        fmt = h.get("format", "json")
        if fmt not in WEBHOOK_FORMATS:
            raise ValueError(f"notify.webhooks[{i}]: 'format' must be one of {', '.join(WEBHOOK_FORMATS)}")
        out["webhooks"].append(Webhook(h["url"], fmt))


def load(path):
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"config file not found: {path}") from None
    except OSError as e:
        raise ValueError(f"cannot read {path}: {e.strerror or e}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"{path} is not valid JSON: {e}") from None
    if not isinstance(raw, dict):
        raise ValueError("the config must be a JSON object")
    if not isinstance(raw.get("watches"), list) or not raw["watches"]:
        raise ValueError("'watches' must be a non-empty list")
    seen = set()
    watches = [_watch(i, w, raw.get("dates"), seen) for i, w in enumerate(raw["watches"])]
    interval = _number(raw, "interval_minutes", 5, MIN_INTERVAL, 24 * 60)
    language = raw.get("language", "en")
    if language not in ("en", "zh"):
        raise ValueError("'language' must be 'en' or 'zh'")
    name = raw.get("name", path.stem)
    if not isinstance(name, str):
        raise ValueError("'name' must be text")
    out = {}
    _notify(raw.get("notify", {}), out)
    return Config(
        name=name[:80], watches=watches, interval=interval,
        slow_interval=_number(raw, "slow_interval_minutes", max(10, interval), interval, 24 * 60),
        port=int(_number(raw, "port", DEFAULT_PORT, 1024, 65535)), language=language, path=path, **out)
