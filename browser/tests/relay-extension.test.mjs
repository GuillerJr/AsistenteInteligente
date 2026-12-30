import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { setImmediate } from "node:timers/promises";
import test from "node:test";
import { createContext, runInContext } from "node:vm";
import { pairingURL, pageOrigin, subprotocol, validatedCommand } from "../jarvis-relay-extension/protocol.js";
import { installRelay } from "../jarvis-relay-extension/worker.js";

const extensionID = "jnchcajmapjegjmmkgobjocafhkdpfmk";
const extensionURL = `chrome-extension://${extensionID}/`;
const page = "https://example.com/one";
const origin = "https://example.com";
const code = "a".repeat(64);
const snapshot = "b".repeat(32);
const uuid = "AFCD5072-4298-4F88-B660-0D8B33BE7399";
const swift = await readFile(new URL(
  "../../native/JarvisDesktop/Sources/DesktopCore/BrowserAutomationScripts.swift", import.meta.url,
), "utf8");
const bodies = Object.fromEntries([...swift.matchAll(/static let (\w+) = #"""\n([\s\S]*?)\n    """#/g)]
  .map(([, name, value]) => [name, value.split("\n").map((line) => line.slice(4)).join("\n")]));

function evaluate(kind, payload) {
  return {
    expression: "(function(payload){'use strict';\n" + bodies[kind] + "\n})(" + JSON.stringify(payload) + ")",
    contextId: 18, returnByValue: true, awaitPromise: false, includeCommandLineAPI: false,
  };
}

test("manifest registers a stable extension identity and limits permissions to the selected tab", async () => {
  const manifest = JSON.parse(await readFile(new URL("../jarvis-relay-extension/manifest.json", import.meta.url)));
  const digest = createHash("sha256").update(Buffer.from(manifest.key, "base64")).digest("hex");
  const id = [...digest.slice(0, 32)].map((digit) => String.fromCharCode(97 + parseInt(digit, 16))).join("");
  assert.equal(id, extensionID);
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual(manifest.permissions, ["activeTab", "debugger"]);
  assert.equal(manifest.incognito, "not_allowed");
  for (const field of ["host_permissions", "optional_host_permissions", "externally_connectable", "content_scripts"]) {
    assert.equal(Object.hasOwn(manifest, field), false);
  }
  assert.match(manifest.content_security_policy.extension_pages, /connect-src ws:\/\/127\.0\.0\.1:\*;/);
  assert.equal(pairingURL(49231, code), "ws://127.0.0.1:49231/jarvis-browser-relay");
  assert.equal(pairingURL(49231, "secret"), null);
  assert.equal(pageOrigin("chrome://settings"), null);
  assert.equal(pageOrigin("https://user:pass@example.com/"), null);
  assert.equal(pageOrigin("http://elsewhere.test/"), null);
});

test("relay recognizes the four actual Swift scripts and exact isolated context", async () => {
  const lease = { origin, contextID: 18, dialog: null, binding: null };
  const target = { expected_origin: origin, snapshot_id: snapshot, ref: "r4" };
  const payloads = {
    observe: { expected_origin: origin, snapshot },
    inspect: { ...target, action: "fill", text: "String ) con comillas" },
    action: { ...target, action: "fill", text: "String ) con comillas", keep_snapshot: true },
    upload: { ...target, expected_form_url: origin + "/submit", filename: "qa.txt", bytes_base64: "cWE=" },
  };
  for (const [kind, payload] of Object.entries(payloads)) {
    const input = evaluate(kind, payload);
    assert.deepEqual((await validatedCommand("Runtime.evaluate", input, lease)).params, input, kind);
  }
  const input = evaluate("action", payloads.action);
  assert.equal(await validatedCommand("Runtime.evaluate", { ...input, contextId: 19 }, lease), null);
  assert.equal(await validatedCommand("Runtime.evaluate", { ...input, includeCommandLineAPI: true }, lease), null);
  assert.equal(await validatedCommand("Runtime.evaluate", { ...input, expression: input.expression + ";0)" }, lease), null);
  assert.equal(await validatedCommand("Runtime.evaluate", {
    ...input, expression: input.expression.replace("const cdpDialogSignal", "const altered"),
  }, lease), null);
  assert.equal(await validatedCommand("Runtime.evaluate", evaluate("upload", {
    ...payloads.upload, expected_form_url: "https://example.org/submit",
  }), lease), null);
  assert.equal(await validatedCommand("Runtime.evaluate", evaluate("upload", {
    ...payloads.upload, bytes_base64: Buffer.alloc(8193).toString("base64"),
  }), lease), null);
  assert.equal(await validatedCommand("Runtime.evaluate", evaluate("upload", {
    ...payloads.upload, filename: "../qa.txt",
  }), lease), null);
});

// Run the actual Swift scripts accepted by the relay in one synthetic document.
// Keep the context across evaluations, as Chrome does for the isolated world.
function clickDocument() {
  const lease = { origin, contextID: 18, dialog: null, binding: null };
  const records = [], clicks = [];
  const button = {
    tagName: "BUTTON", textContent: "Prueba", isConnected: true, value: "original",
    getAttribute: () => null, matches: () => false, closest: () => null,
    getBoundingClientRect: () => ({ width: 100, height: 24 }),
    click() { clicks.push(this.value); },
  };
  const world = createContext({
    TextEncoder, location: { origin, href: page }, HTMLInputElement: class {},
    document: { title: "Prueba", querySelectorAll: () => [button] },
    getComputedStyle: () => ({ display: "block", visibility: "visible" }),
    MutationObserver: class {
      observe() {}
      disconnect() {}
      takeRecords() { return records.splice(0); }
    },
  });
  async function run(kind, payload) {
    const input = evaluate(kind, { expected_origin: origin, ...payload });
    const command = await validatedCommand("Runtime.evaluate", input, lease);
    assert.ok(command, kind);
    return JSON.parse(runInContext(command.params.expression, world));
  }
  async function observe(id) {
    const view = await run("observe", { snapshot: id });
    assert.equal(view.elements.length, 1);
    return { action: "click", snapshot_id: view.snapshot_id, ref: view.elements[0].ref };
  }
  return { run, observe, button, records, clicks };
}

test("a single click rechecks pending mutations and the element fingerprint after inspection", async () => {
  for (const change of ["pending mutation", "value only"]) {
    const { run, observe, button, records, clicks } = clickDocument();
    const target = await observe(snapshot);
    assert.equal((await run("inspect", target)).element.value, "original");
    // A pending mutation can leave the button unchanged. A property write can
    // change its fingerprint without producing a mutation record.
    if (change === "pending mutation") records.push({ type: "childList" });
    else button.value = "changed";
    assert.deepEqual(await run("action", target), { error: "stale" }, change);
    assert.deepEqual(clicks, [], change);
    assert.deepEqual(await run("inspect", target), { error: "stale" }, change);
  }
});

test("reusing the same ref in a new observation cannot redirect or replay a single click", async () => {
  const { run, observe, clicks } = clickDocument();
  const old = await observe(snapshot);
  const current = await observe("c".repeat(32));
  assert.equal(old.ref, current.ref);
  assert.notEqual(old.snapshot_id, current.snapshot_id);
  assert.deepEqual(await run("inspect", old), { error: "stale" });
  assert.deepEqual(await run("action", old), { error: "stale" });
  assert.deepEqual(clicks, []);
  assert.deepEqual(await run("action", current), { dispatched: true, verified: false });
  assert.deepEqual(await run("action", current), { error: "stale" });
  assert.deepEqual(clicks, ["original"]);
});

function fixture() {
  const callbacks = {};
  const events = (name) => ({ addListener: (callback) => { callbacks[name] = callback; } });
  const attached = [], detached = [], commands = [], sockets = [];
  const tabs = new Map([[23, { id: 23, url: page, active: true }], [29, { id: 29, url: origin + "/two" }]]);
  let forward = async (_target, method) => method === "Page.getFrameTree" ? {
    frameTree: {
      frame: { id: "main-frame", url: page, loaderId: "initial-loader" },
      childFrames: [{ frame: { id: "child-frame", url: "https://child.example/" } }],
    },
  } : method === "Page.createIsolatedWorld" ? { executionContextId: 18 } : {};
  let beforeLookup;
  const browser = {
    runtime: { id: extensionID, getURL: (file) => extensionURL + file, onMessage: events("message") },
    action: { setBadgeText: async () => {} },
    tabs: {
      get: async (id) => {
        const wait = beforeLookup;
        beforeLookup = undefined;
        if (wait) await wait();
        return tabs.get(id);
      },
      onRemoved: events("removed"), onReplaced: events("replaced"), onUpdated: events("updated"),
    },
    debugger: {
      attach: async (...args) => { attached.push(args); },
      detach: async (target) => { detached.push(target); },
      sendCommand: async (...args) => { commands.push(args); return forward(...args); },
      onDetach: events("detach"), onEvent: events("event"),
    },
  };
  class Socket extends EventTarget {
    readyState = 0;
    bufferedAmount = 0;
    messages = [];
    constructor(url, protocol) {
      super();
      this.url = url;
      this.protocol = protocol;
      sockets.push(this);
    }
    open() {
      this.readyState = 1;
      this.dispatchEvent(new Event("open"));
    }
    close() {
      this.readyState = 3;
      this.dispatchEvent(new Event("close"));
    }
    send(value) { this.messages.push(JSON.parse(value)); }
    receive(value) { this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(value) })); }
  }
  installRelay(browser, Socket);
  const popup = { id: extensionID, url: extensionURL + "popup.html" };
  const message = (data, sender = popup) => new Promise((resolve) => callbacks.message(data, sender, resolve));
  const begin = () => message({ type: "pair", tabID: 23, url: page, port: 49231, code });
  const connect = async (readyTransform = (ready) => ready) => {
    const result = begin();
    await setImmediate();
    const socket = sockets.at(-1);
    assert.equal(socket.protocol, subprotocol);
    socket.open();
    const [hello] = socket.messages;
    assert.deepEqual(hello, { type: "hello", version: 1, code, target_id: hello.target_id });
    assert.match(hello.target_id, /^[a-f0-9]{32}$/);
    socket.receive(readyTransform({ type: "ready", version: 1, target_id: hello.target_id }));
    return { socket, targetID: hello.target_id, result: await result };
  };
  return { attached, detached, commands, callbacks, tabs, connect, message, sockets,
    setForward(callback) { forward = callback; },
    pauseNextLookup() {
      let start, release;
      const started = new Promise((resolve) => { start = resolve; });
      const gate = new Promise((resolve) => { release = resolve; });
      beforeLookup = () => {
        start();
        return gate;
      };
      return { started, release };
    } };
}

async function request(socket, id, method, params) {
  socket.receive({ id, method, params });
  await setImmediate();
  return socket.messages.find((message) => message.id === id);
}

test("wrong acknowledgement and non-popup senders do not attach a debugger", async () => {
  const relay = fixture();
  assert.equal(relay.callbacks.message(
    { type: "pair", tabID: 23, url: page, port: 49231, code },
    { id: extensionID, url: extensionURL + "popup.html", tab: { id: 23 } }, () => assert.fail(),
  ), false);
  assert.equal(relay.sockets.length, 0);
  const { result, socket } = await relay.connect((ready) => ({ ...ready, version: 2 }));
  assert.deepEqual(result, { state: "idle", error: "disconnected" });
  assert.equal(socket.readyState, 3);
  assert.deepEqual(relay.attached, []);
});

test("routes only the granted tab and filters tab discovery, commands and child frames", async () => {
  const relay = fixture();
  const { socket, targetID, result } = await relay.connect();
  assert.deepEqual(result, { state: "linked", origin });
  assert.deepEqual(relay.attached, [[{ tabId: 23 }, "1.3"]]);
  assert.deepEqual(await request(socket, 1, "Target.getTargetInfo", { targetId: targetID }), {
    id: 1, result: { targetInfo: { targetId: targetID, type: "page", url: page } },
  });
  assert.ok((await request(socket, 2, "Target.getTargetInfo", { targetId: "wrong" })).error);
  assert.ok((await request(socket, 3, "Target.getTargets", {})).error);
  assert.ok((await request(socket, 4, "Network.getCookies", {})).error);
  assert.ok((await request(socket, 5, "Page.navigate", { url: origin + "/two" })).error);
  assert.deepEqual(await request(socket, 6, "Page.getFrameTree", {}), {
    id: 6, result: { frameTree: { frame: { id: "main-frame", url: page } } },
  });
  assert.ok((await request(socket, 7, "Page.createIsolatedWorld", {
    frameId: "child-frame", worldName: "JarvisBrowser." + uuid, grantUniveralAccess: false,
  })).error);
  assert.deepEqual(relay.commands, [[{ tabId: 23 }, "Page.getFrameTree", {}]]);
  assert.deepEqual(await relay.message({ type: "revoke" }), { state: "idle" });
  await setImmediate();
  assert.equal(socket.readyState, 3);
  assert.deepEqual(relay.detached, [{ tabId: 23 }]);
});

async function navigationFixture() {
  const relay = fixture();
  const { socket, targetID } = await relay.connect();
  await request(socket, 1, "Page.getFrameTree", {});
  await request(socket, 2, "Page.createIsolatedWorld", {
    frameId: "main-frame", worldName: "JarvisBrowser." + uuid, grantUniveralAccess: false,
  });
  const params = { targetId: targetID, frameId: "main-frame", contextId: 18, from: page, url: origin + "/next" };
  const frame = { id: params.frameId, url: page, loaderId: "initial-loader" };
  function commit(overrides = {}) {
    Object.assign(frame, { loaderId: "next-loader", url: params.url }, overrides);
    relay.callbacks.updated(23, { status: "loading", url: frame.url });
    relay.callbacks.event({ tabId: 23 }, "Page.frameNavigated", { frame: { ...frame } });
    Object.assign(relay.tabs.get(23), { url: frame.url, status: "complete" });
  }
  function route(reply) {
    relay.setForward(async (_target, method) => {
      if (method === "Page.getFrameTree") return { frameTree: { frame: { ...frame } } };
      if (method === "Page.navigate") return reply();
      throw new Error("unexpected CDP method");
    });
  }
  return { ...relay, socket, params, commit, route, frame };
}

test("reviewed navigation binds the exact source, destination and document context", async () => {
  const { socket, params, commands } = await navigationFixture();
  let id = 2;
  for (const change of [
    { targetId: "other" }, { frameId: "child" }, { contextId: 17 }, { from: origin + "/wrong" },
    { url: page }, { url: origin + "/next#fragment" }, { url: "https://example.org/next" },
    { url: "https://user@example.com/next" }, { url: origin + "/../next" }, { referrer: page },
  ]) {
    assert.ok((await request(socket, ++id, "Jarvis.navigate", { ...params, ...change })).error);
  }
  assert.equal(commands.length, 2);
  socket.close();
});

for (const commitFirst of [true, false]) {
  test("navigation correlates the Chrome loader in either event order, commit first " + commitFirst, async () => {
    const { socket, params, commands, route, commit } = await navigationFixture();
    route(() => {
      if (commitFirst) commit();
      return { frameId: params.frameId, loaderId: "next-loader" };
    });
    socket.receive({ id: 3, method: "Jarvis.navigate", params });
    await setImmediate();
    if (!commitFirst) {
      assert.equal(socket.messages.some((message) => message.id === 3), false);
      commit();
      await setImmediate();
    }
    assert.deepEqual(socket.messages.at(-1), {
      id: 3, result: { frameId: params.frameId, url: params.url, committed: true },
    });
    assert.deepEqual(commands.filter(([, method]) => method === "Page.navigate"), [
      [{ tabId: 23 }, "Page.navigate", { frameId: params.frameId, url: params.url }],
    ]);
    assert.ok((await request(socket, 4, "Jarvis.navigate", params)).error);
    assert.ok((await request(socket, 5, "Runtime.evaluate",
      evaluate("observe", { expected_origin: origin, snapshot }))).error);
    const result = await request(socket, 6, "Target.getTargetInfo", { targetId: params.targetId });
    assert.equal(result.result.targetInfo.url, params.url);
    socket.close();
  });
}

test("a changed source, mismatched commit, download, redirect or revocation closes the lease", async () => {
  for (const kind of ["inactive", "source", "frame", "loader", "final", "download", "redirect", "revocation"]) {
    const { socket, params, commands, route, commit, frame, detached, callbacks, tabs } = await navigationFixture();
    if (kind === "source") frame.loaderId = "someone-else";
    if (kind === "inactive") tabs.get(23).active = false;
    route(() => {
      if (kind === "revocation") callbacks.removed(23);
      else if (kind === "redirect") commit({ url: origin + "/unexpected" });
      else if (kind === "frame") commit({ id: "wrong-frame" });
      else if (kind === "loader") commit({ loaderId: "different" });
      else if (kind === "final") { commit(); frame.loaderId = "unexpected"; }
      return { frameId: params.frameId, loaderId: "next-loader", isDownload: kind === "download" };
    });
    assert.equal(await request(socket, 3, "Jarvis.navigate", params), undefined, kind);
    assert.equal(socket.readyState, 3, kind);
    assert.deepEqual(detached, [{ tabId: 23 }], kind);
    const expectedCalls = kind === "source" || kind === "inactive" ? 0 : 1;
    assert.equal(commands.filter(([, method]) => method === "Page.navigate").length, expectedCalls);
  }
});

test("changing the granted document discards an in-flight response and revokes only that tab", async () => {
  const relay = fixture();
  const { socket } = await relay.connect();
  let finish;
  relay.setForward(() => new Promise((resolve) => { finish = resolve; }));
  socket.receive({ id: 1, method: "Page.enable", params: {} });
  await setImmediate();
  relay.callbacks.updated(29, { status: "loading" });
  assert.equal(socket.readyState, 1);
  relay.callbacks.updated(23, { url: origin + "/two" });
  finish({ result: "Discarded" });
  await setImmediate();
  assert.equal(socket.readyState, 3);
  assert.equal(socket.messages.some((message) => message.id === 1), false);
  assert.deepEqual(relay.detached, [{ tabId: 23 }]);
});

async function addSyntheticBinding(socket) {
  assert.ok((await request(socket, 1, "Page.getFrameTree", {})).result);
  assert.ok((await request(socket, 2, "Page.createIsolatedWorld", {
    frameId: "main-frame", worldName: "JarvisBrowser." + uuid, grantUniveralAccess: false,
  })).result);
  const name = "__jarvisDialog_" + uuid;
  assert.ok((await request(socket, 3, "Runtime.addBinding", { name, executionContextId: 18 })).result);
  return name;
}

async function dispatchSyntheticClick(relay, socket, id, name) {
  let finish, start;
  const dispatched = new Promise((resolve) => { start = resolve; });
  relay.setForward((_tab, method) => method === "Runtime.evaluate" ?
    new Promise((resolve) => {
      finish = resolve;
      start();
    }) : {});
  socket.receive({ id, method: "Runtime.evaluate", params: evaluate("action", {
    expected_origin: origin, snapshot_id: snapshot, ref: "r2", action: "click", dialog_binding: name,
  }) });
  await dispatched;
  relay.callbacks.event({ tabId: 23 }, "Runtime.bindingCalled", { name, executionContextId: 18, payload: "begin" });
  return finish;
}

test("a dialog can be answered only between a matching main-frame event and the approved click's end",
  { timeout: 5_000 }, async () => {
  const relay = fixture();
  const { socket, targetID } = await relay.connect();
  const name = await addSyntheticBinding(socket);
  assert.ok((await request(socket, 4, "Page.handleJavaScriptDialog", { accept: true })).error);
  const finish = await dispatchSyntheticClick(relay, socket, 5, name);
  const opening = { type: "prompt", url: page, message: "Synthetic dialog" };
  relay.callbacks.event({ tabId: 29 }, "Page.javascriptDialogOpening", { ...opening, frameId: "main-frame" });
  relay.callbacks.event({ tabId: 23 }, "Page.javascriptDialogOpening", { ...opening, frameId: "child-frame" });
  assert.ok((await request(socket, 6, "Page.handleJavaScriptDialog", { accept: true, promptText: "ok" })).error);
  relay.callbacks.event({ tabId: 23 }, "Page.javascriptDialogOpening", { ...opening, frameId: "main-frame" });
  assert.ok((await request(socket, 7, "Target.getTargetInfo", { targetId: targetID })).result);
  assert.ok((await request(socket, 8, "Page.handleJavaScriptDialog", { accept: true, promptText: "ok" })).result);
  relay.callbacks.event({ tabId: 23 }, "Page.javascriptDialogClosed", { frameId: "main-frame", result: true });
  relay.callbacks.event({ tabId: 23 }, "Runtime.bindingCalled", { name, executionContextId: 18, payload: "end" });
  finish({ result: { value: "{}" } });
  await setImmediate();
  assert.ok(socket.messages.find((message) => message.id === 5).result);
  assert.equal(socket.messages.filter((message) => message.method === "Page.javascriptDialogOpening").length, 1);
  assert.ok((await request(socket, 9, "Runtime.removeBinding", { name })).result);
  socket.close();
  await setImmediate();
  assert.deepEqual(relay.detached, [{ tabId: 23 }]);
});

test("local dialog dismissal during the tab check prevents a late debugger command", { timeout: 5_000 }, async () => {
  const relay = fixture();
  const { socket, targetID } = await relay.connect();
  const name = await addSyntheticBinding(socket);
  const finish = await dispatchSyntheticClick(relay, socket, 4, name);
  const opened = { type: "confirm", url: page, message: "Synthetic dialog", frameId: "main-frame" };
  relay.callbacks.event({ tabId: 23 }, "Page.javascriptDialogOpening", opened);
  assert.ok((await request(socket, 5, "Target.getTargetInfo", { targetId: targetID })).result);
  const lookup = relay.pauseNextLookup();
  socket.receive({ id: 6, method: "Page.handleJavaScriptDialog", params: { accept: true } });
  await lookup.started;
  relay.callbacks.event({ tabId: 23 }, "Page.javascriptDialogClosed", { frameId: "main-frame", result: false });
  relay.callbacks.event({ tabId: 23 }, "Page.javascriptDialogOpening", { ...opened, message: "Replacement" });
  lookup.release();
  await setImmediate();
  assert.equal(socket.messages.find((message) => message.id === 6).error.message, "relay_rejected");
  assert.ok((await request(socket, 7, "Page.handleJavaScriptDialog", { accept: true })).error);
  assert.equal(relay.commands.some(([, method]) => method === "Page.handleJavaScriptDialog"), false);
  finish({});
  await setImmediate();
  socket.close();
});
