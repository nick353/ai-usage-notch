# Contributing to AI Usage Notch

Thanks for helping make AI Usage Notch better!

## Project layout

- `scripts/collect.py` — Provider collectors (Claude, Codex, Gemini/Antigravity, Cursor, GitHub Copilot, OpenCode, and custom commands). Standard library only.
- `macos/AIUsageNotchApp.swift` — Standalone native macOS edge-notch app (Swift + AppKit, zero external dependencies).
- `hammerspoon/usage_notch.lua` — Hammerspoon edge-notch frontend (optional advanced install).
- `tests/test_collect.py` — Isolated unit tests (runs in <0.1s, no network or real user files required).
- `scripts/build-app.sh` — Builds the Universal Binary (`.app` + `.dmg`).

## Running tests locally

```bash
python3 -m unittest discover -s tests -v
bash -n install.sh uninstall.sh doctor.sh scripts/build-app.sh
```

## Building the Mac app locally

```bash
SKIP_DMG=1 bash scripts/build-app.sh 1.0.0
```

## Security & privacy guidelines

- Never send local tokens to any host other than the provider's official API endpoint (`api.anthropic.com`, `cursor.com`, `api.github.com`).
- Never write tokens or credentials to cache files or logs.
- Keep unit tests isolated from the real `$HOME` directory.
