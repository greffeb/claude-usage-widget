"""Usage windows from Anthropic's OAuth usage endpoint (unofficial: it may change)."""

from datetime import datetime

from curl_cffi import requests

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"


class AuthError(Exception):
    """The access token was rejected."""


def _window(data, key):
    """(percent used, reset time or None) of a usage window, or (None, None)."""
    win = data.get(key)
    if not isinstance(win, dict) or "utilization" not in win:
        return None, None
    resets_at = win.get("resets_at")
    reset = datetime.fromisoformat(resets_at.replace("Z", "+00:00")) if resets_at else None
    return float(win["utilization"]), reset


def parse_usage(data):
    """(pct_5h, reset_5h, pct_7d, reset_7d); the 7-day values are None when absent."""
    pct_5h, reset_5h = _window(data, "five_hour")
    if pct_5h is None:
        raise ValueError(f"unexpected usage payload: {list(data)}")
    return (pct_5h, reset_5h, *_window(data, "seven_day"))


def get_usage(access_token):
    resp = requests.get(
        USAGE_URL,
        headers={"Authorization": f"Bearer {access_token}", "anthropic-beta": "oauth-2025-04-20"},
        impersonate="chrome",
        timeout=15,
    )
    if resp.status_code in (401, 403):
        raise AuthError("access token rejected")
    resp.raise_for_status()
    return parse_usage(resp.json())
