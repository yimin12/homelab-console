#!/usr/bin/env python3
"""Development stand-in for Financial Brain's card-benefits API (no real data), for trying the 信用卡
page locally. Serves this month's benefits, the unmatched postings count and the spend alerts.

    python3 scripts/mock-quant.py [port]           # default 18940; SPEND_ALERTS=on|empty|off
    cd backend && DEV_NO_AUTH=1 PORT=18931 QUANT_API=http://127.0.0.1:18940 python3 app.py

SPEND_ALERTS=off answers 404 for the spend-alert paths, like a Financial Brain without the feature.
"""
import datetime
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = os.environ.get("SPEND_ALERTS", "on")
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


class H(BaseHTTPRequestHandler):
    def reply(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json" if code < 400 else "application/problem+json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path, _, query = self.path.partition("?")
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
        if sub == "/postings":
            return self.reply(200, {"postings": [{"id": "p1"}]})
        return self.reply(404, {"title": "Not Found"})

    def do_POST(self):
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


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18940
    print(f"mock Financial Brain on :{port} (SPEND_ALERTS={MODE})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
