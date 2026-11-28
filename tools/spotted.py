"""Public Spotted penny-city pages, used only for Jacksonville and Lake City stores.

Paul's condition (Nov 28, 2026): use a third-party list only when items are tied
to Home Depot stores in Jacksonville or Lake City, Florida. Orange Park and
stores not in config.json are ignored. These are community leads, never store
scans and never confirmed pennies.
"""
from __future__ import annotations

import re
import time
import urllib.request
from html.parser import HTMLParser

from feed import dept_group

PAGES = (
    "https://www.spottedflips.com/penny/fl/jacksonville",
    "https://www.spottedflips.com/penny/fl/lake-city",
    "https://www.spottedflips.com/penny/fl/jacksonville-beach",
)

# Name and address fragments -> config store id. Not on this list = dropped.
_STORE_HINTS = (
    ("855 lane ave", "6346"),
    ("jacksonville lane ave", "6346"),
    ("12111 lem turner", "6351"),
    ("north jacksonville", "6351"),
    ("lem turner", "6351"),
    ("9021 southside", "0226"),
    ("southside", "0226"),
    ("12721 atlantic", "6365"),
    ("atlantic and girvin", "6365"),
    ("atlantic & girvin", "6365"),
    ("9751 crosshill", "6890"),
    ("jacksonville w oakleaf", "6890"),
    ("oakleaf", "6890"),
    ("3790 third", "6974"),
    ("jacksonville beach", "6974"),
    ("215 sw home depot", "6864"),
    ("lake city", "6864"),
)

# Paul's words were Jacksonville or Lake City, not Orange Park.
_REJECT = (
    "orange park",
    "1919 wells",
    "fleming island",
    "regency square",
    "9520 regency",
)

ALLOWED_IDS = {sid for _, sid in _STORE_HINTS}


def _norm(s: str) -> str:
    s = re.sub(r"<!--.*?-->", " ", s or "", flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def match_store(label: str) -> str | None:
    n = _norm(label)
    if not n:
        return None
    if any(r in n for r in _REJECT):
        return None
    for hint, sid in _STORE_HINTS:
        if hint in n:
            return sid
    return None


def _money(s: str) -> float | None:
    m = re.search(r"\$?\s*([0-9]+(?:\.[0-9]+)?)", s or "")
    return float(m.group(1)) if m else None


def _pct(s: str) -> int | None:
    m = re.search(r"(\d+)\s*%", s or "")
    return int(m.group(1)) if m else None


class _ItemParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self._in_item = False
        self._class_stack = []
        self._cur = None
        self._buf = []
        self._capture = None

    def handle_starttag(self, tag, attrs):
        cls = " ".join(v for k, v in attrs if k == "class")
        self._class_stack.append(cls)
        if tag == "article" and "pc-item" in cls.split():
            self._in_item = True
            self._cur = {"name": "", "price": None, "was": None, "pct": None, "stores": []}
            return
        if not self._in_item:
            return
        if "pc-item-name" in cls:
            self._capture, self._buf = "name", []
        elif "pc-price" in cls.split() or cls.endswith("pc-price"):
            self._capture, self._buf = "price", []
        elif "pc-was" in cls.split():
            self._capture, self._buf = "was", []
        elif "pc-badge" in cls.split():
            self._capture, self._buf = "pct", []
        elif tag == "span" and self._cur is not None and not self._capture:
            # store lines live in .pc-meta > span
            parent = self._class_stack[-2] if len(self._class_stack) >= 2 else ""
            if "pc-meta" in parent.split():
                self._capture, self._buf = "store", []

    def handle_endtag(self, tag):
        if self._capture and self._cur is not None:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if self._capture == "name":
                self._cur["name"] = text
            elif self._capture == "price":
                self._cur["price"] = _money(text)
            elif self._capture == "was":
                self._cur["was"] = _money(text)
            elif self._capture == "pct":
                self._cur["pct"] = _pct(text)
            elif self._capture == "store" and text:
                qty = None
                mq = re.search(r"(\d+)\s*$", text)
                label = text
                if mq:
                    qty = int(mq.group(1))
                    label = text[: mq.start()].strip()
                self._cur["stores"].append({"label": label, "qty": qty})
            self._capture, self._buf = None, []
        if self._class_stack:
            self._class_stack.pop()
        if tag == "article" and self._in_item:
            if self._cur and self._cur.get("name"):
                self.items.append(self._cur)
            self._in_item = False
            self._cur = None

    def handle_data(self, data):
        if self._capture is not None:
            self._buf.append(data)


def parse_page(html: str, fetched_on: str, store_names: dict[str, str] | None = None) -> list[dict]:
    """Return one community-lead dict per allowed store mention on the page."""
    p = _ItemParser()
    p.feed(html or "")
    p.close()
    names = store_names or {}
    out = []
    for it in p.items:
        for st in it.get("stores") or []:
            sid = match_store(st.get("label") or "")
            if not sid:
                continue
            short = names.get(sid) or (st.get("label") or sid)
            day = (fetched_on or "")[:10]
            tag = f"community lead · {short} · reported {day}"
            slug = re.sub(r"[^a-z0-9]+", "-", (it["name"] or "").lower()).strip("-")[:60]
            notes = tag
            if it.get("pct") is not None:
                notes += f" · {it['pct']}% off"
            if st.get("qty") is not None:
                notes += f" · {st['qty']} on hand"
            out.append({
                "id": f"spotted-{sid}-{slug}",
                "name": it["name"],
                "sku": "",
                "upc": "",
                "stores": [sid],
                "store_id": sid,
                "group": dept_group("", it["name"] or ""),
                "source": "community",
                "reported_price": it.get("price"),
                "was": it.get("was"),
                "pct": it.get("pct"),
                "qty": st.get("qty"),
                "reported_at": day,
                "confirmed_at_register": False,
                "notes": notes,
                "tag": tag,
                "from_spotted": True,
            })
    return out


def fetch_allowed(fetched_on: str, stores: list[dict], opener=None, sleep=time.sleep) -> list[dict]:
    """Polite GET of the three allowed city pages. opener(url)->html for tests."""
    names = {s["id"]: s.get("short") or s["name"] for s in stores if s.get("id") in ALLOWED_IDS}
    found, seen = [], set()
    for i, url in enumerate(PAGES):
        if opener:
            html = opener(url)
        else:
            req = urllib.request.Request(url, headers={
                "User-Agent": "PennyRun/1.0 (personal shopping; store-filtered community leads)",
                "Accept": "text/html",
            })
            with urllib.request.urlopen(req, timeout=20) as r:
                html = r.read().decode("utf-8", "replace")
        for lead in parse_page(html, fetched_on, names):
            if lead["id"] not in seen:
                seen.add(lead["id"])
                found.append(lead)
        if i < len(PAGES) - 1:
            sleep(2)
    return found
