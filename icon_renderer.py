"""Tray icon: a 5x5 grid where one cell is 4 % of the 5-hour window.

Cells light up from the bottom-left, row by row. The white cell is the time elapsed in
the window: lit cells beyond it mean you are going too fast. The colour follows the
pace (time elapsed minus usage).

It is drawn pixel by pixel at the exact tray icon size (16 px at 100 % scaling), with
no anti-aliasing, so every cell is a sharp square. There is no background tile: unlit
cells are a grey that stands out on both dark and light taskbars.
"""

import ctypes
import winreg

from PIL import Image, ImageDraw

CELLS = 5
GREEN, AMBER, RED = (52, 224, 161), (255, 176, 32), (255, 77, 109)
# (unlit cell, time marker) for a dark / light taskbar
DARK_THEME = ((84, 92, 112), (255, 255, 255))
LIGHT_THEME = ((166, 172, 188), (20, 24, 36))
ERROR_CELLS = {(0, 2), (1, 2), (2, 2), (4, 2)}  # an exclamation mark


def icon_size():
    """Size of a notification-area icon (SM_CXSMICON): 16 px at 100 % scaling."""
    return ctypes.windll.user32.GetSystemMetrics(49) or 16


def _taskbar_is_light():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


def pace_color(pct, elapsed):
    """Green when on pace, amber when 1-10 points ahead of it, red beyond that."""
    if elapsed is None:
        return GREEN
    delta = round(elapsed - pct)
    return GREEN if delta >= 0 else AMBER if delta >= -10 else RED


def pace_cells(pct, elapsed):
    """(lit cells, index of the time-elapsed cell or None, colour) out of 25 cells.

    Index 0 is the bottom-left of the icon grid, or the start of a tooltip bar.
    """
    pct = max(0.0, min(100.0, pct))
    lit = round(pct / 4) or (1 if pct > 0 else 0)
    marker = None if elapsed is None else min(CELLS * CELLS - 1, int(elapsed // 4))
    return lit, marker, pace_color(pct, elapsed)


def render(pct=None, error=False, elapsed=None, size=None):
    """RGBA image of the icon. pct None = loading (all cells off), error = "!"."""
    n = size or icon_size()
    off, marker_color = LIGHT_THEME if _taskbar_is_light() else DARK_THEME
    lit, marker, color = (0, None, GREEN) if error or pct is None else pace_cells(pct, elapsed)

    # Integer geometry: n=16 gives 2 px cells, 1 px gaps and a 1 px margin.
    gap = max(1, n // 16)
    cell = (n - (CELLS - 1) * gap) // CELLS
    margin = (n - (CELLS * cell + (CELLS - 1) * gap)) // 2

    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for row in range(CELLS):
        for col in range(CELLS):
            order = (CELLS - 1 - row) * CELLS + col  # bottom-left first
            if error:
                fill = RED if (row, col) in ERROR_CELLS else off
            elif order == marker:
                fill = marker_color
            else:
                fill = color if order < lit else off
            x, y = margin + col * (cell + gap), margin + row * (cell + gap)
            draw.rectangle([x, y, x + cell - 1, y + cell - 1], fill=fill)
    return img
