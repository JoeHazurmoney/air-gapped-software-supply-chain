"""Sizes, colors, fonts and layout boxes for the deck."""
from typing import NamedTuple

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5

# Hex values, no leading '#'.
COLORS: dict[str, str] = {
    "navy": "0B1F3A",    # headline ink
    "ink": "1F2937",     # body ink
    "muted": "6B7280",   # captions, labels
    "rule": "E5E7EB",    # thin lines
    "bg": "FFFFFF",      # slide background
    "panel": "F3F6FA",   # light panel
    "dmz": "C77700",     # DMZ amber (fills and outlines only)
    "vet": "1F5FBF",     # vetting blue
    "target": "1B7F4C",  # target green
    "danger": "C62828",  # firewall and refusals red
    "ok": "1B7F4C",
}

# Text-safe companions for the amber zone color (amber text on white fails).
DMZ_TINT = "FDF0DC"   # light amber fill: use navy or ink text on it
DMZ_DARK = "9A5B00"   # dark amber fill: use white text on it
# Light tints of the other zone colors, for diagram fills: use navy or ink text on them.
VET_TINT = "E8F0FB"
TARGET_TINT = "E3F3EA"
DANGER_TINT = "FCE9E9"

# Terminal card colors.
TERMINAL_BG = "111827"
TERMINAL_FG = "E5E7EB"
TERMINAL_OK = "4ADE80"
TERMINAL_TITLE = "9CA3AF"

FONT = "Segoe UI"
FONT_SEMIBOLD = "Segoe UI Semibold"
MONO = "Consolas"


class Box(NamedTuple):
    """A rectangle in inches."""

    left: float
    top: float
    width: float
    height: float


MARGIN_IN = 0.6
CONTENT_W_IN = round(SLIDE_W_IN - 2 * MARGIN_IN, 3)

# Top to bottom: journey strip, act label, headline, rule, content, number.
JOURNEY_BOX = Box(MARGIN_IN, 0.12, CONTENT_W_IN, 0.32)
ACT_BOX = Box(MARGIN_IN, 0.5, 6.0, 0.28)
HEADLINE_BOX = Box(MARGIN_IN, 0.78, CONTENT_W_IN, 1.1)
RULE_Y_IN = 1.92
NUMBER_BOX = Box(SLIDE_W_IN - MARGIN_IN - 1.0, 6.98, 1.0, 0.32)

_CONTENT_TOP = 2.1
_CONTENT_H = 4.75
_BULLETS_W = round(CONTENT_W_IN * 0.4, 3)
FULL_BOX = Box(MARGIN_IN, _CONTENT_TOP, CONTENT_W_IN, _CONTENT_H)
# Bullets take the left 40%, with a small gap before the visual.
BULLETS_BOX = Box(MARGIN_IN, _CONTENT_TOP, round(_BULLETS_W - 0.2, 3), _CONTENT_H)
VISUAL_BOX = Box(
    round(MARGIN_IN + _BULLETS_W, 3),
    _CONTENT_TOP,
    round(CONTENT_W_IN - _BULLETS_W, 3),
    _CONTENT_H,
)

# Every text color on its fill that the primitives use: (name, text, fill).
TEXT_PAIRS: list[tuple[str, str, str]] = [
    ("act label", COLORS["muted"], COLORS["bg"]),
    ("headline", COLORS["navy"], COLORS["bg"]),
    ("slide number", COLORS["muted"], COLORS["bg"]),
    ("bullets", COLORS["ink"], COLORS["bg"]),
    ("caption", COLORS["muted"], COLORS["bg"]),
    ("terminal text", TERMINAL_FG, TERMINAL_BG),
    ("terminal ok line", TERMINAL_OK, TERMINAL_BG),
    ("terminal title", TERMINAL_TITLE, TERMINAL_BG),
    ("table header", "FFFFFF", COLORS["navy"]),
    ("table body", COLORS["ink"], COLORS["bg"]),
    ("table body banded", COLORS["ink"], COLORS["panel"]),
    ("table highlight", COLORS["vet"], COLORS["bg"]),
    ("table highlight banded", COLORS["vet"], COLORS["panel"]),
    ("callout", COLORS["ink"], COLORS["bg"]),
    ("journey current", "FFFFFF", COLORS["navy"]),
    ("journey other", COLORS["muted"], COLORS["bg"]),
    # Zone fills that diagrams put text on (ruling R4).
    ("white on vet", "FFFFFF", COLORS["vet"]),
    ("white on target", "FFFFFF", COLORS["target"]),
    ("white on danger", "FFFFFF", COLORS["danger"]),
    ("white on dark amber", "FFFFFF", DMZ_DARK),
    ("navy on amber tint", COLORS["navy"], DMZ_TINT),
    ("ink on amber tint", COLORS["ink"], DMZ_TINT),
    # Soft tints and the light panel that diagrams put text on.
    ("navy on vet tint", COLORS["navy"], VET_TINT),
    ("ink on vet tint", COLORS["ink"], VET_TINT),
    ("navy on target tint", COLORS["navy"], TARGET_TINT),
    ("ink on target tint", COLORS["ink"], TARGET_TINT),
    ("navy on danger tint", COLORS["navy"], DANGER_TINT),
    ("navy on panel", COLORS["navy"], COLORS["panel"]),
    ("ink on white", COLORS["ink"], COLORS["bg"]),
    ("navy on white", COLORS["navy"], COLORS["bg"]),
    ("white on navy", "FFFFFF", COLORS["navy"]),
]


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """WCAG contrast ratio between two hex colors (1.0 to 21.0)."""
    a, b = _luminance(fg_hex), _luminance(bg_hex)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)
