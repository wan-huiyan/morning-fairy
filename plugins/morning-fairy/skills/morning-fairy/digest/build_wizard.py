#!/usr/bin/env python3
"""The setup wizard (1.31.0): one self-contained page where the mascot you pick walks you through connecting
morning-fairy. Claude runs this, publishes the page as a claude.ai Artifact and opens it.

  python3 -I build_wizard.py --doctor doctor.json --connectors connectors.json --out setup-wizard.html
      doctor.json: the output of `doctor.py --json`. connectors.json: {"calendar", "gmail", "slack", "atlassian"},
      each the display name of that claude.ai connector in your session, or null when you have none.
  python3 -I build_wizard.py save-projects projects.json
      Adds the projects typed on the page (its setup/projects record, saved to a file) to clients.json.
  python3 -I build_wizard.py save-tempo tempo.json
      Turns on logging through Tempo's API for the Jira site picked on the page (its setup/tempo record).
  python3 -I build_wizard.py save-look ticket|nib|pip
      Saves the mascot picked on the page as your look (look.json in the data folder), through serve.py's own rules.

Secrets are only ever shown as present or missing; no token value reaches the page.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
README = "https://github.com/wan-huiyan/morning-fairy#"

# (step id, title, doctor check name) for the steps checked on the Mac
MAC = {"folder": ("Your data folder", "Data folder"), "projects": ("Your projects", "clients.json")}
# (step id, title, connectors key, tool, input, skippable) for the steps checked live on the page
LIVE = {"calendar": ("Google Calendar", "calendar", "list_calendars", {"pageSize": 1}, False),
        "gmail": ("Gmail", "gmail", "list_labels", {}, False),
        "slack": ("Slack", "slack", "slack_read_user_profile", {"response_format": "concise"}, True)}
ORDER = ("folder", "calendar", "gmail", "slack", "projects")
# README anchors are derived from the real headings (GitHub drops the emoji but keeps the space before it,
# so an emoji heading starts with a hyphen).
OPTIONAL = (("tempo", "Tempo hours", "Tempo buttons", "-timesheet-hours-optional-off-by-default"),
            ("chrome", "Claude in Chrome", None, "-where-the-data-comes-from"),
            ("github", "GitHub", "GitHub CLI (gh)", "-where-the-data-comes-from"),
            ("scout", "Scout", None, "-scout-optional-off-by-default"),
            ("spend", "Cloud spend", "Cloud spend (gcloud, bq)", "-cloud-spend-optional-off-by-default"),
            ("start", "Start in Claude", "start.json", "-start-in-claude-optional-macos-off-by-default"))


def _check(doctor, name):
    c = next((c for c in (doctor or {}).get("checks") or [] if isinstance(c, dict) and c.get("name") == name), None)
    if c is None:
        return {"status": "missing", "detail": "not checked", "fix": "say \"recheck my setup\" to Claude"}
    home = str(Path.home())  # the page may be shared: show ~ rather than your user name
    tidy = lambda v: str(v or "").replace(home, "~")  # noqa: E731
    return {"status": str(c.get("status") or "missing"), "detail": tidy(c.get("detail")), "fix": tidy(c.get("fix"))}


def _mac(sid, title, doctor, name):
    return dict({"id": sid, "title": title, "kind": "mac", "server": None, "tool": None, "input": None,
                 "skippable": False}, **_check(doctor, name))


def _live(sid, title, server, tool, inp, skippable):
    return {"id": sid, "title": title, "kind": "connector", "status": "live", "detail": "", "fix": "",
            "server": server or None, "tool": tool, "input": inp, "skippable": skippable}


def wizard_steps(doctor, connectors, mac=None):
    """The page's steps: the essentials in order, then the optional cards (Tempo hours in full)."""
    connectors, mac = connectors or {}, mac or NO_TEMPO
    ess = []
    for sid in ORDER:
        if sid in MAC:
            ess.append(_mac(sid, MAC[sid][0], doctor, MAC[sid][1]))
        else:
            title, key, tool, inp, skip = LIVE[sid]
            ess.append(_live(sid, title, connectors.get(key), tool, inp, skip))
    # Any other blocking Mac check (Python, the Desktop folder...) holds step 1 too, so the page cannot say
    # "all set" while the first brief has nowhere to go.
    other = next((c for c in (doctor or {}).get("checks") or [] if isinstance(c, dict) and c.get("group") == "core"
                  and c.get("status") == "missing" and c.get("name") != MAC["folder"][1]), None)
    if other is not None and ess[0]["status"] == "ok":
        tidy = _check(doctor, other.get("name"))
        ess[0].update(title="Your Mac", status="missing", detail=f"{other.get('name')}: {tidy['detail']}", fix=tidy["fix"])
    cards = []
    for cid, title, check, anchor in OPTIONAL:
        c = _check(doctor, check) if check else {"status": "off", "detail": "", "fix": ""}
        card = dict({"id": cid, "title": title, "readme": README + anchor}, **c)
        if cid == "tempo":
            card["steps"] = [
                dict(_mac("tempo-tokens", "Your Tempo and Jira tokens", doctor, "Tempo buttons"), **mac["tokens"]),
                _live("tempo-atlassian", "The Atlassian connector", connectors.get("atlassian"),
                      "getAccessibleAtlassianResources", {}, False),
                dict(_mac("tempo-route", "Your Tempo site", doctor, "Tempo buttons"), **mac["route"])]
        cards.append(card)
    return {"essentials": ess, "optional": cards}


# ---- the page (Task 3) ----

sys.path.insert(0, str(HERE))  # -I leaves the script's own folder off the path
import build_digest as bd  # noqa: E402  the brief's own mascot drawing code


def fail(msg):
    print(f"STOP: {msg}", file=sys.stderr)
    sys.exit(2)


def save_look(kind):
    """Save the mascot picked on the wizard as the look, keeping every other look value, through serve.py's rules."""
    import serve
    if kind not in bd.DRAWN_KINDS:
        fail(f"the mascot must be one of {', '.join(bd.DRAWN_KINDS)}, not {kind!r}")
    look = dict(bd.read_look(serve.DIGEST / "look.json") or bd.LOOK_DEFAULT, mascot=kind)
    clean = serve.clean_look(look)
    if clean is None:
        fail("that look did not pass the look rules; nothing was saved")
    return serve.write_look(clean)

def _tidy(v, cap):
    if not isinstance(v, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in v):
        return ""
    t = " ".join(v.split())
    return t if len(t) <= cap else ""


def clean_projects(raw):
    """The same rules as the page's cleanProjects: at most 12 projects, a name of 1-40 characters, 6 folder words each."""
    out, seen = [], set()
    for p in raw if isinstance(raw, list) else []:
        if not isinstance(p, dict) or len(out) >= 12:
            continue
        name = _tidy(p.get("name"), 40)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        folders = []
        for f in p.get("folders") if isinstance(p.get("folders"), list) else []:
            t = _tidy(f, 60)
            if t and t not in folders and len(folders) < 6:
                folders.append(t)
        out.append({"name": name, "folders": folders})
    return out


def _home():
    import os
    return Path(os.environ.get("MORNING_FAIRY_HOME") or Path.home() / ".morning-fairy")


def _read_doc(src):
    try:
        doc = json.loads(Path(src).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"could not read {src}: {e}")
    return doc if isinstance(doc, dict) else {}


def _load_clients(code_dir):
    """(home clients.json path, the file to start from or None, its data, its text). A clients.json still beside the
    code (before 1.17.0) is the starting point when home has none, so its projects move home instead of vanishing."""
    path = _home() / "clients.json"
    legacy = Path(code_dir) / "clients.json"
    base = path if path.exists() else legacy if legacy.exists() else None
    if base is None:
        return path, None, {"clients": []}, ""
    text = base.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as e:
        fail(f"{base} is not valid JSON ({e}); fix it first, nothing was written")
    if not isinstance(data, dict) or not isinstance(data.setdefault("clients", []), list):
        fail(f"{base} has no \"clients\" list; nothing was written")
    return path, base, data, text


def _write_clients(path, base, data, text):
    """Back up what was there (never over an earlier backup), then write."""
    import datetime
    home = path.parent
    home.mkdir(parents=True, exist_ok=True)
    if base is not None:
        stem = f"clients.json.bak-{datetime.date.today().isoformat()}-before-wizard"
        bak, n = home / stem, 1
        while bak.exists():
            n += 1
            bak = home / f"{stem}-{n}"
        bak.write_text(text, encoding="utf-8")
    tmp = path.with_name(path.name + ".tmp-wizard")  # whole-file swap: a crash or a sync at the same moment never leaves half a file
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    import os
    os.replace(tmp, path)


def save_projects(src, code_dir=HERE):
    """Write the projects saved on the wizard (the page's setup/projects record, as a file) into clients.json.
    A new file gets one client per project; an existing one is backed up and only gains names it does not have.
    With nothing new to add it writes nothing."""
    projects = clean_projects(_read_doc(src).get("projects"))
    if not projects:
        fail("no usable project names in that record; nothing was written")
    path, base, data, text = _load_clients(code_dir)
    have = {str(c.get("name", "")).lower() for c in data["clients"] if isinstance(c, dict)}
    added = [p["name"] for p in projects if p["name"].lower() not in have]
    kept = [p["name"] for p in projects if p["name"] not in added]
    if not added and base == path:
        print("ADDED: none; ALREADY THERE: " + ", ".join(kept))
        return path
    # A label is matched as plain text inside a brief's heading and wins over folders, so a short name ("AI", "BU")
    # would claim other projects' hours: only names of 4 or more characters become labels.
    data["clients"] += [{"name": p["name"], "patterns": p["folders"], "labels": [p["name"]] if len(p["name"]) >= 4 else []}
                        for p in projects if p["name"] in added]
    _write_clients(path, base, data, text)
    print(f"ADDED: {', '.join(added) or 'none'}" + (f"; ALREADY THERE: {', '.join(kept)}" if kept else ""))
    return path


# ---- the Tempo card's Mac steps ----

TEMPO_SECRETS = ("TEMPO_API_TOKEN", "JIRA_EMAIL", "JIRA_API_TOKEN")
SITE_RE = re.compile(r"[a-z0-9][a-z0-9-]*(\.[a-z0-9-]+)*\.[a-z]{2,}")
EU_HOST = "api.eu.tempo.io"


def clean_site(v):
    """A bare Jira host from what the page saved: an optional https:// and trailing slash, nothing else."""
    if not isinstance(v, str):
        return ""
    t = re.sub(r"^https?://", "", v.strip().lower()).rstrip("/")
    return t if len(t) <= 100 and SITE_RE.fullmatch(t) else ""


def tempo_mac(zshrc=None, code_dir=HERE):
    """Whether the three Tempo secrets are set (their names only, never a value) and whether clients.json
    has fill_tempo.tempo_api.jira_site."""
    import doctor
    missing = [n for n in TEMPO_SECRETS if not doctor.secret_present(n, zshrc)]
    tokens = ({"status": "ok", "detail": "all three are saved on your Mac", "fix": "", "missing": []} if not missing else
              {"status": "missing", "detail": "still missing: " + ", ".join(missing), "fix": "", "missing": missing})
    site = ""
    for p in (_home() / "clients.json", Path(code_dir) / "clients.json"):
        if p.exists():
            try:
                api = (json.loads(p.read_text(encoding="utf-8")).get("fill_tempo") or {}).get("tempo_api") or {}
                site = clean_site(api.get("jira_site")) if isinstance(api, dict) else ""
            except (OSError, ValueError, AttributeError):
                site = ""
            break
    route = {"status": "ok", "detail": f"on for {site}", "fix": ""} if site else {"status": "off", "detail": "", "fix": ""}
    return {"tokens": tokens, "route": route}


NO_TEMPO = {"tokens": {"status": "missing", "detail": "", "fix": "", "missing": list(TEMPO_SECRETS)}, "route": {"status": "off", "detail": "", "fix": ""}}


def save_tempo(src, code_dir=HERE):
    """Turn on Approve and log through Tempo's API with the site picked on the page (its setup/tempo record):
    fill_tempo.tempo_api.jira_site (and host for EU), plus the timesheet address when fill_tempo has none.
    Everything else in clients.json stays; nothing is written when it already says this."""
    doc = _read_doc(src)
    site = clean_site(doc.get("jira_site"))
    if not site:
        fail("that record has no valid Jira site (like your-site.atlassian.net); nothing was written")
    path, base, data, text = _load_clients(code_dir)
    if base is None:
        fail("there is no clients.json yet: save your projects first (step 5), then recheck")
    before = json.dumps(data, sort_keys=True)
    ft = data.get("fill_tempo") if isinstance(data.get("fill_tempo"), dict) else {}
    ft.setdefault("tempo_url", f"https://{site}/plugins/servlet/ac/io.tempo.jira/tempo-app#!/my-work/week")
    api = ft.get("tempo_api") if isinstance(ft.get("tempo_api"), dict) else {}
    api["jira_site"] = site
    if doc.get("eu") is True:
        api["host"] = EU_HOST
    elif api.get("host") == EU_HOST:
        api.pop("host")
    ft["tempo_api"], data["fill_tempo"] = api, ft
    if json.dumps(data, sort_keys=True) == before and base == path:
        print(f"UNCHANGED: Tempo's API route is already on for {site}")
        return path
    _write_clients(path, base, data, text)
    print(f"ON: Tempo's API route for {site}" + (" (EU)" if api.get("host") == EU_HOST else ""))
    return path


# ---- names to pick from on step 5 (read-only: gcloud lists, Claude Code's own session logs) ----

def _run(cmd, timeout=30):
    import subprocess
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def gcloud_projects(run=_run, which=None):
    """{"gcloud": missing | signed_out | error | ok, "gcp": [{"id", "name"}]}. The signed-in account is never kept."""
    import shutil
    if not (which or shutil.which)("gcloud"):
        return {"gcloud": "missing", "gcp": []}
    code, out = run(["gcloud", "auth", "list", "--filter=status:ACTIVE", "--format=value(account)"], 20)
    if code or not out.strip():
        return {"gcloud": "signed_out", "gcp": []}
    code, out = run(["gcloud", "projects", "list", "--format=value(projectId,name)", "--limit=300"], 40)
    if code:
        return {"gcloud": "error", "gcp": []}
    gcp, seen = [], set()
    for row in out.splitlines():
        pid, _, name = row.partition("\t")
        pid, name = _tidy(pid, 40), _tidy(name, 40) or _tidy(pid, 40)
        if pid and pid not in seen:
            seen.add(pid)
            gcp.append({"id": pid, "name": name})
    return {"gcloud": "ok", "gcp": gcp}


def _project_word(cwd):
    """The folder name that says which project a session was for: a Claude Code worktree counts as its repo, and
    the home folder, its direct children (~/Documents) and app scratch space (~/Library/...) say nothing."""
    p, home = Path(cwd), Path.home()
    parts = p.parts
    if ".claude" in parts and "worktrees" in parts:
        p = Path(*parts[:parts.index(".claude")])
    if home in (p, p.parent) or (home / "Library") in p.parents or p.name.startswith("."):
        return ""
    return _tidy(p.name, 60)


def recent_folders(root=None, cap=24):
    """The last part of each Claude Code session's working folder, newest first: words that tie work to a project."""
    root = Path(root) if root else Path.home() / ".claude" / "projects"
    newest = []
    for d in root.iterdir() if root.is_dir() else []:
        logs = sorted(d.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True) if d.is_dir() else []
        if logs:
            newest.append((logs[0].stat().st_mtime, logs[0]))
    out = []
    for _, f in sorted(newest, reverse=True):
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                for _n, line in zip(range(200), fh):
                    if '"cwd"' not in line:
                        continue
                    cwd = json.loads(line).get("cwd")
                    break
                else:
                    cwd = None
        except (OSError, ValueError, AttributeError):
            cwd = None
        word = _project_word(cwd) if isinstance(cwd, str) else ""
        if word and word not in out:
            out.append(word)
        if len(out) >= cap:
            break
    return out


def suggestions():
    return dict(gcloud_projects(), folders=recent_folders())


NO_SUGGEST = {"gcloud": "unknown", "gcp": [], "folders": []}

WIZ_MOODS = ("calm", "sweat", "happy", "starry")
WIZ_JS = HERE / "wizard.js"

# Small line scenes, one per step, drawn in currentColor in a 120x80 box. Each path carries pathLength="1" so the
# draw-in animation is the same for every stroke.
_S = 'fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" pathLength="1"'
SCENES = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>'
          f'<symbol id="scene-folder" viewBox="0 0 120 80"><path {_S} d="M22 24h26l8 8h42v34H22z"/><path {_S} d="M22 36h76"/></symbol>'
          f'<symbol id="scene-calendar" viewBox="0 0 120 80"><path {_S} d="M30 18h60v52H30z"/><path {_S} d="M30 32h60"/>'
          f'<path {_S} d="M44 12v12M76 12v12"/><path {_S} d="M42 46h8M56 46h8M70 46h8M42 58h8M56 58h8"/></symbol>'
          f'<symbol id="scene-mail" viewBox="0 0 120 80"><path {_S} d="M24 20h72v44H24z"/><path {_S} d="M24 22l36 26 36-26"/></symbol>'
          f'<symbol id="scene-chat" viewBox="0 0 120 80"><path {_S} d="M18 16h52v28H36l-10 9v-9h-8z"/>'
          f'<path {_S} d="M52 38h50v26h-8v9l-10-9H52z"/></symbol>'
          f'<symbol id="scene-projects" viewBox="0 0 120 80"><path {_S} d="M36 14h48v58H36z"/><path {_S} d="M50 10h20v8H50z"/>'
          f'<path {_S} d="M44 32l4 4 7-8M60 32h16M44 46l4 4 7-8M60 46h16M44 60l4 4 7-8M60 60h16"/></symbol>'
          f'<symbol id="scene-plug" viewBox="0 0 120 80"><path {_S} d="M14 40h22M36 28h16v24H36zM52 34h8M52 46h8"/>'
          f'<path {_S} d="M78 26h14v28H78zM92 40h16M72 34h6M72 46h6"/></symbol>'
          f'<symbol id="scene-party" viewBox="0 0 120 80"><path {_S} d="M30 70l18-44 26 26z"/>'
          f'<path {_S} d="M66 18l4-8M84 30l9-3M80 14l2 2M98 50l6 2M58 10l-2-4M90 64l4 4"/></symbol>'
          '</defs></svg>')

CSS = """
/* the brief's garden world: paper, ink lines, a hill with a path, a sun that rises as you go */
:root{--bg:#f6efe1;--dots:rgba(70,50,20,.08);--card:#fffaf0;--ink:#2d2a32;--muted:#685f52;--chip:#efe4cf;--accent:#c4572d;
--on:#fffaf0;--ok:#39703c;--warn:#a5531f;--hill:#cfe0b5;--hill2:#e3ebcf;--sun:#f6c453;--petal:#ea8fae;--win:#f6c453;
--shadow:3px 4px 0 rgba(45,42,50,.16);--ease:cubic-bezier(.2,.8,.2,1);--hand:"Caveat","Bradley Hand","Segoe Script",cursive;
--display:"Fraunces",Georgia,serif}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#132220;--dots:rgba(255,240,200,.05);--card:#1b2d2a;
--ink:#ece6d3;--muted:#b3ae98;--chip:#22382f;--accent:#f4a261;--on:#132220;--ok:#8fbf7f;--warn:#f4a261;--hill:#24423a;
--hill2:#1b332e;--sun:#f1d27a;--petal:#f2a7c0;--win:#ffd36b;--shadow:3px 4px 0 rgba(0,0,0,.35);color-scheme:dark}}
:root[data-theme="dark"]{--bg:#132220;--dots:rgba(255,240,200,.05);--card:#1b2d2a;--ink:#ece6d3;--muted:#b3ae98;--chip:#22382f;
--accent:#f4a261;--on:#132220;--ok:#8fbf7f;--warn:#f4a261;--hill:#24423a;--hill2:#1b332e;--sun:#f1d27a;--petal:#f2a7c0;
--win:#ffd36b;--shadow:3px 4px 0 rgba(0,0,0,.35);color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(var(--dots) 1px,transparent 1.6px) 0 0/8px 8px,var(--bg);color:var(--ink);
font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;overflow-x:hidden}
.wiz{max-width:680px;margin:0 auto;padding-block:18px 56px;padding-left:max(16px,env(safe-area-inset-left,0px));
padding-right:max(16px,env(safe-area-inset-right,0px));position:relative}
.kicker{font:600 1.3rem/1.1 var(--hand);color:var(--muted);margin:0}
h1{font:600 clamp(1.9rem,6vw,2.6rem)/1.05 var(--display);margin:2px 0 0;letter-spacing:-.01em}
h2{font:600 1.45rem/1.15 var(--display);margin:0}
p{margin:8px 0}.muted{color:var(--muted)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
/* the hill */
.world{margin:6px -8px 14px}
#hill{display:block;width:100%;height:auto;overflow:visible}
.cloud{fill:var(--card);stroke:var(--ink);stroke-width:1.6;stroke-linejoin:round}
.drift{animation:drift 46s linear infinite alternate}.drift.b{animation-duration:62s;animation-delay:-20s}
@keyframes drift{to{transform:translateX(-40px)}}
.hill2{fill:var(--hill2);stroke:var(--ink);stroke-width:1.2}
.hill{fill:var(--hill);stroke:var(--ink);stroke-width:1.8}
.hatch{fill:none;stroke:var(--ink);stroke-width:1.2;opacity:.35;stroke-linecap:round}
.path{fill:none;stroke:var(--ink);stroke-width:2;stroke-dasharray:5 7;stroke-linecap:round}
#sun{transition:transform 1.2s var(--ease)}
#sun .c{fill:var(--sun);stroke:var(--ink);stroke-width:1.8}
#sun .rays{fill:none;stroke:var(--ink);stroke-width:1.8;stroke-linecap:round;transform-box:fill-box;transform-origin:center;
animation:spin 50s linear infinite}
#sun .face{fill:none;stroke:var(--ink);stroke-width:1.6;stroke-linecap:round}
@keyframes spin{to{transform:rotate(360deg)}}
.stars,.ff{display:none}
.post{stroke:var(--ink);stroke-width:2.4;stroke-linecap:round}
.board{fill:var(--card);stroke:var(--ink);stroke-width:1.6}
.sign text{font:700 17px var(--hand);fill:var(--ink);text-anchor:middle}
.sign.done .board{fill:var(--hill)}.sign.here .board{stroke:var(--accent);stroke-width:2.4}
.sign .tick{fill:none;stroke:var(--ok);stroke-width:3;stroke-linecap:round;stroke-linejoin:round}
.house path{fill:var(--card);stroke:var(--ink);stroke-width:1.8;stroke-linejoin:round}
.house .win{fill:var(--chip);stroke:var(--ink);stroke-width:1.3;transition:fill .6s}
.house.lit .win{fill:var(--win)}
.house .smoke{fill:none;stroke:var(--muted);stroke-width:1.5;stroke-linecap:round;opacity:0}
.house.lit .smoke{opacity:.6;animation:smoke 4s ease-in-out infinite}
@keyframes smoke{50%{transform:translate(2px,-3px)}}
.houselabel{font:600 15px var(--hand);fill:var(--muted);text-anchor:middle}
#walker{transition:transform .6s var(--ease)}
#walker use{transform-box:fill-box;transform-origin:50% 100%}
#walker.walking use{animation:bob .3s ease-in-out 2}
@keyframes bob{50%{transform:translateY(-4px)}}
/* the cards */
.card{background:var(--card);border:1.8px solid var(--ink);border-radius:18px 10px 16px 12px/12px 16px 10px 18px;
padding:20px;box-shadow:var(--shadow)}
.stage{display:flex;gap:12px;align-items:flex-end}
.guide{width:78px;height:78px;flex:none}
.bubble{position:relative;background:var(--chip);border:1.6px solid var(--ink);border-radius:16px;padding:12px 16px;flex:1;min-width:0}
.bubble::before{content:"";position:absolute;left:-9px;bottom:18px;width:14px;height:14px;background:var(--chip);
border-left:1.6px solid var(--ink);border-bottom:1.6px solid var(--ink);transform:rotate(45deg)}
.say{font:600 1.5rem/1.2 var(--hand);margin:0 0 6px}
.scene{width:100%;max-width:200px;height:auto;color:var(--ink);display:block;margin:2px auto 10px}
.scene path{stroke-dasharray:1;stroke-dashoffset:0}
.btns{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
button{font:inherit;font-weight:600;border-radius:999px;padding:9px 18px;border:1.6px solid var(--ink);background:var(--card);
color:var(--ink);cursor:pointer;box-shadow:1.5px 1.5px 0 var(--ink)}
button:active{transform:translate(1px,1px);box-shadow:none}
button.primary{background:var(--accent);color:var(--on)}
button.link{border:0;box-shadow:none;background:none;padding:4px 2px;text-decoration:underline;color:var(--accent)}
button:disabled{opacity:.5;cursor:default}
button:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.status{font-weight:600}.status.ok{color:var(--ok)}.status.bad{color:var(--warn)}
.picks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:14px}
.picks button{display:flex;flex-direction:column;align-items:center;gap:2px;padding:12px 6px;border-radius:18px;
font:600 1.35rem/1 var(--hand)}
.picks button[aria-pressed="true"]{background:var(--hill)}
.picks svg{width:64px;height:64px}
code{background:var(--card);border:1px dashed var(--muted);padding:1px 6px;border-radius:6px;font-size:.95em;word-break:break-word}
.fix{font-family:ui-monospace,Menlo,monospace;font-size:.85rem;background:var(--card);padding:8px 10px;border-radius:8px;
overflow-wrap:anywhere}
/* your projects */
.proj{display:grid;gap:8px;margin-top:12px}
.prow{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr) auto;gap:6px;align-items:center}
.proj label{font-size:.8rem;color:var(--muted)}
input{font:inherit;width:100%;min-width:0;padding:8px 10px;border:1.6px solid var(--ink);border-radius:10px;background:var(--card);color:var(--ink)}
input::placeholder{color:var(--muted);opacity:.8}
.prow button{padding:4px 10px;box-shadow:none}
.hint{font-size:.88rem}
.combo{position:relative;min-width:0}
.combo-list{position:absolute;z-index:5;left:0;width:max(100%,min(320px,78vw));top:calc(100% + 4px);margin:0;padding:4px;list-style:none;
max-height:240px;overflow:auto;background:var(--card);border:1.6px solid var(--ink);border-radius:12px;box-shadow:var(--shadow)}
.combo-list li{padding:6px 10px;border-radius:8px;cursor:pointer;overflow-wrap:anywhere}
.combo-list li small{display:block;color:var(--muted);font:.75rem ui-monospace,Menlo,monospace}
.combo-list li:hover,.combo-list li[aria-selected="true"]{background:var(--hill)}
.howto{padding-left:20px;margin:8px 0}.howto li{margin:8px 0}.howto a{color:var(--accent)}
.check{display:flex;gap:8px;align-items:flex-start;font-size:.9rem;margin-top:6px}.check input{width:auto;accent-color:var(--accent)}
button.chip[aria-pressed="true"]{background:var(--hill);border-style:solid}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}.chips p{flex-basis:100%;margin:0 0 2px}
button.chip{padding:3px 10px;font:600 .85rem/1.3 ui-monospace,Menlo,monospace;box-shadow:none;border-style:dashed}
.gcp{margin-top:12px;border:1.6px dashed var(--ink);border-radius:12px;padding:8px 12px;background:var(--card)}
.gcp summary{cursor:pointer;font:600 1.25rem/1.2 var(--hand)}.gcp ul,.gcp ol{padding-left:20px;margin:6px 0}
.gcp li{margin:4px 0}.gcp a{color:var(--accent)}.gcp button{padding:2px 10px;box-shadow:none;font-size:.85rem}
@media (max-width:520px){.prow{grid-template-columns:minmax(0,1fr) auto}.prow .fw{grid-column:1/-1;grid-row:2}
.stage{display:block}.guide{display:block;width:58px;height:58px;margin:0 0 4px 6px}
.bubble::before{left:24px;top:-9px;bottom:auto;transform:rotate(135deg)}.say{font-size:1.35rem}
.scene{max-width:140px}.card{padding:16px}}
#cards{margin-top:30px;display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px}
#cards h3{grid-column:1/-1;margin:0;font:600 1.6rem/1 var(--hand)}
.opt{background:var(--card);border:1.6px solid var(--ink);border-radius:14px 8px 14px 9px/9px 14px 8px 14px;padding:12px;
box-shadow:var(--shadow)}
.opt p{font-size:.9rem}.opt a{color:var(--accent)}
.sites{margin:6px 0 0;padding-left:18px;font-size:.9rem;overflow-wrap:anywhere}
/* petals drifting down the page, and a burst at the end */
.petals{position:fixed;inset:0;pointer-events:none;overflow:hidden;z-index:0}
.petal{position:absolute;top:-20px;width:10px;height:12px;background:var(--petal);border-radius:80% 0 80% 0;opacity:.75;
animation:fall linear infinite}
@keyframes fall{to{transform:translate(var(--sway,40px),110vh) rotate(540deg)}}
.burst{position:absolute;width:10px;height:12px;background:var(--petal);border-radius:80% 0 80% 0;pointer-events:none;
animation:burst .9s var(--ease) forwards}
.burst.g{background:var(--sun)}
@keyframes burst{to{transform:translate(var(--dx),var(--dy)) rotate(300deg);opacity:0}}
.wiz>*{position:relative;z-index:1}
/* motion: the step arrives from the right; its drawing draws itself; a passed check gets a hop and a sparkle */
.enter{animation:enter .26s var(--ease) both}
@keyframes enter{from{opacity:0;transform:translateX(12px)}to{opacity:1;transform:none}}
.enter .scene path{animation:draw .6s var(--ease) .06s both}
@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
.hop{animation:hop .36s var(--ease)}
@keyframes hop{0%,100%{transform:none}45%{transform:translateY(-10px) scale(1.04)}}
.spark{position:relative}
.spark::after{content:"\\2726";position:absolute;left:52px;top:-14px;color:var(--sun);font-size:1.4rem;
-webkit-text-stroke:1px var(--ink);animation:spark .36s var(--ease) both;pointer-events:none}
@keyframes spark{0%,65%{opacity:0;transform:scale(.4)}85%{opacity:1;transform:scale(1.15)}100%{opacity:0;transform:scale(1)}}
/* night: the sun becomes the moon, stars come out, fireflies over the grass */
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]) .stars,:root:not([data-theme="light"]) .ff{display:inline}
:root:not([data-theme="light"]) #sun .rays{opacity:.3}}
:root[data-theme="dark"] .stars,:root[data-theme="dark"] .ff{display:inline}:root[data-theme="dark"] #sun .rays{opacity:.3}
.stars circle{fill:#f6efd8}
.ff circle{fill:#ffe98a;filter:drop-shadow(0 0 4px #ffd84d);animation:ff 3.4s ease-in-out infinite}
@keyframes ff{50%{opacity:.2;transform:translateY(-6px)}}
@media (prefers-reduced-motion: reduce){*{animation:none!important;transition:none!important}.petals{display:none}}
"""

FONTS = ('<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Caveat:wght@600;700'
         '&family=Fraunces:opsz,wght@9..144,600&display=swap">')

# The Artifact tool wraps the page in its own doctype, head and body, so the page starts at its title.
PAGE = ('<title>Morning fairy setup</title><meta name="claude:viewport-fit-sides" content="cover">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">{fonts}'
        '<style>{css}</style>{symbols}{scenes}<div class="petals" id="petals" aria-hidden="true"></div><main class="wiz">'
        '<p class="kicker">a few small steps, and your mascot checks each one</p>'
        '<h1>Let&#8217;s set up your morning brief</h1>'
        '<div class="world"><svg id="hill" viewBox="0 0 640 210" aria-hidden="true"></svg></div>'
        '<ol id="trail" class="sr" aria-label="Setup steps"></ol>'
        '<section id="screen-pick" class="card" hidden></section><section id="screen-step" class="card" hidden></section>'
        '<section id="screen-ready" class="card" hidden></section><section id="cards" aria-label="Optional extras"></section>'
        '</main><script type="application/json" id="wizard-data">{data}</script><script>{js}</script>')


def mascot_symbols():
    """One <symbol id="w-<kind>-<mood>"> per drawn mascot and mood, with each drawing's own defs."""
    out = ['<linearGradient id="mbody" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#c2e0ff"/>'
           '<stop offset="1" stop-color="#7cb2f6"/></linearGradient>']
    for kind in bd.DRAWN_KINDS:
        parts = bd.KIND_PARTS[kind]
        out.append(bd.KIND_DEFS.get(kind, ""))
        out += [f'<symbol id="w-{kind}-{m}" viewBox="0 0 64 64" overflow="visible">{parts(m)}</symbol>' for m in WIZ_MOODS]
    return '<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>' + "".join(out) + "</defs></svg>"


def data_block(doctor, connectors, suggest=None, mac=None):
    data = {"steps": wizard_steps(doctor, connectors, mac), "kinds": list(bd.DRAWN_KINDS), "suggest": suggest or NO_SUGGEST}
    return json.dumps(data, indent=1).replace("<", "\\u003c")


def render(doctor, connectors, suggest=None, mac=None):
    return PAGE.format(fonts=FONTS, css=CSS, symbols=mascot_symbols(), scenes=SCENES, data=data_block(doctor, connectors, suggest, mac),
                       js=WIZ_JS.read_text(encoding="utf-8"))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "save-projects":
        if len(argv) < 2:
            fail("save-projects needs the path of the saved projects record")
        print(save_projects(argv[1]))
        return
    if argv and argv[0] == "save-tempo":
        if len(argv) < 2:
            fail("save-tempo needs the path of the saved Tempo record")
        print(save_tempo(argv[1]))
        return
    if argv and argv[0] == "save-look":
        print(save_look(argv[1] if len(argv) > 1 else ""))
        return
    p = argparse.ArgumentParser(description="Build the setup wizard page.")
    p.add_argument("--doctor", required=True)
    p.add_argument("--connectors", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--no-suggest", action="store_true", help="leave out the Google Cloud and folder suggestions")
    a = p.parse_args(argv)
    doctor = json.loads(Path(a.doctor).read_text(encoding="utf-8"))
    conn = json.loads(Path(a.connectors).read_text(encoding="utf-8"))
    Path(a.out).write_text(render(doctor, conn, None if a.no_suggest else suggestions(), tempo_mac()), encoding="utf-8")
    print(a.out)


if __name__ == "__main__":
    main()
