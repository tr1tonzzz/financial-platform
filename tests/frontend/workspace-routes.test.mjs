import test from "node:test";
import assert from "node:assert/strict";
import {
  workspaceRoutes,
  workspaceUrl,
  parseWorkspaceRoute,
  navigateWorkspace,
} from "../../src/frontend/src/workspaceRoutes.ts";

test("every module has a unique direct URL that survives a reload", () => {
  assert.equal(
    new Set(workspaceRoutes.map((item) => item.path)).size,
    workspaceRoutes.length,
  );
  for (const item of workspaceRoutes) {
    const route = parseWorkspaceRoute(
      `https://example.test${workspaceUrl(item.page)}`,
    );
    assert.equal(route.page, item.page);
    assert.equal(route.notFound, false);
  }
});

test("company, comparison choices and exact report version survive URL round trips", () => {
  assert.equal(
    parseWorkspaceRoute(workspaceUrl("analysis", { company: "VNM" })).company,
    "VNM",
  );
  assert.deepEqual(
    parseWorkspaceRoute(
      workspaceUrl("comparison", { companies: ["VNM", "HPG"] }),
    ).companies,
    ["VNM", "HPG"],
  );
  const report = parseWorkspaceRoute(
    workspaceUrl("data", { runId: 18, company: "VNM" }),
  );
  assert.equal(report.page, "data");
  assert.equal(report.runId, 18);
  assert.equal(report.company, "VNM");
  assert.equal(parseWorkspaceRoute("/analysis/?company=hpg").company, "HPG");
  assert.deepEqual(
    parseWorkspaceRoute("/comparison?companies=VNM,VNM,HPG").companies,
    ["VNM", "HPG"],
  );
});

test("unknown routes and invalid input do not silently open an unrelated report", () => {
  for (const url of [
    "/not-a-module",
    "/reports/0",
    "/reports/-1",
    "/reports/9007199254740993",
    "/analysis?company=VNM%2FHPG",
    "/comparison?companies=A,B,C,D,E,F",
  ]) {
    assert.equal(parseWorkspaceRoute(url).notFound, true, url);
  }
});

test("module navigation creates history entries, supports replacement and keeps external links external", (t) => {
  const previous = globalThis.window;
  const calls = [],
    events = [];
  const browser = {
    location: new URL("https://example.test/"),
    history: {},
    dispatchEvent: (event) => events.push(event.type),
  };
  for (const method of ["pushState", "replaceState"])
    browser.history[method] = (_, __, url) => {
      calls.push([method, url]);
      browser.location = new URL(url, browser.location);
    };
  globalThis.window = browser;
  t.after(() => {
    if (previous === undefined) delete globalThis.window;
    else globalThis.window = previous;
  });
  navigateWorkspace("/analysis?company=VNM");
  navigateWorkspace("/analysis?company=VNM");
  navigateWorkspace("/reports/18?company=VNM", true);
  navigateWorkspace("https://external.test/analysis");
  assert.deepEqual(calls, [
    ["pushState", "/analysis?company=VNM"],
    ["replaceState", "/reports/18?company=VNM"],
  ]);
  assert.deepEqual(events, ["workspace:navigate", "workspace:navigate"]);
});
