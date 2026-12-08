#!/usr/bin/env python3
"""Tests for the daily deep-clearance feed (no network: Apify calls are faked)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feed as F
import leads_lib as L

CFG = {"stores": [
    {"id": "0275", "name": "Orange Park (Wells Rd)", "short": "Orange Park", "zip": "32073", "retailer": "homedepot"},
    {"id": "6346", "name": "Lane Ave / Normandy", "short": "Normandy", "zip": "32205", "retailer": "homedepot"},
    {"id": "6864", "name": "Lake City", "short": "Lake City", "zip": "32025", "retailer": "homedepot"},
], "walmart_enabled": False, "feed": {"retry_passes": 0}}
STORES = CFG["stores"]


def row(pid, price, was, pct=None, store="6346", **kw):
    r = {"type": "product", "itemId": pid, "title": f"Item {pid}", "brand": "Vigoro", "model": "M1",
         "storeSku": "100" + pid[-4:], "upc": "0123456" + pid[-5:], "price": price, "regularPrice": was,
         "discountPercent": pct, "storeQuantity": 3, "isClearance": True, "storeId": store,
         "image": "https://images.thdstatic.com/x_400.jpg", "url": f"https://www.homedepot.com/p/Item/{pid}?x=1",
         "department": "Garden"}
    r.update(kw)
    return r


class FakeApify:
    """Answers the Apify REST calls feed.py makes."""
    def __init__(self, by_kind, used=1.0, cap=5.0, fail=False, end_at=None):
        self.by_kind, self.used, self.cap, self.fail, self.end_at, self.calls = by_kind, used, cap, fail, end_at, []

    def __call__(self, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        if path == "/users/me/limits":
            cycle = {}
            if self.end_at:
                cycle["endAt"] = self.end_at
            return {"data": {"current": {"monthlyUsageUsd": self.used}, "limits": {"maxMonthlyUsageUsd": self.cap},
                             "monthlyUsageCycle": cycle}}
        if method == "POST":
            if self.fail:
                raise RuntimeError("HTTP Error 402: Payment Required")
            kind = "category" if body.get("categoryUrls") else "keywords"
            store = body["storeIds"][0]
            self.last = (kind, store)
            return {"data": {"id": "run1", "status": "SUCCEEDED", "defaultDatasetId": "ds1", "usageTotalUsd": 0.05}}
        if path.startswith("/datasets/"):
            kind, store = self.last
            return [dict(r, storeId=store) for r in self.by_kind.get(kind, [])]
        if path.startswith("/actor-runs/"):
            return {"data": {"id": "run1", "status": "SUCCEEDED", "defaultDatasetId": "ds1", "usageTotalUsd": 0.05}}
        raise AssertionError(path)


class HelperTests(unittest.TestCase):
    def test_pct_off(self):
        self.assertEqual(F.pct_off(0.10, 16.97), 99)
        self.assertEqual(F.pct_off(5, 10, 50.4), 50)
        self.assertEqual(F.pct_off(10, None), 0)
        self.assertEqual(F.pct_off(12, 10), 0)

    def test_penny_stage(self):
        self.assertEqual(F.penny_stage(0.01), "penny")
        self.assertEqual(F.penny_stage(83.03, 75), "")            # .03 ending + 75% with no markdown seen
        self.assertEqual(F.penny_stage(4.03, 92), "late")         # 90%+ off
        self.assertEqual(F.penny_stage(61.01, 60), "")            # a .01 ending is not a penny
        self.assertEqual(F.penny_stage(9.06, 85), "")             # endings never tag on their own
        self.assertEqual(F.penny_stage(20.0, 78, [["2026-11-10", 40.0], ["2026-11-17", 20.0]]), "late")  # step-down
        self.assertEqual(F.penny_stage(0.50, 60), "")
        self.assertEqual(F.penny_stage(0.50, 97), "late")
        self.assertEqual(F.penny_stage(12.97, 60), "")

    def test_penny_signals(self):
        st, sc, why = F.penny_signals({"price": 3.0, "pct": 92, "qty": 2})
        self.assertEqual(st, "late")
        self.assertTrue(any("92% off" in w for w in why))
        self.assertEqual(F.penny_signals({"price": 30.0, "pct": 60, "qty": 4})[0], "")
        self.assertEqual(F.penny_signals({"price": 30.0, "pct": 60, "qty": 0})[0], "weak")
        a = F.penny_signals({"price": 3.0, "pct": 92, "qty": 2})[1]
        b = F.penny_signals({"price": 3.03, "pct": 92, "qty": 2})[1]
        self.assertEqual(b - a, 1)                                 # .03 is only a tiebreak
        self.assertGreater(a, F.penny_signals({"price": 3.0, "pct": 92, "qty": 0})[1])   # qty 0 demoted

    def test_parse_row(self):
        it = F.parse_row(row("317848340", 0.10, 16.97, aisle="12", bay="004"), "6346")
        self.assertEqual(it["pct"], 99)
        self.assertEqual(it["sku"], "1008340")
        self.assertEqual(it["link"], "https://www.homedepot.com/p/Item/317848340")
        self.assertEqual((it["aisle"], it["bay"]), ("12", "004"))
        self.assertEqual(it["qty"], 3)
        self.assertIsNone(F.parse_row({"type": "product", "itemId": "", "price": 1}, "6346"))
        self.assertEqual(F.parse_row(row("1", 5, 10, storeId="275"), "0275")["store_id"], "0275")


class LedgerTests(unittest.TestCase):
    def test_merge_scan_adds_updates_and_drops(self):
        fd = F.empty_feed()
        a = F.parse_row(row("11111", 2.0, 10.0), "6346")
        b = F.parse_row(row("22222", 3.0, 10.0), "6346")
        other = F.parse_row(row("33333", 1.0, 10.0, store="0275"), "0275")
        F.merge_scan(fd, "0275", [other], "2026-11-20", "t")
        res = F.merge_scan(fd, "6346", [a, b], "2026-11-20", "t")
        self.assertEqual(res, {"kept": 2, "new": 2, "dropped": 0})
        a2 = dict(a, price=1.0)
        res = F.merge_scan(fd, "6346", [a2], "2026-11-23", "t")
        self.assertEqual(res, {"kept": 1, "new": 0, "dropped": 1})
        self.assertIn("6346:22222", fd["gone"])           # 70%+ off items are kept as "dropped off"
        it = fd["items"]["6346:11111"]
        self.assertEqual(it["first_seen"], "2026-11-20")
        self.assertEqual(it["last_seen"], "2026-11-23")
        self.assertEqual(it["history"], [["2026-11-20", 2.0], ["2026-11-23", 1.0]])
        self.assertIn("0275:33333", fd["items"])          # other store untouched

    def test_dropped_off_clearance_is_kept_as_candidate(self):
        fd = F.empty_feed()
        a = F.parse_row(row("11111", 1.50, 20.0), "6346")      # 92% off
        b = F.parse_row(row("22222", 3.0, 10.0), "6346")
        F.merge_scan(fd, "6346", [a, b], "2026-11-20", "t")
        F.merge_scan(fd, "6346", [b], "2026-11-24", "t")        # complete scan, A missing
        self.assertNotIn("6346:11111", fd["items"])
        self.assertEqual(fd["gone"]["6346:11111"]["gone_on"], "2026-11-24")
        deals, _ = F.deals_for_output(fd, CFG, STORES, "2026-11-26")
        F.apply_penny(deals)
        d = next(x for x in deals if x["pid"] == "11111")
        self.assertEqual(d["gone_on"], "2026-11-24")
        self.assertEqual(d["price"], 1.50)                      # last price kept
        self.assertEqual(d["stage"], "hidden")
        self.assertTrue(any("dropped off" in w and "$1.50" in w for w in d["why"]))
        F.merge_scan(fd, "6346", [a, b], "2026-11-27", "t")    # back on the list
        self.assertNotIn("6346:11111", fd["gone"])
        F.merge_scan(fd, "6346", [b], "2026-11-28", "t")
        F.merge_scan(fd, "6346", [b], "2026-12-30", "t")        # forgotten after 28 days
        self.assertNotIn("6346:11111", fd["gone"])

    def test_stale_scans_never_blank_the_app(self):
        fd = F.empty_feed()
        F.merge_scan(fd, "6346", [F.parse_row(row("1", 4.0, 10.0), "6346")], "2026-11-17", "t")
        F.merge_scan(fd, "6974", [F.parse_row(row("2", 4.0, 10.0, store="6974"), "6974")], "2026-11-16", "t")
        stores = STORES + [{"id": "6974", "name": "Jax Beach", "short": "Jax Beach", "retailer": "homedepot"}]
        deals, meta = F.deals_for_output(fd, CFG, stores, "2026-12-03")    # clock set to Dec 3
        self.assertEqual(sorted(d["store_id"] for d in deals), ["6346", "6974"])
        self.assertTrue(all(d["stale"] for d in deals))
        self.assertEqual(next(d for d in deals if d["store_id"] == "6346")["age"], 16)
        self.assertEqual(meta["stores"]["6346"]["count"], 1)

    def test_cost_plan_uses_configured_budget(self):
        cfg = json.loads((Path(__file__).resolve().parents[1] / "config.json").read_text())
        plan = F.cost_plan(cfg, L.active_stores(cfg))
        self.assertEqual(plan["stores_per_day"], 8)
        self.assertEqual(plan["cap_per_scan"], 0.1)
        self.assertEqual(plan["budget_usd"], 18.0)
        self.assertEqual(plan["per_pass_usd"], 0.8)
        self.assertEqual(plan["typical_usd"], 17.6)
        self.assertIsNone(plan["included_usd"])
        self.assertNotIn("free_credit_usd", plan)
        self.assertTrue(plan["fits"], plan)
        self.assertEqual(plan["every_n_days"], 1.0)
        line = F.cost_plan_line(plan)
        self.assertEqual(line, "8 stores/day x $0.10 cap = $0.80 worst case per pass, about $17.60/mo typical vs an $18.00 budget")
        self.assertNotIn("$5", line)
        self.assertNotIn("4.50", line)
        shown = F.cost_plan(cfg, L.active_stores(cfg), credit={"cap": 19, "used": 0})
        self.assertEqual(shown["included_usd"], 19.0)
        self.assertEqual(shown["budget_usd"], 18.0)

    def test_seed_from_old_ledger(self):
        tmp = Path(tempfile.mkdtemp()) / "ledger.json"
        tmp.write_text(json.dumps({"items": {
            "6346:1": {"source": "apify", "missed": 0, "store_id": "6346", "pid": "1", "title": "A", "price": 0.1,
                       "was": 16.97, "pct": 99, "qty": 0.0, "last_seen": "2026-11-17", "first_clearance": "2026-11-12",
                       "history": [["2026-11-12", 0.1]]},
            "6346:2": {"source": "serpapi", "store_id": "6346", "pid": "2", "price": 5, "was": 6},
            "wm1:3": {"source": "apify", "missed": 0, "store_id": "wm1", "pid": "3", "price": 1, "was": 9},
            "6346:4": {"source": "apify", "missed": 2, "store_id": "6346", "pid": "4", "price": 1, "was": 9},
        }}))
        fd = F.empty_feed()
        self.assertEqual(F.seed_from_old_ledger(fd, tmp), 1)
        self.assertEqual(fd["scans"]["6346"]["date"], "2026-11-17")
        self.assertEqual(F.seed_from_old_ledger(fd, tmp), 0)   # only once

    def test_penny_alerts_drop_after_10_days(self):
        day = "2026-12-07"
        deals = [
            {"id": "a", "stage": "hidden", "gone_on": "2026-11-27"},                        # alert 10 days: drop
            {"id": "b", "stage": "hidden", "gone_on": "2026-11-28"},                        # 9 days: keep
            {"id": "c", "stage": "late", "history": [["2026-11-01", 9.0], ["2026-11-20", 0.5]]},  # 17 days: drop
            {"id": "d", "stage": "late", "history": [["2026-12-01", 0.5]]},                 # 6 days: keep
            {"id": "e", "stage": "", "first_seen": "2026-10-01", "history": [["2026-10-01", 5.0]]},  # plain clearance: keep
            {"id": "f", "stage": "weak", "first_seen": "2026-10-01"},                       # keep
        ]
        cfg = dict(CFG, feed={"alert_drop_days": 10})
        self.assertEqual([d["id"] for d in F.drop_old_alerts(deals, cfg, day)], ["b", "d", "e", "f"])

    def test_output_filters_and_ranks(self):
        fd = F.empty_feed()
        items = [F.parse_row(row("1", 4.0, 10.0), "6346"), F.parse_row(row("2", 0.03, 10.0), "6346"),
                 F.parse_row(row("3", 8.0, 10.0), "6346")]
        F.merge_scan(fd, "6346", items, "2026-11-20", "t")
        old = F.parse_row(row("9", 1.0, 10.0, store="0275"), "0275")
        F.merge_scan(fd, "0275", [old], "2026-11-01", "t")
        deals, meta = F.deals_for_output(fd, CFG, STORES, "2026-11-23")
        self.assertEqual([d["pid"] for d in deals], ["2", "9", "1"])   # 20% off dropped; old scan kept, flagged stale
        self.assertTrue(deals[1]["stale"])
        F.apply_penny(deals)
        self.assertEqual(deals[0]["stage"], "late")
        self.assertEqual(deals[0]["id"], "hd-6346-2")
        self.assertEqual(meta["stores"]["6346"]["count"], 2)
        self.assertEqual(meta["stores"]["6864"], {"last_scan": None, "count": 0})


class UpdateTests(unittest.TestCase):
    def test_no_token_fetches_nothing(self):
        fd = F.empty_feed()
        fake = FakeApify({})
        st = F.update(fd, CFG, STORES, "2026-11-23", call=fake, token="")
        self.assertFalse(st["ok"])
        self.assertIn("No APIFY_TOKEN", st["note"])
        self.assertEqual(fake.calls, [])

    def test_scans_oldest_stores_and_falls_back_to_keywords(self):
        fd = F.empty_feed()
        fd["scans"]["0275"] = {"date": "2026-11-22"}
        cfg = dict(CFG, feed={"stores_per_day": 2, "max_cost_per_store_usd": 0.2, "monthly_budget_usd": 18})
        fake = FakeApify({"category": [], "keywords": [row("5", 0.5, 20.0), row("6", 9.0, 10.0)]}, cap=19)
        st = F.update(fd, cfg, STORES, "2026-11-23", call=fake, sleep=lambda s: None, token="t")
        self.assertTrue(st["ok"], st)
        posted = [(c[3]["storeIds"][0], "categoryUrls" in c[3]) for c in fake.calls if c[0] == "POST"]
        # never-scanned stores first (6346, 6864), category pass then keyword pass each
        self.assertEqual(posted, [("6346", True), ("6346", False), ("6864", True), ("6864", False)])
        self.assertIn("6346:5", fd["items"])
        self.assertNotIn("6346:6", fd["items"])            # 10% off is not kept
        body = [c for c in fake.calls if c[0] == "POST"][0]
        self.assertEqual(body[3]["minDiscountPercent"], 50)
        self.assertTrue(body[3]["onlyClearance"])
        self.assertLessEqual(body[2]["maxTotalChargeUsd"], 0.2)

    def test_stops_at_budget(self):
        fd = F.empty_feed()
        # Included usage $5, so the stop is $0.30 under that cap, not a hard-coded $4.50.
        fake = FakeApify({"category": [row("5", 0.5, 20.0)]}, used=4.65, cap=5)
        st = F.update(fd, CFG, STORES, "2026-11-23", call=fake, token="t")
        self.assertFalse(st["ok"])
        self.assertIn("budget", st["note"].lower())
        self.assertIn("Included usage $5.00", st["note"])
        self.assertNotIn("4.50", st["note"])
        self.assertFalse([c for c in fake.calls if c[0] == "POST"])

    def test_configured_budget_allows_scans_under_included_usage(self):
        fd = F.empty_feed()
        cfg = dict(CFG, feed={"monthly_budget_usd": 18, "max_cost_per_store_usd": 0.1, "stores_per_day": 8})
        fake = FakeApify({"category": [row("5", 0.5, 20.0)]}, used=5.0, cap=19, end_at="2026-12-28T00:00:00Z")
        st = F.update(fd, cfg, STORES, "2026-11-28", call=fake, sleep=lambda s: None, token="t", only=["6346"])
        self.assertTrue(st["ok"], st)
        self.assertTrue([c for c in fake.calls if c[0] == "POST"])
        self.assertEqual(fd["credit"]["cap"], 19.0)
        self.assertEqual(fd["credit"]["renews"], "2026-12-28")

    def test_failed_run_keeps_last_scan(self):
        fd = F.empty_feed()
        F.merge_scan(fd, "6346", [F.parse_row(row("1", 1.0, 10.0), "6346")], "2026-11-20", "t")
        fake = FakeApify({}, fail=True)
        st = F.update(fd, CFG, STORES, "2026-11-23", call=fake, token="t", only=["6346"])
        self.assertFalse(st["ok"])
        self.assertIn("6346:1", fd["items"])
        self.assertEqual(fd["scans"]["6346"]["date"], "2026-11-20")
        self.assertFalse(st["ok"])
        self.assertEqual(st["failed"][0]["id"], "6346")
        self.assertEqual(st["failed"][0]["last_scan"], "2026-11-20")
        self.assertIn("showing its last scan", st["note"])

    def test_same_day_retry_abort_does_not_mark_store_failed(self):
        fd = F.empty_feed()
        F.merge_scan(fd, "6346", [F.parse_row(row("1", 1.0, 10.0, store="6346"), "6346")], "2026-11-28", "t")
        fake = FakeApify({}, fail=True)
        st = F.update(fd, CFG, STORES, "2026-11-28", call=fake, token="t", only=["6346"])
        self.assertEqual(fd["scans"]["6346"]["date"], "2026-11-28")
        self.assertIn("6346:1", fd["items"])
        self.assertTrue(st["ok"], st)
        self.assertNotIn("failed", st)
        self.assertIn("keeping today's scan", st["note"])
        self.assertNotIn("showing its last scan", st["note"])

    def test_mixed_fail_only_lists_stores_without_today_scan(self):
        fd = F.empty_feed()
        F.merge_scan(fd, "6346", [F.parse_row(row("1", 1.0, 10.0, store="6346"), "6346")], "2026-11-28", "t")
        F.merge_scan(fd, "0275", [F.parse_row(row("2", 1.0, 10.0, store="0275"), "0275")], "2026-11-17", "t")
        class FailSome(FakeApify):
            def __call__(self, method, path, params=None, body=None):
                if method == "POST" and body and body.get("storeIds") == ["0275"]:
                    self.calls.append((method, path, params, body))
                    raise RuntimeError("Apify run ended as ABORTING")
                return super().__call__(method, path, params, body)
        fake = FailSome({}, fail=True)
        # 6346 would also "fail" if targeted; call them separately to mimic a later retry + Oakleaf abort
        st1 = F.update(fd, CFG, STORES, "2026-11-28", call=fake, token="t", only=["6346"])
        st2 = F.update(fd, CFG, STORES, "2026-11-28", call=FailSome({}, fail=True), token="t", only=["0275"])
        self.assertTrue(st1["ok"])
        self.assertFalse(st2["ok"])
        self.assertEqual([f["id"] for f in st2["failed"]], ["0275"])
        self.assertEqual(st2["failed"][0]["last_scan"], "2026-11-17")
        self.assertIn("Orange Park scan failed today", st2["note"])
        self.assertNotIn("showing its last scan", st1["note"] if st1["note"] else "x" )


class RetryTests(unittest.TestCase):
    def test_refused_store_is_retried_after_a_wait_and_then_counts(self):
        fd = F.empty_feed()
        class FlakyOnce(FakeApify):
            tries = 0
            def __call__(self, method, path, params=None, body=None):
                if method == "POST" and body and body.get("categoryUrls"):
                    FlakyOnce.tries += 1
                    if FlakyOnce.tries == 1:
                        self.calls.append((method, path, params, body))
                        raise RuntimeError("Apify run ended as FAILED: Home Depot is refusing requests right now")
                return super().__call__(method, path, params, body)
        waits = []
        cfg = dict(CFG, feed={"retry_passes": 2, "retry_wait_min": 10})
        fake = FlakyOnce({"category": [row("9", 1.0, 10.0)]})
        st = F.update(fd, cfg, STORES, "2026-12-08", call=fake, sleep=waits.append, token="t", only=["6346"])
        self.assertTrue(st["ok"])
        self.assertNotIn("failed", st)
        self.assertIn(600, waits)
        self.assertEqual(fd["scans"]["6346"]["date"], "2026-12-08")

    def test_store_still_refused_after_all_passes_is_reported_once(self):
        fd = F.empty_feed()
        waits = []
        cfg = dict(CFG, feed={"retry_passes": 2, "retry_wait_min": 10})
        st = F.update(fd, cfg, STORES, "2026-12-08", call=FakeApify({}, fail=True), sleep=waits.append, token="t", only=["6346"])
        self.assertFalse(st["ok"])
        self.assertEqual([f["id"] for f in st["failed"]], ["6346"])
        self.assertEqual(st["note"].count("Normandy scan failed today"), 1)
        self.assertEqual(waits.count(600), 2)


class BudgetTests(unittest.TestCase):
    def test_partial_scan_keeps_unseen_items(self):
        fd = F.empty_feed()
        F.merge_scan(fd, "6346", [F.parse_row(row("1", 1.0, 10.0), "6346")], "2026-11-20", "t")
        F.merge_scan(fd, "6346", [F.parse_row(row("2", 1.0, 10.0), "6346")], "2026-11-23", "t", complete=False)
        self.assertIn("6346:1", fd["items"])
        self.assertIn("6346:2", fd["items"])

    def test_daily_allowance_spreads_credit(self):
        fd = F.empty_feed()
        cfg = dict(CFG, feed={"stores_per_day": 3, "max_cost_per_store_usd": 0.2, "monthly_budget_usd": 4.5})
        # $4.20 used, fixture budget $4.50, 8 days left: only one store today
        fake = FakeApify({"category": [row("5", 0.5, 20.0)]}, used=4.2, end_at="2026-12-01T00:00:00Z")
        F.update(fd, cfg, STORES, "2026-11-23", call=fake, sleep=lambda s: None, token="t")
        self.assertEqual(len([c for c in fake.calls if c[0] == "POST"]), 1)

    def test_cycle_end_from_limits(self):
        def call(m, p, *a):
            return {"data": {"current": {"monthlyUsageUsd": 2}, "limits": {"maxMonthlyUsageUsd": 5},
                             "monthlyUsageCycle": {"startAt": "2026-11-10T00:00:00Z", "endAt": "2026-12-10T00:00:00Z"}}}
        self.assertEqual(F.month_usage(call, "2026-11-23"), (2.0, 5.0, 17))
        self.assertEqual(F.month_usage.renews, "2026-12-10")

    def test_cycle_end_missing_is_unknown(self):
        def call(m, p, *a):
            return {"data": {"current": {"monthlyUsageUsd": 5.0}, "limits": {"maxMonthlyUsageUsd": 5},
                             "monthlyUsageCycle": {"startAt": "2026-11-10T00:00:00Z"}}}
        self.assertEqual(F.month_usage(call, "2026-11-23"), (5.0, 5.0, None))
        self.assertIsNone(F.month_usage.renews)
        def call2(m, p, *a):
            return {"data": {"current": {"monthlyUsageUsd": 1.0}, "limits": {"maxMonthlyUsageUsd": 5}}}
        self.assertEqual(F.month_usage(call2, "2026-11-23"), (1.0, 5.0, None))
        self.assertIsNone(F.month_usage.renews)
        # update must not invent the 1st of next month when endAt is missing
        fd = F.empty_feed()
        fake = FakeApify({"category": [row("5", 0.5, 20.0)]}, used=1.0)
        F.update(fd, CFG, STORES, "2026-11-23", call=fake, sleep=lambda s: None, token="t", only=["6346"])
        self.assertIsNone((fd.get("credit") or {}).get("renews"))
        self.assertNotEqual((fd.get("credit") or {}).get("renews"), "2026-12-01")


class BuildTests(unittest.TestCase):
    def test_build_output_has_deals_and_leads(self):
        fd = F.empty_feed()
        F.merge_scan(fd, "6346", [F.parse_row(row("1", 0.1, 16.97), "6346")], L.today(), "t")
        book = L.empty_book()
        L.upsert_lead(book, {"sku": "X-1", "reported_price": 0.01, "source": "community"})
        out = L.build_output(book, feed=fd)
        self.assertEqual(len(out["deals"]), 1)
        self.assertEqual(out["deals"][0]["pct"], 99)
        self.assertEqual(len(out["items"]), 1)
        self.assertEqual(out["feed"]["min_pct"], 50)
        self.assertIn("penny_counts", out)


if __name__ == "__main__":
    unittest.main()
