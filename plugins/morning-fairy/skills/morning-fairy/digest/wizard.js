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
    if (!Array.isArray(list)) return [];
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

  // ---- your projects, typed on the page. Claude turns them into clients.json (build_wizard.py save-projects). ----
  var PROJECTS_DOC = "setup/projects";
  var CTRL = /[\u0000-\u001f\u007f]/;
  function tidy(v, max) {
    if (typeof v !== "string" || CTRL.test(v)) return "";
    var t = v.replace(/\s+/g, " ").trim();
    return t.length <= max ? t : "";
  }
  function splitFolders(line) {
    return String(line || "").split(",").map(function (f) { return f.trim(); }).filter(Boolean);
  }
  function cleanProjects(list) {
    var out = [], seen = {};
    (Array.isArray(list) ? list : []).forEach(function (p) {
      if (!p || typeof p !== "object" || out.length >= 12) return;
      var name = tidy(p.name, 40), key = name.toLowerCase();
      if (!name || seen[key]) return;
      seen[key] = true;
      var folders = [];
      (Array.isArray(p.folders) ? p.folders : []).forEach(function (f) {
        var t = tidy(f, 60);
        if (t && folders.indexOf(t) < 0 && folders.length < 6) folders.push(t);
      });
      out.push({ name: name, folders: folders });
    });
    return out;
  }
  async function loadProjects(db) {
    if (!db) return [];
    try { var snap = await db.doc(PROJECTS_DOC).get(); return cleanProjects(snap.exists ? (snap.data() || {}).projects : []); }
    catch (e) { return []; }
  }
  async function saveProjects(db, list) {
    if (!db) return false;
    try { await db.doc(PROJECTS_DOC).set({ projects: cleanProjects(list) }); return true; } catch (e) { return false; }
  }

  // ---- the screens (Task 3). Everything from the data block or a connector is set with textContent. ----

  var NAMES = { ticket: "Ticket", nib: "Nib", pip: "Pip" };
  var COPY = {
    folder: { scene: "scene-folder", say: "First, a folder on your Mac where your briefs and settings live.",
              ok: "Your data folder is ready." },
    calendar: { scene: "scene-calendar", say: "Your calendar tells me the shape of your day: meetings, gaps, the busy bits." },
    gmail: { scene: "scene-mail", say: "Email tells me what is waiting on you. I only ever read; I never send anything." },
    slack: { scene: "scene-chat", say: "Slack shows me the threads you are part of. Skip this if your team doesn't use it." },
    projects: { scene: "scene-projects", say: "Last one: a short list of your projects, so I know which work is which.",
                ok: "Your projects are set up.", todo: "Say “set up my projects” to Claude and it drafts the list with you." },
    "tempo-tokens": { scene: "scene-projects", say: "Tempo needs two tokens saved on your Mac: one from Tempo, one from Jira.",
                      ok: "Your tokens are saved.", todo: "Follow the hidden-paste steps in the README's Tempo section, so no token ever goes through a chat." },
    "tempo-atlassian": { scene: "scene-plug", say: "The Atlassian connector lets me read your Jira work items." },
    "tempo-route": { scene: "scene-folder", say: "Finally, tell morning fairy to log hours through Tempo's own API.",
                     ok: "Logging through Tempo's API is on.", todo: "Say “turn on the Tempo API route” to Claude." }
  };
  var SAY = {
    connect: function (n) { return "I can't see " + n + " yet. In claude.ai, open Settings → Connectors, add " + n + ", then check again."; },
    reconnect: function (n) { return n + " needs signing in again. In claude.ai, open Settings → Connectors and reconnect it."; },
    allow: function () { return "This page needs your OK to ask that connector one read-only question."; },
    choose: function () { return "You have more than one of these. Pick which one to use in the prompt claude.ai shows, then check again."; }
  };

  function el(doc, tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function svgUse(doc, id, cls, label) {
    var NS = "http://www.w3.org/2000/svg";
    var s = doc.createElementNS(NS, "svg");
    s.setAttribute("viewBox", id.indexOf("scene-") === 0 ? "0 0 120 80" : "0 0 64 64");
    if (cls) s.setAttribute("class", cls);
    if (label) { s.setAttribute("role", "img"); s.setAttribute("aria-label", label); } else s.setAttribute("aria-hidden", "true");
    var u = doc.createElementNS(NS, "use");
    u.setAttribute("href", "#" + id);
    s.appendChild(u);
    return s;
  }
  function scene(doc, id) {
    var NS = "http://www.w3.org/2000/svg";
    var s = doc.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 120 80");
    s.setAttribute("class", "scene");
    s.setAttribute("aria-hidden", "true");
    var src = doc.getElementById(id);
    if (src) Array.prototype.forEach.call(src.childNodes, function (n) { s.appendChild(n.cloneNode(true)); });
    return s;
  }
  function button(doc, text, primary, onClick) {
    var b = el(doc, "button", primary ? "primary" : "", text);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }
  function replay(node, cls) {  // restart a one-shot animation class
    node.classList.remove(cls); void node.getBoundingClientRect(); node.classList.add(cls);
  }

  async function start(doc) {
    var data = JSON.parse(doc.getElementById("wizard-data").textContent);
    var C = typeof claude !== "undefined" && claude && claude.use ? claude : null;
    var mcp = null, db = null, perms = null;
    var state = { kind: null, steps: {} };
    var ess = data.steps.essentials, cards = data.steps.optional;
    var screens = { pick: doc.getElementById("screen-pick"), step: doc.getElementById("screen-step"),
                    ready: doc.getElementById("screen-ready") };
    var trail = doc.getElementById("trail");
    var flow = null;  // {steps, i, done()}
    var walker = null;
    var busy = false;  // one step change at a time: a double click must not skip a step
    var loaded = false;  // cards stay inert until the saved progress is read

    function show(name) {
      Object.keys(screens).forEach(function (k) { screens[k].hidden = k !== name; });
      replay(screens[name], "enter");
    }
    function mascot(mood, cls, label) { return svgUse(doc, "w-" + (state.kind || "ticket") + "-" + mood, cls, label); }
    function save() { return saveState(db, state); }

    function drawTrail() {
      trail.textContent = "";
      var here = flow && flow.steps === ess ? flow.i : (nextIndex(ess, state.steps, 0));
      ess.forEach(function (s, i) {
        var li = el(doc, "li", state.steps[s.id] === "done" || state.steps[s.id] === "skipped" ? "done" : (i === here ? "here" : ""),
                    state.steps[s.id] ? "✓" : String(i + 1));
        li.title = s.title;
        li.setAttribute("aria-label", s.title + (state.steps[s.id] ? " (done)" : ""));
        trail.appendChild(li);
      });
      if (!state.kind) return;
      // one walker, kept between redraws so its move along the trail animates
      if (!walker || walker.dataset.kind !== state.kind) {
        if (walker) walker.remove();
        walker = mascot("calm", "walker", null);
        walker.dataset.kind = state.kind;
        trail.parentNode.insertBefore(walker, trail);
      }
      walker.style.transform = "translateX(" + (Math.min(here, ess.length - 1) * 36 - 3) + "px)";
    }

    function pick() {
      var s = screens.pick; s.textContent = "";
      s.appendChild(el(doc, "h2", "", "Hello! Who would you like as your guide?"));
      s.appendChild(el(doc, "p", "muted", "Your pick also becomes the mascot on your morning brief. You can change it later in the Look panel."));
      var row = el(doc, "div", "picks");
      data.kinds.forEach(function (k) {
        var b = button(doc, "", false, async function () {
          state.kind = k; await save();
          Array.prototype.forEach.call(row.children, function (c) {
            c.setAttribute("aria-pressed", "false");
            c.replaceChild(svgUse(doc, "w-" + c.dataset.kind + "-calm", null, NAMES[c.dataset.kind]), c.firstChild);
          });
          b.setAttribute("aria-pressed", "true");
          b.replaceChild(mascot("happy", null, NAMES[k]), b.firstChild);
          replay(b.firstChild, "hop");
          go.disabled = false;
        });
        b.setAttribute("aria-pressed", "false");
        b.dataset.kind = k;
        b.appendChild(svgUse(doc, "w-" + k + "-calm", null, NAMES[k]));
        b.appendChild(el(doc, "span", "", NAMES[k] || k));
        row.appendChild(b);
      });
      s.appendChild(row);
      var go = button(doc, "Let’s go", true, function () { begin(ess, 0, ready); });
      go.disabled = true;
      var btns = el(doc, "div", "btns"); btns.appendChild(go); s.appendChild(btns);
      show("pick");
    }

    function begin(steps, from, done) {
      flow = { steps: steps, i: nextIndex(steps, state.steps, from), done: done };
      step();
    }
    async function advance(status) {
      if (busy || !flow) return;
      busy = true;
      try {
        var s = flow.steps[flow.i];
        state.steps[s.id] = status; await save();
        flow.i = nextIndex(flow.steps, state.steps, flow.i + 1);
        step();
      } finally { busy = false; }
    }
    function home() {  // where a finished flow goes back to: the essentials until they are done, then the ready screen
      return nextIndex(ess, state.steps, 0) < ess.length ? begin(ess, 0, ready) : ready();
    }

    function step() {
      if (flow.i >= flow.steps.length) { var d = flow.done; flow = null; drawTrail(); return d(); }
      var s = flow.steps[flow.i], copy = COPY[s.id] || {}, scr = screens.step;
      scr.textContent = "";
      drawTrail();
      if (flow.steps === ess) scr.appendChild(el(doc, "p", "muted", "Step " + (flow.i + 1) + " of " + ess.length));
      scr.appendChild(el(doc, "h2", "", s.title));
      var pic = scene(doc, copy.scene || "scene-folder");
      scr.appendChild(pic);
      function swapScene(id) { var n = scene(doc, id); scr.replaceChild(n, pic); pic = n; }
      var stage = el(doc, "div", "stage");
      var guide = mascot("calm", "guide", NAMES[state.kind] || "Your guide");
      stage.appendChild(guide);
      var bubble = el(doc, "div", "bubble");
      bubble.appendChild(el(doc, "p", "", copy.say || ""));
      var status = el(doc, "p", "status", "");
      status.setAttribute("role", "status");
      bubble.appendChild(status);
      stage.appendChild(bubble);
      scr.appendChild(stage);
      var btns = el(doc, "div", "btns");
      scr.appendChild(btns);
      function face(mood) { var g = mascot(mood, "guide", NAMES[state.kind] || "Your guide"); stage.replaceChild(g, stage.firstChild); return g; }
      function cheer(text, keep) {
        status.className = "status ok"; status.textContent = text;
        if (keep) { state.steps[s.id] = "done"; save(); }  // a passed live check counts even if the page closes now
        var g = face("happy"); replay(g, "hop"); stage.classList.add("spark");
        btns.textContent = "";
        btns.appendChild(button(doc, "Next", true, function () { advance("done"); }));
      }

      if (s.kind === "mac") {
        if (s.status === "ok") cheer("✓ " + (copy.ok || "Done."));
        else {
          face("sweat");
          status.className = "status bad";
          status.textContent = copy.todo || "This needs a fix on your Mac.";
          if (s.fix) { var f = el(doc, "p", "fix", s.fix); bubble.appendChild(f); }
          bubble.appendChild(el(doc, "p", "muted", "When it’s done, say “recheck my setup” to Claude and this page updates."));
          btns.appendChild(button(doc, "Skip for now", false, function () { advance("skipped"); }));
        }
      } else {
        var name = s.server || s.title;
        var check = button(doc, "Check " + s.title, true, async function () {
          check.disabled = true; status.className = "status"; status.textContent = "Checking…";
          var mine = flow;
          var r = await checkStep(mcp, s);
          if (flow !== mine || !mine || mine.steps[mine.i] !== s) return;  // the user moved on while it was checking
          check.disabled = false;
          if (r.outcome === "ok") {
            cheer("✓ Connected.", true);
            if (r.sites && r.sites.length) {
              bubble.appendChild(el(doc, "p", "muted", "It reaches these sites:"));
              var ul = el(doc, "ul", "sites");
              r.sites.forEach(function (u) { ul.appendChild(el(doc, "li", "", u)); });
              bubble.appendChild(ul);
            }
            return;
          }
          face("sweat");
          status.className = "status bad";
          status.textContent = r.outcome === "failed" ? "It answered with a problem: " + r.message
                                                      : (SAY[r.outcome] || SAY.connect)(name);
          if (r.outcome === "connect" || r.outcome === "reconnect") swapScene("scene-plug");
          if (r.outcome === "allow" && perms && perms.manage) {
            btns.appendChild(button(doc, "Open this page’s permissions", false, function () { Promise.resolve().then(function () { return perms.manage(); }).catch(function () {}); }));
          }
          check.textContent = "Check again";
        });
        btns.appendChild(check);
        if (s.skippable) btns.appendChild(button(doc, "Skip, I don’t use " + s.title, false, function () { advance("skipped"); }));
      }
      show("step");
    }

    function ready() {
      var s = screens.ready; s.textContent = "";
      s.appendChild(scene(doc, "scene-party"));
      var stage = el(doc, "div", "stage");
      var g = mascot("starry", "guide", NAMES[state.kind] || "Your guide");
      stage.appendChild(g);
      var bubble = el(doc, "div", "bubble");
      bubble.appendChild(el(doc, "h2", "", "You’re all set!"));
      var p = el(doc, "p", "", "Say ");
      p.appendChild(el(doc, "code", "", "make my first brief"));
      p.appendChild(doc.createTextNode(" to Claude, and I’ll draw your first morning."));
      bubble.appendChild(p);
      stage.appendChild(bubble);
      s.appendChild(stage);
      var btns = el(doc, "div", "btns");
      btns.appendChild(button(doc, "Go through the steps again", false, function () { state.steps = {}; save(); begin(ess, 0, ready); }));
      s.appendChild(btns);
      show("ready");
      replay(g, "hop");
      drawCards();
    }

    function drawCards() {
      var box = doc.getElementById("cards"); box.textContent = "";
      box.appendChild(el(doc, "h3", "", "Extras, whenever you like"));
      cards.forEach(function (c) {
        var d = el(doc, "div", "opt");
        d.appendChild(el(doc, "strong", "", c.title));
        d.appendChild(el(doc, "p", "status " + (c.status === "ok" ? "ok" : ""), c.status === "ok" ? "✓ On" : "Not set up"));
        if (c.detail && !c.steps) d.appendChild(el(doc, "p", "muted", c.detail));
        if (c.steps) {
          var go = button(doc, c.status === "ok" ? "Check it" : "Set it up", false, function () {
            if (!loaded) return;
            c.steps.forEach(function (t) { delete state.steps[t.id]; });  // a card always walks its steps again
            begin(c.steps, 0, home);
          });
          go.disabled = !loaded;
          d.appendChild(go);
        } else if (typeof c.readme === "string" && c.readme.indexOf("https://") === 0) {
          var a = el(doc, "a", "", "How to turn it on");
          a.href = c.readme; a.target = "_blank"; a.rel = "noopener noreferrer";
          d.appendChild(a);
        }
        box.appendChild(d);
      });
    }

    // first paint without any capability, then light up
    drawCards();
    if (C) {
      try { mcp = await C.use("mcp"); } catch (e) { mcp = null; }
      try { db = await C.use("db"); } catch (e) { db = null; }
      try { perms = await C.use("permissions"); } catch (e) { perms = null; }
    }
    state = await loadState(db);
    // a Mac-side step the doctor no longer sees as ok is not done, whatever was saved before
    ess.concat.apply(ess, cards.map(function (c) { return c.steps || []; })).forEach(function (t) {
      if (t.kind === "mac" && t.status !== "ok" && state.steps[t.id] === "done") delete state.steps[t.id];
    });
    loaded = true;
    drawCards();
    if (!state.kind) return pick();
    var i = nextIndex(ess, state.steps, 0);
    if (i >= ess.length) return ready();
    begin(ess, i, ready);
  }

  globalThis.MFWizard = { outcomeFor: outcomeFor, atlassianSites: atlassianSites, checkStep: checkStep,
                          nextIndex: nextIndex, loadState: loadState, saveState: saveState, KINDS: KINDS, start: start,
                          cleanProjects: cleanProjects, splitFolders: splitFolders, loadProjects: loadProjects,
                          saveProjects: saveProjects };
  if (typeof document !== "undefined") start(document);
})();
