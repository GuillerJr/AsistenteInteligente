export const version = 1;
export const subprotocol = "jarvis-browser-relay-v1";
export const pairingTimeoutMS = 8_000;
export const maxRequestBytes = 65_536;
export const maxResponseBytes = 262_144;
export const utf8 = new TextEncoder();

const scripts = {
  "8c64f5f2fd6e113d69a60a799d4307c773dcf21b55652c14a10b9f46735bebea": "observe",
  "99da50148e608ba56b83c59c8cd50c6c77e2562a34e70acdf39aa6192e8343f3": "inspect",
  "f1b50b845865d111db0891e30ddd74bd70e6214c98633ed824d8d2b2d54d3a1d": "action",
  "b74e3f1640b96f636adc260ce3be44b9d7f4a0c6aeeb87b34f23683830960c7a": "upload",
};
const expressionPrefix = "(function(payload){'use strict';\n";
const expressionSuffix = "\n})(";
const identifier = /^[a-f0-9]{32}$/;
const reference = /^r(?:[1-9]|[1-5][0-9]|6[0-4])$/;
const uuid = "[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}";
const dialogBinding = new RegExp("^__jarvisDialog_" + uuid + "$", "i");
const worldName = new RegExp("^JarvisBrowser\\." + uuid + "$", "i");
const keys = new Set(["Enter", "Tab", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft",
  "ArrowRight", "Home", "End"]);

export function record(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function fields(value, required, optional = []) {
  return record(value) && required.every((key) => Object.hasOwn(value, key)) &&
    Object.keys(value).every((key) => required.includes(key) || optional.includes(key));
}

export function positiveInteger(value) {
  return Number.isSafeInteger(value) && value > 0;
}

export function limitedText(value, maxBytes) {
  return typeof value === "string" && !value.includes("\0") && utf8.encode(value).length <= maxBytes;
}

export function pairingURL(port, code) {
  if (!Number.isInteger(port) || port < 1024 || port > 65535 ||
      typeof code !== "string" || !/^[a-f0-9]{64}$/.test(code)) {
    return null;
  }
  return `ws://127.0.0.1:${port}/jarvis-browser-relay`;
}

export function pageOrigin(raw) {
  if (!limitedText(raw, 4096)) return null;
  try {
    const url = new URL(raw);
    if (url.username || url.password) return null;
    if (url.protocol === "https:" || (url.protocol === "http:" && url.hostname === "127.0.0.1")) {
      return url.origin;
    }
  } catch {
    // Chrome exposes a URL only if the user has granted activeTab.
  }
  return null;
}

export function readyMessage(value, targetID) {
  return fields(value, ["type", "version", "target_id"]) &&
    value.type === "ready" && value.version === version && value.target_id === targetID;
}

export function parseMessage(raw) {
  if (!limitedText(raw, maxRequestBytes)) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function isReference(value) {
  return typeof value === "string" && reference.test(value);
}

function isIdentifier(value) {
  return typeof value === "string" && identifier.test(value);
}

function sameOriginForm(value, origin) {
  return pageOrigin(value) === origin;
}

function isFileContent(value) {
  if (!limitedText(value, 10_924) ||
      !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value)) return false;
  const padding = value.endsWith("==") ? 2 : value.endsWith("=") ? 1 : 0;
  return value.length * 3 / 4 - padding <= 8192;
}

function validAction(payload, required, lease) {
  const fieldsByAction = { click: [], fill: ["text"], select: ["value"], scroll: [], press: ["key"] };
  if (!Object.hasOwn(fieldsByAction, payload.action)) return false;
  const valueKeys = fieldsByAction[payload.action];
  if (!fields(payload, [...required, "action", ...valueKeys], ["tab_id", "keep_snapshot", "dialog_binding"])) {
    return false;
  }
  if (Object.hasOwn(payload, "tab_id") && !isIdentifier(payload.tab_id)) return false;
  if (Object.hasOwn(payload, "keep_snapshot") && payload.keep_snapshot !== true) return false;
  if (Object.hasOwn(payload, "dialog_binding") &&
      (payload.action !== "click" || payload.dialog_binding !== lease.binding || lease.dialog !== null)) {
    return false;
  }
  if (payload.action === "fill") return limitedText(payload.text, 8000);
  if (payload.action === "select") return limitedText(payload.value, 2048);
  if (payload.action === "press") return keys.has(payload.key);
  return true;
}

function validPayload(kind, payload, lease) {
  if (!record(payload) || payload.expected_origin !== lease.origin) return false;
  if (kind === "observe") {
    return fields(payload, ["expected_origin", "snapshot"]) && isIdentifier(payload.snapshot);
  }
  const required = ["expected_origin", "snapshot_id", "ref"];
  if (!isIdentifier(payload.snapshot_id) || !isReference(payload.ref)) return false;
  if (kind === "action") return validAction(payload, required, lease);
  if (kind === "inspect") {
    if (Object.hasOwn(payload, "expected_form_url")) {
      return fields(payload, [...required, "expected_form_url"]) &&
        sameOriginForm(payload.expected_form_url, lease.origin);
    }
    const { action } = payload;
    if (action !== undefined) return validAction(payload, required, lease);
    return fields(payload, required);
  }
  if (kind === "upload") {
    return fields(payload, [...required, "expected_form_url", "filename", "bytes_base64"]) &&
      sameOriginForm(payload.expected_form_url, lease.origin) &&
      limitedText(payload.filename, 255) && payload.filename.length > 0 &&
      !/[/\\\u0000-\u001f\u007f]/u.test(payload.filename) &&
      payload.filename !== "." && payload.filename !== ".." &&
      isFileContent(payload.bytes_base64);
  }
  return false;
}

async function validatedEvaluation(params, lease) {
  if (!fields(params, ["expression", "contextId", "returnByValue", "awaitPromise", "includeCommandLineAPI"]) ||
      lease.contextID === null || params.contextId !== lease.contextID || params.returnByValue !== true ||
      params.awaitPromise !== false || params.includeCommandLineAPI !== false ||
      !limitedText(params.expression, 28_000) || !params.expression.startsWith(expressionPrefix) ||
      !params.expression.endsWith(")")) {
    return null;
  }
  const end = params.expression.indexOf(expressionSuffix, expressionPrefix.length);
  if (end < 0) return null;
  const body = params.expression.slice(expressionPrefix.length, end);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", utf8.encode(body)));
  const kind = scripts[Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("")];
  if (!kind) return null;
  const payload = parseMessage(params.expression.slice(end + expressionSuffix.length, -1));
  if (!validPayload(kind, payload, lease)) return null;
  // Re-encode the approved payload. Never pass a JSON-looking JS expression verbatim.
  return {
    params: { ...params, expression: expressionPrefix + body + expressionSuffix + JSON.stringify(payload) + ")" },
    dialog: kind === "action" ? payload.dialog_binding : undefined,
  };
}

export async function validatedCommand(method, params, lease) {
  switch (method) {
    case "Jarvis.navigate": {
      if (!fields(params, ["targetId", "frameId", "contextId", "from", "url"]) ||
          params.targetId !== lease.targetID || !lease.frameID || params.frameId !== lease.frameID ||
          !lease.loaderID || !positiveInteger(lease.contextID) || params.contextId !== lease.contextID ||
          params.from !== lease.url || params.from === params.url || lease.dialog || lease.binding ||
          !lease.origin || pageOrigin(params.url) !== lease.origin || params.url.includes("#") ||
          new URL(params.url).href !== params.url) break;
      // The relay accepts one reviewed destination. It never forwards arbitrary
      // Page.navigate arguments, history indices, referrers or caller-defined headers.
      return { params: { url: params.url, frameId: lease.frameID } };
    }
    case "Target.getTargetInfo":
      if (fields(params, ["targetId"]) && params.targetId === lease.targetID) return { params };
      break;
    case "Page.enable":
    case "Page.getFrameTree":
      if (fields(params, [])) return { params };
      break;
    case "Page.createIsolatedWorld":
      if (fields(params, ["frameId", "worldName", "grantUniveralAccess"]) &&
          lease.frameID !== null && params.frameId === lease.frameID && params.grantUniveralAccess === false &&
          typeof params.worldName === "string" && worldName.test(params.worldName)) return { params };
      break;
    case "Runtime.evaluate":
      return validatedEvaluation(params, lease);
    case "Runtime.addBinding":
      if (fields(params, ["name", "executionContextId"]) &&
          lease.contextID !== null && params.executionContextId === lease.contextID &&
          typeof params.name === "string" && dialogBinding.test(params.name) && lease.binding === null) {
        return { params };
      }
      break;
    case "Runtime.removeBinding":
      if (fields(params, ["name"]) && lease.binding !== null && params.name === lease.binding &&
          lease.dialog === null) return { params };
      break;
    case "Page.handleJavaScriptDialog": {
      const dialog = lease.dialog;
      if (!dialog?.opened || !dialog.began || dialog.ended || dialog.closed || dialog.handled ||
          !fields(params, ["accept"], ["promptText"]) || typeof params.accept !== "boolean" ||
          (dialog.kind === "alert" && !params.accept)) break;
      const prompt = dialog.kind === "prompt" && params.accept;
      if (prompt ? limitedText(params.promptText, 2048) : !Object.hasOwn(params, "promptText")) {
        return { params, dialogToHandle: dialog };
      }
      break;
    }
  }
  return null;
}
