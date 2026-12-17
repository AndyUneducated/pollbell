import json
import unittest
from datetime import date
from unittest import mock

from pollbell.probes import http

DAY = date(2026, 12, 24)


def run(response, day=None, **params):
    p = http.validate({"url": "https://example.com/x?d={date}", **params})
    raw = (response if isinstance(response, str) else json.dumps(response)).encode()
    with mock.patch.object(http, "request", return_value=raw) as req:
        return http.observe(p, day), req


class RegexTest(unittest.TestCase):
    def test_each_match_is_an_item(self):
        obs, req = run("<li>Size 9: in stock</li><li>Size 10: sold out</li><li>Size 11: in stock</li>",
                       day=DAY, regex=r"Size (\d+): in stock")
        self.assertEqual(list(obs.items), ["9", "11"])
        self.assertEqual(req.call_args[0][:2], ("https://example.com/x?d=2026-12-24", "GET"))

    def test_invert_with_require(self):
        self.assertEqual(run("Tickets: Sold out. Example", regex="Sold out", invert=True)[0].items, {})
        self.assertEqual(run("Tickets: on sale", regex="Sold out", invert=True)[0].items, {"(no match)": None})
        with self.assertRaises(ValueError):  # maintenance page must not look like "sold out is gone"
            run("Down for maintenance", regex="Sold out", invert=True, require="Tickets:")


class JsonTest(unittest.TestCase):
    DATA = {"data": {"price": "89.50", "stock": 0, "items": [
        {"name": "A", "left": 0}, {"name": "B", "left": 3}, {"name": "C", "left": 1}]}}

    def items(self, **params):
        return list(run(self.DATA, **params)[0].items)

    def test_paths(self):
        self.assertEqual(self.items(json="data.price"), ["89.50"])
        self.assertEqual(self.items(json="data.items[1].name"), ["B"])
        self.assertEqual(self.items(json="data.items[-1].name"), ["C"])
        self.assertEqual(self.items(json="data.items[*].name"), ["A", "B", "C"])
        self.assertEqual(self.items(json="data.items[*]")[0], '{"left": 0, "name": "A"}')
        self.assertEqual(self.items(json="data.missing", allow_missing=True), [])
        for path in ("data.missing", "data.items[9].name", "data.price.x"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "found nothing"):
                self.items(json=path)  # a renamed field must not look like "nothing found"

    def test_conditions(self):
        self.assertEqual(self.items(json="data.price", below=90), ["89.50"])
        self.assertEqual(self.items(json="data.price", above=90), [])
        self.assertEqual(self.items(json="data.stock", above=0), [])
        self.assertEqual(self.items(json="data.items[*].left", above=0), ["3", "1"])
        self.assertEqual(self.items(json="data.price", equals=89.5), ["89.50"])
        self.assertEqual(self.items(json="data.items[*].name", not_equals="A"), ["B", "C"])
        self.assertEqual(self.items(json="data.items[*]", contains='"left": 3'), ['{"left": 3, "name": "B"}'])

    def test_bad_json_is_an_error(self):
        with self.assertRaises(ValueError):
            run("<html>not json</html>", json="data.price")


class FingerprintAndRequestTest(unittest.TestCase):
    def test_whole_response_fingerprint(self):
        a = run("version 1")[0].items
        self.assertEqual(a, run("version 1")[0].items)
        self.assertNotEqual(a, run("version 2")[0].items)
        self.assertTrue(next(iter(a)).startswith("content "))

    def test_post_with_json_body_and_headers(self):
        _, req = run("ok", day=DAY, method="post", headers={"X-Key": "1"}, body={"date": "{date}", "n": 2})
        url, method, headers, data = req.call_args[0][:4]
        self.assertEqual((method, headers["Content-Type"], headers["X-Key"]), ("POST", "application/json", "1"))
        self.assertEqual(json.loads(data), {"date": "2026-12-24", "n": 2})
        p = http.validate({"url": "https://a.example/", "method": "POST"})
        self.assertIsNone(http.link(p, None))  # a POST endpoint is not a page to open

    def test_link_never_defaults_to_a_url_with_a_query(self):
        self.assertIsNone(http.link(http.validate({"url": "https://a.example/x?apikey=SECRET"}), None))
        self.assertEqual(http.link(http.validate({"url": "https://a.example/x"}), None), "https://a.example/x")
        p = http.validate({"url": "https://a.example/x?k=1", "link": "https://a.example/page"})
        self.assertEqual(http.link(p, None), "https://a.example/page")

    def test_validate(self):
        bad = [{"url": "file:///etc/passwd"}, {"url": "https://a", "regex": "("},
               {"url": "https://a", "regex": "x", "json": "a"}, {"url": "https://a", "above": 1},
               {"url": "https://a", "json": "a", "above": "1"}, {"url": "https://a", "json": "a", "above": 1, "below": 2},
               {"url": "https://a", "json": "a..b"}, {"url": "https://a", "json": "a[x]"},
               {"url": "https://a", "method": "DELETE"}, {"url": "https://a", "headers": {"a": 1}},
               {"url": "https://a", "invert": "yes"}, {"url": "https://a", "link": "javascript:alert(1)"},
               {"url": "https://a", "headers": {"X": "a\r\nInjected: 1"}}, {"url": "https://a", "date_format": 5},
               {"url": "https://a", "allow_missing": 1}]
        for params in bad:
            with self.subTest(params=params), self.assertRaises(ValueError):
                http.validate(params)

    def test_site(self):
        self.assertEqual(http.site(http.validate({"url": "https://shop.example.com:8443/p"})), "shop.example.com")


if __name__ == "__main__":
    unittest.main()
