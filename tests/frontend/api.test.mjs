import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const { buildSync } = require("esbuild");
const bundle = buildSync({
  entryPoints: [
    fileURLToPath(new URL("../../src/frontend/src/api.ts", import.meta.url)),
  ],
  bundle: true,
  platform: "node",
  format: "cjs",
  write: false,
  define: { "import.meta.env": "{}" },
  logLevel: "silent",
}).outputFiles[0].text;
const loaded = { exports: {} };
new Function("module", "exports", bundle)(loaded, loaded.exports);
const { get, post, remove, ApiError, setAuthState, getAuthenticatedUsername } =
  loaded.exports;

test("GET, POST and DELETE preserve method, payload and abort signal", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (...args) => {
    calls.push(args);
    return new Response(JSON.stringify({ status: "ok" }));
  });
  const signal = new AbortController().signal;
  assert.deepEqual(await get("/reports", signal), { status: "ok" });
  await post("/analyses", { run_ids: [7, 9] }, signal);
  await remove("/watchlist/ABC", { reason: "removed by user" });
  assert.equal(calls[0][0], "/api/reports");
  assert.equal(calls[0][1].method, "GET");
  assert.equal(calls[0][1].body, undefined);
  assert.equal(calls[0][1].signal, signal);
  assert.equal(calls[1][1].method, "POST");
  assert.deepEqual(JSON.parse(calls[1][1].body), { run_ids: [7, 9] });
  assert.equal(calls[1][1].headers["Content-Type"], "application/json");
  assert.equal(calls[2][1].method, "DELETE");
  assert.deepEqual(JSON.parse(calls[2][1].body), { reason: "removed by user" });
});

test("all methods expose source error text and status consistently", async (t) => {
  t.mock.method(
    globalThis,
    "fetch",
    async () =>
      new Response(JSON.stringify({ detail: "Bản dữ liệu đã thay đổi" }), {
        status: 409,
      }),
  );
  for (const call of [
    () => get("/reports"),
    () => post("/analyses", {}),
    () => remove("/watchlist/ABC", {}),
  ]) {
    await assert.rejects(
      call,
      (error) =>
        error instanceof ApiError &&
        error.status === 409 &&
        error.message === "Bản dữ liệu đã thay đổi",
    );
  }
});

test("validation objects become readable text without leaking objects to React", async (t) => {
  t.mock.method(
    globalThis,
    "fetch",
    async () =>
      new Response(
        JSON.stringify({ detail: [{ loc: ["body", "year"], msg: "invalid" }] }),
        { status: 422 },
      ),
  );
  await assert.rejects(
    () => post("/jobs", {}),
    (error) =>
      error instanceof ApiError &&
      error.status === 422 &&
      typeof error.message === "string" &&
      error.message.includes("422") &&
      !error.message.includes("[object Object]"),
  );
});

test("malformed responses and interrupted requests do not look successful", async (t) => {
  const mock = t.mock.method(
    globalThis,
    "fetch",
    async () => new Response("<html>Unavailable</html>", { status: 502 }),
  );
  await assert.rejects(
    () => get("/jobs/one"),
    (error) =>
      error instanceof ApiError &&
      error.status === 502 &&
      error.message.includes("JSON"),
  );
  const aborted = new DOMException("Request aborted", "AbortError");
  mock.mock.mockImplementation(async () => {
    throw aborted;
  });
  await assert.rejects(
    () => get("/jobs/one"),
    (error) => error === aborted,
  );
});

test("expired sessions clear identity and CSRF even when the 401 body is not JSON", async (t) => {
  const events = [];
  const previousWindow = globalThis.window;
  globalThis.window = { dispatchEvent: (event) => events.push(event.type) };
  t.after(() => {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    setAuthState(null, null);
  });
  const calls = [];
  t.mock.method(globalThis, "fetch", async (...args) => {
    calls.push(args);
    return calls.length === 1
      ? new Response("<html>Session expired</html>", { status: 401 })
      : new Response("{}");
  });
  setAuthState("expired-token", "previous-user");
  await assert.rejects(
    () => get("/reports"),
    (error) => error.status === 401,
  );
  assert.equal(getAuthenticatedUsername(), null);
  assert.deepEqual(events, ["fdp:unauthorized"]);
  await post("/auth/login", { username: "next-user", password: "test-only" });
  assert.equal(calls[1][1].headers["X-CSRF-Token"], undefined);
});

test("session loading supplies CSRF for writes and a rejected login does not expire a session", async (t) => {
  const calls = [];
  t.after(() => setAuthState(null, null));
  t.mock.method(globalThis, "fetch", async (...args) => {
    calls.push(args);
    if (calls.length === 1)
      return new Response(
        JSON.stringify({
          user: { username: "operator" },
          csrf_token: "current-token",
        }),
      );
    if (calls.length === 3)
      return new Response(JSON.stringify({ detail: "Sai thông tin" }), {
        status: 401,
      });
    return new Response("{}");
  });
  await get("/auth/session");
  await post("/jobs", { action: "normalize", run_id: 7 });
  assert.equal(calls[1][1].headers["X-CSRF-Token"], "current-token");
  await assert.rejects(
    () => post("/auth/login", {}),
    (error) => error.status === 401,
  );
  assert.equal(getAuthenticatedUsername(), "operator");
});
