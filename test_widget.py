"""Run with: pytest"""

import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import icon_renderer as icons
import main
import oauth_client
import tooltip
import usage_client


# --- usage parsing ---

def test_parse_usage_both_windows():
    data = {
        "five_hour": {"utilization": 25.0, "resets_at": "2026-12-01T22:20:00.440438+00:00"},
        "seven_day": {"utilization": 22, "resets_at": "2026-12-04T18:00:00Z"},
    }
    pct_5h, reset_5h, pct_7d, reset_7d = usage_client.parse_usage(data)
    assert (pct_5h, pct_7d) == (25.0, 22.0)
    assert reset_5h.tzinfo is not None and reset_7d.day == 4


def test_parse_usage_without_week_or_reset():
    assert usage_client.parse_usage({"five_hour": {"utilization": 3, "resets_at": None}}) == (3.0, None, None, None)


def test_parse_usage_rejects_unknown_payload():
    with pytest.raises(ValueError):
        usage_client.parse_usage({"something": "else"})


# --- OAuth token handling ---

@pytest.fixture
def credentials(tmp_path, monkeypatch):
    path = tmp_path / ".credentials.json"
    monkeypatch.setattr(oauth_client, "CREDENTIALS_PATH", path)

    def write(expires_in_ms, token="tok"):
        path.write_text(json.dumps({
            "claudeAiOauth": {"accessToken": token, "refreshToken": "ref",
                              "expiresAt": int(time.time() * 1000) + expires_in_ms},
            "mcpOAuth": {"keep": "me"},
        }))
    return write


def test_valid_token_is_used_without_refresh(credentials, monkeypatch):
    credentials(3_600_000)
    monkeypatch.setattr(oauth_client, "_refresh", lambda _: pytest.fail("must not refresh"))
    assert oauth_client.get_access_token() == "tok"


def test_expired_token_is_refreshed(credentials, monkeypatch):
    credentials(-1000)
    monkeypatch.setattr(oauth_client, "_refresh", lambda ref: "fresh")
    assert oauth_client.get_access_token() == "fresh"


def test_rate_limit_uses_token_refreshed_by_claude_code_meanwhile(credentials, monkeypatch):
    credentials(-1000)

    def limited(_):
        credentials(3_600_000, token="renewed-by-claude-code")
        raise oauth_client.RateLimited()

    monkeypatch.setattr(oauth_client, "_refresh", limited)
    assert oauth_client.get_access_token() == "renewed-by-claude-code"


def test_rate_limit_without_new_token_raises(credentials, monkeypatch):
    credentials(-1000)
    monkeypatch.setattr(oauth_client, "_refresh", lambda _: (_ for _ in ()).throw(oauth_client.RateLimited()))
    with pytest.raises(oauth_client.RateLimited):
        oauth_client.get_access_token()


def test_save_keeps_other_keys(credentials):
    credentials(0)
    oauth_client._save({"accessToken": "new"})
    data = json.loads(oauth_client.CREDENTIALS_PATH.read_text())
    assert data["claudeAiOauth"]["accessToken"] == "new" and data["mcpOAuth"] == {"keep": "me"}


def test_missing_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(oauth_client, "CREDENTIALS_PATH", tmp_path / "nope.json")
    with pytest.raises(oauth_client.CredentialsUnavailable):
        oauth_client.load_credentials()


# --- pace: cells and colours ---

def test_pace_cells():
    assert icons.pace_cells(25, 50) == (6, 12, icons.GREEN)  # 25 % = 6 cells, 50 % elapsed = cell 12
    assert icons.pace_cells(55, 50)[2] == icons.AMBER  # 5 points ahead of the clock
    assert icons.pace_cells(82, 50)[2] == icons.RED
    assert icons.pace_cells(100, 100) == (25, 24, icons.GREEN)  # marker never leaves the grid
    assert icons.pace_cells(0.5, None) == (1, None, icons.GREEN)  # any usage lights one cell


def test_icon_is_pixel_exact_at_16px():
    icon = icons.render(pct=25, elapsed=50, size=16)
    assert icon.size == (16, 16)
    colours = {icon.getpixel((x, y)) for x in range(16) for y in range(16)}
    assert len(colours) <= 4  # transparent, lit, unlit, marker: no blending
    assert icon.getpixel((1, 13)) == (*icons.GREEN, 255)  # bottom-left cell is lit
    assert icon.getpixel((0, 0)) == (0, 0, 0, 0)  # 1 px margin stays transparent


# --- time helpers ---

def test_elapsed_and_reset_formatting():
    now = datetime.now(timezone.utc)
    assert round(main.elapsed_pct(now + timedelta(hours=2.5), main.FIVE_HOURS)) == 50
    assert main.elapsed_pct(None, main.FIVE_HOURS) is None
    assert main.format_reset(now + timedelta(hours=2, minutes=30, seconds=5)) == "2h30"
    assert main.format_reset(now + timedelta(days=2, hours=19, minutes=30)) == "2d19h"
    assert main.format_reset(now + timedelta(minutes=26, seconds=30)) == "26min"


# --- "Log in" menu entry ---

def test_log_in_runs_claude_login_then_polls(tmp_path, monkeypatch):
    (tmp_path / "claude.cmd").write_text('@echo %*> "%~dp0args.txt"')
    monkeypatch.setenv("PATH", str(tmp_path))
    seen_by_poll = []
    monkeypatch.setattr(main, "_poll", lambda: seen_by_poll.append((tmp_path / "args.txt").read_text().strip()))
    main._log_in()
    assert seen_by_poll == ["auth login"]  # polled once, after the login command ended


def test_log_in_without_claude_code_tells_the_user(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    messages = []
    monkeypatch.setattr(main, "_tray", SimpleNamespace(notify=messages.append))
    monkeypatch.setattr(main, "_poll", lambda: pytest.fail("nothing to poll for"))
    main._log_in()
    assert len(messages) == 1 and "not found" in messages[0]


# --- tooltip drawing ---

def test_tooltip_renders_rows_and_messages():
    rows = [{"label": "5h", "pct": 25, "elapsed": 50, "reset": "2h30"},
            {"label": "7d", "pct": 22, "elapsed": None, "reset": None}]
    two = tooltip.render(rows, None, 1)
    one = tooltip.render(rows[:1], None, 1)
    assert two.height > one.height and two.width == tooltip.CARD_W + tooltip.SHADOW
    assert two.getpixel((0, 0)) == tooltip.KEY  # stepped corner is transparent
    assert tooltip.render(None, "Loading...", 2).size[0] == 2 * one.size[0]
