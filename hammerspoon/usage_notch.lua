-- AI Usage Notch（AI 残り枠・トークン消費サイドノッチ）
-- 画面の端に黒い切り欠き（サイドノッチ）を貼り、マウスを寄せると各 AI サブスクの残り枠がパッと出る。
-- 見た目・つまんで運ぶ手ごたえは Work Recorder（作業録画のサイドノッチ）と完全に揃えている。
--   ふだん: 端に細い黒い線だけ。マウスを寄せるとノッチが出てくる。
--   4つの輪: Claude / Codex / Gemini / OpenCode の「残り%」（一番小さい時間軸を初期表示）。
--   クリック: 時間軸を切り替え（5時間 → 週間 → 月間 など）。option+クリックで今すぐ最新値に更新。
--   カーソルを乗せる: 内側に黒い吹き出しで、戻る日時・残クレジット・消費量などの詳細。
--   長押し（0.25秒）か押したまま動かす: つまんで上下・左右の端へ運べる。離すと近い方の端へ吸い寄せられ位置を覚える。
--   ctrl+option+cmd+U でも5秒だけパッと表示。外から: open -g "hammerspoon://ai-usage-refresh"

local M = {}
local HOME = os.getenv("HOME")
local BASE = debug.getinfo(1, "S").source:sub(2):match("^(.*)/hammerspoon/[^/]+$") or (HOME .. "/Projects/ai-usage-notch")
local COLLECT = BASE .. "/scripts/collect.py"

local function findPython()
  -- Xcode CLT 未導入環境では /usr/bin/python3 が shim のため Homebrew / local 側を優先する
  local cands = { "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3" }
  for _, p in ipairs(cands) do
    local a = hs.fs.attributes(p)
    if a and a.mode == "file" then return p end
  end
  return "/usr/bin/env"
end
local PYTHON_BIN = findPython()

local function resolveConfigPath()
  local xdg = HOME .. "/.config/ai-usage-notch/config.json"
  local a = hs.fs.attributes(xdg)
  if a and a.mode == "file" then return xdg end
  return BASE .. "/config.json"
end
local CONFIG_PATH = resolveConfigPath()

local function loadConfig()
  local f = io.open(CONFIG_PATH, "r") or io.open(BASE .. "/config.json", "r")
  if not f then return {} end
  local body = f:read("*a"); f:close()
  local ok, c = pcall(hs.json.decode, body)
  return (ok and type(c) == "table") and c or {}
end
local CONFIG = loadConfig()
local REFRESH_SEC = tonumber(CONFIG.refresh_sec) or 120
-- 言語: config.json の "lang"（"ja" / "en"）があればそれ、無ければ Mac の言語（日本語なら日本語、ほかは英語）
local LANG = CONFIG.lang or (((hs.host.locale.preferredLanguages() or {})[1] or "en"):sub(1, 2) == "ja" and "ja" or "en")
LANG = tostring(LANG):sub(1, 2) == "ja" and "ja" or "en"
local function L(ja, en) return LANG == "ja" and ja or en end

local function clamp(v, a, b) return math.max(a, math.min(b, v)) end

---------------------------------------------------------------- 見た目の定数（work-recorder と完全統一）
local K = 0.5523
local STEP = 62
local COUNT = 4
local GEAR_H = 20  -- 一番下の「•••」（表示するものを選ぶ）の段
local function calcH(n) return 28 + STEP * (n - 1) + 42 + GEAR_H end
local H = calcH(COUNT)
local OPEN_W, REST_W = 58, 6
local FILLET = 10
local BLACK = { red = 0.04, green = 0.04, blue = 0.05, alpha = 1 }
local GRAY = { white = 0.62 }
local NAME_COLOR = { white = 0.78 }
local SUB_DIM = { white = 0.48 }
local SUBTEXT = { white = 0.72 }
local WHITE = { white = 0.94 }
local RED = { red = 0.96, green = 0.23, blue = 0.21 }
local AMBER = { red = 0.96, green = 0.68, blue = 0.20 }
local GREEN = { red = 0.36, green = 0.80, blue = 0.45 }
local BLUE = { red = 0.38, green = 0.68, blue = 0.98 }
local DIM = { white = 0.28 }
local PAD = 16

local function defaultPosition()
  local recSide = hs.settings.get("workrec.side") or "right"
  local recY = hs.settings.get("workrec.yfrac") or 0.42
  local y = recY < 0.55 and clamp(recY + 0.32, 0.66, 0.80) or clamp(recY - 0.32, 0.20, 0.34)
  return recSide, y
end
local defSide, defY = defaultPosition()
local side = hs.settings.get("aiusage.side") or defSide
local yfrac = hs.settings.get("aiusage.yfrac") or defY

local function placeholder(id, label)
  return {
    id = id,
    label = label,
    views = { { key = "init", sub = L("読込中", "loading"), mode = "percent", percent = nil, center = "--", status = "none", tip1 = label .. L("  読み込み中...", "  loading..."), tip2 = L("しばらくお待ちください", "one moment") } },
  }
end

local rawItems = nil   -- 集計が返した全部（表示の選択をかける前）
local applyPrefs       -- 下で定義
local items = {
  placeholder("claude", "Claude"),
  placeholder("codex", "Codex"),
  placeholder("gemini", "Gemini"),
  placeholder("opencode", "OpenCode"),
}
-- 各AIで共通の現在スロット（1:5時間 -> 2:週間 -> 3:その他［月間・別枠・残クレ］。クリックで全AI一斉切替）
local SLOT_ORDER = { "5h", "week", "extra" }
local savedSlot = hs.settings.get("aiusage.slot")
local userPinnedSlot = (savedSlot == "5h" or savedSlot == "week" or savedSlot == "extra")
local globalSlot = userPinnedSlot and savedSlot or "week"
local globalStep = 1
local viewOverride = {} -- shift+クリックで個別切替したときだけ使う
local recommendedSlot = "week"

local notch = hs.canvas.new({ x = 0, y = 0, w = REST_W, h = H + 20 })
local tip = hs.canvas.new({ x = 0, y = 0, w = 10, h = 10 })
local width = REST_W
local target = REST_W
local anim = nil
local hovering = false
local pinnedUntil = 0
local loading = false
local lastFetch = 0
local pulse = 0
local fillet = FILLET
local mode = "docked"
local float = { x = 0, y = 0, sx = 1, sy = 1, vx = 0, vy = 0 }
local drawnW = nil
local activeHoverId = nil
local savedScreenUUID = hs.settings.get("aiusage.screen")

local function screenByPoint(px, py)
  for _, s in ipairs(hs.screen.allScreens()) do
    local f = s:fullFrame()
    if px >= f.x and px <= f.x + f.w and py >= f.y and py <= f.y + f.h then
      return s
    end
  end
  return hs.screen.primaryScreen()
end

local function targetScreen()
  if savedScreenUUID then
    for _, s in ipairs(hs.screen.allScreens()) do
      if s:getUUID() == savedScreenUUID then return s end
    end
  end
  return hs.screen.primaryScreen()
end

local cachedScreenFrame = nil
local function screenFrame()
  if not cachedScreenFrame then
    cachedScreenFrame = targetScreen():fullFrame()
  end
  return cachedScreenFrame
end

local function centerY(f, T)
  return clamp(f.y + f.h * yfrac, f.y + 30 + T / 2, f.y + f.h - 8 - T / 2)
end

local function statusColor(st)
  if st == "danger" then return RED
  elseif st == "warn" then return AMBER
  elseif st == "ok" then return GREEN
  elseif st == "info" then return BLUE
  else return GRAY end
end

local function availableSlots()
  local has = {}
  for _, it in ipairs(items) do
    if type(it.views) == "table" then
      for _, v in ipairs(it.views) do
        local sl = v.slot or v.key
        if sl then has[sl] = true end
      end
    end
  end
  local out = {}
  for _, s in ipairs(SLOT_ORDER) do
    if has[s] then table.insert(out, s) end
  end
  return out
end

local function activeView(it)
  local vs = it.views
  if type(vs) ~= "table" or #vs == 0 then
    return { sub = "", mode = "percent", percent = nil, center = "--", status = "none", tip1 = it.label, tip2 = "" }
  end
  local ov = viewOverride[it.id]
  if ov and ov >= 1 and ov <= #vs then
    return vs[ov]
  end
  for _, v in ipairs(vs) do
    if (v.slot or v.key) == globalSlot then
      return v
    end
  end
  local idx = ((globalStep - 1) % #vs) + 1
  return vs[idx]
end

local function shape(w, rf)
  local r = math.min(rf, w / 2)
  local R = math.min(15, w - r)
  local T = H + 2 * FILLET
  local top = FILLET - r
  local pts = {
    { x = w, y = top },
    { x = w - r, y = top + r, c1x = w, c1y = top + K * r, c2x = w - r + K * r, c2y = top + r },
    { x = R, y = FILLET },
    { x = 0, y = FILLET + R, c1x = R - K * R, c1y = FILLET, c2x = 0, c2y = FILLET + R - K * R },
    { x = 0, y = FILLET + H - R },
    { x = R, y = FILLET + H, c1x = 0, c1y = FILLET + H - R + K * R, c2x = R - K * R, c2y = FILLET + H },
    { x = w - r, y = FILLET + H },
    { x = w, y = FILLET + H + r, c1x = w - r + K * r, c1y = FILLET + H, c2x = w, c2y = FILLET + H + r - K * r },
  }
  if side == "left" then
    for _, p in ipairs(pts) do
      p.x = w - p.x
      if p.c1x then p.c1x = w - p.c1x; p.c2x = w - p.c2x end
    end
  end
  return pts, T
end

local function blob(cw, ch, sx, sy)
  local w, h = OPEN_W * sx, (H + 8) * sy
  local x, y = (cw - w) / 2, (ch - h) / 2
  return { type = "rectangle", frame = { x = x, y = y, w = w, h = h },
    roundedRectRadii = { xRadius = math.min(24, w / 2), yRadius = math.min(24, w / 2) },
    action = "fill", fillColor = BLACK, trackMouseDown = true, id = "body" }
end

local function ring(id, cx, cy, color, frac)
  local out = {
    -- 当たり判定はラベル付近まで少し広めにして押しやすくする
    { id = id, type = "rectangle", frame = { x = cx - 26, y = cy - 17, w = 52, h = 54 }, action = "fill",
      fillColor = { white = 1, alpha = 0.001 }, trackMouseEnterExit = true, trackMouseDown = true },
    { type = "circle", center = { x = cx, y = cy }, radius = 14.2, action = "stroke",
      strokeColor = DIM, strokeWidth = 2.4 },
  }
  if frac and frac > 0 then
    table.insert(out, { type = "arc", center = { x = cx, y = cy }, radius = 14.2, startAngle = 0,
      endAngle = 360 * math.min(frac, 1), action = "stroke", strokeColor = color, strokeWidth = 2.4,
      arcRadii = false })
  end
  return out
end

local function nameLabel(text, cx, y)
  return { type = "text", text = hs.styledtext.new(text, { font = { size = 8.5 },
    color = NAME_COLOR, paragraphStyle = { alignment = "center" } }),
    frame = { x = cx - 29, y = y, w = 58, h = 11 } }
end

local function subLabel(text, cx, y, color)
  return { type = "text", text = hs.styledtext.new(text or "", { font = { size = 7.5 },
    color = color or SUB_DIM, paragraphStyle = { alignment = "center" } }),
    frame = { x = cx - 29, y = y, w = 58, h = 10 } }
end

local function centerText(text, cx, cy, color)
  local s = tostring(text or "--")
  local len = #s
  local sz = len <= 3 and 9.0 or (len == 4 and 7.4 or 6.6)
  local dy = len <= 3 and 5.8 or (len == 4 and 4.8 or 4.2)
  return { type = "text", text = hs.styledtext.new(s, { font = { name = ".AppleSystemUIFontBold", size = sz },
    color = color or WHITE, paragraphStyle = { alignment = "center" } }),
    frame = { x = cx - 14, y = cy - dy, w = 28, h = 15 } }
end

local function buttons(els, cx, top)
  local initialLoading = loading and not rawItems
  for i, it in ipairs(items) do
    local v = activeView(it)
    local cy = top + 28 + (i - 1) * STEP
    local col = statusColor(v.status)
    local frac = 0
    if initialLoading then
      frac = ((pulse + (i - 1) * 0.7) % (2 * math.pi)) / (2 * math.pi)
      col = GRAY
    elseif v.mode == "percent" and type(v.percent) == "number" then
      frac = clamp(v.percent / 100, 0, 1)
    elseif v.status == "info" or v.status == "ok" then
      frac = 1
    end
    for _, e in ipairs(ring(it.id, cx, cy, col, frac)) do table.insert(els, e) end
    table.insert(els, centerText(v.center, cx, cy, WHITE))
    table.insert(els, nameLabel(it.label, cx, cy + 17))
    local subCol = v.stale and { red = 0.88, green = 0.66, blue = 0.30 }
      or (v.mode == "percent" and SUB_DIM or { red = 0.52, green = 0.72, blue = 0.92 })
    table.insert(els, subLabel(v.sub, cx, cy + 28, subCol))
  end
  local gy = top + H - 14
  table.insert(els, { id = "gear", type = "rectangle", frame = { x = cx - 27, y = gy - 10, w = 54, h = 24 }, action = "fill",
    fillColor = { white = 1, alpha = 0.001 }, trackMouseEnterExit = true, trackMouseDown = true })
  local gearCol = SUB_DIM
  if loading and rawItems then
    local a = 0.45 + 0.45 * math.sin(pulse * 1.4)
    gearCol = { red = 0.48, green = 0.76, blue = 1.0, alpha = a }
  end
  table.insert(els, { type = "text", text = hs.styledtext.new("•••", { font = { size = 9 }, color = gearCol,
    paragraphStyle = { alignment = "center" } }), frame = { x = cx - 22, y = gy - 7, w = 44, h = 14 } })
end

local function itemCy(id)
  for i, it in ipairs(items) do
    if it.id == id then return FILLET + 28 + (i - 1) * STEP, it end
  end
  return nil, nil
end

local function draw()
  local f = screenFrame()
  if mode == "floating" then
    local cw, ch = OPEN_W + 2 * PAD, H + 8 + 2 * PAD
    notch:frame({ x = math.floor(float.x - cw / 2), y = math.floor(float.y - ch / 2), w = cw, h = ch })
    local els = { blob(cw, ch, float.sx, float.sy) }
    buttons(els, cw / 2, (ch - (H + 8) * float.sy) / 2 + 4 * float.sy)
    notch:replaceElements(els)
    drawnW = nil
    return
  end
  local pts, T = shape(width, fillet)
  local cy = centerY(f, T)
  local x = side == "left" and f.x or (f.x + f.w - width)
  local newFrame = { x = x, y = math.floor(cy - T / 2), w = width, h = T }
  local growing = drawnW == nil or width >= drawnW
  if not growing then notch:frame(newFrame) end
  local els = {
    { id = "body", type = "segments", closed = true, coordinates = pts, action = "fill", fillColor = BLACK,
      trackMouseDown = true },
  }
  if width >= OPEN_W * 0.8 then
    buttons(els, side == "left" and (width / 2 - 1) or (width / 2 + 1), FILLET)
  end
  notch:replaceElements(els)
  if growing then notch:frame(newFrame) end
  drawnW = width
end

local function animateTo(w)
  target = w
  if anim then return end
  anim = hs.timer.doEvery(1 / 60, function()
    if mode ~= "docked" then return end
    local d = target - width
    if math.abs(d) <= 1 then
      width = target
      anim:stop(); anim = nil
    else
      local step = d * 0.3
      if step > 0 then step = math.max(1, math.floor(step)) else step = math.min(-1, math.ceil(step)) end
      width = width + step
    end
    draw()
  end)
end

-- 2行の黒い吹き出し（ボタンの内側の向きに出す）
local function showTip(line1, line2, cy)
  if mode ~= "docked" then return end
  local nf = notch:frame()
  local sf = screenFrame()
  local st1 = hs.styledtext.new(line1 or "", { font = { name = ".AppleSystemUIFontBold", size = 12 }, color = { white = 0.96 } })
  local st2 = hs.styledtext.new(line2 or "", { font = { size = 10.5 }, color = SUBTEXT })
  local sz1 = hs.drawing.getTextDrawingSize(st1)
  local sz2 = hs.drawing.getTextDrawingSize(st2)
  local tw = math.max(sz1.w, sz2.w)
  local w = math.ceil(tw) + 24
  local h = (line2 and #line2 > 0) and 46 or 30
  local onLeft = side == "left"
  local ty = clamp(nf.y + cy - h / 2, sf.y + 28, sf.y + sf.h - h - 8)
  local arrowY = clamp(nf.y + cy - ty, 12, h - 12)
  tip:frame({ x = onLeft and (nf.x + nf.w + 4) or (nf.x - w - 10), y = ty, w = w + 6, h = h })
  local bx = onLeft and 6 or 0
  local tri = onLeft
    and { { x = 7, y = arrowY - 6 }, { x = 0, y = arrowY }, { x = 7, y = arrowY + 6 } }
    or { { x = w - 1, y = arrowY - 6 }, { x = w + 6, y = arrowY }, { x = w - 1, y = arrowY + 6 } }
  local els = {
    { type = "rectangle", frame = { x = bx, y = 0, w = w, h = h }, roundedRectRadii = { xRadius = 9, yRadius = 9 },
      action = "fill", fillColor = BLACK },
    { type = "segments", closed = true, action = "fill", fillColor = BLACK, coordinates = tri },
  }
  if line2 and #line2 > 0 then
    table.insert(els, { type = "text", text = st1, frame = { x = bx + 12, y = 7, w = sz1.w + 6, h = sz1.h + 2 } })
    table.insert(els, { type = "text", text = st2, frame = { x = bx + 12, y = 25, w = sz2.w + 6, h = sz2.h + 2 } })
  else
    table.insert(els, { type = "text", text = st1, frame = { x = bx + 12, y = (h - sz1.h) / 2, w = sz1.w + 6, h = sz1.h + 2 } })
  end
  tip:replaceElements(els)
  tip:show()
end

local function showTipForId(id)
  if id == "gear" then
    showTip(L("表示するものを選ぶ", "Choose what to show"), L("足す・消す・並べ替え（右クリックでも開く）", "Add, remove, reorder (or right-click)"), FILLET + H - 14)
    return
  end
  local cy, it = itemCy(id)
  if not it then return end
  local v = activeView(it)
  showTip(v.tip1, v.tip2, cy)
end

local closeTimer = nil
local menuOpen = false
local function wantOpen() return hovering or menuOpen or hs.timer.secondsSinceEpoch() < pinnedUntil end
local function settle()
  if closeTimer then closeTimer:stop(); closeTimer = nil end
  if mode ~= "docked" then return end
  if wantOpen() then
    animateTo(OPEN_W)
  else
    closeTimer = hs.timer.doAfter(1.0, function()
      closeTimer = nil
      if not wantOpen() and mode == "docked" then tip:hide(); activeHoverId = nil; animateTo(REST_W) end
    end)
  end
end

---------------------------------------------------------------- 非同期データ更新
local fetchTask = nil
local fetchWatchdog = nil
local pendingForce = false
local pendingRefreshPlan = false
local setMotionRunning
local prefs -- 下で初期化（非表示AIを --skip で渡すために前方宣言）
local function hiddenSkipArg()
  if type(prefs) ~= "table" or type(prefs.hidden) ~= "table" then return nil end
  local list = {}
  for k, v in pairs(prefs.hidden) do
    if v == true and type(k) == "string" and not k:match("^custom:") then
      table.insert(list, k)
    end
  end
  if #list == 0 then return nil end
  table.sort(list)
  return table.concat(list, ",")
end

local function clearFetchWatchdog()
  if fetchWatchdog then fetchWatchdog:stop(); fetchWatchdog = nil end
end

local function refresh(force, refreshPlan)
  if fetchTask then
    -- 裏更新の実行中に手動更新・再表示・プラン変更が来たときは取りこぼさず直後に1回だけ流し直す
    if force then pendingForce = true end
    if refreshPlan then pendingRefreshPlan = true end
    return
  end
  local now = hs.timer.secondsSinceEpoch()
  if not force and (now - lastFetch) < 60 then return end
  loading = true
  if setMotionRunning then setMotionRunning(true) end
  if mode == "docked" and width > REST_W + 1 then draw() end
  local args = PYTHON_BIN == "/usr/bin/env" and { "python3", COLLECT, "--lang", LANG } or { COLLECT, "--lang", LANG }
  if refreshPlan then
    table.insert(args, "--refresh-plan")
  else
    local sk = hiddenSkipArg()
    if sk then
      table.insert(args, "--skip")
      table.insert(args, sk)
    end
  end
  local function flushPending()
    if pendingForce or pendingRefreshPlan then
      local pf, prp = pendingForce, pendingRefreshPlan
      pendingForce = false
      pendingRefreshPlan = false
      hs.timer.doAfter(0.1, function() refresh(pf, prp) end)
    end
  end
  local thisTask = nil
  thisTask = hs.task.new(PYTHON_BIN, function(code, out)
    if fetchTask ~= thisTask then return end
    clearFetchWatchdog()
    fetchTask = nil
    loading = false
    if setMotionRunning then setMotionRunning(false) end
    lastFetch = hs.timer.secondsSinceEpoch()
    if code == 0 and out and #out > 0 then
      local ok, data = pcall(hs.json.decode, out)
      if ok and type(data) == "table" and type(data.items) == "table" and #data.items > 0 then
        rawItems = data.items
        if type(data.recommended_slot) == "string" then
          recommendedSlot = data.recommended_slot
          if not userPinnedSlot then
            globalSlot = recommendedSlot
          end
        end
        applyPrefs()
      end
    end
    draw()
    if activeHoverId and mode == "docked" and width >= OPEN_W * 0.8 then
      showTipForId(activeHoverId)
    end
    flushPending()
  end, args)
  fetchTask = thisTask
  if not fetchTask:start() then
    fetchTask = nil
    loading = false
    if setMotionRunning then setMotionRunning(false) end
    flushPending()
    return
  end
  -- 集計がハングして二度と更新されなくなる事故を防ぐため 35 秒で打ち切る
  clearFetchWatchdog()
  fetchWatchdog = hs.timer.doAfter(35, function()
    fetchWatchdog = nil
    if fetchTask == thisTask then
      pcall(function() thisTask:terminate() end)
      fetchTask = nil
      loading = false
      if setMotionRunning then setMotionRunning(false) end
      lastFetch = hs.timer.secondsSinceEpoch()
      draw()
      flushPending()
    end
  end)
end

---------------------------------------------------------------- つまむ・運ぶ・吸い寄せる
local press = nil
local spring = nil
local growTimer = nil
local moveFloat

local function dockedCenter(f, s)
  local T = H + 2 * FILLET
  local cx = s == "left" and (f.x + OPEN_W / 2) or (f.x + f.w - OPEN_W / 2)
  return cx, centerY(f, T)
end

local function snap()
  local scr = screenByPoint(float.x, float.y)
  savedScreenUUID = scr:getUUID()
  hs.settings.set("aiusage.screen", savedScreenUUID)
  local f = scr:fullFrame()
  cachedScreenFrame = f
  side = (float.x < f.x + f.w / 2) and "left" or "right"
  yfrac = clamp((float.y - f.y) / f.h, 0.08, 0.92)
  hs.settings.set("aiusage.side", side)
  hs.settings.set("aiusage.yfrac", yfrac)
  local tx, ty = dockedCenter(f, side)
  if spring then spring:stop() end
  spring = hs.timer.doEvery(1 / 60, function()
    float.vx = (float.vx + (tx - float.x) * 0.11) * 0.74
    float.vy = (float.vy + (ty - float.y) * 0.11) * 0.74
    float.x = float.x + float.vx
    float.y = float.y + float.vy
    local sp = math.sqrt(float.vx ^ 2 + float.vy ^ 2)
    local along = sp > 0.01 and math.abs(float.vx) / sp or 0
    local s = clamp(sp / 45, 0, 0.3)
    float.sx = 1 + s * along - s * 0.5 * (1 - along)
    float.sy = 1 + s * (1 - along) - s * 0.5 * along
    if math.abs(tx - float.x) < 0.8 and math.abs(ty - float.y) < 0.8 and sp < 0.8 then
      spring:stop(); spring = nil
      mode = "docked"; width = OPEN_W; drawnW = nil; fillet = 0
      if growTimer then growTimer:stop(); growTimer = nil end
      growTimer = hs.timer.doEvery(1 / 60, function()
        if mode ~= "docked" then
          if growTimer then growTimer:stop(); growTimer = nil end
          return
        end
        fillet = math.min(FILLET, fillet + 1.2)
        draw()
        if fillet >= FILLET then growTimer:stop(); growTimer = nil end
      end)
      draw()
      hovering = false
      settle()
      return
    end
    moveFloat()
  end)
end

local function beginDrag()
  press.dragging = true
  if closeTimer then closeTimer:stop(); closeTimer = nil end
  if anim then anim:stop(); anim = nil end
  if spring then spring:stop(); spring = nil end
  if growTimer then growTimer:stop(); growTimer = nil end
  tip:hide(); activeHoverId = nil
  mode = "floating"
  float.x, float.y = press.cx, press.cy
  float.vx, float.vy = 0, 0
  float.sx, float.sy = 1.08, 1.08
  press.offX, press.offY = press.x0 - press.cx, press.y0 - press.cy
  draw()
end

moveFloat = function()
  local cw, ch = OPEN_W + 2 * PAD, H + 8 + 2 * PAD
  notch:topLeft({ x = math.floor(float.x - cw / 2), y = math.floor(float.y - ch / 2) })
  local w, h = OPEN_W * float.sx, (H + 8) * float.sy
  notch[1].frame = { x = (cw - w) / 2, y = (ch - h) / 2, w = w, h = h }
end


---------------------------------------------------------------- 表示するものを選ぶ（出す・出さない・時間の幅・並べ替え・自分の項目）
-- 選んだ内容はこの Mac の Hammerspoon の設定（aiusage.prefs）に残る。自分の項目だけは config.json の "custom" に書く
local PREF_KEY = "aiusage.prefs"
local function blankPrefs() return { hidden = {}, shown = {}, hiddenViews = {}, order = {} } end
-- plist 経由で空テーブル同士が同一参照になり hidden の書き込みが hiddenViews へ漏れる事故を防ぐため、
-- 毎回すべてのサブテーブルを独立した新テーブルへ分離・型検証する。
local function normalizePrefs(raw)
  local out = blankPrefs()
  if type(raw) ~= "table" then return out end
  if type(raw.hidden) == "table" then
    for k, v in pairs(raw.hidden) do
      if type(k) == "string" and v == true then out.hidden[k] = true end
    end
  end
  if type(raw.shown) == "table" then
    for k, v in pairs(raw.shown) do
      if type(k) == "string" and v == true and not out.hidden[k] then out.shown[k] = true end
    end
  end
  if type(raw.hiddenViews) == "table" then
    for k, v in pairs(raw.hiddenViews) do
      if type(k) == "string" and type(v) == "table" then
        local sub = {}
        for vk, fv in pairs(v) do
          if type(vk) == "string" and fv == true then sub[vk] = true end
        end
        if next(sub) ~= nil then out.hiddenViews[k] = sub end
      end
    end
  end
  if type(raw.order) == "table" then
    local seen = {}
    for _, v in ipairs(raw.order) do
      if type(v) == "string" and not seen[v] then
        seen[v] = true
        table.insert(out.order, v)
      end
    end
  end
  return out
end
prefs = normalizePrefs(hs.settings.get(PREF_KEY))
local function savePrefs()
  prefs = normalizePrefs(prefs)
  -- plist 直列化で空テーブル同士が共有オブジェクトになるのを防ぐため JSON 文字列で安全に永続化する
  hs.settings.set(PREF_KEY, hs.json.encode(prefs))
end
do
  local stored = hs.settings.get(PREF_KEY)
  if type(stored) == "string" then
    local ok, dec = pcall(hs.json.decode, stored)
    prefs = normalizePrefs(ok and dec or nil)
  else
    prefs = normalizePrefs(stored)
  end
end

local function orderIndex(id)
  for i, v in ipairs(prefs.order) do if v == id then return i end end
  return nil
end
local function isVisible(it)
  return (it.present ~= false or prefs.shown[it.id] == true) and prefs.hidden[it.id] ~= true
end
local function sortedAll()
  local all = {}
  for i, it in ipairs(rawItems or {}) do all[#all + 1] = { it = it, pos = i } end
  table.sort(all, function(a, b)
    return (orderIndex(a.it.id) or (1000 + a.pos)) < (orderIndex(b.it.id) or (1000 + b.pos))
  end)
  return all
end

applyPrefs = function()
  if not rawItems then return end
  local list = {}
  for _, e in ipairs(sortedAll()) do
    local it = e.it
    if isVisible(it) then
      local hv = type(prefs.hiddenViews[it.id]) == "table" and prefs.hiddenViews[it.id] or {}
      local vs = {}
      for _, v in ipairs(it.views or {}) do
        if hv[v.key] ~= true then table.insert(vs, v) end
      end
      if #vs == 0 and it.views and it.views[1] then vs = { it.views[1] } end
      local copy = {}
      for k, v in pairs(it) do copy[k] = v end
      copy.views = vs
      table.insert(list, copy)
    end
  end
  if #list == 0 then
    list = { { id = "none", label = L("なし", "None"), views = { { key = "none", sub = "", mode = "percent", center = "--",
      status = "none", tip1 = L("表示するものがありません", "Nothing to show"), tip2 = L("下の ••• から選んでください", "Pick items from ••• below") } } } }
  end
  items = list
  COUNT = #items
  H = calcH(COUNT)
end

local function readConfigFile()
  CONFIG_PATH = resolveConfigPath()
  local f = io.open(CONFIG_PATH, "r") or io.open(BASE .. "/config.json", "r") or io.open(BASE .. "/config.example.json", "r")
  if not f then return {} end
  local body = f:read("*a"); f:close()
  local ok, c = pcall(hs.json.decode, body)
  return (ok and type(c) == "table") and c or {}
end
local function writeConfigFile(c)
  CONFIG_PATH = resolveConfigPath()
  if type(c.hide) == "table" and next(c.hide) == nil then c.hide = nil end
  hs.json.write(c, CONFIG_PATH, true, true)
end

local function addCustom()
  hs.focus()
  local next1 = L("次へ", "Next")
  local b1, name = hs.dialog.textPrompt(L("自分の項目を足す（1/2）", "Add your own item (1/2)"),
    L("丸の下に出す名前（短く。例: Cursor）", "Name shown under the ring (short, e.g. Cursor)"), "", next1, L("やめる", "Cancel"))
  if b1 ~= next1 or not name or name == "" then return end
  local add = L("足す", "Add")
  local b2, cmd = hs.dialog.textPrompt(L("自分の項目を足す（2/2）", "Add your own item (2/2)"),
    L("数字を出すコマンド。残り%の数字か、JSON を出してください（くわしくは説明書）。例: echo 42",
      "A shell command that prints the remaining % as a number, or JSON (see README). Example: echo 42"),
    "echo 42", add, L("やめる", "Cancel"))
  if b2 ~= add or not cmd or cmd == "" then return end
  local c = readConfigFile()
  if type(c.custom) ~= "table" then c.custom = {} end
  table.insert(c.custom, { label = name, command = cmd })
  writeConfigFile(c)
  refresh(true)
end

local function removeCustom(it)
  local c = readConfigFile()
  local keep = {}
  for _, x in ipairs(type(c.custom) == "table" and c.custom or {}) do
    if x.label ~= it.label then table.insert(keep, x) end
  end
  c.custom = keep
  writeConfigFile(c)
  prefs.hidden[it.id] = nil; prefs.hiddenViews[it.id] = nil
  savePrefs()
  refresh(true)
end

local menuBar = nil
local function openMenu()
  local m = {}
  local function changed() savePrefs(); applyPrefs(); draw() end
  if not rawItems then
    refresh(true)
    table.insert(m, { title = L("読み込み中…", "Loading…"), disabled = true })
  else
    local all = sortedAll()
    local ids = {}
    for _, e in ipairs(all) do ids[#ids + 1] = e.it.id end
    local function move(id, d)
      local i = nil
      for k, v in ipairs(ids) do if v == id then i = k end end
      if not i or not ids[i + d] then return end
      ids[i], ids[i + d] = ids[i + d], ids[i]
      prefs.order = ids
      changed()
    end
    table.insert(m, { title = L("表示するもの", "Show"), disabled = true })
    for idx, e in ipairs(all) do
      local it = e.it
      local visible = isVisible(it)
      local sub = {
        { title = L("表示する", "Show"), checked = visible, fn = function()
          if visible then
            prefs.hidden[it.id] = true; prefs.shown[it.id] = nil
            changed()
          else
            prefs.hidden[it.id] = nil
            if it.present == false then prefs.shown[it.id] = true end
            changed()
            -- 非表示中にスキップしていた公式残量をすぐ取り直す
            refresh(true)
          end
        end },
      }
      if type(it.views) == "table" and #it.views > 1 then
        table.insert(sub, { title = "-" })
        table.insert(sub, { title = L("出す時間の幅（押すと切り替わる順）", "Views (cycled by clicking)"), disabled = true })
        local hv = type(prefs.hiddenViews[it.id]) == "table" and prefs.hiddenViews[it.id] or {}
        for _, v in ipairs(it.views) do
          local on = hv[v.key] ~= true
          table.insert(sub, { title = "   " .. ((v.sub and v.sub ~= "") and v.sub or v.key), checked = on, fn = function()
            if type(prefs.hiddenViews[it.id]) ~= "table" then prefs.hiddenViews[it.id] = {} end
            prefs.hiddenViews[it.id][v.key] = on and true or nil
            viewOverride[it.id] = nil
            changed()
          end })
        end
      end
      if it.id == "claude" or it.id == "codex" then
        table.insert(sub, { title = "-" })
        local pl = tostring(it.plan_label or L("自動判定", "Auto"))
        table.insert(sub, { title = L("プラン: " .. pl .. "（自動追従）", "Plan: " .. pl .. " (auto)"), disabled = true })
        table.insert(sub, { title = L("プラン変更を今すぐ再確認", "Re-check plan now"), fn = function() refresh(true, true) end })
      end
      if it.id == "opencode" then
        local curCfg = readConfigFile()
        local curOc = tostring(curCfg.opencode_plan or "go"):lower()
        local function setOcPlan(val)
          local c = readConfigFile()
          c.opencode_plan = val
          c.opencode_5h_usd = nil
          c.opencode_week_usd = nil
          c.opencode_month_usd = nil
          writeConfigFile(c)
          refresh(true, true)
        end
        table.insert(sub, { title = "-" })
        table.insert(sub, { title = L("プラン（上限の基準）", "Plan (cap baseline)"), disabled = true })
        local ocOpts = {
          { key = "go",    title = "   Go ($7 / $17.5 / $35)" },
          { key = "go_2x", title = "   Go 2x ($14 / $35 / $70)" },
          { key = "pro",   title = "   Pro ($25 / $75 / $150)" },
        }
        for _, opt in ipairs(ocOpts) do
          table.insert(sub, {
            title = opt.title,
            checked = (curOc == opt.key) or (opt.key == "go" and curOc == ""),
            fn = function() setOcPlan(opt.key) end,
          })
        end
      end
      if it.id == "gemini" then
        local curCfg = readConfigFile()
        local curPlan = tostring(curCfg.gemini_plan or "auto"):lower()
        local detectedLabel = tostring(it.plan_label or "Pro")
        local function setPlan(val)
          local c = readConfigFile()
          c.gemini_plan = val
          c.gemini_5h_usd = nil
          c.gemini_week_usd = nil
          c.gemini_month_usd = nil
          writeConfigFile(c)
          refresh(true, true)
        end
        table.insert(sub, { title = "-" })
        table.insert(sub, { title = L("プラン（目安の基準）", "Plan (cap baseline)"), disabled = true })
        local planOpts = {
          { key = "auto",  title = L("   自動判定（いま: " .. detectedLabel .. "）", "   Auto (now: " .. detectedLabel .. ")") },
          { key = "free",  title = "   Google AI Free" },
          { key = "plus",  title = "   Google AI Plus" },
          { key = "pro",   title = "   Google AI Pro" },
          { key = "ultra", title = "   Google AI Ultra" },
        }
        for _, opt in ipairs(planOpts) do
          table.insert(sub, {
            title = opt.title,
            checked = (curPlan == opt.key) or (opt.key == "auto" and curPlan == ""),
            fn = function() setPlan(opt.key) end,
          })
        end
      end
      table.insert(sub, { title = "-" })
      table.insert(sub, { title = L("上へ", "Move up"), disabled = idx == 1, fn = function() move(it.id, -1) end })
      table.insert(sub, { title = L("下へ", "Move down"), disabled = idx == #all, fn = function() move(it.id, 1) end })
      if it.custom then
        table.insert(sub, { title = "-" })
        table.insert(sub, { title = L("この項目を消す", "Remove this item"), fn = function() removeCustom(it) end })
      end
      local suffix = (it.present == false) and L("（この Mac に無い）", " (not found on this Mac)") or ""
      local name = it.label .. suffix
      table.insert(m, { title = name, checked = visible, menu = sub })
    end
  end
  table.insert(m, { title = "-" })
  table.insert(m, { title = L("自分の項目を足す…", "Add your own item…"), fn = function() hs.timer.doAfter(0.1, addCustom) end })
  table.insert(m, { title = L("設定ファイルを開く", "Open config.json"), fn = function()
    CONFIG_PATH = resolveConfigPath()
    if not io.open(CONFIG_PATH, "r") then writeConfigFile(readConfigFile()) end
    hs.task.new("/usr/bin/open", nil, { "-t", CONFIG_PATH }):start()
  end })
  table.insert(m, { title = L("表示を最初に戻す", "Reset what is shown"), fn = function()
    prefs = blankPrefs()
    hs.settings.clear("aiusage.slot")
    userPinnedSlot = false
    globalSlot = recommendedSlot or "week"
    globalStep = 1
    viewOverride = {}
    changed()
    refresh(true)
  end })
  table.insert(m, { title = L("今すぐ新しくする（プランも再確認）", "Refresh now (re-check plans)"), fn = function() refresh(true, true) end })
  menuBar = menuBar or hs.menubar.new(false)
  menuBar:setMenu(m)
  local nf = notch:frame()
  local sf = screenFrame()
  -- 右端なら出っぱりの左に、左端なら右に開く（画面端からはみ出ないようクランプ）
  local px = side == "left" and (nf.x + nf.w + 6) or (nf.x - 246)
  px = clamp(px, sf.x + 8, sf.x + sf.w - 250)
  local py = clamp(nf.y + 24, sf.y + 32, sf.y + sf.h - 40)
  local pt = { x = px, y = py }
  tip:hide()
  menuOpen = true
  if closeTimer then closeTimer:stop(); closeTimer = nil end
  local ok, err = pcall(function() menuBar:popupMenu(pt) end)
  if not ok then
    hs.printf("AIUsageNotch openMenu error: %s", tostring(err))
  end
  menuOpen = false
  settle()
end

-- クリック: すべてのAIの時間軸を一斉に次へ切替（5時間 → 週間 → 月間 → その他）。shift+クリックでそのAIだけ個別切替。option+クリックで今すぐ最新値に更新。「•••」か ctrl+クリックで設定
local function click(id)
  if not id or id == "body" then return end
  local mods = hs.eventtap.checkKeyboardModifiers()
  if id == "gear" or mods.ctrl then
    hs.timer.doAfter(0, openMenu)
    return
  end
  if mods.alt then
    refresh(true, true)
    return
  end
  local _, it = itemCy(id)
  if mods.shift then
    if not it or type(it.views) ~= "table" or #it.views <= 1 then
      refresh(true)
      return
    end
    local curIdx = viewOverride[id]
    if not curIdx then
      local curV = activeView(it)
      for i, v in ipairs(it.views) do if v == curV then curIdx = i; break end end
    end
    viewOverride[id] = ((curIdx or 1) % #it.views) + 1
  else
    viewOverride = {}
    local slots = availableSlots()
    if #slots > 1 then
      local curPos = 1
      for i, s in ipairs(slots) do if s == globalSlot then curPos = i; break end end
      globalSlot = slots[(curPos % #slots) + 1]
      userPinnedSlot = true
      hs.settings.set("aiusage.slot", globalSlot)
      globalStep = globalStep + 1
    elseif it and type(it.views) == "table" and #it.views > 1 then
      globalStep = globalStep + 1
    else
      refresh(true)
      return
    end
  end
  draw()
  if mode == "docked" and width >= OPEN_W * 0.8 then
    activeHoverId = id
    showTipForId(id)
  end
end

local function onPress(id)
  if press and press.timer then press.timer:stop() end
  local m = hs.mouse.absolutePosition()
  local nf = notch:frame()
  press = { id = id, t0 = hs.timer.secondsSinceEpoch(), x0 = m.x, y0 = m.y, dragging = false }
  if mode == "docked" then
    press.cx = side == "left" and (nf.x + OPEN_W / 2) or (nf.x + nf.w - OPEN_W / 2)
    press.cy = nf.y + nf.h / 2
  else
    press.cx, press.cy = float.x, float.y
  end
  press.timer = hs.timer.doEvery(1 / 60, function()
    local p = press
    if not p then return end
    local held = hs.eventtap.checkMouseButtons().left
    local m2 = hs.mouse.absolutePosition()
    local moved = math.abs(m2.x - p.x0) + math.abs(m2.y - p.y0)
    if not held then
      p.timer:stop(); press = nil
      if p.dragging then
        snap()
      elseif p.id == "gear" or (hs.timer.secondsSinceEpoch() - p.t0 < 0.5) then
        click(p.id)
      end
      return
    end
    if not p.dragging then
      if p.id == "gear" then
        -- ••• はクリック優先（わずかな手のブレや少し長めの押しでドラッグに吸われない）
        if moved >= 14 then beginDrag() end
      elseif moved >= 5 or hs.timer.secondsSinceEpoch() - p.t0 >= 0.25 then
        beginDrag()
      end
    end
    if p.dragging then
      local nx, ny = m2.x - p.offX, m2.y - p.offY
      float.vx = float.vx * 0.5 + (nx - float.x) * 0.5
      float.vy = float.vy * 0.5 + (ny - float.y) * 0.5
      float.x, float.y = nx, ny
      local sp = math.sqrt(float.vx ^ 2 + float.vy ^ 2)
      local along = sp > 0.01 and math.abs(float.vx) / sp or 0
      local s = clamp(sp / 40, 0, 0.3)
      float.sx = 1.04 + s * along - s * 0.5 * (1 - along)
      float.sy = 1.04 + s * (1 - along) - s * 0.5 * along
      moveFloat()
    end
  end)
end

notch:level(hs.canvas.windowLevels.overlay)
notch:behavior({ "canJoinAllSpaces", "stationary", "fullScreenAuxiliary" })
notch:clickActivating(false)
notch:canvasMouseEvents(false, false, true, false)
tip:level(hs.canvas.windowLevels.overlay)
tip:behavior({ "canJoinAllSpaces", "stationary", "fullScreenAuxiliary" })
tip:clickActivating(false)

notch:mouseCallback(function(_, msg, id)
  if id == "_canvas_" then
    if mode ~= "docked" then return end
    if msg == "mouseEnter" then
      hovering = true
      refresh(false)
      settle()
    elseif msg == "mouseExit" then
      -- ここでは閉じない。閉じるかは端の見張りが広いゆとりで決める
      activeHoverId = nil
      tip:hide()
    end
    return
  end
  if msg == "mouseDown" then
    onPress(id)
  elseif msg == "mouseEnter" and not press then
    activeHoverId = id
    showTipForId(id)
  elseif msg == "mouseExit" then
    if activeHoverId == id then activeHoverId = nil end
    tip:hide()
  end
end)

-- アニメーション用タイマーは読み込み中だけ動かし、普段は完全に止めて CPU 負荷を抑える
local motion = nil
setMotionRunning = function(on)
  if on then
    if not motion then
      motion = hs.timer.doEvery(1 / 12, function()
        if not loading then
          motion:stop(); motion = nil
          return
        end
        pulse = pulse + 0.45
        if mode == "docked" and width > REST_W + 1 then draw() end
      end)
    end
  elseif motion then
    motion:stop(); motion = nil
  end
end

-- 2画面連結の「境目の端」に置かれているかを判定（通過するだけで誤って開くのを防ぐ）
local function isSharedEdge(f, s)
  local screens = hs.screen.allScreens()
  if #screens <= 1 then return false end
  local edgeX = (s == "left") and f.x or (f.x + f.w)
  for _, scr in ipairs(screens) do
    local sf = scr:fullFrame()
    if sf.x ~= f.x or sf.y ~= f.y or sf.w ~= f.w or sf.h ~= f.h then
      local overlapY = math.min(f.y + f.h, sf.y + sf.h) - math.max(f.y, sf.y)
      if overlapY > 0 then
        if s == "left" and math.abs((sf.x + sf.w) - edgeX) <= 4 then return true end
        if s == "right" and math.abs(sf.x - edgeX) <= 4 then return true end
      end
    end
  end
  return false
end

-- 普段のCPU消費を抑えるため 0.15秒間隔＋マウス静止時は早期リターン＋画面サイズをキャッシュ
local lastMx, lastMy = nil, nil
local edgeDwellSince = nil
local edgeWatch = hs.timer.doEvery(0.15, function()
  if mode ~= "docked" or press or menuOpen then return end
  local m = hs.mouse.absolutePosition()
  if not hovering and not edgeDwellSince and m.x == lastMx and m.y == lastMy then return end
  lastMx, lastMy = m.x, m.y
  local f = screenFrame()
  if hovering then
    edgeDwellSince = nil
    -- 外かどうかは「開ききった形」＋内側に広いゆとりで見る。開く途中の細い形で見ると、
    -- ボタンへ指を動かす途中で外と見て閉じていた（2026-11-19 オーナー「押そうとしたら引っ込むのが早すぎる」）
    local nf = notch:frame()
    local outX
    if side == "left" then
      outX = m.x < f.x - 4 or m.x > f.x + OPEN_W + 36
    else
      outX = m.x < f.x + f.w - OPEN_W - 36 or m.x > f.x + f.w + 4
    end
    if outX or m.y < nf.y - 24 or m.y > nf.y + nf.h + 24 then
      hovering = false
      activeHoverId = nil
      tip:hide()
      settle()
    end
    return
  end
  local T = H + 2 * FILLET
  local cy = centerY(f, T)
  if math.abs(m.y - cy) > T / 2 then
    edgeDwellSince = nil
    return
  end
  local near = side == "left" and (m.x >= f.x and m.x <= f.x + 6) or (m.x <= f.x + f.w and m.x >= f.x + f.w - 6)
  if not near then
    edgeDwellSince = nil
    return
  end
  -- 2画面の境目では 0.22 秒ほど留まったときだけ開く（隣の画面へ通過するだけの誤反応を防ぐ）
  if isSharedEdge(f, side) then
    local now = hs.timer.secondsSinceEpoch()
    if not edgeDwellSince then
      edgeDwellSince = now
      return
    end
    if (now - edgeDwellSince) < 0.22 then return end
  end
  edgeDwellSince = nil
  hovering = true
  refresh(false)
  settle()
end)

local screenWatch = hs.screen.watcher.new(function()
  cachedScreenFrame = nil
  if mode == "docked" then draw() end
end):start()
local wakeTimer = nil
local wakeWatch = hs.caffeinate.watcher.new(function(ev)
  if ev == hs.caffeinate.watcher.systemDidWake then
    -- スリープ復帰直後のネット復帰を少し待ってから再取得する
    if wakeTimer then wakeTimer:stop(); wakeTimer = nil end
    wakeTimer = hs.timer.doAfter(5, function()
      wakeTimer = nil
      refresh(true)
    end)
  end
end):start()
local autoRefresh = hs.timer.doEvery(REFRESH_SEC, function() refresh(true) end)

local pinTimer = nil
local function peek(sec)
  local now = hs.timer.secondsSinceEpoch()
  if pinnedUntil > now then
    pinnedUntil = 0
    if pinTimer then pinTimer:stop(); pinTimer = nil end
    settle()
    return
  end
  pinnedUntil = now + (sec or 5)
  refresh(false)
  settle()
  if pinTimer then pinTimer:stop() end
  pinTimer = hs.timer.doAfter(sec or 5, function()
    pinTimer = nil
    settle()
  end)
end

hs.hotkey.bind({ "ctrl", "alt", "cmd" }, "U", function() peek(5) end)
local rightTap = hs.eventtap.new({ hs.eventtap.event.types.rightMouseDown }, function(e)
  if mode ~= "docked" or width < OPEN_W * 0.8 then return false end
  local p = e:location()
  local nf = notch:frame()
  if p.x >= nf.x and p.x <= nf.x + nf.w and p.y >= nf.y and p.y <= nf.y + nf.h then
    hs.timer.doAfter(0, openMenu)
    return true
  end
  return false
end):start()
hs.urlevent.bind("ai-usage-refresh", function() refresh(true) end)
hs.urlevent.bind("ai-usage-peek", function(_, params) peek(tonumber(params and params.sec) or 5) end)

draw()
notch:show()
refresh(true)

M.refresh = function() refresh(true) end
M.peek = peek
M.cycle = click
M.slot = function() return globalSlot end
M.setSlot = function(s) globalSlot = s; userPinnedSlot = true; hs.settings.set("aiusage.slot", s); viewOverride = {}; draw() end
M.items = function() return items end
M.frame = function() return notch:frame() end
M.debugShowTip = showTipForId
M.openMenu = openMenu
M._keep = { notch, tip, edgeWatch, screenWatch, wakeWatch, autoRefresh, rightTap }
return M
