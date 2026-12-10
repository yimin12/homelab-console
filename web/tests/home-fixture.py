"""Serve a local build with deterministic topic loaders and the real SSE handler."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import app

assert app.DEV_NO_AUTH
fixtures = Path(sys.argv[1])
weather = json.loads((fixtures / "topic-me.json").read_text())
for topic in app.TOPICS:
    app.TOPICS[topic] = (60, lambda: {"ok": False})
app.TOPICS["apps"] = (60, lambda: {
    **app.apps_catalogue(), "ok": True,
    "apps": [{**a, **({"status": {"up": True, "ms": 1}} if a.get("ping") else {})}
             for a in app.apps_catalogue()["apps"]],
})
app.TOPICS["appinfo"] = (60, lambda: json.loads((fixtures / "topic-appinfo.json").read_text()))


def me():
    weather["home"]["current"]["temperature_2m"] = 20 + int(time.time()) % 30
    return weather


app.TOPICS["me"] = (1, me)
server = app.Server(("127.0.0.1", 0), app.Handler)
print(server.server_port, flush=True)
server.serve_forever()
