#!/usr/bin/env python3
"""How many hours did each project get, measured from Claude session logs.

This is a PROXY for a timesheet, not a measurement of the working day. Read the
"What this number is and is not" section of the morning-fairy SKILL.md section "Timesheet hours (optional)"
before putting a figure from here in front of anyone.

The method, in one paragraph: every session transcript under ~/.claude/projects
carries a timestamp on each message. Consecutive messages less than --gap minutes
apart are treated as one continuous stretch of work; a longer gap ends the stretch
and the idle time is not counted. Each session is attributed to a client by its
working directory (clients.json). Stretches are then UNIONED per client per day,
so two sessions running side by side on the same client count once, not twice.
Sessions started by a scheduled task are excluded: nobody was at the keyboard.

Usage:
  python3 -I measure_session_hours.py --start 2026-11-09 --end 2026-11-13
  python3 -I measure_session_hours.py --start 2026-11-12 --client acme --json
  python3 -I measure_session_hours.py --start 2026-11-09 --meetings meetings.json

--activity takes [{"client": "acme", "kind": "slack"|"email"|"gmail"|"browser", "key": optional, "at": "...", "end": optional, "title": channel,
subject or site}] (browser_activity.py writes the browser part) and, with --spans, lists them as stretches that start
left out. They never change the per-client totals: what she sent is evidence of work, the minutes around it a guess.

--meetings takes [{"client": "acme", "start": "2026-11-12T16:00", "end": "...Z or local", "title": optional}]
and unions those intervals in too, so a meeting attended with no session open still
counts. The brief already fetches the calendar; pass what it found. An entry with
"away": true (an out-of-office block) is not counted; it only cuts the quiet stretches
that --spans lists.
"""

import argparse
import datetime as dt
import glob
import json
import os
import sys

DEFAULT_PROJECTS = os.path.expanduser("~/.claude/projects")
HERE = os.path.dirname(os.path.abspath(__file__))
# clients.json lives in the data folder so a plugin update keeps it; one still beside this file (before 1.17.0) is
# read only when the data folder has none.
_HOME_MAP = os.path.join(os.environ.get("MORNING_FAIRY_HOME") or os.path.expanduser("~/.morning-fairy"), "clients.json")
_OLD_MAP = os.path.join(HERE, "clients.json")
DEFAULT_MAP = _OLD_MAP if os.path.exists(_OLD_MAP) and not os.path.exists(_HOME_MAP) else _HOME_MAP
EXAMPLE_MAP = os.path.join(HERE, "clients.example.json")


def load_clients(path):
    """Read the project map. Absent is a clear error, never a silent empty map.

    Shipping a filled-in clients.json would put someone else's project names in
    your timesheet, so the repo carries clients.example.json and you copy it.
    """
    try:
        with open(path) as fh:
            return json.load(fh)["clients"]
    except FileNotFoundError:
        raise SystemExit(
            "No project map at %s.\n"
            "This step is opt-in: copy the example and edit it for your own work --\n"
            "    cp %s %s\n"
            "Until then the hours step does not run." % (path, EXAMPLE_MAP, DEFAULT_MAP)
        )


def classify(cwd, clients, first_text=""):
    """Which client a session's hours belong to.

    The morning brief's own header is checked FIRST, because the folder lies: a
    brief headed "Admin (internal)" is routinely opened in whichever repo
    happens to be to hand, and the directory would then bill internal work to
    that client. Where no header says otherwise, fall back to the directory.
    First matching pattern wins in both passes; no match is 'unattributed'.
    """
    head = (first_text or "")[:400].lower()
    if "morning brief tasks for" in head:
        for c in clients:
            for label in c.get("labels", []):
                if label.lower() in head:
                    return c["name"]
    if not cwd:
        return "unattributed"
    low = cwd.lower()
    for c in clients:
        for pat in c["patterns"]:
            if pat.lower() in low:
                return c["name"]
    return "unattributed"


def first_user_text(obj):
    msg = obj.get("message") or {}
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def read_session(path):
    """-> (cwd, first user message text, sorted [(timestamp, words you typed in it, 0 when it is not yours)])."""
    cwd = None
    first = None
    stamps = []
    with open(path, errors="ignore") as fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except (ValueError, TypeError):
                continue
            if cwd is None:
                cwd = obj.get("cwd")
            if first is None and obj.get("type") == "user":
                text = first_user_text(obj)
                if text:
                    first = text
            ts = obj.get("timestamp")
            if ts:
                try:
                    when = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
                except ValueError:
                    continue
                stamps.append((when, typed_words(obj)))
    stamps.sort(key=lambda r: r[0])
    return cwd, (first or ""), stamps


NOTICE_PREFIXES = (
    "<system-reminder", "<task-notification", "<cross-session-message",
    "<side-sessions-event", "<local-command", "<command-name", "<command-message",
    "<scheduled-task", "<ci-monitor-event", "<pasted_content",
)


def is_typed_by_her(obj):
    """True when this user message carries text SHE wrote.

    A user-role message is often not a person: tool results, harness notices and
    automated events all arrive this way. Used to drop stretches
    where an agent ran on alone with nobody at the keyboard (the default; --include-unattended keeps them).
    """
    if obj.get("type") != "user":
        return False
    # Not her either: a loaded skill or a /loop's repeated prompt (isMeta), and the summary that carries
    # a session over a context refresh (isCompactSummary).
    if obj.get("isMeta") or obj.get("isCompactSummary"):
        return False
    msg = obj.get("message") or {}
    content = msg.get("content")
    parts = ([content] if isinstance(content, str)
             else [p.get("text", "") for p in content
                   if isinstance(p, dict) and p.get("type") == "text"]
             if isinstance(content, list) else [])
    return any(t.strip() and not t.strip().startswith(NOTICE_PREFIXES) for t in parts)


def typed_words(obj):
    """How many words you typed in this message: 0 when it is not yours (is_typed_by_her). Pasted text counts as yours."""
    if not is_typed_by_her(obj):
        return 0
    content = (obj.get("message") or {}).get("content")
    parts = ([content] if isinstance(content, str)
             else [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
             if isinstance(content, list) else [])
    return max(1, sum(len(t.split()) for t in parts if not t.strip().startswith(NOTICE_PREFIXES)))


def is_scheduled(first_text):
    """A run nobody was at the keyboard for.

    Match the tag ANYWHERE in the first user message, not just at the start:
    a system-reminder is routinely prepended, which defeats a startswith test.
    """
    return "<scheduled-task" in first_text


def split_at_midnight(start, end):
    """Yield (date, seconds) so a stretch crossing midnight lands on both days."""
    while start < end:
        midnight = dt.datetime.combine(
            start.date() + dt.timedelta(days=1), dt.time.min, tzinfo=start.tzinfo
        )
        stop = min(end, midnight)
        yield start.date(), (stop - start).total_seconds()
        start = stop


def union(intervals):
    """Merge overlapping or touching (start, end) pairs."""
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def collect(projects_dir, clients, gap_minutes, require_typed=False):
    """-> {client: [(start, end), ...]} of raw, unmerged active stretches."""
    by_client = {}
    gap = dt.timedelta(minutes=gap_minutes)
    for path in glob.glob(os.path.join(projects_dir, "*", "*.jsonl")):
        cwd, first, stamps = read_session(path)
        if len(stamps) < 2 or is_scheduled(first):
            continue
        name = classify(cwd, clients, first)
        bucket = by_client.setdefault(name, [])
        # Break the session into stretches first, so the typed check can judge a
        # whole stretch rather than a single pair of messages inside it.
        stretch = [stamps[0]]
        for row in stamps[1:]:
            if row[0] - stretch[-1][0] <= gap:
                stretch.append(row)
            else:
                _emit(bucket, stretch, require_typed)
                stretch = [row]
        _emit(bucket, stretch, require_typed)
    return by_client


def _emit(bucket, stretch, require_typed):
    if len(stretch) < 2:
        return
    if require_typed and not any(typed for _, typed in stretch):
        return
    bucket.append((stretch[0][0], stretch[-1][0]))


def _title(first_text, limit=60):
    """A short, plain name for a session: its first message without harness tags."""
    import re
    t = re.sub(r"<[^>]{1,80}>", " ", first_text or "")
    t = " ".join(t.split())
    return t[:limit].rstrip() + ("…" if len(t) > limit else "")


def stretches(projects_dir, clients, gap_minutes):
    """Every stretch of every session, kept or not: [(client, start, end, typed, title)]. typed is how many messages
    in it she typed; a stretch with none is an agent running alone. The timeline on the brief draws these (--spans)."""
    out = []
    gap = dt.timedelta(minutes=gap_minutes)
    for path in glob.glob(os.path.join(projects_dir, "*", "*.jsonl")):
        cwd, first, stamps = read_session(path)
        if len(stamps) < 2 or is_scheduled(first):
            continue
        name, title = classify(cwd, clients, first), _title(first)
        cur = [stamps[0]]
        for row in stamps[1:] + [None]:
            if row is not None and row[0] - cur[-1][0] <= gap:
                cur.append(row)
                continue
            if len(cur) >= 2:
                out.append((name, cur[0][0], cur[-1][0], sum(1 for _, t in cur if t), title))
            if row is not None:
                cur = [row]
    return out


QUIET_CAP = 180  # minutes: a longer silence before a reply is a night or a day off, not reading
QUIET_MIN = 5    # minutes: a quiet piece shorter than this after the cuts is not drawn


def quiet_windows(projects_dir, clients, gap_minutes, cap_minutes=QUIET_CAP):
    """The silences before your replies: in a session, each gap between stretches from your last typed message
    up to your next one, running back across stretches where only the agent ran, as long as no single gap is over
    cap_minutes (a night or a day off breaks the chain). Time you were most likely reading the agent's work or writing your
    answer somewhere else (the brief, a deck) before replying; each gap is its own piece so you can tick some and not others.
    [(client, start, end, words in the reply, title)]. An estimate: the brief draws these left out until you tick them."""
    out = []
    gap, cap = dt.timedelta(minutes=gap_minutes), dt.timedelta(minutes=cap_minutes)
    for path in glob.glob(os.path.join(projects_dir, "*", "*.jsonl")):
        cwd, first, stamps = read_session(path)
        if len(stamps) < 2 or is_scheduled(first):
            continue
        name, title = classify(cwd, clients, first), _title(first)
        groups, cur = [], [stamps[0]]
        for row in stamps[1:]:
            if row[0] - cur[-1][0] <= gap:
                cur.append(row)
            else:
                groups.append(cur)
                cur = [row]
        groups.append(cur)
        waiting = []  # the gaps since your last typed message, across stretches where only the agent ran
        for prev, nxt in zip(groups, groups[1:]):
            a, b = prev[-1][0], nxt[0][0]
            waiting = [] if b - a > cap else waiting + [(a, b)]
            words = next((w for _, w in nxt if w), 0)
            if words:
                out += [(name, x, y, words, title) for x, y in waiting]
                waiting = []
    return out


def _cut(a, b, holes):
    """[a, b) less every (start, end) in holes."""
    out = [(a, b)]
    for ha, hb in holes:
        out = [p for x, y in out for p in ((x, min(y, ha)), (max(x, hb), y)) if p[1] > p[0]]
    return out


def span_rows(projects_dir, clients, gap_minutes, lo, hi, meetings_path=None, include_unattended=False, activity_path=None,
              work_items=None):
    """{date: [stretch]} for --spans: each session stretch, each meeting and each quiet stretch before a reply, split at
    midnight, clipped to the window. A quiet stretch is cut wherever you were in a meeting, away (a meetings entry with
    "away": true, such as an out-of-office block, drawn nowhere) or typing in another session."""
    st = stretches(projects_dir, clients, gap_minutes)
    items = [(c, a, b, n, t, "session") for c, a, b, n, t in st]
    holes = [(a, b) for _, a, b, n, _ in st if n]
    if meetings_path:
        with open(meetings_path) as fh:
            for m in json.load(fh):
                a, b = dt.datetime.fromisoformat(m["start"]).astimezone(), dt.datetime.fromisoformat(m["end"]).astimezone()
                holes.append((a, b))
                if not m.get("away"):
                    items.append((m.get("client", "unattributed"), a, b, None, str(m.get("title") or "Meeting")[:60], "meeting"))
    if activity_path:
        for c, a, b, n, t, kind, key in activity_stretches(activity_path, gap_minutes, work_items):
            holes.append((a, b))  # busy in Slack, email or a page: not reading the session
            items.append((c, a, b, (n, key), t, kind))
    for c, a, b, n, t in quiet_windows(projects_dir, clients, gap_minutes):
        items += [(c, x, y, n, t, "quiet") for x, y in _cut(a, b, holes)]
    out = {}
    for c, a, b, n, t, kind in sorted(items, key=lambda x: x[1]):
        start = a
        for day, seconds in split_at_midnight(a, b):
            stop = start + dt.timedelta(seconds=seconds)
            if lo <= day <= hi and seconds >= (QUIET_MIN * 60 if kind == "quiet" else 60):
                row = {"client": c, "kind": kind, "start": start.strftime("%H:%M"),
                       "end": "24:00" if stop.time() == dt.time.min and stop.date() > day else stop.strftime("%H:%M"),
                       "minutes": round(seconds / 60), "title": t}
                if kind == "session":
                    row["typed"] = n
                    row["counted"] = bool(n) or include_unattended
                elif kind == "quiet":
                    row["words"] = n
                    row["counted"] = False
                elif kind in ACTIVITY_LEAD:
                    row["items"], key = n
                    if key:
                        row["key"] = key  # the work item its subject or channel names (clients.json work_items)
                    row["counted"] = True  # counted by default (browser visits are capped at 5 min each); untick on the page
                out.setdefault(str(day), []).append(row)
            start = stop
    return out


ACTIVITY_LEAD = {"slack": 5, "email": 10, "gmail": 3, "browser": 1}  # minutes before each item counted as working on it


def load_work_items(path):
    """clients.json "work_items" as a list ([] when none): each {"key", "client", "subjects": [...], "default": bool}."""
    try:
        with open(path) as fh:
            raw = json.load(fh).get("work_items") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [w for w in raw if isinstance(w, dict) and isinstance(w.get("key"), str) and w["key"]]


def conversation(name):
    """A Slack conversation name made comparable: "#emea-data" -> "emea-data"; "Group DM with A, B, C" or "dm: A, B" ->
    the set of people in it, lower case. Anything else, lower case as it is."""
    t = " ".join(str(name or "").lower().split())
    for lead in ("group dm with ", "dm with ", "group dm: ", "dm: "):
        if t.startswith(lead):
            return frozenset(p.strip() for p in t[len(lead):].split(",") if p.strip())
    return t.lstrip("#")


def same_conversation(title, channel):
    """True when a Slack item's conversation is this work item's channel. People sets match when the title holds exactly
    the channel's people, or those plus one more (you: Slack lists you in your own DMs), so a group of two people
    never matches a bigger group that contains them."""
    a, b = conversation(title), conversation(channel)
    if isinstance(a, frozenset) and isinstance(b, frozenset):
        return bool(b) and b <= a and len(a - b) <= 1
    return a == b and bool(a)


def match_work_item(text, client, work_items):
    """(client, key) for an activity item from its subject, channel or page title (1 Dec 2026). The longest of every
    work item's "subjects" found in the text wins, so "acme events" beats "acme"; a work item with a "client" then
    also names the client when the item had none. With no subject match, the client's "default" work item. (client, None)
    when nothing fits: the brief then places it by client alone, or leaves it out."""
    for w in work_items or []:  # a conversation named on a work item ("channels") wins over everything below
        if any(isinstance(c, str) and same_conversation(text, c) for c in w.get("channels") or []):
            return (client if client not in (None, "", "unattributed") else w.get("client") or client), w["key"]
    low = (text or "").lower()
    best = None
    if isinstance(conversation(text), frozenset):
        work_items = [w for w in work_items or [] if w.get("default")]  # a DM's title is people's names, not a subject
    for w in work_items or []:
        if client not in (None, "", "unattributed") and w.get("client") not in (None, client):
            continue
        for sub in w.get("subjects") or []:
            if isinstance(sub, str) and sub and sub.lower() in low and (best is None or len(sub) > best[0]):
                best = (len(sub), w)
    if best:
        w = best[1]
        return (client if client not in (None, "", "unattributed") else w.get("client") or client), w["key"]
    for w in work_items or []:
        if w.get("default") and w.get("client") == client and client not in (None, "", "unattributed"):
            return client, w["key"]
    return client, None


def activity_stretches(activity_path, gap_minutes, work_items=None):
    """Slack messages and emails she sent and pages she had open (1 Dec 2026), from --activity: a JSON list of
    {"client", "kind": "slack"|"email"|"browser", "at", optional "end", "title"}. Each item is the ACTIVITY_LEAD minutes
    before "at" (or "at" to "end" for a page visit); items of one client and kind under --gap apart join into one stretch.
    An item's own "key" wins; else match_work_item picks one from its title. Items join only with the same key.
    -> [(client, start, end, items, title, kind, key)]. Estimates: the brief draws them left out until she ticks them."""
    raw = []
    for path in ([activity_path] if isinstance(activity_path, str) else activity_path or []):
        try:
            with open(path) as fh:
                got = json.load(fh)
            raw += got if isinstance(got, list) else []
        except (OSError, ValueError) as err:
            print(f"measure: skipped activity file {path}: {err.__class__.__name__}", file=sys.stderr)
    gap = dt.timedelta(minutes=gap_minutes)
    groups, bad = {}, 0
    for x in raw:
        # One bad item (a Slack "1732962000.123" stamp, a missing field) is skipped, never the whole measure.
        try:
            kind = x.get("kind")
            if kind not in ACTIVITY_LEAD or not x.get("at"):
                continue
            at = dt.datetime.fromisoformat(str(x["at"])).astimezone()
            end = dt.datetime.fromisoformat(str(x["end"])).astimezone() if x.get("end") else at
        except (AttributeError, TypeError, ValueError):
            bad += 1
            continue
        a = min(at, end) - dt.timedelta(minutes=ACTIVITY_LEAD[kind])
        client, key = x.get("client") or "unattributed", x.get("key") if isinstance(x.get("key"), str) else None
        named = {w["key"]: w for w in work_items or []}
        if key and work_items and key not in named:
            key = None  # a key the run picked from a message's content must be one on the list
        if key and client == "unattributed" and named.get(key, {}).get("client"):
            client = named[key]["client"]
        if not key:
            client, key = match_work_item(x.get("title"), client, work_items)
        groups.setdefault((client or "unattributed", kind, key), []).append((min(at, end), a, max(at, end), str(x.get("title") or "")[:60]))
    if bad:
        print(f"measure: skipped {bad} activity item(s) with a time that is not an ISO date", file=sys.stderr)
    out = []
    for (client, kind, key), ivs in groups.items():
        ivs.sort()
        cur = None
        for raw, a, b, t in ivs:
            if cur and raw - cur[1] <= gap:  # the items themselves under --gap apart, not their lead-in minutes
                cur = [cur[0], max(cur[1], b), cur[2] + 1, cur[3] + ([t] if t and t not in cur[3] else [])]
            else:
                if cur:
                    out.append((client, cur[0], cur[1], cur[2], ", ".join(cur[3])[:60], kind, key))
                cur = [a, b, 1, [t] if t else []]
        if cur:
            out.append((client, cur[0], cur[1], cur[2], ", ".join(cur[3])[:60], kind, key))
    return out


def unmatched_slack(activity_paths, work_items, ignored=()):
    """Slack conversations in the activity file(s) that no work item's `channels` names and that are not in `ignored`
    (clients.json "slack_ignored", the chats you said are not work): [{"title", "messages", "first", "last"}], busiest
    first. The morning run looks at each and asks you which work item it is."""
    raw = []
    for path in ([activity_paths] if isinstance(activity_paths, str) else activity_paths or []):
        try:
            with open(path) as fh:
                got = json.load(fh)
            raw += got if isinstance(got, list) else []
        except (OSError, ValueError):
            continue
    named = [c for w in work_items or [] for c in w.get("channels") or [] if isinstance(c, str)]
    skip = [c for c in ignored or [] if isinstance(c, str)]
    out = {}
    for x in raw:
        if not isinstance(x, dict) or x.get("kind") != "slack" or not x.get("title"):
            continue
        t = str(x["title"])
        if any(same_conversation(t, c) for c in named + skip):
            continue
        r = out.setdefault(conversation(t), {"title": t, "messages": 0, "first": str(x.get("at") or ""), "last": ""})
        r["messages"] += 1
        at = str(x.get("at") or "")
        r["first"], r["last"] = min(r["first"] or at, at), max(r["last"], at)
    return sorted(out.values(), key=lambda r: -r["messages"])


def add_meetings(by_client, meetings_path):
    with open(meetings_path) as fh:
        for m in json.load(fh):
            if m.get("away"):
                continue  # an out-of-office block only cuts quiet stretches (span_rows); it is not time worked
            start = dt.datetime.fromisoformat(m["start"]).astimezone()
            end = dt.datetime.fromisoformat(m["end"]).astimezone()
            by_client.setdefault(m.get("client", "unattributed"), []).append((start, end))


def daily_hours(intervals, lo, hi):
    """Union, then split across dates, clipped to [lo, hi] inclusive of both days."""
    out = {}
    for start, end in union(intervals):
        for date, seconds in split_at_midnight(start, end):
            if lo <= date <= hi:
                out[date] = out.get(date, 0.0) + seconds / 3600.0
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="first day, YYYY-MM-DD (local)")
    ap.add_argument("--end", help="last day, YYYY-MM-DD (local); defaults to --start")
    ap.add_argument("--gap", type=float, default=15.0,
                    help="minutes of silence that end a stretch (default 15)")
    ap.add_argument("--client", help="report only this client")
    ap.add_argument("--projects-dir", default=DEFAULT_PROJECTS)
    ap.add_argument("--clients", default=DEFAULT_MAP, help="path to clients.json")
    ap.add_argument("--meetings", help="JSON list of calendar meetings to union in")
    ap.add_argument("--activity", action="append", help="(may be given more than once) "
                    "JSON list of Slack messages and emails she sent and pages she had open "
                                       "(see activity_stretches); with --spans, drawn as blocks she ticks in, never counted here")
    ap.add_argument("--require-typed", action="store_true",
                    help="the default since 1.10.0 (kept so older commands still run): a stretch "
                         "counts only if it holds a message she typed, so agent runs nobody "
                         "was present for are dropped.")
    ap.add_argument("--include-unattended", action="store_true",
                    help="also count stretches with no message she typed (the count before "
                         "1.10.0); use it to see how much a day leans on agents running alone.")
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--unmatched-slack", action="store_true",
                    help="with --activity: print only the Slack conversations no work item's `channels` names and "
                         "clients.json `slack_ignored` does not skip, as JSON, and stop")
    ap.add_argument("--spans", action="store_true",
                    help="with --json, also list every stretch per day (times, client, how many messages she typed, "
                         "whether it counts, the session's name) and each meeting: the brief's Hours timeline draws them")
    args = ap.parse_args(argv)
    if args.unmatched_slack:
        try:
            with open(args.clients) as fh:
                cfg = json.load(fh)
            ignored = list(cfg.get("slack_ignored") or []) + [r.get("channel") for r in cfg.get("read_each_message") or []
                                                              if isinstance(r, dict)]  # those are settled too
        except (OSError, ValueError, AttributeError):
            ignored = []
        json.dump(unmatched_slack(args.activity, load_work_items(args.clients), ignored), sys.stdout, indent=1)
        print()
        return 0

    lo = dt.date.fromisoformat(args.start)
    hi = dt.date.fromisoformat(args.end) if args.end else lo
    if hi < lo:
        ap.error("--end is before --start")

    clients = load_clients(args.clients)
    by_client = collect(args.projects_dir, clients, args.gap, not args.include_unattended)
    if args.meetings:
        add_meetings(by_client, args.meetings)

    result = {}
    for name, intervals in by_client.items():
        if args.client and name != args.client:
            continue
        per_day = daily_hours(intervals, lo, hi)
        if per_day:
            result[name] = per_day

    # Wall clock: the union across ALL clients. Per-client figures summed can
    # exceed it, because two clients worked at once count once here and twice there.
    everything = [iv for name, ivs in by_client.items()
                  if not args.client or name == args.client
                  for iv in ivs]
    wall = daily_hours(everything, lo, hi)

    days = sorted({d for per_day in result.values() for d in per_day} | set(wall))

    if args.as_json:
        payload = {
            "window": {"start": str(lo), "end": str(hi), "gap_minutes": args.gap},
            "by_client": {n: {str(d): round(h, 2) for d, h in sorted(pd.items())}
                          for n, pd in sorted(result.items())},
            "wall_clock": {str(d): round(h, 2) for d, h in sorted(wall.items())},
            **({"spans": span_rows(args.projects_dir, clients, args.gap, lo, hi, args.meetings, args.include_unattended, args.activity,
                                         load_work_items(args.clients))}
               if args.spans else {}),
            "caveat": "Proxy for a timesheet, not a measurement of the working day. "
                      "See 'Timesheet hours' in the morning-fairy skill.",
        }
        json.dump(payload, sys.stdout, indent=2)
        print()
        return 0

    names = sorted(result)
    width = max([len("day")] + [len(n) for n in names]) if names else 3
    header = "  ".join(["day       "] + [n.rjust(max(6, len(n))) for n in names] + ["  wall"])
    print(header)
    print("-" * len(header))
    for d in days:
        row = [d.strftime("%a %d %b")]
        for n in names:
            row.append(("%.1f" % result[n].get(d, 0.0)).rjust(max(6, len(n))))
        row.append(("%.1f" % wall.get(d, 0.0)).rjust(6))
        print("  ".join(row))
    print("-" * len(header))
    totals = ["total     "]
    for n in names:
        totals.append(("%.1f" % sum(result[n].values())).rjust(max(6, len(n))))
    totals.append(("%.1f" % sum(wall.values())).rjust(6))
    print("  ".join(totals))
    print()
    print("Hours any session for that client was active, overlaps merged, scheduled")
    print("runs excluded, gaps over %g min dropped. A proxy, not your working day:" % args.gap)
    print("off-keyboard work is missing, and a meeting with a session left open is in.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
