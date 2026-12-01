#!/bin/bash
# AI Usage Notch を Hammerspoon の設定から外す（録画ノッチには触らない）。
set -eu
PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
HS=/Applications/Hammerspoon.app/Contents/Frameworks/hs/hs
[ -x "$HS" ] || HS="$HOME/Applications/Hammerspoon.app/Contents/Frameworks/hs/hs"
INIT="$HOME/.hammerspoon/init.lua"

if [ -f "$INIT" ]; then
  TMP="$(mktemp)"
  python3 - "$INIT" "$TMP" <<'PY'
import sys
src, dst = sys.argv[1], sys.argv[2]
with open(src, encoding="utf-8", errors="ignore") as f:
    lines = f.readlines()
s_mark = "-- >>> ai-usage-notch >>>"
e_mark = "-- <<< ai-usage-notch <<<"
out = []
i = 0
while i < len(lines):
    if lines[i].strip() == s_mark:
        j = i + 1
        while j < len(lines) and lines[j].strip() != e_mark:
            j += 1
        if j < len(lines):
            i = j + 1
            continue
    out.append(lines[i])
    i += 1
with open(dst, "w", encoding="utf-8") as f:
    f.writelines(out)
PY
  mv "$TMP" "$INIT"
fi

if pgrep -x Hammerspoon >/dev/null && [ -x "$HS" ]; then
  ( "$HS" -t 5 -c 'hs.reload()' >/dev/null 2>&1 & )
  sleep 2
fi
echo "AI Usage Notch を外しました"
