"""Vercel function: checks everything now and adds it to the saved history.

Nothing is saved here. GitHub Actions does that.
"""
import json, sys, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import check

SAVED = "https://raw.githubusercontent.com/zuzu-18/status-page/data/status.json"


def current():
    with urllib.request.urlopen(urllib.request.Request(SAVED, headers=check.AGENT), timeout=10) as r:
        saved = json.load(r)
    old = check.index(saved)
    result = check.check_all(json.loads((ROOT / "sites.json").read_text()), old, datetime.now(timezone.utc))
    for i, p in enumerate(result["projects"]):
        before = old["projects"].get(p["name"], {})
        # GitHub limits requests from shared addresses. Keep the saved result, and say how old it is.
        if p["state"] == "unknown" and before.get("state") in ("passed", "failed"):
            result["projects"][i] = {**before, "read": saved["updated"]}
    return result


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if "?" in self.path:  # Each new address would skip the shared answer.
            return self.reply(400, {"error": "no parameters, please"}, "public, s-maxage=86400")
        try:
            self.reply(200, current(), "public, max-age=0, s-maxage=900")
        except Exception as e:
            print(repr(e))
            self.reply(502, {"error": "the check failed"}, "public, max-age=0, s-maxage=30")

    def reply(self, code, data, cache):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
