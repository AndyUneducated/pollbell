# pollbell

[![tests](https://github.com/AndyUneducated/pollbell/actions/workflows/tests.yml/badge.svg)](https://github.com/AndyUneducated/pollbell/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-none%20(stdlib%20only)-brightgreen)
![macOS](https://img.shields.io/badge/macOS-full%20support-000000?logo=apple&logoColor=white)
![Linux](https://img.shields.io/badge/Linux-supported-FCC624?logo=linux&logoColor=black)
![UI](https://img.shields.io/badge/UI-HTML%20%2B%20vanilla%20JS-E34F26?logo=html5&logoColor=white)
![ntfy](https://img.shields.io/badge/push-ntfy-317F6F)
![Webhooks](https://img.shields.io/badge/webhooks-Slack%20%7C%20Discord%20%7C%20JSON-4A154B?logo=slack&logoColor=white)
![unittest](https://img.shields.io/badge/tests-unittest-4B8BBE)
![GitHub Actions](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Poll anything over HTTP, and get woken up the moment the answer is the one you are waiting for.**

pollbell sends the same request every few minutes and looks at the answer. When something
new shows up (a sold-out tour gets a free spot, a campsite opens, a product is back in
stock) or the answer changes (a price, a version, a status), it rings: a siren at full
volume on your Mac even if it was turned down or muted, a push on your phone, a desktop
notification and any webhooks you set up. A small local page shows what is being watched,
the log, and buttons to test every notification.

It **only looks and notifies. It never books, buys, logs in or pays.** You act yourself.

| English (default) | 中文 |
|---|---|
| ![pollbell in English](docs/screenshot-en.jpg) | ![pollbell 中文界面](docs/screenshot-zh.jpg) |

---

## Contents

- [What you can do with it](#what-you-can-do-with-it)
- [Features](#features)
- [Quick start](#quick-start)
- [Concepts](#concepts)
- [Configuration](#configuration)
- [Probes](#probes)
- [How it works](#how-it-works)
- [Notifications](#notifications)
- [Limitations](#limitations)
- [Security and privacy](#security-and-privacy)
- [Development](#development)
- [Responsible use](#responsible-use)

## What you can do with it

| You want to know when… | Probe | Trigger | Example |
|---|---|---|---|
| a sold-out tour gets a free spot | `fareharbor`, `nativeamericantours` | `new` | [antelope-canyon.json](examples/antelope-canyon.json) |
| a campsite opens for your nights | `recgov` | `new` | [zion-campground.json](examples/zion-campground.json) |
| a number crosses a threshold (price below X, stock above 0) | `http` + `json` + `below`/`above` | `new` | [json-condition.json](examples/json-condition.json) |
| any value changes (a version, a status, a price) | `http` + `json` | `change` | [new-release.json](examples/new-release.json) |
| some text appears or disappears on a page ("Sold out" goes away) | `http` + `regex` (+ `invert`) | `new` | [page-text.json](examples/page-text.json) |
| a page changes at all | `http` alone | `change` | see [Probes](#http-any-url) |

Every probe and example above was run against the live site while building this project.

**Not supported, on purpose:** anything behind a login, a CAPTCHA or bot protection. That
rules out restaurant platforms (Resy needs a key from its own app; OpenTable and Tock block
automated requests). Use their built-in "Notify me" / waitlist features instead; those hold
your place in their own queue, which beats any outside poller.

## Features

- **A loud alarm that cuts through.** On macOS the volume goes to 100% and unmuted, a
  full-scale two-tone siren loops for up to 10 minutes, and your volume and mute state come
  back when you press *Stop alarm*. If pollbell is killed while ringing, the volume is put
  back the next time it starts.
- **Several channels at once:** ntfy phone push (with a tap-through link), desktop
  notification, Slack / Discord / plain JSON webhooks, and the siren. One button tests them
  all; another plays the siren for 5 seconds.
- **Two triggers:** `new` rings only for things that were not there last time (and
  remembers them across restarts, so a restart does not ring again); `change` rings when the
  answer differs from the previous one in any way.
- **Generic HTTP probe:** GET or POST, custom headers and body, pick values out with a
  regular expression or a JSON path, and narrow them with `equals`, `not_equals`, `contains`,
  `above`, `below`. Plus ready-made probes for FareHarbor, nativeamericantours.com and
  Recreation.gov.
- **Optional dates:** watch something until you stop it, or fan a watch out over dates and
  date ranges (`2027-03-01..2027-03-05`); it stops by itself after the last date.
- **Polite polling:** default every 5 minutes with ±10% random jitter. If a site answers
  HTTP 403 or 429, pollbell slows to the slow interval (default 10 minutes) and does not
  ask that site again in the same round.
- **Failure alerts:** a watch that fails 3 rounds in a row (site down, API changed) sends a
  low-priority notification, so a silent breakage does not cost you.
- **Bilingual page** (English / 中文), remembered per browser.
- **Keeps the Mac awake** while running (`caffeinate`).
- **No dependencies:** Python standard library only. Works with the Python that ships with
  the Xcode Command Line Tools.

## Quick start

Requires Python 3.9+ (on macOS, `xcode-select --install` provides it).

```bash
git clone https://github.com/AndyUneducated/pollbell.git
cd pollbell
cp examples/antelope-canyon.json config.json   # then edit it
python3 -m pollbell check config.json          # one-off: print what each watch sees
python3 -m pollbell config.json                # start watching; opens the page
```

On a Mac you can also double-click **`Start pollbell.command`**; it uses `config.json` in the
same folder. Closing that Terminal window stops pollbell and restores the volume.

The page lives at <http://127.0.0.1:8765/>. Closing the browser tab does **not** stop
watching: alarms and notifications come from the background program.

Other commands:

```bash
python3 -m pollbell validate config.json             # check the config only
python3 -m pollbell fareharbor-items <company>       # list a FareHarbor company's item ids
python3 -m pollbell run config.json --port 8800 --no-open --data-dir ./data
pip install .  &&  pollbell config.json              # optional: install as a command
```

## Concepts

```mermaid
flowchart LR
    W["<b>Watch</b><br/>what to poll"] --> T["<b>Targets</b><br/>one per date,<br/>or just 'now'"]
    T --> P["<b>Probe</b><br/>sends the request,<br/>returns items"]
    P --> J{"<b>Trigger</b><br/>new: an item appeared?<br/>change: items differ?"}
    J -- yes --> N["<b>Notify</b><br/>siren · ntfy · desktop · webhooks"]
    J -- no --> L[log only if something changed]
```

- A **watch** is one thing you care about: a probe, its params, optional dates, a trigger.
- A **probe** sends one request and returns **items**: the things it sees right now, e.g.
  `{"14:15": null}` (a bookable time), `{"F016": null}` (a free campsite), `{"79.00": null}`
  (a price), with an optional detail such as seats left.
- The **trigger** compares items with the previous round: `new` rings for items that were
  not there before; `change` rings when the items differ at all (the first round only sets
  the baseline).

## Configuration

A config is one JSON file. Ready-to-edit examples are in [`examples/`](examples/).

```json
{
  "name": "Trip watch",
  "language": "en",
  "dates": ["2026-12-24", "2026-12-25..2026-12-26"],
  "interval_minutes": 5,
  "notify": {
    "ntfy": {"topic": ""},
    "desktop": true,
    "siren_seconds": 600,
    "webhooks": [{"url": "https://hooks.slack.com/services/…", "format": "slack"}]
  },
  "watches": [
    {"id": "dixies", "name": "Dixie's", "probe": "fareharbor",
     "params": {"company": "lowerantelopecanyon", "item": 758355}},
    {"id": "kens", "name": "Ken's General Tour", "probe": "nativeamericantours",
     "params": {"operator": "kens", "package": 1}},
    {"id": "release", "name": "requests on PyPI", "probe": "http", "trigger": "change",
     "siren": false, "dates": null,
     "params": {"url": "https://pypi.org/pypi/requests/json", "json": "info.version"}}
  ]
}
```

### Top level

| Key | Default | Meaning |
|---|---|---|
| `name` | file name | Shown on the page and in notifications |
| `language` | `en` | Language of console output and notifications (`en` or `zh`). The page has its own switch |
| `dates` | none | Default dates for every watch: `YYYY-MM-DD` or ranges `YYYY-MM-DD..YYYY-MM-DD` (max 366 days) |
| `interval_minutes` | `5` | Time between rounds, at least 1 |
| `slow_interval_minutes` | `max(10, interval)` | Interval after a site rate-limits pollbell, until restart |
| `port` | `8765` | Port of the local page |

### `notify`

| Key | Default | Meaning |
|---|---|---|
| `ntfy` | `{}` | Phone push. `false` turns it off |
| `ntfy.topic` | random | Leave empty: a random topic is created and kept. Your own must be 12-64 characters |
| `ntfy.server` | `https://ntfy.sh` | Your own ntfy server (https only) |
| `desktop` | `true` | Desktop notifications (macOS; `notify-send` on Linux) |
| `siren_seconds` | `600` | How long the siren may ring; `0` = never |
| `webhooks` | `[]` | List of `{"url": "https://…", "format": "slack" \| "discord" \| "json"}` |

The `json` webhook format posts `{"title", "message", "url", "urgent", "source": "pollbell"}`.

### `watches[]`

| Key | Default | Meaning |
|---|---|---|
| `id` | `watchN` | Unique; letters, digits, `-`, `_` |
| `name` | id | Display name |
| `probe` | required | `http`, `fareharbor`, `nativeamericantours` or `recgov` |
| `params` | `{}` | Probe parameters, see [Probes](#probes) |
| `trigger` | `new` | `new` or `change` |
| `dates` | top-level `dates` | Dates for this watch. `null` = no dates, watch until stopped |
| `notify` | `true` | Send notifications. Can be switched on the page (remembered until you change it in the config) |
| `siren` | `true` | Also ring the siren. Set `false` for "nice to know" watches |

Runtime data (the generated ntfy topic, page toggles, what was seen last, the log) lives in
`~/.pollbell/<config name>-<hash>/`, readable only by you, never in the repository.

## Probes

### `http`: any URL

| Param | Meaning |
|---|---|
| `url` | Required. May contain `{date}` for dated watches |
| `method` | `GET` (default) or `POST` |
| `headers` | `{"Name": "value"}` |
| `body` | String, or an object sent as JSON. `{date}` works inside strings |
| `date_format` | For `{date}`, default `%Y-%m-%d` |
| `regex` | Each distinct match is an item (group 1 if the pattern has a group) |
| `json` | Path into a JSON answer: `data.price`, `items[0].stock`, `items[-1]`, `products[*].name` |
| `equals`, `not_equals`, `contains`, `above`, `below` | With `json`: keep only values that pass (one of them) |
| `invert` | `true`: the item is "(no match)", so it rings when the pattern or value goes away |
| `require` | Regex the answer must contain to count as the real page; otherwise the round is an error |
| `allow_missing` | With `json`: a path that finds nothing is an error by default (a renamed field must not look like "nothing"); `true` allows it |
| `link` | Page to open from the notification. Default: `url`, but only for GET without a query string |

With neither `regex` nor `json`, the whole answer becomes one item, a fingerprint of its
content; combine with `"trigger": "change"` to ring when a page changes at all (pick a
stable page or part of one, or every visit may count as a change).

The link is sent with every notification (to ntfy, your phone and webhooks). If the URL
carries a key or token in its query string, it is never used as the default link; set
`link` to the public page instead. Keep secrets in `headers` rather than in the URL.

Always add `require` when you use `invert`: a maintenance page, an error page or a bot check
also "does not contain Sold out", and `require` stops those from ringing.

### `fareharbor`: tours and activities

`company` (shortname) and `item` (number), both in the operator's booking link
`fareharbor.com/embeds/book/<company>/items/<item>/`. List items with
`python3 -m pollbell fareharbor-items <company>`. Items: start times that can be booked.
Only `is_bookable` is trusted; `approximate_available_capacity` reads 0 even for open times.

### `nativeamericantours`: Navajo canyon tours

`operator` (subdomain, e.g. `kens`), `package` (for Ken's: 1 = General, 2 = Deluxe), optional
`office` (default 1). Items: start times, with seats left as the detail. `dd` in that API is
seats already *booked*, so seats left = `seats - dd`, as on the operator's own page.

### `recgov`: Recreation.gov campgrounds

`campground` (the number in `recreation.gov/camping/campgrounds/<id>`), optional `nights` (a
site counts only if free for that many nights in a row from the watched date, 1-14),
`sites` (e.g. `["A012"]`) and `loops`. Items: free site names. One request per month per
round.

Adding a probe for another site is a small module; see
[docs/writing-a-probe.md](docs/writing-a-probe.md).

## How it works

### Architecture

```mermaid
flowchart LR
    subgraph Web["Anything reachable over HTTP"]
        API1[JSON APIs]
        HTML[Web pages]
        FH[FareHarbor]
        NAT[nativeamericantours]
        RG[Recreation.gov]
    end
    subgraph App["pollbell (one Python process)"]
        CFG[config.py<br/>load and validate]
        PR[probes/<br/>http · fareharbor ·<br/>nativeamericantours · recgov]
        MON[monitor.py<br/>rounds · triggers · backoff ·<br/>state · log]
        SRV[server.py<br/>127.0.0.1 only]
        AL[alarm.py<br/>volume 100% + siren]
        NO[notify.py<br/>ntfy · desktop · webhooks]
    end
    API1 & HTML & FH & NAT & RG --> PR
    CFG --> MON
    PR -- "Observation(items, total)" --> MON
    MON --> AL
    MON --> NO
    MON <--> SRV
    SRV <--> UI[Browser page<br/>English / 中文]
    NO --> PHONE[Phone: ntfy app]
    NO --> HOOK[Slack / Discord / your server]
```

Probes only turn one answer into items. Scheduling, triggers, rate limiting, notifications,
the log and the page are shared, so a new probe gets all of them for free.

### One round

```mermaid
sequenceDiagram
    participant M as Monitor
    participant P as Probe
    participant S as Site
    participant A as Siren
    participant N as Channels
    loop every interval ±10%
        loop each watch, each target (date or "now")
            alt site already rate-limited this round
                M->>M: mark target "skipped"
            else
                M->>P: observe(params, date)
                P->>S: HTTP request
                alt 403 / 429
                    S-->>P: refused
                    P-->>M: RateLimited
                    M->>M: slow down; skip this site for the round
                else OK
                    S-->>P: answer
                    P-->>M: items
                    M->>M: compare with last round (new / change)
                    opt triggered
                        M->>A: ring now (volume 100%)
                    end
                end
            end
        end
        M->>N: one notification per watch, listing what triggered
    end
```

### Status of a target

```mermaid
stateDiagram-v2
    [*] --> waiting
    waiting --> hit: items found (trigger new)
    waiting --> quiet: nothing found
    waiting --> same: baseline (trigger change)
    quiet --> hit: something appeared → ring
    hit --> quiet: gone again
    same --> changed: answer differs → ring
    changed --> same: unchanged next round
    waiting --> error: request failed
    error --> hit
    error --> quiet
    hit --> past: date passed
    quiet --> past
    past --> [*]
```

`skipped` means the site rate-limited pollbell earlier in the same round.

### Design choices that matter

- **Fail loudly.** The site probes raise on unexpected data, and the `http` probe raises
  when a JSON path finds nothing or a `require` pattern is missing, instead of reporting
  "nothing found". 3 failed rounds send a notification. A wrong "nothing" is worse than an
  error. (A plain `regex` cannot tell "not there" from "page changed": add `require`.)
- **Only changes are logged,** plus one line per round, so the log stays readable and small
  (it is trimmed at 1 MB).
- **State survives restarts:** what each target saw last, the page toggles and the generated
  topic, so restarting neither loses the baseline nor re-rings old news.

## Notifications

### Phone push with ntfy

1. Install **ntfy** (iOS / Android, free).
2. Tap **+** and subscribe to the topic shown on the page.
3. Allow notifications, then press **Send test notification**.

The topic works like a password: anyone who knows it can read your alerts and send you
pushes. Keep it private; the generated one is random.

**ntfy.sh limits (public server, as of December 2026):**

| Limit | Value |
|---|---|
| Messages per day | 250 per IP address |
| Phone pop-ups (Firebase) per topic | burst of 10, then about 1 every 6 minutes |
| Per visitor | burst of 5, then 1 per minute |

Messages over the pop-up limit still arrive inside the app, but silently. So test once, not
twenty times. Normal use stays far below these limits. On iOS, also check that Focus modes
do not silence ntfy.

### Webhooks

Slack incoming webhooks (`"format": "slack"`), Discord webhooks (`"discord"`), or your own
endpoint (`"json"`). Only https URLs are accepted.

## Limitations

- **It will not act for you.** No booking, buying or form filling. When it rings, be ready to
  act yourself; popular slots go in minutes.
- **The computer must stay on and online.** pollbell prevents idle sleep while it runs, but
  closing a MacBook lid still sleeps it.
- **Polling, not real time.** With a 5-minute interval something can appear and disappear
  between two rounds. The minimum is 1 minute; shorter intervals are less polite and more
  likely to be rate-limited.
- **The loud siren is macOS only.** On Linux the siren plays through `paplay`/`aplay` at the
  current volume; on Windows there is no sound (other channels still work). Headphones get
  the siren at full volume. Some external audio devices have no volume control.
- **Private APIs change.** The ready-made probes use the JSON the sites' own booking pages
  load, not documented public APIs. They may change without notice; the failure alert tells
  you when one breaks.
- **No logins, CAPTCHAs or bot challenges,** and no way around them. This excludes
  restaurant platforms such as Resy, OpenTable and Tock, and any account-only page.
- **Regular expressions are yours to keep sane.** A pathological pattern on a large page can
  stall the process. Answers over 10 MB are rejected.
- **ntfy.sh is a free public service** with the limits above and occasional delays. The
  siren and desktop notifications do not depend on it.
- **One config per process.** Run several with different configs and ports if needed; they
  share one saved "volume before the alarm", so overlapping alarms still restore it.
- **Not for shared computers.** The page has no login. Other web pages cannot reach it, but
  another user account on the same computer could. Your data folder is private (mode 0700).

## Security and privacy

- The page server listens on **127.0.0.1 only**. It checks the `Host` header (blocks DNS
  rebinding) and the `Origin` header, and every action needs a custom `X-Pollbell` header,
  which other web pages cannot send without a CORS preflight that pollbell never allows.
- Strict headers: `Content-Security-Policy` with `frame-ancestors 'none'` and
  `form-action 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`. The page builds text with `textContent` only, and opens
  only `http(s)` links.
- Requests to sites carry no cookies or accounts, only the headers you configure and a
  `User-Agent` that names pollbell and links here.
- The data folder `~/.pollbell/…` is created with mode 0700 and the files pollbell writes
  there with 0600.
- Config values are validated: ids, URLs (http/https; ntfy and webhooks https only), regexes,
  JSON paths, numbers and date ranges.

## Development

```bash
python3 -m unittest discover -s tests -t . -v        # 74 tests, no network needed
for f in examples/*.json; do python3 -m pollbell validate "$f"; done
python3 -m pollbell check examples/zion-campground.json   # live smoke test
```

```
pollbell/
├── pollbell/
│   ├── __main__.py          command line
│   ├── config.py            config loading and validation
│   ├── monitor.py           rounds, triggers, backoff, state, log
│   ├── server.py            local page and JSON API
│   ├── alarm.py             volume and siren
│   ├── notify.py            ntfy, desktop, webhooks
│   ├── net.py               HTTP helpers, RateLimited, NotFound
│   ├── probes/              http, fareharbor, nativeamericantours, recgov
│   └── web/                 index.html, i18n.json (English + 中文)
├── tests/                   unit tests with saved, trimmed API samples
├── examples/                ready-to-edit configs
├── docs/                    writing a probe, screenshots
└── Start pollbell.command   double-click launcher for macOS
```

CI runs the tests on Ubuntu and macOS with Python 3.9, 3.12 and 3.13.

## Responsible use

pollbell sends one request per target per round, about what one person refreshing a page
would send, and names itself in its `User-Agent`. Keep intervals reasonable, respect each
site's terms of service, and do not use it to hoard or resell what others are waiting for.
You are responsible for how you use it.

## License

[MIT](LICENSE)
