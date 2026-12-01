"""Pixel-art tooltip shown when hovering the tray icon.

The native Windows tooltip is plain text, so we show a small borderless Tk window whose
content is drawn with Pillow, without any anti-aliasing (same look as the icon). A bar
of 25 cells is 25 x 4 %; the white cell is the time elapsed in the window; the colour
follows the pace (see icon_renderer).

Drawing happens at scale 1, then is enlarged by an integer (NEAREST) so pixels stay
sharp. The font, Press Start 2P, is only crisp at 8 and 16 px. The corners and the
shadow are cut with a key colour that Windows renders transparent.

A tray icon has no "mouse left" event, so the tooltip opens after SHOW_DELAY of
hovering and closes once the cursor is neither near the last hover position nor on
the tooltip itself.
"""

import ctypes
import os
import queue
import textwrap
import threading
import time
import tkinter as tk
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFont, ImageTk

import icon_renderer

GAP = 8  # px between the tooltip and the taskbar
LEAVE_DISTANCE = 20  # px from the last hover that still counts as "on the icon"
SHOW_DELAY = 0.5  # seconds of hovering before showing
HIDE_GRACE = 0.3  # seconds away from icon and tooltip before hiding

FONT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "PressStart2P-Regular.ttf")
KEY = (255, 0, 255)  # shown as transparent by Windows
CARD_W, SHADOW, BORDER_W = 346, 6, 3
PAD_X, PAD_TOP, PAD_BOTTOM = 18, 17, 22
CELL_W, CELL_H, CELL_GAP = 10, 14, 2

C_SHADOW, C_BORDER, C_BG = (8, 9, 13), (0x4A, 0x53, 0x70), (0x12, 0x15, 0x1F)
C_OFF, C_LOGO_OFF = (0x2B, 0x31, 0x44), (0x54, 0x5C, 0x70)
C_TITLE, C_LABEL, C_PCT, C_RESET = (0x9A, 0xA3, 0xB8), (0xAA, 0xB2, 0xC5), (0xC3, 0xC9, 0xD8), (0x8F, 0x98, 0xAD)
C_MARKER = (255, 255, 255)

LOGO = ("100", "110", "111")
HOURGLASS = ("11111", "01110", "00100", "01110", "11111")  # time before the reset

_hover = queue.Queue()


def hover():
    """Called from the tray thread on every mouse move over the icon."""
    _hover.put(time.monotonic())


def _stair(draw, box, notch, fill):
    """Rectangle with stepped corners (one step of `notch` px)."""
    x0, y0, x1, y1 = box
    draw.rectangle([x0 + notch, y0, x1 - notch, y1], fill=fill)
    draw.rectangle([x0, y0 + notch, x1, y1 - notch], fill=fill)


def _bitmap(draw, x, y, rows, unit, gap, on, off=None):
    for r, line in enumerate(rows):
        for c, bit in enumerate(line):
            fill = on if bit == "1" else off
            if fill:
                px, py = x + c * (unit + gap), y + r * (unit + gap)
                draw.rectangle([px, py, px + unit - 1, py + unit - 1], fill=fill)


def render(rows, message, scale):
    """The card as an RGB image. rows: [{label, pct, elapsed, reset}], or a text message."""
    f8, f16 = ImageFont.truetype(FONT_PATH, 8), ImageFont.truetype(FONT_PATH, 16)
    x0 = BORDER_W + PAD_X
    inner_w = CARD_W - 2 * x0
    row_h, row_gap = 16 + 10 + CELL_H, 20

    lines = [] if rows else textwrap.wrap(message or "", inner_w // 8) or [""]
    body = len(rows) * row_h + (len(rows) - 1) * row_gap if rows else len(lines) * 14
    top = BORDER_W + PAD_TOP
    height = top + 11 + 20 + body + PAD_BOTTOM + BORDER_W

    img = Image.new("RGB", (CARD_W + SHADOW, height + SHADOW), KEY)
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"  # no text anti-aliasing
    _stair(draw, (SHADOW, SHADOW, SHADOW + CARD_W - 1, SHADOW + height - 1), 6, C_SHADOW)
    _stair(draw, (0, 0, CARD_W - 1, height - 1), 6, C_BORDER)
    _stair(draw, (BORDER_W, BORDER_W, CARD_W - BORDER_W - 1, height - BORDER_W - 1), 3, C_BG)

    _bitmap(draw, x0, top, LOGO, 3, 1, icon_renderer.GREEN, C_LOGO_OFF)
    draw.text((x0 + 21, top + 1), "CLAUDE USAGE", font=f8, fill=C_TITLE, anchor="lt")

    y = top + 11 + 20
    for i, line in enumerate(lines):
        draw.text((x0, y + i * 14), line, font=f8, fill=C_LABEL, anchor="lt")
    for row in rows or ():
        draw.text((x0, y + 4), row["label"], font=f8, fill=C_LABEL, anchor="lt")
        draw.text((x0 + 50, y), f"{int(row['pct'])}%", font=f16, fill=C_PCT, anchor="lt")
        if row["reset"]:
            rx = x0 + inner_w - 8 * len(row["reset"])
            draw.text((rx, y + 4), row["reset"], font=f8, fill=C_RESET, anchor="lt")
            _bitmap(draw, rx - 16, y + 3, HOURGLASS, 2, 0, C_RESET)
        lit, marker, color = icon_renderer.pace_cells(row["pct"], row["elapsed"])
        for i in range(25):
            fill = C_MARKER if i == marker else color if i < lit else C_OFF
            cx = x0 + i * (CELL_W + CELL_GAP)
            draw.rectangle([cx, y + 26, cx + CELL_W - 1, y + 26 + CELL_H - 1], fill=fill)
        y += row_h + row_gap

    m = max(1, round(scale))
    return img.resize((img.width * m, img.height * m), Image.NEAREST) if m > 1 else img


def _work_area(x, y):
    """Work area (screen minus taskbar) of the monitor containing (x, y)."""

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.windll.user32
    user32.MonitorFromPoint.restype = wintypes.HANDLE
    monitor = user32.MonitorFromPoint(wintypes.POINT(x, y), 2)  # MONITOR_DEFAULTTONEAREST
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(wintypes.HANDLE(monitor), ctypes.byref(info))
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


def _place(cx, cy, w, h):
    """Top-left corner: right above (or beside) the taskbar, never under the cursor."""
    left, top, right, bottom = _work_area(cx, cy)
    clamp = lambda v, lo, hi: max(lo, min(v, hi))
    if cx >= right:  # taskbar on the right
        x = right - w - GAP
    elif cx < left:  # taskbar on the left
        x = left + GAP
    else:
        x = clamp(cx - w // 2, left + GAP, right - w - GAP)
    if cy >= bottom:  # taskbar at the bottom
        y = bottom - h - GAP
    elif cy < top:  # taskbar at the top
        y = top + GAP
    else:
        y = clamp(cy - h // 2, top + GAP, bottom - h - GAP)
    return x, y


def _square_corners(hwnd):
    """Windows 11: no rounded corners or system border, the card draws its own."""
    for attribute, value in ((33, 1), (34, 0xFFFFFFFE)):  # DONOTROUND, DWMWA_COLOR_NONE
        v = ctypes.c_uint(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), ctypes.sizeof(v))


class Tooltip:
    """Tooltip window living in its own Tk thread. `provider()` returns (rows, message)."""

    def __init__(self, provider):
        self._provider = provider
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        key = "#%02x%02x%02x" % KEY
        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", key)
        root.configure(bg=key)
        label = tk.Label(root, bd=0, bg=key)
        label.pack()
        root.update_idletasks()
        _square_corners(ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id())
        scale = root.winfo_fpixels("1i") / 96

        state = {"visible": False, "since": None, "away": None, "pos": (0, 0), "photo": None}

        def cursor():
            p = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
            return p.x, p.y

        def show():
            rows, message = self._provider()
            img = render(rows, message, scale)
            state["photo"] = ImageTk.PhotoImage(img)  # keep a reference
            label.configure(image=state["photo"])
            w, h = img.size
            x, y = _place(*cursor(), w, h)
            root.geometry(f"{w}x{h}+{x}+{y}")
            root.deiconify()
            state["visible"] = True

        def tick():
            now = time.monotonic()
            cx, cy = cursor()
            seen = False
            try:
                while True:
                    _hover.get_nowait()
                    seen = True
            except queue.Empty:
                pass
            if seen:
                state["pos"] = (cx, cy)
            px, py = state["pos"]
            near = abs(cx - px) <= LEAVE_DISTANCE and abs(cy - py) <= LEAVE_DISTANCE

            if state["visible"]:
                # Stay open while on the icon or on the tooltip; the grace period lets
                # the cursor cross the gap between them.
                x0, y0 = root.winfo_rootx(), root.winfo_rooty()
                inside = x0 <= cx < x0 + root.winfo_width() and y0 <= cy < y0 + root.winfo_height()
                if near or inside:
                    state["away"] = None
                else:
                    state["away"] = state["away"] or now
                    if now - state["away"] > HIDE_GRACE:
                        root.withdraw()
                        state["visible"] = False
            else:
                if seen and state["since"] is None:
                    state["since"] = now  # hovering started
                if state["since"] is not None:
                    if not near:  # left before the delay elapsed
                        state["since"] = None
                    elif now - state["since"] >= SHOW_DELAY:
                        state["since"] = None
                        show()
            root.after(60, tick)

        tick()
        root.mainloop()
