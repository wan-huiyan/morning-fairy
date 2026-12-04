#!/usr/bin/env python3
"""The setup wizard (1.31.0): one self-contained page where the mascot you pick walks you through connecting
morning-fairy. Claude runs this, publishes the page as a claude.ai Artifact and opens it.

  python3 -I build_wizard.py --doctor doctor.json --connectors connectors.json --out setup-wizard.html
      doctor.json: the output of `doctor.py --json`. connectors.json: {"calendar", "gmail", "slack", "atlassian"},
      each the display name of that claude.ai connector in your session, or null when you have none.
  python3 -I build_wizard.py save-projects projects.json
      Adds the projects typed on the page (its setup/projects record, saved to a file) to clients.json.
  python3 -I build_wizard.py save-look ticket|nib|pip
      Saves the mascot picked on the page as your look (look.json in the data folder), through serve.py's own rules.

Secrets are only ever shown as present or missing; no token value reaches the page.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
README = "https://github.com/wan-huiyan/morning-fairy#"

# (step id, title, doctor check name) for the steps checked on the Mac
MAC = {"folder": ("Your data folder", "Data folder"), "projects": ("Your projects (clients.json)", "clients.json")}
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


def wizard_steps(doctor, connectors):
    """The page's steps: the essentials in order, then the optional cards (Tempo hours in full)."""
    connectors = connectors or {}
    ess = []
    for sid in ORDER:
        if sid in MAC:
            ess.append(_mac(sid, MAC[sid][0], doctor, MAC[sid][1]))
        else:
            title, key, tool, inp, skip = LIVE[sid]
            ess.append(_live(sid, title, connectors.get(key), tool, inp, skip))
    cards = []
    for cid, title, check, anchor in OPTIONAL:
        c = _check(doctor, check) if check else {"status": "off", "detail": "", "fix": ""}
        card = dict({"id": cid, "title": title, "readme": README + anchor}, **c)
        if cid == "tempo":
            card["steps"] = [
                _mac("tempo-tokens", "Your Tempo and Jira tokens", doctor, "Tempo buttons"),
                _live("tempo-atlassian", "The Atlassian connector", connectors.get("atlassian"),
                      "getAccessibleAtlassianResources", {}, False),
                _mac("tempo-route", "Logging through Tempo's API", doctor, "Tempo buttons")]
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


def save_projects(src):
    """Write the projects saved on the wizard (the page's setup/projects record, as a file) into clients.json.
    A new file gets one client per project; an existing one is backed up and only gains names it does not have."""
    import datetime
    import os
    try:
        doc = json.loads(Path(src).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"could not read {src}: {e}")
    projects = clean_projects((doc or {}).get("projects") if isinstance(doc, dict) else None)
    if not projects:
        fail("no usable project names in that record; nothing was written")
    home = Path(os.environ.get("MORNING_FAIRY_HOME") or Path.home() / ".morning-fairy")
    path = home / "clients.json"
    data = {"clients": []}
    if path.exists():
        text = path.read_text(encoding="utf-8")
        try:
            data = json.loads(text)
        except ValueError as e:
            fail(f"{path} is not valid JSON ({e}); fix it first, nothing was written")
        if not isinstance(data, dict) or not isinstance(data.setdefault("clients", []), list):
            fail(f"{path} has no \"clients\" list; nothing was written")
        bak = path.with_name(f"clients.json.bak-{datetime.date.today().isoformat()}-before-wizard")
        bak.write_text(text, encoding="utf-8")
    have = {str(c.get("name", "")).lower() for c in data["clients"] if isinstance(c, dict)}
    added = [p["name"] for p in projects if p["name"].lower() not in have]
    data["clients"] += [{"name": p["name"], "patterns": p["folders"], "labels": [p["name"]]}
                        for p in projects if p["name"] in added]
    home.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    kept = [p["name"] for p in projects if p["name"] not in added]
    print(f"ADDED: {', '.join(added) or 'none'}" + (f"; ALREADY THERE: {', '.join(kept)}" if kept else ""))
    return path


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
:root{--bg:#f7f4ee;--card:#fffdf9;--ink:#24212b;--muted:#6b6676;--line:#e4ded3;--accent:#6c5ce7;--accent-ink:#fff;
--ok:#2f9e6e;--warn:#c27a12;--soft:#efeafc;--ease:cubic-bezier(.2,.8,.2,1)}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#17151c;--card:#211e28;--ink:#f1eef6;
--muted:#a9a3b6;--line:#353040;--accent:#a497ff;--accent-ink:#17151c;--ok:#5cc79a;--warn:#e3a54b;--soft:#2c2740;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#17151c;--card:#211e28;--ink:#f1eef6;--muted:#a9a3b6;--line:#353040;--accent:#a497ff;
--accent-ink:#17151c;--ok:#5cc79a;--warn:#e3a54b;--soft:#2c2740;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.wiz{max-width:640px;margin:0 auto;padding-block:20px 48px;padding-left:max(16px,env(safe-area-inset-left,0px));
padding-right:max(16px,env(safe-area-inset-right,0px))}
h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.2rem;margin:0}
p{margin:8px 0}.muted{color:var(--muted)}
#trail{list-style:none;margin:0 0 20px;padding:0;display:flex;flex-wrap:wrap;gap:8px;align-items:center;position:relative}
#trail li{width:28px;height:28px;border-radius:50%;border:2px solid var(--line);display:grid;place-items:center;
font-size:.8rem;color:var(--muted);background:var(--card);transition:background .2s,border-color .2s}
#trail li.done{background:var(--ok);border-color:var(--ok);color:#fff}
#trail li.here{border-color:var(--accent);color:var(--accent)}
.walker{display:block;width:34px;height:34px;margin:0 0 -2px;transition:transform .42s var(--ease)}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:20px}
.stage{display:flex;gap:16px;align-items:flex-end}
.guide{width:84px;height:84px;flex:none}
.bubble{position:relative;background:var(--soft);border-radius:14px;padding:12px 14px;flex:1;min-width:0}
.scene{width:100%;max-width:240px;height:auto;color:var(--accent);display:block;margin:4px auto 12px}
.scene path{stroke-dasharray:1;stroke-dashoffset:0}
.btns{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
button{font:inherit;border-radius:12px;padding:10px 16px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
button:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.status{font-weight:600}.status.ok{color:var(--ok)}.status.bad{color:var(--warn)}
.picks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:14px}
.picks button{display:flex;flex-direction:column;align-items:center;gap:4px;padding:12px 6px}
.picks button[aria-pressed="true"]{border-color:var(--accent);background:var(--soft)}
.picks svg{width:64px;height:64px}
code{background:var(--soft);padding:2px 6px;border-radius:6px;font-size:.95em;word-break:break-word}
.fix{font-family:ui-monospace,Menlo,monospace;font-size:.9rem;background:var(--soft);padding:8px 10px;border-radius:8px;
overflow-wrap:anywhere}
#cards{margin-top:28px;display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
#cards h3{grid-column:1/-1;margin:0;font-size:1rem}
.opt{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px}
.opt p{font-size:.9rem}.opt a{color:var(--accent)}
.sites{margin:6px 0 0;padding-left:18px;font-size:.9rem;overflow-wrap:anywhere}
/* motion: the step arrives from the side it is heading to; its drawing draws itself; a passed check gets a hop */
.enter{animation:enter .26s var(--ease) both}
@keyframes enter{from{opacity:0;transform:translateX(12px)}to{opacity:1;transform:none}}
.enter .scene path{animation:draw .6s var(--ease) .06s both}
@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
.hop{animation:hop .36s var(--ease)}
@keyframes hop{0%,100%{transform:none}45%{transform:translateY(-10px) scale(1.04)}}
.spark{position:relative}
.spark::after{content:"\\2726";position:absolute;right:-6px;top:-8px;color:var(--warn);font-size:1.1rem;
animation:spark .36s var(--ease) both;pointer-events:none}
@keyframes spark{0%,65%{opacity:0;transform:scale(.4)}85%{opacity:1;transform:scale(1.15)}100%{opacity:0;transform:scale(1)}}
@media (prefers-reduced-motion: reduce){*{animation:none!important;transition:none!important}}
"""

# The Artifact tool wraps the page in its own doctype, head and body, so the page starts at its title.
PAGE = ('<title>Morning fairy setup</title><meta name="claude:viewport-fit-sides" content="cover">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        '<style>{css}</style>{symbols}{scenes}<main class="wiz">'
        '<h1>Let&#8217;s set up your morning brief</h1><p class="muted" id="lede">A few small steps. Your mascot checks each one for you.</p>'
        '<ol id="trail" aria-label="Setup steps"></ol>'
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


def data_block(doctor, connectors):
    data = {"steps": wizard_steps(doctor, connectors), "kinds": list(bd.DRAWN_KINDS)}
    return json.dumps(data, indent=1).replace("<", "\\u003c")


def render(doctor, connectors):
    return PAGE.format(css=CSS, symbols=mascot_symbols(), scenes=SCENES, data=data_block(doctor, connectors),
                       js=WIZ_JS.read_text(encoding="utf-8"))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "save-projects":
        if len(argv) < 2:
            fail("save-projects needs the path of the saved projects record")
        print(save_projects(argv[1]))
        return
    if argv and argv[0] == "save-look":
        print(save_look(argv[1] if len(argv) > 1 else ""))
        return
    p = argparse.ArgumentParser(description="Build the setup wizard page.")
    p.add_argument("--doctor", required=True)
    p.add_argument("--connectors", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    doctor = json.loads(Path(a.doctor).read_text(encoding="utf-8"))
    conn = json.loads(Path(a.connectors).read_text(encoding="utf-8"))
    Path(a.out).write_text(render(doctor, conn), encoding="utf-8")
    print(a.out)


if __name__ == "__main__":
    main()
