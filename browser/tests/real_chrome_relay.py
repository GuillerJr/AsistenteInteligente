"""Drive only Chrome's own extension popup on a fresh, pipe-only macOS CI browser."""

import json
import os
import re
import select
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
EXTENSION = "jnchcajmapjegjmmkgobjocafhkdpfmk"
POPUP = f"chrome-extension://{EXTENSION}/popup.html"
# Give Chrome anonymous DevTools pipes on descriptors 3 and 4. It never gets
# the invitation stream or the test process's environment or key files.
EXEC = """
import os,sys
os.dup2(0,3)
os.dup2(1,4)
fd=os.open(os.devnull,os.O_RDWR)
os.dup2(fd,0)
os.dup2(fd,1)
os.execv(sys.argv[1],sys.argv[1:])
"""


class Chrome:
    def __init__(self, root):
        self.seq = 0
        self.buffer = bytearray()
        self.child = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                EXEC,
                CHROME,
                "--headless=new",
                "--user-data-dir=" + str(root / "profile"),
                "--remote-debugging-pipe",
                "--enable-unsafe-extension-debugging",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-component-update",
                "--metrics-recording-only",
                "--disable-crashpad-for-testing",
                "--disable-updater-scheduler",
                "--disable-features=MediaRouter,OptimizationHints",
                "--password-store=basic",
                "--use-mock-keychain",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "about:blank",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(root),
                "TMPDIR": str(root),
                "LANG": "en_US.UTF-8",
            },
            cwd=root,
        )

    def call(self, method, params=None, *, session=None, timeout=6):
        self.seq += 1
        request = {"id": self.seq, "method": method, "params": params or {}}
        if session:
            request["sessionId"] = session
        self.child.stdin.write(json.dumps(request).encode() + b"\0")
        self.child.stdin.flush()
        deadline = time.monotonic() + timeout
        while True:
            while 0 not in self.buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([self.child.stdout], [], [], remaining)[0]:
                    raise TimeoutError(method)
                part = os.read(self.child.stdout.fileno(), 65_536)
                if not part or len(self.buffer) > 1_048_576:
                    raise RuntimeError(method)
                self.buffer.extend(part)
            end = self.buffer.index(0)
            msg = json.loads(self.buffer[:end])
            del self.buffer[: end + 1]
            if msg.get("id") == self.seq and msg.get("sessionId") == session:
                if "error" in msg:
                    # Report only the command name and numeric error, never the reply body.
                    print("CDP", method, msg["error"].get("code"), file=sys.stderr)
                    raise RuntimeError(method)
                return msg["result"]

    def target(self, url, types):
        # This transport is inherited from our own subprocess only. The action
        # needs its tab target, whereas the popup is a separate renderer.
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            targets = self.call("Target.getTargets", {"filter": [{"type": t} for t in types]})
            matches = [t["targetId"] for t in targets["targetInfos"] if t["url"] == url]
            if matches:
                (target,) = matches
                return target
            time.sleep(0.05)
        raise TimeoutError("target")

    def close(self):
        try:
            self.call("Browser.close", timeout=2)
        except (OSError, RuntimeError):
            pass  # Chrome can close the transport before sending its acknowledgement.
        finally:
            self.child.stdin.close()
            self.child.stdout.close()
            try:
                self.child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.child.terminate()
                try:
                    self.child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=2)
                raise
        if self.child.returncode != 0:
            raise RuntimeError("chrome_exit")


def attach(chrome, target):
    return chrome.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]


def evaluate(chrome, session, expression):
    result = chrome.call(
        "Runtime.evaluate", {"expression": expression, "returnByValue": True}, session=session
    )
    return result["result"].get("value")


def wait_for(chrome, session, expression):
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        if evaluate(chrome, session, expression) is True:
            return
        time.sleep(0.05)
    raise TimeoutError("document")


def pair(chrome, extension, origin, invitation):
    loaded = chrome.call("Extensions.loadUnpacked", {"path": str(extension)})
    if loaded["id"] != EXTENSION:
        raise RuntimeError("extension_identity")
    control = origin + "/other?unlinked"
    selected = origin + "/batch"
    decoy = chrome.call("Target.createTarget", {"url": control})["targetId"]
    chrome.target(control, ["tab"])
    page = chrome.call("Target.createTarget", {"url": selected})["targetId"]
    chrome.call("Target.activateTarget", {"targetId": page})
    tab = chrome.target(selected, ["tab"])
    session = attach(chrome, page)
    wait_for(
        chrome,
        session,
        "document.readyState === 'complete' && !document.hidden"
        " && location.href === " + json.dumps(selected),
    )
    chrome.call("Target.detachFromTarget", {"sessionId": session})
    # Opening popup.html as a web page would not grant activeTab.
    chrome.call("Extensions.triggerAction", {"id": EXTENSION, "targetId": tab})
    popup = attach(chrome, chrome.target(POPUP, ["other", "page", "background_page"]))
    wait_for(
        chrome,
        popup,
        "document.readyState === 'complete' && "
        "document.querySelector('#connect')?.disabled === false",
    )
    submitted = evaluate(
        chrome,
        popup,
        f"""
        (() => {{
            if (location.href !== {json.dumps(POPUP)}) return false;
            const values = {json.dumps(invitation)};
            document.querySelector('#port').value = values.port;
            document.querySelector('#code').value = values.code;
            document.querySelector('#pair').requestSubmit();
            return true;
        }})()
    """,
    )
    if submitted is not True:
        raise RuntimeError("popup")
    wait_for(chrome, popup, "document.querySelector('#revoke')?.hidden === false")
    chrome.call("Target.detachFromTarget", {"sessionId": popup})
    return {page: origin + "/other", decoy: control}


def main():
    root = Path.cwd()
    if (
        sys.platform != "darwin"
        or os.environ.get("JARVIS_RELAY_FIXTURE") != "ci"
        or root.parent != Path("/private/tmp")
        or not root.name.startswith("jarvis-browser-http-")
        or root.stat().st_uid != os.getuid()
        or root.stat().st_mode & 0o077
    ):
        raise RuntimeError("profile")
    origin = sys.argv[1]
    if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}", origin):
        raise ValueError("origin")
    invitation = json.loads(sys.stdin.buffer.readline(256))
    if not (
        set(invitation) == {"port", "code"}
        and 1024 <= invitation["port"] <= 65535
        and re.fullmatch("[a-f0-9]{64}", invitation["code"])
    ):
        raise ValueError("invitation")
    # Chrome can write generated metadata. Only give it a disposable copy.
    home = root / "chrome"
    home.mkdir(mode=0o700)
    extension = home / "extension"
    extension.mkdir(mode=0o700)
    source = Path(__file__).resolve().parents[1] / "jarvis-relay-extension"
    for name in (
        "manifest.json",
        "worker.js",
        "protocol.js",
        "popup.js",
        "popup.css",
        "popup.html",
    ):
        shutil.copyfile(source / name, extension / name)
    chrome = Chrome(home)
    try:
        expected = pair(chrome, extension, origin, invitation)
        (root / "paired").touch()
        # EOF indicates that the Swift test completed or the parent closed.
        # The signed service scenario allows four turns of up to 18 seconds.
        if not select.select([sys.stdin.buffer], [], [], 90)[0] or sys.stdin.buffer.read(1):
            raise TimeoutError("controller")
        for target, url in expected.items():
            info = chrome.call("Target.getTargetInfo", {"targetId": target}, timeout=1)
            if info["targetInfo"]["url"] != url:
                raise RuntimeError("unexpected_navigation")
        (root / "checked").touch()
    finally:
        chrome.close()
        (root / "chrome-stopped").touch()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__)]
        print("Jarvis Chrome QA", type(error).__name__, "lines", lines, file=sys.stderr)
        raise SystemExit(1) from None
