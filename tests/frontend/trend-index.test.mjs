import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { indexToBase } from "../../src/frontend/src/analytics.ts";

const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const root = fileURLToPath(new URL("../../src/frontend/", import.meta.url));
const { buildSync } = require("esbuild");
const bundle = buildSync({
  stdin: {
    contents: `export {TrendSection} from './src/components/analytics/TrendSection.tsx';`,
    resolveDir: root,
    loader: "tsx",
  },
  absWorkingDir: root,
  bundle: true,
  platform: "node",
  format: "cjs",
  jsx: "automatic",
  write: false,
  define: { "import.meta.env": "{}" },
  external: ["react", "react/*"],
  logLevel: "silent",
}).outputFiles[0].text;
const loaded = { exports: {} };
new Function("module", "exports", "require", bundle)(
  loaded,
  loaded.exports,
  require,
);
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

test("index uses the first year as 100 and keeps gaps", () => {
  assert.deepEqual(indexToBase(["200", null, "250"]), ["100", null, "125"]);
});

test("index is refused when the base year is missing or not positive", () => {
  assert.equal(indexToBase([null, "10"]), null);
  assert.equal(indexToBase(["0", "10"]), null);
  assert.equal(indexToBase(["-5", "10"]), null);
});

const point = (year, value, unit) => ({
  year,
  run_id: 1,
  metrics: {},
  ratios: { m: { value, unit, reason: null, status: "available" } },
  changes: {},
});
const result = (unit) => ({
  kind: "comparison",
  years: [2024, 2025],
  series: [
    {
      ticker: "AAA",
      points: [point(2024, "100", unit), point(2025, "120", unit)],
    },
  ],
});
const render = (unit) =>
  renderToStaticMarkup(
    React.createElement(loaded.exports.TrendSection, {
      kind: "comparison",
      result: result(unit),
      labels: { m: "Chỉ tiêu" },
      metric: "m",
      unit,
      onMetricChange() {},
      onOpen() {},
    }),
  );

test("base-year option is offered for money amounts only", () => {
  assert.match(render("VND"), /Quy về năm 2024 = 100/);
  assert.doesNotMatch(render("percent"), /Quy về năm/);
});
