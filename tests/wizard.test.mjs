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
  // Run in this realm (not a fresh context) so strict deepEqual sees the same Object.prototype.
  vm.runInThisContext(SRC);
  return globalThis.MFWizard;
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
    for (const c of ["tool_error", "upstream_error", "blocked_by_policy", "brand_new_code"])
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

describe("atlassianSites", () => {
  it("an odd payload shape gives no sites instead of throwing", () => {
    assert.deepEqual(W.atlassianSites({ data: { resources: "nope" } }), []);
    assert.deepEqual(W.atlassianSites([{ url: "http://plain.example" }, { url: "https://acme.atlassian.net" }]), ["https://acme.atlassian.net"]);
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

describe("cleanProjects", () => {
  it("trims, collapses spaces, drops empties and duplicates, and caps lengths", () => {
    const out = W.cleanProjects([{ name: "  Big   Co ", folders: [" big ", "big", "", 7, "a\nb"] },
      { name: "" }, { name: "x".repeat(41) }, { name: "big co" }, "junk", null]);
    assert.deepEqual(out, [{ name: "Big Co", folders: ["big"] }]);
  });
  it("keeps at most 12 projects and 6 folder words each", () => {
    const many = Array.from({ length: 20 }, (_, i) => ({ name: "P" + i, folders: Array.from({ length: 9 }, (_, j) => "f" + j) }));
    const out = W.cleanProjects(many);
    assert.equal(out.length, 12);
    assert.equal(out[0].folders.length, 6);
  });
  it("splits a typed line of folder words on commas", () => {
    assert.deepEqual(W.splitFolders(" acme-api, /acme-web ,, "), ["acme-api", "/acme-web"]);
  });
});

describe("projects store", () => {
  it("saves cleaned projects to setup/projects and reads them back", async () => {
    let saved = null;
    const db = { doc: (p) => ({ set: async (v) => { assert.equal(p, "setup/projects"); saved = v; },
                                get: async () => ({ exists: !!saved, data: () => saved }) }) };
    await W.saveProjects(db, [{ name: " Acme ", folders: ["a"] }, { name: "" }]);
    assert.deepEqual(saved, { projects: [{ name: "Acme", folders: ["a"] }] });
    assert.deepEqual(await W.loadProjects(db), [{ name: "Acme", folders: ["a"] }]);
    assert.deepEqual(await W.loadProjects(null), []);
  });
});

describe("the hill's geometry", () => {
  // the sun with its rays (radius 45) must clear every signpost board and both clouds, at every stage of the walk
  const boards = [0, 1, 2, 3, 4].map((i) => { const x = W.signX(i), y = W.ground(x) - 3; return [x - 17, y - 50, x + 17, y - 27]; });
  const clouds = W.CLOUDS.map(([x, y, k]) => [x - 2 * k, y, x + 64 * k, y + 30 * k]);
  const hits = (p, r, [a, b, c, d]) => Math.hypot(Math.max(a - p.x, 0, p.x - c), Math.max(b - p.y, 0, p.y - d)) < r;
  const clash = (sunAt) => [0, 0.2, 0.4, 0.6, 0.8, 1].flatMap((f) =>
    boards.concat(clouds).filter((box) => hits(sunAt(f), 45, box)).map(() => f));
  it("the sun clears every signpost and cloud", () => assert.deepEqual(clash(W.sunAt), []));
  it("and the check catches the first version's path, which hit signpost 1", () => {
    const old = (f) => ({ x: Math.round(46 + f * 250), y: Math.round(128 - f * 92) });
    assert.notDeepEqual(clash(old), []);
  });
});

describe("addFolderWord", () => {
  it("appends a picked folder to the typed line once", () => {
    assert.equal(W.addFolderWord("", "acme-api"), "acme-api");
    assert.equal(W.addFolderWord("acme-api", "acme-web"), "acme-api, acme-web");
    assert.equal(W.addFolderWord("acme-api, ", "acme-api"), "acme-api");
  });
});

describe("filterProjects", () => {
  const gcp = [{ id: "acme-prod-1", name: "Acme Prod" }, { id: "zeta-9", name: "Zeta" }, { id: "acme-dev", name: "acme-dev" }];
  it("an empty box lists them all, up to the cap", () => {
    assert.deepEqual(W.filterProjects(gcp, "", 2).map((g) => g.id), ["acme-prod-1", "zeta-9"]);
  });
  it("matches the name or the id, ignoring case", () => {
    assert.deepEqual(W.filterProjects(gcp, "ACME", 9).map((g) => g.id), ["acme-prod-1", "acme-dev"]);
    assert.deepEqual(W.filterProjects(gcp, "prod-1", 9).map((g) => g.id), ["acme-prod-1"]);
    assert.deepEqual(W.filterProjects(null, "x", 9), []);
  });
});

describe("cleanSite", () => {
  it("turns what people paste into a bare Atlassian host, or nothing", () => {
    assert.equal(W.cleanSite(" https://Acme.atlassian.net/jira/your-work "), "acme.atlassian.net");
    assert.equal(W.cleanSite("acme.atlassian.net"), "acme.atlassian.net");
    assert.equal(W.cleanSite("not a site"), "");
    assert.equal(W.cleanSite("<b>.atlassian.net"), "");
    assert.equal(W.cleanSite(null), "");
  });
});

describe("review fixes", () => {
  it("maps the runtime's consent and busy codes", () => {
    assert.equal(W.outcomeFor(fail("not_granted")), "allow");
    assert.equal(W.outcomeFor(fail("consent_required")), "allow");
    assert.equal(W.outcomeFor(fail("server_unavailable")), "later");
  });
  it("keeps lookDone only with a valid kind", async () => {
    const db = (d) => ({ doc: () => ({ get: async () => ({ exists: true, data: () => d }) }) });
    assert.equal((await W.loadState(db({ kind: "nib", steps: {}, lookDone: true }))).lookDone, true);
    assert.equal((await W.loadState(db({ kind: "clawd", steps: {}, lookDone: true }))).lookDone, undefined);
  });
});

describe("loadTempo", () => {
  const db = (d) => ({ doc: (p) => ({ get: async () => { assert.equal(p, "setup/tempo"); return { exists: d !== null, data: () => d }; } }) });
  it("reads back the saved site, cleaned, so a reload shows it again", async () => {
    assert.deepEqual(await W.loadTempo(db({ jira_site: "https://Acme.atlassian.net/", eu: true })), { jira_site: "acme.atlassian.net", eu: true });
  });
  it("gives nothing for no store, no record or a bad site", async () => {
    assert.deepEqual(await W.loadTempo(null), { jira_site: "", eu: false });
    assert.deepEqual(await W.loadTempo(db(null)), { jira_site: "", eu: false });
    assert.deepEqual(await W.loadTempo(db({ jira_site: "<b>", eu: "yes" })), { jira_site: "", eu: false });
  });
});
