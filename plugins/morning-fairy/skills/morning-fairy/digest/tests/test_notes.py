"""Tests for notes for Claude: serve.py's /note route, build_digest.read_notes, and the note box on each to-do.

Run from the repo root:  python3 -I -B -m unittest discover -s plugins/morning-fairy/skills/morning-fairy/digest/tests -v
"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

DIGEST = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DIGEST))

from test_fairy_look import FIXTURE, Helper  # noqa: E402  (also points the helper at a temp folder)
import build_digest as bd  # noqa: E402

NOTE = {"date": "2026-03-12", "id": "2026-03-12-reply-to-sam", "title": "Reply to Sam", "project": "Alpha",
        "note": "Not needed:  Sam   sorted it on the call."}


class NoteRoute(unittest.TestCase):
    """POST /note on a real helper, same checks as /done."""
    setUpClass = classmethod(Helper.setUpClass.__func__)
    tearDownClass = classmethod(Helper.tearDownClass.__func__)
    req = Helper.req

    def lines(self):
        f = self.digest / "runs" / "notes.jsonl"
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []

    def test_saves_one_line_with_spaces_folded(self):
        before = len(self.lines())
        st, _, body = self.req("POST", "/note", NOTE)
        self.assertEqual((st, json.loads(body)), (200, {"ok": True}))
        rec = self.lines()[-1]
        self.assertEqual(len(self.lines()), before + 1)
        self.assertEqual(rec["note"], "Not needed: Sam sorted it on the call.")
        self.assertEqual((rec["id"], rec["title"], rec["project"], rec["date"]), (NOTE["id"], "Reply to Sam", "Alpha", "2026-03-12"))

    def test_empty_note_is_accepted_as_a_clear(self):
        st, _, _ = self.req("POST", "/note", dict(NOTE, note=""))
        self.assertEqual(st, 200)
        self.assertEqual(self.lines()[-1]["note"], "")

    def test_refuses_another_origin(self):
        st, _, _ = self.req("POST", "/note", NOTE, origin="https://evil.example")
        self.assertEqual(st, 403)

    def test_refuses_bad_fields(self):
        for bad in (dict(NOTE, date="12 March"), dict(NOTE, note=5), {k: v for k, v in NOTE.items() if k != "note"},
                    dict(NOTE, id=""), dict(NOTE, note="x" * 1001)):
            st, _, _ = self.req("POST", "/note", bad)
            self.assertEqual(st, 400, bad)

    def test_refuses_a_body_over_4kb(self):
        st, _, _ = self.req("POST", "/note", dict(NOTE, note="é" * 2000))
        self.assertEqual(st, 413)


class ReadNotes(unittest.TestCase):
    def setUp(self):
        self.f = Path(tempfile.mkdtemp()) / "notes.jsonl"

    def write(self, *recs):
        self.f.write_text("".join(json.dumps(r) + "\n" for r in recs) + "not json\n", encoding="utf-8")

    def test_last_write_per_id_wins_and_cleared_notes_drop(self):
        self.write(dict(NOTE, note="first"), dict(NOTE, note="second"),
                   dict(NOTE, id="b", title="B", note="keep me"), dict(NOTE, id="b", title="B", note=""),
                   dict(NOTE, id="c", title="C", note="third"))
        got = bd.read_notes(self.f, "2026-03-13")
        self.assertEqual([(r["id"], r["note"]) for r in got], [(NOTE["id"], "second"), ("c", "third")])

    def test_window_is_30_days_and_never_the_future(self):
        self.write(dict(NOTE, id="old", date="2026-02-09", note="too old"), dict(NOTE, id="edge", date="2026-02-11", note="30 days"),
                   dict(NOTE, id="later", date="2026-03-14", note="after today"))
        self.assertEqual([r["id"] for r in bd.read_notes(self.f, "2026-03-13")], ["edge"])

    def test_missing_file_is_no_notes(self):
        self.assertEqual(bd.read_notes(self.f.parent / "nope.jsonl", "2026-03-13"), [])


class NoteBox(unittest.TestCase):
    def build(self, content, notes=None):
        tmp = Path(tempfile.mkdtemp())
        if notes is not None:
            (tmp / "notes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in notes), encoding="utf-8")
        return bd.build(content, admin_log=str(tmp / "admin.jsonl"))

    def content(self):
        return copy.deepcopy(json.loads(FIXTURE.read_text(encoding="utf-8")))

    def test_every_todo_card_gets_a_note_box(self):
        # every to-do card with a Done pill (the Quests board keeps its own "My notes" field instead)
        import re
        page = self.build(self.content())
        self.assertEqual(page.count('<details class="nt"'), len(re.findall(r'<li class="item" id="[^"]*" data-did=', page)))
        self.assertGreater(page.count('<details class="nt"'), 0)
        self.assertIn("fetch('/note'", page)

    def test_a_saved_note_comes_back_prefilled_on_rebuild(self):
        d = self.content()
        title = next(it["title"] for c in d["chapters"] for lst in c.get("lists", []) if lst.get("tone") == "warn" for it in lst["items"])
        did = bd.item_id(d["date"], title)
        page = self.build(d, [dict(NOTE, date=d["date"], id=did, title=title, note="Ask <Kim> first")])
        self.assertIn(f'<details class="nt" data-did="{did}"', page)
        self.assertIn("Ask &lt;Kim&gt; first</textarea>", page)
        self.assertIn('data-saved><summary class="nt-pill">Your note</summary>', page)

    def test_the_runs_matched_note_shows_on_the_card(self):
        d = self.content()
        it = next(it for c in d["chapters"] for lst in c.get("lists", []) if lst.get("tone") == "warn" for it in lst["items"])
        it["your_note"] = {"date": "Wed 11 Mar", "text": "Only <b>Kim</b> can approve this"}
        page = self.build(d)
        self.assertIn('<p class="nt-used"><b>Your note, Wed 11 Mar:</b> Only &lt;b&gt;Kim&lt;/b&gt; can approve this</p>', page)


if __name__ == "__main__":
    unittest.main()
