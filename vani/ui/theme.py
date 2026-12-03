"""Module 1.8: Olive Garden dark theme (tokens, fonts, generated QSS).

The tokens below are pure data (no Qt import at module level, so tests and the
build script can read them). load_fonts() and apply_dark() need a QApplication.
No widget may hard-code a colour: use PALETTE, or an objectName / property that
the generated style sheet (build_qss) already styles.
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

# Font files the app loads (relative to assets/fonts/). Only these are kept in Git;
# see .gitignore and assets/fonts/README.md. load_fonts() registers them with Qt.
FONT_FILES: tuple[str, ...] = (
    "Fraunces/static/Fraunces_72pt-Regular.ttf",
    "Fraunces/static/Fraunces_72pt-SemiBold.ttf",
    "Plus_Jakarta_Sans/static/PlusJakartaSans-Regular.ttf",
    "Plus_Jakarta_Sans/static/PlusJakartaSans-Medium.ttf",
    "Plus_Jakarta_Sans/static/PlusJakartaSans-SemiBold.ttf",
    "Noto_Serif_Tamil/static/NotoSerifTamil-Regular.ttf",
    "Noto_Serif_Tamil/static/NotoSerifTamil-Medium.ttf",
    "Noto_Serif_Tamil/static/NotoSerifTamil-SemiBold.ttf",
    "Noto_Serif_Devanagari/static/NotoSerifDevanagari-Regular.ttf",
    "Noto_Serif_Devanagari/static/NotoSerifDevanagari-Medium.ttf",
    "Noto_Serif_Devanagari/static/NotoSerifDevanagari-SemiBold.ttf",
    "JetBrains_Mono/static/JetBrainsMono-Regular.ttf",
    "JetBrains_Mono/static/JetBrainsMono-Medium.ttf",
    "Inter/static/Inter_18pt-Regular.ttf",
    "Inter/static/Inter_18pt-Medium.ttf",
    "Inter/static/Inter_18pt-SemiBold.ttf",
)

# Family names as the font files register them (checked with QFontDatabase).
# Each list ends in a Windows font, used when a file is missing.
FONT_UI = ("Plus Jakarta Sans", "Inter 18pt", "Segoe UI")
FONT_HEADING = ("Fraunces 72pt", "Georgia")
FONT_MONO = ("JetBrains Mono", "Consolas")
FONT_TAMIL = ("Noto Serif Tamil", "Nirmala UI")
FONT_DEVANAGARI = ("Noto Serif Devanagari", "Nirmala UI")

UI_PX = 13          # controls and body text (never below 12)
SMALL_PX = 12
HEADING_PX = 24     # page titles (20-28)
SUBHEADING_PX = 17
MONO_PX = 12        # timers, VRAM, logs
SCRIPT_PX = 16      # Tamil and Sanskrit text (15-16)
LINE_HEIGHT_PCT = 165


def _families(names: tuple[str, ...]) -> str:
    return ", ".join(f'"{n}"' for n in names)


SCRIPT_FONT_DIRS = ("Noto_Serif_Tamil/", "Noto_Serif_Devanagari/")
FALLBACK_FONT_DIRS = ("Inter/",)


def load_fonts(scripts: bool = False) -> list[str]:
    """Register the bundled fonts with Qt. Returns the files that could not be loaded
    (missing fonts fall back to Windows fonts; the self-test warns about them).

    Each loaded font costs RAM, so start-up loads only what the window shows:
    the Tamil and Devanagari fonts load with scripts=True (the mantra and
    audiobook screens), and Inter only when Plus Jakarta Sans is missing."""
    from PySide6.QtGui import QFontDatabase  # noqa: PLC0415

    from vani.core import paths  # noqa: PLC0415

    def add(rel: str) -> bool:
        f = paths.fonts_dir() / rel
        return f.is_file() and QFontDatabase.addApplicationFont(str(f)) >= 0

    missing = []
    for rel in FONT_FILES:
        if rel.startswith(SCRIPT_FONT_DIRS) and not scripts:
            continue
        if rel.startswith(FALLBACK_FONT_DIRS):
            continue
        if not add(rel):
            missing.append(rel)
    if any(m.startswith("Plus_Jakarta_Sans/") for m in missing):
        missing += [rel for rel in FONT_FILES if rel.startswith(FALLBACK_FONT_DIRS) and not add(rel)]
    return missing


_script_fonts_loaded = False


def load_script_fonts() -> list[str]:
    """Register only the Tamil and Devanagari fonts, once (the Mantras page and the
    japa cover). Returns the files that could not be loaded."""
    global _script_fonts_loaded  # noqa: PLW0603
    if _script_fonts_loaded:
        return []
    from PySide6.QtGui import QFontDatabase  # noqa: PLC0415

    from vani.core import paths  # noqa: PLC0415

    missing = [rel for rel in FONT_FILES if rel.startswith(SCRIPT_FONT_DIRS)
               and not ((paths.fonts_dir() / rel).is_file()
                        and QFontDatabase.addApplicationFont(str(paths.fonts_dir() / rel)) >= 0)]
    _script_fonts_loaded = True
    return missing


def script_font(lang: str, px: int = SCRIPT_PX):
    """Noto Serif Tamil for Tamil, Noto Serif Devanagari for Sanskrit and Hindi."""
    return _font(FONT_TAMIL if lang == "ta" else FONT_DEVANAGARI, px, "regular")


def ui_font(px: int = UI_PX, weight: str = "regular"):
    return _font(FONT_UI, px, weight)


def heading_font(px: int = HEADING_PX):
    return _font(FONT_HEADING, px, "semibold")


def mono_font(px: int = MONO_PX):
    return _font(FONT_MONO, px, "regular")


def _font(families: tuple[str, ...], px: int, weight: str):
    from PySide6.QtGui import QFont  # noqa: PLC0415

    f = QFont()
    f.setFamilies(list(families))
    f.setPixelSize(px)
    f.setWeight({"regular": QFont.Weight.Normal, "medium": QFont.Weight.Medium,
                 "semibold": QFont.Weight.DemiBold}[weight])
    return f


def set_line_height(text_edit, percent: int = LINE_HEIGHT_PCT) -> None:
    """165% line height for reading areas (QTextEdit / QPlainTextEdit)."""
    from PySide6.QtGui import QTextBlockFormat, QTextCursor  # noqa: PLC0415

    fmt = QTextBlockFormat()
    fmt.setLineHeight(float(percent), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    cursor = text_edit.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.mergeBlockFormat(fmt)


def add_shadow(widget) -> None:
    """Soft shadow, for dialogs and floating cards only (blur 12, y 2, black 25%)."""
    from PySide6.QtGui import QColor  # noqa: PLC0415
    from PySide6.QtWidgets import QGraphicsDropShadowEffect  # noqa: PLC0415

    fx = QGraphicsDropShadowEffect(widget)
    fx.setBlurRadius(12)
    fx.setOffset(0, 2)
    fx.setColor(QColor(0, 0, 0, 64))
    widget.setGraphicsEffect(fx)


def build_qss(p: Palette = PALETTE) -> str:
    """The whole app style sheet, generated from the tokens.

    Widgets opt in to variants with objectName or a 'role' property:
      QPushButton[role="primary"]    Olive filled button (dark text)
      QPushButton[role="secondary"]  Sage outlined button
      QPushButton[role="danger"]     terracotta outlined button
      QLabel[role="heading"] / [role="subheading"] / [role="muted"] / [role="mono"]
      QLabel[role="warning"] / [role="error"]
      QFrame[role="card"]            raised surface with a Bark border
    """
    r, b = RADIUS_PX, BORDER_PX
    mono, head = _families(FONT_MONO), _families(FONT_HEADING)
    return f"""
QMainWindow, QDialog, QWidget#page {{ background: {p.bg_window}; }}
QToolTip {{ background: {p.bg_surface}; color: {p.text_primary}; border: {b}px solid {p.border};
            border-radius: {r}px; padding: 4px 6px; }}

QListWidget#nav {{ background: {p.bg_editor}; border: none; border-right: {b}px solid {p.border};
                  padding: 12px 8px; outline: 0; }}
QListWidget#nav::item {{ padding: 10px 12px; border-radius: {r}px; color: {p.text_secondary};
                        margin-bottom: 2px; }}
QListWidget#nav::item:hover {{ background: {p.bg_surface}; color: {p.text_primary}; }}
QListWidget#nav::item:selected {{ background: {p.bg_surface}; color: {p.accent_primary};
                                 border-left: 3px solid {p.accent_primary}; }}
QLabel#brand {{ font-family: {head}; font-size: {SUBHEADING_PX + 3}px; color: {p.text_primary};
               padding: 16px 16px 4px 16px; background: {p.bg_editor}; }}
QLabel#brandSub {{ font-size: {SMALL_PX}px; color: {p.text_secondary}; padding: 0 16px 8px 16px;
                  background: {p.bg_editor}; }}

QLabel {{ background: transparent; }}
QLabel[role="heading"] {{ font-family: {head}; font-size: {HEADING_PX}px; font-weight: 600; }}
QLabel[role="subheading"] {{ font-family: {head}; font-size: {SUBHEADING_PX}px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {p.text_secondary}; font-size: {SMALL_PX}px; }}
QLabel[role="mono"] {{ font-family: {mono}; font-size: {MONO_PX}px; color: {p.text_secondary}; }}
QLabel[role="warning"] {{ color: {p.warning}; }}
QLabel[role="error"] {{ color: {p.danger}; }}

QFrame[role="card"] {{ background: {p.bg_surface}; border: {b}px solid {p.border}; border-radius: {r}px; }}
QFrame[role="card"] QLabel {{ background: transparent; }}

QPushButton {{ background: {p.bg_surface}; color: {p.text_primary}; border: {b}px solid {p.border};
              border-radius: {r}px; padding: 6px 14px; min-height: 18px; }}
QPushButton:hover {{ border-color: {p.accent_secondary}; }}
QPushButton:pressed {{ background: {p.bg_editor}; }}
QPushButton:disabled {{ color: {p.border}; border-color: {p.border}; background: {p.bg_window}; }}
QPushButton[role="primary"] {{ background: {p.accent_primary}; color: {p.bg_editor};
                              border: {b}px solid {p.accent_primary}; font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: {p.text_primary}; border-color: {p.text_primary}; }}
QPushButton[role="primary"]:disabled {{ background: {p.bg_surface}; color: {p.border}; border-color: {p.border}; }}
QPushButton[role="secondary"] {{ background: transparent; color: {p.accent_primary};
                                border: {b}px solid {p.accent_secondary}; }}
QPushButton[role="secondary"]:hover {{ border-color: {p.accent_primary}; }}
QPushButton[role="secondary"]:disabled, QPushButton[role="preset"]:disabled {{ color: {p.border};
    border-color: {p.border}; }}
QPushButton[role="danger"] {{ background: transparent; color: {p.danger}; border: {b}px solid {p.danger}; }}
QPushButton[role="danger"]:disabled {{ color: {p.border}; border-color: {p.border}; }}
QPushButton[role="preset"] {{ background: transparent; color: {p.text_secondary};
                             border: {b}px solid {p.border}; border-radius: 12px; padding: 4px 12px; }}
QPushButton[role="preset"]:hover {{ color: {p.text_primary}; border-color: {p.accent_secondary}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {p.bg_editor}; color: {p.text_primary}; border: {b}px solid {p.border};
    border-radius: {r}px; padding: 5px 8px; selection-background-color: {p.accent_secondary};
    selection-color: {p.bg_editor}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus {{ border-color: {p.accent_primary}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled,
QPlainTextEdit:disabled {{ color: {p.border}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {p.bg_surface}; color: {p.text_primary};
    border: {b}px solid {p.border}; selection-background-color: {p.accent_secondary};
    selection-color: {p.bg_editor}; outline: 0; }}

QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: {b}px solid {p.accent_secondary};
                       border-radius: 3px; background: {p.bg_editor}; }}
QCheckBox::indicator:checked {{ background: {p.accent_primary}; border-color: {p.accent_primary}; }}
QCheckBox:disabled {{ color: {p.border}; }}

QProgressBar {{ background: {p.accent_secondary}; border: none; border-radius: {PROGRESS_RADIUS_PX}px;
               max-height: 6px; min-height: 6px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {p.accent_primary}; border-radius: {PROGRESS_RADIUS_PX}px; }}

QListWidget, QTreeWidget, QTableWidget {{ background: {p.bg_editor}; border: {b}px solid {p.border};
    border-radius: {r}px; outline: 0; alternate-background-color: {p.bg_window}; }}
QListWidget::item, QTreeWidget::item {{ padding: 4px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {p.bg_surface};
    color: {p.accent_primary}; }}
QHeaderView::section {{ background: {p.bg_window}; color: {p.text_secondary}; border: none;
    border-bottom: {b}px solid {p.border}; padding: 4px 8px; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 24px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {p.border}; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QDockWidget {{ color: {p.text_secondary}; }}
QDockWidget::title {{ background: {p.bg_window}; padding: 6px 10px; border-top: {b}px solid {p.border}; }}
QPlainTextEdit#log {{ font-family: {mono}; font-size: {MONO_PX}px; background: {p.bg_editor};
                     color: {p.text_secondary}; border: none; }}

QStatusBar {{ background: {p.bg_editor}; color: {p.text_secondary}; border-top: {b}px solid {p.border}; }}
QStatusBar QLabel {{ font-family: {mono}; font-size: {MONO_PX}px; color: {p.text_secondary};
                    padding: 0 10px; }}
QStatusBar::item {{ border: none; }}

QGroupBox {{ border: {b}px solid {p.border}; border-radius: {r}px; margin-top: 18px; padding: 12px 10px 10px 10px;
            background: {p.bg_surface}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; top: 0; padding: 0 4px;
                   color: {p.text_secondary}; font-weight: 600; }}
QMessageBox {{ background: {p.bg_window}; }}
"""


def apply_dark(app) -> list[str]:
    """Fusion style + a dark QPalette + the generated style sheet. Returns missing fonts."""
    from PySide6.QtGui import QColor, QPalette  # noqa: PLC0415

    missing = load_fonts()
    app.setStyle("Fusion")
    p = PALETTE
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: p.bg_window, QPalette.ColorRole.WindowText: p.text_primary,
        QPalette.ColorRole.Base: p.bg_editor, QPalette.ColorRole.AlternateBase: p.bg_surface,
        QPalette.ColorRole.Text: p.text_primary, QPalette.ColorRole.Button: p.bg_surface,
        QPalette.ColorRole.ButtonText: p.text_primary, QPalette.ColorRole.Highlight: p.accent_secondary,
        QPalette.ColorRole.HighlightedText: p.bg_editor, QPalette.ColorRole.ToolTipBase: p.bg_surface,
        QPalette.ColorRole.ToolTipText: p.text_primary, QPalette.ColorRole.PlaceholderText: p.text_secondary,
        QPalette.ColorRole.Link: p.accent_primary, QPalette.ColorRole.Mid: p.border,
        QPalette.ColorRole.Dark: p.bg_editor, QPalette.ColorRole.Light: p.bg_surface,
    }
    for role, colour in roles.items():
        pal.setColor(role, QColor(colour))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(p.border))
    app.setPalette(pal)
    app.setFont(ui_font())
    app.setStyleSheet(build_qss())
    return missing
