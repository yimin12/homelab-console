"""股票 page: the stock portfolio from Financial Brain (mch-brain, namespace quant), read only.

Topic "stocks" (load_stocks): GET /api/v1/stock/portfolio, trimmed to what the page shows. Money stays
in integer cents; a null cost basis, P&L or day change stays null (the page shows "—", never 0).
This module only ever sends GET: brokers are read only, and the dashboard triggers no sync, import or
trade. Like cards.py it reaches Financial Brain only inside the cluster (it has no login of its own).
"""
import json
import os
import re
import urllib.request

QUANT_API = os.environ.get("QUANT_API", "http://api.quant.svc:8080").rstrip("/")
PATH = "/api/v1/stock/portfolio"
# A standard OCC option symbol (padding optional), as mch-brain's parseOptionSymbol reads it.
OCC_RE = re.compile(r"([A-Z][A-Z0-9.]*)\s*(\d{2})(\d{2})(\d{2})([CP])(\d{8})")


def fetch(timeout=10):
    """The one upstream call: a GET, nothing else."""
    req = urllib.request.Request(QUANT_API + PATH, method="GET", headers={"Accept": "application/json"})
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
                         "brokers": sorted({p.get("broker") or "" for p in h.get("positions") or []})})
    holdings.sort(key=lambda h: -h["value"])
    sync = [{"provider": s.get("provider", ""), "status": s.get("status", ""), "message": s.get("message"),
             "checked_at": s.get("checked_at"), "credential_expires_on": s.get("credential_expires_on")}
            for s in d.get("sync") or []]
    return {"totals": totals, "accounts": accounts, "holdings": holdings, "sync": sync}


def load_stocks():
    return shape_portfolio(fetch())
