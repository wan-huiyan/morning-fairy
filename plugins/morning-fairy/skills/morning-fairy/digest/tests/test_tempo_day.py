"""Tests for tempo_day.py: reading and adding your own Tempo worklogs through Tempo's API.

Run from the repo root:  python3 -I -B -m unittest discover -s plugins/morning-fairy/skills/morning-fairy/digest/tests -v
Nothing reaches the network: tempo_day.call is replaced by a fake Jira and Tempo, and ~/.zshrc by a temp file.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # -I leaves the script's folder off the path

import tempo_day as td  # noqa: E402

ITEMS = {"ACME-1": 101, "ADM-8": 208, "ACME-11": 111, "ACME-12": 112, "ACME-27": 127, "ACME-5": 105}
# Some clients open one billable work item per month; keys need not follow the calendar (January 2027 is ACME-27).
TITLES = {"ACME-11": "December 2026 Support - 123 - Time & Materials",
          "ACME-12": "November 2026 Support - 123 - Time & Materials",
          "ACME-27": "January 2027 Support - 456 - Time & Materials",
          "ACME-5": "January 2027 Support-6 - 456 - Time & Materials"}  # a lookalike: "Support-6" is another name
SECRETS = {"TEMPO_API_TOKEN": "t-tok", "JIRA_EMAIL": "me@example.com", "JIRA_API_TOKEN": "j-tok"}


class Fake:
    """Jira and Tempo as two dictionaries; records every call."""
    def __init__(self, worklogs=()):
        self.calls, self.posted, self.worklogs = [], [], list(worklogs)

    scoped = False  # a scoped Jira token: refused on the site's own address, accepted through api.atlassian.com

    def __call__(self, url, headers, body=None, soft=False):
        self.calls.append((url, headers.get("Authorization", ""), body))
        if self.scoped and url.startswith("https://acme.atlassian.net/rest/"):
            if soft:
                raise td.Refused(401)
            raise SystemExit(2)
        if url.endswith("/_edge/tenant_info"):
            return {"cloudId": "cloud-1"}
        if url.endswith("/rest/api/3/myself"):
            return {"accountId": "acc-1"}
        if "/rest/api/3/issue/" in url:
            k = url.split("/issue/")[1].split("?")[0]
            key = next((x for x, i in ITEMS.items() if k in (x, str(i))), None)
            if key is None:
                raise SystemExit(2)
            return {"id": str(ITEMS[key]), "key": key, "fields": {"summary": TITLES.get(key, "Admin")}}
        if "/rest/api/3/search/jql?" in url:
            return {"issues": [{"key": k, "fields": {"summary": v}} for k, v in TITLES.items()]}
        if "/4/worklogs/user/acc-1" in url:
            return {"metadata": {}, "results": self.worklogs}
        if url.endswith("/4/worklogs") and body is not None:
            self.posted.append(body)
            return dict(body, tempoWorklogId=9, billableSeconds=body["timeSpentSeconds"] if body["issueId"] == 101 else 0)
        raise AssertionError(url)


class TempoDay(unittest.TestCase):
    def setUp(self):
        self.fake, saved = Fake(), (td.call, td.ZSHRC, dict(os.environ))
        tmp = Path(tempfile.mkdtemp())
        td.call, td.ZSHRC = self.fake, tmp / ".zshrc"
        td.ZSHRC.write_text("".join(f'export {k}="{v}"\n' for k, v in SECRETS.items()))
        for k in SECRETS:
            os.environ.pop(k, None)

        def restore():
            td.call, td.ZSHRC = saved[0], saved[1]
            os.environ.clear()
            os.environ.update(saved[2])
        self.addCleanup(restore)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with redirect_stdout(out), redirect_stderr(err):
            try:
                td.main(["--site", "acme.atlassian.net", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_list_shows_only_my_day_with_keys_in_time_order(self):
        self.fake.worklogs = [
            {"tempoWorklogId": 2, "issue": {"id": 208}, "startTime": "13:30:00", "timeSpentSeconds": 1800, "billableSeconds": 0, "description": "Planning"},
            {"tempoWorklogId": 1, "issue": {"id": 101}, "startTime": "09:00:00", "timeSpentSeconds": 3600, "billableSeconds": 3600, "description": "Deck"}]
        code, out, _ = self.run_main("list", "2026-12-01")
        self.assertEqual(code, 0)
        self.assertIn("2 worklog(s) of yours in Tempo, 1h30 in all", out)
        self.assertLess(out.index("09:00"), out.index("13:30"))
        self.assertIn("ACME-1", out)
        self.assertIn("ADM-8", out)
        url = next(u for u, _, _ in self.fake.calls if "/worklogs/user/" in u)
        self.assertTrue(url.startswith("https://api.tempo.io/4/worklogs/user/acc-1?"), "your own worklogs, by account id")
        self.assertIn("from=2026-12-01&to=2026-12-01", url)

    def test_add_posts_one_worklog_at_the_clock_time_given(self):
        code, out, _ = self.run_main("add", "2026-12-03", "14:30", "60", "ADM-8", "Weekly  sync\n(1h)")
        self.assertEqual(code, 0)
        self.assertEqual(self.fake.posted, [{"authorAccountId": "acc-1", "issueId": 208, "startDate": "2026-12-03",
                                             "startTime": "14:30:00", "timeSpentSeconds": 3600, "description": "Weekly sync (1h)"}])
        self.assertIn("LOGGED: #9 2026-12-03 14:30 60m ADM-8 billable 0m", out)
        tempo_auth = next(a for u, a, b in self.fake.calls if b is not None)
        self.assertEqual(tempo_auth, "Bearer t-tok", "the token comes from the ~/.zshrc line when the environment has none")

    def test_a_scoped_jira_token_goes_through_api_atlassian_com(self):
        self.fake.scoped = True
        code, out, _ = self.run_main("add", "2026-12-03", "09:00", "30", "ACME-1", "Deck")
        self.assertEqual(code, 0)
        self.assertIn("billable 30m", out)
        jira = [u for u, _, _ in self.fake.calls if "/rest/api/3/" in u]
        self.assertTrue(all(u.startswith("https://api.atlassian.com/ex/jira/cloud-1/") for u in jira[1:]), jira)

    def test_a_month_item_moves_to_the_worklogs_own_month(self):
        code, out, _ = self.run_main("add", "2027-01-05", "09:00", "30", "ACME-11", "Deck")
        self.assertEqual(code, 0)
        self.assertEqual([b["issueId"] for b in self.fake.posted], [127])
        self.assertIn("MOVED: ACME-11 is another month's item; 2027-01-05 goes on ACME-27", out)
        self.assertIn("LOGGED: #9 2027-01-05 09:00 30m ACME-27", out)

    def test_a_month_item_in_its_own_month_stays(self):
        code, out, _ = self.run_main("add", "2026-12-04", "09:00", "30", "ACME-11", "Deck")
        self.assertEqual(code, 0)
        self.assertEqual([b["issueId"] for b in self.fake.posted], [111])
        self.assertNotIn("MOVED", out)

    def test_an_item_not_titled_after_a_month_never_moves(self):
        code, out, _ = self.run_main("add", "2027-01-05", "09:00", "30", "ADM-8", "Planning")
        self.assertEqual(code, 0)
        self.assertEqual([b["issueId"] for b in self.fake.posted], [208])
        self.assertFalse(any("/search/" in u for u, _, _ in self.fake.calls))

    def test_a_rerun_of_a_moved_row_skips_the_copy_already_in_tempo(self):
        self.fake.worklogs = [{"tempoWorklogId": 5, "issue": {"id": 111}, "startTime": "09:00:00", "timeSpentSeconds": 1800}]
        code, out, _ = self.run_main("add", "2026-12-30", "09:00", "30", "ACME-27", "Deck")
        self.assertEqual(code, 0)
        self.assertEqual(self.fake.posted, [])
        self.assertIn("SKIPPED: #5 2026-12-30 09:00 30m ACME-11 is already in Tempo", out)

    def test_sync_without_a_clients_file_stops_cleanly(self):
        code, _, err = self.run_main("sync", "2027-01-02", "--clients", str(Path(tempfile.mkdtemp()) / "none.json"))
        self.assertEqual(code, 2)
        self.assertIn("STOP: cannot read", err)

    def test_no_item_for_the_month_stops_and_posts_nothing(self):
        code, _, err = self.run_main("add", "2028-03-01", "09:00", "30", "ACME-11", "Deck")
        self.assertEqual(code, 2)
        self.assertIn("March 2028", err)
        self.assertEqual(self.fake.posted, [])

    def test_sync_points_clients_json_at_this_month_and_keeps_a_backup(self):
        folder = Path(tempfile.mkdtemp())
        path = folder / "clients.json"
        path.write_text(json.dumps({"work_items": [{"key": "ACME-11", "billable": True}, {"key": "ADM-8", "billable": False}]}))
        code, out, _ = self.run_main("sync", "2027-01-02", "--clients", str(path))
        self.assertEqual(code, 0)
        self.assertIn("SWITCHED ACME-11 -> ACME-27", out)
        self.assertEqual([w["key"] for w in json.loads(path.read_text())["work_items"]], ["ACME-27", "ADM-8"])
        self.assertIn("ACME-11", (folder / "clients.json.bak-2027-01-02-before-month-sync").read_text())
        before = path.read_text()
        code, out, _ = self.run_main("sync", "2027-01-20", "--clients", str(path))
        self.assertIn("OK ACME-27", out)
        self.assertEqual(path.read_text(), before)

    def test_bad_input_posts_nothing(self):
        for argv in (("add", "2026-12-03", "9:30", "60", "ADM-8", "x"), ("add", "2026-12-03", "09:30", "0", "ADM-8", "x"),
                     ("add", "2026-12-03", "09:30", "800", "ADM-8", "x"), ("add", "2026-12-03", "09:30", "30", "ADM-8", "  "),
                     ("add", "3 Dec", "09:30", "30", "ADM-8", "x"), ("list", "yesterday")):
            code, _, err = self.run_main(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("STOP", err)
        self.assertEqual(self.fake.posted, [])

    def test_a_missing_token_stops_with_where_to_make_one(self):
        td.ZSHRC.write_text('export JIRA_EMAIL="me@example.com"\nexport JIRA_API_TOKEN="j"\n')
        code, _, err = self.run_main("list", "2026-12-01")
        self.assertEqual(code, 2)
        self.assertIn("TEMPO_API_TOKEN is not set", err)
        self.assertIn("API Integration", err)

    def test_the_site_must_be_a_plain_host(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit):
            td.main(["--site", "evil.com/x?", "list", "2026-12-01"])
        self.assertEqual(self.fake.calls, [])


if __name__ == "__main__":
    unittest.main()
