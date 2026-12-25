# Claude Usage Widget

[![License: MIT](https://img.shields.io/badge/license-MIT-34e0a1.svg)](LICENSE)
![Platform: Windows](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-6ea8ff.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-ffb020.svg)

A small Windows tray widget that shows how much of your Claude usage limit you have used.
It reads the login Claude Code already has, so there is no cookie or API key to set up.

<p align="center">
  <img src="docs/states.png" alt="The tray icon in the Windows taskbar and its tooltip: on pace (green), a bit fast (orange), too fast (red) and an error" width="796">
  <br><sub>The icon at its real size (16 px) next to the other tray icons, and the tooltip you get on hover.</sub>
</p>

## What it does

The tray icon is a 5x5 grid. Each cell is 4 % of your 5-hour limit, filled from the bottom
left. Hover the icon for half a second and a tooltip shows the 5-hour and weekly limits,
with the time left before each one resets. You can move the mouse onto the tooltip.

The white cell shows how much of the window has gone by. If the lit cells go past it,
you are using Claude faster than the window allows. The colour says the same thing:

| Usage compared to time elapsed | Colour |
| --- | --- |
| At or below | green |
| Up to 10 points above | orange |
| More than 10 points above | red |

For example, 25 % used after 2h30 of a 5-hour window is 25 points below the clock, so it
is green. The icon shows the 5-hour window. A grey grid means it is still loading, and a
red `!` means an error (hover the icon to see the message).

## Requirements

- Windows 10 or 11
- Python 3.11 or newer (developed on 3.14)
- [Claude Code](https://claude.com/claude-code), installed and logged in with a Claude
  subscription (`claude login`)

## Install

```
git clone https://github.com/greffeb/claude-usage-widget.git
cd claude-usage-widget
pip install -r requirements.txt
pythonw main.py
```

`pythonw` runs it without a console window. You can also double-click
`launch_claude_widget.vbs`, which needs `pythonw` on your `PATH`. If you do not see the
icon, it may be hidden in the taskbar's `^` menu: drag it out.

Right-click the icon for **Start with Windows**, **Refresh**, **Log in** and **Quit**.

## How it works

1. It reads Claude Code's login from `~/.claude/.credentials.json`.
2. Every 5 minutes it requests your usage from `https://api.anthropic.com/api/oauth/usage`.
3. If the access token has expired, it gets a new one from
   `https://platform.claude.com/v1/oauth/token` and writes it back to the same file.
   Refresh tokens only work once, so Claude Code needs the new one.

Those are the only network requests, and nothing is sent anywhere else. They go through
[curl-cffi](https://github.com/lexiforest/curl_cffi), which uses a browser-like TLS
fingerprint.

If the refresh is rate limited (HTTP 429), the widget keeps the last values and tries again
15 minutes later.

Claude Code logins end after a while, even if you use them every day. When that happens,
right-click the icon and choose **Log in**: it runs `claude auth login`, which opens your
browser, and the icon refreshes once you are done.

## Disclaimer

This is an unofficial hobby project and is not affiliated with Anthropic.

- The usage endpoint is undocumented and can change or stop working at any time.
- Using Claude Code's login from another program is not an officially supported use. Check
  Anthropic's terms and decide for yourself.
- When it refreshes a token, the widget edits Claude Code's credentials file. It keeps the
  other keys and replaces the file in one step, but it is still a third-party script
  handling your login. `oauth_client.py` is about 90 lines if you want to read it first.

## Limitations

- Only tested at 100 % Windows scaling, on Python 3.14.
- The icon is drawn at the size Windows reports for tray icons (16 px at 100 %). The tooltip
  is drawn at scale 1 and enlarged by a whole number, so pixels stay square.
- The font (Press Start 2P) only looks right at 8 and 16 px, so the tooltip only uses those.
- Hover detection and loading the icon at its exact size use `pystray` internals, which is
  why `requirements.txt` pins `pystray` to 0.19.x.
- Settings are constants at the top of `main.py` (`REFRESH_INTERVAL`, `RATE_LIMIT_BACKOFF`)
  and `tooltip.py` (`SHOW_DELAY`, `HIDE_GRACE`, colours).

## Development

```
pip install pytest
pytest
```

## License

[MIT](LICENSE). The bundled font, [Press Start 2P](https://fonts.google.com/specimen/Press+Start+2P),
is under the SIL Open Font License 1.1 (`fonts/OFL.txt`).
