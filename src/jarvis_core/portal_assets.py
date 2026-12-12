"""Inert previews. Remote markup never supplies a fetch URL to the browser."""

from __future__ import annotations

import base64
import re
import secrets
from html import escape
from html.parser import HTMLParser

from jarvis_core.web import WebError

PORTAL_MAX_ASSETS = 8
PORTAL_ASSET_PATH_LIMIT = 160
PORTAL_ASSET_TYPES = {
    "css": "text/css", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
}
HTML_LIMIT = 256 * 1024
_TAGS = frozenset((
    "h1 h2 h3 h4 h5 h6 div section article aside header footer main p span em strong b i u s "
    "ol ul li dl dt dd small code pre blockquote table caption thead tbody tfoot tr td th "
    "figure figcaption time br hr"
).split())
_CSS = re.compile(r"""[A-Za-z0-9_.:,;#%{}*!+~\-\s>"'\[\]=]*\Z""", re.ASCII)


def asset_type(path):
    return PORTAL_ASSET_TYPES.get(path.rpartition(".")[2])


def _dimensions(body, media):
    if media == "image/png":
        if not body.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") or len(body) < 33:
            return None
        return int.from_bytes(body[16:20], "big"), int.from_bytes(body[20:24], "big")
    if media == "image/jpeg" and body.startswith(b"\xff\xd8"):
        pos = 2
        for _ in range(128):
            if pos + 4 > len(body) or body[pos] != 255:
                break
            marker = body[pos + 1]
            size = int.from_bytes(body[pos + 2:pos + 4], "big")
            end = pos + 2 + size
            if size < 2 or end > len(body) or marker in (0xDA, 0xD9):
                break
            if marker in (0xC0, 0xC1, 0xC2) and size >= 8:
                return (int.from_bytes(body[pos + 7:pos + 9], "big"),
                        int.from_bytes(body[pos + 5:pos + 7], "big"))
            pos = end
    return None


def _image(body, media):
    dimensions = _dimensions(body, media)
    if (not dimensions or min(dimensions) < 1 or max(dimensions) > 4096
            or dimensions[0] * dimensions[1] > 4_194_304):
        raise WebError("portal_image_invalid")
    return b"data:" + media.encode("ascii") + b";base64," + base64.b64encode(body)


def _stylesheet(body):
    # A static subset without functions, imports, escapes, comments in tokens,
    # URL syntax or HTML delimiters. The CSP also excludes network sources.
    css = body.decode("utf-8")
    if not _CSS.fullmatch(css) or css.count("{") > 1024:
        raise WebError("portal_style_invalid")
    return body


class PortalPreview(HTMLParser):
    """Rebuild only presentation tags and exact, declared local references."""

    def __init__(self, document_path, approved):
        super().__init__()
        self.directory = document_path.rpartition("/")[0] + "/"
        self.approved = frozenset(approved)
        self.wanted = {}
        self.parts = []
        self.nonce = secrets.token_hex(16)
        self._hidden = False

    def _reference(self, raw, *, style):
        if not raw:
            return None
        # No URL normalization, decoding, network authority or base tag.
        path = raw if raw.startswith("/") else self.directory + raw
        if path not in self.approved or (asset_type(path) == "text/css") != style:
            return None
        self.wanted[path] = asset_type(path)
        return path

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._hidden = True
            return
        fields = dict(attrs)
        if len(fields) != len(attrs):
            return
        if tag == "link" and (fields.get("rel") or "").lower() == "stylesheet":
            self._reference(fields.get("href"), style=True)
            return
        if tag not in _TAGS and tag != "img":
            return
        safe = "".join(f' {k}="{escape(fields[k])}"' for k in ("id", "class", "alt")
                       if fields.get(k))
        if tag == "img":
            if path := self._reference(fields.get("src"), style=False):
                self.parts.append((path, safe.encode()))
        else:
            self.parts.append(f"<{tag}{safe}>".encode())

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self._hidden = False
        if tag in _TAGS and tag not in {"br", "hr"}:
            self.parts.append(f"</{tag}>".encode())

    def handle_data(self, data):
        if not self._hidden:
            self.parts.append(escape(data, quote=False).encode())

    async def render(self, document, fetch, limit):
        try:
            self.feed(document.decode("utf-8"))
            self.close()
        except (AssertionError, ValueError):
            raise WebError("portal_markup_invalid") from None
        if len(self.parts) > 8192:
            raise WebError("portal_markup_limit")
        output = bytearray(b"<!doctype html><html><head>")
        images = {}
        for path, media in self.wanted.items():
            body = await fetch(path, media)
            if media == "text/css":
                output.extend(f'<style nonce="{self.nonce}">'.encode())
                output.extend(_stylesheet(body) + b"</style>")
            else:
                images[path] = _image(body, media)
        output.extend(b"</head><body>")
        for part in self.parts:
            if isinstance(part, tuple):
                path, attrs = part
                part = b'<img src="' + images[path] + b'"' + attrs + b">"
            if len(output) + len(part) > limit:
                raise WebError("portal_preview_limit")
            output.extend(part)
        output.extend(b"</body></html>")
        if len(output) > limit:
            raise WebError("portal_preview_limit")
        return bytes(output)
