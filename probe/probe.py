"""One-off probe: which Home Depot scraper works right now? Prints a report. Small cost caps."""
import json, os, sys, time, urllib.parse, urllib.request
TOK = os.environ.get("APIFY_TOKEN", "").strip()
A = "https://api.apify.com/v2"

def call(m, p, params=None, body=None):
    url = A + p + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=m,
                                 headers={"Authorization": "Bearer " + TOK, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode("utf-8", "replace")[:500]}

def run(actor, body, cap=0.05, wait=900):
    r = call("POST", f"/acts/{actor}/runs", {"timeout": wait, "maxTotalChargeUsd": cap, "memory": 2048}, body)
    if "data" not in r:
        return {"status": "START_FAILED", "detail": r}
    d = r["data"]
    t0 = time.time()
    while d.get("status") in ("READY", "RUNNING") and time.time() - t0 < wait + 60:
        time.sleep(10)
        d = call("GET", f"/actor-runs/{d['id']}")["data"]
    rows = call("GET", f"/datasets/{d['defaultDatasetId']}/items", {"limit": 5, "clean": "true"})
    n = call("GET", f"/datasets/{d['defaultDatasetId']}")["data"].get("itemCount")
    log = urllib.request.urlopen(urllib.request.Request(A + f"/logs/{d['id']}", headers={"Authorization": "Bearer " + TOK}), timeout=60).read().decode("utf-8", "replace")
    return {"status": d.get("status"), "msg": d.get("statusMessage"), "items": n, "usd": d.get("usageTotalUsd"),
            "sample": rows[:2] if isinstance(rows, list) else rows, "log_tail": log[-1500:]}

def show(name, res):
    print("=" * 30, name)
    print(json.dumps(res, indent=1, default=str)[:4000])
    sys.stdout.flush()

mode = sys.argv[1] if len(sys.argv) > 1 else "all"
cur = "s_actors~home-depot-scraper"
base = {"mode": "search", "storeIds": ["6346"], "zipCode": "32254", "maxStores": 1, "onlyClearance": True,
        "minDiscountPercent": 50, "onlyChanges": False, "maxConcurrency": 3}

if mode in ("all", "store"):
    s = call("GET", "/store", {"search": "home depot", "limit": 25})
    for it in (s.get("data") or {}).get("items", []):
        print("STORE:", it.get("username") + "~" + it.get("name"), "|", it.get("title"), "|",
              (it.get("currentPricingInfo") or {}).get("pricingModel"), "| users30d",
              (it.get("stats") or {}).get("totalUsers30Days"), "| modified", it.get("modifiedAt"))
    info = call("GET", f"/acts/{cur}")
    print("CURRENT ACTOR:", json.dumps({k: (info.get("data") or {}).get(k) for k in ("modifiedAt", "taggedBuilds", "versions")}, default=str)[:3000])
    for nm in (sys.argv[2:] if len(sys.argv) > 2 else []):
        a = call("GET", f"/acts/{nm}")
        bid = (((a.get("data") or {}).get("taggedBuilds") or {}).get("latest") or {}).get("buildId")
        b = call("GET", f"/actor-builds/{bid}") if bid else {}
        sch = (b.get("data") or {}).get("inputSchema") or ((b.get("data") or {}).get("actorDefinition") or {}).get("input")
        print("SCHEMA", nm, (sch if isinstance(sch, str) else json.dumps(sch))[:3000] if sch else b)

if mode in ("all", "current"):
    show("current: keywords", run(cur, dict(base, keywords=["tools"], maxProductsPerSearch=40)))
    show("current: category (no clearance filter)", run(cur, dict(base, categoryUrls=["https://www.homedepot.com/b/Tools/N-5yc1vZc1xy"], maxProductsPerSearch=40, onlyClearance=False, minDiscountPercent=0)))

if mode == "links":
    def t(name, extra, cap=0.1):
        show(name, run(cur, dict(base, **extra), cap=cap))
    t("old clearance link", {"categoryUrls": ["https://www.homedepot.com/b/N-5yc1vZbwo6v"], "maxProductsPerSearch": 60})
    t("tools+clearance combo", {"categoryUrls": ["https://www.homedepot.com/b/Tools/N-5yc1vZc1xyZbwo6v"], "maxProductsPerSearch": 60})
    t("tools category, clearance filter", {"categoryUrls": ["https://www.homedepot.com/b/Tools/N-5yc1vZc1xy"], "maxProductsPerSearch": 300})
    t("keywords no filter", {"keywords": ["clearance tools"], "maxProductsPerSearch": 30, "onlyClearance": False, "minDiscountPercent": 0}, cap=0.05)
