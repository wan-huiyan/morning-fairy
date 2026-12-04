"""build_wizard.py: the setup wizard page (1.31.0). Run: python3 -I -B -m unittest discover -s <skill>/digest/tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_wizard as bw  # noqa: E402

DOCTOR = {"ready": True, "checks": [
    {"group": "core", "name": "Data folder", "status": "ok", "detail": "/Users/a/.morning-fairy", "fix": ""},
    {"group": "optional", "name": "clients.json", "status": "off", "detail": "not found", "fix": "copy clients.example.json"},
    {"group": "optional", "name": "Tempo buttons", "status": "off", "detail": "no fill_tempo block", "fix": ""},
    {"group": "recommended", "name": "GitHub CLI (gh)", "status": "ok", "detail": "installed and signed in", "fix": ""}]}
CONN = {"calendar": "Google Calendar", "gmail": "Gmail", "slack": "Slack", "atlassian": "Atlassian MCP"}


class Steps(unittest.TestCase):
    def test_essentials_in_order(self):
        s = bw.wizard_steps(DOCTOR, CONN)
        self.assertEqual([x["id"] for x in s["essentials"]], ["folder", "calendar", "gmail", "slack", "projects"])

    def test_mac_steps_take_the_doctor_result(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, CONN)["essentials"]}
        self.assertEqual((s["folder"]["kind"], s["folder"]["status"]), ("mac", "ok"))
        self.assertEqual(s["projects"]["status"], "off")

    def test_connector_steps_name_the_users_own_connector_and_one_read_tool(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, CONN)["essentials"]}
        self.assertEqual((s["gmail"]["server"], s["gmail"]["tool"], s["gmail"]["input"]), ("Gmail", "list_labels", {}))
        self.assertEqual(s["calendar"]["tool"], "list_calendars")
        self.assertEqual(s["slack"]["tool"], "slack_read_user_profile")
        self.assertTrue(s["slack"]["skippable"])
        self.assertFalse(s["gmail"]["skippable"])

    def test_another_blocking_mac_check_holds_step_one(self):
        bad = dict(DOCTOR, checks=DOCTOR["checks"] + [{"group": "core", "name": "Desktop", "status": "missing",
                                                       "detail": "/Users/a/Desktop is not writable", "fix": "chmod u+w"}])
        first = bw.wizard_steps(bad, CONN)["essentials"][0]
        self.assertEqual((first["id"], first["status"], first["fix"]), ("folder", "missing", "chmod u+w"))
        self.assertIn("Desktop", first["detail"])
        self.assertEqual(bw.wizard_steps(DOCTOR, CONN)["essentials"][0]["status"], "ok")

    def test_a_connector_the_user_lacks_is_still_a_step_with_no_server(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, dict(CONN, slack=None))["essentials"]}
        self.assertIsNone(s["slack"]["server"])

    def test_your_home_folder_shows_as_a_tilde(self):
        home = str(Path.home())
        doctor = {"checks": [{"group": "core", "name": "Data folder", "status": "ok", "detail": home + "/.morning-fairy",
                              "fix": "mkdir " + home + "/.morning-fairy"}]}
        s = bw.wizard_steps(doctor, CONN)["essentials"][0]
        self.assertEqual((s["detail"], s["fix"]), ("~/.morning-fairy", "mkdir ~/.morning-fairy"))

    def test_a_missing_doctor_check_reads_as_missing_not_ok(self):
        s = {x["id"]: x for x in bw.wizard_steps({"checks": []}, CONN)["essentials"]}
        self.assertEqual(s["folder"]["status"], "missing")

    def test_optional_cards_with_tempo_in_full(self):
        cards = {c["id"]: c for c in bw.wizard_steps(DOCTOR, CONN)["optional"]}
        self.assertEqual(list(cards), ["tempo", "chrome", "github", "scout", "spend", "start"])
        self.assertEqual([x["id"] for x in cards["tempo"]["steps"]], ["tempo-tokens", "tempo-atlassian", "tempo-route"])
        self.assertEqual(cards["tempo"]["steps"][1]["tool"], "getAccessibleAtlassianResources")
        self.assertEqual(cards["github"]["status"], "ok")


class Page(unittest.TestCase):
    def page(self, doctor=DOCTOR, conn=CONN):
        return bw.render(doctor, conn)

    def data(self, page):
        return page.split('id="wizard-data">', 1)[1].split("</script>", 1)[0]

    def test_every_essential_step_and_kind_is_on_the_page(self):
        p = self.page()
        for sid in ("folder", "calendar", "gmail", "slack", "projects"):
            self.assertIn(f'"id": "{sid}"', p)
        for kind in ("ticket", "nib", "pip"):
            self.assertIn(f'id="w-{kind}-calm"', p)
            self.assertIn(f'id="w-{kind}-happy"', p)

    def test_the_users_connector_names_go_in(self):
        self.assertIn('"server": "Atlassian MCP"', self.page())

    def test_doctor_text_cannot_break_out_of_the_data_block(self):
        evil = {"checks": [{"group": "core", "name": "Data folder", "status": "ok",
                            "detail": "</script><script>alert(1)</script>", "fix": "<b>"}]}
        data = self.data(self.page(evil))
        self.assertNotIn("<", data)
        self.assertEqual(json.loads(data)["steps"]["essentials"][0]["detail"], "</script><script>alert(1)</script>")

    def test_no_secret_value_can_appear(self):  # the builder never reads the environment or ~/.zshrc
        import os
        os.environ["TEMPO_API_TOKEN"] = "tok-SECRET-123"
        self.addCleanup(os.environ.pop, "TEMPO_API_TOKEN", None)
        self.assertNotIn("tok-SECRET-123", self.page())

    def test_dark_mode_reduced_motion_and_phone_width_rules_are_there(self):
        p = self.page()
        self.assertIn("prefers-color-scheme: dark", p)
        self.assertIn("prefers-reduced-motion: reduce", p)
        self.assertIn('name="viewport"', p)
        self.assertIn("<title>Morning fairy setup</title>", p)

    def test_the_page_script_is_inline_and_runs_the_screens(self):
        p = self.page()
        self.assertIn("globalThis.MFWizard", p)
        self.assertIn("start(document)", p)
        self.assertNotIn("<script src=", p)

    def test_cli_writes_the_page(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        (d / "doc.json").write_text(json.dumps(DOCTOR))
        (d / "conn.json").write_text(json.dumps(CONN))
        bw.main(["--doctor", str(d / "doc.json"), "--connectors", str(d / "conn.json"), "--out", str(d / "w.html"), "--no-suggest"])
        self.assertTrue((d / "w.html").read_text().startswith("<title>Morning fairy setup</title>"))


class SaveLook(unittest.TestCase):
    def setUp(self):
        import tempfile
        import serve
        self.serve, self.old = serve, serve.DIGEST
        serve.DIGEST = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: setattr(serve, "DIGEST", self.old))

    def test_a_drawn_kind_is_saved_with_the_other_look_values_kept(self):
        (self.serve.DIGEST / "look.json").write_text(json.dumps(dict(bw.bd.LOOK_DEFAULT, line="thick", mascot="ticket")))
        path = bw.save_look("nib")
        look = json.loads(path.read_text())
        self.assertEqual((look["mascot"], look["line"]), ("nib", "thick"))

    def test_with_no_look_yet_it_starts_from_the_default(self):
        look = json.loads(bw.save_look("pip").read_text())
        self.assertEqual(look["mascot"], "pip")
        self.assertEqual(look["animal"], bw.bd.LOOK_DEFAULT["animal"])

    def test_anything_else_stops_and_writes_nothing(self):
        for bad in ("clawd", "<img>", ""):
            with self.assertRaises(SystemExit):
                bw.main(["save-look", bad])
        self.assertFalse((self.serve.DIGEST / "look.json").exists())


class SaveProjects(unittest.TestCase):
    """The projects typed on the wizard become clients.json, checked here, never written as raw page text."""
    def setUp(self):
        import os
        import tempfile
        self.home = Path(tempfile.mkdtemp())
        old = os.environ.get("MORNING_FAIRY_HOME")
        os.environ["MORNING_FAIRY_HOME"] = str(self.home / "mf")
        self.addCleanup(lambda: os.environ.__setitem__("MORNING_FAIRY_HOME", old) if old is not None
                        else os.environ.pop("MORNING_FAIRY_HOME", None))
        self.src = self.home / "projects.json"

    def run_with(self, doc):
        self.src.write_text(json.dumps(doc))
        return bw.main(["save-projects", str(self.src)])

    def clients(self):
        return json.loads((self.home / "mf" / "clients.json").read_text())

    def test_a_new_file_gets_one_client_per_project(self):
        self.run_with({"projects": [{"name": "Acme", "folders": ["acme-api", "/acme-web"]}, {"name": "Admin", "folders": []}]})
        c = self.clients()["clients"]
        self.assertEqual(c[0], {"name": "Acme", "patterns": ["acme-api", "/acme-web"], "labels": ["Acme"]})
        self.assertEqual(c[1], {"name": "Admin", "patterns": [], "labels": ["Admin"]})

    def test_a_short_name_gets_no_label_so_it_cannot_claim_other_briefs(self):
        self.run_with({"projects": [{"name": "AI", "folders": ["ai-tools"]}]})
        self.assertEqual(self.clients()["clients"], [{"name": "AI", "patterns": ["ai-tools"], "labels": []}])
        self.assertFalse(list((self.home / "mf").glob("*.tmp-wizard")))

    def test_an_existing_file_keeps_everything_and_only_gains_new_names(self):
        (self.home / "mf").mkdir()
        old = {"clients": [{"name": "acme", "patterns": ["/x"], "sites": ["acme"]}], "fill_tempo": {"tempo_url": "u"}}
        (self.home / "mf" / "clients.json").write_text(json.dumps(old))
        self.run_with({"projects": [{"name": "ACME", "folders": ["y"]}, {"name": "Zephyr", "folders": ["zep"]}]})
        c = self.clients()
        self.assertEqual(c["fill_tempo"], {"tempo_url": "u"})
        self.assertEqual(c["clients"][0], old["clients"][0])
        self.assertEqual([x["name"] for x in c["clients"]], ["acme", "Zephyr"])
        self.assertTrue(list((self.home / "mf").glob("clients.json.bak-*")))

    def test_a_second_run_keeps_the_first_backup_and_adds_nothing_twice(self):
        (self.home / "mf").mkdir()
        orig = json.dumps({"clients": [{"name": "old"}]})
        (self.home / "mf" / "clients.json").write_text(orig)
        self.run_with({"projects": [{"name": "Acme"}]})
        after_first = (self.home / "mf" / "clients.json").read_text()
        self.run_with({"projects": [{"name": "Acme"}]})
        self.assertEqual((self.home / "mf" / "clients.json").read_text(), after_first)
        self.run_with({"projects": [{"name": "Acme"}, {"name": "Zephyr"}]})
        baks = sorted((self.home / "mf").glob("clients.json.bak-*"))
        self.assertEqual(baks[0].read_text(), orig)
        self.assertEqual(len(baks), 2)

    def test_a_legacy_file_beside_the_code_is_the_base_not_lost(self):
        code = self.home / "code"
        code.mkdir()
        (code / "clients.json").write_text(json.dumps({"clients": [{"name": "legacy", "patterns": ["/l"]}], "fill_tempo": {"x": 1}}))
        self.src.write_text(json.dumps({"projects": [{"name": "Acme"}]}))
        bw.save_projects(self.src, code_dir=code)
        c = self.clients()
        self.assertEqual([x["name"] for x in c["clients"]], ["legacy", "Acme"])
        self.assertEqual(c["fill_tempo"], {"x": 1})

    def test_page_text_is_cleaned(self):
        self.run_with({"projects": [{"name": "  Big   Co  ", "folders": [" big ", "big", "", 7, "a\nb"]},
                                    {"name": "", "folders": ["x"]}, {"name": "x" * 41}, {"name": "big co"}, "junk"]})
        self.assertEqual(self.clients()["clients"], [{"name": "Big Co", "patterns": ["big"], "labels": ["Big Co"]}])

    def test_nothing_usable_or_a_broken_file_stops_and_writes_nothing(self):
        with self.assertRaises(SystemExit):
            self.run_with({"projects": [{"name": ""}]})
        self.assertFalse((self.home / "mf" / "clients.json").exists())
        (self.home / "mf").mkdir()
        (self.home / "mf" / "clients.json").write_text("{not json")
        with self.assertRaises(SystemExit):
            self.run_with({"projects": [{"name": "Acme"}]})
        self.assertEqual((self.home / "mf" / "clients.json").read_text(), "{not json")


class Suggestions(unittest.TestCase):
    """Names to pick from on step 5: Google Cloud projects (read-only gcloud calls) and recent Claude Code folders."""
    def fake(self, answers):
        calls = []
        def run(cmd, timeout=30):
            calls.append(cmd[:3])
            return answers.get(cmd[1], (1, ""))
        return run, calls

    def test_no_gcloud_means_missing_and_nothing_is_run(self):
        run, calls = self.fake({})
        self.assertEqual(bw.gcloud_projects(run=run, which=lambda t: None), {"gcloud": "missing", "gcp": []})
        self.assertEqual(calls, [])

    def test_signed_out_stops_before_listing(self):
        run, calls = self.fake({"auth": (0, "\n")})
        self.assertEqual(bw.gcloud_projects(run=run, which=lambda t: "/x")["gcloud"], "signed_out")
        self.assertEqual(len(calls), 1)

    def test_projects_are_listed_by_name_with_the_id_kept(self):
        run, _ = self.fake({"auth": (0, "me@example.com\n"),
                            "projects": (0, "acme-prod-1\tAcme Prod\nbare-id\t\nacme-prod-1\tAcme Prod\n\tjunk\n")})
        g = bw.gcloud_projects(run=run, which=lambda t: "/x")
        self.assertEqual(g, {"gcloud": "ok", "gcp": [{"id": "acme-prod-1", "name": "Acme Prod"}, {"id": "bare-id", "name": "bare-id"}]})
        self.assertNotIn("me@example.com", json.dumps(g))  # the account never reaches the page

    def test_a_listing_that_fails_says_so(self):
        run, _ = self.fake({"auth": (0, "me@example.com\n")})
        self.assertEqual(bw.gcloud_projects(run=run, which=lambda t: "/x"), {"gcloud": "error", "gcp": []})

    def test_recent_folders_come_from_each_sessions_working_folder_newest_first(self):
        import os
        import tempfile
        root = Path(tempfile.mkdtemp())
        for i, (d, cwd) in enumerate([("a", "/w/acme-api"), ("b", "/w/zephyr"), ("c", str(Path.home())), ("c2", str(Path.home() / "Documents")), ("d", "/w/acme-api"),
                                         ("e", "/w/zephyr/.claude/worktrees/nifty-feynman-6176f5"),
                                         ("f", str(Path.home() / "Library/App/scratch-2026-11-16-155ff7"))]):
            (root / d).mkdir()
            f = root / d / "s.jsonl"
            f.write_text('{"type":"summary"}\n' + json.dumps({"cwd": cwd}) + "\n")
            os.utime(f, (1000 + i, 1000 + i))
        self.assertEqual(bw.recent_folders(root), ["zephyr", "acme-api"])  # e (a zephyr worktree) is the newest
        self.assertEqual(bw.recent_folders(root / "nope"), [])

    def test_the_page_carries_them_and_works_without(self):
        sug = {"gcloud": "ok", "gcp": [{"id": "x</script>", "name": "X"}], "folders": ["acme-api"]}
        data = bw.render(DOCTOR, CONN, sug).split('id="wizard-data">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(data)["suggest"], sug)
        none = bw.render(DOCTOR, CONN).split('id="wizard-data">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(none)["suggest"], {"gcloud": "unknown", "gcp": [], "folders": []})


class Tempo(unittest.TestCase):
    """The Tempo card's Mac steps: tokens present or missing (names only), and the site saved on the page."""
    def setUp(self):
        import os
        import tempfile
        self.home = Path(tempfile.mkdtemp())
        self.mf = self.home / "mf"
        old = os.environ.get("MORNING_FAIRY_HOME")
        os.environ["MORNING_FAIRY_HOME"] = str(self.mf)
        self.addCleanup(lambda: os.environ.__setitem__("MORNING_FAIRY_HOME", old) if old is not None
                        else os.environ.pop("MORNING_FAIRY_HOME", None))
        for n in ("TEMPO_API_TOKEN", "JIRA_EMAIL", "JIRA_API_TOKEN"):
            self.addCleanup(os.environ.__setitem__, n, os.environ[n]) if n in os.environ else None
            os.environ.pop(n, None)
        self.zshrc = self.home / ".zshrc"
        self.code = self.home / "code"
        self.code.mkdir()

    def clients(self, data):
        self.mf.mkdir(exist_ok=True)
        (self.mf / "clients.json").write_text(json.dumps(data))

    def test_tokens_report_names_never_values(self):
        self.zshrc.write_text('export TEMPO_API_TOKEN="tok-SECRET-1"\n')
        t = bw.tempo_mac(zshrc=self.zshrc, code_dir=self.code)["tokens"]
        self.assertEqual(t["status"], "missing")
        self.assertIn("JIRA_EMAIL", t["detail"])
        self.assertNotIn("TEMPO_API_TOKEN", t["detail"])
        self.assertNotIn("tok-SECRET-1", json.dumps(t))
        self.assertEqual(t["missing"], ["JIRA_EMAIL", "JIRA_API_TOKEN"])
        self.zshrc.write_text("".join(f'export {n}="x{n}"\n' for n in ("TEMPO_API_TOKEN", "JIRA_EMAIL", "JIRA_API_TOKEN")))
        self.assertEqual(bw.tempo_mac(zshrc=self.zshrc, code_dir=self.code)["tokens"]["status"], "ok")

    def test_route_is_on_only_with_a_jira_site_in_tempo_api(self):
        self.assertEqual(bw.tempo_mac(zshrc=self.zshrc, code_dir=self.code)["route"]["status"], "off")
        self.clients({"clients": [], "fill_tempo": {"tempo_url": "u", "tempo_api": {"jira_site": "acme.atlassian.net"}}})
        r = bw.tempo_mac(zshrc=self.zshrc, code_dir=self.code)["route"]
        self.assertEqual((r["status"], r["detail"]), ("ok", "on for acme.atlassian.net"))

    def test_the_steps_take_these_statuses(self):
        mac = {"tokens": {"status": "ok", "detail": "d", "fix": ""}, "route": {"status": "off", "detail": "", "fix": ""}}
        steps = {t["id"]: t for t in bw.wizard_steps(DOCTOR, CONN, mac)["optional"][0]["steps"]}
        self.assertEqual((steps["tempo-tokens"]["status"], steps["tempo-route"]["status"]), ("ok", "off"))
        self.assertEqual(steps["tempo-route"]["title"], "Your Tempo site")

    def save(self, doc):
        src = self.home / "tempo.json"
        src.write_text(json.dumps(doc))
        return bw.save_tempo(src, code_dir=self.code)

    def test_save_tempo_adds_the_block_and_keeps_the_rest(self):
        self.clients({"clients": [{"name": "a"}], "fill_tempo": {"work_items": "w", "tempo_url": "mine"}})
        self.save({"jira_site": " https://Acme.atlassian.net/ ", "eu": True})
        d = json.loads((self.mf / "clients.json").read_text())
        self.assertEqual(d["clients"], [{"name": "a"}])
        self.assertEqual(d["fill_tempo"], {"work_items": "w", "tempo_url": "mine",
                                           "tempo_api": {"jira_site": "acme.atlassian.net", "host": "api.eu.tempo.io"}})
        self.assertTrue(list(self.mf.glob("clients.json.bak-*")))

    def test_a_new_block_gets_the_timesheet_address_and_a_rerun_writes_nothing(self):
        self.clients({"clients": []})
        self.save({"jira_site": "acme.atlassian.net"})
        d = json.loads((self.mf / "clients.json").read_text())
        self.assertEqual(d["fill_tempo"]["tempo_url"],
                         "https://acme.atlassian.net/plugins/servlet/ac/io.tempo.jira/tempo-app#!/my-work/week")
        before = len(list(self.mf.glob("clients.json.bak-*")))
        self.save({"jira_site": "acme.atlassian.net"})
        self.assertEqual(len(list(self.mf.glob("clients.json.bak-*"))), before)

    def test_bad_sites_and_no_clients_file_stop_and_write_nothing(self):
        for bad in ({"jira_site": "not a site"}, {"jira_site": "x.atlassian.net/../y"}, {}):
            self.clients({"clients": []})
            with self.assertRaises(SystemExit):
                self.save(bad)
            self.assertNotIn("fill_tempo", json.loads((self.mf / "clients.json").read_text()))
        (self.mf / "clients.json").unlink()
        with self.assertRaises(SystemExit):
            self.save({"jira_site": "acme.atlassian.net"})
        self.assertFalse((self.mf / "clients.json").exists())


if __name__ == "__main__":
    unittest.main()
