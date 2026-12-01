# AI Usage Notch

**See how much of your Claude, Codex, Gemini and OpenCode limits you have left — from a tiny black notch on the edge of your Mac screen.**

[日本語](README.ja.md)

<p align="center"><img src="docs/demo.gif" width="200" alt="Move the mouse to the screen edge and the notch opens"> &nbsp; <img src="docs/screenshot.png" width="200" alt="Remaining limits for each AI"></p>

- **Out of the way.** No menu-bar icon, no window. A 6-pixel line sits on the screen edge and opens only when your mouse touches it.
- **Remaining %, like a battery.** Green = plenty, orange = getting low, red = almost out.
- **Every AI you pay for, in one place.** Claude (5-hour and weekly limits), Codex (weekly limit and extra credits), Gemini/Antigravity and OpenCode Go.
- **Only shows what you use.** AIs that are not installed on your Mac are hidden automatically.
- **Follows plan upgrades & downgrades.** Automatically detects plan changes, reset times, and 5h/weekly/extra pools for Claude, Codex, and Gemini (plus one-click plan switching for Gemini & OpenCode in the **•••** menu).
- **Small and readable.** About 3,600 lines of Lua + Python on top of [Hammerspoon](https://www.hammerspoon.org/). No app to trust, no account, no telemetry.

## Install (1 minute)

You need macOS and [Hammerspoon](https://www.hammerspoon.org/) (free).

```bash
brew install --cask hammerspoon   # skip if you already have it
git clone https://github.com/nick353/ai-usage-notch.git ~/ai-usage-notch && ~/ai-usage-notch/install.sh
```

Open Hammerspoon once and allow **Accessibility** when macOS asks. Then move your mouse to the right edge of the screen, slightly below the middle.

The first time Claude limits are read, macOS may ask whether `security` can read the **"Claude Code-credentials"** keychain item. Click **Always Allow** (see [Privacy](#privacy)).

## How to use

| Do this | What happens |
|---|---|
| Touch the screen edge | The notch opens |
| Hover a ring | Details: when the limit resets, tokens used, credits left |
| Click a ring | Switch all AIs together (5h → week → extra/credits/month) and remember your choice (`shift` + click for one AI) |
| `option` + click | Refresh now and re-check subscription plans |
| Long-press or drag | Move the notch to any edge on any display; it snaps and remembers the screen & spot |
| `ctrl` + `option` + `cmd` + `U` | Peek for 5 seconds |
| Click **•••** at the bottom, or right-click | Choose what to show: turn AIs and time windows on/off, reorder, add your own items |

## Make it yours

Click **•••** at the bottom of the notch (or right-click it):

- **Show / hide** each AI. AIs not found on your Mac are listed too, so you can turn them on anyway.
- **Pick the time windows** each ring cycles through (for example, only "Week" for Claude).
- **Move up / down** to change the order.
- **Add your own item…** — show any number you like as a ring. Give it a name and a shell command.

The command can print:

| Prints | Shows |
|---|---|
| `42` | A ring with 42% left |
| `{"percent": 15, "sub": "day", "tip2": "anything"}` | A ring with your own label and tooltip |
| `[{"percent": 80, "sub": "month"}, {"center": "3", "sub": "todo"}]` | Several views; click the ring to cycle |

Your items are saved in `config.json` under `"custom"`, so you can also edit them there:

```json
"custom": [
  {"label": "Demo", "command": "echo 42"},
  {"label": "OpenRouter", "command": "curl -s https://openrouter.ai/api/v1/credits -H \"Authorization: Bearer $OPENROUTER_API_KEY\" | python3 -c 'import json,sys; d=json.load(sys.stdin)[\"data\"]; print(round(100*(1-d[\"total_usage\"]/d[\"total_credits\"])))'", "timeout": 10}
]
```

Commands run with your login shell (`bash -l`), so your `PATH` and environment variables work. Remove an item from its submenu (**Remove this item**). **Reset what is shown** brings back the default view.

## Where the numbers come from

| AI | Source | What you see |
|---|---|---|
| Claude | Anthropic's usage endpoint, using your existing Claude Code login (every 5 min at most). Token counts from `~/.claude/projects/` | 5-hour and weekly limit left, tokens in the last 5h / 24h |
| Codex | Codex CLI (`codex app-server`) official rate limits (cached every 5 min) + fallback to `~/.codex/sessions/` | Weekly limit left, extra credits, tokens |
| Gemini | Antigravity CLI (`agy`) official `/usage` (cached every 5 min) + local transcripts | Official 5h & weekly % left, bundled Claude/GPT pool, tokens |
| OpenCode Go | `~/.local/share/opencode/opencode.db` | Spend vs. the caps in `config.json` |

Gemini 5h and weekly percentages come directly from `agy` `/usage` (falling back to local estimates if unavailable). OpenCode Go uses estimates against the caps in `config.json`.

## Settings

Copy `config.example.json` to `config.json` (the installer does this for you) and edit:

| Key | Default | Meaning |
|---|---|---|
| `lang` | your macOS language | `"en"` or `"ja"` |
| `hide` | `[]` | AIs to hide, e.g. `["gemini"]` |
| `claude_oauth` | `true` | Set `false` to never read the Claude Code login (you will still see token counts) |
| `claude_oauth_interval_sec` | `300` | How often to ask Anthropic for Claude limits |
| `refresh_sec` | `120` | How often to refresh everything else |
| `gemini_plan` | `"auto"` | Gemini plan baseline (`"auto"`, `"free"`, `"plus"`, `"pro"`, `"ultra"`). `auto` detects upgrades/downgrades automatically; also switchable from the **•••** menu |
| `opencode_plan` | `"go"` | OpenCode plan preset (`"go"`, `"go_2x"`, `"pro"`). Also switchable from the **•••** menu |
| `gemini_*_usd`, `opencode_*_usd` | optional | Manual overrides for the estimated % caps |

Run `./doctor.sh` to check your setup.

## Privacy

- Everything except one request runs **locally** and only reads the files listed above.
- That one request: to show Claude's official 5-hour/weekly limits, the notch reads the token Claude Code already stored in your keychain (or `CLAUDE_CODE_OAUTH_TOKEN`) and sends it **only to `api.anthropic.com`** — the same place Claude Code sends it. The token is never written to disk, logged or shown. Other usage monitors such as [CodexBar](https://github.com/steipete/CodexBar) use the same approach. Turn it off with `"claude_oauth": false`.
- The endpoint is not officially documented by Anthropic and may change. If it fails, the notch quietly falls back to token counts.

## Uninstall

```bash
~/ai-usage-notch/uninstall.sh
```

It removes only its own block from `~/.hammerspoon/init.lua`.

## Related

- [Work Recorder](https://github.com/nick353/work-recorder) — a matching edge notch that records your screen and voice so an AI can learn the task.

## License

MIT
