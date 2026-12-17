import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from pollbell import config

from .helpers import ROOT


def write(data):
    f = Path(tempfile.mkdtemp()) / "c.json"
    f.write_text(data if isinstance(data, str) else json.dumps(data))
    return f


FH = {"id": "a", "probe": "fareharbor", "params": {"company": "x", "item": 1}}
HTTP = {"id": "h", "probe": "http", "params": {"url": "https://example.com/"}}
BASE = {"dates": ["2027-01-01"], "watches": [FH]}


class ConfigTest(unittest.TestCase):
    def load(self, **changes):
        return config.load(write({**BASE, **changes}))

    def test_defaults(self):
        c = self.load()
        self.assertEqual((c.interval, c.slow_interval, c.port, c.language), (5, 10, 8765, "en"))
        self.assertEqual((c.ntfy_server, c.ntfy_topic, c.desktop, c.siren_seconds), ("https://ntfy.sh", "", True, 600))
        w = c.watches[0]
        self.assertEqual((w.dates, w.trigger, w.notify, w.siren), ([date(2027, 1, 1)], "new", True, True))

    def test_undated_watch_runs_until_stopped(self):
        c = config.load(write({"watches": [HTTP]}))
        self.assertIsNone(c.watches[0].dates)
        self.assertIsNone(c.last_date)
        c = config.load(write({"watches": [dict(HTTP, dates=["2027-05-01"])]}))
        self.assertEqual(c.last_date, date(2027, 5, 1))

    def test_date_placeholder_needs_dates(self):
        w = dict(HTTP, params={"url": "https://example.com/{date}"})
        with self.assertRaisesRegex(ValueError, "no 'dates'"):
            config.load(write({"watches": [w]}))
        config.load(write({"dates": ["2027-01-01"], "watches": [w]}))

    def test_unreadable_path_is_a_clean_error(self):
        with self.assertRaisesRegex(ValueError, "cannot read"):
            config.load(tempfile.mkdtemp())

    def test_dated_probe_needs_dates(self):
        with self.assertRaisesRegex(ValueError, "needs 'dates'"):
            config.load(write({"watches": [FH]}))

    def test_date_ranges(self):
        c = self.load(dates=["2027-01-03", "2027-01-01..2027-01-02", "2027-01-02"])
        self.assertEqual(c.watches[0].dates, [date(2027, 1, d) for d in (1, 2, 3)])

    def test_notify(self):
        c = self.load(notify={"ntfy": False, "desktop": False, "siren_seconds": 0,
                              "webhooks": [{"url": "https://hooks.slack.com/x", "format": "slack"}]})
        self.assertEqual((c.ntfy_server, c.desktop, c.siren_seconds), (None, False, 0))
        self.assertEqual((c.webhooks[0].url, c.webhooks[0].format), ("https://hooks.slack.com/x", "slack"))
        c = self.load(notify={"ntfy": {"server": "https://ntfy.example.com/", "topic": "my-own-topic-123"}})
        self.assertEqual((c.ntfy_server, c.ntfy_topic), ("https://ntfy.example.com", "my-own-topic-123"))

    def test_examples_are_valid(self):
        files = list((ROOT / "examples").glob("*.json"))
        self.assertGreaterEqual(len(files), 5)
        for f in files:
            with self.subTest(f.name):
                config.load(f)

    def test_errors(self):
        bad = [
            "{not json", [], {"watches": []}, {"watches": "x"},
            {**BASE, "dates": ["2027-13-01"]}, {**BASE, "dates": ["2027-02-01..2027-01-01"]},
            {**BASE, "dates": []}, {**BASE, "interval_minutes": 0.5}, {**BASE, "language": "fr"},
            {**BASE, "name": 5},
            {**BASE, "notify": {"ntfy": {"server": "http://insecure"}}},
            {**BASE, "notify": {"ntfy": {"server": 5}}},
            {**BASE, "notify": {"ntfy": {"topic": "short"}}},
            {**BASE, "notify": {"ntfy": "yes"}},
            {**BASE, "notify": {"webhooks": [{"url": "http://plain"}]}},
            {**BASE, "notify": {"webhooks": [{"url": "https://a", "format": "teams"}]}},
            {**BASE, "notify": {"desktop": "no"}},
            {**BASE, "watches": [{"probe": "nope"}]},
            {**BASE, "watches": [dict(FH, id="a b")]},
            {**BASE, "watches": [FH, FH]},
            {**BASE, "watches": [dict(FH, params={"company": "x"})]},
            {**BASE, "watches": [dict(FH, trigger="sometimes")]},
            {**BASE, "watches": [dict(FH, siren="loud")]},
            {**BASE, "watches": [dict(FH, name="")]},
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(ValueError):
                config.load(write(data))

    def test_missing_file(self):
        with self.assertRaises(ValueError):
            config.load("/nonexistent/pollbell.json")


if __name__ == "__main__":
    unittest.main()
