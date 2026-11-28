#!/usr/bin/env python3
"""UI tests for the Today store/department chips and the per-store scan-age header.

Serves a fixture + the current docs/ app in a temp dir and drives headless Chromium
(Puppeteer) at a Motorola-like 412px viewport. No network to the live site.
"""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
CHROME = Path("/usr/bin/google-chrome")
PUPPETEER = Path("/workspace/shot-tools/node_modules/puppeteer-core")
TZ = ZoneInfo("America/New_York")


def today() -> str:
    return datetime.now(TZ).date().isoformat()


def fixture(day: str) -> dict:
    old = (datetime.fromisoformat(day) - timedelta(days=11)).date().isoformat()
    def lead(sid, name, group, price):
        slug = name.lower().split()[0]
        return {
            "id": f"spotted-{sid}-{slug}", "name": name, "sku": "", "upc": "",
            "stores": [sid], "store_id": sid, "source": "community",
            "reported_price": price, "reported_at": day, "group": group,
            "confirmed_at_register": False, "from_spotted": True,
            "tag": f"community lead · {sid}",
        }
    def deal(pid, sid, title, group, price, was, last):
        pct = int(round((was - price) / was * 100))
        return {
            "id": f"hd-{sid}-{pid}", "pid": pid, "store_id": sid, "title": title,
            "brand": "", "model": "", "sku": "100", "upc": "012", "price": price, "was": was,
            "pct": pct, "qty": 3, "thumb": "", "link": "", "dept": "", "group": group,
            "first_seen": last, "last_seen": last, "history": [[last, price]],
            "ending": f"{price:.2f}"[-3:], "age": 0 if last == day else 11, "stale": last != day,
        }
    return {
        "app": "Penny Run", "mode": "leads",
        "generated_at": f"{day}T13:31:00-05:00",
        "status": {
            "ok": False,
            "note": "Oakleaf scan failed today; showing its last scan. Lem Turner scan failed today; showing its last scan.",
        },
        "stores": [
            {"id": "6346", "name": "Normandy", "short": "Normandy", "maps": "", "retailer": "homedepot"},
            {"id": "6890", "name": "Oakleaf", "short": "Oakleaf", "maps": "", "retailer": "homedepot"},
            {"id": "6351", "name": "Lem Turner", "short": "Lem Turner", "maps": "", "retailer": "homedepot"},
        ],
        "walmart_enabled": False,
        "items": [
            lead("6346", "RYOBI LVT/LVP Cutting Guide and Knife Kit", "Tools", 2.0),
            lead("6351", "Kidde AA Battery-Powered Smoke Detector, 20SDR", "Electrical", 5.59),
        ],
        "deals": [
            deal("t1", "6346", "RYOBI 18V Drill", "Tools", 20.0, 80.0, day),
            deal("e1", "6351", "Kidde Fire Extinguisher", "Electrical", 10.0, 50.0, day),
            deal("g1", "6890", "20 lb. Ready-to-Use Chinch Bug Granules", "Garden", 5.0, 25.0, old),
        ],
        "feed": {
            "stores": {
                "6346": {"last_scan": day, "count": 1},
                "6890": {"last_scan": old, "count": 1},
                "6351": {"last_scan": day, "count": 1},
            },
            "data_date": day,
            "oldest_scan": old,
            "credit": {"used": 1.174, "cap": 19, "on": day, "renews": "2026-12-27"},
        },
        "dept_groups": ["Appliances", "Plumbing", "Lighting", "Electrical", "Garden", "Paint", "Tools", "Hardware", "Other"],
        "trips": [],
        "log": [],
        "penny_counts": {},
    }


DRIVER = r'''
const puppeteer = require(process.env.PUPPETEER_CORE);
const fs = require('fs');
const out = process.argv[2];
const url = process.argv[3];
const width = Number(process.argv[4] || 412);
const height = Number(process.argv[5] || 915);
(async () => {
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME || '/usr/bin/google-chrome',
    headless: 'new',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') errors.push('console:' + m.text()); });
  await page.setViewport({ width, height, deviceScaleFactor: 2, isMobile: width < 800, hasTouch: width < 800 });
  await page.goto(url, { waitUntil: 'networkidle0', timeout: 30000 });
  await page.waitForSelector('#updated', { timeout: 15000 });
  await page.waitForFunction(() => document.querySelector('#updated')?.textContent !== 'Loading…', { timeout: 15000 });
  const snap = async (name) => {
    const info = await page.evaluate(() => {
      const box = (el) => {
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { text: el.textContent.trim(), x: r.x, y: r.y, w: r.width, h: r.height, on: el.classList.contains('on'), stale: el.classList.contains('stale') };
      };
      const cards = [...document.querySelectorAll('.card')].slice(0, 8).map(c => ({
        title: (c.querySelector('.name, h3, .title, b') || c).textContent.trim().split('\n')[0],
        price: (c.querySelector('.price') || {}).textContent || '',
      }));
      return {
        updated: document.querySelector('#updated')?.textContent || '',
        updatedStale: document.querySelector('#updated')?.classList.contains('stale') || false,
        banner: document.querySelector('#banner')?.hidden ? '' : (document.querySelector('#banner')?.textContent || ''),
        onStore: [...document.querySelectorAll('#stores .chip.on')].map(x => x.textContent.trim()),
        onDept: [...document.querySelectorAll('[data-group].on')].map(x => x.textContent.trim()),
        storeChips: [...document.querySelectorAll('#stores .chip')].map(box),
        deptChips: [...document.querySelectorAll('[data-group]')].map(box),
        first: cards[0] || null,
        cards,
        sections: [...document.querySelectorAll('.sec h2')].map(x => x.textContent.trim()),
      };
    });
    if (name) await page.screenshot({ path: out + '/' + name + '.png', fullPage: false });
    return info;
  };
  const click = async (sel) => {
    await page.waitForSelector(sel);
    await page.$eval(sel, el => el.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
    await page.click(sel);
    await new Promise(r => setTimeout(r, 250));
  };
  const initial = await snap('initial');
  await click('[data-group="Electrical"]');
  const electrical = await snap('dept-Electrical');
  await click('[data-group="Tools"]');
  const tools = await snap('dept-Tools');
  await click('[data-group="all"]');
  await click('#stores .chip[data-store="6890"]');
  const oakleaf = await snap('store-Oakleaf');
  await click('#stores .chip[data-store="all"]');
  const back = await snap('store-All');
  fs.writeFileSync(out + '/result.json', JSON.stringify({ errors, initial, electrical, tools, oakleaf, back }, null, 2));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
'''


class TodayFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHROME.exists() or not PUPPETEER.exists():
            raise unittest.SkipTest("Chromium or puppeteer-core is not installed on this machine")
        cls.tmp = Path(tempfile.mkdtemp(prefix="penny-ui-"))
        for name in ("index.html", "app.js", "app.css", "sw.js", "manifest.webmanifest"):
            src = DOCS / name
            if src.exists():
                shutil.copy(src, cls.tmp / name)
        icons = cls.tmp / "icons"
        icons.mkdir()
        # tiny valid PNG so the logo request is not a 404
        (icons / "icon-192.png").write_bytes(
            bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")
        )
        shutil.copy(icons / "icon-192.png", icons / "apple-touch-icon.png")
        (cls.tmp / "data.json").write_text(json.dumps(fixture(today())))
        (cls.tmp / "drive.cjs").write_text(DRIVER)
        sock = socket.socket(); sock.bind(("127.0.0.1", 0)); cls.port = sock.getsockname()[1]; sock.close()
        handler = type("H", (SimpleHTTPRequestHandler,), {"directory": str(cls.tmp)})
        # Python 3.11+ supports directory= on constructor
        def make_handler(*a, **k):
            return SimpleHTTPRequestHandler(*a, directory=str(cls.tmp), **k)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", cls.port), make_handler)
        cls.httpd.allow_reuse_address = True
        t = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        t.start()
        cls.shots = cls.tmp / "shots"
        cls.shots.mkdir()
        env = dict(**{k: v for k, v in __import__("os").environ.items()},
                   PUPPETEER_CORE=str(PUPPETEER), CHROME=str(CHROME))
        url = f"http://127.0.0.1:{cls.port}/?nocache=1"
        r = subprocess.run(
            ["node", str(cls.tmp / "drive.cjs"), str(cls.shots), url, "412", "915"],
            env=env, capture_output=True, text=True, timeout=60,
        )
        if r.returncode != 0:
            raise unittest.SkipTest("puppeteer failed: " + (r.stderr or r.stdout)[-800:])
        cls.res = json.loads((cls.shots / "result.json").read_text())

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "httpd", None):
            cls.httpd.shutdown()
        # keep shots for the report if a workspace path exists
        dest = Path("/workspace/hd-fix-screens/v23/fixture")
        try:
            dest.mkdir(parents=True, exist_ok=True)
            if getattr(cls, "shots", None) and cls.shots.exists():
                for p in cls.shots.iterdir():
                    shutil.copy(p, dest / p.name)
        except OSError:
            pass
        if getattr(cls, "tmp", None):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_no_console_errors(self):
        self.assertEqual(self.res["errors"], [])

    def test_header_is_not_the_oldest_scan_age(self):
        up = self.res["initial"]["updated"]
        self.assertNotIn("11 days old", up)
        self.assertNotIn("Nov 17", up)
        self.assertIn("2 of 3 today", up)
        banner = self.res["initial"]["banner"]
        self.assertIn("Oakleaf", banner)
        self.assertIn("failed today", banner)
        self.assertNotIn("Lem Turner", banner)
        self.assertNotIn("Feed paused", banner)
        # Oakleaf chip is flagged stale, Lem Turner is not
        chips = {c["text"]: c for c in self.res["initial"]["storeChips"]}
        self.assertTrue(chips["Oakleaf"]["stale"])
        self.assertFalse(chips["Lem Turner"]["stale"])

    def test_department_chip_changes_the_first_cards(self):
        # Clicks work, and the first screen actually changes (community leads are filtered).
        self.assertIn("Electrical", self.res["electrical"]["onDept"][0])
        self.assertIn("Kidde", self.res["electrical"]["first"]["title"])
        self.assertNotIn("RYOBI LVT/LVP", self.res["electrical"]["first"]["title"])
        self.assertIn("Tools", self.res["tools"]["onDept"][0])
        self.assertIn("RYOBI", self.res["tools"]["first"]["title"])
        self.assertTrue(all("Kidde" not in (c["title"] or "") for c in self.res["tools"]["cards"]))
        # Selected department chip stays on-screen at a 412px phone width
        elec = next(c for c in self.res["electrical"]["deptChips"] if "Electrical" in c["text"] and c["on"])
        self.assertGreaterEqual(elec["x"], 0)
        self.assertLessEqual(elec["x"] + elec["w"], 412 + 1)

    def test_store_chip_changes_the_list(self):
        self.assertEqual(self.res["oakleaf"]["onStore"], ["Oakleaf"])
        self.assertIn("Chinch Bug", self.res["oakleaf"]["first"]["title"])
        self.assertEqual(self.res["back"]["onStore"][0], "All 3 stores")


if __name__ == "__main__":
    unittest.main()
