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
