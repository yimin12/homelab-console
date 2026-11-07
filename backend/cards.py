"""信用卡 page: card benefits from Financial Brain (mch-brain, namespace quant; homelab develop.md 29).

Topic "cards" (load_cards): this month's benefits per card with amount, used, remaining and the
period end, plus the ones that run out within EXPIRING_DAYS with money left (the home page's summary
card). GET /api/cards/month/<YYYY-MM> for other months; POST /api/cards/usage records a usage (the
dashboard backend passes it on to Financial Brain's API, admins only). Financial Brain has no login
of its own (dev auth: one owner), so it is reached only inside the cluster.
"""
import datetime
import json
import os
import re
import urllib.error
import urllib.request

import sources

QUANT_API = os.environ.get("QUANT_API", "http://api.quant.svc:8080").rstrip("/")
BASE = "/api/v1/card-benefits"
EXPIRING_DAYS = 7
MONTH_RE = re.compile(r"20\d\d-(0[1-9]|1[0-2])")  # use fullmatch


def call(method, path, body=None, timeout=10):
    req = urllib.request.Request(QUANT_API + BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None)


def shape_month(d, today):
    """Financial Brain's month view, trimmed to what the page shows, with days left and expiring flags."""
    cards, expiring = [], []
    for c in d.get("cards") or []:
        if c.get("archived"):
            continue
        rows = []
        for b in c.get("benefits") or []:
            if b.get("archived"):
                continue
            end = b.get("period_end")
            try:
                left = (datetime.date.fromisoformat(end) - today).days if end else None
            except ValueError:
                left = None
            row = {"id": b["id"], "name": b.get("name", ""), "cycle": b.get("cycle", ""), "note": b.get("note") or "",
                   "amount": b.get("amount_cents") or 0, "used": b.get("used_cents") or 0, "remaining": b.get("remaining_cents") or 0,
                   "period_start": b.get("period_start"), "period_end": end, "days_left": left,
                   "usages": [{"id": u.get("id"), "used_on": u.get("used_on"), "amount": u.get("amount_cents", 0), "note": u.get("note") or ""}
                              for u in (b.get("usages") or [])]}
            rows.append(row)
            if row["remaining"] > 0 and left is not None and 0 <= left <= EXPIRING_DAYS:
                expiring.append({**row, "card": c.get("name", ""), "issuer": c.get("issuer", "")})
        cards.append({"id": c["id"], "issuer": c.get("issuer", ""), "name": c.get("name", ""), "benefits": rows,
                      "remaining": sum(r["remaining"] for r in rows), "amount": sum(r["amount"] for r in rows)})
    t = d.get("totals") or {}
    expiring.sort(key=lambda r: (r["days_left"], -r["remaining"]))
    return {"month": d.get("month"), "today": today.isoformat(),
            "totals": {"amount": t.get("amount_cents") or 0, "used": t.get("used_cents") or 0, "remaining": t.get("remaining_cents") or 0},
            "cards": cards, "expiring": expiring}


def load_month(month):
    if not MONTH_RE.fullmatch(month or ""):
        raise ValueError("bad month")
    _, d = call("GET", f"/months/{month}")
    return shape_month(d, sources.ny_today())


def load_cards():
    today = sources.ny_today()
    return load_month(today.strftime("%Y-%m"))


def record_usage(body):
    """{benefit_id, amount (cents), used_on (YYYY-MM-DD), note} -> (status, json)."""
    bid = str(body.get("benefit_id") or "")
    if not re.fullmatch(r"[0-9A-Za-z_-]{1,64}", bid):
        return 400, {"ok": False, "error": "bad benefit"}
    try:
        amount = int(body.get("amount"))
        used_on = datetime.date.fromisoformat(str(body.get("used_on"))).isoformat()
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "金额或日期不对"}
    if not 0 < amount <= 10_000_000:
        return 400, {"ok": False, "error": "金额要大于 0"}
    note = str(body.get("note") or "")[:200] or None
    try:
        code, out = call("POST", f"/benefits/{bid}/usages", {"used_on": used_on, "amount_cents": amount, "note": note})
        with sources.CACHE.lock:
            for key in [k for k in sources.CACHE.data if k == "cards" or k.startswith("cards:")]:
                sources.CACHE.data.pop(key, None)
        return code, {"ok": True, "usage": out}
    except urllib.error.HTTPError as e:
        try:
            p = json.load(e)
        except ValueError:
            p = {}
        if not isinstance(p, dict):
            p = {}
        msg = {409: "超过本期剩余额度", 422: p.get("title") or "日期不对", 404: "找不到这项权益"}.get(e.code, p.get("title") or "失败")
        return e.code, {"ok": False, "error": msg, "detail": p.get("detail")}
    except OSError:  # URLError, refused, timeout: Financial Brain is down or not deployed
        return 502, {"ok": False, "error": "Financial Brain 连不上"}
