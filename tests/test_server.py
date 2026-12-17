import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from pollbell import monitor as monitormod, probes, server
from pollbell.config import Config, Watch

from . import fake


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probes.REGISTRY["fake"] = fake
        cfg = Config(name="t", watches=[Watch("a", "A", fake, {}, None)])
        with mock.patch.object(monitormod, "Alarm"):
            cls.monitor = monitormod.Monitor(cfg, tempfile.mkdtemp())
        cls.monitor.alarm.ringing, cls.monitor.alarm.available = False, True
        cls.monitor.send = mock.Mock()
        cls.srv = server.make_server(0, cls.monitor)
        cls.port = cls.srv.server_address[1]
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        probes.REGISTRY.pop("fake", None)

    def req(self, path, body=None, headers=None, host=None):
        h = {"Host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=h)
        try:
            with self.opener.open(r, timeout=5) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read(), e.headers

    def post(self, path, body=None, **kw):
        return self.req(path, {} if body is None else body, {"X-Pollbell": "1", **kw.pop("headers", {})}, **kw)

    def test_pages(self):
        code, body, headers = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"pollbell", body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(self.req("/i18n.json")[0], 200)
        self.assertEqual(json.loads(self.req("/api/state")[1])["app"], "pollbell")
        self.assertEqual(self.req("/../monitor.py")[0], 404)

    def test_rejects_foreign_host_and_origin(self):
        self.assertEqual(self.req("/api/state", host="evil.example")[0], 403)
        self.assertEqual(self.req("/api/state", host=f"evil.example:{self.port}")[0], 403)
        self.assertEqual(self.req("/api/state", headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.req("/api/state", headers={"Origin": f"http://localhost:{self.port}"})[0], 200)
        self.assertEqual(self.post("/api/check", headers={"Origin": "null"})[0], 403)

    def test_post_needs_custom_header(self):
        self.assertEqual(self.req("/api/check", {})[0], 403)
        self.assertEqual(self.post("/api/check")[0], 200)
        self.assertTrue(self.monitor.wake.is_set())

    def test_bad_bodies(self):
        self.assertEqual(self.post("/api/notify", b"not json")[0], 400)
        self.assertEqual(self.post("/api/notify", [1])[0], 400)
        self.assertEqual(self.post("/api/notify", {"id": "a", "on": "yes"})[0], 400)
        self.assertEqual(self.post("/api/notify", {"id": "zzz", "on": True})[0], 400)
        self.assertEqual(self.post("/api/notify", b"x" * 5000)[0], 400)
        self.assertEqual(self.post("/api/nope")[0], 404)

    def test_buttons(self):
        code, body, _ = self.post("/api/notify", {"id": "a", "on": False})
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(body)["watches"][0]["notify"])
        self.post("/api/test-notify")
        self.monitor.send.assert_called()
        self.post("/api/test-alarm")
        self.monitor.alarm.start.assert_called_with(5)
        self.post("/api/stop")
        self.monitor.alarm.stop.assert_called()


if __name__ == "__main__":
    unittest.main()
