<div align="center">

# AI Usage Notch

**Claude・Codex・Gemini・Cursor・GitHub Copilot・OpenCode の残り枠と稼働中エージェントを、MacBook 物理ノッチ＆画面端ノッチで自動切替表示。**

*メニューバーを一切汚さない。消費ペース予測・ライブ稼働パルス・CLI ステータスライン同梱の単体 Mac アプリ（Apple Silicon / Intel 両対応）。*

[![Website](https://img.shields.io/badge/Website-nick353.github.io-black?logo=githubpages)](https://nick353.github.io/ai-usage-notch/)
[![CI](https://github.com/nick353/ai-usage-notch/actions/workflows/ci.yml/badge.svg)](https://github.com/nick353/ai-usage-notch/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/nick353/ai-usage-notch?label=download&color=brightgreen)](https://github.com/nick353/ai-usage-notch/releases/latest)
[![macOS](https://img.shields.io/badge/macOS-13%2B%20Universal-black?logo=apple)](https://github.com/nick353/ai-usage-notch/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[公式サイト](https://nick353.github.io/ai-usage-notch/) | [English](README.md) | [日本語](README.ja.md)

<br />

<img src="docs/demo.gif" width="780" alt="画面端へカーソルを寄せると各 AI の残り%リングがスッと開くデモ" />

</div>

---

## 特徴

- **物理ノッチ＋画面端ノッチの自動切替**：MacBook 本体画面では上部ノッチ下に横並び HUD、外部モニターでは画面左右端の 6px エッジノッチへ自動切替（メニューから固定も可能）。
- **ライブ AI エージェント稼働パルス**：Claude Code / Codex / Gemini が実行中のときは緑のパルスドットが呼吸し、閉じた状態でも稼働状況が一目でわかります。
- **消費ペース・枯渇予測（Burn-Rate ETA）**：現在の使用率と残り時間から「リセット前に枯渇するペースか」をツールチップで事前警告。
- **CLI ステータスライン出力**：`python3 .../collect.py --statusline` で `● Claude 68% · Codex 84% · Gemini 32%` を 1 行出力（tmux / Starship / Claude Code `statusLine` 対応）。
- **主要 6 サービス＋自由なカスタム項目に対応**：Claude / Codex / Gemini（公式 Gemini CLI & Antigravity）/ Cursor / GitHub Copilot / OpenCode に対応し、入っていない AI は自動で隠れます。ログイン時自動起動・アップデート通知つき。

---

## インストール

### 方法 1：単体 Mac アプリ（おすすめ・Hammerspoon 不要）

**Homebrew で 1 行導入：**

```bash
brew install --cask nick353/tap/ai-usage-notch
```

**または `.dmg` をダウンロード：**
1. [GitHub Releases](https://github.com/nick353/ai-usage-notch/releases/latest) から **`AI-Usage-Notch-1.2.0-universal.dmg`** をダウンロード。
2. **AI Usage Notch.app** を **Applications** フォルダへドラッグして起動。
3. MacBook では上部ノッチ下、外部ディスプレイでは画面の**右端**へマウスを寄せると開きます。

> 初回起動時に「開発元を確認できないため開けません」と出た場合は、ターミナルで `xattr -cr "/Applications/AI Usage Notch.app"` を 1 回実行（または右クリック→開く）してください。

### 方法 2：Hammerspoon スクリプト版（上級者向け）

```bash
brew install --cask hammerspoon   # 既に入っていれば不要
git clone https://github.com/nick353/ai-usage-notch.git ~/ai-usage-notch && ~/ai-usage-notch/install.sh
```

---

## プライバシーと安全性

- **外部サーバー・アカウント・テレメトリ一切なし。**
- すべての取得処理は標準ライブラリのみの Python（[scripts/collect.py](scripts/collect.py)）とネイティブ Swift UI（[macos/AIUsageNotchApp.swift](macos/AIUsageNotchApp.swift)）で構成され、誰でも中身を確認できます。
- 通信先は公式エンドポイント（`api.anthropic.com` / `cursor.com` / `api.github.com`）のみに厳格制限され、各設定（`claude_oauth` / `cursor_api` / `copilot_api`）で個別にオフにできます。

---

## 関連ツール

- **[Work Recorder](https://github.com/nick353/work-recorder)** — 同じ画面端ノッチから 1 クリックで軽量画面録画（5MB 以下）＆BlackHole 不要の会議両音声録音（10MB 以下）→ 自動 `Cmd+V`。

## ライセンス

[MIT](LICENSE)
