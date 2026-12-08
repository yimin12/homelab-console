"""信用卡 page: card benefits from Financial Brain (mch-brain, namespace quant; homelab develop.md 29).

Topic "cards" (load_cards): this month's benefits per card with amount, used, remaining and the
period end, plus the ones that run out within EXPIRING_DAYS with money left (the home page's summary
card), and how many statement credits wait for review in Financial Brain (GET
/postings?status=unmatched, read only). Each benefit splits what was used into recorded by hand and
matched from statements, with the matched credits; each card carries its annual fee and when the fee
last posted (null stays null: the page shows "—"). GET /api/cards/month/<YYYY-MM> for other months; POST /api/cards/usage records a usage (the
dashboard backend passes it on to Financial Brain's API, admins only). Financial Brain has no login
of its own (dev auth: one owner), so it is reached only inside the cluster.

消费提醒 (load_spend_alerts, set_spend_alert_status): Financial Brain's spend alerts over synced card
transactions (subscriptions and price rises, fees and interest, duplicate or unusual charges, purchases
on the wrong card). GET /api/cards/spend-alerts gives the summary (rough monthly saving, open alerts per
kind) and the SPEND_ALERTS_SHOWN most important open alerts (severity high to low, then newest);
POST /api/cards/spend-alerts/<id>/status dismisses one or marks it not suspicious (admin mode). A
Financial Brain without the feature answers 404: that is {"ok": true, "enabled": false}, not an error.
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
SPEND_ALERTS_SHOWN = 5
SPEND_KINDS = ("subscription", "fee", "anomaly", "wrong_card")
SPEND_STATUSES = ("open", "dismissed", "not_suspicious")
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}
ALERT_ID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")  # use fullmatch


def call(method, path, body=None, timeout=10):
    req = urllib.request.Request(QUANT_API + BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None)


def _int_or_none(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def shape_posting(p):
    return {"id": p.get("id"), "kind": p.get("kind") or "", "description": p.get("description") or "",
            "amount": p.get("amount_cents") or 0, "transaction_date": p.get("transaction_date"),
            "posted_date": p.get("posted_date"), "match_status": p.get("match_status") or ""}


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
                   # Hand-recorded vs statement credits; null when an older Financial Brain does not send them.
                   "used_manual": _int_or_none(b.get("used_manual_cents")), "used_auto": _int_or_none(b.get("used_auto_cents")),
                   "over_amount": b.get("over_amount") is True,
                   "postings": [shape_posting(p) for p in (b.get("postings") or [])],
                   "period_start": b.get("period_start"), "period_end": end, "days_left": left,
                   "usages": [{"id": u.get("id"), "used_on": u.get("used_on"), "amount": u.get("amount_cents", 0), "note": u.get("note") or ""}
                              for u in (b.get("usages") or [])]}
            rows.append(row)
            if row["remaining"] > 0 and left is not None and 0 <= left <= EXPIRING_DAYS:
                expiring.append({**row, "card": c.get("name", ""), "issuer": c.get("issuer", "")})
        cards.append({"id": c["id"], "issuer": c.get("issuer", ""), "name": c.get("name", ""), "benefits": rows,
                      "annual_fee": _int_or_none(c.get("annual_fee_cents")), "last_fee_posted_on": c.get("last_fee_posted_on"),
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


def load_pending():
    """How many statement credits wait for review (GET only). None when it cannot be read, so the
    page hides the count instead of showing a wrong 0."""
    try:
        _, d = call("GET", "/postings?status=unmatched")
        postings = d.get("postings") if isinstance(d, dict) else None
        return len(postings) if isinstance(postings, list) else None
    except (OSError, ValueError) as err:  # URLError/HTTPError/timeout, bad JSON
        print("cards pending error:", type(err).__name__, str(err)[:200], flush=True)
        return None


def load_cards():
    today = sources.ny_today()
    return {**load_month(today.strftime("%Y-%m")), "pending": load_pending()}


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


def _problem(e):
    """The problem+json body of an HTTPError, or {} when there is none."""
    try:
        p = json.load(e)
    except (ValueError, OSError):
        p = {}
    return p if isinstance(p, dict) else {}


def _cents(v):
    return _int_or_none(v) or 0


def shape_alert(a):
    return {"id": a.get("id"), "kind": a.get("kind") or "", "rule": a.get("rule") or "",
            "severity": a.get("severity") or "low", "status": a.get("status") or "open",
            "merchant": a.get("merchant"), "occurred_on": a.get("occurred_on"), "amount": _cents(a.get("amount_cents")),
            "monthly_savings": _cents(a.get("monthly_savings_cents")), "one_time": _cents(a.get("one_time_cents")),
            "explanation": a.get("explanation") or "", "card_name": a.get("card_name"),
            "card_linked": a.get("card_linked") is not False, "account_name": a.get("account_name"),
            "account_mask": a.get("account_mask")}


def shape_spend_alerts(summary, listing):
    """Summary + the open list from Financial Brain -> what the 消费提醒 section shows."""
    summary = summary if isinstance(summary, dict) else {}
    alerts = (listing or {}).get("alerts") if isinstance(listing, dict) else None
    alerts = [shape_alert(a) for a in alerts or [] if isinstance(a, dict) and (a.get("status") or "open") == "open"]
    # Newest first, then (stable) by severity: high before low, the newest of each first.
    alerts.sort(key=lambda a: a["occurred_on"] or "", reverse=True)
    alerts.sort(key=lambda a: SEVERITY_RANK.get(a["severity"], 3))
    counts = {k: 0 for k in SPEND_KINDS}
    for k in summary.get("kinds") or []:
        if isinstance(k, dict) and k.get("kind") in counts:
            counts[k["kind"]] = _cents(k.get("open"))
    return {"ok": True, "enabled": True,
            "monthly_savings": _cents(summary.get("monthly_savings_cents")), "one_time": _cents(summary.get("one_time_cents")),
            "open": counts, "open_total": sum(counts.values()), "last_synced_at": summary.get("last_synced_at"),
            "alerts": alerts[:SPEND_ALERTS_SHOWN]}


def load_spend_alerts():
    """-> (status, json). Two GETs; 404 from Financial Brain means the feature is not deployed there."""
    try:
        _, summary = call("GET", "/spend-alerts/summary")
        _, listing = call("GET", "/spend-alerts?status=open")
        return 200, shape_spend_alerts(summary, listing)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 200, {"ok": True, "enabled": False}
        p = _problem(e)
        print("spend alerts error:", e.code, str(p.get("title") or "")[:200], flush=True)
        return 502, {"ok": False, "error": f"Financial Brain 出错了（{e.code}）", "detail": p.get("detail")}
    except (OSError, ValueError) as err:  # URLError, refused, timeout, bad JSON
        print("spend alerts error:", type(err).__name__, str(err)[:200], flush=True)
        return 502, {"ok": False, "error": "Financial Brain 连不上"}


def load_spend_advice():
    """-> (status, json): the newest monthly spending advice (mch-brain docs/spend-advice.md) with live totals.
    Passed through as Financial Brain returns it (validated there); 404 means not deployed there yet."""
    try:
        _, d = call("GET", "/spend-advice", timeout=20)
        if not isinstance(d, dict):
            raise ValueError("not an object")
        return 200, dict(d, ok=True, enabled=True)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 200, {"ok": True, "enabled": False}
        p = _problem(e)
        print("spend advice error:", e.code, str(p.get("title") or "")[:200], flush=True)
        return 502, {"ok": False, "error": f"Financial Brain 出错了（{e.code}）"}
    except (OSError, ValueError) as err:  # URLError, refused, timeout, bad JSON
        print("spend advice error:", type(err).__name__, str(err)[:200], flush=True)
        return 502, {"ok": False, "error": "Financial Brain 连不上"}


def set_spend_alert_status(alert_id, body):
    """POST {status} for one alert -> (status, json). open / dismissed / not_suspicious."""
    if not ALERT_ID_RE.fullmatch(alert_id or ""):
        return 400, {"ok": False, "error": "bad alert"}
    status = body.get("status") if isinstance(body, dict) else None
    if status not in SPEND_STATUSES:
        return 400, {"ok": False, "error": "状态不对"}
    try:
        code, out = call("POST", f"/spend-alerts/{alert_id}/status", {"status": status})
        return code, {"ok": True, "alert": shape_alert(out) if isinstance(out, dict) else None}
    except urllib.error.HTTPError as e:
        p = _problem(e)
        msg = {404: "找不到这条提醒（可能已处理，或消费提醒尚未启用）", 400: p.get("title") or "状态不对"}.get(e.code, p.get("title") or "失败")
        return e.code, {"ok": False, "error": msg, "detail": p.get("detail")}
    except (OSError, ValueError):  # URLError, refused, timeout: Financial Brain is down or not deployed
        return 502, {"ok": False, "error": "Financial Brain 连不上"}
