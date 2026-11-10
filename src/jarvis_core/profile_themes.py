"""Declarative, local appearance data for one Jarvis profile."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

THEME_LIMIT = 16
MAX_REVISION = 2**52 - 1
MODES = ("system", "light", "dark")
FONTS = ("system", "rounded", "serif")
PALETTE_KEYS = (
    "background", "foreground", "surface", "surface_foreground",
    "secondary_foreground", "accent", "accent_foreground", "border",
)
ID_PATTERN = r"[a-z0-9][a-z0-9_-]{0,31}"
COLOR_PATTERN = r"#[a-fA-F0-9]{6}"
_ID = re.compile(ID_PATTERN)
_COLOR = re.compile(COLOR_PATTERN)
_TEXT_EXCLUDED = {"Cc", "Cf", "Cs", "Zl", "Zp"}
_CONTRAST_PAIRS = (
    ("foreground", "background"), ("surface_foreground", "surface"),
    ("secondary_foreground", "background"), ("secondary_foreground", "surface"),
    ("accent_foreground", "accent"), ("accent", "background"), ("accent", "surface"),
)


class ThemeError(ValueError):
    pass


def theme_id(value):
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise ThemeError("theme_id_invalid")
    return value


def theme_mode(value):
    if value not in MODES:
        raise ThemeError("theme_mode_invalid")
    return value


def theme_revision(value):
    if type(value) is not int or not 0 <= value <= MAX_REVISION:
        raise ThemeError("theme_revision_invalid")
    return value


def _text(value, limit):
    if (not isinstance(value, str) or not value or value.strip() != value
            or any(unicodedata.category(char) in _TEXT_EXCLUDED for char in value)
            or len(value.encode()) > limit):
        raise ThemeError("theme_text_invalid")
    return value


def _linear(channel):
    value = channel / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _luminance(color):
    return sum(weight * _linear(int(color[start:start + 2], 16))
               for start, weight in zip((1, 3, 5), (0.2126, 0.7152, 0.0722), strict=True))


def _palette(value):
    if not isinstance(value, Mapping) or set(value) != set(PALETTE_KEYS):
        raise ThemeError("theme_palette_invalid")
    if any(not isinstance(color, str) or _COLOR.fullmatch(color) is None
           for color in value.values()):
        raise ThemeError("theme_color_invalid")
    levels = {key: _luminance(color) for key, color in value.items()}
    for text, background in _CONTRAST_PAIRS:
        low, high = sorted((levels[text], levels[background]))
        if (high + 0.05) / (low + 0.05) < 4.5:
            raise ThemeError("theme_contrast_insufficient")
    return {key: value[key].upper() for key in PALETTE_KEYS}


def theme_definition(value):
    required = {"name", "description", "light", "dark"}
    if (not isinstance(value, Mapping) or not required <= set(value)
            or set(value) - required - {"font"}):
        raise ThemeError("theme_definition_invalid")
    definition = {
        "name": _text(value["name"], 80), "description": _text(value["description"], 256),
        "light": _palette(value["light"]), "dark": _palette(value["dark"]),
    }
    if "font" in value:
        if value["font"] not in FONTS:
            raise ThemeError("theme_font_invalid")
        definition["font"] = value["font"]
    return definition


def initial_themes():
    return {"revision": 0, "selection": {"id": None, "mode": "system"}, "themes": {}}


def validate_themes(value):
    if not isinstance(value, dict) or set(value) != {"revision", "selection", "themes"}:
        raise ThemeError("theme_registry_invalid")
    theme_revision(value["revision"])
    selection, themes = value["selection"], value["themes"]
    if (not isinstance(selection, dict) or set(selection) != {"id", "mode"}
            or not isinstance(themes, dict) or len(themes) > THEME_LIMIT):
        raise ThemeError("theme_registry_invalid")
    theme_mode(selection["mode"])
    if selection["id"] is not None and theme_id(selection["id"]) not in themes:
        raise ThemeError("theme_not_found")
    for identity, definition in themes.items():
        theme_id(identity)
        if theme_definition(definition) != definition:
            raise ThemeError("theme_registry_invalid")


def validate_theme_request(arguments):
    if not isinstance(arguments, Mapping):
        raise ThemeError("theme_arguments_invalid")
    action, keys = arguments.get("action"), set(arguments)
    if action == "list" and keys == {"action"}:
        return
    if action == "get" and keys in ({"action"}, {"action", "id"}):
        if "id" in arguments:
            theme_id(arguments["id"])
        return
    if action == "set" and keys == {"action", "id", "mode", "expected_revision"}:
        if arguments["id"] is not None:
            theme_id(arguments["id"])
        theme_mode(arguments["mode"])
    elif action == "import":
        required = {"action", "id", "definition", "expected_revision"}
        apply = arguments.get("apply", False)
        if not required <= keys or keys - required - {"apply", "mode"} or type(apply) is not bool:
            raise ThemeError("theme_arguments_invalid")
        theme_id(arguments["id"])
        theme_definition(arguments["definition"])
        if "mode" in arguments:
            if not apply:
                raise ThemeError("theme_mode_requires_apply")
            theme_mode(arguments["mode"])
    else:
        raise ThemeError("theme_arguments_invalid")
    theme_revision(arguments["expected_revision"])


def theme_entry(state, identity):
    if identity is None:
        return None
    if identity not in state["themes"]:
        raise ThemeError("theme_not_found")
    return {"id": identity, "definition": state["themes"][identity]}


def update_themes(state, arguments):
    if state["revision"] != arguments["expected_revision"]:
        raise ThemeError("theme_revision_changed")
    revision = theme_revision(state["revision"] + 1)
    selection, themes = state["selection"], state["themes"]
    identity = arguments["id"]
    if arguments["action"] == "import":
        if identity in themes:
            raise ThemeError("theme_id_exists")
        if len(themes) >= THEME_LIMIT:
            raise ThemeError("theme_capacity_exceeded")
        themes = {**themes, identity: theme_definition(arguments["definition"])}
        if arguments.get("apply", False):
            selection = {"id": identity, "mode": arguments.get("mode", selection["mode"])}
    else:
        if identity is not None:
            theme_entry(state, identity)
        selection = {"id": identity, "mode": arguments["mode"]}
    return {"revision": revision, "selection": selection, "themes": themes}
