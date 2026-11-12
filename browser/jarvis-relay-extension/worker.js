import {
  fields, limitedText, maxResponseBytes, pageOrigin, pairingTimeoutMS, pairingURL,
  parseMessage, positiveInteger, readyMessage, subprotocol, utf8, validatedCommand, version,
} from "./protocol.js";

export function installRelay(browser, Socket = WebSocket) {
  const popupURL = browser.runtime.getURL("popup.html");
  let current = null;

  function status() {
    if (current?.phase === "ready") return { state: "linked", origin: current.origin };
    return { state: current === null ? "idle" : "busy" };
  }

  function shareBadge(lease, text) {
    void browser.action.setBadgeText({ tabId: lease.tabID, text }).catch(() => {});
  }

  function revoke(lease) {
    if (lease !== current || lease.phase === "closing") return;
    lease.phase = "closing";
    clearTimeout(lease.timer);
    lease.finish({ state: "idle", error: "disconnected" });
    if (lease.socket && lease.socket.readyState < 2) lease.socket.close();
    shareBadge(lease, "");
    void Promise.resolve(lease.attachTask).catch(() => {}).then(async () => {
      if (lease.attached) {
        await browser.debugger.detach({ tabId: lease.tabID }).catch(() => {});
      }
    }).finally(() => {
      if (current === lease) current = null;
    });
  }

  async function sameTab(lease, requireActive = false) {
    if (current !== lease || lease.phase === "closing") return null;
    let tab;
    try {
      tab = await browser.tabs.get(lease.tabID);
    } catch {
      revoke(lease);
      return null;
    }
    if (current !== lease || lease.phase === "closing") return null;
    if (!tab || tab.id !== lease.tabID || tab.incognito || tab.url !== lease.url ||
        tab.pendingUrl !== undefined || tab.status === "loading" || (requireActive && !tab.active)) {
      revoke(lease);
      return null;
    }
    return tab;
  }

  function emit(lease, value) {
    if (current !== lease || lease.phase !== "ready" || lease.socket.readyState !== 1) return;
    const frame = JSON.stringify(value);
    if (utf8.encode(frame).length > maxResponseBytes || lease.socket.bufferedAmount > maxResponseBytes) {
      revoke(lease);
      return;
    }
    lease.socket.send(frame);
  }

  async function sendCommand(lease, method, command, tab) {
    if (method === "Target.getTargetInfo") {
      return { targetInfo: { targetId: lease.targetID, type: "page", url: tab.url } };
    }
    if (command.dialog !== undefined) {
      lease.dialog = {
        binding: command.dialog, began: false, ended: false, opened: false, closed: false,
        handled: false, kind: null,
      };
    }
    if (method === "Page.handleJavaScriptDialog") {
      // Chrome may report a local dismissal while the exact-tab lookup awaits.
      const dialog = command.dialogToHandle;
      if (lease.dialog !== dialog || dialog.closed || dialog.ended || dialog.handled) throw new Error();
      dialog.handled = true;
    }
    const result = await browser.debugger.sendCommand({ tabId: lease.tabID }, method, command.params);
    if (method === "Page.getFrameTree") {
      const frame = result?.frameTree?.frame;
      if (!limitedText(frame?.id, 128) || !frame.id ||
          (frame.url !== lease.url && frame.url + (frame.urlFragment ?? "") !== lease.url)) throw new Error();
      lease.frameID = frame.id;
      // Child-frame URLs are outside the shared main document.
      return { frameTree: { frame: { id: frame.id, url: lease.url } } };
    }
    if (method === "Page.createIsolatedWorld") {
      if (!positiveInteger(result?.executionContextId)) throw new Error();
      lease.contextID = result.executionContextId;
    }
    if (method === "Runtime.addBinding") lease.binding = command.params.name;
    if (method === "Runtime.removeBinding") lease.binding = null;
    return result ?? {};
  }

  function isDialogContinuation(lease, method) {
    return lease.dialog !== null && lease.inFlight.size === 1 &&
      (method === "Target.getTargetInfo" || method === "Page.handleJavaScriptDialog");
  }

  async function onCommand(lease, value) {
    if (lease.phase === "attaching") await lease.attachTask;
    if (lease.phase !== "ready") return;
    if (!fields(value, ["id", "method", "params"]) || !positiveInteger(value.id) ||
        value.id <= lease.lastID || value.id > 1_000_000 || !limitedText(value.method, 80)) {
      revoke(lease);
      return;
    }
    const { id, method, params } = value;
    lease.lastID = id;
    const rejected = () => emit(lease, { id, error: { code: -32000, message: "relay_rejected" } });
    if (lease.inFlight.size && !isDialogContinuation(lease, method)) {
      rejected();
      return;
    }
    lease.inFlight.add(id);
    try {
      const command = await validatedCommand(method, params, lease);
      if (!command) {
        rejected();
        return;
      }
      const tab = await sameTab(lease);
      if (!tab) return;
      const result = await sendCommand(lease, method, command, tab);
      if (command.dialog !== undefined) lease.dialog = null;
      if (await sameTab(lease)) emit(lease, { id, result });
    } catch {
      rejected();
    } finally {
      lease.inFlight.delete(id);
    }
  }

  async function attach(lease) {
    try {
      if (!await sameTab(lease, true)) return;
      await browser.debugger.attach({ tabId: lease.tabID }, "1.3");
      lease.attached = true;
      if (!await sameTab(lease, true)) return;
      clearTimeout(lease.timer);
      lease.phase = "ready";
      shareBadge(lease, "1");
      lease.finish(status());
    } catch {
      revoke(lease);
    }
  }

  function connect(lease, url, code) {
    const socket = new Socket(url, subprotocol);
    lease.socket = socket;
    socket.addEventListener("open", () => {
      if (lease !== current || lease.phase !== "connecting" || socket.protocol !== subprotocol) {
        revoke(lease);
        return;
      }
      socket.send(JSON.stringify({ type: "hello", version, code, target_id: lease.targetID }));
      code = null;
    });
    socket.addEventListener("message", ({ data }) => {
      if (lease !== current || lease.phase === "closing") return;
      const value = parseMessage(data);
      if (lease.phase === "connecting") {
        if (!readyMessage(value, lease.targetID)) {
          revoke(lease);
          return;
        }
        lease.phase = "attaching";
        lease.attachTask = attach(lease);
      } else {
        void onCommand(lease, value);
      }
    });
    socket.addEventListener("close", () => revoke(lease));
    socket.addEventListener("error", () => revoke(lease));
  }

  async function pair(message) {
    if (current !== null) return status();
    const url = pairingURL(message.port, message.code);
    const origin = pageOrigin(message.url);
    if (!url || !origin || !positiveInteger(message.tabID)) return { state: "idle", error: "invalid" };

    const lease = {
      tabID: message.tabID, targetID: crypto.randomUUID().replaceAll("-", ""), url: message.url, origin,
      phase: "connecting", socket: null, attached: false, attachTask: null, timer: null,
      frameID: null, contextID: null, binding: null, dialog: null, lastID: 0, inFlight: new Set(),
    };
    const finished = new Promise((resolve) => { lease.finish = resolve; });
    current = lease;
    lease.timer = setTimeout(() => revoke(lease), pairingTimeoutMS);
    try {
      if (await sameTab(lease, true)) connect(lease, url, message.code);
    } catch {
      revoke(lease);
    }
    return finished;
  }

  browser.runtime.onMessage.addListener((message, sender, send) => {
    if (sender.id !== browser.runtime.id || sender.url !== popupURL || sender.tab !== undefined) return false;
    if (fields(message, ["type"]) && message.type === "status") {
      send(status());
      return false;
    }
    if (fields(message, ["type"]) && message.type === "revoke") {
      if (current) revoke(current);
      send({ state: "idle" });
      return false;
    }
    if (fields(message, ["type", "tabID", "url", "port", "code"]) && message.type === "pair") {
      void pair(message).then(send, () => send({ state: "idle", error: "disconnected" }));
      return true;
    }
    return false;
  });

  function stopTab(tabID) {
    if (current?.tabID === tabID) revoke(current);
  }

  browser.tabs.onRemoved.addListener(stopTab);
  browser.tabs.onReplaced.addListener((_addedTabID, removedTabID) => stopTab(removedTabID));
  browser.tabs.onUpdated.addListener((tabID, change) => {
    if (current?.tabID === tabID &&
        (change.status === "loading" || (change.url !== undefined && change.url !== current.url))) {
      revoke(current);
    }
  });
  browser.debugger.onDetach.addListener(({ tabId }) => stopTab(tabId));
  browser.debugger.onEvent.addListener((source, method, params) => {
    const lease = current;
    if (lease?.phase !== "ready" || source.tabId !== lease.tabID || source.sessionId !== undefined) return;
    if (method === "Inspector.detached" || method === "Runtime.executionContextsCleared" ||
        (method === "Runtime.executionContextDestroyed" && params.executionContextId === lease.contextID) ||
        (method === "Page.frameNavigated" && !params.frame?.parentId) ||
        (["Page.navigatedWithinDocument", "Page.frameDetached", "Page.frameStartedNavigating"].includes(method) &&
          params.frameId === lease.frameID)) {
      revoke(lease);
      return;
    }

    const dialog = lease.dialog;
    if (!dialog) return;
    if (method === "Runtime.bindingCalled" && params.name === dialog.binding &&
        params.executionContextId === lease.contextID) {
      if (params.payload === "begin" && !dialog.began) dialog.began = true;
      else if (params.payload === "end" && dialog.began && !dialog.ended) dialog.ended = true;
      else return;
      emit(lease, { method, params });
    } else if (method === "Page.javascriptDialogOpening" && !dialog.opened &&
               params.frameId === lease.frameID && params.url === lease.url &&
               ["alert", "confirm", "prompt"].includes(params.type) && limitedText(params.message, 512)) {
      dialog.opened = true;
      dialog.kind = params.type;
      emit(lease, { method, params });
    } else if (method === "Page.javascriptDialogClosed" && params.frameId === lease.frameID &&
               dialog.opened && !dialog.closed && typeof params.result === "boolean") {
      dialog.closed = true;
      emit(lease, { method, params });
    }
  });
}

if (globalThis.chrome?.runtime?.id) installRelay(chrome);
