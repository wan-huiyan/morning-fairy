"""browser_activity.py on a made-up Chrome History file. Run: python3 -I -B -m unittest discover -s <digest>/tests"""
import contextlib
import datetime as dt
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import browser_activity as b  # noqa: E402


def chrome_time(d):
    return int((d - b.EPOCH).total_seconds() * 1_000_000)


class BrowserActivity(unittest.TestCase):
    def test_only_client_pages_come_out_and_only_as_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = os.path.join(tmp, "History")
            con = sqlite3.connect(hist)
            con.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT)")
            con.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, visit_duration INTEGER)")
            con.executemany("INSERT INTO urls VALUES (?,?,?)", [
                (1, "https://lookerstudio.google.com/r/1", "Acme funnel - Secret customer data"),
                (2, "https://www.example.com/private", "Something personal"),
                (3, "https://globex.example/x", "Globex")])
            t = dt.datetime(2026, 11, 30, 10, 0).astimezone()
            con.executemany("INSERT INTO visits (url, visit_time, visit_duration) VALUES (?,?,?)", [
                (1, chrome_time(t), 5 * 60_000_000), (2, chrome_time(t), 0),
                (3, chrome_time(t), 5 * 3600_000_000), (1, chrome_time(t - dt.timedelta(days=3)), 0)])
            con.commit()
            con.close()
            clients = os.path.join(tmp, "clients.json")
            with open(clients, "w") as fh:
                json.dump({"clients": [{"name": "acme", "sites": ["acme"]}, {"name": "globex", "sites": ["globex"]}]}, fh)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                b.main(["--start", "2026-11-30", "--history", hist, "--clients", clients])
        out = json.loads(buf.getvalue())
        self.assertEqual([(x["client"], x["title"]) for x in out], [("acme", "lookerstudio.google.com"), ("globex", "globex.example")])
        self.assertNotIn("Secret", json.dumps(out))
        self.assertNotIn("personal", json.dumps(out))
        w = dt.datetime.fromisoformat(out[1]["end"]) - dt.datetime.fromisoformat(out[1]["at"])
        self.assertEqual(w, dt.timedelta(minutes=b.MAX_VISIT))


def history(tmp, urls, visits, guid=False):
    hist = os.path.join(tmp, "History")
    con = sqlite3.connect(hist)
    con.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT)")
    con.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, visit_duration INTEGER"
                + (", originator_cache_guid TEXT)" if guid else ")"))
    con.executemany("INSERT INTO urls VALUES (?,?,?)", urls)
    con.executemany("INSERT INTO visits (url, visit_time, visit_duration" + (", originator_cache_guid" if guid else "")
                    + ") VALUES (?,?,?" + (",?" if guid else "") + ")", visits)
    con.commit()
    con.close()
    return hist


def run(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        b.main(args)
    return json.loads(buf.getvalue())


class Gmail(unittest.TestCase):
    def test_subject_and_work_item_and_folders_and_strangers_dropped(self):
        t = dt.datetime(2026, 11, 30, 10, 0).astimezone()
        with tempfile.TemporaryDirectory() as tmp:
            hist = history(tmp, [
                (1, "https://mail.google.com/mail/u/0/#inbox/a", "Re: Acme events - me@example.com - Work Mail"),
                (2, "https://mail.google.com/mail/u/0/#inbox", "Inbox (3) - me@example.com - Work Mail"),
                (3, "https://mail.google.com/mail/u/0/#inbox/b", "Your parcel is on its way - me@example.com - Work Mail"),
                (4, "https://mail.google.com/mail/u/0/#inbox/c", "Standup moved - me@example.com - Work Mail")],
                [(i, chrome_time(t + dt.timedelta(minutes=i)), 3600_000_000) for i in (1, 2, 3, 4)])
            clients = os.path.join(tmp, "clients.json")
            with open(clients, "w") as fh:
                json.dump({"clients": [{"name": "acme", "sites": ["acme"]}], "work_items": [
                    {"key": "A-1", "client": "acme", "subjects": ["acme events"]},
                    {"key": "INT-8", "client": "internal", "subjects": ["standup"]}]}, fh)
            out = run(["--start", "2026-11-30", "--history", hist, "--clients", clients])
        self.assertEqual([(x["kind"], x["client"], x["title"], x.get("key")) for x in out],
                         [("gmail", "acme", "Re: Acme events", "A-1"), ("gmail", "internal", "Standup moved", "INT-8")])
        self.assertNotIn("parcel", json.dumps(out))
        self.assertNotIn("me@example.com", json.dumps(out))
        w = dt.datetime.fromisoformat(out[0]["end"]) - dt.datetime.fromisoformat(out[0]["at"])
        self.assertEqual(w, dt.timedelta(minutes=b.MAX_GMAIL))

    def test_synced_visits_and_a_repeated_file_are_left_out(self):
        t = dt.datetime(2026, 11, 30, 10, 0).astimezone()
        with tempfile.TemporaryDirectory() as tmp:
            hist = history(tmp, [(1, "https://acme.example/x", "x")],
                           [(1, chrome_time(t), 0, ""), (1, chrome_time(t + dt.timedelta(hours=1)), 0, "phone")], guid=True)
            clients = os.path.join(tmp, "clients.json")
            with open(clients, "w") as fh:
                json.dump({"clients": [{"name": "acme", "sites": ["acme"]}]}, fh)
            out = run(["--start", "2026-11-30", "--history", hist, "--history", hist, "--clients", clients])
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
