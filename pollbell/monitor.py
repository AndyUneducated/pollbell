"""The polling loop: observe every watch, decide whether it triggers, notify, keep a log."""
import json
import os
import random
import secrets
import threading
import time
from datetime import date, datetime
from pathlib import Path

from . import notify
from .alarm import Alarm
from .net import RateLimited

WEB = Path(__file__).resolve().parent / "web"
TEXT = json.loads((WEB / "i18n.json").read_text(encoding="utf-8"))
MAX_LOGS = 300
LOG_FILE_MAX = 1_000_000  # bytes; then keep the newest MAX_LOGS lines
FAILURES_BEFORE_ALERT = 3


def render(lang, key, **args):
    return TEXT[lang][key].format(**args)


def write_private(path, text):
    """Write a file only the current user can read (state holds the ntfy topic)."""
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


class Monitor:
    def __init__(self, config, data_dir, today=date.today):
        self.config, self.today, self.lang = config, today, config.language
        self.data_dir = Path(data_dir)
        if not self.data_dir.exists():  # never change the mode of a folder we did not create
            self.data_dir.mkdir(parents=True, mode=0o700)
            os.chmod(self.data_dir, 0o700)
        self.state_file, self.log_file = self.data_dir / "state.json", self.data_dir / "logs.jsonl"
        self.lock = threading.RLock()
        self.logs = self._load_logs()
        self.saved = self._load_state()
        self.topic = config.ntfy_topic or self.saved.setdefault("topic", "pollbell-" + secrets.token_hex(12))
        toggles, last = self.saved.setdefault("notify", {}), self.saved.setdefault("last", {})
        self.watches = []
        for w in config.watches:
            toggle = toggles.get(w.id)
            # A toggle from the page wins only while the config still says what it said then.
            on = toggle["on"] if isinstance(toggle, dict) and toggle.get("base") == w.notify else w.notify
            keys = [(str(d), d) for d in w.dates] if w.dates else [("-", None)]
            prev = last.get(w.id, {})
            self.watches.append({
                "watch": w, "id": w.id, "name": w.name, "notify": on, "checked": None, "failures": 0,
                "targets": [{"key": k, "day": d, "date": None if d is None else k,
                             "url": w.probe.link(w.params, d), "status": "waiting", "items": [], "total": None,
                             "prev": prev.get(k) if isinstance(prev.get(k), dict) else None}
                            for k, d in keys]})
        self._save_state()
        self.interval = config.interval
        self.alarm = Alarm(self.log)
        self.wake = threading.Event()
        self.checking, self.next_check, self.finished = False, None, False
        self.on_finished = None

    # ---------- persistence ----------
    def _load_state(self):
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self):
        with self.lock:
            self.saved["last"] = {w["id"]: {t["key"]: t["prev"] for t in w["targets"] if t["prev"] is not None}
                                  for w in self.watches}
            write_private(self.state_file, json.dumps(self.saved, ensure_ascii=False, indent=1))

    def _load_logs(self):
        try:
            lines = self.log_file.read_text(encoding="utf-8").splitlines()[-MAX_LOGS:]
        except OSError:
            return []
        logs = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # a line cut short by a crash
            if isinstance(entry, dict) and ("log_" + str(entry.get("code"))) in TEXT["en"]:
                logs.append(entry)
        return logs

    def log(self, level, code, **args):
        entry = {"time": f"{datetime.now():%m-%d %H:%M:%S}", "level": level, "code": code, "args": args}
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self.lock:
            self.logs = (self.logs + [entry])[-MAX_LOGS:]
            try:
                if self.log_file.exists() and self.log_file.stat().st_size > LOG_FILE_MAX:
                    write_private(self.log_file, "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.logs))
                else:
                    fd = os.open(self.log_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                    with os.fdopen(fd, "a", encoding="utf-8") as f:
                        f.write(line)
            except OSError:
                pass  # a full disk must not stop watching
        print(f"[{entry['time']}] {self.text(code, args)}", flush=True)

    # ---------- text ----------
    def items_text(self, items):
        parts = []
        for label, detail in items:
            if detail is None:
                parts.append(label)
            elif isinstance(detail, int):
                parts.append(render(self.lang, "item_left", label=label, n=detail))
            else:
                parts.append(render(self.lang, "item_note", label=label, note=detail))
        return TEXT[self.lang]["list_sep"].join(parts)

    def status_text(self, status, items=(), total=None):
        key = "status_" + status
        if status == "quiet" and total:
            key = "status_quiet_total"
        return render(self.lang, key, total=total, items=self.items_text(items))

    def text(self, code, args):
        args = dict(args)
        if "target" in args:  # "Dixie's 2026-12-24", or just the name for undated watches
            args["watch"] = f"{args.get('watch', '')} {args.pop('target')}".strip()
        if "status" in args:  # results are logged as data and rendered per language
            args["status"] = self.status_text(args["status"], args.get("items", []), args.get("total"))
        if "before" in args:
            args["before"] = self.items_text(args["before"]) or "-"
        return render(self.lang, "log_" + code, **args)

    # ---------- notifications ----------
    def send(self, title, message, url=None, urgent=True):
        """Every notification channel; a failing channel never stops watching."""
        if self.config.ntfy_server:
            try:
                notify.ntfy(self.config.ntfy_server, self.topic, title, message, url, urgent)
                self.log("info", "push_sent")
            except Exception as e:
                self.log("error", "push_failed", error=str(e))
        for hook in self.config.webhooks:
            try:
                notify.webhook(hook, title, message, url, urgent)
                self.log("info", "webhook_sent", host=hook.url.split("/")[2])
            except Exception as e:
                self.log("error", "webhook_failed", host=hook.url.split("/")[2], error=str(e))
        if self.config.desktop:
            try:
                notify.desktop(title, message)
            except Exception as e:
                self.log("error", "desktop_failed", error=str(e))

    # ---------- checking ----------
    def check_all(self):
        self.checking = True
        limited = set()  # sites that rate-limited us this round
        try:
            for probe in {w["watch"].probe for w in self.watches}:
                getattr(probe, "new_round", lambda: None)()
            for w in self.watches:
                self.check(w, limited)
            self.log("info", "round", targets=sum(len(w["targets"]) for w in self.watches))
        finally:
            self.checking = False
            self._save_state()

    def slow_down(self, w, code):
        if self.interval < self.config.slow_interval:
            self.interval = self.config.slow_interval
            self.log("error", "rate_limited", watch=w["name"], http=code, minutes=self.interval)

    def check(self, w, limited=None):
        """Observe one watch on all its targets; everything that triggers becomes one notification."""
        limited = set() if limited is None else limited
        watch, hits, failed, skipped, active = w["watch"], [], False, 0, 0
        site = watch.probe.site(watch.params)
        for t in w["targets"]:
            label = t["date"] or ""
            if t["day"] is not None and t["day"] < self.today():
                t.update(status="past", items=[])
                continue
            active += 1
            if site in limited:
                skipped += 1
                t.update(status="skipped", items=[])
                continue
            try:
                obs = watch.probe.observe(watch.params, t["day"])
            except RateLimited as e:
                failed = True
                limited.add(site)
                t.update(status="error", items=[])
                self.log("error", "check_failed", watch=w["name"], target=label, error=str(e))
                self.slow_down(w, e.code)
                continue
            except Exception as e:  # network or site problem: log it, retry next round
                failed = True
                t.update(status="error", items=[])
                self.log("error", "check_failed", watch=w["name"], target=label, error=repr(e)[:300])
                continue
            hit = self._judge(w, t, obs)
            if hit:
                hits.append(hit)
                if w["notify"] and watch.siren:
                    self.alarm.start(self.config.siren_seconds)  # ring now, before the other targets
        if active and skipped == active:
            failed = True  # a site that keeps refusing us must still reach the failure alert
        else:
            w["checked"] = time.time()
        w["failures"] = w["failures"] + 1 if failed else 0
        if hits and w["notify"]:
            key = "push_change_title" if watch.trigger == "change" else "push_hit_title"
            self.send(render(self.lang, key, name=w["name"]), "\n".join(m for _, m in hits), hits[0][0])
        if w["failures"] == FAILURES_BEFORE_ALERT:
            self.log("error", "watch_failing", watch=w["name"], n=w["failures"])
            self.send(render(self.lang, "push_failing_title"),
                      self.text("watch_failing", {"watch": w["name"], "n": w["failures"]}), urgent=False)

    def _judge(self, w, t, obs):
        """Update the target with an observation. Returns (url, message) if it triggers."""
        trigger, items = w["watch"].trigger, [[k, v] for k, v in obs.items.items()]
        cur, label, hit = dict(obs.items), t["date"] or "", None
        with self.lock:
            prev = t["prev"]
            if trigger == "change":
                status = "same" if prev is None or prev == cur else "changed"
                if status == "changed":
                    hit = self.items_text(items) or self.status_text("quiet")
            else:
                status = "hit" if items else "quiet"
                new = [[k, v] for k, v in items if prev is None or k not in prev]
                if new:
                    hit = self.items_text(new)
            changed = prev != cur or t["status"] in ("waiting", "error", "skipped")
            t.update(status=status, items=items, total=obs.total, prev=cur)
        if hit or changed:  # log changes only, so the log stays readable
            extra = {"before": [[k, v] for k, v in (prev or {}).items()]} if status == "changed" else {}
            self.log("hit" if hit else "info", "changed" if extra else "result", watch=w["name"], target=label,
                     status=status, items=items, total=obs.total, **extra)
        if hit:
            return t["url"], (f"{label}: {hit}" if label else hit)
        return None

    def done(self):
        last = self.config.last_date
        return last is not None and self.today() > last

    def run(self):
        dates = sorted({t["date"] for w in self.watches for t in w["targets"] if t["date"]})
        self.log("info", "start", watches=len(self.watches), dates=", ".join(dates) or "-")
        while not self.done():
            self.wake.clear()
            try:
                self.check_all()
            except Exception as e:  # never let one bad round end the watching thread
                self.log("error", "round_failed", error=repr(e)[:300])
            self.wake.clear()  # "Check now" pressed during the round: that round counts
            delay = self.interval * 60 * random.uniform(0.9, 1.1)  # jitter: don't hit sites on the minute
            self.next_check = time.time() + delay
            self.wake.wait(delay)
        self.finished, self.next_check = True, None
        self.log("info", "finished")
        if self.on_finished:
            self.on_finished()

    # ---------- used by the web page ----------
    def set_notify(self, watch_id, on):
        with self.lock:
            for w in self.watches:
                if w["id"] == watch_id:
                    w["notify"] = on
                    if on and w["watch"].trigger == "new":
                        for t in w["targets"]:  # re-arm: what is there now will ring next round
                            t["prev"] = None
                    self.saved["notify"][watch_id] = {"base": w["watch"].notify, "on": on}
                    self._save_state()
                    return True
        return False

    def test_notify(self):
        self.send(render(self.lang, "push_test_title"), render(self.lang, "push_test_message"), urgent=False)

    def test_alarm(self):
        self.log("info", "test_alarm")
        self.alarm.start(5)

    def state(self):
        with self.lock:
            return {
                "app": "pollbell", "name": self.config.name, "config": str(self.config.path.resolve()),
                "checking": self.checking, "finished": self.finished, "ringing": self.alarm.ringing,
                "next_check": self.next_check, "interval": self.interval,
                "slowed": self.interval != self.config.interval,
                "channels": {"ntfy": self.topic if self.config.ntfy_server else None,
                             "ntfy_server": self.config.ntfy_server, "desktop": self.config.desktop,
                             "webhooks": len(self.config.webhooks), "sound": self.alarm.available},
                "watches": [{
                    "id": w["id"], "name": w["name"], "probe": w["watch"].probe.NAME,
                    "trigger": w["watch"].trigger, "notify": w["notify"], "siren": w["watch"].siren,
                    "checked": w["checked"],
                    "targets": [{k: t[k] for k in ("date", "url", "status", "items", "total")} for t in w["targets"]],
                } for w in self.watches],
                "logs": self.logs[::-1],
            }
