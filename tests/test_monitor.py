import json
import os
import stat
import tempfile
import unittest
from datetime import date
from unittest import mock

from pollbell import monitor as monitormod, probes
from pollbell.config import Config, Webhook, Watch
from pollbell.net import RateLimited

from . import fake

D1, D2, D3 = date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)


def make(watches=None, today=D1, data_dir=None, **cfg):
    watches = watches or [Watch("a", "A", fake, {}, [D1, D2, D3])]
    c = Config(name="t", watches=watches, **cfg)
    with mock.patch.object(monitormod, "Alarm"):
        m = monitormod.Monitor(c, data_dir or tempfile.mkdtemp(), today=lambda: today)
    m.alarm.ringing, m.alarm.available = False, True
    m.send = mock.Mock()
    return m


class Base(unittest.TestCase):
    def setUp(self):
        fake.script.clear()
        fake.calls.clear()
        fake.rounds.clear()
        probes.REGISTRY["fake"] = fake

    def tearDown(self):
        probes.REGISTRY.pop("fake", None)


class NewTriggerTest(Base):
    def test_rings_once_per_new_item(self):
        m = make()
        fake.script[D2] = [("09:00", 2)]
        m.check_all()
        m.alarm.start.assert_called_once_with(600)
        m.send.assert_called_once()
        self.assertEqual(m.send.call_args[0][1], "2027-01-02: 09:00 (2 left)")
        m.check_all()                                   # still there: quiet
        self.assertEqual(m.send.call_count, 1)
        fake.script[D2] = [("09:00", 1), ("10:00", None)]
        m.check_all()                                   # only the new one is reported
        self.assertEqual(m.send.call_args[0][1], "2027-01-02: 10:00")
        fake.script[D2] = []
        m.check_all()
        fake.script[D2] = [("09:00", 1)]
        m.check_all()                                   # gone and back: rings again
        self.assertEqual(m.send.call_count, 3)

    def test_status_and_past_dates(self):
        m = make(today=D2)
        fake.script[D3] = [("x", None)]
        m.check_all()
        self.assertEqual([t["status"] for t in m.watches[0]["targets"]], ["past", "quiet", "hit"])
        self.assertEqual(fake.calls, [D2, D3])
        self.assertEqual(fake.rounds, [1])

    def test_notify_off_and_siren_off(self):
        m = make([Watch("a", "A", fake, {}, [D1], notify=False)])
        fake.script[D1] = [("x", None)]
        m.check_all()
        m.alarm.start.assert_not_called()
        m.send.assert_not_called()
        m = make([Watch("a", "A", fake, {}, [D1], siren=False)])
        m.check_all()
        m.alarm.start.assert_not_called()
        m.send.assert_called_once()

    def test_dedupe_survives_restart(self):
        d = tempfile.mkdtemp()
        fake.script[D1] = [("x", None)]
        make(data_dir=d).check_all()
        m2 = make(data_dir=d)
        m2.check_all()
        m2.send.assert_not_called()

    def test_toggle_is_saved_rearms_and_yields_to_config_changes(self):
        d = tempfile.mkdtemp()
        m = make([Watch("a", "A", fake, {}, [D1], notify=False)], data_dir=d)
        fake.script[D1] = [("x", None)]
        m.check_all()
        self.assertTrue(m.set_notify("a", True))
        self.assertFalse(m.set_notify("missing", True))
        m.check_all()
        m.send.assert_called_once()                   # re-armed: what is open now rings
        m2 = make([Watch("a", "A", fake, {}, [D1], notify=False)], data_dir=d)
        self.assertTrue(m2.watches[0]["notify"])      # page toggle kept
        m3 = make([Watch("a", "A", fake, {}, [D1], notify=True)], data_dir=d)
        m3.set_notify("a", False)
        m4 = make([Watch("a", "A", fake, {}, [D1], notify=False)], data_dir=d)
        self.assertFalse(m4.watches[0]["notify"])
        self.assertEqual(m4.topic, m.topic)           # topic persists


class ChangeTriggerTest(Base):
    def test_first_value_is_the_baseline_then_any_change_rings(self):
        m = make([Watch("p", "Price", fake, {}, None, trigger="change")])
        fake.script[None] = [("89.50", None)]
        m.check_all()
        m.send.assert_not_called()
        self.assertEqual(m.watches[0]["targets"][0]["status"], "same")
        m.check_all()
        m.send.assert_not_called()
        fake.script[None] = [("79.00", None)]
        m.check_all()
        m.send.assert_called_once()
        self.assertEqual(m.send.call_args[0][1], "79.00")
        self.assertEqual(m.watches[0]["targets"][0]["status"], "changed")
        changed = m.logs[-2]
        self.assertEqual(m.text(changed["code"], changed["args"]), "Price: Changed: 79.00 (was: 89.50)")
        fake.script[None] = []
        m.check_all()
        self.assertEqual(m.send.call_args[0][1], "Nothing found")


class FailureTest(Base):
    def test_rate_limit_skips_the_site_for_the_round_and_slows_down(self):
        m = make([Watch("a", "A", fake, {}, [D1, D2]), Watch("b", "B", fake, {}, [D1]),
                  Watch("c", "C", fake, {"site": "other.example"}, [D1])])
        fake.script[D1] = RateLimited("https://example.com/", 429)
        m.check_all()
        self.assertEqual(len(fake.calls), 2)          # A on D1, then C (other site)
        self.assertEqual([t["status"] for t in m.watches[0]["targets"]], ["error", "skipped"])
        self.assertEqual(m.watches[1]["targets"][0]["status"], "skipped")
        self.assertEqual(m.interval, 10)
        self.assertTrue(m.state()["slowed"])

    def test_a_watch_that_is_only_ever_skipped_still_reaches_the_failure_alert(self):
        m = make([Watch("a", "A", fake, {}, [D1]), Watch("b", "B", fake, {}, [D1])])
        fake.script[D1] = RateLimited("https://example.com/", 429)
        for _ in range(3):
            m.check_all()
        self.assertEqual([w["failures"] for w in m.watches], [3, 3])
        self.assertIsNone(m.watches[1]["checked"])
        self.assertEqual(m.send.call_count, 2)

    def test_other_errors_keep_interval(self):
        m = make()
        fake.script[D1] = OSError("boom")
        m.check_all()
        self.assertEqual(fake.calls, [D1, D2, D3])
        self.assertEqual(m.interval, 5)

    def test_failure_alert_after_three_rounds_once(self):
        m = make()
        fake.script[D1] = OSError("boom")
        for _ in range(5):
            m.check_all()
        m.send.assert_called_once()
        self.assertFalse(m.send.call_args[1]["urgent"])

    def test_a_crashing_round_does_not_end_the_thread(self):
        m = make(today=D1)
        days = iter([D1, D1, date(2027, 2, 1)])
        m.today = lambda: next(days, date(2027, 2, 1))
        m.wake = mock.Mock()
        with mock.patch.object(m, "check_all", side_effect=[RuntimeError("bug"), None]):
            m.run()
        self.assertTrue(m.finished)
        self.assertIn("round_failed", [l["code"] for l in m.logs])

    def test_channels_failures_are_contained(self):
        c = Config(name="t", watches=[Watch("a", "A", fake, {}, None)],
                   webhooks=[Webhook("https://hooks.example/x")])
        with mock.patch.object(monitormod, "Alarm"):
            m = monitormod.Monitor(c, tempfile.mkdtemp())
        import http.client
        with mock.patch.object(monitormod.notify, "ntfy", side_effect=http.client.IncompleteRead(b"")), \
                mock.patch.object(monitormod.notify, "webhook", side_effect=OSError("down")), \
                mock.patch.object(monitormod.notify, "desktop") as desk:
            m.send("t", "m")
        desk.assert_called_once()
        self.assertEqual([l["code"] for l in m.logs[-2:]], ["push_failed", "webhook_failed"])


class StateAndFilesTest(Base):
    def test_files_are_private(self):
        m = make()
        m.check_all()
        self.assertEqual(stat.S_IMODE(os.stat(m.data_dir).st_mode), 0o700)
        for f in ("state.json", "logs.jsonl"):
            self.assertEqual(stat.S_IMODE(os.stat(m.data_dir / f).st_mode), 0o600, f)

    def test_log_only_changes_and_rotate(self):
        m = make()
        m.check_all()
        m.check_all()
        codes = [l["code"] for l in m.logs]
        self.assertEqual(codes.count("result"), 3)      # unchanged results are not logged twice
        self.assertEqual(codes.count("round"), 2)
        with mock.patch.object(monitormod, "LOG_FILE_MAX", 10):
            m.log("info", "round", targets=1)
        self.assertLessEqual(len((m.data_dir / "logs.jsonl").read_text().splitlines()), monitormod.MAX_LOGS)

    def test_logs_render_in_both_languages_and_skip_bad_lines(self):
        d = tempfile.mkdtemp()
        m = make(data_dir=d)
        fake.script[D1] = [("09:00", 1)]
        m.check_all()
        with (m.data_dir / "logs.jsonl").open("a") as f:
            f.write('{cut short\n{"code": "evil"}\n')
        m2 = make(data_dir=d, language="zh")
        hit = next(l for l in m2.logs if l["level"] == "hit")
        self.assertEqual(m2.text(hit["code"], hit["args"]), "A 2027-01-01：找到：09:00（剩 1）")
        self.assertEqual(m.text(hit["code"], hit["args"]), "A 2027-01-01: Found: 09:00 (1 left)")
        self.assertNotIn("evil", [l["code"] for l in m2.logs])

    def test_state_shape(self):
        s = make([Watch("a", "A", fake, {}, None, trigger="change", siren=False)]).state()
        self.assertEqual(s["app"], "pollbell")
        w = s["watches"][0]
        self.assertEqual((w["probe"], w["trigger"], w["siren"]), ("fake", "change", False))
        self.assertEqual(w["targets"][0]["date"], None)
        self.assertTrue(s["channels"]["ntfy"].startswith("pollbell-"))
        json.dumps(s)

    def test_dated_run_finishes_and_calls_back(self):
        m = make(today=date(2027, 2, 1))
        m.on_finished = mock.Mock()
        m.run()
        self.assertTrue(m.finished)
        m.on_finished.assert_called_once()
        self.assertEqual(fake.calls, [])

    def test_jitter(self):
        m = make()
        m.wake = mock.Mock()
        days = iter([D1, date(2027, 2, 1)])
        m.today = lambda: next(days, date(2027, 2, 1))
        with mock.patch.object(m, "check_all"):
            m.run()
        self.assertTrue(270 <= m.wake.wait.call_args[0][0] <= 330)


class TextTest(unittest.TestCase):
    def test_languages_have_the_same_keys(self):
        self.assertEqual(monitormod.TEXT["en"].keys(), monitormod.TEXT["zh"].keys())

    def test_page_and_code_only_use_known_keys(self):
        import re
        html = (monitormod.WEB / "index.html").read_text()
        keys = set(re.findall(r"data-t=\"(\w+)\"", html)) | set(re.findall(r"\bt\('(\w+)'[,)]", html))
        src = "".join(p.read_text() for p in monitormod.WEB.parent.glob("*.py"))
        logged = {"log_" + c for c in re.findall(r'log\("\w+", "(\w+)"', src)}
        self.assertGreater(len(logged), 10)
        self.assertEqual((keys | logged) - monitormod.TEXT["en"].keys(), set())


if __name__ == "__main__":
    unittest.main()
