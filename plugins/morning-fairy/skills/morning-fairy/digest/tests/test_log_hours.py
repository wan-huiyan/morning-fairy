"""Tests for Approve and log: build_digest.render_approve / log_rows and serve.py's /log-hours route.

Run from the repo root:  python3 -I -B -m unittest discover -s plugins/morning-fairy/skills/morning-fairy/digest/tests -v
Nothing is launched: launch_log is replaced, so no Terminal window opens and no Claude session starts. The brief's saved
content and the "fill_tempo" config are files of the test's own in a temp folder.
"""
import http.client
import json
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path

DIGEST = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DIGEST))  # -I leaves the script's folder off the path

from test_hours import FILL, Config  # noqa: E402  (also points the helper at a temp folder)
import build_digest as bd  # noqa: E402
import serve  # noqa: E402

bd.WORK_ITEMS_FILE = Path(__file__).resolve().parent / "no-such-clients.json"  # your own list stays out; WorkItems sets one

TODAY = date.today()
DAY = (TODAY - timedelta(days=1)).isoformat()


def hours(logged=0):
    return {"days": [
        {"date": DAY, "label": "Yesterday", "logged": logged, "unattributed": 30, "entries": [
            {"project": "Acme", "what": "Client work", "desc": "Model checks for the deck", "key": "ACME-1", "minutes": 135, "billable": True},
            {"project": "Admin", "what": "Meetings", "key": "ADM-8", "minutes": 90, "billable": False},
            {"project": "Admin", "what": "Nothing", "key": "ADM-9", "minutes": 0, "billable": False}]},
        {"date": (TODAY - timedelta(days=2)).isoformat(), "label": "Before", "logged": 300, "entries": [
            {"project": "Acme", "key": "ACME-1", "minutes": 240, "billable": True}]}]}


def content(logged=0):
    return {"date": TODAY.isoformat(), "chapters": [{"id": "hours", "title": "Hours", "hours": hours(logged)}]}


class Rows(unittest.TestCase):
    def test_work_item_and_billable_come_from_the_brief(self):
        got = bd.log_rows(content(), DAY, [{"i": 0, "minutes": 120, "desc": "  Edited\x07 text  "}, {"i": 1, "minutes": 90}])
        self.assertEqual([(e["key"], m, d) for e, m, d in got], [("ACME-1", 120, "Edited text"), ("ADM-8", 90, "Meetings")])

    def test_anything_the_brief_does_not_propose_is_refused(self):
        c = content()
        for day, rows in [("2020-01-01", [{"i": 0, "minutes": 60}]),             # not a day of this brief
                          ((TODAY - timedelta(days=2)).isoformat(), [{"i": 0, "minutes": 60}]),  # already all in Tempo
                          (DAY, [{"i": 5, "minutes": 60}]), (DAY, [{"i": True, "minutes": 60}]),
                          (DAY, [{"i": 2, "minutes": 60}]),                       # a zero-minute row is not offered
                          (DAY, [{"i": 0, "minutes": 60}, {"i": 0, "minutes": 60}])]:
            with self.assertRaises(KeyError, msg=(day, rows)):
                bd.log_rows(c, day, rows)
        for rows in ([{"i": 0, "minutes": 3}], [{"i": 0, "minutes": 7}], [{"i": 0, "minutes": 605}], [{"i": 0, "minutes": "60"}],
                     [{"i": 0, "minutes": 60, "desc": "x" * 161}], []):
            with self.assertRaises(ValueError, msg=rows):
                bd.log_rows(c, DAY, rows)


class Card(unittest.TestCase):
    def test_only_days_with_a_gap_and_rows_get_a_card(self):
        html = bd.render_approve(bd._clean_hours(hours()))
        self.assertEqual(html.count('class="happ-day"'), 1)
        self.assertIn(f'data-day="{DAY}"', html)
        self.assertEqual(html.count('class="happ-on"'), 2, "the zero-minute row is left out")
        self.assertIn('data-i="1"', html)
        self.assertIn('value="Model checks for the deck"', html)
        self.assertEqual(bd.render_approve(bd._clean_hours(hours(logged=225))), "")


class Timeline(unittest.TestCase):
    def spans(self):
        h = hours()
        h["days"][0]["spans"] = [
            {"row": 0, "kind": "session", "start": "09:00", "end": "10:30", "title": "Deck checks", "typed": 4, "counted": True},
            {"row": 0, "kind": "session", "start": "12:00", "end": "12:20", "title": "", "typed": 0, "counted": False},
            {"row": 1, "kind": "meeting", "start": "10:00", "end": "11:00", "title": "Weekly <sync>"},
            {"row": 0, "kind": "quiet", "start": "11:00", "end": "11:40", "title": "Deck checks", "words": 447, "counted": False},
            {"row": 2, "kind": "session", "start": "13:00", "end": "14:00"},   # a zero-minute row: not drawn
            {"row": 7, "start": "13:00", "end": "14:00"}, {"row": 0, "start": "15:00", "end": "14:00"},  # bad row, backwards
            {"row": 0, "start": "25:00", "end": "26:00"}, "junk"]
        return h

    def test_slack_email_and_browser_blocks_start_counted_unless_the_measure_says_otherwise(self):
        h = self.spans()
        h["days"][0]["spans"] += [
            {"row": 0, "kind": "slack", "start": "15:00", "end": "15:10", "title": "#team", "items": 2, "counted": True},
            {"row": 0, "kind": "browser", "start": "16:00", "end": "16:05", "title": "example.com", "items": 1, "counted": False}]
        html = bd.render_approve(bd._clean_hours(h), {"Acme": 2, "Admin": 3})
        self.assertIn('tquiet" data-a="900" data-b="910" aria-pressed="true"', html)
        self.assertIn('tquiet" data-a="960" data-b="965" aria-pressed="false"', html)

    def test_each_row_gets_a_lane_of_blocks_in_its_project_colour(self):
        h = bd._clean_hours(self.spans())
        html = bd.render_approve(h, {"Acme": 2, "Admin": 3})
        self.assertIn('class="happ-day tl-day"', html)
        self.assertEqual(html.count('class="happ-row tlane"'), 2)
        self.assertEqual(html.count('<button type="button" class="tblk'), 4, "bad, backwards and zero-row spans are dropped")
        self.assertIn('class="tblk hs2 tquiet" data-a="660" data-b="700" aria-pressed="false"', html, "a quiet stretch starts left out")
        self.assertIn("11:00–11:40, 40m: no messages, then you replied with 447 words.", html)
        self.assertIn("overlap, counted in both", html)
        self.assertIn('class="tblk hs2" data-a="540" data-b="630" aria-pressed="true"', html)
        self.assertIn('class="tblk hs2" data-a="720" data-b="740" aria-pressed="false"', html, "an agent-alone stretch starts left out")
        self.assertIn('class="tblk hs3 nb tmeet" data-a="600" data-b="660" data-meet aria-pressed="true"', html)
        self.assertIn("You typed 4 messages here.", html)
        self.assertIn("Nobody typed here: the agent ran alone.", html)
        self.assertIn("&#x201c;Weekly &lt;sync&gt;&#x201d;", html.replace("“", "&#x201c;").replace("”", "&#x201d;"))
        self.assertNotIn("<sync>", html)
        for t in ("bill", "non", "all"):
            self.assertIn(f'data-t="{t}"', html)

    def test_a_day_without_spans_keeps_the_plain_row_list(self):
        html = bd.render_approve(bd._clean_hours(hours()))
        self.assertNotIn("tl-day", html)
        self.assertNotIn("tblk", html)
        self.assertIn('class="happ-min"', html)

    def test_a_long_session_name_is_cut_with_an_ellipsis(self):
        on, off = bd._span_tip({"project": "Acme"}, 60, 90, "typed", {"title": "x" * 80, "typed": 1})
        self.assertIn("“" + "x" * 60 + "…”, 01:00–01:30, 30m.", on)
        self.assertTrue(on.endswith("Counted: click to leave it out.") and off.endswith("Left out: click to count it."))


class Meetings(unittest.TestCase):
    """A calendar meeting is its own row with its calendar start, and the session is told to log it at that time."""
    def test_the_start_reaches_the_page_and_the_prompt(self):
        c = content()
        c["chapters"][0]["hours"]["days"][0]["entries"] += [
            {"project": "Admin", "what": "Weekly sync", "key": "ADM-8", "minutes": 30, "billable": False, "start": "13:30"},
            {"project": "Admin", "what": "Odd", "key": "ADM-8", "minutes": 15, "billable": False, "start": "13:30; and also"}]
        html = bd.render_approve(bd._clean_hours(c["chapters"][0]["hours"]))
        self.assertIn("non-billable · from 13:30</small>", html)
        self.assertEqual(html.count("· from "), 1, "a malformed start is not shown")
        saved, tmp = serve.DIGEST, Path(tempfile.mkdtemp())
        try:
            (tmp / "runs").mkdir()
            (tmp / "runs" / f"content-{TODAY.isoformat()}.json").write_text(json.dumps(c))
            serve.DIGEST = tmp
            p = serve.log_prompt(TODAY, date.fromisoformat(DAY), [{"i": 3, "minutes": 30}, {"i": 4, "minutes": 15}, {"i": 1, "minutes": 90}],
                                 dict(FILL))
        finally:
            serve.DIGEST = saved
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertIn("work item ADM-8, 0h30, starting at 13:30 (a calendar meeting: log it at that time), non-billable", p)
        self.assertEqual(p.count("starting at"), 1, "a malformed start never reaches the prompt")
        self.assertIn("Never merge meetings into one worklog", p)


class Route(Config, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        (cls.tmp / "runs").mkdir()
        (cls.tmp / "runs" / f"content-{TODAY.isoformat()}.json").write_text(json.dumps(content()))
        cls.saved = (serve.DIGEST, serve.launch_log)
        cls.launched = []
        serve.DIGEST = cls.tmp
        serve.launch_log = lambda prompt, folder, chrome=True: cls.launched.append((prompt, folder, chrome))
        cls.srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        serve.DIGEST, serve.launch_log = cls.saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.launched.clear()
        serve._fill_last[0] = None
        self.use_config(FILL)

    def post(self, body, origin="http://127.0.0.1:8765"):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=30)
        data = json.dumps(body).encode()
        h = {"Host": "127.0.0.1:8765", "Content-Type": "application/json", "Content-Length": str(len(data)), "Origin": origin}
        c.request("POST", "/log-hours", body=data, headers=h)
        r = c.getresponse()
        out = r.status
        r.read()
        c.close()
        return out

    def body(self, rows):
        return {"brief": TODAY.isoformat(), "day": DAY, "rows": rows}

    def test_logs_exactly_the_approved_rows_once(self):
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 120, "desc": 'Deck "v2" checks'}])), 200)
        self.assertEqual(len(self.launched), 1)
        p, folder, chrome = self.launched[0]
        self.assertTrue(chrome, "without tempo_api the session reads Tempo in the browser")
        self.assertIn("work item ACME-1, 2h00, billable, description \"Deck 'v2' checks\"", p)
        self.assertNotIn("ADM-8", p)
        self.assertIn(f"({DAY})", p)
        self.assertIn(FILL["tempo_url"], p)
        self.assertNotIn("{", p, "every placeholder is filled")
        self.assertNotIn("\n", p)
        self.assertEqual(folder, serve.fill_folder(FILL))
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 120}])), 429, "a double tap starts one session")
        self.assertEqual(len(self.launched), 1)

    def test_refuses_forged_rows_other_sites_and_missing_briefs(self):
        self.assertEqual(self.post(self.body([{"i": 9, "minutes": 60}])), 400)
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 60, "key": "EVIL-1"}])), 400)
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 60}]), origin="https://example.com"), 403)
        self.assertEqual(self.post({"brief": (TODAY - timedelta(days=3)).isoformat(), "day": DAY, "rows": [{"i": 0, "minutes": 60}]}), 400)
        self.assertEqual(self.post({"brief": DAY, "day": DAY, "rows": [{"i": 0, "minutes": 60}]}), 404)
        self.assertEqual(self.launched, [])

    def test_with_tempo_api_it_logs_through_the_script_and_no_browser(self):
        self.use_config(dict(FILL, tempo_api={"jira_site": "Acme.atlassian.net", "python": "/usr/bin/python3"}))
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 120, "desc": "Deck checks"}])), 200)
        p, folder, chrome = self.launched[0]
        self.assertFalse(chrome)
        self.assertIn(f"/usr/bin/python3 -I {serve.TEMPO_DAY} --site acme.atlassian.net --tempo-host api.tempo.io list {DAY}", p)
        self.assertIn("work item ACME-1, 2h00, billable, description 'Deck checks'", p)
        self.assertNotIn(FILL["tempo_url"], p, "the browser page is not part of this route")

    def test_with_tempo_api_a_description_can_never_reach_the_shell(self):
        self.use_config(dict(FILL, tempo_api={"jira_site": "acme.atlassian.net"}))
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 60, "desc": "Fix $TEMPO_API_TOKEN `x` $(y) it's \\ \"z\""}])), 200)
        p = self.launched[0][0]
        d = p.split("description ", 1)[1]
        self.assertTrue(d.startswith("'Fix TEMPO_API_TOKEN x (y) it\u2019s \u2019z\u2019'"), d[:60])
        for bad in "$`\\":
            self.assertNotIn(bad, d.split("'.")[0])
        self.assertNotIn("{", p, "every placeholder is filled")
        self.assertNotIn("\n", p)

    def test_a_malformed_tempo_api_block_keeps_the_browser_route(self):
        for bad in ({}, {"jira_site": "not a host; rm -rf ~"}, {"jira_site": "acme.atlassian.net", "python": "py $(x)"},
                    {"jira_site": "acme.atlassian.net", "host": 7}, "yes"):
            self.assertIsNone(serve.tempo_api(dict(FILL, tempo_api=bad)), bad)
        self.assertEqual(serve.tempo_api(dict(FILL, tempo_api={"jira_site": "acme.atlassian.net", "host": "api.eu.tempo.io"})),
                         {"site": "acme.atlassian.net", "host": "api.eu.tempo.io", "python": "python3"})

    def test_off_without_a_fill_tempo_block(self):
        self.use_config(None)
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 120}])), 404)
        self.assertEqual(self.post(self.body([{"i": 0, "minutes": 120}]), origin="https://example.com"), 403)
        self.assertEqual(self.launched, [])

    def test_the_approve_card_shows_whether_or_not_fill_is_set_up(self):
        self.use_config(None)
        out = bd.render_hours(content()["chapters"][0]["hours"], [])
        self.assertIn("data-approve", out)
        self.assertNotIn("data-fill-go", out)


class Model(unittest.TestCase):
    """The command Terminal is told to run: logging on Sonnet, Fill Tempo on your default model. osascript is replaced."""
    def command(self, launch):
        saved, ran = (serve.DIGEST, serve.subprocess.run, serve.CLAUDE_APP), []
        tmp = Path(tempfile.mkdtemp())
        serve.DIGEST, serve.subprocess.run = tmp, lambda args, **kw: ran.append(args[-1])
        serve.CLAUDE_APP = tmp / "no-such.app"  # the Terminal route; the app route ignores model and chrome
        try:
            launch("a prompt", str(tmp))
        finally:
            serve.DIGEST, serve.subprocess.run, serve.CLAUDE_APP = saved
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(len(ran), 1)
        return ran[0]

    def test_logging_runs_on_sonnet_and_filling_on_the_default(self):
        log, fill = self.command(serve.launch_log), self.command(serve.launch_fill)
        self.assertIn('claude --chrome --model sonnet \\"$p\\"', log)
        self.assertIn('claude --model sonnet \\"$p\\"', self.command(lambda p, f: serve.launch_log(p, f, chrome=False)))
        self.assertIn('claude --chrome \\"$p\\"', fill)
        self.assertNotIn("--model", fill)


class WorkItems(unittest.TestCase):
    """The work-item dropdown: the page sends a key; project and billable come from clients.json "work_items"."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        f = self.tmp / "clients.json"
        f.write_text(json.dumps({"work_items": [
            {"key": "ACME-1", "project": "Acme", "billable": True, "label": "Acme"},
            {"key": "ADM-3", "project": "Admin", "billable": False, "label": "Learning"}]}))
        self.old, bd.WORK_ITEMS_FILE = bd.WORK_ITEMS_FILE, f

    def tearDown(self):
        bd.WORK_ITEMS_FILE = self.old
        shutil.rmtree(self.tmp)

    def test_a_listed_key_moves_the_row_and_takes_project_and_billable_from_the_list(self):
        (e, m, _), = bd.log_rows(content(), DAY, [{"i": 0, "minutes": 60, "key": "ADM-3"}])
        self.assertEqual((e["key"], e["project"], e["billable"], m), ("ADM-3", "Admin", False, 60))

    def test_a_key_not_on_the_list_is_refused(self):
        for k in ("EVIL-1", "", 7, None):
            with self.assertRaises(KeyError):
                bd.log_rows(content(), DAY, [{"i": 0, "minutes": 60, "key": k}])

    def test_the_card_draws_a_dropdown_with_the_rows_own_item_selected(self):
        html = bd.render_approve(bd._clean_hours(hours()))
        self.assertIn('value="ACME-1" data-bill="1" data-project="Acme" selected', html)
        self.assertIn('<option value="" selected data-bill="0" data-project="Admin">ADM-8</option>', html)

    def test_serve_accepts_a_key(self):
        self.assertIsNotNone(serve.log_request({"brief": TODAY.isoformat(), "day": DAY, "rows": [{"i": 0, "minutes": 60, "key": "ADM-3"}]}, TODAY))

    def test_without_a_list_the_row_shows_its_key_as_before(self):
        bd.WORK_ITEMS_FILE = self.tmp / "missing.json"
        self.assertIn("ACME-1 · billable", bd.render_approve(bd._clean_hours(hours())))


class ActivityBlocks(unittest.TestCase):
    def test_a_slack_block_is_drawn_left_out_with_its_own_tip(self):
        h = hours()
        h["days"][0]["spans"] = [{"row": 0, "kind": "slack", "start": "11:00", "end": "11:20", "title": "#acme", "items": 3, "counted": False}]
        html = bd.render_approve(bd._clean_hours(h))
        self.assertIn("Slack: #acme, 11:00–11:20, 20m. 3 messages you sent matched to Acme", html)
        self.assertIn('tquiet" data-a="660"', html)


if __name__ == "__main__":
    unittest.main()
