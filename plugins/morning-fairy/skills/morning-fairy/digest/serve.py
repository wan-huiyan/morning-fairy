#!/usr/bin/env python3
"""A tiny local helper for the morning brief: serves the newest brief from the Desktop and saves Done taps to
~/.morning-fairy/runs/done.jsonl and notes to runs/notes.jsonl (MORNING_FAIRY_HOME overrides the folder).

127.0.0.1 only, port 8765. POST /fill-hours {"date"} opens an attended Claude Code session (macOS: the desktop app, else Terminal) that fills
that day's Tempo hours (POST /log-hours logs the rows approved on the Hours tab, checked against that day's saved brief, the same way): the prompt is fill_hours_prompt.txt beside this file, filled from the "fill_tempo" block of
clients.json in ~/.morning-fairy (no block, no route); the page only sends a date. POST /start-quests {"date", "ids"}
opens one such session per project for the quests picked on the Quests board, rebuilt from that day's saved brief;
it needs start.json in ~/.morning-fairy. Sessions start in your own default permission mode. Writes those two files, and look.json
in the same folder (beside runs/) when the brief saves a new look, after which it rebuilds today's brief with the
builder beside this file. Python standard library only.
Start it with: python3 -I serve.py   (the launcher script does this when it is not already running)
Tests may point it elsewhere with BRIEF_DIGEST_DIR and BRIEF_DESKTOP_DIR.
"""
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlsplit

HOST, PORT = "127.0.0.1", 8765
# Data lives outside the skill folder, so a plugin update (a new versioned folder) does not leave the history behind.
DIGEST = Path(os.environ.get("BRIEF_DIGEST_DIR") or os.environ.get("MORNING_FAIRY_HOME") or Path.home() / ".morning-fairy")
DESKTOP = Path(os.environ.get("BRIEF_DESKTOP_DIR") or Path.home() / "Desktop")
PATTERN = "* Morning brief and Jira digest.html"
ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
MAX_BODY = 4096
NOTE_MAX = 1000  # characters in one note for Claude (POST /note)
START_MAX_BODY = 65536  # /start-quests: up to 20 quest ids with their wording (and notes, up to 2000 characters each)
CODE = Path(__file__).resolve().parent  # the builder and the bundled fanfan icons always come from beside this file
# Your own settings (clients.json, start.json) live in the data folder, so a plugin update, which installs a new versioned
# folder, keeps them. A file still beside the code from before 1.17.0 is read only when the data folder has none.
SETTINGS = Path(os.environ.get("MORNING_FAIRY_HOME") or Path.home() / ".morning-fairy")


def config_path(name):
    home, old = SETTINGS / name, CODE / name
    return old if old.exists() and not home.exists() else home


# the animals a look.json may name (the builder draws one fixed style since 1.18.0; the name is still checked)
FF_ANIMALS = ("cat", "dog", "lop", "bunny")
# look.json: every key required except "places", nothing else allowed (the builder is more forgiving; this is the one place that writes it).
# "places" is no longer chosen: an older page may still send it (checked, then ignored); what gets written always lists all six.
LOOK_ONE = {"mascot": ("ticket", "nib", "pip", "clawd", "fanfan"), "animal": FF_ANIMALS, "line": ("thin", "thick"), "eyes": ("dots", "shiny")}
LOOK_MANY = {"places": ("tabs", "quests", "toolbar", "done", "empty", "favicon"), "moves": ("wake", "sleep", "bounce", "blush", "trick")}
LOOK_LOCK = threading.Lock()  # one save-and-rebuild at a time
# /fill-hours: the page sends a date and nothing else; the prompt is this fixed file with the config and the date filled in
FILL_PROMPT = CODE / "fill_hours_prompt.txt"
LOG_PROMPT = CODE / "log_hours_prompt.txt"  # Approve and log: the rows approved on the page, logged with no second OK
LOG_API_PROMPT = CODE / "log_hours_api_prompt.txt"  # the same through Tempo's API (tempo_day.py), when fill_tempo.tempo_api is set
TEMPO_DAY = CODE / "tempo_day.py"
FILL_CONFIG = config_path("clients.json")  # its "fill_tempo" block: tempo_url (required), work_items, folder
FILL_DAYS = 14  # how far back a day may be filled
FILL_GAP = 20  # seconds: a double tap opens one session, not two
FILL_LOCK = threading.Lock()
_fill_last = [None]  # time.monotonic() of the last launch; None until the first
# /start-quests: the page sends a date and quest ids; the prompt is rebuilt here from runs/content-<date>.json
START_CONFIG = config_path("start.json")  # {"root": "~/Documents"}: Start is off without it; the builder reads the same file
START_IDS, START_NOTE = 20, 2000
START_PER_MIN = 8  # sessions opened in any 60 seconds
START_LOCK = threading.Lock()
_start_seen = {}  # (date, ids) -> time.monotonic() of its launch
_start_times = []


def briefs():
    """Saved briefs, newest first by the date their name starts with (then file time), so re-saving an old one never
    makes it the page that / opens."""
    try:
        found = [p for p in DESKTOP.iterdir() if p.is_file() and fnmatch.fnmatchcase(p.name, PATTERN)]
    except OSError:
        return []
    def key(p):
        m = re.match(r"(\d{4}-\d{2}-\d{2}) ", p.name)
        try:
            t = p.stat().st_mtime
        except OSError:
            t = 0
        return (m.group(1) if m else "", t)
    return sorted(found, key=key, reverse=True)


def back_pill(name, newest=None):
    """A small fixed link on a past brief opened from the time machine: which morning this is, and the way back. With the
    newest brief's name, the time machine inside the page also gets it (build_digest.TM_PAST_JS): that day's "Today" chip
    and card are relabelled with its date, and a chip and a button lead to the newest brief."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2}) ", name)
    try:
        when = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%A %-d %b") if m else "an earlier morning"
    except ValueError:
        when = "an earlier morning"
    return ('<a href="/" id="tm-back" style="position:fixed;z-index:2147483000;left:50%;bottom:calc(86px + env(safe-area-inset-bottom,0px));'
            'transform:translateX(-50%);display:inline-flex;align-items:center;gap:10px;padding:10px 16px;border-radius:999px;'
            'background:#15161a;color:#fff;font:600 14px/1.2 system-ui,-apple-system,sans-serif;text-decoration:none;'
            'box-shadow:0 10px 30px rgba(0,0,0,.35);white-space:nowrap">'
            '<span style="opacity:.75;font-weight:500">Time machine: ' + when + '</span>'
            '<span style="padding:5px 11px;border-radius:999px;background:#fff;color:#15161a">Back to today</span></a>'
            + (tm_past_script(newest) if newest else ""))


def tm_past_script(newest):
    """The script that gives an earlier brief's time machine the way to the newest one (old pages too: it reads their markup)."""
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))  # -I leaves this folder off the path
    import build_digest
    is_today = newest.startswith(datetime.now().strftime("%Y-%m-%d") + " ")
    args = json.dumps("/brief/" + quote(newest)) + ", " + ("true" if is_today else "false")
    return "<script>(" + build_digest.TM_PAST_JS + ")(" + args.replace("</", "<\\/") + ");</script>"


def _text(v, limit):
    return isinstance(v, str) and len(v) <= limit


def clean_look(r):
    """The look as look.json stores it, or None when anything is missing, unknown or the wrong type."""
    if not isinstance(r, dict) or not (set(LOOK_ONE) | {"moves"}) <= set(r) <= set(LOOK_ONE) | set(LOOK_MANY):
        return None
    for k, allowed in LOOK_ONE.items():
        if not isinstance(r[k], str) or r[k] not in allowed:
            return None
    for k, allowed in LOOK_MANY.items():
        if k not in r:
            continue
        v = r[k]
        if not isinstance(v, list) or len(v) != len(set(v)) or not all(isinstance(x, str) and x in allowed for x in v):
            return None
    return {**{k: r[k] for k in LOOK_ONE}, "places": list(LOOK_MANY["places"]),
            "moves": [x for x in LOOK_MANY["moves"] if x in r["moves"]]}


def write_look(look):
    """Write look.json beside runs/ (a temp file of its own swapped in, so a crash never leaves half a file). Returns its
    path. The data folder may not exist yet: a look can be saved before the first morning run."""
    DIGEST.mkdir(parents=True, exist_ok=True)
    path = DIGEST / "look.json"
    fd, tmp = tempfile.mkstemp(prefix=".look.json.", suffix=".tmp", dir=DIGEST)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(look, indent=1) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def rebuild_today(path):
    """Rebuild TODAY's brief from runs/content-<today>.json with the same logs as the morning run and the look at path.
    Returns whether a brief was rebuilt (False: no content for today yet, so the look arrives with tomorrow's brief)."""
    today = datetime.now().strftime("%Y-%m-%d")
    runs = DIGEST / "runs"
    content = runs / f"content-{today}.json"
    if not content.is_file():
        return False
    out = DESKTOP / f"{today} Morning brief and Jira digest.html"
    cmd = [sys.executable, "-I", str(CODE / "build_digest.py"), str(content), str(out),
           "--log", str(runs / "streak.jsonl"), "--admin-log", str(runs / "admin.jsonl"), "--look", str(path)]
    done = subprocess.run(cmd, capture_output=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError("the builder failed: " + done.stderr.decode("utf-8", "replace")[-400:])
    return True



def fill_config():
    """The "fill_tempo" block of clients.json, or None (no file, no block, or no tempo_url): then /fill-hours is off."""
    try:
        f = json.loads(FILL_CONFIG.read_text(encoding="utf-8")).get("fill_tempo")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(f, dict) or not isinstance(f.get("tempo_url"), str) or not f["tempo_url"].strip():
        return None
    return f


def fill_template(cfg):
    """The prompt as one line with the config filled in and {date} and {day} left; the builder's fill_prompt_template
    does the same for the page (a test compares the two)."""
    t = FILL_PROMPT.read_text(encoding="utf-8")
    items = cfg.get("work_items")
    val = {"hours_md": str(CODE.parent / "references" / "hours.md"), "measure": str(CODE / "measure_session_hours.py"),
           "tempo_url": cfg["tempo_url"].strip(), "work_items": items if isinstance(items, str) else ""}
    t = re.sub(r"\{(hours_md|measure|tempo_url|work_items)\}", lambda m: val[m.group(1)], t)
    return " ".join(t.split())


def fill_date(s, today=None):
    """A YYYY-MM-DD from the page, as a date: today or up to FILL_DAYS back, else None."""
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return None
    try:
        d = date.fromisoformat(s)
    except ValueError:
        return None
    today = today or date.today()
    return d if timedelta(0) <= today - d <= timedelta(days=FILL_DAYS) else None


def fill_prompt(d, cfg):
    """The prompt for one day, on one line (Terminal types it as a single command)."""
    return fill_template(cfg).replace("{date}", d.isoformat()).replace("{day}", f"{d:%A} {d.day} {d:%B %Y}")


def fill_folder(cfg):
    """Where the session opens: the config's "folder" when it is a folder, else your home folder."""
    f = cfg.get("folder")
    if isinstance(f, str) and f.strip():
        p = Path(f.strip()).expanduser()
        if p.is_dir():
            return p
    return Path.home()


def start_root():
    """The folder sessions may open under, from start.json's "root" (a real folder), or None when Start is not set up."""
    try:
        root = json.loads(START_CONFIG.read_text(encoding="utf-8")).get("root")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(root, str) or not root.strip():
        return None
    p = Path(os.path.realpath(os.path.expanduser(root.strip())))
    return p if p.is_dir() else None


CLAUDE_APP = Path("/Applications/Claude.app")
APP_PROMPT_MAX = 12000  # the app keeps about 14,000 characters of a link's prompt; a longer one goes through a file


def open_in():
    """Where buttons start sessions: "app" (a new Code session in the Claude desktop app) or "terminal". start.json's
    "open_in" decides; without it, the app when it is installed, else Terminal."""
    try:
        choice = json.loads(START_CONFIG.read_text(encoding="utf-8")).get("open_in")
    except (OSError, ValueError, AttributeError):
        choice = None
    if choice in ("app", "terminal"):
        return choice
    return "app" if CLAUDE_APP.is_dir() else "terminal"


def _prompt_file(box, prompt, prefix="prompt-", keep=600):
    """Write the prompt to a private file in box (mode 600, folder 700) and return its path. Files with the same prefix
    older than `keep` seconds are swept first: leftovers from a launch whose session never read them."""
    box.mkdir(parents=True, exist_ok=True)
    os.chmod(box, 0o700)
    for old in box.glob(prefix + "*.txt"):
        try:
            if time.time() - old.stat().st_mtime > keep:
                old.unlink()
        except OSError:
            pass
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=".txt", dir=str(box))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as fh:
            fh.write(prompt)
    except (OSError, ValueError):
        Path(path).unlink(missing_ok=True)
        raise OSError("could not write the prompt")
    return path


def launch_app(where, prompt):
    """Open a new Code session in the Claude desktop app, in folder `where`, with the prompt typed into its box (the
    app does not send it: you press Enter). It runs `open claude://code/new?q=…&folder=…`. A prompt longer than
    APP_PROMPT_MAX goes through a private file the session is asked to read. The session uses the app's own default
    model and permission mode, and has Claude in Chrome whenever the app has it on."""
    q, path = prompt, None
    if len(prompt) > APP_PROMPT_MAX:
        path = _prompt_file(DIGEST / "runs" / "launch", prompt, prefix="task-", keep=86400)  # you may send it later
        q = f"Read the task in {path} and follow it. Delete that file once you have read it."
    pairs = [(k, v.encode("utf-8", "replace").decode("utf-8")) for k, v in (("q", q), ("folder", str(where)))]
    link = "claude://code/new?" + urlencode(pairs, quote_via=quote)  # "replace": a stray surrogate from mail never crashes it
    try:
        subprocess.run(["/usr/bin/open", link], check=True, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise  # the app may well have opened and still needs the file
    except (OSError, subprocess.SubprocessError):
        if path:
            Path(path).unlink(missing_ok=True)
        raise


def launch_claude(folder, prompt, chrome=False, model=None):
    """Start a Claude Code session on the prompt in folder: in the Claude desktop app (launch_app) when open_in() says
    "app", else in a Terminal window (macOS) running Claude Code on the prompt in folder. The folder must sit inside start.json's
    root (your home folder when there is none); anything else, or a missing folder, opens in your home folder. The prompt
    goes through a private file that the new shell reads once and deletes, so newlines and quotes reach Claude as written.
    `claude` starts in your own default permission mode. chrome=True adds --chrome, which a terminal session needs to reach
    the Claude in Chrome extension (without it the session has no Chrome tools at all). Only Fill Tempo asks for it: Start
    sessions can come from mail, chat or web finds, so they do not get your signed-in Chrome. model, when given, is passed
    as --model (an alias such as "sonnet"). Both apply to Terminal only. Tests replace this."""
    where = Path(os.path.realpath(os.path.expanduser(str(folder)))) if folder else Path.home()
    root = start_root() or Path(os.path.realpath(Path.home()))
    if not where.is_dir() or not (where == root or root in where.parents):
        where = Path.home()
    if open_in() == "app":
        return launch_app(where, prompt)  # chrome and model are the app's own settings there
    path = _prompt_file(DIGEST / "runs" / "launch", prompt)
    q = shlex.quote(path)
    cmd = f'cd {shlex.quote(str(where))} && p="$(cat {q})" && rm -f {q} && claude{" --chrome" if chrome else ""}{" --model " + shlex.quote(model) if model else ""} "$p"'
    script = 'tell application "Terminal"\nactivate\ndo script "' + cmd.replace("\\", "\\\\").replace('"', '\\"') + '"\nend tell'
    try:
        subprocess.run(["osascript", "-e", script], check=True, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise  # Terminal may well have opened and still needs the file
    except (OSError, subprocess.SubprocessError):
        Path(path).unlink(missing_ok=True)
        raise


def log_request(r, today=None):
    """(brief date, day, rows) from a /log-hours body, or None when anything is off. The rows are checked against the
    brief itself in log_prompt; here only their shape."""
    if not isinstance(r, dict):
        return None
    brief, day, rows = fill_date(r.get("brief"), today), fill_date(r.get("day"), today), r.get("rows")
    if brief is None or day is None or day > brief or not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        return None
    if not all(isinstance(x, dict) and set(x) <= {"i", "minutes", "desc", "key"} for x in rows):
        return None
    return brief, day, rows


HOST_RE = re.compile(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}")


def tempo_api(cfg):
    """The "tempo_api" block of fill_tempo as {site, host, python}, or None: then Approve and log uses the browser.
    jira_site (required) is your Jira site; host is Tempo's API host (api.eu.tempo.io for EU-hosted Tempo); python is the
    interpreter the session runs tempo_day.py with (a path, for a company proxy that only the system Python trusts)."""
    t = cfg.get("tempo_api") if isinstance(cfg, dict) else None
    if not isinstance(t, dict):
        return None
    site, host, py = t.get("jira_site"), t.get("host", "api.tempo.io"), t.get("python", "python3")
    if not all(isinstance(x, str) for x in (site, host, py)) or not HOST_RE.fullmatch(site.strip().lower()) \
            or not HOST_RE.fullmatch(host.strip().lower()) or not re.fullmatch(r"[\w./~-]+", py.strip()):
        return None
    return {"site": site.strip().lower(), "host": host.strip().lower(), "python": py.strip()}


def log_prompt(brief, day, rows, cfg):
    """The logging session's prompt for the rows the brief of `brief` proposes for `day` (build_digest.log_rows checks
    them: work item, project and billable come from the brief, or from clients.json work_items for a picked key). One line, as Terminal types it."""
    content = DIGEST / "runs" / f"content-{brief.isoformat()}.json"
    if not content.is_file():
        raise FileNotFoundError(content)
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))  # -I leaves this folder off the path
    import build_digest
    ok = build_digest.log_rows(json.loads(content.read_text(encoding="utf-8")), day.isoformat(), rows)
    api = tempo_api(cfg)
    lines = []
    for n, (e, m, desc) in enumerate(ok, 1):
        if api:  # the session passes it to a shell command in single quotes: nothing inside may end them or expand
            desc = " ".join(re.sub(r"[$`\\]", "", desc.replace('"', "\u2019").replace("'", "\u2019")).split()) or "Work"
        start = e.get("start") if isinstance(e.get("start"), str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", e["start"]) else None
        lines.append(f'{n}) {e["project"]}, work item {e.get("key") or "(none: stop and ask me)"}, {m // 60}h{m % 60:02d}, '
                     f'{"starting at " + start + " (a calendar meeting: log it at that time), " if start else ""}'
                     f'{"billable" if e.get("billable") else "non-billable"}, description '
                     + (f"'{desc}'" if api else f'"{desc.replace(chr(34), chr(39))}"'))
    tempo = api and " ".join([shlex.quote(os.path.expanduser(api["python"])), "-I", shlex.quote(str(TEMPO_DAY)),
                              "--site", api["site"], "--tempo-host", api["host"]])
    val = {"hours_md": str(CODE.parent / "references" / "hours.md"), "tempo_url": cfg["tempo_url"].strip(), "tempo": tempo or ""}
    t = re.sub(r"\{(hours_md|tempo_url|tempo)\}", lambda m: val[m.group(1)],
               (LOG_API_PROMPT if api else LOG_PROMPT).read_text(encoding="utf-8"))
    t = " ".join(t.split())
    return (t.replace("{rows}", "; ".join(lines) + ".").replace("{date}", day.isoformat())
            .replace("{day}", f"{day:%A} {day.day} {day:%B %Y}").replace("{time}", datetime.now().strftime("%H:%M")))


def launch_fill(prompt, folder):
    """The Fill Tempo session, in the configured folder. Tests replace this."""
    launch_claude(folder, prompt, chrome=True)  # it reads the Tempo page in your Chrome


LOG_MODEL = "sonnet"  # the hours are already decided on the page, so typing them in needs no top model


def launch_log(prompt, folder, chrome=True):
    """The Approve and log session: the same folder as Fill Tempo, on Sonnet, since it only types in rows the page
    already settled (Fill Tempo stays on your default model: it measures and proposes). With Chrome, unless it logs
    through Tempo's API (fill_tempo.tempo_api). Tests replace this."""
    launch_claude(folder, prompt, chrome=chrome, model=LOG_MODEL)


def start_request(r, today=None):
    """(date, ids, notes, asks) from a /start-quests body, or None when anything is off."""
    if not isinstance(r, dict):
        return None
    d, ids, notes = fill_date(r.get("date"), today), r.get("ids"), r.get("notes") or {}
    if d is None or not isinstance(ids, list) or not 1 <= len(ids) <= START_IDS:
        return None
    if not all(isinstance(i, str) and 0 < len(i) <= 200 for i in ids):
        return None
    if not isinstance(notes, dict) or not all(k in ids and isinstance(v, str) and len(v) <= START_NOTE for k, v in notes.items()):
        return None
    asks = r.get("asks") or {}
    if not isinstance(asks, dict) or not all(k in ids and isinstance(v, str) and len(v) <= 1000 for k, v in asks.items()):
        return None
    return d, list(dict.fromkeys(ids)), notes, asks


def start_jobs(d, ids, notes, asks=None):
    """[(project, folder, prompt)] from that day's saved brief, built by the builder's own start_prompts."""
    content = DIGEST / "runs" / f"content-{d.isoformat()}.json"
    if not content.is_file():
        raise FileNotFoundError(content)
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))  # -I leaves this folder off the path
    import build_digest
    return build_digest.start_prompts(json.loads(content.read_text(encoding="utf-8")), ids, notes, asks)


class Handler(BaseHTTPRequestHandler):
    server_version = "BriefHelper"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # nothing is logged to disk or anywhere else
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=()):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _host_ok(self):
        return self.headers.get("Host", "") in HOSTS

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden")
        path = urlsplit(self.path).path
        if path == "/health":
            return self._send(200, "ok")
        if path == "/":
            found = briefs()
            if not found:
                return self._send(404, "no brief on the Desktop yet")
            return self._send(302, "", extra=[("Location", "/brief/" + quote(found[0].name))])
        if path.startswith("/brief/"):
            name = unquote(path[len("/brief/"):])
            if not name or "/" in name or "\\" in name or ".." in name or "\0" in name:
                return self._send(400, "bad name")
            if not fnmatch.fnmatchcase(name, PATTERN):
                return self._send(404, "not found")
            f = DESKTOP / name
            if not f.is_file():
                return self._send(404, "not found")
            body = f.read_bytes()
            newest = briefs()
            if newest and newest[0].name != name:  # an earlier morning: add the way back to today
                pill = back_pill(name, newest[0].name).encode("utf-8")
                i = body.rfind(b"</body>")
                body = body[:i] + pill + body[i:] if i >= 0 else body + pill
            # never inside another site's frame: a page there could steer a click onto Done or "Save my fairy"
            return self._send(200, body, "text/html; charset=utf-8",
                              extra=[("X-Frame-Options", "DENY"), ("Content-Security-Policy", "frame-ancestors 'none'")])
        return self._send(404, "not found")

    do_HEAD = do_GET

    def do_POST(self):
        self.close_connection = True  # a refused body is never read, so the connection is not reused
        route = urlsplit(self.path).path
        if route not in ("/done", "/note", "/look", "/fill-hours", "/start-quests", "/log-hours"):
            return self._send(404, "not found")
        if self.headers.get("Origin", "") not in ORIGINS or not self._host_ok():
            return self._send(403, "forbidden")
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._send(411, "length required")
        if n < 0 or n > (START_MAX_BODY if route in ("/start-quests", "/log-hours") else MAX_BODY):
            return self._send(413, "too large")
        try:
            r = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._send(400, "bad json")
        if route == "/start-quests":
            if start_root() is None:
                return self._send(404, "not set up")  # no start.json in the data folder
            req = start_request(r)
            if req is None:
                return self._send(400, "bad fields")
            d, ids, notes, asks = req
            try:
                jobs = start_jobs(d, ids, notes, asks)
            except FileNotFoundError:
                return self._send(404, "no saved brief for that day")
            except KeyError:
                return self._send(400, "unknown or finished quest")
            except LookupError:
                return self._send(409, '{"ok":false,"why":"brief changed"}', "application/json")
            except Exception:  # a content file of an unexpected shape: say so rather than drop the connection
                return self._send(500, '{"ok":false}', "application/json")
            key = (d.isoformat(), tuple(sorted(ids)))
            with START_LOCK:
                now = time.monotonic()
                if key in _start_seen and now - _start_seen[key] < FILL_GAP:
                    return self._send(429, '{"ok":false,"why":"just opened"}', "application/json")
                recent = [t for t in _start_times if now - t < 60]
                if len(jobs) > START_PER_MIN or len(recent) + len(jobs) > START_PER_MIN:
                    return self._send(429, '{"ok":false,"why":"too many"}', "application/json")
                opened = 0
                try:
                    for _name, folder, prompt in jobs:
                        launch_claude(folder, prompt)
                        opened += 1
                except (OSError, subprocess.SubprocessError):
                    if opened or isinstance(sys.exc_info()[1], subprocess.TimeoutExpired):
                        _start_seen[key] = now
                        _start_times[:] = recent + [now] * max(opened, 1)
                    return self._send(500, json.dumps({"ok": False, "opened": opened}), "application/json")
                _start_seen[key] = now
                _start_times[:] = recent + [now] * opened
            return self._send(200, json.dumps({"ok": True, "sessions": opened}), "application/json")
        if route == "/log-hours":
            cfg = fill_config()
            if cfg is None:
                return self._send(404, "not set up")  # no "fill_tempo" block in clients.json
            req = log_request(r)
            if req is None:
                return self._send(400, "bad fields")
            try:
                prompt = log_prompt(*req, cfg)
            except FileNotFoundError:
                return self._send(404, "no saved brief for that day")
            except (KeyError, ValueError):
                return self._send(400, "rows the brief does not propose")
            except Exception:  # a content file of an unexpected shape
                return self._send(500, '{"ok":false}', "application/json")
            with FILL_LOCK:  # one Tempo session at a time, whichever button started it
                if _fill_last[0] is not None and time.monotonic() - _fill_last[0] < FILL_GAP:
                    return self._send(429, '{"ok":false,"why":"just opened"}', "application/json")
                try:
                    launch_log(prompt, fill_folder(cfg), chrome=tempo_api(cfg) is None)
                except subprocess.TimeoutExpired:
                    _fill_last[0] = time.monotonic()
                    return self._send(500, '{"ok":false}', "application/json")
                except (OSError, subprocess.SubprocessError):
                    return self._send(500, '{"ok":false}', "application/json")
                _fill_last[0] = time.monotonic()
            return self._send(200, json.dumps({"ok": True, "rows": len(req[2])}), "application/json")
        if route == "/fill-hours":
            cfg = fill_config()
            if cfg is None:
                return self._send(404, "not set up")  # no "fill_tempo" block in clients.json
            d = fill_date(r.get("date") if isinstance(r, dict) else None)
            if d is None:
                return self._send(400, "bad date")
            with FILL_LOCK:
                if _fill_last[0] is not None and time.monotonic() - _fill_last[0] < FILL_GAP:
                    return self._send(429, '{"ok":false,"why":"just opened"}', "application/json")
                try:
                    launch_fill(fill_prompt(d, cfg), fill_folder(cfg))
                except subprocess.TimeoutExpired:
                    _fill_last[0] = time.monotonic()  # the session may well have opened: a quick retry must not open a second session
                    return self._send(500, '{"ok":false}', "application/json")
                except (OSError, subprocess.SubprocessError):
                    return self._send(500, '{"ok":false}', "application/json")
                _fill_last[0] = time.monotonic()
            return self._send(200, json.dumps({"ok": True, "date": d.isoformat()}), "application/json")
        if route == "/look":
            look = clean_look(r)
            if look is None:
                return self._send(400, "bad fields")
            # "saved" says whether look.json was written, so the page can tell a failed rebuild after a good save
            # (the look still arrives with tomorrow's brief) from a save that never happened
            with LOOK_LOCK:
                try:
                    path = write_look(look)
                except OSError:
                    return self._send(500, '{"ok":false,"saved":false,"rebuilt":false}', "application/json")
                try:
                    rebuilt = rebuild_today(path)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    return self._send(500, '{"ok":false,"saved":true,"rebuilt":false}', "application/json")
            return self._send(200, json.dumps({"ok": True, "saved": True, "rebuilt": rebuilt}), "application/json")
        if route == "/note":
            # A note for tomorrow's run about one to-do (why it is not needed, how to resolve it). "" clears it.
            ok = (isinstance(r, dict) and all(k in r for k in ("date", "id", "title", "project", "note"))
                  and isinstance(r["date"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"])
                  and _text(r["id"], 200) and r["id"] and _text(r["title"], 500) and _text(r["project"], 200)
                  and _text(r["note"], NOTE_MAX))
            if not ok:
                return self._send(400, "bad fields")
            rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "date": r["date"], "id": r["id"],
                   "title": r["title"], "project": r["project"], "note": " ".join(r["note"].split())}
            runs = DIGEST / "runs"
            runs.mkdir(parents=True, exist_ok=True)
            with open(runs / "notes.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            return self._send(200, '{"ok":true}', "application/json")
        ok = (isinstance(r, dict) and all(k in r for k in ("date", "id", "title", "project", "done"))
              and isinstance(r["date"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"])
              and _text(r["id"], 200) and r["id"] and _text(r["title"], 500) and _text(r["project"], 200)
              and isinstance(r["done"], bool))
        if not ok:
            return self._send(400, "bad fields")
        rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "date": r["date"], "id": r["id"],
               "title": r["title"], "project": r["project"], "done": r["done"]}
        runs = DIGEST / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        with open(runs / "done.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return self._send(200, '{"ok":true}', "application/json")

    def do_PUT(self):
        self._send(405, "method not allowed")

    do_DELETE = do_PATCH = do_PUT


if __name__ == "__main__":
    try:
        srv = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as e:
        sys.exit(f"cannot bind {HOST}:{PORT}: {e}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
