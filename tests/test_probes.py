import unittest
from datetime import date
from unittest import mock

from pollbell import probes
from pollbell.probes import fareharbor, nativeamericantours, recgov
from pollbell.probes.base import MAX_ITEMS, observation
from pollbell.net import NotFound

from .helpers import fixture, patch_get_json

DAY = date(2026, 12, 24)


class FareHarborTest(unittest.TestCase):
    params = fareharbor.validate({"company": "lowerantelopecanyon", "item": "758355"})

    def test_only_bookable_times_are_items(self):
        with patch_get_json(fareharbor, fixture("fareharbor.json")) as get:
            obs = fareharbor.observe(self.params, DAY)
        self.assertEqual(obs, ({"09:15": None, "10:15": None}, 4))
        self.assertIn("/items/758355/availabilities/date/2026-12-24/", get.call_args[0][0])

    def test_api_change_fails_loudly(self):
        with patch_get_json(fareharbor, {"availabilities": [{"start_at": "2026-12-24T09:00:00"}]}):
            with self.assertRaises(KeyError):
                fareharbor.observe(self.params, DAY)

    def test_validate_and_link(self):
        self.assertEqual(self.params, {"company": "lowerantelopecanyon", "item": 758355})
        for bad in ({"item": 1}, {"company": "a/b", "item": 1}, {"company": "x", "item": "one"},
                    {"company": "x", "item": True}):
            with self.assertRaises(ValueError):
                fareharbor.validate(bad)
        self.assertEqual(fareharbor.link(self.params, DAY), "https://fareharbor.com/embeds/book/"
                         "lowerantelopecanyon/items/758355/calendar/2026/12/?full-items=yes")
        self.assertEqual(fareharbor.site(self.params), "fareharbor.com")


class NativeAmericanToursTest(unittest.TestCase):
    params = nativeamericantours.validate({"operator": "kens", "package": 2})

    def test_seats_left_is_seats_minus_booked(self):
        with patch_get_json(nativeamericantours, fixture("nativeamericantours.json")):
            obs = nativeamericantours.observe(self.params, DAY)
        # 09:00 full; 10:30 has dd as a string; 12:00 one left; 13:30 closed
        self.assertEqual(obs, ({"10:30": 2, "12:00": 1}, 4))

    def test_404_slot_not_found_means_nothing_that_day(self):
        err = NotFound("u", b'{"message":"Slot Not Found"}')
        with mock.patch.object(nativeamericantours, "get_json", side_effect=err):
            self.assertEqual(nativeamericantours.observe(self.params, DAY), ({}, 0))
        with mock.patch.object(nativeamericantours, "get_json", side_effect=NotFound("u", b"<html>")):
            with self.assertRaises(NotFound):
                nativeamericantours.observe(self.params, DAY)

    def test_link_and_site(self):
        self.assertEqual(nativeamericantours.link(self.params, DAY),
                         "https://book.nativeamericantours.com/?tid=kens&oid=1&pid=2&date=20261224")
        self.assertEqual(nativeamericantours.site(self.params), "kens.nativeamericantours.com")


class RecGovTest(unittest.TestCase):
    def setUp(self):
        recgov.new_round()

    def observe(self, day, **params):
        p = recgov.validate({"campground": 232445, **params})
        with patch_get_json(recgov, fixture("recgov_march.json")) as get:
            return recgov.observe(p, day), get

    def test_one_night(self):
        self.assertEqual(self.observe(date(2027, 3, 7))[0], ({"E004": None}, 3))

    def test_multi_night_needs_every_night(self):
        self.assertEqual(self.observe(date(2027, 3, 4), nights=2)[0].items, {"E001": None})

    def test_filters(self):
        self.assertEqual(self.observe(date(2027, 3, 1), sites=["E002"])[0], ({"E002": None}, 1))
        self.assertEqual(self.observe(date(2027, 3, 1), loops=["Other"])[0], ({}, 0))

    def test_one_request_per_month_per_round(self):
        p = recgov.validate({"campground": 232445})
        with patch_get_json(recgov, fixture("recgov_march.json")) as get:
            for d in (1, 2, 3):
                recgov.observe(p, date(2027, 3, d))
            self.assertEqual(get.call_count, 1)
            recgov.new_round()  # next round (or "Check now") fetches fresh data
            recgov.observe(p, date(2027, 3, 1))
            self.assertEqual(get.call_count, 2)
        self.assertIn("start_date=2027-03-01T00", get.call_args[0][0])

    def test_validate(self):
        for bad in ({}, {"campground": 1, "nights": 0}, {"campground": 1, "sites": "A1"}):
            with self.assertRaises(ValueError):
                recgov.validate(bad)


class ObservationTest(unittest.TestCase):
    def test_labels_are_bounded(self):
        obs = observation([(i, None) for i in range(500)] + [("x" * 999, 1)])
        self.assertEqual(len(obs.items), MAX_ITEMS)
        self.assertEqual(list(obs.items)[:2], ["0", "1"])
        self.assertEqual(len(next(iter(observation([("y" * 999, None)]).items))), 200)


class RegistryTest(unittest.TestCase):
    def test_every_probe_has_the_interface(self):
        for name, module in probes.REGISTRY.items():
            self.assertEqual(module.NAME, name)
            self.assertIsInstance(module.NEEDS_DATE, bool)
            for fn in ("validate", "observe", "link", "site"):
                self.assertTrue(callable(getattr(module, fn)), f"{name}.{fn}")

    def test_unknown_probe(self):
        for bad in ("nope", None, ["http"]):
            with self.assertRaises(ValueError):
                probes.get(bad)


if __name__ == "__main__":
    unittest.main()
