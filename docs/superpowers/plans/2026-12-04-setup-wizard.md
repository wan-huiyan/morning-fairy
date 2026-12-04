# Setup Wizard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A page, published as a claude.ai Artifact by the user's own Claude, where the mascot the user picks walks them through connecting morning-fairy and checks each step for real.

**Architecture:** `digest/build_wizard.py` turns `doctor.py --json` output plus the user's connector names into one self-contained HTML page, drawing the mascots with `build_digest.py`'s own code. The page's logic lives in `digest/wizard.js` (embedded by the builder), which calls the viewer's connectors through the Artifact `mcp` capability and keeps progress in the `db` capability. Claude runs the builder, publishes, and on "recheck my setup" re-runs everything; `build_wizard.py save-look` writes the mascot pick through `serve.py`'s own look rules.

**Tech Stack:** Python 3.9+ standard library (the builder, `unittest` tests), plain browser JavaScript (no framework, no CDN), Node 20+ `node:test` for the page-logic tests, the claude.ai Artifact runtime 0.2.101 (`claude.use("mcp")`, `claude.use("db")`, built-in `permissions`).

**Spec:** `docs/superpowers/specs/2026-12-04-setup-wizard-design.md`

## Global Constraints

- Repo root: `/Users/huiyan/Documents/Code/ai-tools/mf-setup-wizard`, branch `setup-wizard`. Skill folder: `plugins/morning-fairy/skills/morning-fairy` (below: `<skill>`). Digest folder: `<skill>/digest`.
- Public repo: no client, company or colleague names anywhere (examples use "ACME"). No Claude co-author trailer rule applies here (own repo), but never commit `~/.zshrc`, tokens or a real `clients.json`.
- Python runs as `python3 -I`; scripts must work on the Mac's `/usr/bin/python3` (3.9): no `match`, no `X | Y` type unions at runtime.
- Secrets: the page may only ever show a secret as present or missing. Never put a token value, `~/.zshrc` content or connector payload values (mail, events, messages) into the page or the store. The one exception: Atlassian site URLs on the Tempo card, shown so the user can see which sites are ticked.
- Connector calls are read-only, one per connector:
  - Google Calendar `list_calendars` with `{"pageSize": 1}`
  - Gmail `list_labels` with `{}`
  - Slack `slack_read_user_profile` with `{"response_format": "concise"}`
  - Atlassian `getAccessibleAtlassianResources` with `{}`
- Connector display names are never hardcoded in the page: they come from the builder's `--connectors` file, filled in by Claude from its own session.
- Error codes are branched on `.code`, never on message text; unknown codes are treated as `upstream_error`.
- Light and dark mode (`prefers-color-scheme` plus `data-theme`), 375px wide with no sideways scroll, `prefers-reduced-motion: reduce` turns off all movement.
- Every test command below must pass before each commit: `cd <repo root> && npm test` (it runs `tests/*.test.mjs`, which also runs every Python test in `<skill>/digest/tests`).
- Version for this release: **1.31.0** in `package.json`, `.claude-plugin/marketplace.json`, `plugins/morning-fairy/.claude-plugin/plugin.json` and `<skill>/SKILL.md`, plus a `CHANGELOG.md` entry.
- Mascots: the pick is one of `build_digest.DRAWN_KINDS` = `("ticket", "nib", "pip")`. (Correction to the spec: "line and eyes options" only shaped the fanfan animals, which every page has drawn in one fixed style since 1.18.0, so the wizard offers the mascot kind only. Clawd is left out: it loads a picture from a CDN.)

---

### Task 1: The builder's data model (`wizard_steps`)

**Files:**
- Create: `<skill>/digest/build_wizard.py`
- Test: `<skill>/digest/tests/test_build_wizard.py`

**Interfaces:**
- Consumes: `doctor.py --json` output: `{"ready": bool, "checks": [{"group", "name", "status", "detail", "fix"}]}`, status in `ok | warn | missing | off`. Check names used: `"Data folder"`, `"clients.json"`, `"Tempo buttons"`, `"GitHub CLI (gh)"`, `"Cloud spend (gcloud, bq)"`, `"start.json"`.
- Produces: `wizard_steps(doctor: dict, connectors: dict) -> dict` returning
  `{"essentials": [Step...], "optional": [Card...]}` where a Step is
  `{"id": str, "title": str, "kind": "mac" | "connector", "status": "ok"|"warn"|"missing"|"off"|"live", "detail": str, "fix": str, "server": str | None, "tool": str | None, "input": dict | None, "skippable": bool}`
  and a Card is `{"id": str, "title": str, "status": str, "detail": str, "readme": str}` plus, for `"tempo"`, a `"steps"` list of Steps.
  `connectors` is `{"calendar": "<display name>"|None, "gmail": ..., "slack": ..., "atlassian": ...}`.

- [ ] **Step 1: Write the failing tests**

```python
"""build_wizard.py: the setup wizard page (1.31.0). Run: python3 -I -B -m unittest discover -s <skill>/digest/tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_wizard as bw  # noqa: E402

DOCTOR = {"ready": True, "checks": [
    {"group": "core", "name": "Data folder", "status": "ok", "detail": "/Users/a/.morning-fairy", "fix": ""},
    {"group": "optional", "name": "clients.json", "status": "off", "detail": "not found", "fix": "copy clients.example.json"},
    {"group": "optional", "name": "Tempo buttons", "status": "off", "detail": "no fill_tempo block", "fix": ""},
    {"group": "recommended", "name": "GitHub CLI (gh)", "status": "ok", "detail": "installed and signed in", "fix": ""}]}
CONN = {"calendar": "Google Calendar", "gmail": "Gmail", "slack": "Slack", "atlassian": "Atlassian MCP"}


class Steps(unittest.TestCase):
    def test_essentials_in_order(self):
        s = bw.wizard_steps(DOCTOR, CONN)
        self.assertEqual([x["id"] for x in s["essentials"]], ["folder", "calendar", "gmail", "slack", "projects"])

    def test_mac_steps_take_the_doctor_result(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, CONN)["essentials"]}
        self.assertEqual((s["folder"]["kind"], s["folder"]["status"]), ("mac", "ok"))
        self.assertEqual(s["projects"]["status"], "off")

    def test_connector_steps_name_the_users_own_connector_and_one_read_tool(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, CONN)["essentials"]}
        self.assertEqual((s["gmail"]["server"], s["gmail"]["tool"], s["gmail"]["input"]), ("Gmail", "list_labels", {}))
        self.assertEqual(s["calendar"]["tool"], "list_calendars")
        self.assertEqual(s["slack"]["tool"], "slack_read_user_profile")
        self.assertTrue(s["slack"]["skippable"])
        self.assertFalse(s["gmail"]["skippable"])

    def test_a_connector_the_user_lacks_is_still_a_step_with_no_server(self):
        s = {x["id"]: x for x in bw.wizard_steps(DOCTOR, dict(CONN, slack=None))["essentials"]}
        self.assertIsNone(s["slack"]["server"])

    def test_a_missing_doctor_check_reads_as_missing_not_ok(self):
        s = {x["id"]: x for x in bw.wizard_steps({"checks": []}, CONN)["essentials"]}
        self.assertEqual(s["folder"]["status"], "missing")

    def test_optional_cards_with_tempo_in_full(self):
        cards = {c["id"]: c for c in bw.wizard_steps(DOCTOR, CONN)["optional"]}
        self.assertEqual(list(cards), ["tempo", "chrome", "github", "scout", "spend", "start"])
        self.assertEqual([x["id"] for x in cards["tempo"]["steps"]], ["tempo-tokens", "tempo-atlassian", "tempo-route"])
        self.assertEqual(cards["tempo"]["steps"][1]["tool"], "getAccessibleAtlassianResources")
        self.assertEqual(cards["github"]["status"], "ok")
```

- [ ] **Step 2: Run them to see them fail**

Run: `cd <skill>/digest && python3 -I -B -m unittest discover -s tests -p test_build_wizard.py -v`
Expected: FAIL / ERROR with `ModuleNotFoundError: No module named 'build_wizard'`.

- [ ] **Step 3: Write `build_wizard.py` with `wizard_steps`**

```python
#!/usr/bin/env python3
"""The setup wizard (1.31.0): one self-contained page where the mascot you pick walks you through connecting
morning-fairy. Claude runs this, publishes the page as a claude.ai Artifact and opens it.

  python3 -I build_wizard.py --doctor doctor.json --connectors connectors.json --out setup-wizard.html
      doctor.json: the output of `doctor.py --json`. connectors.json: {"calendar", "gmail", "slack", "atlassian"},
      each the display name of that claude.ai connector in your session, or null when you have none.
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
OPTIONAL = (("tempo", "Tempo hours", "Tempo buttons", "timesheet-hours-optional-off-by-default"),
            ("chrome", "Claude in Chrome", None, "where-the-data-comes-from"),
            ("github", "GitHub", "GitHub CLI (gh)", "where-the-data-comes-from"),
            ("scout", "Scout", None, "scout-optional-off-by-default"),
            ("spend", "Cloud spend", "Cloud spend (gcloud, bq)", "cloud-spend-optional-off-by-default"),
            ("start", "Start in Claude", "start.json", "start-in-claude-optional-macos-off-by-default"))


def _check(doctor, name):
    c = next((c for c in (doctor or {}).get("checks") or [] if isinstance(c, dict) and c.get("name") == name), None)
    if c is None:
        return {"status": "missing", "detail": "not checked", "fix": "say \"recheck my setup\" to Claude"}
    return {"status": str(c.get("status") or "missing"), "detail": str(c.get("detail") or ""), "fix": str(c.get("fix") or "")}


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
```

- [ ] **Step 4: Run the tests**

Run: `cd <skill>/digest && python3 -I -B -m unittest discover -s tests -p test_build_wizard.py -v`
Expected: 6 tests, OK.

Then check each `OPTIONAL` README anchor against the README's real headings (GitHub drops emoji and punctuation, so `## ⏱ Timesheet hours (optional, off by default)` may become `#-timesheet-hours-optional-off-by-default`): open each link on github.com and fix the anchors before committing.

- [ ] **Step 5: Commit**

```bash
git add <skill>/digest/build_wizard.py <skill>/digest/tests/test_build_wizard.py
git commit -m "Setup wizard: the steps, from doctor.py and the user's connector names"
```

---

### Task 2: The page logic (`wizard.js`) and its tests

**Files:**
- Create: `<skill>/digest/wizard.js`
- Test: `tests/wizard.test.mjs` (repo root `tests/`, picked up by `npm test`)

**Interfaces:**
- Consumes: the page embeds `window.WIZARD = {"steps": <wizard_steps output>, "kinds": ["ticket","nib","pip"]}` as JSON (Task 3). Runtime: `await claude.use("mcp")` → object with `callTool(server, tool, input)` returning `{payload}` or rejecting `{code, message}`; `await claude.use("db")` → `db.doc(path)` with `get()` (`{exists, data()}`) and `set(obj)`; built-in `permissions.manage()`.
- Produces (on `globalThis.MFWizard`, so Node can test without a DOM):
  - `outcomeFor(err) -> "ok"|"connect"|"reconnect"|"allow"|"choose"|"failed"` (`err === null` means the call worked)
  - `atlassianSites(payload) -> string[]` (site URLs from either `{data:{resources:[{url}]}}` or `[{url}]`)
  - `checkStep(mcp, step) -> Promise<{outcome, sites?, message?}>` (never rejects)
  - `nextIndex(steps, states, from) -> number` (the next essential not done/skipped, or `steps.length` when all are)
  - `loadState(db) / saveState(db, state)` using doc `"setup/state"`, shape `{"kind": str|null, "steps": {id: "done"|"skipped"}}`; both resolve to defaults and never throw when `db` is null or refuses.

- [ ] **Step 1: Write the failing tests**

```js
// tests/wizard.test.mjs: the setup wizard's page logic, run without a browser.
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = readFileSync(resolve(ROOT, "plugins/morning-fairy/skills/morning-fairy/digest/wizard.js"), "utf8");
function load() {
  const ctx = { globalThis: {}, console };
  ctx.globalThis = ctx;
  vm.runInNewContext(SRC, ctx);
  return ctx.MFWizard;
}
const W = load();
const fail = (code) => ({ code, message: "x" });

describe("outcomeFor", () => {
  it("maps each error code to what the mascot says", () => {
    assert.equal(W.outcomeFor(null), "ok");
    assert.equal(W.outcomeFor(fail("server_not_connected")), "connect");
    assert.equal(W.outcomeFor(fail("server_not_found")), "connect");
    assert.equal(W.outcomeFor(fail("needs_reauth")), "reconnect");
    assert.equal(W.outcomeFor(fail("not_in_manifest")), "allow");
    assert.equal(W.outcomeFor(fail("approval_required")), "allow");
    assert.equal(W.outcomeFor(fail("selection_required")), "choose");
    for (const c of ["tool_error", "server_unavailable", "upstream_error", "blocked_by_policy", "brand_new_code"])
      assert.equal(W.outcomeFor(fail(c)), "failed", c);
  });
});

describe("checkStep", () => {
  const step = { id: "gmail", server: "Gmail", tool: "list_labels", input: {} };
  it("ok when the call resolves, and never shows the payload", async () => {
    const r = await W.checkStep({ callTool: async () => ({ payload: { labels: [{ name: "secret" }] } }) }, step);
    assert.deepEqual(r, { outcome: "ok" });
  });
  it("connect when the user has no such connector (no server name)", async () => {
    assert.equal((await W.checkStep({ callTool: async () => { throw new Error("not called"); } }, { ...step, server: null })).outcome, "connect");
  });
  it("connect when the page cannot reach connectors at all", async () => {
    assert.equal((await W.checkStep(null, step)).outcome, "connect");
  });
  it("failed keeps the message, never rejects", async () => {
    const r = await W.checkStep({ callTool: async () => { throw fail("tool_error"); } }, step);
    assert.equal(r.outcome, "failed");
    assert.equal(r.message, "x");
  });
  it("Atlassian lists the sites it reaches, in either payload shape", async () => {
    const a = { id: "tempo-atlassian", server: "Atlassian MCP", tool: "getAccessibleAtlassianResources", input: {} };
    const v2 = { payload: { data: { resources: [{ url: "https://acme.atlassian.net" }] } } };
    const v1 = { payload: [{ url: "https://acme-eu.atlassian.net" }] };
    assert.deepEqual((await W.checkStep({ callTool: async () => v2 }, a)).sites, ["https://acme.atlassian.net"]);
    assert.deepEqual((await W.checkStep({ callTool: async () => v1 }, a)).sites, ["https://acme-eu.atlassian.net"]);
  });
});

describe("nextIndex and the store", () => {
  const steps = [{ id: "a" }, { id: "b" }, { id: "c" }];
  it("skips done and skipped steps", () => {
    assert.equal(W.nextIndex(steps, { a: "done", b: "skipped" }, 0), 2);
    assert.equal(W.nextIndex(steps, { a: "done", b: "done", c: "done" }, 0), 3);
  });
  it("saves and loads the pick and step states", async () => {
    let saved = null;
    const db = { doc: (p) => ({ get: async () => ({ exists: !!saved, data: () => saved }), set: async (o) => { assert.equal(p, "setup/state"); saved = o; } }) };
    await W.saveState(db, { kind: "nib", steps: { folder: "done" } });
    assert.deepEqual(await W.loadState(db), { kind: "nib", steps: { folder: "done" } });
  });
  it("works with no store, and with a store that refuses", async () => {
    assert.deepEqual(await W.loadState(null), { kind: null, steps: {} });
    const bad = { doc: () => ({ get: async () => { throw fail("not_granted"); }, set: async () => { throw fail("not_granted"); } }) };
    assert.deepEqual(await W.loadState(bad), { kind: null, steps: {} });
    await W.saveState(bad, { kind: "pip", steps: {} });
  });
  it("drops a stored kind that is not a drawn mascot", async () => {
    const db = { doc: () => ({ get: async () => ({ exists: true, data: () => ({ kind: "<img>", steps: { a: "done", b: 7 } }) }) }) };
    assert.deepEqual(await W.loadState(db), { kind: null, steps: { a: "done" } });
  });
});
```

- [ ] **Step 2: Run them to see them fail**

Run: `cd <repo root> && node --test tests/wizard.test.mjs`
Expected: FAIL with `ENOENT ... wizard.js`.

- [ ] **Step 3: Write the logic half of `wizard.js`**

```js
/* The setup wizard's page logic (morning-fairy 1.31.0). Embedded into the page by build_wizard.py.
   Pure functions sit on globalThis.MFWizard so tests can run them without a browser; the screens are wired in
   start(), which only runs when a document exists. Connector answers are never shown: a check is ok or not. */
(function () {
  "use strict";
  var KINDS = ["ticket", "nib", "pip"];
  var STATE_DOC = "setup/state";

  function outcomeFor(err) {
    if (!err) return "ok";
    switch (err.code) {
      case "server_not_connected": case "server_not_found": return "connect";
      case "needs_reauth": return "reconnect";
      case "not_in_manifest": case "approval_required": return "allow";
      case "selection_required": return "choose";
      default: return "failed";
    }
  }

  function atlassianSites(payload) {
    var list = Array.isArray(payload) ? payload : (payload && payload.data && payload.data.resources) || [];
    return list.map(function (r) { return r && typeof r.url === "string" && r.url.indexOf("https://") === 0 ? r.url : null; })
               .filter(Boolean);
  }

  async function checkStep(mcp, step) {
    if (!mcp || !step.server) return { outcome: "connect" };
    try {
      var res = await mcp.callTool(step.server, step.tool, step.input || {});
      if (step.tool === "getAccessibleAtlassianResources") return { outcome: "ok", sites: atlassianSites(res && res.payload) };
      return { outcome: "ok" };
    } catch (e) {
      var out = { outcome: outcomeFor(e && e.code ? e : { code: "upstream_error" }) };
      if (out.outcome === "failed") out.message = String((e && e.message) || "Something went wrong");
      return out;
    }
  }

  function nextIndex(steps, states, from) {
    for (var i = from; i < steps.length; i++) {
      var s = states[steps[i].id];
      if (s !== "done" && s !== "skipped") return i;
    }
    return steps.length;
  }

  function clean(o) {
    var steps = {};
    var raw = (o && o.steps) || {};
    Object.keys(raw).forEach(function (k) { if (raw[k] === "done" || raw[k] === "skipped") steps[k] = raw[k]; });
    return { kind: o && KINDS.indexOf(o.kind) >= 0 ? o.kind : null, steps: steps };
  }

  async function loadState(db) {
    if (!db) return clean(null);
    try { var snap = await db.doc(STATE_DOC).get(); return clean(snap.exists ? snap.data() : null); }
    catch (e) { return clean(null); }
  }

  async function saveState(db, state) {
    if (!db) return;
    try { await db.doc(STATE_DOC).set(clean(state)); } catch (e) { /* the page keeps working without the store */ }
  }

  globalThis.MFWizard = { outcomeFor: outcomeFor, atlassianSites: atlassianSites, checkStep: checkStep,
                          nextIndex: nextIndex, loadState: loadState, saveState: saveState, KINDS: KINDS };
})();
```

- [ ] **Step 4: Run the tests**

Run: `cd <repo root> && node --test tests/wizard.test.mjs`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add <skill>/digest/wizard.js tests/wizard.test.mjs
git commit -m "Setup wizard: page logic for the live connector checks and saved progress"
```

---

### Task 3: The page: screens, mascots, scenes and motion

Load the `choreograph` skill before Step 3 (several elements move together: mascot walk, scene draw-in, tick hop).

**Files:**
- Modify: `<skill>/digest/build_wizard.py` (add `render(doctor, connectors) -> str`, `main(argv)`)
- Modify: `<skill>/digest/wizard.js` (add `start(doc)`: the screens)
- Test: `<skill>/digest/tests/test_build_wizard.py` (add class `Page`)

**Interfaces:**
- Consumes: `wizard_steps` (Task 1); `MFWizard.*` (Task 2); from `build_digest`: `esc(s)`, `DRAWN_KINDS`, `KIND_PARTS[kind](mood)`, `KIND_DEFS[kind]`, `MOODS = ("calm","sweat","sleepy","starry")`, `REACTIONS = ("happy","love","wow","wink","dizzy")`.
- Produces: `render(doctor: dict, connectors: dict) -> str` (a whole `<!doctype html>` page); CLI `--doctor --connectors --out`. In the page: symbols with ids `w-<kind>-<mood>` for every kind in `DRAWN_KINDS` and moods `calm`, `sweat`, `happy`, `starry`; `<script type="application/json" id="wizard-data">` holding `{"steps", "kinds"}` with every `<` written as `<`; `wizard.js` inline after it; elements `#screen-pick`, `#screen-step`, `#screen-ready`, `#cards`, `#trail`.

- [ ] **Step 1: Write the failing tests**

```python
class Page(unittest.TestCase):
    def page(self, doctor=DOCTOR, conn=CONN):
        return bw.render(doctor, conn)

    def test_every_essential_step_and_kind_is_on_the_page(self):
        p = self.page()
        for sid in ("folder", "calendar", "gmail", "slack", "projects"):
            self.assertIn(f'"id": "{sid}"', p)
        for kind in ("ticket", "nib", "pip"):
            self.assertIn(f'id="w-{kind}-calm"', p)
            self.assertIn(f'id="w-{kind}-happy"', p)

    def test_the_users_connector_names_go_in(self):
        self.assertIn('"server": "Atlassian MCP"', self.page())

    def test_doctor_text_cannot_break_out_of_the_data_block(self):
        evil = {"checks": [{"group": "core", "name": "Data folder", "status": "ok",
                            "detail": "</script><script>alert(1)</script>", "fix": "<b>"}]}
        p = self.page(evil)
        data = p.split('id="wizard-data">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<", data)
        self.assertEqual(json.loads(data)["steps"]["essentials"][0]["detail"], "</script><script>alert(1)</script>")

    def test_no_secret_value_can_appear(self):  # the builder never reads the environment or ~/.zshrc
        import os
        os.environ["TEMPO_API_TOKEN"] = "tok-SECRET-123"
        self.addCleanup(os.environ.pop, "TEMPO_API_TOKEN", None)
        self.assertNotIn("tok-SECRET-123", self.page())

    def test_dark_mode_reduced_motion_and_phone_width_rules_are_there(self):
        p = self.page()
        self.assertIn("prefers-color-scheme: dark", p)
        self.assertIn("prefers-reduced-motion: reduce", p)
        self.assertIn('name="viewport"', p)
        self.assertIn("<title>Morning fairy setup</title>", p)

    def test_cli_writes_the_page(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        (d / "doc.json").write_text(json.dumps(DOCTOR))
        (d / "conn.json").write_text(json.dumps(CONN))
        bw.main(["--doctor", str(d / "doc.json"), "--connectors", str(d / "conn.json"), "--out", str(d / "w.html")])
        self.assertTrue((d / "w.html").read_text().startswith("<!doctype html>"))
```

- [ ] **Step 2: Run them to see them fail**

Run: `cd <skill>/digest && python3 -I -B -m unittest discover -s tests -p test_build_wizard.py -v`
Expected: `AttributeError: module 'build_wizard' has no attribute 'render'`.

- [ ] **Step 3: Write `render`, `main`, and the screens**

Add to `build_wizard.py`:

```python
import build_digest as bd  # the brief's own mascot drawing code

WIZ_MOODS = ("calm", "sweat", "happy", "starry")
WIZ_JS = HERE / "wizard.js"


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
    return PAGE.format(symbols=mascot_symbols(), scenes=SCENES, css=CSS, data=data_block(doctor, connectors),
                       js=WIZ_JS.read_text(encoding="utf-8"))


def main(argv=None):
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
```

`PAGE`, `CSS` and `SCENES` are module-level strings in `build_wizard.py` (`PAGE` uses `{{`/`}}` for literal braces):

- `PAGE`: `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Morning fairy setup</title><style>{css}</style></head><body>{symbols}{scenes}<main class="wiz"><ol id="trail" aria-label="Setup steps"></ol><section id="screen-pick"></section><section id="screen-step" hidden></section><section id="screen-ready" hidden></section><section id="cards" aria-label="Optional extras"></section></main><script type="application/json" id="wizard-data">{data}</script><script>{js}</script></body></html>`
- `CSS`: tokens on `:root` (`--bg`, `--card`, `--ink`, `--muted`, `--accent`, `--ok`, `--warn`), redefined under `@media (prefers-color-scheme: dark){{:root:not([data-theme="light"]){{...}}}}` and `:root[data-theme="dark"]`; `body` has an explicit background; `.wiz` max-width 640px with 16px side padding; the trail is a flex row that wraps; motion classes `.walk` (mascot `transform: translateX` along the trail, 420ms, `cubic-bezier(.2,.8,.2,1)`), `.draw` (scene paths `stroke-dashoffset` to 0, 600ms), `.hop` (translateY -10px and back, 360ms) and `.spark`; and `@media (prefers-reduced-motion: reduce){{*{{animation:none!important;transition:none!important}}}}`.
- `SCENES`: hidden `<svg>` with one `<symbol>` per scene, ids `scene-folder`, `scene-calendar`, `scene-mail`, `scene-chat`, `scene-projects`, `scene-plug`, `scene-party`, each drawn with simple strokes in `currentColor` in a `0 0 120 80` box (a folder; a calendar page with two rings; an envelope; two speech bubbles; a clipboard with three ticked lines; a plug moving into a socket; confetti).

Add `start(doc)` to `wizard.js`, called at the bottom as `if (typeof document !== "undefined") start(document);`. It:

1. reads `JSON.parse(doc.getElementById("wizard-data").textContent)`;
2. `var mcp = await claude.use("mcp"); var db = await claude.use("db");` guarded with `typeof claude !== "undefined" ? ... : null` (each may be `null`: every screen still renders);
3. `state = await loadState(db)`; if `state.kind` is null shows `#screen-pick` (three buttons, each an `<svg><use href="#w-<kind>-calm"/></svg>` plus the name, the chosen one shown with `#w-<kind>-happy` and `.hop`), else goes straight to `nextIndex`;
4. renders one essential per `#screen-step`: the scene `<use href="#scene-...">` with `.draw`, the mascot with `.walk` to the trail stop, the title, one or two sentences, one main button;
   - mac steps: status `ok` shows a tick and "Next"; anything else shows the `fix` text with `textContent` and the line "When it's done, say “recheck my setup” to Claude";
   - connector steps: a "Check" button runs `checkStep` and shows, by outcome: ok: tick, `#w-<kind>-happy`, `.hop`, `.spark`, state saved as done; connect: "Add {server or the connector's name} in claude.ai → Settings → Connectors, then check again", with `#scene-plug`; reconnect: "Reconnect it in claude.ai → Settings → Connectors"; allow: "This page needs your OK to check it" and a button calling `claude.use("permissions")`/`permissions.manage()` if present; choose: "Pick which one to use in the prompt claude.ai shows, then check again"; failed: the message via `textContent`, `#w-<kind>-sweat`, "Check again";
   - a skippable step also has "Skip, I don't use Slack" (saves `skipped`);
5. after the last essential shows `#screen-ready` (`#scene-party`, `#w-<kind>-starry`, the line `make my first brief` in a `<code>` the user can copy);
6. always renders `#cards`: one card per optional item with its status; Tempo opens its three steps in the same step screen; the others show their `detail` and a link to their `readme` (only `https://` links).

Every value from the data block or a connector is set with `textContent`, never `innerHTML`.

- [ ] **Step 4: Run every test**

Run: `cd <repo root> && npm test`
Expected: all pass, including the 6 new `Page` tests and the Task 2 tests.

- [ ] **Step 5: Look at it**

Build a local preview with this repo's own doctor and stand-in names, and open it in the Browser pane at 375px and desktop, light and dark (without `claude.use` the connector steps show "connect", which is the expected offline view):

```bash
cd <skill>/digest && python3 -I doctor.py --json > /tmp/mf-doc.json; echo '{"calendar":"Google Calendar","gmail":"Gmail","slack":"Slack","atlassian":"Atlassian MCP"}' > /tmp/mf-conn.json && python3 -I build_wizard.py --doctor /tmp/mf-doc.json --connectors /tmp/mf-conn.json --out /tmp/mf-wizard.html
```

Check: no sideways scroll at 375px, the trail wraps, every screen readable in dark mode, nothing moves with reduced motion emulated.

- [ ] **Step 6: Commit**

```bash
git add <skill>/digest/build_wizard.py <skill>/digest/wizard.js <skill>/digest/tests/test_build_wizard.py
git commit -m "Setup wizard: the page, with the picked mascot, drawn scenes and motion"
```

---

### Task 4: Saving the mascot pick as the user's look (`save-look`)

**Files:**
- Modify: `<skill>/digest/build_wizard.py` (add `save_look(kind) -> Path` and the `save-look` command)
- Test: `<skill>/digest/tests/test_build_wizard.py` (add class `SaveLook`)

**Interfaces:**
- Consumes: `serve.clean_look(dict) -> dict | None`, `serve.write_look(dict) -> Path`, `serve.DIGEST` (the data folder), `build_digest.LOOK_DEFAULT`, `build_digest.read_look(path) -> dict | None`.
- Produces: `save_look(kind: str) -> Path`; CLI `python3 -I build_wizard.py save-look <kind>`, which prints the path or `STOP: ...` on stderr with exit 2.

- [ ] **Step 1: Write the failing tests**

```python
class SaveLook(unittest.TestCase):
    def setUp(self):
        import tempfile
        import serve
        self.serve, self.old = serve, serve.DIGEST
        serve.DIGEST = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: setattr(serve, "DIGEST", self.old))

    def test_a_drawn_kind_is_saved_with_the_other_look_values_kept(self):
        (self.serve.DIGEST / "look.json").write_text(json.dumps(dict(bw.bd.LOOK_DEFAULT, line="thick", mascot="ticket")))
        path = bw.save_look("nib")
        look = json.loads(path.read_text())
        self.assertEqual((look["mascot"], look["line"]), ("nib", "thick"))

    def test_with_no_look_yet_it_starts_from_the_default(self):
        look = json.loads(bw.save_look("pip").read_text())
        self.assertEqual(look["mascot"], "pip")
        self.assertEqual(look["animal"], bw.bd.LOOK_DEFAULT["animal"])

    def test_anything_else_stops_and_writes_nothing(self):
        for bad in ("clawd", "<img>", ""):
            with self.assertRaises(SystemExit):
                bw.main(["save-look", bad])
        self.assertFalse((self.serve.DIGEST / "look.json").exists())
```

- [ ] **Step 2: Run them to see them fail**

Run: `cd <skill>/digest && python3 -I -B -m unittest discover -s tests -p test_build_wizard.py -v`
Expected: `AttributeError: ... 'save_look'`.

- [ ] **Step 3: Implement**

```python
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
```

In `main`, before the argument parser: `if argv and argv[0] == "save-look": print(save_look(argv[1] if len(argv) > 1 else "")); return`. Make `main` read `argv = sys.argv[1:] if argv is None else argv` first.

- [ ] **Step 4: Run every test**

Run: `cd <repo root> && npm test`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add <skill>/digest/build_wizard.py <skill>/digest/tests/test_build_wizard.py
git commit -m "Setup wizard: save the picked mascot as the look, through the helper's look rules"
```

---

### Task 5: Teach Claude the setup route; docs and version

**Files:**
- Modify: `<skill>/SKILL.md` (a new "Setup with your mascot" section near the top of the setup guidance; version line)
- Modify: `<skill>/digest/doctor.py:243-244` (the closing line names the wizard)
- Modify: `README.md` (a short "Set up with your mascot" section above "Quick start"'s manual steps), `CHANGELOG.md`, `package.json`, `.claude-plugin/marketplace.json`, `plugins/morning-fairy/.claude-plugin/plugin.json`
- Test: `<skill>/digest/tests/test_doctor.py` (the closing line)

**Interfaces:**
- Consumes: the CLIs from Tasks 3 and 4.
- Produces: the instructions Claude follows for "set up morning fairy", "/morning-fairy setup" and "recheck my setup".

- [ ] **Step 1: Write the failing doctor test** (add to `test_doctor.py`, matching that file's existing way of capturing `main()` output)

```python
    def test_the_closing_line_points_at_the_wizard(self):
        out = io.StringIO()
        with redirect_stdout(out):
            doctor.main([])
        self.assertIn("set up morning fairy", out.getvalue())
        self.assertIn("mascot", out.getvalue())
```

- [ ] **Step 2: Run it to see it fail**

Run: `cd <skill>/digest && python3 -I -B -m unittest discover -s tests -p test_doctor.py -v`
Expected: FAIL on `"mascot"`.

- [ ] **Step 3: Write the changes**

`doctor.py`, the two closing prints become:

```python
    print("\nConnectors (calendar, email, chat, Jira) are checked by Claude, not by this script:")
    print('say "set up morning fairy" in Claude Code, and your mascot walks you through the rest.')
```

`SKILL.md`, new section (keep the wording, it is what Claude follows):

```markdown
## Setup with your mascot (1.31.0)

When the user says "set up morning fairy" or `/morning-fairy setup`:

1. Run `python3 -I <skill>/digest/doctor.py --json > <scratchpad>/doctor.json`.
2. Write `<scratchpad>/connectors.json` as `{"calendar", "gmail", "slack", "atlassian"}`: for each, the display name
   of that claude.ai connector in this session (Google Calendar, Gmail, Slack, the Atlassian one), or null when this
   session has none. Use the names exactly as the session lists them.
3. Run `python3 -I <skill>/digest/build_wizard.py --doctor <scratchpad>/doctor.json --connectors <scratchpad>/connectors.json --out <scratchpad>/setup-wizard.html`.
4. Publish it as an Artifact with `capabilities: {"db": {}, "mcp": {"servers": [...]}}`, one server entry per
   non-null connector with only its check tool: Google Calendar `list_calendars`, Gmail `list_labels`, Slack
   `slack_read_user_profile`, Atlassian `getAccessibleAtlassianResources`. Open it.
5. If publishing is not possible, say so and walk the user through `doctor.py` and the README instead.

When the user says "recheck my setup": read the page's `setup/state` document (ArtifactData `get`), re-run steps
1-3 and publish to the same Artifact. When `kind` in that document is set and differs from the look, run
`python3 -I <skill>/digest/build_wizard.py save-look <kind>`. Offer to fix what the checks show (create the data
folder, draft clients.json with the user); never ask for a token in chat: point to the hidden-paste command in the
README's Tempo section.
```

`README.md`, above the manual setup steps:

```markdown
### Set up with your mascot (since 1.31.0)

Say **"set up morning fairy"** in Claude Code. Claude checks your Mac, then opens a page where the mascot you pick
walks you through the essentials one step at a time (your data folder, Google Calendar, Gmail, Slack, your projects)
and checks each one for real: the page asks each connector one harmless read-only question and shows only "connected"
or not, never your mail, events or messages. Tempo hours and the other extras wait as cards for whenever you want
them. When you have done a step on your Mac, say "recheck my setup".
```

`CHANGELOG.md`, at the top:

```markdown
- **1.31.0** (2026-12-xx): a setup wizard. Say "set up morning fairy" and Claude publishes a page where the mascot you
  pick walks you through the essentials, checking each connector live with one read-only call and showing only
  connected or not, then offers Tempo hours and the other extras as cards. Steps on your Mac come from `doctor.py`;
  "recheck my setup" re-runs them. The pick becomes your brief's look. New: `digest/build_wizard.py`, `digest/wizard.js`.
```

Bump `1.30.0` → `1.31.0` in the four version files.

- [ ] **Step 4: Run every test**

Run: `cd <repo root> && npm test`
Expected: all pass (the manifest-consistency test checks the four versions agree).

- [ ] **Step 5: Commit**

```bash
git add <skill>/SKILL.md <skill>/digest/doctor.py <skill>/digest/tests/test_doctor.py README.md CHANGELOG.md package.json .claude-plugin/marketplace.json plugins/morning-fairy/.claude-plugin/plugin.json
git commit -m "morning-fairy 1.31.0: set up with your mascot"
```

---

### Task 6: One real run, review, PR

**Files:** none new (fixes go back into the files above).

- [ ] **Step 1: Publish for real**, following the SKILL.md section from Task 5 in this session, against the maintainer's own connectors. Expected: Calendar, Gmail and Slack tick; the Tempo card's Atlassian step lists the sites.
- [ ] **Step 2: Exercise every outcome you can without breaking anything:** decline the page's connector prompt once (allow message), pick a mascot, skip Slack, reload (progress kept), then `ArtifactData get setup/state` shows `{kind, steps}` only.
- [ ] **Step 3: Look at it** at 375px and desktop, light and dark, and with reduced motion; keep the screenshots in the PR description.
- [ ] **Step 4: Run `save-look`** with the picked kind against a temp `MORNING_FAIRY_HOME` and confirm `look.json` changed only its `mascot`.
- [ ] **Step 5: Code review** by a fresh reviewer (Sonnet), on the whole branch diff; fix what it finds; `npm test` again.
- [ ] **Step 6: Push, open the PR, wait for CI on all three runners, squash-merge, and delete the branch only after the PR reads `merged: true`.**
