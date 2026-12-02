"""Access token from Claude Code's OAuth login (~/.claude/.credentials.json).

Claude Code keeps an access token and a single-use refresh token in that file. When
the access token has expired we trade the refresh token for a new pair and write it
back, so Claude Code and this widget keep sharing one login.
"""

import json
import os
import time
from pathlib import Path

from curl_cffi import requests

CREDENTIALS_PATH = Path.home() / ".claude" / ".credentials.json"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"  # Claude Code's public OAuth client id
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
EXPIRY_MARGIN_MS = 60_000  # refresh a minute early


class CredentialsUnavailable(Exception):
    """No usable Claude Code login on this machine."""


class OAuthError(Exception):
    """The token refresh was refused or failed."""


class RateLimited(OAuthError):
    """HTTP 429 on refresh: temporary, the login itself is still valid."""


def load_credentials():
    """The `claudeAiOauth` block of the credentials file."""
    try:
        oauth = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8")).get("claudeAiOauth")
    except (OSError, ValueError) as e:
        raise CredentialsUnavailable(str(e)) from e
    if not isinstance(oauth, dict) or not oauth.get("accessToken") or not oauth.get("refreshToken"):
        raise CredentialsUnavailable("no Claude Code login found")
    return oauth


def _save(tokens):
    """Merge `tokens` into the file, keeping its other keys. Atomic replace."""
    data = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    data["claudeAiOauth"].update(tokens)
    tmp = CREDENTIALS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, CREDENTIALS_PATH)


def _refresh(refresh_token):
    resp = requests.post(
        TOKEN_URL,
        json={"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": CLIENT_ID},
        # No impersonate="chrome" here: the token endpoint answers 429 to a browser fingerprint.
        headers={"User-Agent": "claude-cli (external, cli)"},
        timeout=15,
    )
    if resp.status_code == 429:
        raise RateLimited("token refresh rate limited")
    if resp.status_code >= 400:
        raise OAuthError(f"token refresh failed (HTTP {resp.status_code})")
    body = resp.json()
    tokens = {
        "accessToken": body["access_token"],
        "refreshToken": body.get("refresh_token", refresh_token),
        "expiresAt": int(time.time() * 1000) + int(body.get("expires_in", 3600)) * 1000,
    }
    _save(tokens)
    return tokens["accessToken"]


def _is_valid(oauth):
    return time.time() * 1000 < oauth.get("expiresAt", 0) - EXPIRY_MARGIN_MS


def get_access_token():
    """A valid access token, refreshed if needed. The file is re-read on every call."""
    oauth = load_credentials()
    if _is_valid(oauth):
        return oauth["accessToken"]
    try:
        return _refresh(oauth["refreshToken"])
    except RateLimited:
        # Claude Code may have refreshed in the meantime.
        oauth = load_credentials()
        if _is_valid(oauth):
            return oauth["accessToken"]
        raise
