"""doctor.py: the setup check-up. Read-only, so these tests only look at what it reports, in temp folders of their own."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import doctor  # noqa: E402


class Settings(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home, self.code = Path(t.name) / "home", Path(t.name) / "code"
        self.home.mkdir()
        self.code.mkdir()

    def check(self):
        return doctor.check_settings("clients.json", "the Hours tab", "clients", self.home, self.code)

    def test_absent_is_off_and_says_how_to_copy_it_into_the_data_folder(self):
        r = self.check()
        self.assertEqual(r["status"], doctor.OFF)
        self.assertIn(str(self.home / "clients.json"), r["fix"])
        self.assertIn("clients.example.json", r["fix"])

    def test_in_the_data_folder_is_ok(self):
        (self.home / "clients.json").write_text(json.dumps({"clients": []}))
        self.assertEqual(self.check()["status"], doctor.OK)

    def test_beside_the_code_is_flagged_with_the_move(self):
        (self.code / "clients.json").write_text(json.dumps({"clients": []}))
        r = self.check()
        self.assertEqual(r["status"], doctor.WARN)
        self.assertIn("mv", r["fix"])
        self.assertIn(str(self.home / "clients.json"), r["fix"])

    def test_broken_json_needs_fixing(self):
        (self.home / "clients.json").write_text("{nope")
        self.assertEqual(self.check()["status"], doctor.MISSING)

    def test_json_that_is_not_an_object_is_reported_not_raised(self):
        (self.home / "clients.json").write_text("5")
        self.assertEqual(self.check()["status"], doctor.MISSING)

    def test_the_copy_fix_makes_the_data_folder_first(self):
        self.assertTrue(self.check()["fix"].startswith("mkdir -p "))

    def test_start_root_must_be_a_real_folder(self):
        (self.home / "start.json").write_text(json.dumps({"root": "/no/such/folder-xyz"}))
        r = doctor.check_settings("start.json", "Start in Claude", "root", self.home, self.code)
        self.assertEqual(r["status"], doctor.WARN)
        (self.home / "start.json").write_text(json.dumps({"root": str(self.home)}))
        r = doctor.check_settings("start.json", "Start in Claude", "root", self.home, self.code)
        self.assertEqual(r["status"], doctor.OK)

    def test_missing_key_is_a_warning(self):
        (self.home / "clients.json").write_text("{}")
        self.assertEqual(self.check()["status"], doctor.WARN)

    def test_tempo_api_needs_its_three_secrets_and_never_shows_them(self):
        block = {"tempo_url": "https://x.atlassian.net/t", "tempo_api": {"jira_site": "x.atlassian.net"}}
        (self.home / "clients.json").write_text(json.dumps({"fill_tempo": block}))
        zshrc = self.home / ".zshrc"
        zshrc.write_text('export TEMPO_API_TOKEN="secret-value"\n')
        with mock.patch.dict(doctor.os.environ, {}, clear=True), mock.patch.object(doctor.Path, "home", return_value=self.home):
            r = doctor.check_tempo(self.home, self.code)
            self.assertEqual(r["status"], doctor.WARN)
            self.assertIn("JIRA_EMAIL, JIRA_API_TOKEN", r["detail"] if "detail" in r else str(r))
            self.assertNotIn("secret-value", str(r))
            zshrc.write_text('export TEMPO_API_TOKEN="a"\nexport JIRA_EMAIL="b"\nexport JIRA_API_TOKEN="c"\n')
            self.assertEqual(doctor.check_tempo(self.home, self.code)["status"], doctor.OK)
            block["tempo_api"] = {"site": "x.atlassian.net"}  # the wrong key: serve.py would use the browser
            (self.home / "clients.json").write_text(json.dumps({"fill_tempo": block}))
            r = doctor.check_tempo(self.home, self.code)
            self.assertEqual(r["status"], doctor.WARN)
            self.assertIn("jira_site", str(r))

    def test_tempo_is_off_without_a_fill_tempo_block(self):
        (self.home / "clients.json").write_text(json.dumps({"clients": []}))
        self.assertEqual(doctor.check_tempo(self.home, self.code)["status"], doctor.OFF)


class Tools(unittest.TestCase):
    def test_gh_missing(self):
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            r = doctor.check_gh()
        self.assertEqual(r["status"], doctor.MISSING)
        self.assertIn("gh auth login", r["fix"])

    def test_gh_signed_in(self):
        with mock.patch.object(doctor.shutil, "which", return_value="/x/gh"), \
             mock.patch.object(doctor, "run", return_value=(0, "Logged in")):
            self.assertEqual(doctor.check_gh()["status"], doctor.OK)

    def test_gh_not_signed_in(self):
        with mock.patch.object(doctor.shutil, "which", return_value="/x/gh"), \
             mock.patch.object(doctor, "run", return_value=(1, "not logged in")):
            self.assertEqual(doctor.check_gh()["status"], doctor.WARN)

    def test_spend_is_off_without_gcloud(self):
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            self.assertEqual(doctor.check_gcloud()["status"], doctor.OFF)

    def test_run_never_raises(self):
        self.assertEqual(doctor.run(["/no/such/tool-xyz"])[0], None)


class Report(unittest.TestCase):
    def test_json_lists_every_check_and_says_whether_ready(self):
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch.object(doctor, "check_helper",
                                                     return_value=doctor.item("optional", "Local helper", doctor.OFF, "x")):
            code = doctor.main(["--json"])
        out = json.loads(buf.getvalue())
        self.assertIn("ready", out)
        self.assertEqual(code, 0 if out["ready"] else 1)
        names = {c["name"] for c in out["checks"]}
        for n in ("Python", "Data folder", "GitHub CLI (gh)", "clients.json", "start.json", "Tempo buttons"):
            self.assertIn(n, names)

    def test_a_check_that_raises_does_not_stop_the_rest(self):
        def boom():
            raise RuntimeError("x")
        self.assertEqual(doctor.safe(boom)["status"], doctor.WARN)

    def test_a_failed_core_check_exits_1(self):
        bad = [doctor.item("core", "Python", doctor.MISSING, "old")]
        with mock.patch.object(doctor, "checks", return_value=bad), redirect_stdout(io.StringIO()):
            self.assertEqual(doctor.main([]), 1)

    def test_the_closing_line_points_at_the_wizard(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(doctor, "check_helper",
                                                     return_value=doctor.item("optional", "Local helper", doctor.OFF, "x")):
            doctor.main([])
        self.assertIn("set up morning fairy", out.getvalue())
        self.assertIn("mascot", out.getvalue())


if __name__ == "__main__":
    unittest.main()
