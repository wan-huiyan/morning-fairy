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

    def test_a_connector_the_user_lacks_is_still_a_step_with_no_server(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, dict(CONN, slack=None))["essentials"]}
        self.assertIsNone(s["slack"]["server"])

    def test_a_missing_doctor_check_reads_as_missing_not_ok(self):
        s = {x["id"]: x for x in bw.wizard_steps({"checks": []}, CONN)["essentials"]}
        self.assertEqual(s["folder"]["status"], "missing")

    def test_optional_cards_with_tempo_in_full(self):
        cards = {c["id"]: c for c in bw.wizard_steps(DOCTOR, CONN)["optional"]}
        self.assertEqual(list(cards), ["tempo", "chrome", "github", "scout", "spend", "start"])
        self.assertEqual([x["id"] for x in cards["tempo"]["steps"]], ["tempo-tokens", "tempo-atlassian", "tempo-route"])
        self.assertEqual(cards["tempo"]["steps"][1]["tool"], "getAccessibleAtlassianResources")
        self.assertEqual(cards["github"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
