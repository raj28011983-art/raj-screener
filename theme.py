"""RAJ Screener: eye-friendly colours for light and dark screens.

The app follows the phone's / computer's own light or dark setting (.streamlit/config.toml has both palettes).
Cards and tables are written with the light colours; paint() swaps them for soft dark ones on a dark screen.
"""
import re

import streamlit as st

# light colour -> dark colour, for backgrounds / borders and for text
_BG = {"#fff": "#1F2630", "#ffffff": "#1F2630", "#f2f2f2": "#262E3A", "#eeeeee": "#2A323E", "#ededed": "#2A323E",
       "#eef2f8": "#262E3A", "#f7f9fc": "#262E3A", "#fffbef": "#1F2630",
       "#ddebf7": "#22344C", "#fce4e4": "#43292D", "#ffc7ce": "#43292D", "#fdecee": "#2A2226",
       "#e2efda": "#223D30", "#c6efce": "#223D30", "#f0fff4": "#1D2A26", "#e8f7ec": "#1D2A26",
       "#ffeb9c": "#43391F", "#ffd966": "#54451D", "#00b050": "#2F7D57", "#d0d7de": "#35404F", "#e3e8f0": "#35404F",
       "#006100": "#2F7D57", "#9c0006": "#A0474C", "#2e7d32": "#2F7D57", "#c00000": "#A0474C", "#555": "#4A5666",
       "#1f4e9c": "#3F6FAE"}
_FG = {"#111": "#E3E7ED", "#333": "#CBD2DB", "#555": "#A3AEBB", "#666": "#A3AEBB", "#595959": "#A3AEBB",
       "#1f4e9c": "#A5C8F0", "#c00000": "#F0A9A6", "#9c0006": "#F0A9A6", "#2e7d32": "#9BD3AA", "#006100": "#9BD3AA",
       "#7f6000": "#E5C97F", "#5c4400": "#F0D48A"}
_PROP = re.compile(r"(background(?:-color)?|border(?:-[a-z]+)?|color)(\s*:\s*)([^;\"'}]*)")
_HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


def is_dark():
    try:
        return st.context.theme.type == "dark"
    except Exception:            # older Streamlit
        return False


def paint(text):
    """Inline CSS / HTML in the colours of the current screen."""
    if not text or not is_dark():
        return text

    def swap(m):
        table = _FG if m[1] == "color" else _BG
        return m[1] + m[2] + _HEX.sub(lambda h: table.get(h[0].lower(), h[0]), m[3])
    return _PROP.sub(swap, text)


def cell(fn):
    """Wrap a table-colouring function so its colours suit the current screen."""
    def painted(v):
        out = fn(v)
        return [paint(x) for x in out] if isinstance(out, list) else paint(out)
    return painted


LIGHT = {"card": "#F5F6F3", "line": "#DDE1E3", "ink": "#25364D", "muted": "#566273", "btn": "#3A6399",
         "btn-hover": "#25466F", "soft": "#EEF1F0", "good": "#2E6B4A", "bad": "#A4483F", "warn": "#7A5C14",
         "good-bg": "#E3EFE6", "bad-bg": "#F5E5E2", "none-bg": "#ECEEEE", "warn-bg": "#F6EED8", "accent": "#C79A2B"}
DARK = {"card": "#1F2630", "line": "#35404F", "ink": "#E0E5EC", "muted": "#A3AEBB", "btn": "#3F6FAE",
        "btn-hover": "#4C7EC0", "soft": "#262E3A", "good": "#9BD3AA", "bad": "#F0A9A6", "warn": "#E5C97F",
        "good-bg": "#223D30", "bad-bg": "#43292D", "none-bg": "#2A323E", "warn-bg": "#3B3420", "accent": "#D9B44A"}


def css_vars():
    return ":root {" + " ".join(f"--{k}: {v};" for k, v in (DARK if is_dark() else LIGHT).items()) + "}"
