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
      case "not_granted": case "consent_required": return "allow";
      case "server_unavailable": return "later";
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
    var out = { kind: o && KINDS.indexOf(o.kind) >= 0 ? o.kind : null, steps: steps };
    if (o && o.lookDone === true && out.kind) out.lookDone = true;  // Claude saved this pick as the look already
    return out;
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
  function cleanSite(v) {  // what people paste ("https://acme.atlassian.net/jira/...") becomes "acme.atlassian.net"
    if (typeof v !== "string") return "";
    var t = v.trim().toLowerCase().replace(/^https?:\/\//, "").split("/")[0];
    return t.length <= 100 && /^[a-z0-9][a-z0-9-]*(\.[a-z0-9-]+)*\.[a-z]{2,}$/.test(t) ? t : "";
  }
  async function loadTempo(db) {  // the site saved on the Tempo step, so a reload before "recheck" still shows it
    var none = { jira_site: "", eu: false };
    if (!db) return none;
    try {
      var snap = await db.doc("setup/tempo").get(), d = snap.exists ? snap.data() || {} : {};
      var site = cleanSite(d.jira_site);
      return site ? { jira_site: site, eu: d.eu === true } : none;
    } catch (e) { return none; }
  }
  function filterProjects(gcp, query, cap) {
    var q = String(query || "").trim().toLowerCase();
    return (Array.isArray(gcp) ? gcp : []).filter(function (g) {
      return g && (!q || String(g.name).toLowerCase().indexOf(q) >= 0 || String(g.id).toLowerCase().indexOf(q) >= 0);
    }).slice(0, cap);
  }
  function addFolderWord(line, word) {
    var words = splitFolders(line);
    if (words.indexOf(word) < 0) words.push(word);
    return words.join(", ");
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

  // ---- the hill: five signposts on a path to your brief's house; the sun rises with each step done ----
  var HILL = { W: 640, H: 210 };
  function ground(x) { return 158 + 9 * Math.sin(x / HILL.W * Math.PI * 1.7 + 0.5); }
  function back(x) { return 136 + 14 * Math.sin(x / HILL.W * Math.PI * 2.3 + 2); }
  function signX(i) { return 70 + i * 112; }
  var CLOUDS = [[420, 12, 1, "a"], [540, 46, 0.7, "b"]];  // x, y, scale; the cloud path spans 66 x 30 at scale 1
  function sunAt(f) {  // f = share of the essentials done, 0..1: low on the left at dawn, high over the hill by the end
    var t = Math.max(0, Math.min(1, f));
    if (t === 0) return { x: 0, y: 140 };  // dawn: half over the hill's left edge, clear of the first signpost
    return { x: Math.round(40 + t * 260), y: Math.round(62 - t * 30) };  // then above the signposts, climbing
  }
  function line(fn, a, b, step) {
    var d = "";
    for (var x = a; x <= b; x += step) d += (d ? "L" : "M") + x.toFixed(0) + " " + fn(x).toFixed(1);
    return d;
  }

  // ---- the screens (Task 3). Everything from the data block or a connector is set with textContent. ----

  var NAMES = { ticket: "Ticket", nib: "Nib", pip: "Pip" };
  var COPY = {
    folder: { scene: "scene-folder", say: "First, a folder on your Mac where your briefs and settings live.",
              ok: "Your data folder is ready." },
    calendar: { scene: "scene-calendar", say: "Your calendar tells me the shape of your day: meetings, gaps, the busy bits." },
    gmail: { scene: "scene-mail", say: "Email tells me what is waiting on you. I only ever read; I never send anything." },
    slack: { scene: "scene-chat", say: "Slack shows me the threads you are part of. Skip this if your team doesn't use it." },
    projects: { scene: "scene-projects", say: "Last one: which projects do you work on? Then I know which work is which.",
                ok: "Your projects are set up.", todo: "Your projects file needs a fix first. Say “fix my projects file” to Claude." },
    "tempo-tokens": { scene: "scene-projects", say: "To log hours for you, I need two keys from Tempo and Jira, kept on your Mac. Never paste them into a chat.",
                      ok: "Your tokens are saved." },
    "tempo-atlassian": { scene: "scene-plug", say: "The Atlassian connector lets me read your Jira work items." },
    "tempo-route": { scene: "scene-calendar", say: "Last bit: which Jira site holds your Tempo timesheet?",
                     ok: "Hours go straight into Tempo now, no browser needed." }
  };
  var SAY = {
    connect: function (n) { return "I can't see " + n + " yet. In claude.ai, open Settings → Connectors and add " + n + ". Then say “recheck my setup” to Claude, so this page learns about it."; },
    reconnect: function (n) { return n + " needs signing in again. In claude.ai, open Settings → Connectors and reconnect it."; },
    allow: function () { return "This page needs your OK to ask that connector one read-only question."; },
    later: function (n) { return n + " is busy right now. Wait a moment, then check again."; },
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
    var projectsSaved = false, celebrated = false, atlSites = [];

    function show(name) {
      Object.keys(screens).forEach(function (k) { screens[k].hidden = k !== name; });
      replay(screens[name], "enter");
    }
    function mascot(mood, cls, label) { return svgUse(doc, "w-" + (state.kind || "ticket") + "-" + mood, cls, label); }
    function save() { return saveState(db, state); }

    var NS = "http://www.w3.org/2000/svg";
    var hill = doc.getElementById("hill"), sun = null, signs = [], house = null;
    function svgEl(tag, attrs, parent) {
      var e = doc.createElementNS(NS, tag);
      Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
      if (parent) parent.appendChild(e);
      return e;
    }
    function buildHill() {  // drawn once; drawTrail only moves the sun, the walker and the sign states
      if (!hill) return;
      var seed = 7, rnd = function (a, b) { seed = (seed * 9301 + 49297) % 233280; return a + (b - a) * seed / 233280; };
      var stars = svgEl("g", { "class": "stars" }, hill);
      for (var i = 0; i < 24; i++) svgEl("circle", { cx: rnd(8, 632).toFixed(0), cy: rnd(6, 110).toFixed(0), r: rnd(0.6, 1.6).toFixed(1), opacity: rnd(0.3, 0.8).toFixed(2) }, stars);
      CLOUDS.forEach(function (c) {
        var g = svgEl("g", { "class": "drift " + c[3] }, hill);
        svgEl("path", { "class": "cloud", transform: "translate(" + c[0] + " " + c[1] + ") scale(" + c[2] + ")",
                        d: "M8 30C-2 30-2 16 9 16 9 6 22 2 28 10 32 0 50 2 50 14 60 12 64 30 54 30Z" }, g);
      });
      sun = svgEl("g", { id: "sun" }, hill);
      svgEl("path", { "class": "rays", d: "M0-36v-9M0 36v9M-36 0h-9M36 0h9M-25-25l-6-6M25 25l6 6M-25 25l-6 6M25-25l6-6" }, svgEl("g", {}, sun));
      svgEl("circle", { "class": "c", r: 22 }, sun);
      svgEl("path", { "class": "face", d: "M-8-3v3M8-3v3M-6 7q6 5 12 0" }, sun);
      svgEl("circle", { cx: -13, cy: 5, r: 3, fill: "#f39aa8", opacity: ".7" }, sun);
      svgEl("circle", { cx: 13, cy: 5, r: 3, fill: "#f39aa8", opacity: ".7" }, sun);
      svgEl("path", { "class": "hill2", d: line(back, -10, 650, 10) + "L650 " + HILL.H + "L-10 " + HILL.H + "Z" }, hill);
      svgEl("path", { "class": "hill", d: line(ground, -10, 650, 10) + "L650 " + HILL.H + "L-10 " + HILL.H + "Z" }, hill);
      var hatch = "";
      for (var k = 0; k < 18; k++) { var hx = rnd(10, 630), hy = ground(hx) + rnd(16, 40); hatch += "M" + hx.toFixed(0) + " " + hy.toFixed(0) + "l-6 7"; }
      svgEl("path", { "class": "hatch", d: hatch }, hill);
      svgEl("path", { "class": "path", d: line(function (x) { return ground(x) - 3; }, 40, 600, 8) }, hill);
      var ff = svgEl("g", { "class": "ff" }, hill);
      for (var f = 0; f < 8; f++) svgEl("circle", { cx: rnd(20, 620).toFixed(0), cy: rnd(120, 200).toFixed(0), r: "2.2", style: "animation-delay:" + (-f * 0.7) + "s" }, ff);
      var hxp = 604, hyp = ground(hxp) - 2;
      house = svgEl("g", { "class": "house", transform: "translate(" + hxp + " " + hyp.toFixed(1) + ")" }, hill);
      svgEl("path", { d: "M-20 0V-28L0-46 20-28V0Z" }, house);
      svgEl("path", { d: "M-24-25L0-49 24-25", fill: "none" }, house);
      svgEl("path", { d: "M8-40V-50H14V-34" }, house);
      svgEl("rect", { "class": "win", x: -8, y: -24, width: 11, height: 11, rx: 2 }, house);
      svgEl("path", { "class": "smoke", d: "M11-54q-5-6 0-12" }, house);
      var lbl = svgEl("text", { "class": "houselabel", x: hxp, y: (hyp + 24).toFixed(0) }, hill);
      lbl.textContent = "your brief";
      signs = ess.map(function (st, i) {
        var x = signX(i), y = ground(x) - 3, g = svgEl("g", { "class": "sign" }, hill);
        svgEl("line", { "class": "post", x1: x, y1: y, x2: x, y2: y - 30 }, g);
        svgEl("rect", { "class": "board", x: x - 17, y: y - 50, width: 34, height: 23, rx: 4, transform: "rotate(" + (i % 2 ? 3 : -3) + " " + x + " " + (y - 38) + ")" }, g);
        var t = svgEl("text", { x: x, y: y - 33 }, g);
        var tick = svgEl("path", { "class": "tick", d: "M" + (x - 7) + " " + (y - 39) + "l5 5 9-10" }, g);
        return { g: g, t: t, tick: tick, i: i };
      });
    }
    function drawTrail() {
      trail.textContent = "";
      var here = flow && flow.steps === ess ? flow.i : (nextIndex(ess, state.steps, 0));
      var doneCount = 0;
      ess.forEach(function (s, i) {
        var finished = state.steps[s.id] === "done" || state.steps[s.id] === "skipped";
        if (finished) doneCount++;
        var li = el(doc, "li", "", s.title + (finished ? " (done)" : i === here ? " (now)" : ""));
        trail.appendChild(li);
        var sg = signs[i];
        if (sg) {
          sg.g.setAttribute("class", "sign" + (finished ? " done" : i === here ? " here" : ""));
          sg.t.textContent = finished ? "" : String(i + 1);
          sg.tick.style.display = finished ? "" : "none";
        }
      });
      var all = doneCount >= ess.length;
      if (sun) { var p = sunAt(doneCount / ess.length); sun.style.transform = "translate(" + p.x + "px," + p.y + "px)"; }
      if (house) house.setAttribute("class", "house" + (all ? " lit" : ""));
      if (!state.kind || !hill) return;
      // one walker, kept between redraws so its walk along the path animates
      if (!walker || walker.getAttribute("data-kind") !== state.kind) {
        if (walker) walker.remove();
        walker = svgEl("g", { id: "walker", "data-kind": state.kind }, hill);
        svgEl("use", { href: "#w-" + state.kind + "-calm", x: -22, y: -44, width: 44, height: 44 }, walker);
      }
      var wx = all || here >= ess.length ? 568 : signX(here) + 24, wy = ground(wx) - 2;
      var was = walker.style.transform, now = "translate(" + wx.toFixed(0) + "px," + wy.toFixed(1) + "px)";
      if (was && was !== now) replay(walker, "walking");
      walker.style.transform = now;
    }
    function setWalkerMood(mood) {
      if (walker && walker.firstChild) walker.firstChild.setAttribute("href", "#w-" + state.kind + "-" + mood);
    }
    function burst(anchor, n) {  // petals and pollen from the mascot, once
      var reduce = doc.defaultView && doc.defaultView.matchMedia && doc.defaultView.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (reduce || !anchor || !anchor.getBoundingClientRect) return;
      var r = anchor.getBoundingClientRect(), host = doc.body;
      for (var i = 0; i < n; i++) {
        var d = el(doc, "span", "burst" + (i % 3 === 0 ? " g" : ""));
        var a = Math.PI * 2 * i / n + (i % 2) * 0.3, dist = 60 + (i * 37) % 70;
        d.style.left = (r.left + r.width / 2 + (doc.defaultView.scrollX || 0)) + "px";
        d.style.top = (r.top + r.height / 3 + (doc.defaultView.scrollY || 0)) + "px";
        d.style.setProperty("--dx", (Math.cos(a) * dist).toFixed(0) + "px");
        d.style.setProperty("--dy", (Math.sin(a) * dist - 30).toFixed(0) + "px");
        d.style.animationDelay = ((i % 4) * 30) + "ms";
        d.addEventListener("animationend", function () { this.remove(); });
        host.appendChild(d);
      }
    }
    function petals() {
      var box = doc.getElementById("petals");
      if (!box) return;
      for (var i = 0; i < 9; i++) {
        var pe = el(doc, "span", "petal");
        pe.style.left = ((i * 37 + 11) % 100) + "%";
        pe.style.animationDuration = (13 + (i * 7) % 9) + "s";
        pe.style.animationDelay = (-(i * 2.3)) + "s";
        pe.style.setProperty("--sway", ((i % 2 ? 1 : -1) * (30 + (i * 13) % 50)) + "px");
        pe.style.transform = "scale(" + (0.7 + (i % 3) * 0.2) + ")";
        box.appendChild(pe);
      }
    }

    function pick() {
      var s = screens.pick; s.textContent = "";
      s.appendChild(el(doc, "h2", "", "Hello! Who would you like as your guide?"));
      s.appendChild(el(doc, "p", "muted", "Your pick also becomes the mascot on your morning brief. You can change it later in the Look panel."));
      var row = el(doc, "div", "picks");
      data.kinds.forEach(function (k) {
        var b = button(doc, "", false, async function () {
          state.kind = k; delete state.lookDone; await save(); drawTrail();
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

    function copyButton(text) {  // copies a sentence for Claude; where the page may not copy, the sentence is selectable
      var b = button(doc, "Copy", false, async function () {
        try { await doc.defaultView.navigator.clipboard.writeText(text); b.textContent = "Copied ✓"; }
        catch (e) { b.textContent = "Select it and copy"; }
      });
      return b;
    }
    function gcloudHelp(state) {  // folded away: most people never need it
      var d = el(doc, "details", "gcp");
      d.appendChild(el(doc, "summary", "", "Use Google Cloud? Pick your projects from a list"));
      d.appendChild(el(doc, "p", "", "Sign in once on your Mac and two things get easier:"));
      var ul = el(doc, "ul", "");
      ul.appendChild(el(doc, "li", "", "This box lists every Google Cloud project you can open, so you pick instead of type."));
      ul.appendChild(el(doc, "li", "", "Your brief gains Cloud spend: what BigQuery cost each day in each project, the month-end pace, and a warning when a day jumps."));
      d.appendChild(ul);
      var ol = el(doc, "ol", "");
      if (state === "missing") {
        var li = el(doc, "li", "", "Install the Google Cloud CLI: ");
        var a = el(doc, "a", "", "Google’s install guide"); a.href = "https://cloud.google.com/sdk/docs/install";
        a.target = "_blank"; a.rel = "noopener noreferrer"; li.appendChild(a);
        ol.appendChild(li);
      }
      if (state === "missing" || state === "signed_out") {
        var li2 = el(doc, "li", "", "In Terminal, run ");
        li2.appendChild(el(doc, "code", "", "gcloud auth login"));
        li2.appendChild(doc.createTextNode(" and choose your Google account in the browser window it opens. "));
        li2.appendChild(copyButton("gcloud auth login"));
        ol.appendChild(li2);
      } else {
        ol.appendChild(el(doc, "li", "", "Google Cloud didn’t answer when this page was built. It may just need a moment."));
      }
      var li3 = el(doc, "li", "", "Say ");
      li3.appendChild(el(doc, "code", "", "recheck my setup"));
      li3.appendChild(doc.createTextNode(" to Claude, and your projects appear here."));
      ol.appendChild(li3);
      d.appendChild(ol);
      d.appendChild(el(doc, "p", "hint muted", "Only reads the list of project names; nothing in Google Cloud is changed."));
      return d;
    }
    function link(text, href) {
      var a = el(doc, "a", "", text); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; return a;
    }
    function tokenSteps(bubble, btns, face, s) {
      face("calm");
      if (s.detail) bubble.appendChild(el(doc, "p", "status bad", s.detail.charAt(0).toUpperCase() + s.detail.slice(1) + "."));
      var ol = el(doc, "ol", "howto"), names = ["TEMPO_API_TOKEN", "JIRA_EMAIL", "JIRA_API_TOKEN"];
      var miss = Array.isArray(s.missing) ? s.missing.filter(function (n) { return names.indexOf(n) >= 0; }) : names;
      if (!miss.length) miss = names;
      var ask = { TEMPO_API_TOKEN: "the Tempo token", JIRA_EMAIL: "your Jira login email", JIRA_API_TOKEN: "the Jira token" };
      var a = el(doc, "li", "", "In Tempo, open Settings → API Integration → New Token. Copy the token it shows.");
      var b = el(doc, "li", "", "Make a Jira API token at ");
      b.appendChild(link("id.atlassian.com", "https://id.atlassian.com/manage-profile/security/api-tokens"));
      b.appendChild(doc.createTextNode(" (Create API token). Copy it too."));
      var cmd = "for n in " + miss.join(" ") + "; do read -s \"v?$n: \" && echo && echo \"export $n=\\\"$v\\\"\" >> ~/.zshrc; done; unset v";
      var c = el(doc, "li", "", "Open Terminal, paste this and press Return. It asks for " + miss.map(function (n) { return ask[n]; }).join(", then ") + ", one at a time, and hides what you paste: ");
      c.appendChild(el(doc, "p", "fix", cmd));
      c.appendChild(copyButton(cmd));
      var d = el(doc, "li", "", "Say ");
      d.appendChild(el(doc, "code", "", "recheck my setup"));
      d.appendChild(doc.createTextNode(" to Claude. It checks that the three are there, never what they say."));
      [miss.indexOf("TEMPO_API_TOKEN") >= 0 ? a : null, miss.indexOf("JIRA_API_TOKEN") >= 0 ? b : null, c, d]
        .forEach(function (li) { if (li) ol.appendChild(li); });
      bubble.appendChild(ol);
      btns.appendChild(button(doc, "Skip for now", false, function () { advance("skipped"); }));
    }
    function tempoSiteForm(bubble, status, btns, face, cheer) {
      face("calm");
      var box = el(doc, "div", "proj"), picked = "", chips = null;
      var input = el(doc, "input"); input.type = "text"; input.placeholder = "your-site.atlassian.net";
      input.setAttribute("aria-label", "Your Jira site");
      if (atlSites.length) {
        box.appendChild(el(doc, "p", "hint", "Your Atlassian connector reaches these. Tap the one with your timesheet:"));
        chips = el(doc, "div", "chips");
        atlSites.forEach(function (site) {
          var c = button(doc, site, false, function () {
            input.value = site;
            Array.prototype.forEach.call(chips.children, function (x) { x.setAttribute("aria-pressed", x === c ? "true" : "false"); });
          });
          c.className = "chip"; c.setAttribute("aria-pressed", "false");
          chips.appendChild(c);
        });
        box.appendChild(chips);
        box.appendChild(el(doc, "p", "hint muted", "Or type it:"));
      } else {
        box.appendChild(el(doc, "p", "hint", "It’s the start of your Jira address, like acme.atlassian.net."));
      }
      box.appendChild(input);
      var eu = el(doc, "label", "check"), cb = el(doc, "input"); cb.type = "checkbox";
      eu.appendChild(cb); eu.appendChild(doc.createTextNode(" My company’s Tempo is hosted in the EU (not sure? leave it off)"));
      box.appendChild(eu);
      bubble.appendChild(box);
      loadTempo(db).then(function (saved) {
        if (!saved.jira_site || input.value) return;  // never over what the user is typing
        input.value = saved.jira_site; cb.checked = saved.eu;
        if (chips) Array.prototype.forEach.call(chips.children, function (x) { x.setAttribute("aria-pressed", x.textContent === saved.jira_site ? "true" : "false"); });
        status.className = "status"; status.textContent = "You saved this one. Say “recheck my setup” to turn it on, or change it and save again.";
      });
      var go = button(doc, "Save my Tempo site", true, async function () {
        picked = cleanSite(input.value);
        if (!picked) { face("sweat"); status.className = "status bad"; status.textContent = "That doesn’t look like a Jira site. It ends in .atlassian.net, usually."; return; }
        go.disabled = true;
        var ok = false;
        try { if (db) { await db.doc("setup/tempo").set({ jira_site: picked, eu: !!cb.checked }); ok = true; } } catch (e) { ok = false; }
        go.disabled = false;
        if (!ok) { face("sweat"); status.className = "status bad"; status.textContent = "I couldn’t keep it on this page. Tell Claude: use " + picked + " for Tempo."; return; }
        box.remove();
        cheer("✓ Saved " + picked + ". Say “recheck my setup” and Claude turns it on.", true);
      });
      btns.appendChild(go);
      btns.appendChild(button(doc, "Skip for now", false, function () { advance("skipped"); }));
    }
    function projectsForm(bubble, status, btns, face, cheer) {
      face("calm");
      var form = el(doc, "div", "proj");
      var rows = el(doc, "div", "proj");
      var n = 0, lastFolders = null;
      var sug = data.suggest || {}, gcp = Array.isArray(sug.gcp) ? sug.gcp : [], folders = Array.isArray(sug.folders) ? sug.folders : [];
      var comboN = 0;
      function combo(input) {  // the page's own pick-or-type list (a browser <datalist> does not open inside claude.ai)
        var wrap = el(doc, "div", "combo"), list = el(doc, "ul", "combo-list"), active = -1, shown = [];
        var id = "combo-" + (++comboN);
        list.id = id; list.setAttribute("role", "listbox"); list.hidden = true;
        input.setAttribute("role", "combobox"); input.setAttribute("aria-controls", id);
        input.setAttribute("aria-expanded", "false"); input.setAttribute("aria-autocomplete", "list"); input.autocomplete = "off";
        function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1; }
        function pickIt(g) { input.value = String(g.name || g.id); close(); }
        function mark(i) {
          active = i;
          Array.prototype.forEach.call(list.children, function (li, k) { li.setAttribute("aria-selected", k === i ? "true" : "false"); });
          if (i >= 0 && list.children[i]) { input.setAttribute("aria-activedescendant", list.children[i].id); list.children[i].scrollIntoView({ block: "nearest" }); }
        }
        function open() {
          shown = filterProjects(gcp, input.value, 50);
          list.textContent = "";
          shown.forEach(function (g, k) {
            var li = el(doc, "li", "", String(g.name || g.id));
            li.id = id + "-" + k; li.setAttribute("role", "option");
            if (g.name && g.name !== g.id) li.appendChild(el(doc, "small", "", String(g.id)));
            li.addEventListener("mousedown", function (e) { e.preventDefault(); pickIt(g); });  // before the box loses focus
            list.appendChild(li);
          });
          list.hidden = !shown.length; input.setAttribute("aria-expanded", shown.length ? "true" : "false"); active = -1;
        }
        input.addEventListener("focus", open);
        input.addEventListener("input", open);
        input.addEventListener("blur", function () { setTimeout(close, 120); });
        input.addEventListener("keydown", function (e) {
          if (e.key === "ArrowDown") { if (list.hidden) open(); mark(Math.min(active + 1, shown.length - 1)); e.preventDefault(); }
          else if (e.key === "ArrowUp") { mark(Math.max(active - 1, 0)); e.preventDefault(); }
          else if (e.key === "Enter" && !list.hidden && active >= 0) { pickIt(shown[active]); e.preventDefault(); }
          else if (e.key === "Escape") close();
        });
        wrap.appendChild(input); wrap.appendChild(list);
        return wrap;
      }
      function addRow(p) {
        n++;
        var r = el(doc, "div", "prow");
        var name = el(doc, "input"); name.type = "text"; name.maxLength = 40; name.placeholder = "Project, e.g. Acme";
        name.setAttribute("aria-label", "Project name"); name.value = (p && p.name) || "";

        var fw = el(doc, "input", "fw"); fw.type = "text"; fw.placeholder = "Folder words, e.g. acme-api, acme-web";
        fw.setAttribute("aria-label", "Folder words for this project (optional)"); fw.value = p && p.folders ? p.folders.join(", ") : "";
        fw.addEventListener("focus", function () { lastFolders = fw; });
        lastFolders = fw;
        var x = button(doc, "✕", false, function () { r.remove(); if (!rows.children.length) addRow(null); });
        x.setAttribute("aria-label", "Remove this project");
        r.appendChild(gcp.length ? combo(name) : name); r.appendChild(fw); r.appendChild(x);
        rows.appendChild(r);
        return name;
      }
      function read() {
        return Array.prototype.map.call(rows.children, function (r) {
          var i = r.getElementsByTagName("input");
          return { name: i[0].value, folders: splitFolders(i[1].value) };
        });
      }
      form.appendChild(el(doc, "p", "hint muted", "Folder words are bits of your project folders’ names, so I can tell which Claude work belongs where. Leave them blank if you’re not sure."));
      if (gcp.length) form.appendChild(el(doc, "p", "hint", "Pick from your " + gcp.length + " Google Cloud projects, or type any name."));
      form.appendChild(rows);
      var more = button(doc, "+ Add another project", false, function () { addRow(null).focus(); });
      more.className = "link";
      form.appendChild(more);
      if (folders.length) {
        var fbox = el(doc, "div", "chips");
        fbox.appendChild(el(doc, "p", "hint muted", "Folders you worked in lately. Tap one to add it to a project’s folder words:"));
        folders.slice(0, 16).forEach(function (w) {
          var c = button(doc, w, false, function () {
            var target = lastFolders && lastFolders.isConnected ? lastFolders : rows.lastChild && rows.lastChild.getElementsByTagName("input")[1];
            if (!target) return;
            target.value = addFolderWord(target.value, w);
            replay(c, "hop");
          });
          c.className = "chip";
          fbox.appendChild(c);
        });
        form.appendChild(fbox);
      }
      if (sug.gcloud && sug.gcloud !== "ok" && sug.gcloud !== "unknown") form.appendChild(gcloudHelp(sug.gcloud));
      bubble.appendChild(form);
      var alt = el(doc, "p", "hint muted", "Rather talk it through? Say ");
      alt.appendChild(el(doc, "code", "", "set up my projects"));
      alt.appendChild(doc.createTextNode(" to Claude. "));
      alt.appendChild(copyButton("set up my projects"));
      bubble.appendChild(alt);
      loadProjects(db).then(function (saved) {
        if (rows.children.length) return;
        (saved.length ? saved : [null]).forEach(addRow);
      });
      var go = button(doc, "Save my projects", true, async function () {
        var list = cleanProjects(read());
        if (!list.length) { face("sweat"); status.className = "status bad"; status.textContent = "Type at least one project name."; return; }
        go.disabled = true;
        var ok = await saveProjects(db, list);
        go.disabled = false;
        if (!ok) {
          face("sweat"); status.className = "status bad";
          status.textContent = "I couldn’t keep them on this page. Say “set up my projects” to Claude instead.";
          return;
        }
        projectsSaved = true;
        form.remove(); alt.remove();
        cheer("✓ Saved " + list.length + (list.length === 1 ? " project" : " projects") + ". Next time you say “recheck my setup”, Claude writes them into your settings.", true);
      });
      btns.appendChild(go);
      btns.appendChild(button(doc, "Skip for now", false, function () { advance("skipped"); }));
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
      bubble.appendChild(el(doc, "p", "say", copy.say || ""));
      var status = el(doc, "p", "status", "");
      status.setAttribute("role", "status");
      bubble.appendChild(status);
      stage.appendChild(bubble);
      scr.appendChild(stage);
      var btns = el(doc, "div", "btns");
      scr.appendChild(btns);
      function face(mood) {
        var g = mascot(mood, "guide", NAMES[state.kind] || "Your guide"); stage.replaceChild(g, stage.firstChild);
        setWalkerMood(mood === "sweat" ? "sweat" : mood === "happy" ? "happy" : "calm");
        return g;
      }
      function cheer(text, keep) {
        status.className = "status ok"; status.textContent = text;
        if (keep) { state.steps[s.id] = "done"; save(); drawTrail(); }  // a passed check counts even if the page closes now
        var g = face("happy"); replay(g, "hop"); stage.classList.add("spark");
        if (walker) replay(walker.firstChild, "hop");
        btns.textContent = "";
        btns.appendChild(button(doc, "Next", true, function () { advance("done"); }));
      }

      if (s.id === "projects" && s.status === "off") {  // no file yet: type them here. A broken file keeps the doctor's fix.
        projectsForm(bubble, status, btns, face, cheer);
      } else if (s.id === "tempo-tokens" && s.status !== "ok") {
        tokenSteps(bubble, btns, face, s);
      } else if (s.id === "tempo-route" && s.status !== "ok") {
        tempoSiteForm(bubble, status, btns, face, cheer);
      } else if (s.kind === "mac") {
        if (s.status === "ok") cheer("✓ " + (copy.ok || "Done."));
        else {
          face("sweat");
          status.className = "status bad";
          status.textContent = copy.todo || "This needs a fix on your Mac.";
          if (s.detail) bubble.appendChild(el(doc, "p", "muted", s.detail));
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
              atlSites = r.sites.map(cleanSite).filter(Boolean);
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
      bubble.appendChild(el(doc, "p", "say", "You’re all set!"));
      var p = el(doc, "p", "", "Say ");
      p.appendChild(el(doc, "code", "", "make my first brief"));
      p.appendChild(doc.createTextNode(" to Claude, and I’ll draw your first morning."));
      var projStep = ess.filter(function (t) { return t.id === "projects"; })[0];
      if (projectsSaved && projStep && projStep.status !== "ok") {
        var q = el(doc, "p", "hint", "First say ");
        q.appendChild(el(doc, "code", "", "recheck my setup"));
        q.appendChild(doc.createTextNode(", so Claude writes in the projects you typed."));
        bubble.appendChild(q);
      }
      bubble.appendChild(p);
      stage.appendChild(bubble);
      s.appendChild(stage);
      var btns = el(doc, "div", "btns");
      btns.appendChild(button(doc, "Go through the steps again", false, function () { state.steps = {}; save(); begin(ess, 0, ready); }));
      s.appendChild(btns);
      show("ready");
      replay(g, "hop");
      setWalkerMood("starry");
      if (!celebrated) { celebrated = true; burst(g, 22); }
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
            if (!loaded || busy || !state.kind) return;  // not before a guide is picked, nor mid-step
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
    buildHill();
    drawTrail();
    petals();
    var title = doc.title;
    doc.addEventListener("visibilitychange", function () { doc.title = doc.hidden ? "come back, nearly there!" : title; });
    drawCards();
    if (C) {
      try { mcp = await C.use("mcp"); } catch (e) { mcp = null; }
      try { db = await C.use("db"); } catch (e) { db = null; }
      try { perms = await C.use("permissions"); } catch (e) { perms = null; }
    }
    state = await loadState(db);
    projectsSaved = (await loadProjects(db)).length > 0;
    // a Mac-side step the doctor no longer sees as ok is not done, whatever was saved before
    ess.concat.apply(ess, cards.map(function (c) { return c.steps || []; })).forEach(function (t) {
      if (t.kind === "mac" && t.status !== "ok" && state.steps[t.id] === "done" && !(t.id === "projects" && t.status === "off" && projectsSaved)) delete state.steps[t.id];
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
                          cleanProjects: cleanProjects, splitFolders: splitFolders, addFolderWord: addFolderWord, filterProjects: filterProjects, cleanSite: cleanSite, loadTempo: loadTempo, loadProjects: loadProjects,
                          saveProjects: saveProjects, ground: ground, signX: signX, sunAt: sunAt, CLOUDS: CLOUDS };
  if (typeof document !== "undefined") start(document);
})();
