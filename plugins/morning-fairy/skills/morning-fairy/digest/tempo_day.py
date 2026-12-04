#!/usr/bin/env python3
"""Read and add your own Tempo worklogs through Tempo's REST API, so Approve and log needs no browser.

  python3 -I tempo_day.py --site your-site.atlassian.net list 2026-12-01
      Your worklogs that day: start, length, work item key, billable minutes, description, Tempo id. Yours only:
      Tempo's API filters by author, which Jira's API cannot (Tempo's copy of a worklog in Jira has the app as author).
  python3 -I tempo_day.py --site your-site.atlassian.net add 2026-12-01 13:30 30 ADMIN-8 "Weekly planning"
      One new worklog at that clock time and length. Billable is left to the work item's own Tempo setting.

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
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ZSHRC = Path.home() / ".zshrc"
SITE_RE = re.compile(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}")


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
        self._items, self._me = {}, None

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
        return self._items[k]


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
    elif not add(jira, tempo, args.date, args.start, args.minutes, args.key, args.description):
        sys.exit(3)


if __name__ == "__main__":
    main()
