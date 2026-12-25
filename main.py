"""Claude Usage Widget: a tray icon and a hover tooltip showing your Claude plan usage."""

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from datetime import datetime, timezone

import pystray
from pystray._util import win32

import icon_renderer
import oauth_client
import tooltip
from oauth_client import CredentialsUnavailable, OAuthError, RateLimited
from usage_client import AuthError, get_usage

REFRESH_INTERVAL = 300  # seconds between two polls
RATE_LIMIT_BACKOFF = 900  # seconds to wait after an HTTP 429 on token refresh
FIVE_HOURS, SEVEN_DAYS = 5 * 3600, 7 * 86400
APP_NAME = "ClaudeUsageWidget"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WM_MOUSEMOVE = 0x0200

# (usage, error). usage = (pct_5h, reset_5h, pct_7d, reset_7d) or None. The tuple is
# replaced as a whole, so the poll, tray and tooltip threads need no lock.
_state = (None, None)
_tray = None


# --- Start with Windows ---

def is_startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
        return True
    except OSError:
        return False


def set_startup_enabled(enable):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enable:
            pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            if not os.path.exists(pythonw):
                pythonw = sys.executable
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{pythonw}" "{os.path.abspath(__file__)}"')
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass


# --- What to show ---

def format_reset(reset_at):
    seconds = max(0, int((reset_at - datetime.now(timezone.utc)).total_seconds()))
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    if hours >= 24:
        return f"{hours // 24}d{hours % 24}h"
    return f"{hours}h{minutes:02d}" if hours else f"{minutes}min"


def elapsed_pct(reset_at, duration):
    """% of the window already elapsed, or None when the reset time is unknown."""
    if not reset_at:
        return None
    left = (reset_at - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, min(100.0, 100 - left / duration * 100))


def _tooltip_content():
    """(rows, message) for the tooltip."""
    usage, error = _state
    if error:
        return None, f"Error: {error}"
    if usage is None:
        return None, "Loading..."
    pct_5h, reset_5h, pct_7d, reset_7d = usage
    windows = [("5h", pct_5h, reset_5h, FIVE_HOURS)]
    if pct_7d is not None:
        windows.append(("7d", pct_7d, reset_7d, SEVEN_DAYS))
    rows = [
        {"label": label, "pct": pct, "elapsed": elapsed_pct(reset, duration),
         "reset": format_reset(reset) if reset else None}
        for label, pct, reset, duration in windows
    ]
    return rows, None


# --- Polling ---

def _poll():
    """Fetch usage and redraw the icon. Returns the seconds to wait before the next poll."""
    global _state
    delay = REFRESH_INTERVAL
    try:
        _state = (get_usage(oauth_client.get_access_token()), None)
    except CredentialsUnavailable:
        _state = (None, "Not logged in to Claude Code - right-click > Log in")
    except RateLimited:
        # Temporary: keep showing the last values and retry later.
        delay = RATE_LIMIT_BACKOFF
        if _state[0] is None:
            _state = (None, f"Token refresh rate limited - retrying in {RATE_LIMIT_BACKOFF // 60} min")
    except (AuthError, OAuthError):
        _state = (None, "Claude Code session expired - right-click > Log in")
    except Exception as e:
        _state = (None, str(e)[:80])

    usage, error = _state
    pct, reset_at = (usage[0], usage[1]) if usage else (None, None)
    _tray.icon = icon_renderer.render(pct, error is not None, elapsed_pct(reset_at, FIVE_HOURS))
    return delay


def _poll_forever():
    while True:
        try:
            delay = _poll()
        except Exception:  # e.g. icon redraw failing during sleep/lock: never let the poll thread die
            delay = REFRESH_INTERVAL
        time.sleep(delay)


# --- Log in ---

def _log_in():
    """Run Claude Code's own login (it opens the browser), then refresh the icon. Blocks until done."""
    claude = shutil.which("claude")
    if not claude:
        _tray.notify("Claude Code not found on PATH")
        return
    # Its own console: the widget has none, and the login may ask to paste a code.
    subprocess.run([claude, "auth", "login"], creationflags=subprocess.CREATE_NEW_CONSOLE)
    _poll()


# --- Tray ---

def _load_hicon(image):
    """HICON of exactly the image's size.

    pystray's own loader asks Windows for a 32 px icon, which Windows then downscales to
    16 px (blurry). An .ico holding only the wanted size is loaded as is.
    """
    size = image.width
    fd, path = tempfile.mkstemp(suffix=".ico")
    os.close(fd)
    try:
        image.save(path, format="ICO", sizes=[(size, size)])
        return win32.LoadImage(None, path, win32.IMAGE_ICON, size, size, win32.LR_LOADFROMFILE)
    finally:
        os.remove(path)


def main():
    global _tray
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels: a 16 px icon stays 16 px

    _tray = pystray.Icon(
        APP_NAME,
        icon_renderer.render(),
        title="",  # the native tooltip is replaced by tooltip.py
        menu=pystray.Menu(
            pystray.MenuItem(
                "Start with Windows",
                lambda icon, item: set_startup_enabled(not is_startup_enabled()),
                checked=lambda item: is_startup_enabled(),
            ),
            pystray.MenuItem("Refresh", lambda icon, item: _poll()),
            # In a thread: the login lasts minutes and would freeze the icon.
            pystray.MenuItem("Log in", lambda icon, item: threading.Thread(target=_log_in, daemon=True).start()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda icon, item: icon.stop()),
        ),
    )

    # Two hooks into pystray internals (hence the version pin in requirements.txt):
    # load the icon at its exact size, and catch mouse moves to drive the tooltip.
    def load_exact_icon():
        if not _tray._icon_handle:
            _tray._icon_handle = _load_hicon(_tray.icon)

    _tray._assert_icon_handle = load_exact_icon

    handle_notify = _tray._message_handlers[win32.WM_NOTIFY]

    def on_notify(wparam, lparam):
        if lparam == WM_MOUSEMOVE:
            tooltip.hover()
        return handle_notify(wparam, lparam)

    _tray._message_handlers[win32.WM_NOTIFY] = on_notify

    tooltip.Tooltip(_tooltip_content)
    threading.Thread(target=_poll_forever, daemon=True).start()
    _tray.run()


if __name__ == "__main__":
    main()
