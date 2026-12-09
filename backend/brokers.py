"""股票 page, admin mode: one button per broker to log in again (券商重新登录).

The owner still logs in on each broker's own page. The dashboard asks mch-brain's broker-sync (its
login port, BROKER_SYNC_URL, which only this dashboard may reach) for a link, sends the browser there,
and hands the broker's answer back. No password, token or key passes through here, and broker-sync's
answers hold none.

- Fidelity, E*TRADE (SnapTrade): only while that broker's connection is disabled. The link repairs
  that connection, read only; SnapTrade then returns to /api/brokers/snaptrade/return.
- Robinhood: Robinhood's login page, which returns to /api/brokers/robinhood/callback with a one-time
  code (mode "redirect"). If Robinhood would not take that address (mode "paste"), the login ends on
  a 127.0.0.1 page that does not open, and the owner pastes that address into the page instead.
- IBKR: a Flex token is made only in Client Portal; the page links there and says what to do next.

The two return addresses do nothing but pass the outcome on to the 股票 page: the admin cookie is
SameSite=Strict, so a broker's cross-site redirect arrives without it. The page then finishes with
same-origin POSTs, which carry it: /api/brokers/robinhood/finish (the code) and /api/brokers/wake
(SnapTrade). broker-sync then syncs that broker at once, and the stocks topic reloads shortly after.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

BROKER_SYNC = os.environ.get("BROKER_SYNC_URL", "http://broker-sync.quant.svc:8090").rstrip("/")
SNAPTRADE_BROKERS = {"fidelity", "etrade"}
# Where the browser lands after a login: the 股票 page, told how it went.
BACK = "/stocks"
# SnapTrade's own outcome words, as it adds them to the return address.
SNAPTRADE_STATUS = {"SUCCESS": "ok", "ERROR": "error", "ABANDONED": "abandoned"}
# Longest Robinhood answer taken: its query, or the whole pasted address.
MAX_CALLBACK = 3000
# What the page may ask broker-sync to sync at once (after a SnapTrade return).
WAKEABLE = {"snaptrade"}


def _call(path, body=None, timeout=20):
    """(HTTP status, JSON object) from broker-sync. Failures come back as an error object."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BROKER_SYNC + path, data=data, method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
            return r.status, out if isinstance(out, dict) else {"ok": False, "error": "upstream"}
    except urllib.error.HTTPError as e:
        try:
            out = json.loads(e.read())
        except ValueError:
            out = None
        finally:
            e.close()
        if isinstance(out, dict) and isinstance(out.get("error"), str):
            return e.code, {"ok": False, "error": out["error"]}
        return 502, {"ok": False, "error": "upstream"}
    except (urllib.error.URLError, OSError, ValueError):
        return 502, {"ok": False, "error": "unreachable"}


def status():
    """Which brokers can be logged in to from here, and which need it."""
    return _call("/login/status")


def start(payload):
    """{"provider": "robinhood"} or {"provider": "snaptrade", "broker": "fidelity" | "etrade"}."""
    provider = payload.get("provider") if isinstance(payload, dict) else None
    if provider == "robinhood":
        code, out = _call("/login/robinhood", {})
    elif provider == "snaptrade" and payload.get("broker") in SNAPTRADE_BROKERS:
        code, out = _call("/login/snaptrade", {"broker": payload["broker"]})
    else:
        return 400, {"ok": False, "error": "unknown_broker"}
    if code == 200:
        url = out.get("url")
        # The browser is sent there, so it must be the broker's https page, nothing else.
        if not isinstance(url, str) or not url.startswith("https://"):
            return 502, {"ok": False, "error": "upstream"}
        return 200, {"ok": True, "url": url, "mode": out.get("mode") if out.get("mode") == "paste" else "redirect"}
    return code, out


def finish(callback):
    """Robinhood's answer: its redirect's query, or the whole address pasted in paste mode."""
    if not isinstance(callback, str) or not callback.strip() or len(callback) > MAX_CALLBACK:
        return 400, {"ok": False, "error": "bad_callback"}
    code, out = _call("/login/robinhood/finish", {"callback": callback.strip()})
    return code, ({"ok": True} if code == 200 else out)


def wake(providers):
    """Sync these providers now (only SnapTrade: Robinhood's finish already does)."""
    if not isinstance(providers, list) or not providers or not set(providers) <= WAKEABLE:
        return 400, {"ok": False, "error": "unknown_broker"}
    code, out = _call("/wake", {"providers": sorted(set(providers))})
    return code, ({"ok": True} if code == 200 else out)


def back(provider, result):
    """The 股票 page address after a login, with the outcome for the page to show."""
    return BACK + "?" + urllib.parse.urlencode({"login": provider, "result": result})


def robinhood_return(query):
    """Where Robinhood's return sends the browser: the 股票 page, holding the answer to finish with."""
    q = (query or "").strip()
    if not q or len(q) > MAX_CALLBACK:
        return back("robinhood", "bad_callback")
    return BACK + "?" + urllib.parse.urlencode({"login": "robinhood", "finish": q})


def snaptrade_result(query):
    """SnapTrade's return: ok, error or abandoned (anything unknown counts as an error)."""
    got = urllib.parse.parse_qs(query).get("status", [""])[0]
    return SNAPTRADE_STATUS.get(got, "error")
