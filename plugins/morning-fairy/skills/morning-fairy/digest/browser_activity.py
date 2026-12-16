#!/usr/bin/env python3
"""Pages she had open in Chrome, matched to clients, as --activity items for measure_session_hours.py (1 Dec 2026).

Reads a COPY of each Chrome profile's History file (Chrome locks the live one), keeps only the visits whose address or
page title matches a client's "sites" in clients.json, and prints them as
  [{"client", "kind": "browser", "at", "end", "title": <the site's host>}]
Visits that match no client are dropped here and never printed: the rest of the browsing history stays on this Mac and
out of the brief. The title is the host only, never the page title, because page titles can carry names and data.

Gmail is the one exception (1 Dec 2026): a Gmail tab's title is "<subject> - <address> - <mail name>", so a visit to
one email gives its subject. Those come out as kind "gmail" with the subject (60 characters) as the title and, when a
work item's "subjects" in clients.json match it, that item's "key", so reading time lands on the right code. Folder
pages (Inbox, Sent and so on) and emails whose subject matches no client and no work item are dropped.

macOS keeps Chrome's folder private: the app that runs this (Terminal, or Claude) needs Full Disk Access, else it
prints "no access" on stderr and an empty list, so the measure still runs.

Usage:
  python3 -I browser_activity.py --start 2026-11-24 --end 2026-11-30 > activity-browser.json
  python3 -I browser_activity.py --start 2026-11-30 --history /path/to/History   # one file, e.g. in tests
"""

import argparse
import datetime as dt
import glob
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves this folder off the path
from measure_session_hours import load_work_items, match_work_item  # noqa: E402

import re  # noqa: E402

GMAIL_HOST = "mail.google.com"
GMAIL_FOLDER = re.compile(r"^(inbox|sent|drafts|starred|snoozed|scheduled|important|all mail|spam|bin|trash|"
                          r"search results|chats|outbox|label|categories|promotions|social|updates|forums)\b", re.I)


def gmail_subject(title):
    """The email's subject from a Gmail tab title, or None for a folder page or a title of another shape."""
    parts = (title or "").rsplit(" - ", 2)
    if len(parts) != 3 or not parts[0].strip() or GMAIL_FOLDER.match(parts[0].strip()):
        return None
    return " ".join(parts[0].split())

CHROME = os.path.expanduser("~/Library/Application Support/Google/Chrome")
DEFAULT_MAP = os.path.join(os.environ.get("MORNING_FAIRY_HOME") or os.path.expanduser("~/.morning-fairy"), "clients.json")
EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)  # Chrome counts microseconds from here
MAX_VISIT = 5  # minutes: count a page only while you are plausibly active; a tab left open is not work
MAX_GMAIL = 5  # minutes: Chrome times a visit until the tab moves on, so an email left open would read as an hour


def load_sites(path):
    """[(client, [lower-case substrings])] from clients.json "sites"; clients with none are skipped."""
    with open(path) as fh:
        data = json.load(fh)
    return [(c["name"], [s.lower() for s in c.get("sites") or [] if isinstance(s, str) and s])
            for c in data.get("clients", []) if c.get("sites")]


def match(url, title, sites):
    text = f"{url} {title}".lower()
    for name, subs in sites:
        if any(s in text for s in subs):
            return name
    return None


def read_history(path, lo, hi):
    """[(url, title, start, end)] for visits whose start falls on lo..hi (local dates), from a copy of `path`."""
    tmp = tempfile.mkdtemp()
    try:
        copy = os.path.join(tmp, "History")
        shutil.copyfile(path, copy)
        con = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(visits)")}
            # With history sync, visits made on her other devices sit in the same file, marked by originator_cache_guid
            # (1 Dec 2026: 9,212 of 9,439 visits in one profile). Only this Mac's own visits are time at this desk.
            mine = " WHERE coalesce(v.originator_cache_guid, '') = ''" if "originator_cache_guid" in cols else ""
            rows = con.execute("SELECT u.url, u.title, v.visit_time, v.visit_duration FROM visits v "
                               "JOIN urls u ON u.id = v.url" + mine).fetchall()
        finally:
            con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = []
    for url, title, t, dur in rows:
        start = (EPOCH + dt.timedelta(microseconds=t)).astimezone()
        if not lo <= start.date() <= hi:
            continue
        end = start + min(dt.timedelta(microseconds=dur or 0), dt.timedelta(minutes=MAX_VISIT))
        out.append((url or "", title or "", start, end))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="first day, YYYY-MM-DD (local)")
    ap.add_argument("--end", help="last day, YYYY-MM-DD (local); defaults to --start")
    ap.add_argument("--clients", default=DEFAULT_MAP, help="path to clients.json (its \"sites\")")
    ap.add_argument("--history", action="append", help="a History file to read instead of every Chrome profile")
    args = ap.parse_args(argv)
    lo = dt.date.fromisoformat(args.start)
    hi = dt.date.fromisoformat(args.end) if args.end else lo
    sites, items_map = load_sites(args.clients), load_work_items(args.clients)
    files = list(dict.fromkeys(os.path.realpath(f) for f in (args.history or sorted(glob.glob(os.path.join(CHROME, "*", "History"))))))
    if not args.history and not files:
        print("browser_activity: no access to Chrome's history (give the app running this Full Disk Access) "
              "or Chrome is not installed", file=sys.stderr)
    items = []
    for f in files:
        try:
            visits = read_history(f, lo, hi)
        except (OSError, sqlite3.Error) as err:
            print(f"browser_activity: could not read {f}: {err.__class__.__name__}", file=sys.stderr)
            continue
        for url, title, start, end in visits:
            host = urlsplit(url).hostname or ""
            if host == GMAIL_HOST:
                subject = gmail_subject(title)
                if not subject:
                    continue
                client, key = match_work_item(subject, match("", subject, sites), items_map)
                end = min(end, start + dt.timedelta(minutes=MAX_GMAIL))
                if client or key:
                    items.append({"client": client or "unattributed", "kind": "gmail", "at": start.isoformat(timespec="seconds"),
                                  "end": end.isoformat(timespec="seconds"), "title": subject[:60], **({"key": key} if key else {})})
                continue
            client = match(url, title, sites)
            if client:
                items.append({"client": client, "kind": "browser", "at": start.isoformat(timespec="seconds"),
                              "end": end.isoformat(timespec="seconds"), "title": urlsplit(url).hostname or ""})
    items.sort(key=lambda x: x["at"])
    json.dump(items, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
