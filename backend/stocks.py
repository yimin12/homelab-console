"""股票 page: the stock portfolio from Financial Brain (mch-brain, namespace quant), read only.

Topic "stocks" (load_stocks), fetched every EVERY seconds and put together from four GETs:
- /api/v1/stock/portfolio: accounts, holdings, cost basis and broker connections, as of each broker's
  latest statement (broker-sync reads the brokers every 5 minutes).
- /api/v1/stock/live: the same holdings re-priced with market quotes by Financial Brain itself. When it
  has quotes (status live or closed), holdings and totals show those figures; accounts stay as stated.
- /api/v1/stock/net-value: today's net value, recorded once a minute; kept at one point per 5 minutes.
- /api/v1/stock/sparklines: each held stock's price through its last session.
Only the portfolio is needed; when one of the other three fails the page says so and shows the rest.
Each broker connection carries late_minutes once broker-sync has not reported it for three of its
intervals (SYNC_EVERY), so a sync that has stopped shows on the page instead of an old "ok".
Money stays in integer cents; a null cost basis, P&L or day change stays null (the page shows "—",
never 0). This module only ever sends GET: brokers are read only, and the dashboard triggers no sync,
import or trade. Like cards.py it reaches Financial Brain only inside the cluster (it has no login of
its own).
"""
import json
import os
import re
import time
import urllib.request
from datetime import datetime

QUANT_API = os.environ.get("QUANT_API", "http://api.quant.svc:8080").rstrip("/")
PATH = "/api/v1/stock/portfolio"
LIVE_PATH = "/api/v1/stock/live"
NET_PATH = "/api/v1/stock/net-value"
SPARK_PATH = "/api/v1/stock/sparklines"
EVERY = 300  # seconds between fetches
BUCKET = 300  # the net-value curve keeps the newest point of each 5-minute slot
QUOTED = {"live", "closed"}  # Financial Brain applied quotes; unconfigured / unavailable = statement prices
# Seconds between broker-sync's reports of each provider, as mch-brain's deploy/k8s/broker-sync.yaml sets
# them (BROKER_SYNC_INTERVAL_SECONDS, IBKR_FLEX_INTERVAL_SECONDS). Change both together.
SYNC_EVERY = {"snaptrade": 300, "robinhood_mcp": 300, "ibkr_flex": 3600}
LATE_AFTER = 3  # intervals without a report before a provider counts as late; one slow pass is normal
# A standard OCC option symbol (padding optional), as mch-brain's parseOptionSymbol reads it.
OCC_RE = re.compile(r"([A-Z][A-Z0-9.]*)\s*(\d{2})(\d{2})(\d{2})([CP])(\d{8})")


def fetch(path=PATH, timeout=10):
    """The only upstream call: a GET, nothing else."""
    req = urllib.request.Request(QUANT_API + path, method="GET", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def option_of(symbol):
    m = OCC_RE.fullmatch((symbol or "").strip().upper())
    if not m:
        return None
    u, yy, mm, dd, t, strike = m.groups()
    return {"underlying": u, "expiry": f"20{yy}-{mm}-{dd}", "type": "call" if t == "C" else "put", "strike": int(strike) / 1000}


def _int_or_none(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _num_or_none(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def shape_holding(h):
    cls = h.get("asset_class", "security")
    cost, value = _int_or_none(h.get("cost_basis_cents")), h.get("market_value_cents") or 0
    return {"symbol": (h.get("symbol") or "").strip(), "description": h.get("description") or "", "class": cls,
            "option": option_of(h.get("symbol")) if cls == "option" else None, "quantity": h.get("quantity"),
            "price": h.get("last_price"), "value": value, "cost_basis": cost,
            "unrealized": None if cost is None or cls == "cash" else value - cost,
            "day_change": _int_or_none(h.get("day_change_cents"))}


def shape_account(a):
    return {"broker": a.get("broker") or "", "label": a.get("account_label") or "", "source": a.get("source") or "",
            "key": a.get("account_key") or f"{a.get('broker') or ''}:{a.get('account_label') or ''}",
            "as_of": a.get("as_of"), "value": a.get("value_cents") or 0, "cash": a.get("cash_cents") or 0,
            "reported": _int_or_none(a.get("reported_value_cents")),
            "positions": a.get("position_count") or 0,
            "warnings": [w for w in a.get("warnings") or [] if isinstance(w, str)],
            "holdings": [shape_holding(h) for h in a.get("holdings") or []]}


def shape_portfolio(d):
    if not isinstance(d, dict) or not isinstance(d.get("totals"), dict):
        raise ValueError("unexpected portfolio shape")
    t = d["totals"]
    totals = {"value": t.get("value_cents") or 0, "cash": t.get("cash_cents") or 0,
              "cost_basis": _int_or_none(t.get("cost_basis_cents")),
              "unrealized": _int_or_none(t.get("unrealized_cents")), "day_change": _int_or_none(t.get("day_change_cents")),
              "missing_cost": t.get("positions_missing_cost") or 0, "missing_day_change": t.get("positions_missing_day_change") or 0}
    # The statements' own total. `value` above becomes the quoted net value when there are quotes; the
    # accounts (as stated) are checked against this one.
    totals["statement_value"] = totals["value"]
    accounts = [shape_account(a) for a in d.get("accounts") or []]
    accounts.sort(key=lambda a: -a["value"])
    # Cash and margin debt apart, from the accounts' own cash (exact cents): a margin loan in one account
    # is not "negative cash" in another. Only shown when the parts add back to the total exactly.
    cash_held = sum(a["cash"] for a in accounts if a["cash"] > 0)
    borrowed = sum(a["cash"] for a in accounts if a["cash"] < 0)
    totals["cash_split"] = ({"held": cash_held, "borrowed": borrowed}
                            if cash_held + borrowed == totals["cash"] else None)
    # The accounts must add up to the total; the page says so plainly when they do not.
    totals["accounts_sum"] = sum(a["value"] for a in accounts)
    holdings = []
    for h in d.get("holdings") or []:
        cls = h.get("asset_class", "security")
        if cls == "cash":
            continue
        opt = option_of(h.get("symbol")) if cls == "option" else None
        holdings.append({"symbol": (h.get("symbol") or "").strip(), "description": h.get("description") or "", "class": cls,
                         "option": opt, "quantity": h.get("quantity"), "price": h.get("last_price"),
                         "value": h.get("market_value_cents") or 0, "cost_basis": _int_or_none(h.get("cost_basis_cents")),
                         "unrealized": _int_or_none(h.get("unrealized_cents")), "day_change": _int_or_none(h.get("day_change_cents")),
                         "weight": h.get("weight") or 0,
                         "brokers": sorted({p.get("broker") or "" for p in h.get("positions") or []}),
                         "quoted": False, "price_time": None, "underlying_price": None})
    holdings.sort(key=lambda h: -h["value"])
    sync = [{"provider": s.get("provider", ""), "status": s.get("status", ""), "message": s.get("message"),
             "checked_at": s.get("checked_at"), "credential_expires_on": s.get("credential_expires_on")}
            for s in d.get("sync") or []]
    return {"totals": totals, "accounts": accounts, "holdings": holdings, "sync": sync}


def apply_live(out, live):
    """Puts Financial Brain's quoted figures over the statement's, in place, and says how it went.

    Only holdings and totals change, and only when Financial Brain applied quotes (status live or
    closed). Accounts keep their statement values: the quotes are per symbol, not per account.
    """
    if not isinstance(live, dict) or not isinstance(live.get("totals"), dict) or not isinstance(live.get("holdings"), list):
        raise ValueError("unexpected live shape")
    status = live.get("status") if isinstance(live.get("status"), str) else "unavailable"
    lt = live["totals"]
    quotes = {"status": status, "message": live.get("message") if isinstance(live.get("message"), str) else None,
              "checked_at": live.get("checked_at"), "session": live.get("last_session"),
              "not_quoted": _int_or_none(lt.get("holdings_not_quoted")) or 0}
    if status not in QUOTED or _int_or_none(lt.get("value_cents")) is None:
        return quotes
    by = {(q.get("asset_class"), (q.get("symbol") or "").strip()): q for q in live["holdings"] if isinstance(q, dict)}
    for h in out["holdings"]:
        q = by.get((h["class"], h["symbol"]))
        if q is None or _int_or_none(q.get("market_value_cents")) is None:
            continue
        h.update(price=_num_or_none(q.get("price")), value=q["market_value_cents"],
                 day_change=_int_or_none(q.get("day_change_cents")), unrealized=_int_or_none(q.get("unrealized_cents")),
                 weight=_num_or_none(q.get("weight")) or 0, quoted=q.get("quoted") is True,
                 price_time=q.get("price_time") if isinstance(q.get("price_time"), str) else None,
                 underlying_price=_num_or_none(q.get("underlying_price")))
    out["holdings"].sort(key=lambda h: -h["value"])
    out["totals"].update(value=lt["value_cents"], unrealized=_int_or_none(lt.get("unrealized_cents")),
                         day_change=_int_or_none(lt.get("day_change_cents")),
                         missing_day_change=_int_or_none(lt.get("holdings_missing_day_change")) or 0)
    return quotes


def _epoch(iso):
    try:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
    except (AttributeError, TypeError, ValueError):
        return None


def mark_late(sync, now):
    """Sets late_minutes on each provider: minutes since its last report once that is overdue, else None.

    A provider with an unknown interval or no report time is never called late.
    """
    for s in sync:
        every, at = SYNC_EVERY.get(s.get("provider")), _epoch(s.get("checked_at"))
        age = now - at if every and at is not None else None
        s["late_minutes"] = int(age // 60) if age is not None and age > LATE_AFTER * every else None
    return sync


def shape_net_value(d):
    """Today's net value as [epoch seconds, cents], the newest point of each 5-minute slot."""
    if not isinstance(d, dict) or not isinstance(d.get("points"), list):
        raise ValueError("unexpected net-value shape")
    slots = {}
    for p in d["points"]:
        at = _epoch(p.get("at")) if isinstance(p, dict) else None
        cents = _int_or_none(p.get("value_cents")) if isinstance(p, dict) else None
        if at is None or cents is None:
            continue
        slot = at // BUCKET
        if slot not in slots or slots[slot][0] <= at:
            slots[slot] = [at, cents]
    return {"session": d.get("session"), "previous_close": _int_or_none(d.get("previous_close_cents")),
            "points": [slots[k] for k in sorted(slots)]}


def shape_sparklines(d):
    """symbol -> its prices through the last session, oldest first."""
    if not isinstance(d, dict) or not isinstance(d.get("series"), list):
        raise ValueError("unexpected sparklines shape")
    out = {}
    for s in d["series"]:
        if not isinstance(s, dict) or not isinstance(s.get("symbol"), str) or not isinstance(s.get("points"), list):
            continue
        timed = [(_epoch(p.get("at")), _num_or_none(p.get("price"))) for p in s["points"] if isinstance(p, dict)]
        prices = [price for at, price in sorted(x for x in timed if x[0] is not None and x[1] is not None)]
        if len(prices) >= 2:
            out[s["symbol"].strip()] = [round(x, 4) for x in prices]
    return {"session": d.get("session"), "series": out}


def _optional(path, shape, failed, name, timeout=10):
    try:
        return shape(fetch(path, timeout))
    except Exception as err:  # this part is left out; the portfolio still shows
        print(f"stocks {name} error:", type(err).__name__, str(err)[:200], flush=True)
        failed.append(name)
        return None


def load_stocks():
    out = shape_portfolio(fetch(PATH))
    mark_late(out["sync"], time.time())
    failed = []
    # Quotes come from Financial Brain's quote provider and may take a moment; the rest is its own database.
    live = _optional(LIVE_PATH, lambda d: d, failed, "live", timeout=20)
    try:
        out["quotes"] = apply_live(out, live) if live is not None else {"status": "unreachable"}
    except ValueError:
        failed.append("live")
        out["quotes"] = {"status": "unreachable"}
    out["intraday"] = _optional(NET_PATH, shape_net_value, failed, "net-value")
    out["sparklines"] = _optional(SPARK_PATH, shape_sparklines, failed, "sparklines")
    out["failed"] = failed
    out["every"] = EVERY
    return out
