<div align="center">

# AI Usage Notch

**Claude・Codex・Gemini・Cursor・GitHub Copilot・OpenCode の残り枠を、画面の端の 6px ノッチから一瞬で確認。**

*メニューバーを一切汚さない。Hammerspoon 不要の単体 Mac アプリ（Apple Silicon / Intel 両対応）＆ Hammerspoon 版の 2 通りに対応。*

[![CI](https://github.com/nick353/ai-usage-notch/actions/workflows/ci.yml/badge.svg)](https://github.com/nick353/ai-usage-notch/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/nick353/ai-usage-notch?label=download&color=brightgreen)](https://github.com/nick353/ai-usage-notch/releases/latest)
[![macOS](https://img.shields.io/badge/macOS-13%2B%20Universal-black?logo=apple)](https://github.com/nick353/ai-usage-notch/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](README.md) | [日本語](README.ja.md)

<br />

<img src="docs/demo.gif" width="780" alt="画面端へカーソルを寄せると各 AI の残り%リングがスッと開くデモ" />

</div>

---

## 特徴

- **邪魔にならない 6px エッジノッチ**：メニューバーのアイコンを増やさず、フルスクリーン画面の上でも端へカーソルを寄せたときだけスッと開きます。
- **スマホの電池のように残り % を一目で把握**：緑＝余裕、橙＝残り少なめ、赤＝まもなく上限。
- **主要 6 サービス＋自由なカスタム項目に対応**：Claude / Codex / Gemini（公式 Gemini CLI & Antigravity）/ Cursor / GitHub Copilot / OpenCode に対応し、入っていない AI は自動で隠れます。
- **1 クリックで全 AI 一斉切替**：リングを押すと「5時間 → 週間 → 月間・クレジット・別枠」をまとめて切り替え（`Shift+クリック` で個別切替、`Option+クリック` で今すぐ更新）。

---

## インストール

### 方法 1：単体 Mac アプリ（おすすめ・Hammerspoon 不要）

**Homebrew で 1 行導入：**

```bash
brew install --cask nick353/tap/ai-usage-notch
```

**または `.dmg` をダウンロード：**
1. [GitHub Releases](https://github.com/nick353/ai-usage-notch/releases/latest) から **`AI-Usage-Notch-1.0.0-universal.dmg`** をダウンロード。
2. **AI Usage Notch.app** を **Applications** フォルダへドラッグして起動。
3. マウスを画面の**右端**へ寄せるとノッチが開きます。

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
