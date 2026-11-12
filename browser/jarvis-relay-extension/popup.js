import { pageOrigin, pairingURL } from "./protocol.js";

const form = document.querySelector("#pair");
const port = document.querySelector("#port");
const code = document.querySelector("#code");
const connect = document.querySelector("#connect");
const revoke = document.querySelector("#revoke");
const instructions = document.querySelector("#instructions");
const status = document.querySelector("#status");
const errors = {
  invalid: "Comprueba el puerto y copia el código completo que muestra Jarvis.",
  disconnected: "No se pudo mantener el vínculo. Genera otro código en Jarvis y vuelve a intentarlo.",
};

let tab = null;
let pending = false;
let linked = false;

function paint(value) {
  linked = value.state === "linked";
  const busy = value.state === "busy";
  instructions.hidden = linked;
  form.hidden = linked;
  revoke.hidden = !linked;
  port.disabled = busy;
  code.disabled = busy;
  connect.disabled = busy || !tab;
  connect.textContent = busy ? "Vinculando…" : "Vincular esta pestaña";
  const text = linked ? `Acceso activo para ${value.origin}` :
    errors[value.error] ?? (!tab ? "Abre esta extensión en la pestaña web que quieres vincular." : "");
  status.textContent = text;
  status.hidden = !text;
  status.dataset.error = String(Boolean(value.error));
}

async function readStatus() {
  if (pending) return;
  try {
    const value = await chrome.runtime.sendMessage({ type: "status" });
    if (pending) return;
    if (linked && value.state === "idle") paint({ ...value, error: "disconnected" });
    else if (!status.textContent || value.state !== "idle") paint(value);
  } catch {
    if (!pending) paint({ state: "idle", error: "disconnected" });
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pending || !tab) return;
  const portNumber = Number(port.value);
  const pairingCode = code.value.trim();
  if (!pairingURL(portNumber, pairingCode)) {
    paint({ state: "idle", error: "invalid" });
    return;
  }
  pending = true;
  paint({ state: "busy" });
  code.value = "";
  try {
    paint(await chrome.runtime.sendMessage({
      type: "pair", tabID: tab.id, url: tab.url, port: portNumber, code: pairingCode,
    }));
    if (linked) revoke.focus();
    else code.focus();
  } catch {
    paint({ state: "idle", error: "disconnected" });
  } finally {
    pending = false;
  }
});

revoke.addEventListener("click", async () => {
  if (pending) return;
  pending = true;
  revoke.disabled = true;
  try {
    paint(await chrome.runtime.sendMessage({ type: "revoke" }));
    port.focus();
  } catch {
    paint({ state: "idle", error: "disconnected" });
  } finally {
    pending = false;
    revoke.disabled = false;
  }
});

connect.disabled = true;
try {
  const [selected] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (selected?.id && !selected.incognito && pageOrigin(selected.url)) tab = selected;
  paint(await chrome.runtime.sendMessage({ type: "status" }));
} catch {
  paint({ state: "idle", error: "disconnected" });
}
setInterval(readStatus, 1_000);
