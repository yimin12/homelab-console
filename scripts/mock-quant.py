#!/usr/bin/env python3
"""Development stand-in for Financial Brain's card-benefits and stock APIs (no real data), for trying the
信用卡 and 股票 pages locally. Serves this month's benefits, the unmatched postings count, the spend
alerts, and a made-up stock portfolio with quotes, today's net value and sparklines.

    python3 scripts/mock-quant.py [port]           # default 18940; SPEND_ALERTS=on|empty|off
    cd backend && DEV_NO_AUTH=1 PORT=18931 QUANT_API=http://127.0.0.1:18940 python3 app.py

SPEND_ALERTS=off answers 404 for the spend-alert paths, like a Financial Brain without the feature.
STOCK_QUOTES=live|closed|unavailable|down picks what /api/v1/stock/live answers (down: HTTP 503).
STOCK_SYNC=late makes Robinhood's last sync 25 minutes old, so the page shows it as late.

It also stands in for broker-sync's login port (backend/brokers.py): start the backend with
BROKER_SYNC_URL=http://127.0.0.1:<port> too. BROKER_LOGIN=ok|broken|paste: broken shows Fidelity's
SnapTrade connection as disabled; paste makes Robinhood's login end in the paste box. The login links
point at https://login.mock.invalid/, which never resolves: a browser test answers them itself.
"""
import datetime
import json
import math
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = os.environ.get("SPEND_ALERTS", "on")
QUOTES = os.environ.get("STOCK_QUOTES", "live")
SYNC = os.environ.get("STOCK_SYNC", "ok")
LOGIN = os.environ.get("BROKER_LOGIN", "ok")
MOCK_LOGIN = "https://login.mock.invalid"
BASE = "/api/v1/card-benefits"
TODAY = datetime.date.today()


def day(n):
    return (TODAY - datetime.timedelta(days=n)).isoformat()


def alert(i, kind, rule, severity, merchant, ago, amount, monthly=0, one_time=0, card="Amex Gold"):
    return {"id": f"00000000-0000-4000-8000-{i:012d}", "kind": kind, "rule": rule, "severity": severity, "status": "open",
            "merchant": merchant, "occurred_on": day(ago), "amount_cents": amount, "monthly_savings_cents": monthly,
            "one_time_cents": one_time, "explanation": f"Mock {rule.replace('_', ' ')} at {merchant}", "details": {},
            "card_id": None, "card_name": card, "card_linked": card is not None, "account_name": "Checking",
            "account_mask": "1001", "transactions": [], "first_detected_at": day(ago) + "T12:00:00Z", "status_changed_at": None}


ALERTS = [] if MODE == "empty" else [
    alert(1, "subscription", "price_increase", "medium", "Netflix", 3, 300, monthly=300),
    alert(2, "fee", "foreign_transaction_fee", "low", "Hotel Lisboa", 12, 942, monthly=942),
    alert(3, "anomaly", "duplicate_charge", "high", "Whole Foods", 1, 8734, one_time=8734),
    alert(4, "wrong_card", "wrong_card", "medium", "Delta Air Lines", 6, 1250, monthly=1250, card="Chase Freedom"),
    alert(5, "subscription", "unused_subscription", "low", "Peloton", 20, 4400, monthly=4400),
    alert(6, "fee", "interest_charge", "high", None, 9, 2310, monthly=2310, card=None),
    alert(7, "anomaly", "unusual_amount", "medium", "Costco", 2, 61299),
]


def summary():
    open_ = [a for a in ALERTS if a["status"] == "open"]
    kinds = [{"kind": k, "open": sum(a["kind"] == k for a in open_),
              "monthly_savings_cents": sum(a["monthly_savings_cents"] for a in open_ if a["kind"] == k),
              "one_time_cents": sum(a["one_time_cents"] for a in open_ if a["kind"] == k)}
             for k in ("subscription", "fee", "anomaly", "wrong_card") if any(a["kind"] == k for a in open_)]
    return {"transactions": 240, "first_transaction_on": day(400), "last_synced_at": day(0) + "T08:00:00Z",
            "unlinked_accounts": 0, "monthly_savings_cents": sum(a["monthly_savings_cents"] for a in open_),
            "one_time_cents": sum(a["one_time_cents"] for a in open_), "kinds": kinds,
            "wrong_card": {"monthly_missed_cents": 1250, "days": 90, "purchases": 9}}


def month(m):
    end = (datetime.date(int(m[:4]), int(m[5:]), 28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)
    b = {"id": "b1", "name": "Dining credit", "cycle": "monthly", "amount_cents": 1000, "used_cents": 400, "remaining_cents": 600,
         "period_start": m + "-01", "period_end": end.isoformat(), "usages": [], "postings": []}
    return {"month": m, "totals": {"amount_cents": 1000, "used_cents": 400, "remaining_cents": 600},
            "cards": [{"id": "c1", "issuer": "Amex", "name": "Gold", "annual_fee_cents": 32500, "benefits": [b]}]}


# 股票: two made-up accounts. Quoted prices move 1-2% from the statement's.
HOLD = [  # symbol, class, broker, account, quantity, statement price, cost, quoted price
    ("MOCKA", "security", "robinhood", "Individual", 120, 210.0, 1800000, 214.3),
    ("MOCKB", "security", "fidelity", "Brokerage ••1001", 300, 55.5, 1500000, 54.9),
    ("MOCKC", "security", "robinhood", "Individual", 40, 410.0, None, 418.2),
    ("MOCKA 270115C00250000", "option", "robinhood", "Individual", -1, 6.2, -80000, 7.1),
]
CASH = {("robinhood", "Individual"): -500000, ("fidelity", "Brokerage ••1001"): 250000}


def stock_portfolio():
    holdings, accounts = [], {}
    for sym, cls, broker, acct, q, price, cost, _ in HOLD:
        mult = 100 if cls == "option" else 1
        value = round(q * mult * price * 100)
        pos = {"broker": broker, "account_label": acct, "account": None, "quantity": q, "market_value_cents": value}
        holdings.append({"symbol": sym, "description": f"Mock {sym.split()[0]}", "asset_class": cls, "quantity": q, "last_price": price,
                         "market_value_cents": value, "cost_basis_cents": cost, "unrealized_cents": None if cost is None else value - cost,
                         "day_change_cents": None, "weight": 0, "positions": [pos]})
        a = accounts.setdefault((broker, acct), [])
        a.append({"symbol": sym, "description": f"Mock {sym.split()[0]}", "asset_class": cls, "quantity": q, "last_price": price,
                  "market_value_cents": value, "cost_basis_cents": cost, "day_change_cents": None})
    accts = []
    for (broker, acct), hs in accounts.items():
        cash = CASH[(broker, acct)]
        hs = hs + [{"symbol": "USD", "description": None, "asset_class": "cash", "quantity": None, "last_price": None,
                    "market_value_cents": cash, "cost_basis_cents": None, "day_change_cents": None}]
        accts.append({"import_id": "00000000-0000-4000-8000-000000000001", "broker": broker, "account_label": acct, "source": "api",
                      "as_of": day(0), "value_cents": sum(h["market_value_cents"] for h in hs), "cash_cents": cash,
                      "position_count": len(hs), "warnings": [], "reported_value_cents": None, "holdings": hs})
    total = sum(a["value_cents"] for a in accts)
    for h in holdings:
        h["weight"] = h["market_value_cents"] / total
    cost = [h for h in holdings if h["cost_basis_cents"] is not None]
    utc = datetime.datetime.now(datetime.timezone.utc)
    now = utc.isoformat()
    ago = lambda minutes: (utc - datetime.timedelta(minutes=minutes)).isoformat()
    return {"totals": {"value_cents": total, "cash_cents": sum(CASH.values()),
                       "cost_basis_cents": sum(h["cost_basis_cents"] for h in cost),
                       "unrealized_cents": sum(h["unrealized_cents"] for h in cost), "day_change_cents": None,
                       "positions_missing_cost": len(holdings) - len(cost), "positions_missing_day_change": len(holdings)},
            "accounts": accts, "holdings": holdings,
            "sync": [{"provider": "robinhood_mcp", "status": "ok", "message": None, "credential_expires_on": None,
                      "checked_at": ago(25) if SYNC == "late" else now},
                     {"provider": "snaptrade", "status": "attention", "message": "Mock: one account needs a look.",
                      "credential_expires_on": None, "checked_at": now},
                     # Hourly, so 40 minutes is on time.
                     {"provider": "ibkr_flex", "status": "ok", "message": None, "credential_expires_on": "2027-10-05",
                      "checked_at": ago(40)}]}


def stock_live():
    p = stock_portfolio()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if QUOTES == "unavailable":
        status, quoted = "unavailable", False
    else:
        status, quoted = QUOTES, True
    out = []
    for (sym, cls, _, _, q, price, cost, live), h in zip(HOLD, p["holdings"]):
        mult = 100 if cls == "option" else 1
        use = live if quoted and cls == "security" else price  # the option has no quote: statement price
        value = round(q * mult * use * 100)
        out.append({"symbol": sym, "asset_class": cls, "price": use, "price_time": now if use != price else None,
                    "quoted": use != price, "market_value_cents": value,
                    "day_change_cents": round(q * mult * (use - price) * 100) if use != price else None,
                    "unrealized_cents": None if cost is None else value - cost,
                    "underlying_price": 214.3 if cls == "option" else None})
    value = p["totals"]["cash_cents"] + sum(h["market_value_cents"] for h in out)
    for h in out:
        h["weight"] = h["market_value_cents"] / value
    out.sort(key=lambda h: -h["market_value_cents"])
    withcost = [h for h in out if h["unrealized_cents"] is not None]
    withday = [h for h in out if h["day_change_cents"] is not None]
    return {"status": status, "message": "Quotes could not be read." if status == "unavailable" else None, "checked_at": now,
            "last_session": day(0) if status != "unavailable" else None,
            "totals": {"value_cents": value, "cash_cents": p["totals"]["cash_cents"],
                       "unrealized_cents": sum(h["unrealized_cents"] for h in withcost),
                       "day_change_cents": sum(h["day_change_cents"] for h in withday) if withday else None,
                       "holdings_missing_day_change": len(out) - len(withday),
                       "holdings_not_quoted": sum(not h["quoted"] for h in out)},
            "holdings": out}


def session_minutes():
    """One point a minute from 9:30 New York (14:30 UTC in winter) until now or 16:00."""
    open_ = datetime.datetime.combine(TODAY, datetime.time(14, 30), datetime.timezone.utc)
    n = int(min(390, max(60, (datetime.datetime.now(datetime.timezone.utc) - open_).total_seconds() // 60)))
    return [(open_ + datetime.timedelta(minutes=i)) for i in range(n + 1)]


def stock_net_value():
    end = stock_live()["totals"]["value_cents"]
    mins = session_minutes()
    pts = [{"at": t.isoformat().replace("+00:00", "Z"), "value_cents": round(end * (1 + 0.004 * math.sin(i / 37) - 0.003 * (1 - i / len(mins))))}
           for i, t in enumerate(mins)]
    return {"session": day(0), "previous_close_cents": round(end * 0.995), "points": pts}


def stock_sparklines():
    mins = session_minutes()[::5]
    series = [{"symbol": sym, "points": [{"at": t.isoformat().replace("+00:00", "Z"), "price": round(price + (live - price) * i / (len(mins) - 1)
                                                                                                         + price * 0.003 * math.sin(i / 3), 4)}
                                         for i, t in enumerate(mins)]}
              for sym, cls, _, _, _, price, _, live in HOLD if cls == "security"]
    return {"session": day(0), "series": series}


class H(BaseHTTPRequestHandler):
    def reply(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json" if code < 400 else "application/problem+json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: C901 - one branch per mocked path
        path, _, query = self.path.partition("?")
        if path == "/login/status":
            return self.reply(200, login_status())
        if path == "/api/v1/stock/portfolio":
            return self.reply(200, stock_portfolio())
        if path == "/api/v1/stock/live":
            return self.reply(503, {"title": "Unavailable"}) if QUOTES == "down" else self.reply(200, stock_live())
        if path == "/api/v1/stock/net-value":
            return self.reply(200, stock_net_value())
        if path == "/api/v1/stock/sparklines":
            return self.reply(200, stock_sparklines())
        sub = path[len(BASE):] if path.startswith(BASE) else None
        if sub and sub.startswith("/spend-alerts") and MODE == "off":
            return self.reply(404, {"title": "Not Found"})
        if sub == "/spend-alerts/summary":
            return self.reply(200, summary())
        if sub == "/spend-alerts":
            status = dict(p.split("=", 1) for p in query.split("&") if "=" in p).get("status", "open")
            return self.reply(200, {"alerts": sorted((a for a in ALERTS if a["status"] == status), key=lambda a: a["occurred_on"], reverse=True)})
        if sub and re.fullmatch(r"/months/20\d\d-\d\d", sub):
            return self.reply(200, month(sub[len("/months/"):]))
        if sub == "/spend-advice":
            return self.reply(200, advice())
        if sub == "/postings":
            return self.reply(200, {"postings": [{"id": "p1"}]})
        return self.reply(404, {"title": "Not Found"})

    def do_POST(self):
        if self.path in ("/login/robinhood", "/login/snaptrade", "/login/robinhood/finish", "/wake"):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            return self.reply(*broker_login(self.path, body))
        m = re.fullmatch(BASE + r"/spend-alerts/([0-9a-f-]{36})/status", self.path)
        if not m or MODE == "off":
            return self.reply(404, {"title": "Not Found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if body.get("status") not in ("open", "dismissed", "not_suspicious"):
            return self.reply(400, {"title": "Invalid body"})
        for a in ALERTS:
            if a["id"] == m.group(1):
                a["status"], a["status_changed_at"] = body["status"], datetime.datetime.now(datetime.timezone.utc).isoformat()
                return self.reply(200, a)
        return self.reply(404, {"title": "Unknown alert"})


def login_status():
    return {"snaptrade": {"configured": True, "connections": [{"broker": "fidelity", "disabled": LOGIN == "broken"},
                                                             {"broker": "etrade", "disabled": False}]},
            "robinhood": {"logged_in": True, "refresh_token": True, "mode": "paste" if LOGIN == "paste" else "redirect"},
            "ibkr_flex": {"configured": True, "expires_on": day(-20)}}  # 20 days ahead: the amber reminder


def broker_login(path, body):
    """broker-sync's answers, with links to the never-resolving mock login host."""
    if path == "/login/robinhood":
        return 200, {"url": f"{MOCK_LOGIN}/robinhood?state=mock", "mode": "paste" if LOGIN == "paste" else "redirect"}
    if path == "/login/snaptrade":
        if body.get("broker") == "fidelity" and LOGIN == "broken":
            return 200, {"url": f"{MOCK_LOGIN}/snaptrade"}
        return 409, {"ok": False, "error": "connected", "message": "That broker's connection is working."}
    if path == "/login/robinhood/finish":
        if "state=mock" in str(body.get("callback")):
            return 200, {"ok": True, "refresh_token": True}
        return 409, {"ok": False, "error": "expired", "message": "This login was not started here or took too long."}
    return 200, {"ok": True, "providers": [p for p in body.get("providers") or [] if p == "snaptrade"]}


def advice():
    """A made-up monthly spending advice (消费建议); SPEND_ADVICE=none for the state before the first report."""
    months = [{"month": f"{2024 + (i + 11) // 12}-{(i + 11) % 12 + 1:02d}", "spend_cents": 250000 + (i * 7919) % 120000}
              for i in range(36)]
    base = {"months": months, "categories": [
        {"category": "dining", "last12_monthly_cents": 85000, "prev12_monthly_cents": 70000},
        {"category": "shopping", "last12_monthly_cents": 45000, "prev12_monthly_cents": 52000}],
        "coverage": {"from": "2024-01-03", "to": day(1), "months": 36, "cards": [
            {"card": "Amex Gold", "plaid_from": "2024-12-10", "statement_from": "2024-01-03", "to": day(1), "purchases": 310},
            {"card": "Unlinked account", "plaid_from": "2024-12-09", "statement_from": None, "to": day(30), "purchases": 12}]}}
    if os.environ.get("SPEND_ADVICE") == "none":
        return dict(base, report=None, generated_at=None, model=None, period_from=None, period_to=None)
    cut = {"title": "取消 Mock Stream", "merchant": "Mock Stream", "category": "entertainment", "action": "cancel",
           "current_monthly_cents": 1599, "monthly_savings_cents": 1599, "confidence": "high",
           "reason": "连续 14 个月每月 $15.99，同期还有另外两个流媒体。", "how": "到账户设置里取消自动续费。"}
    report = {"summary": "近 12 个月每月平均约 $3,100，餐饮比前一年多了两成；订阅和外卖是最容易砍的。",
              "current_monthly_cents": 310000, "target_monthly_cents": 240000,
              "cuts": [dict(cut, title="外卖每周最多一次", merchant="Mock Delivery", category="dining", action="reduce",
                            current_monthly_cents=42000, monthly_savings_cents=28000, confidence="medium",
                            reason="每月 18 次外卖，平均每次 $23。", how="改成周末一次，其余自己做或自取。"), cut],
              "budgets": [{"category": "dining", "current_monthly_cents": 85000, "target_monthly_cents": 55000, "note": "外卖减到每周一次。"},
                          {"category": "shopping", "current_monthly_cents": 45000, "target_monthly_cents": 35000, "note": ""}],
              "observations": ["每年 11 月购物明显偏高。"], "questions": ["Mock Outlet 是谁的消费？"]}
    return dict(base, report=report, generated_at=f"{day(7)}T14:00:00Z", model="opus", period_from="2024-01-03", period_to=day(8))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18940
    print(f"mock Financial Brain on :{port} (SPEND_ALERTS={MODE})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
