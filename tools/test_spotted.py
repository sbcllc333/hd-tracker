#!/usr/bin/env python3
"""Spotted Jacksonville/Lake City community-lead parser (no network)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spotted as Sp
import feed as F

FIX = Path(__file__).parent / "testdata" / "spotted_fixture.html"

STORES = [
    {"id": "6346", "name": "Lane Ave / Normandy", "short": "Normandy"},
    {"id": "6351", "name": "North Jax (Lem Turner)", "short": "Lem Turner"},
    {"id": "0226", "name": "Southside Blvd", "short": "Southside"},
    {"id": "6890", "name": "Oakleaf (Crosshill Blvd)", "short": "Oakleaf"},
    {"id": "6365", "name": "Atlantic Blvd (at Girvin)", "short": "Atlantic"},
    {"id": "6974", "name": "Jacksonville Beach (3rd St S)", "short": "Jax Beach"},
    {"id": "6864", "name": "Lake City (SW Home Depot Dr)", "short": "Lake City"},
    {"id": "0275", "name": "Orange Park (Wells Rd)", "short": "Orange Park"},
]
NAMES = {s["id"]: s["short"] for s in STORES}


class MatchTests(unittest.TestCase):
    def test_maps_jacksonville_and_lake_city(self):
        self.assertEqual(Sp.match_store("Jacksonville Lane Ave"), "6346")
        self.assertEqual(Sp.match_store("Atlantic And Girvin"), "6365")
        self.assertEqual(Sp.match_store("Southside"), "0226")
        self.assertEqual(Sp.match_store("North Jacksonville"), "6351")
        self.assertEqual(Sp.match_store("Lake City"), "6864")
        self.assertEqual(Sp.match_store("Jacksonville Beach"), "6974")
        self.assertEqual(Sp.match_store("Home Depot Lake City 215 Sw Home Depot Drive, 32025"), "6864")

    def test_rejects_orange_park_and_unknown(self):
        self.assertIsNone(Sp.match_store("Orange Park"))
        self.assertIsNone(Sp.match_store("Home Depot Orange Park 1919 Wells Rd, 32073"))
        self.assertIsNone(Sp.match_store("Regency Square"))
        self.assertIsNone(Sp.match_store("Fleming Island"))
        self.assertIsNone(Sp.match_store(""))
        self.assertIsNone(Sp.match_store("Miami"))


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.html = FIX.read_text()
        self.leads = Sp.parse_page(self.html, "2026-11-28", NAMES)

    def test_keeps_only_allowed_stores(self):
        ids = {x["store_id"] for x in self.leads}
        self.assertTrue(ids <= Sp.ALLOWED_IDS)
        self.assertNotIn("0275", ids)  # Orange Park
        self.assertIn("6346", ids)
        self.assertIn("6864", ids)
        self.assertIn("6974", ids)
        self.assertIn("6365", ids)
        self.assertIn("0226", ids)
        self.assertIn("6351", ids)
        for x in self.leads:
            self.assertFalse(x["confirmed_at_register"])
            self.assertEqual(x["source"], "community")
            self.assertTrue(x["tag"].startswith("community lead · "))
            self.assertIn("reported 2026-11-28", x["tag"])
            self.assertTrue(x["from_spotted"])

    def test_sample_items(self):
        by = {(x["name"], x["store_id"]): x for x in self.leads}
        ry = by[("RYOBI LVT/LVP Cutting Guide and Knife Kit", "6346")]
        self.assertEqual(ry["reported_price"], 2.0)
        self.assertEqual(ry["was"], 19.97)
        self.assertEqual(ry["pct"], 90)
        self.assertEqual(ry["qty"], 4)
        self.assertEqual(ry["tag"], "community lead · Normandy · reported 2026-11-28")
        # Regency Square-only item must not appear
        self.assertFalse(any(x["name"].startswith("Delta Pro-Series") for x in self.leads))
        self.assertIn(("John Deere 48 in. 3-in-1 Mower Blade for Lawn Mowers", "6346"), by)
        lc = by[("Swiffer - WetJet Wood Mopping Refill Pads Unscented (20-Count)", "6864")]
        self.assertEqual(lc["reported_price"], 1.6)
        self.assertEqual(lc["pct"], 89)
        beach = by[("Ring Wired Video Doorbell with Chime (2nd Gen)", "6974")]
        self.assertEqual(beach["reported_price"], 7.0)
        self.assertFalse(any(x["store_id"] == "0275" for x in self.leads))
        # Department chips filter community leads by group, so every lead must have one.
        self.assertTrue(all(x.get("group") for x in self.leads))
        self.assertEqual(ry["group"], F.dept_group("", ry["name"]))
        self.assertEqual(beach["group"], "Electrical")
        self.assertEqual(by[("John Deere 48 in. 3-in-1 Mower Blade for Lawn Mowers", "6346")]["group"], "Garden")

    def test_item_with_no_store_is_dropped(self):
        html = '''<article class="pc-card pc-item"><h3 class="pc-item-name">No Store Item</h3>
            <div class="pc-price-row"><b class="pc-num pc-price">$0.15</b></div></article>'''
        self.assertEqual(Sp.parse_page(html, "2026-11-28", NAMES), [])

    def test_fetch_uses_opener_and_skips_network(self):
        html = FIX.read_text()
        calls = []

        def opener(url):
            calls.append(url)
            return html

        slept = []
        leads = Sp.fetch_allowed("2026-11-28", STORES, opener=opener, sleep=lambda s: slept.append(s))
        self.assertEqual(calls, list(Sp.PAGES))
        self.assertEqual(slept, [2, 2])
        self.assertTrue(leads)
        self.assertTrue(all(x["store_id"] in Sp.ALLOWED_IDS for x in leads))



class OutputTests(unittest.TestCase):
    def test_build_output_keeps_tag_and_is_not_a_deal(self):
        import leads_lib as L
        import feed as F
        html = FIX.read_text()
        extra = Sp.parse_page(html, "2026-11-28", NAMES)
        book = L.empty_book()
        out = L.build_output(book, cfg={"stores": STORES, "walmart_enabled": False},
                             feed=F.empty_feed(), extra_leads=extra)
        spotted = [i for i in out["items"] if i.get("from_spotted") or str(i.get("id","")).startswith("spotted-")]
        self.assertTrue(spotted)
        self.assertTrue(all(i.get("tag", "").startswith("community lead · ") for i in spotted))
        self.assertTrue(all(not i.get("confirmed") for i in spotted))
        deal_ids = {d["id"] for d in out["deals"]}
        self.assertTrue(deal_ids.isdisjoint({i["id"] for i in spotted}))
        self.assertFalse(any(i["store_id"] == "0275" for i in spotted))


if __name__ == "__main__":

    unittest.main()
