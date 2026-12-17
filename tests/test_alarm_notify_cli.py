import io
import json
import socket
import tempfile
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from pollbell import alarm, notify
from pollbell.__main__ import data_dir_for, main
from pollbell.config import Webhook, load

from .helpers import ROOT


class AlarmTest(unittest.TestCase):
    def test_siren_is_a_loud_two_second_wav(self):
        path = alarm.make_siren(tempfile.mkdtemp())
        with wave.open(str(path)) as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getnframes()), (1, 44100, 88200))
            frames = w.readframes(2000)
        peak = max(abs(int.from_bytes(frames[i:i + 2], "little", signed=True)) for i in range(0, 4000, 2))
        self.assertGreater(peak, 30000)

    def test_restore_volume(self):
        with mock.patch.object(alarm, "osascript") as osa:
            alarm.restore_volume("output volume:13, input volume:50, alert volume:100, output muted:true", print)
            osa.assert_called_once_with("set volume output volume 13 with output muted")
        with mock.patch.object(alarm, "osascript") as osa:
            alarm.restore_volume("output volume:missing value, output muted:missing value", print)
            osa.assert_not_called()

    def ring(self, data_dir):
        calls = []
        with mock.patch.object(alarm, "IS_MAC", True), \
                mock.patch.object(alarm, "player_command", return_value=["true"]), \
                mock.patch.object(alarm, "osascript", side_effect=lambda *a: calls.append(a) or
                                  "output volume:6, output muted:false"):
            a = alarm.Alarm(print, data_dir)
            a.start(1)
            self.assertTrue(a.ringing)
            a.stop()
        self.assertFalse(a.ringing)
        return calls

    def test_ring_raises_volume_then_restores(self):
        d = Path(tempfile.mkdtemp())
        calls = self.ring(d)
        self.assertEqual(calls[1], ("set volume output volume 100 without output muted",))
        self.assertEqual(calls[-1], ("set volume output volume 6 without output muted",))
        self.assertFalse((d / "volume-before-alarm.txt").exists())

    def test_two_alarms_do_not_leave_the_volume_at_maximum(self):
        d = Path(tempfile.mkdtemp())
        (d / "volume-before-alarm.txt").write_text("output volume:9, output muted:false")
        calls = []
        with mock.patch.object(alarm, "IS_MAC", True), \
                mock.patch.object(alarm, "player_command", return_value=["true"]), \
                mock.patch.object(alarm, "osascript", side_effect=lambda *a: calls.append(a) or
                                  "output volume:100, output muted:false"), \
                mock.patch.object(alarm, "restore_volume") as restore:
            a = alarm.Alarm(print, d)  # startup restores the leftover, as after a crash
            (d / "volume-before-alarm.txt").write_text("output volume:9, output muted:false")  # another alarm ringing
            a.start(1)
            a.stop()
        self.assertEqual(restore.call_args[0][0], "output volume:9, output muted:false")
        self.assertNotIn(("get volume settings",), calls)

    def test_volume_left_by_a_killed_run_is_restored_at_start(self):
        d = Path(tempfile.mkdtemp())
        (d / "volume-before-alarm.txt").write_text("output volume:22, output muted:false")
        with mock.patch.object(alarm, "osascript") as osa, mock.patch.object(alarm, "player_command", return_value=None):
            alarm.Alarm(print, d)
        osa.assert_called_once_with("set volume output volume 22 without output muted")
        self.assertFalse((d / "volume-before-alarm.txt").exists())

    def test_no_player_means_silent(self):
        with mock.patch.object(alarm, "player_command", return_value=None):
            a = alarm.Alarm(print, tempfile.mkdtemp())
        self.assertFalse(a.available)
        a.start(5)
        self.assertFalse(a.ringing)


class NotifyTest(unittest.TestCase):
    def sent(self, fn, *args):
        with mock.patch.object(notify, "_post") as post:
            fn(*args)
        return post.call_args[0]

    def test_ntfy(self):
        url, body = self.sent(notify.ntfy, "https://ntfy.sh", "topic-abc", "T", "M", "https://x", True)
        self.assertEqual(url, "https://ntfy.sh/")
        self.assertEqual((body["topic"], body["priority"], body["click"]), ("topic-abc", 5, "https://x"))

    def test_webhook_formats(self):
        _, body = self.sent(notify.webhook, Webhook("https://h", "slack"), "T", "M", "https://x")
        self.assertEqual(body, {"text": "T\nM\nhttps://x"})
        _, body = self.sent(notify.webhook, Webhook("https://h", "discord"), "T", "M" * 3000)
        self.assertEqual(len(body["content"]), 2000)
        _, body = self.sent(notify.webhook, Webhook("https://h"), "T", "M", None, False)
        self.assertEqual(body, {"title": "T", "message": "M", "url": None, "urgent": False, "source": "pollbell"})


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_validate(self):
        code, out = self.run_cli("validate", str(ROOT / "examples/antelope-canyon.json"))
        self.assertEqual((code, "3 watch(es), 9 target(s)" in out), (0, True))
        code, out = self.run_cli("validate", "/nonexistent.json")
        self.assertEqual(code, 2)
        self.assertIn("Config error", out)

    def test_bare_config_means_run(self):
        with mock.patch("pollbell.__main__.cmd_run", return_value=0) as run:
            self.assertEqual(self.run_cli(str(ROOT / "examples/new-release.json"))[0], 0)
        run.assert_called_once()

    def test_check_prints_and_reports_failure(self):
        from pollbell.probes import http
        with mock.patch.object(http, "request", side_effect=OSError("offline")):
            code, out = self.run_cli("check", str(ROOT / "examples/new-release.json"))
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)
        with mock.patch.object(http, "request", return_value=json.dumps({"info": {"version": "9.9"}}).encode()):
            code, out = self.run_cli("check", str(ROOT / "examples/new-release.json"))
        self.assertEqual(code, 0)
        self.assertIn("FOUND 9.9", out)

    def test_all_dates_past(self):
        f = Path(tempfile.mkdtemp()) / "old.json"
        f.write_text(json.dumps({"dates": ["2020-01-01"], "watches": [
            {"probe": "fareharbor", "params": {"company": "x", "item": 1}}]}))
        code, out = self.run_cli("validate", str(f))
        self.assertEqual(code, 0)
        self.assertIn("already passed", out)
        code, out = self.run_cli("run", str(f), "--no-open")
        self.assertEqual(code, 2)

    def test_fareharbor_items_errors_are_clean(self):
        code, out = self.run_cli("fareharbor-items", "../etc")
        self.assertEqual(code, 1)
        from pollbell.probes import fareharbor
        with mock.patch.object(fareharbor, "get_json", side_effect=OSError("offline")):
            code, out = self.run_cli("fareharbor-items", "somecompany")
        self.assertEqual(code, 1)
        self.assertIn("offline", out)

    def test_busy_port_is_a_clean_error(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        try:
            code, out = self.run_cli("run", str(ROOT / "examples/new-release.json"), "--port", str(port), "--no-open",
                                     "--data-dir", tempfile.mkdtemp())
        finally:
            sock.close()
        self.assertEqual(code, 1)
        self.assertIn(f"port {port}", out)

    def test_data_dir_differs_per_config_path(self):
        a = load(ROOT / "examples/new-release.json")
        d1 = data_dir_for(a, None)
        a.path = Path(tempfile.mkdtemp()) / "new-release.json"
        self.assertNotEqual(d1, data_dir_for(a, None))
        self.assertTrue(d1.name.startswith("new-release-"))


if __name__ == "__main__":
    unittest.main()
