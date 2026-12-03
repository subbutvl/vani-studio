"""Module 1.8: Olive Garden dark theme (tokens, fonts, generated QSS).

PR 0 holds the colour tokens only (pure data, no Qt import). load_fonts() and
apply_dark() arrive in PR 3. No widget may hard-code a colour; use PALETTE.
Values and contrast notes: SPEC.md section 1.8 and the PRD design system.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    bg_editor: str = "#1F2218"         # reading and editor areas
    bg_window: str = "#2C3022"         # Olivewood: window, sidebar, headers
    bg_surface: str = "#363A2B"        # derived: cards, panels, inputs
    border: str = "#675B47"            # Bark: 1 px borders, dividers
    accent_secondary: str = "#848D70"  # Sage: progress track, outlined buttons (never a text background)
    accent_primary: str = "#B3C09A"    # Olive: primary buttons, progress fill, active tab
    text_secondary: str = "#D5C3A8"    # Sand: labels, timestamps
    text_primary: str = "#EEE9DC"      # Parchment: body text
    warning: str = "#E09F3E"           # amber
    danger: str = "#D9822B"            # terracotta


PALETTE = Palette()

RADIUS_PX = 4
PROGRESS_RADIUS_PX = 2
BORDER_PX = 1
