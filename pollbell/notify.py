"""Notification channels: ntfy phone push, desktop notification, webhooks."""
import json
import shutil
import subprocess
import urllib.request

from .alarm import IS_MAC, osascript
from .net import USER_AGENT


def _post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    urllib.request.urlopen(req, timeout=15).close()


def ntfy(server, topic, title, message, click=None, urgent=True):
    body = {"topic": topic, "title": title, "message": message, "priority": 5 if urgent else 3,
            "tags": ["rotating_light"] if urgent else ["warning"]}
    if click:
        body["click"] = click
    _post(server + "/", body)


def webhook(hook, title, message, click=None, urgent=True):
    text = f"{title}\n{message}" + (f"\n{click}" if click else "")
    if hook.format == "slack":
        payload = {"text": text}
    elif hook.format == "discord":
        payload = {"content": text[:2000]}
    else:
        payload = {"title": title, "message": message, "url": click, "urgent": urgent, "source": "pollbell"}
    _post(hook.url, payload)


def desktop(title, message):
    if IS_MAC:
        osascript("on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run",
                  title, message)
    elif shutil.which("notify-send"):
        subprocess.run(["notify-send", "--", title, message], check=True, timeout=15)
