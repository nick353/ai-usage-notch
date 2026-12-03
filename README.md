<div align="center">

# AI Usage Notch

**Track Claude, Codex, Gemini, Cursor, GitHub Copilot, and OpenCode quotas — with MacBook Top Notch + external monitor Side Edge auto-switching, live agent pulse, burn-rate ETA, and a CLI statusline.**

*Zero menu-bar clutter. Standalone macOS Universal app (Apple Silicon & Intel) or Hammerspoon script.*

[![Website](https://img.shields.io/badge/Website-nick353.github.io-black?logo=githubpages)](https://nick353.github.io/ai-usage-notch/)
[![CI](https://github.com/nick353/ai-usage-notch/actions/workflows/ci.yml/badge.svg)](https://github.com/nick353/ai-usage-notch/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/nick353/ai-usage-notch?label=download&color=brightgreen)](https://github.com/nick353/ai-usage-notch/releases/latest)
[![macOS](https://img.shields.io/badge/macOS-13%2B%20Universal-black?logo=apple)](https://github.com/nick353/ai-usage-notch/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Website](https://nick353.github.io/ai-usage-notch/) | [English](README.md) | [日本語](README.ja.md)

<br />

<img src="docs/demo.gif" width="780" alt="Hover the screen edge to reveal live remaining quota rings for Claude, Codex, Gemini, Cursor, and GitHub Copilot" />

</div>

---

## Why an Edge Notch?

| | AI Usage Notch | Menu-Bar Monitors (e.g. CodexBar) | Checking Web Dashboards |
|---|---|---|---|
| **Placement** | **Auto Top Notch (MacBook, notch-safe hover) + Side Edge (Monitor)** | Menu bar only | Browser tabs |
| **Live Agent Pulse** | **Real-time 5s green pulse dot when Claude / Codex / Gemini is running** | Quota only | No |
| **Burn-Rate ETA** | **Warns when pace will exhaust 5h / weekly cap early** | Basic % | No |
| **CLI Statusline** | **Instant cached `collect.py --statusline` (<100ms) for tmux / Starship / Claude Code** | Varies | No |
| **Supported AIs** | **Claude, Codex, Gemini (CLI & Antigravity), Cursor, Copilot, OpenCode + Custom** | Varies | One tab per provider |
| **Time windows** | 1-click sync switch (**5h → Weekly → Monthly / Credits / Extra**) | Per-app popovers | Manual navigation |
| **Custom metrics** | Built-in shell command rings (OpenRouter, API balance, etc.) | Usually fixed | N/A |
| **Install** | **1-line Homebrew Cask / `.dmg`** (or Hammerspoon) | App / Homebrew | Browser |
| **Privacy** | **100% local** except strict allowlisted official usage APIs | Varies | Cloud |

- **Out of the way:** A 6-pixel dark edge line rests quietly on either side of your screen (even over full-screen apps) and slides open only when your cursor touches it.
- **Battery-style remaining %:** Green = plenty, amber = getting low, red = almost out.
- **Auto-detects what you use:** Providers you don't have installed stay hidden automatically.
- **Follows plan changes:** Detects 5-hour limits, weekly caps, extra credits, and model-specific pools (e.g. Opus vs. Sonnet, Gemini + bundled Claude/GPT).

---

## Install

### Option 1: Standalone Mac App (Recommended — No Hammerspoon Needed)

**Via Homebrew:**

```bash
brew install --cask nick353/tap/ai-usage-notch
```

**Or download the `.dmg`:**
1. Grab **`AI-Usage-Notch-1.2.0-universal.dmg`** from [GitHub Releases](https://github.com/nick353/ai-usage-notch/releases/latest).
2. Drag **AI Usage Notch.app** into **Applications** and launch it.
3. On a MacBook with a camera notch, hover the physical camera notch; on an external display, hover the right screen edge. (Switch **Placement → Auto / Top Notch / Right / Left** anytime, and toggle **Launch at Login** from the menu.)

> **Requirements & Privacy:** The collector script uses Python 3 (standard library only, Homebrew or Xcode CLT). Update checks are manual-only (**Check for Updates...**). If you prefer never to read macOS Keychain for Claude OAuth, set `"claude_oauth": false` in `~/.config/ai-usage-notch/config.json` — local JSONL logs still work automatically.

### Bonus: Instant CLI Statusline (`tmux` / Starship / Claude Code `statusLine`)

```bash
python3 "/Applications/AI Usage Notch.app/Contents/Resources/scripts/collect.py" --statusline
# Example (<100ms cached, auto background refresh): ● Claude 68% · Codex 84% · ● Gemini 32%
```

> **Note on unsigned open-source macOS apps:** Homebrew removes quarantine automatically. If you download the `.dmg` directly on macOS 15 Sequoia+, run `xattr -cr "/Applications/AI Usage Notch.app"` once (or allow it in **System Settings → Privacy & Security**).

### Option 2: Hammerspoon Script (Power Users)

If you already live in [Hammerspoon](https://www.hammerspoon.org/) and want full Lua customization:

```bash
brew install --cask hammerspoon   # skip if already installed
git clone https://github.com/nick353/ai-usage-notch.git ~/ai-usage-notch && ~/ai-usage-notch/install.sh
```

---

## Controls

| Action | What happens |
|---|---|
| **Hover screen edge** | Notch smoothly slides open |
| **Hover any ring** | Detailed tooltip: reset time, tokens used, credits/requests remaining |
| **Click a ring** | Switch all AIs together (**5h → Weekly → Monthly / Credits / Extra**) |
| **`Shift` + Click** | Cycle time windows for that single AI only |
| **`Option` + Click** | Refresh immediately & re-check subscription plans |
| **Drag the notch** | Move vertically or snap to the opposite screen edge (remembered) |
| **Click `•••` or Right-click** | Show/hide AIs, switch edges, toggle menu-bar icon, open `config.json` |

---

## Supported Providers & Data Sources

| Provider | How it reads usage | What you see |
|---|---|---|
| **Claude** | Claude Code CLI `/usage` + Anthropic OAuth usage endpoint (`api.anthropic.com`) + `~/.claude/projects/` | 5-hour & weekly remaining %, model-specific extra pools, 5h/24h tokens |
| **Codex** | `codex app-server` official rate limits + `~/.codex/sessions/` | Weekly remaining %, extra credits balance, tokens |
| **Gemini** | Official **Gemini CLI** (`~/.gemini/tmp/*/chats/`) & **Antigravity CLI (`agy`)** `/usage` | Official 5h/weekly % or daily CLI request cap, bundled Claude/GPT pool, tokens |
| **Cursor** | Local `state.vscdb` (read-only) + `cursor.com/api/usage` | Monthly Fast Request remaining %, reset date, plan |
| **GitHub Copilot** | `~/.config/github-copilot/` or `gh auth token` + `api.github.com/copilot_internal/user` | Premium interactions remaining %, chat quota, reset date |
| **OpenCode** | `~/.local/share/opencode/opencode.db` | 5h / weekly / monthly spend vs. plan caps |
| **Custom items** | Any shell command in `config.json` (`"custom"`) | Print a number (`42`) or JSON to add OpenRouter, DeepSeek, or anything else |

### Adding Custom Rings

Edit `~/.config/ai-usage-notch/config.json` (or `~/ai-usage-notch/config.json` for Hammerspoon):

```json
{
  "custom": [
    { "label": "OpenRouter", "command": "curl -s https://openrouter.ai/api/v1/credits -H \"Authorization: Bearer $OPENROUTER_API_KEY\" | python3 -c 'import json,sys; d=json.load(sys.stdin)[\"data\"]; print(round(100*(1-d[\"total_usage\"]/d[\"total_credits\"])))'", "timeout": 10 }
  ]
}
```

---

## Privacy & Security

- **Zero telemetry, zero accounts, zero third-party servers.**
- All collectors are plain, auditable Python (standard library only, [scripts/collect.py](scripts/collect.py)) plus a small native Swift UI ([macos/AIUsageNotchApp.swift](macos/AIUsageNotchApp.swift)).
- Network requests are strictly allowlisted to official provider endpoints only:
  - `api.anthropic.com` (Claude OAuth usage — disable with `"claude_oauth": false`)
  - `cursor.com` (Cursor usage — disable with `"cursor_api": false`)
  - `api.github.com` (GitHub Copilot quota — disable with `"copilot_api": false`)
- Credentials are never written to disk, logged, or sent anywhere else.

---

## Configuration

Config file location: `~/.config/ai-usage-notch/config.json` (standalone app) or `<repo>/config.json` (Hammerspoon).

| Key | Default | Description |
|---|---|---|
| `lang` | macOS language | `"en"` or `"ja"` |
| `hide` | `[]` | Provider IDs to hide, e.g. `["opencode"]` |
| `refresh_sec` | `120` | Polling interval in seconds |
| `claude_oauth` | `true` | Query `api.anthropic.com` using existing Claude Code credentials |
| `cursor_api` | `true` | Query `cursor.com/api/usage` using local read-only Cursor session |
| `copilot_api` | `true` | Query `api.github.com/copilot_internal/user` for Copilot quota |
| `gemini_plan` | `"auto"` | `"auto"`, `"free"`, `"plus"`, `"pro"`, `"ultra"` |
| `gemini_cli_daily_limit` | `1000` | Daily request cap baseline for official Gemini CLI |
| `opencode_plan` | `"go"` | `"go"`, `"go_2x"`, `"pro"` |

---

## Related

- **[Work Recorder](https://github.com/nick353/work-recorder)** — A matching screen-edge notch for 1-click lightweight screen recording (<5MB MP4) and BlackHole-free dual-track meeting audio (<10MB MP3), auto-copied straight to `Cmd+V`.

## License

[MIT](LICENSE)
