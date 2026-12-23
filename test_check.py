import json, os, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import check
from api import status

NOW = datetime(2026, 12, 23, 6, 0, tzinfo=timezone.utc)
SITE = {"name": "Site", "url": "https://example.com"}
PROJECT = {"name": "Project", "repo": "me/thing", "workflow": "ci.yml", "what": "Tests"}


def run(n, when, state="passed"):
    return {"id": f"{n}.1", "state": state, "when": when, "run": f"https://github.com/r/{n}", "reason": ""}


class Websites(unittest.TestCase):
    def visit(self, answer, old, now=NOW):
        with mock.patch.object(check, "fetch", return_value=answer) as f, \
             mock.patch.object(check, "cert_expires", return_value=None), mock.patch.object(check.time, "sleep"):
            out = check.check_website(SITE, old, now)
            self.tries = f.call_count
            return out

    def test_only_changes_are_logged(self):
        up, first = self.visit((True, 90, ""), {})
        up2, same = self.visit((True, 95, ""), up, NOW + timedelta(minutes=15))
        down, failed = self.visit((False, None, "HTTP 500"), up2, NOW + timedelta(minutes=30))
        self.assertEqual(self.tries, 2)
        _, back = self.visit((True, 99, ""), down, NOW + timedelta(minutes=45))
        self.assertEqual([len(first), len(same), len(failed), len(back)], [1, 0, 1, 1])
        self.assertEqual(failed[0]["note"], "HTTP 500")
        self.assertEqual(back[0]["after"], "2026-12-23T06:30:00Z")
        self.assertEqual(down["days"], {"2026-12-23": {"checks": 3, "ok": 2}})
        self.assertEqual(list(down["times"].values()), [90, 95, None])

    def test_history_is_limited(self):
        old, _ = self.visit((True, 1, ""), {})
        old["days"] = {"2020-01-01": {"checks": 1, "ok": 1}}
        old["times"] = {f"2026-12-01T00:00:{i:04}Z": 1 for i in range(600)}
        new, _ = self.visit((True, 1, ""), old)
        self.assertEqual(list(new["days"]), ["2026-12-23"])
        self.assertEqual(len(new["times"]), check.TIMES)

    def test_redirect_to_another_host_is_a_failure(self):
        r = mock.MagicMock(url="https://login.example.net/x")
        r.__enter__.return_value = r
        with mock.patch.object(check.urllib.request, "urlopen", return_value=r):
            self.assertEqual(check.fetch(SITE["url"]), (False, None, "Redirected to login.example.net"))


class Projects(unittest.TestCase):
    def look(self, runs, old):
        with mock.patch.object(check, "get_runs", **({"side_effect": runs} if isinstance(runs, Exception) else {"return_value": runs})):
            return check.check_project(PROJECT, old, NOW)

    def test_new_runs_are_logged_once(self):
        a, b, c = run(1, "2026-06-01T00:00:00Z", "failed"), run(2, "2026-06-14T00:00:00Z"), run(3, "2026-12-23T05:00:00Z", "failed")
        p, events = self.look([b, a], {})
        self.assertEqual([e["time"] for e in events], ["2026-06-14T00:00:00Z"])
        self.assertEqual(self.look([b, a], p)[1], [])
        p, events = self.look([c, b, a], p)
        self.assertEqual((p["state"], len(events)), ("failed", 1))

    def test_github_outage_is_unknown_not_a_change(self):
        p, _ = self.look([run(1, "2026-12-20T00:00:00Z")], {})
        lost, events = self.look(OSError(), p)
        self.assertEqual((lost["state"], lost["when"], events), ("unknown", p["when"], []))
        self.assertEqual(self.look([run(1, "2026-12-20T00:00:00Z")], lost)[1], [])

    def test_date_is_the_start_of_the_run(self):
        body = {"workflow_runs": [{"id": 7, "run_attempt": 1, "conclusion": "success", "html_url": "u",
                                   "run_started_at": "2026-06-14T19:05:49Z", "updated_at": "2026-12-06T08:40:12Z"}]}
        with mock.patch.object(check.urllib.request, "urlopen"), mock.patch.object(check.json, "load", return_value=body):
            self.assertEqual(check.get_runs(PROJECT)[0]["when"], "2026-06-14T19:05:49Z")


class PreviousResults(unittest.TestCase):
    def test_broken_files_do_not_stop_a_check(self):
        for text in ("", "{", "[]", "null", '{"websites": 3}', '{"websites": [], "projects": [1]}', '{"websites": [], "projects": [], "events": [{}]}'):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "status.json")
                with open(path, "w") as f:
                    f.write(text)
                self.assertEqual(check.load(path), {"sites": {}, "projects": {}, "events": []}, text)


class OnVisit(unittest.TestCase):
    def test_saved_result_is_kept_and_dated_when_github_refuses(self):
        old = {"name": "Portfolio", "state": "passed", "when": "2026-12-20T00:00:00Z"}
        saved = {"updated": "2026-12-22T00:00:00Z", "websites": [], "projects": [old], "events": []}
        now = {"projects": [{"name": "Portfolio", "state": "unknown"}, {"name": "New", "state": "unknown"}]}
        with mock.patch.object(status.urllib.request, "urlopen"), mock.patch.object(status.json, "load", return_value=saved), \
             mock.patch.object(check, "check_all", return_value=now):
            kept, new = status.current()["projects"]
        self.assertEqual(kept, {**old, "read": saved["updated"]})
        self.assertEqual(new["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
