"""Command line: python3 -m pollbell [run|check|validate|fareharbor-items] ..."""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import webbrowser
from datetime import date
from pathlib import Path

from . import __version__, config as configmod
from .net import local_opener
from .probes import fareharbor


def data_dir_for(cfg, override):
    if override:
        return Path(override).expanduser()
    resolved = cfg.path.resolve()
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", resolved.stem).strip("-") or "config"
    return Path.home() / ".pollbell" / f"{slug}-{hashlib.sha256(str(resolved).encode()).hexdigest()[:8]}"


def running_config(url):
    """The config path of a pollbell already answering at url, or None."""
    try:
        with local_opener().open(url + "api/state", timeout=3) as r:
            state = json.load(r)
            return state.get("config") if state.get("app") == "pollbell" else None
    except (OSError, ValueError):
        return None


def cmd_run(args, cfg):
    from .monitor import Monitor
    from .server import make_server
    port = args.port or cfg.port
    url = f"http://127.0.0.1:{port}/"
    other = running_config(url)
    if other:
        if other == str(cfg.path.resolve()):
            print(f"pollbell is already running this config: {url}")
            if not args.no_open:
                webbrowser.open(url)
            return 0
        print(f"Port {port} is used by pollbell running {other}.\nUse --port or \"port\" in the config.",
              file=sys.stderr)
        return 1
    try:
        server = make_server(port)
    except OSError as e:
        print(f"Cannot use port {port}: {e}\nUse --port or \"port\" in the config.", file=sys.stderr)
        return 1
    try:
        monitor = Monitor(cfg, data_dir_for(cfg, args.data_dir))
    except (OSError, ValueError) as e:
        server.server_close()
        print(f"Cannot start: {e}", file=sys.stderr)
        return 1
    server.monitor = monitor

    def finish():  # let a ringing siren finish, then stop serving so the process exits
        if monitor.alarm.thread:
            monitor.alarm.thread.join()
        server.shutdown()
    monitor.on_finished = lambda: threading.Thread(target=finish, daemon=True).start()

    def quit_(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, quit_)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, quit_)  # terminal window closed
    if shutil.which("caffeinate"):  # keep the Mac awake while watching; ends with this process
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    threading.Thread(target=monitor.run, daemon=True).start()
    print(f"pollbell {__version__}: {url}\nData: {monitor.data_dir}\nPress Ctrl+C or close this window to stop.",
          flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        monitor.alarm.stop()  # also restores the volume
        server.server_close()
    return 0


def cmd_check(args, cfg):
    """Observe every watch once and print what was seen. No alarm, no notifications."""
    failed = False
    for w in cfg.watches:
        getattr(w.probe, "new_round", lambda: None)()
        for day in w.dates or [None]:
            target = str(day) if day else "now"
            try:
                obs = w.probe.observe(w.params, day)
            except Exception as e:
                failed = True
                print(f"{w.name[:28]:<28} {target:<10}  ERROR {e!r}"[:400])
                continue
            items = ", ".join(k if v is None else f"{k} ({v})" for k, v in obs.items.items())
            total = f" ({obs.total} checked)" if obs.total else ""
            print(f"{w.name[:28]:<28} {target:<10}  {'FOUND ' + items if items else 'nothing' + total}"[:400])
    return 1 if failed else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="pollbell", description="Poll anything over HTTP; ring when it shows up.")
    p.add_argument("--version", action="version", version=f"pollbell {__version__}")
    sub = p.add_subparsers(dest="command")
    for name, help_ in (("run", "watch and notify (default)"), ("check", "observe once and print"),
                        ("validate", "only validate the config")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("config", nargs="?", default="config.json")
        if name == "run":
            s.add_argument("--port", type=int)
            s.add_argument("--data-dir", help="where the log and state go (default ~/.pollbell/<config>-<hash>)")
            s.add_argument("--no-open", action="store_true", help="don't open the browser")
    s = sub.add_parser("fareharbor-items", help="list a FareHarbor company's items and ids")
    s.add_argument("company")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in sub.choices and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "run")  # `pollbell my.json` means `pollbell run my.json`
    args = p.parse_args(argv)
    if args.command == "fareharbor-items":
        try:
            company = fareharbor.validate({"company": args.company, "item": 0})["company"]
            items = fareharbor.list_items(company)
        except (ValueError, OSError) as e:
            print(f"Could not list items for {args.company!r}: {e}", file=sys.stderr)
            return 1
        for pk, name in items:
            print(f"{pk:>10}  {name}")
        return 0
    try:
        cfg = configmod.load(args.config)
    except ValueError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    past = cfg.last_date is not None and cfg.last_date < date.today()
    if args.command == "validate":
        targets = sum(len(w.dates or [None]) for w in cfg.watches)
        print(f"OK: {len(cfg.watches)} watch(es), {targets} target(s)")
        if past:
            print("Warning: every date has already passed; 'run' would have nothing to do.")
        return 0
    if past and args.command == "run":
        print("Every date in this config has already passed. Update 'dates' and try again.", file=sys.stderr)
        return 2
    return cmd_check(args, cfg) if args.command == "check" else cmd_run(args, cfg)


if __name__ == "__main__":
    sys.exit(main())
