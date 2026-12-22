"""Checks each website and project in sites.json and updates status.json.

Usage: python check.py <config> <status file>
Uses only the standard library. Set GITHUB_TOKEN to raise the GitHub API limit.
"""
import json, os, socket, ssl, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

DAYS = 90
AGENT = {"User-Agent": "status-page"}


def fetch(url):
    """Return (ok, milliseconds, reason) for one request."""
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=10) as r:
            r.read(1024)
            return True, round((time.monotonic() - start) * 1000), ""
    except urllib.error.HTTPError as e:
        return False, None, f"HTTP {e.code}"
    except Exception as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLError):
            return False, None, "Certificate problem"
        if isinstance(reason, socket.gaierror):
            return False, None, "Address not found"
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return False, None, "Timed out"
        return False, None, "Could not connect"


def cert_days(url):
    """Days until the TLS certificate expires, or None."""
    u = urlparse(url)
    if u.scheme != "https":
        return None
    try:
        with socket.create_connection((u.hostname, u.port or 443), timeout=10) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname) as t:
                return int((ssl.cert_time_to_seconds(t.getpeercert()["notAfter"]) - time.time()) // 86400)
    except OSError:
        return None


def check_website(site, old, now):
    out = {"name": site["name"], "url": site["url"], "days": old.get("days", {}) if old.get("url") == site["url"] else {}}
    if not site["url"]:
        return {**out, "state": "pending", "days": {}}
    ok, ms, reason = fetch(site["url"])
    if not ok:  # A single failed request is often just the network.
        time.sleep(5)
        ok, ms, reason = fetch(site["url"])
    day = out["days"].setdefault(now.strftime("%Y-%m-%d"), {"checks": 0, "ok": 0})
    day["checks"] += 1
    day["ok"] += ok
    oldest = (now - timedelta(days=DAYS - 1)).strftime("%Y-%m-%d")
    out["days"] = {d: v for d, v in sorted(out["days"].items()) if d >= oldest}
    return {**out, "state": "up" if ok else "down", "ms": ms, "reason": reason, "cert_days": cert_days(site["url"])}


def check_project(p):
    out = {"name": p["name"], "what": p["what"], "url": f"https://github.com/{p['repo']}", "state": "unknown"}
    path = f"workflows/{p['workflow']}/runs" if p["workflow"] else "runs"
    url = f"https://api.github.com/repos/{p['repo']}/actions/{path}?branch=main&status=completed&per_page=20"
    headers = dict(AGENT)
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
            runs = json.load(r)["workflow_runs"]
    except Exception:
        return out
    for run in runs:
        if run["conclusion"] in ("success", "failure", "timed_out"):
            return {**out, "state": "passed" if run["conclusion"] == "success" else "failed",
                    "when": run["updated_at"], "run": run["html_url"]}
    return out


def main(config, status):
    with open(config) as f:
        cfg = json.load(f)
    try:
        with open(status) as f:
            old = {w["name"]: w for w in json.load(f)["websites"]}
    except FileNotFoundError:
        old = {}
    now = datetime.now(timezone.utc)
    result = {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "websites": [check_website(s, old.get(s["name"], {}), now) for s in cfg["websites"]],
              "projects": [check_project(p) for p in cfg["projects"]]}
    with open(status, "w") as f:
        json.dump(result, f, indent=1)
    for x in result["websites"] + result["projects"]:
        print(x["state"], x["name"], x.get("ms") or x.get("reason") or x.get("when") or "")


if __name__ == "__main__":
    main(*sys.argv[1:3])
