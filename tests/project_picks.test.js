// Pure-logic tests for the favorite / recent project pick helpers in web/index.html.
//
// The repo is deliberately dependency-light and has no JS test harness, so this
// file uses only Node built-ins (fs, assert). It extracts the DOM-free helper
// block (between the __PROJECT_PICKS_START__ / __PROJECT_PICKS_END__ sentinels)
// straight out of web/index.html and runs it against an in-memory localStorage,
// so it exercises the real shipped source rather than a copy.
//
//   run:  node tests/project_picks.test.js

const fs = require("fs");
const path = require("path");
const assert = require("assert");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "index.html"), "utf8");
const START = "// __PROJECT_PICKS_START__";
const END = "// __PROJECT_PICKS_END__";
const from = html.indexOf(START);
const to = html.indexOf(END);
assert.ok(from !== -1 && to !== -1 && to > from, "could not find the __PROJECT_PICKS__ sentinels in web/index.html");
// Start after the end of the START marker's line (the marker line has a trailing comment).
const source = html.slice(html.indexOf("\n", from) + 1, to);

function makeLocalStorage() {
  const data = new Map();
  return {
    getItem: key => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: key => data.delete(key),
    _raw: data,
  };
}

// Build a fresh instance of the helper block, closing over a fake localStorage.
function load(localStorage) {
  const factory = new Function("localStorage", source + `
    return {
      readProjectList, favoriteProjects, recentProjects, isFavorite,
      toggleFavorite, promoteRecent, pruneStored, RECENTS_MAX, FAVORITES_KEY, RECENTS_KEY,
      setOptions: entries => { projectOptions = new Map(entries); },
    };
  `);
  return factory(localStorage);
}

let passed = 0;
function test(name, fn) {
  const ls = makeLocalStorage();
  const api = load(ls);
  fn(api, ls);
  passed += 1;
  console.log("  ok -", name);
}

// --- selection: promoting a project makes it the newest recent -------------
test("selecting/launching a project promotes it to the front of recents", api => {
  api.setOptions([["alpha", "Alpha"], ["beta", "Beta"]]);
  api.promoteRecent("alpha");
  api.promoteRecent("beta");
  assert.deepStrictEqual(api.recentProjects(), ["beta", "alpha"]);
});

// --- favorite persistence --------------------------------------------------
test("favorite toggles persist to localStorage and can be re-read", (api, ls) => {
  api.setOptions([["alpha", "Alpha"]]);
  assert.strictEqual(api.isFavorite("alpha"), false);
  api.toggleFavorite("alpha");
  assert.strictEqual(api.isFavorite("alpha"), true);
  assert.deepStrictEqual(JSON.parse(ls.getItem(api.FAVORITES_KEY)), ["alpha"]);

  // A fresh instance reading the same storage still sees the favorite.
  const reopened = load(ls);
  reopened.setOptions([["alpha", "Alpha"]]);
  assert.strictEqual(reopened.isFavorite("alpha"), true);
  assert.deepStrictEqual(reopened.favoriteProjects(), ["alpha"]);

  // Unstarring removes it.
  api.toggleFavorite("alpha");
  assert.strictEqual(api.isFavorite("alpha"), false);
  assert.deepStrictEqual(api.favoriteProjects(), []);
});

// --- recent ordering: most-recent-first, de-duplicated, capped -------------
test("recents are most-recent-first, de-duplicated, and capped at RECENTS_MAX", api => {
  const values = ["a", "b", "c", "d", "e", "f"];
  api.setOptions(values.map(v => [v, v.toUpperCase()]));
  values.forEach(api.promoteRecent);
  // f is newest; capped at RECENTS_MAX, so the oldest ("a") falls off.
  assert.strictEqual(api.recentProjects().length, api.RECENTS_MAX);
  assert.deepStrictEqual(api.recentProjects(), ["f", "e", "d", "c", "b"]);

  // Re-touching an existing project moves it to the front without duplicating.
  api.promoteRecent("c");
  assert.deepStrictEqual(api.recentProjects(), ["c", "f", "e", "d", "b"]);
});

// --- empty states ----------------------------------------------------------
test("empty storage yields empty favorite/recent lists", api => {
  api.setOptions([["alpha", "Alpha"]]);
  assert.deepStrictEqual(api.favoriteProjects(), []);
  assert.deepStrictEqual(api.recentProjects(), []);
});

// --- pruning: picks for gone projects are hidden and dropped from storage --
test("stale picks (project no longer in list) are pruned", (api, ls) => {
  api.setOptions([["alpha", "Alpha"], ["beta", "Beta"]]);
  api.toggleFavorite("alpha");
  api.toggleFavorite("beta");
  api.promoteRecent("alpha");
  api.promoteRecent("beta");

  // "alpha" disappears from the project list.
  api.setOptions([["beta", "Beta"]]);
  assert.deepStrictEqual(api.favoriteProjects(), ["beta"]);
  assert.deepStrictEqual(api.recentProjects(), ["beta"]);

  // pruneStored rewrites storage so the stale id is gone for good.
  api.pruneStored();
  assert.deepStrictEqual(JSON.parse(ls.getItem(api.FAVORITES_KEY)), ["beta"]);
  assert.deepStrictEqual(JSON.parse(ls.getItem(api.RECENTS_KEY)), ["beta"]);
});

// --- robustness: corrupt / oversized / bad-typed storage never throws ------
test("corrupt or invalid storage degrades to empty lists", (api, ls) => {
  api.setOptions([["alpha", "Alpha"]]);

  ls.setItem(api.FAVORITES_KEY, "{not json");
  assert.deepStrictEqual(api.readProjectList(api.FAVORITES_KEY), []);

  ls.setItem(api.FAVORITES_KEY, JSON.stringify({ nope: true }));
  assert.deepStrictEqual(api.readProjectList(api.FAVORITES_KEY), []);

  // Non-string entries, dupes, "." and the empty string are all filtered out.
  ls.setItem(api.RECENTS_KEY, JSON.stringify(["alpha", "alpha", ".", "", 42, null, { x: 1 }]));
  assert.deepStrictEqual(api.readProjectList(api.RECENTS_KEY), ["alpha"]);

  // An absurdly long id is rejected, not stored/surfaced.
  ls.setItem(api.RECENTS_KEY, JSON.stringify(["x".repeat(9000), "alpha"]));
  assert.deepStrictEqual(api.readProjectList(api.RECENTS_KEY), ["alpha"]);
});

console.log(`\n${passed} test group(s) passed.`);
