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


if __name__ == "__main__":
    unittest.main()
