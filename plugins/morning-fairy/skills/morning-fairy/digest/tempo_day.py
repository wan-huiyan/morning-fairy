#!/usr/bin/env python3
"""Read and add your own Tempo worklogs through Tempo's REST API, so Approve and log needs no browser.

  python3 -I tempo_day.py --site your-site.atlassian.net list 2026-12-01
      Your worklogs that day: start, length, work item key, billable minutes, description, Tempo id. Yours only:
      Tempo's API filters by author, which Jira's API cannot (Tempo's copy of a worklog in Jira has the app as author).
  python3 -I tempo_day.py --site your-site.atlassian.net add 2026-12-01 13:30 30 ADMIN-8 "Weekly planning"
      One new worklog at that clock time and length. Billable is left to the work item's own Tempo setting.
      A work item titled after a month ("December 2026 Support - ...": some clients open one billable item per month)
      is swapped for the same project's item of the worklog's own month, and the script prints MOVED.
  python3 -I tempo_day.py --site your-site.atlassian.net sync 2027-01-02
      Points every month-titled work item in clients.json at that date's month (it keeps a backup). The brief runs it.

Tempo's startTime is the clock time Tempo shows, so no time-zone offset is needed, and Tempo has no 10,000-worklogs
cap per work item (Jira's cap blocks long-lived shared admin items). There is no command to edit or delete.

Needs three secrets, read from the environment or, when missing there, from an `export NAME="..."` line in ~/.zshrc:
  TEMPO_API_TOKEN  Tempo > Settings > API Integration > New Token
  JIRA_EMAIL       the email you sign in to Jira with
  JIRA_API_TOKEN   https://id.atlassian.com/manage-profile/security/api-tokens, classic or scoped (read:jira-work and
                   read:jira-user). Tempo's API takes numeric work item ids, so Jira turns keys into ids and back,
                   and says who you are.
Behind a company proxy that re-signs HTTPS, some Pythons fail with CERTIFICATE_VERIFY_FAILED: run it with a Python that
trusts the system certificates (on a Mac, /usr/bin/python3) and set "python" in clients.json fill_tempo.tempo_api.
If the `truststore` package is installed for the Python that runs this, it is used, so any Python trusts what the
system trusts (certificate checks stay on).
"""
import argparse
import base64
import calendar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:  # trust the system's certificates when truststore is there (a proxy's root sits in the Mac keychain)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

ZSHRC = Path.home() / ".zshrc"
SITE_RE = re.compile(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}")
# clients.json lives in the data folder (MORNING_FAIRY_HOME, else ~/.morning-fairy); one beside this file (before
# 1.17.0) is used only when the data folder has none, as measure_session_hours.py does.
_HOME_CLIENTS = Path(os.environ.get("MORNING_FAIRY_HOME") or Path.home() / ".morning-fairy") / "clients.json"
_OLD_CLIENTS = Path(__file__).resolve().parent / "clients.json"
CLIENTS = _OLD_CLIENTS if _OLD_CLIENTS.exists() and not _HOME_CLIENTS.exists() else _HOME_CLIENTS
MONTHS = list(calendar.month_name)[1:]
# "December 2026 Support - 123 - Time & Materials": the month, the year, then the item's name up to " - ".
MONTH_RE = re.compile(r"^(%s) (\d{4}) (.+?)(?:\s+-\s|$)" % "|".join(MONTHS))


def fail(msg):
    print(f"STOP: {msg}", file=sys.stderr)
    sys.exit(2)


def secret(name, how):
    v = os.environ.get(name, "").strip()
    if not v:  # a session started outside a login shell does not see ~/.zshrc, so read the line there
        try:
            m = re.search(rf'^\s*export\s+{name}=["\']?([^"\'\s]+)["\']?\s*$', ZSHRC.read_text(encoding="utf-8"), re.M)
            v = m.group(1) if m else ""
        except OSError:
            v = ""
    if not v:
        fail(f"{name} is not set. {how}, then add  export {name}=\"...\"  to ~/.zshrc.")
    return v


class Refused(Exception):
    pass


def call(url, headers, body=None, soft=False):
    """JSON from url. A 401 or 403 stops the script, or raises Refused when soft (to try another address)."""
    req = urllib.request.Request(url, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers=dict(headers, Accept="application/json", **({"Content-Type": "application/json"} if body is not None else {})))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code in (401, 403):
            if soft:
                raise Refused(e.code)
            fail(f"{urllib.parse.urlsplit(url).netloc} refused the token ({e.code}). {detail}")
        fail(f"{e.code} from {url.split('?')[0]}: {detail}")
    except urllib.error.URLError as e:
        hint = " Try a Python that trusts the system certificates (see the top of this file)." if "CERTIFICATE" in str(e) else ""
        fail(f"cannot reach {urllib.parse.urlsplit(url).netloc}: {e.reason}.{hint}")


class Jira:
    def __init__(self, site):
        self.site, self.base = site, None
        pair = f'{secret("JIRA_EMAIL", "Use the email you sign in to Jira with")}:' \
               f'{secret("JIRA_API_TOKEN", "Make one at https://id.atlassian.com/manage-profile/security/api-tokens")}'
        self.auth = {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()}
        self._items, self._titles, self._me = {}, {}, None

    def get(self, path):
        """A classic API token works on the site's own address; a scoped one only through api.atlassian.com."""
        if self.base is None:
            try:
                self._me = call(f"https://{self.site}/rest/api/3/myself", self.auth, soft=True)["accountId"]
                self.base = f"https://{self.site}/rest/api/3"
            except Refused:
                cloud = call(f"https://{self.site}/_edge/tenant_info", {})["cloudId"]
                self.base = f"https://api.atlassian.com/ex/jira/{cloud}/rest/api/3"
        return call(f"{self.base}/{path}", self.auth)

    def me(self):
        if self._me is None:
            self._me = self.get("myself")["accountId"]
        return self._me

    def item(self, key_or_id):
        """(numeric id, key) of a work item."""
        k = str(key_or_id)
        if k not in self._items:
            j = self.get(f"issue/{urllib.parse.quote(k)}?fields=summary")
            self._items[k] = (int(j["id"]), j["key"])
            self._titles[j["key"]] = (j.get("fields") or {}).get("summary") or ""
        return self._items[k]

    def summary(self, key):
        return self._titles[self.item(key)[1]]


class Tempo:
    def __init__(self, host):
        self.base = f"https://{host}/4"
        self.auth = {"Authorization": "Bearer " + secret("TEMPO_API_TOKEN", "Make one in Tempo > Settings > API Integration")}

    def day(self, account, day):
        out, url = [], f"{self.base}/worklogs/user/{account}?" + urllib.parse.urlencode({"from": day, "to": day, "limit": 200})
        while url:
            page = call(url, self.auth)
            out += page.get("results") or []
            url = (page.get("metadata") or {}).get("next")
        return out

    def add(self, body):
        return call(f"{self.base}/worklogs", self.auth, body)


def month_of(summary):
    """(month 1-12, year, name) of a work item titled after a month, or None."""
    m = MONTH_RE.match(summary or "")
    return (MONTHS.index(m.group(1)) + 1, int(m.group(2)), m.group(3).strip()) if m else None


def month_item(jira, key, day):
    """The work item for `day`'s month when `key` is titled after a month; otherwise `key`. Some clients open one
    billable item per month and close the old one, and Tempo then refuses time on it (403). Keys need not follow the
    calendar, so this goes by title. Stops when the project has no item, or more than one, for that month."""
    m = month_of(jira.summary(key))
    want = (int(day[5:7]), int(day[:4]))
    if not m or m[:2] == want:
        return key
    label = f"{MONTHS[want[0] - 1]} {want[1]}"
    proj = key.rsplit("-", 1)[0]
    phrase = re.sub(r'[\\"]', " ", f"{label} {m[2]}")  # a quote or backslash in a title must not break the query
    jql = f'project = "{proj}" AND summary ~ "\\"{phrase}\\""'
    res = jira.get("search/jql?" + urllib.parse.urlencode({"jql": jql, "fields": "summary", "maxResults": 50}))
    hits = sorted(i["key"] for i in res.get("issues") or [] if month_of((i.get("fields") or {}).get("summary")) == want + (m[2],))
    if len(hits) != 1:
        fail(f"{key} is the {MONTHS[m[0] - 1]} {m[1]} item, and {proj} has {len(hits)} items titled "
             f"'{label} {m[2]}' {hits}: check Jira before logging {day}.")
    return hits[0]


def sync(jira, day, path=None):
    """Point every month-titled work item in clients.json at `day`'s month, keeping a backup. Prints OK or SWITCHED."""
    path = Path(path or CLIENTS)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        fail(f"cannot read {path}: pass --clients with your clients.json")
    moves = {}
    for w in json.loads(text).get("work_items") or []:
        key = w.get("key") if isinstance(w, dict) else None
        if isinstance(key, str) and key and month_of(jira.summary(key)):
            new = month_item(jira, key, day)
            if new != key:
                moves[key] = new
            print(f"SWITCHED {key} -> {new}" if new != key else f"OK {key}", f"({jira.summary(new)[:40]})")
    if moves:
        path.with_name(f"{path.name}.bak-{day}-before-month-sync").write_text(text, encoding="utf-8")
        for old, new in moves.items():
            text = text.replace(f'"{old}"', f'"{new}"')
        path.write_text(text, encoding="utf-8")


def list_day(jira, tempo, day):
    rows = [{"start": (w.get("startTime") or "")[:5], "minutes": w["timeSpentSeconds"] // 60,
             "key": jira.item(w["issue"]["id"])[1], "billable_minutes": (w.get("billableSeconds") or 0) // 60,
             "description": w.get("description") or "", "tempo_id": w.get("tempoWorklogId")}
            for w in tempo.day(jira.me(), day)]
    return sorted(rows, key=lambda r: r["start"])


def show(day, rows):
    total = sum(r["minutes"] for r in rows)
    print(f"{day}: {len(rows)} worklog(s) of yours in Tempo, {total // 60}h{total % 60:02d} in all")
    for r in rows:
        print(f'  {r["start"]}  {r["minutes"]:>3}m  {r["key"]:<16} billable {r["billable_minutes"]:>3}m  '
              f'#{r["tempo_id"]}  {r["description"]}')


def add(jira, tempo, day, start, minutes, key, desc):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", start):
        fail(f"start must be HH:MM, not {start!r}")
    if not minutes.isdigit() or not 1 <= int(minutes) <= 720:
        fail(f"minutes must be 1-720, not {minutes!r}")
    desc = " ".join(desc.split())
    if not desc:
        fail("the description is empty")
    item_id, real_key = jira.item(key)
    if real_key != key:
        fail(f"{key} is now {real_key}: check the work item before logging")
    target = month_item(jira, key, day)
    if target != key:
        print(f"MOVED: {key} is another month's item; {day} goes on {target} ({jira.summary(target)[:40]})")
        item_id, key = jira.item(target)
    same = [w for w in tempo.day(jira.me(), day) if (w.get("issue") or {}).get("id") == item_id
            and (w.get("startTime") or "")[:5] == start and w.get("timeSpentSeconds") == int(minutes) * 60]
    if same:  # a rerun, or a moved row the prompt could not match by key: never a second copy
        print(f"SKIPPED: #{same[0].get('tempoWorklogId')} {day} {start} {minutes}m {key} is already in Tempo")
        return True
    w = tempo.add({"authorAccountId": jira.me(), "issueId": item_id, "startDate": day, "startTime": f"{start}:00",
                   "timeSpentSeconds": int(minutes) * 60, "description": desc})
    ok = w.get("startDate") == day and (w.get("startTime") or "")[:5] == start and w.get("timeSpentSeconds") == int(minutes) * 60
    print(f'{"LOGGED" if ok else "LOGGED BUT CHECK"}: #{w.get("tempoWorklogId")} {w.get("startDate")} '
          f'{(w.get("startTime") or "")[:5]} {(w.get("timeSpentSeconds") or 0) // 60}m {key} '
          f'billable {(w.get("billableSeconds") or 0) // 60}m')
    return ok


def main(argv=None):
    p = argparse.ArgumentParser(description="Read and add your own Tempo worklogs (no edit, no delete).")
    p.add_argument("--site", required=True, help="your Jira site, like your-site.atlassian.net")
    p.add_argument("--tempo-host", default="api.tempo.io", help="api.tempo.io, or api.eu.tempo.io for EU-hosted Tempo")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("date")
    s = sub.add_parser("sync")
    s.add_argument("date")
    s.add_argument("--clients", help="the clients.json to update (default: the one beside this script)")
    a = sub.add_parser("add")
    for name in ("date", "start", "minutes", "key", "description"):
        a.add_argument(name)
    args = p.parse_args(argv)
    if not SITE_RE.fullmatch(args.site) or not SITE_RE.fullmatch(args.tempo_host):
        fail("--site and --tempo-host must be plain host names")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        fail(f"the date must be YYYY-MM-DD, not {args.date!r}")
    jira, tempo = Jira(args.site), Tempo(args.tempo_host)
    if args.cmd == "list":
        show(args.date, list_day(jira, tempo, args.date))
    elif args.cmd == "sync":
        sync(jira, args.date, args.clients)
    elif not add(jira, tempo, args.date, args.start, args.minutes, args.key, args.description):
        sys.exit(3)


if __name__ == "__main__":
    main()
