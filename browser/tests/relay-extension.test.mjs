import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { setImmediate } from "node:timers/promises";
import test from "node:test";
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

function fixture() {
  const callbacks = {};
  const events = (name) => ({ addListener: (callback) => { callbacks[name] = callback; } });
  const attached = [], detached = [], commands = [], sockets = [];
  const tabs = new Map([[23, { id: 23, url: page, active: true }], [29, { id: 29, url: origin + "/two" }]]);
  let forward = async (_target, method) => method === "Page.getFrameTree" ? {
    frameTree: {
      frame: { id: "main-frame", url: page },
      childFrames: [{ frame: { id: "child-frame", url: "https://child.example/" } }],
    },
  } : method === "Page.createIsolatedWorld" ? { executionContextId: 18 } : {};
  const browser = {
    runtime: { id: extensionID, getURL: (file) => extensionURL + file, onMessage: events("message") },
    action: { setBadgeText: async () => {} },
    tabs: {
      get: async (id) => tabs.get(id),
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
    setForward(callback) { forward = callback; } };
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

test("a dialog can be answered only between a matching main-frame event and the approved click's end", async () => {
  const relay = fixture();
  const { socket, targetID } = await relay.connect();
  assert.ok((await request(socket, 1, "Page.getFrameTree", {})).result);
  assert.ok((await request(socket, 2, "Page.createIsolatedWorld", {
    frameId: "main-frame", worldName: "JarvisBrowser." + uuid, grantUniveralAccess: false,
  })).result);
  const name = "__jarvisDialog_" + uuid;
  assert.ok((await request(socket, 3, "Runtime.addBinding", { name, executionContextId: 18 })).result);
  assert.ok((await request(socket, 4, "Page.handleJavaScriptDialog", { accept: true })).error);
  let finish;
  relay.setForward((_tab, method) => method === "Runtime.evaluate" ?
    new Promise((resolve) => { finish = resolve; }) : {});
  socket.receive({ id: 5, method: "Runtime.evaluate", params: evaluate("action", {
    expected_origin: origin, snapshot_id: snapshot, ref: "r2", action: "click", dialog_binding: name,
  }) });
  await setImmediate();
  relay.callbacks.event({ tabId: 23 }, "Runtime.bindingCalled", { name, executionContextId: 18, payload: "begin" });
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
