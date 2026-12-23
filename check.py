"""Checks each website and project in sites.json and updates status.json.

Usage: python check.py <config> <status file>
Uses only the standard library. Set GITHUB_TOKEN to raise the GitHub API limit.
"""
import json, os, socket, ssl, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

DAYS = 90      # daily totals to keep
TIMES = 400    # response times to keep, per website
EVENTS = 200   # log lines to keep
AGENT = {"User-Agent": "status-page"}
ISO = "%Y-%m-%dT%H:%M:%SZ"
FAILED = {"failure": "", "timed_out": "it timed out", "startup_failure": "it could not start"}


def fetch(url):
    """Return (ok, milliseconds, reason) for one request."""
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=10) as r:
            r.read(1024)
            ms, host = round((time.monotonic() - start) * 1000), urlparse(r.url).hostname
            # A login page on another address would otherwise count as an answer.
            if host != urlparse(url).hostname:
                return False, None, f"Redirected to {host}"
            return True, ms, ""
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


def cert_expires(url):
    """When the TLS certificate expires, or None if it could not be read."""
    u = urlparse(url)
    if u.scheme != "https":
        return None
    try:
        with socket.create_connection((u.hostname, u.port or 443), timeout=10) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname) as t:
                end = ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])
                return datetime.fromtimestamp(end, timezone.utc).strftime(ISO)
    except OSError:
        return None


def check_website(site, old, now):
    """Return the website's new record and the log lines it caused."""
    stamp = now.strftime(ISO)
    if old.get("url") != site["url"]:
        old = {}
    ok, ms, reason = fetch(site["url"])
    if not ok:  # A single failed request is often just the network.
        time.sleep(5)
        ok, ms, reason = fetch(site["url"])
    state = "up" if ok else "down"

    days, times = dict(old.get("days", {})), dict(old.get("times", {}))
    today = now.strftime("%Y-%m-%d")
    day = days.get(today, {"checks": 0, "ok": 0})
    days[today] = {"checks": day["checks"] + 1, "ok": day["ok"] + ok}
    oldest = (now - timedelta(days=DAYS - 1)).strftime("%Y-%m-%d")
    times[stamp] = ms

    events, since = [], old.get("since")
    if not since or old.get("state") != state:
        events.append({"time": stamp, "name": site["name"], "state": state, "url": site["url"],
                       "note": reason or ("" if since else "first check in this log"),
                       **({"after": since} if since else {})})
        since = stamp
    return {"name": site["name"], "url": site["url"], "state": state, "since": since, "ms": ms, "reason": reason,
            "cert_expires": cert_expires(site["url"]),
            "days": {d: v for d, v in sorted(days.items()) if d >= oldest},
            "times": dict(sorted(times.items())[-TIMES:])}, events


def get_runs(p):
    url = (f"https://api.github.com/repos/{p['repo']}/actions/workflows/{p['workflow']}/runs"
           "?branch=main&status=completed&per_page=20")
    headers = dict(AGENT)
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
        found = json.load(r)["workflow_runs"]
    # updated_at is no use here: GitHub changes it long after a run has ended.
    return [{"id": f"{x['id']}.{x['run_attempt']}", "state": "failed" if x["conclusion"] in FAILED else "passed",
             "when": x["run_started_at"], "run": x["html_url"],
             "reason": FAILED.get(x["conclusion"], "")}
            for x in found if x["conclusion"] == "success" or x["conclusion"] in FAILED]


def check_project(p, old, now):
    """Return the project's new record and the log lines it caused."""
    base = f"https://github.com/{p['repo']}"
    out = {"name": p["name"], "what": p["what"], "url": base,
           "workflow": f"{base}/blob/main/.github/workflows/{p['workflow']}"}
    if old.get("workflow") != out["workflow"]:
        old = {}
    try:
        runs = get_runs(p)
    except Exception as e:
        reason = f"GitHub answered HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else "GitHub did not answer"
        keep = {k: old[k] for k in ("when", "run", "logged") if k in old}
        return {**out, "state": "unknown", "reason": reason, **keep}, []
    if not runs:
        return {**out, "state": "unknown", "reason": "No finished run yet"}, []
    last = max(runs, key=lambda x: x["when"])
    if "logged" in old:
        new = [x for x in runs if x["id"] not in old["logged"]]
    else:  # First time: the last run, and whatever ran in the past 30 days.
        month = (now - timedelta(days=30)).strftime(ISO)
        new = [x for x in runs if x is last or x["when"] >= month]
    events = [{"time": x["when"], "name": p["name"], "state": x["state"], "note": x["reason"], "url": x["run"]} for x in new]
    return {**out, "state": last["state"], "reason": last["reason"], "when": last["when"], "run": last["run"],
            "logged": [x["id"] for x in runs]}, events


def index(data):
    return {"sites": {w["name"]: w for w in data["websites"]}, "projects": {p["name"]: p for p in data["projects"]},
            "events": [e for e in data.get("events", []) if e["time"] and e["name"]]}


def load(path):
    """Read the previous results. A missing or broken file means starting again."""
    try:
        with open(path) as f:
            return index(json.load(f))
    except FileNotFoundError:
        print("no previous results")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        print("previous results are broken, starting again:", repr(e))
    return {"sites": {}, "projects": {}, "events": []}


def check_all(cfg, old, now):
    """Check everything at the same time and return the new results."""
    with ThreadPoolExecutor(10) as pool:
        sites = pool.map(lambda s: check_website(s, old["sites"].get(s["name"], {}), now), cfg["websites"])
        projects = pool.map(lambda p: check_project(p, old["projects"].get(p["name"], {}), now), cfg["projects"])
        sites, projects = list(sites), list(projects)
    events = old["events"] + [e for _, new in sites + projects for e in new]
    return {"updated": now.strftime(ISO), "websites": [s for s, _ in sites], "projects": [p for p, _ in projects],
            "events": sorted(events, key=lambda e: e["time"], reverse=True)[:EVENTS]}


def main(config, status):
    with open(config) as f:
        cfg = json.load(f)
    result = check_all(cfg, load(status), datetime.now(timezone.utc))
    with open(status + ".new", "w") as f:
        json.dump(result, f, indent=1)
    os.replace(status + ".new", status)
    for x in result["websites"] + result["projects"]:
        print(x["state"], x["name"], x["reason"] or x.get("ms") or x.get("when") or "")


if __name__ == "__main__":
    main(*sys.argv[1:3])
