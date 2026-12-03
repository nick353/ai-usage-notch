import AppKit
import Foundation
import ServiceManagement

// MARK: - Data Models

struct UsageViewData: Decodable {
    let key: String
    let slot: String?
    let sub: String?
    let mode: String?
    let percent: Int?
    let used_percent: Double?
    let remaining_percent: Double?
    let center: String?
    let status: String?
    let tip1: String?
    let tip2: String?
    let stale: Bool?
}

struct UsageItemData: Decodable {
    let id: String
    let label: String
    let plan_label: String?
    let present: Bool?
    let sub_ended: Bool?
    let custom: Bool?
    let active: Bool?
    let active_sessions: Int?
    let views: [UsageViewData]
}

struct UsagePayload: Decodable {
    let updated_at: Int?
    let updated_str: String?
    let recommended_slot: String?
    let items: [UsageItemData]
}

// MARK: - Preferences & Localization

final class AppPrefs {
    private let d = UserDefaults.standard

    var side: String {
        get { d.string(forKey: "notch.side") == "left" ? "left" : "right" }
        set { d.set(newValue == "left" ? "left" : "right", forKey: "notch.side") }
    }

    var dockMode: String {
        get {
            let v = d.string(forKey: "notch.dockMode") ?? "auto"
            return ["auto", "top", "right", "left"].contains(v) ? v : "auto"
        }
        set { d.set(newValue, forKey: "notch.dockMode") }
    }

    var yFrac: CGFloat {
        get {
            let v = d.double(forKey: "notch.yfrac")
            return v > 0.05 && v < 0.95 ? CGFloat(v) : 0.68
        }
        set { d.set(Double(min(max(newValue, 0.12), 0.88)), forKey: "notch.yfrac") }
    }

    var slot: String {
        get {
            let s = d.string(forKey: "notch.slot") ?? "week"
            return ["5h", "week", "extra"].contains(s) ? s : "week"
        }
        set { d.set(newValue, forKey: "notch.slot") }
    }

    var userPinnedSlot: Bool {
        get { d.bool(forKey: "notch.slotPinned") }
        set { d.set(newValue, forKey: "notch.slotPinned") }
    }

    var hiddenIds: Set<String> {
        get { Set(d.stringArray(forKey: "notch.hidden") ?? []) }
        set { d.set(Array(newValue), forKey: "notch.hidden") }
    }

    var forceShownIds: Set<String> {
        get { Set(d.stringArray(forKey: "notch.shown") ?? []) }
        set { d.set(Array(newValue), forKey: "notch.shown") }
    }

    var showMenuBarIcon: Bool {
        get { d.object(forKey: "notch.menuBarIcon") == nil ? true : d.bool(forKey: "notch.menuBarIcon") }
        set { d.set(newValue, forKey: "notch.menuBarIcon") }
    }
}

private let isJapanese: Bool = {
    (Locale.preferredLanguages.first ?? "en").hasPrefix("ja")
}()

private func L(_ ja: String, _ en: String) -> String {
    isJapanese ? ja : en
}

// MARK: - Colors

private enum Palette {
    static let bg = NSColor(calibratedRed: 0.04, green: 0.04, blue: 0.05, alpha: 0.98)
    static let tipBg = NSColor(calibratedRed: 0.06, green: 0.06, blue: 0.08, alpha: 0.96)
    static let tipBorder = NSColor(calibratedWhite: 1.0, alpha: 0.14)
    static let dimRing = NSColor(calibratedWhite: 0.28, alpha: 1.0)
    static let name = NSColor(calibratedWhite: 0.82, alpha: 1.0)
    static let sub = NSColor(calibratedWhite: 0.52, alpha: 1.0)
    static let white = NSColor(calibratedWhite: 0.95, alpha: 1.0)
    static let gray = NSColor(calibratedWhite: 0.62, alpha: 1.0)
    static let red = NSColor(calibratedRed: 0.96, green: 0.23, blue: 0.21, alpha: 1.0)
    static let amber = NSColor(calibratedRed: 0.96, green: 0.68, blue: 0.20, alpha: 1.0)
    static let green = NSColor(calibratedRed: 0.36, green: 0.80, blue: 0.45, alpha: 1.0)
    static let blue = NSColor(calibratedRed: 0.38, green: 0.68, blue: 0.98, alpha: 1.0)

    static func forStatus(_ st: String?) -> NSColor {
        switch st {
        case "danger": return red
        case "warn": return amber
        case "ok": return green
        case "info": return blue
        default: return gray
        }
    }
}

// MARK: - Tooltip Panel

final class TooltipPanel: NSPanel {
    private let label1 = NSTextField(labelWithString: "")
    private let label2 = NSTextField(labelWithString: "")

    init() {
        super.init(
            contentRect: NSRect(x: 0, y: 0, width: 220, height: 48),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        ignoresMouseEvents = true
        level = .statusBar
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]

        let box = NSView(frame: NSRect(x: 0, y: 0, width: 220, height: 48))
        box.wantsLayer = true
        box.layer?.backgroundColor = Palette.tipBg.cgColor
        box.layer?.cornerRadius = 10
        box.layer?.borderColor = Palette.tipBorder.cgColor
        box.layer?.borderWidth = 1

        label1.font = NSFont.systemFont(ofSize: 11.5, weight: .semibold)
        label1.textColor = Palette.white
        label1.lineBreakMode = .byTruncatingTail

        label2.font = NSFont.systemFont(ofSize: 10.5, weight: .regular)
        label2.textColor = Palette.gray
        label2.lineBreakMode = .byTruncatingTail

        box.addSubview(label1)
        box.addSubview(label2)
        contentView = box
    }

    func show(tip1: String, tip2: String, anchorRect: NSRect, side: String, screenFrame: NSRect) {
        label1.stringValue = tip1
        label2.stringValue = tip2

        let f1 = NSFont.systemFont(ofSize: 11.5, weight: .semibold)
        let f2 = NSFont.systemFont(ofSize: 10.5, weight: .regular)
        let w1 = (tip1 as NSString).size(withAttributes: [.font: f1]).width
        let w2 = (tip2 as NSString).size(withAttributes: [.font: f2]).width
        let w = min(max(ceil(max(w1, w2)) + 36, 150), 480)
        let h: CGFloat = tip2.isEmpty ? 30 : 48

        contentView?.frame = NSRect(x: 0, y: 0, width: w, height: h)
        if tip2.isEmpty {
            label1.frame = NSRect(x: 12, y: 7, width: w - 20, height: 16)
            label2.isHidden = true
        } else {
            label1.frame = NSRect(x: 12, y: 24, width: w - 20, height: 16)
            label2.frame = NSRect(x: 12, y: 8, width: w - 20, height: 14)
            label2.isHidden = false
        }

        let x: CGFloat
        var y: CGFloat
        if side == "top" {
            x = max(screenFrame.minX + 12, min(screenFrame.maxX - w - 12, anchorRect.midX - w / 2))
            y = anchorRect.minY - h - 8
        } else {
            x = (side == "left") ? (anchorRect.maxX + 8) : (anchorRect.minX - w - 8)
            y = anchorRect.midY - h / 2
        }
        y = max(screenFrame.minY + 12, min(screenFrame.maxY - h - 12, y))
        setFrame(NSRect(x: x, y: y, width: w, height: h), display: true)
        orderFrontRegardless()
    }
}

// MARK: - Notch Content View

final class UsageNotchView: NSView {
    static let openW: CGFloat = 60
    static let restW: CGFloat = 6
    static let openHTop: CGFloat = 72
    static let restHTop: CGFloat = 8
    static let fillet: CGFloat = 10
    static let step: CGFloat = 62
    static let gearH: CGFloat = 22

    var side: String = "right" // "right", "left", or "top"
    var currentW: CGFloat = UsageNotchView.restW // used as current extent (width on side, height on top)
    var items: [UsageItemData] = []
    var activeViewProvider: ((UsageItemData) -> UsageViewData)?
    var hoveredIndex: Int? = nil
    var loading: Bool = false
    var pulsePhase: CGFloat = 0

    var onItemClick: ((Int, NSEvent.ModifierFlags) -> Void)?
    var onGearClick: (() -> Void)?
    var onHoverIndex: ((Int?) -> Void)?
    var onDragDelta: ((NSPoint) -> Void)?
    var onDragEnd: ((NSPoint) -> Void)?
    var onRightClick: (() -> Void)?

    private var mouseDownPoint: NSPoint?
    private var mouseDownOnGear = false
    private var dragging = false

    override var isFlipped: Bool { true }

    static func bodyHeight(for count: Int) -> CGFloat {
        let n = max(1, count)
        return 26 + step * CGFloat(n - 1) + 42 + gearH
    }

    static func topBodyWidth(for count: Int) -> CGFloat {
        let n = max(1, count)
        return 22 + step * CGFloat(n) + 26
    }

    private func drawPulseDot(cx: CGFloat, cy: CGFloat, alpha: CGFloat, radius: CGFloat = 3.2) {
        let pulse = 0.55 + 0.45 * sin(pulsePhase)
        let halo = NSBezierPath(ovalIn: NSRect(x: cx - radius * 1.9, y: cy - radius * 1.9, width: radius * 3.8, height: radius * 3.8))
        Palette.green.withAlphaComponent(0.28 * pulse * alpha).setFill()
        halo.fill()
        let dot = NSBezierPath(ovalIn: NSRect(x: cx - radius, y: cy - radius, width: radius * 2, height: radius * 2))
        Palette.green.withAlphaComponent(alpha).setFill()
        dot.fill()
    }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        ctx.clear(bounds)

        let anyActive = items.contains { $0.active == true }

        if side == "top" {
            let bodyW = UsageNotchView.topBodyWidth(for: items.count)
            let h = currentW
            let rf = UsageNotchView.fillet
            let r = min(rf, h / 2)
            let R = min(16, max(2, h - r))
            let left = rf - r
            let k: CGFloat = 0.5523
            let path = CGMutablePath()
            path.move(to: CGPoint(x: left, y: 0))
            path.addCurve(to: CGPoint(x: left + r, y: r), control1: CGPoint(x: left + k * r, y: 0), control2: CGPoint(x: left + r, y: r - k * r))
            path.addLine(to: CGPoint(x: rf, y: h - R))
            path.addCurve(to: CGPoint(x: rf + R, y: h), control1: CGPoint(x: rf, y: h - R + k * R), control2: CGPoint(x: rf + R - k * R, y: h))
            path.addLine(to: CGPoint(x: rf + bodyW - R, y: h))
            path.addCurve(to: CGPoint(x: rf + bodyW, y: h - R), control1: CGPoint(x: rf + bodyW - R + k * R, y: h), control2: CGPoint(x: rf + bodyW, y: h - R + k * R))
            path.addLine(to: CGPoint(x: rf + bodyW, y: r))
            path.addCurve(to: CGPoint(x: rf + bodyW + r, y: 0), control1: CGPoint(x: rf + bodyW, y: r - k * r), control2: CGPoint(x: rf + bodyW + r - k * r, y: 0))
            path.closeSubpath()

            ctx.saveGState()
            ctx.addPath(path)
            ctx.setFillColor(Palette.bg.cgColor)
            ctx.fillPath()
            ctx.restoreGState()

            let alpha = max(0, min(1, (h - 22) / (UsageNotchView.openHTop - 26)))
            if alpha <= 0.02 {
                if anyActive {
                    drawPulseDot(cx: bounds.width / 2, cy: min(h - 3.5, 4.5), alpha: 0.95, radius: 2.3)
                }
                return
            }

            let cy: CGFloat = 28
            for (idx, item) in items.enumerated() {
                let cx = rf + 38 + CGFloat(idx) * UsageNotchView.step
                drawItem(idx: idx, item: item, cx: cx, cy: cy, alpha: alpha)
            }
            let gearX = rf + bodyW - 18
            drawCentered(
                loading ? "◦◦" : "•••",
                cx: gearX,
                y: cy - 6,
                font: NSFont.systemFont(ofSize: 10, weight: .bold),
                color: Palette.gray.withAlphaComponent(alpha * 0.85)
            )
            return
        }

        let bodyH = UsageNotchView.bodyHeight(for: items.count)
        let w = currentW
        let rf = UsageNotchView.fillet
        let r = min(rf, w / 2)
        let R = min(15, max(1, w - r))
        let top = rf - r
        let k: CGFloat = 0.5523

        let path = CGMutablePath()
        let xOffset = (side == "right") ? (bounds.width - w) : 0
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            let mappedX = (side == "left") ? (w - x) : x
            return CGPoint(x: xOffset + mappedX, y: y)
        }

        path.move(to: pt(w, top))
        path.addCurve(to: pt(w - r, top + r), control1: pt(w, top + k * r), control2: pt(w - r + k * r, top + r))
        path.addLine(to: pt(R, rf))
        path.addCurve(to: pt(0, rf + R), control1: pt(R - k * R, rf), control2: pt(0, rf + R - k * R))
        path.addLine(to: pt(0, rf + bodyH - R))
        path.addCurve(to: pt(R, rf + bodyH), control1: pt(0, rf + bodyH - R + k * R), control2: pt(R - k * R, rf + bodyH))
        path.addLine(to: pt(w - r, rf + bodyH))
        path.addCurve(to: pt(w, rf + bodyH + r), control1: pt(w - r + k * r, rf + bodyH), control2: pt(w, rf + bodyH + r - k * r))
        path.closeSubpath()

        ctx.saveGState()
        ctx.addPath(path)
        ctx.setFillColor(Palette.bg.cgColor)
        ctx.fillPath()
        ctx.restoreGState()

        let alpha = max(0, min(1, (w - 20) / (UsageNotchView.openW - 24)))
        if alpha <= 0.02 {
            if anyActive {
                let dotX = (side == "right") ? (bounds.width - 3.2) : 3.2
                drawPulseDot(cx: dotX, cy: rf + 20, alpha: 0.95, radius: 2.1)
            }
            return
        }

        let cx = (side == "right") ? (bounds.width - w / 2) : (w / 2)

        for (idx, item) in items.enumerated() {
            let cy = rf + 28 + CGFloat(idx) * UsageNotchView.step
            drawItem(idx: idx, item: item, cx: cx, cy: cy, alpha: alpha)
        }

        // Bottom "•••" button
        let gearY = rf + bodyH - UsageNotchView.gearH + 4
        let dots = loading ? "◦◦◦" : "•••"
        drawCentered(
            dots,
            cx: cx,
            y: gearY,
            font: NSFont.systemFont(ofSize: 10, weight: .bold),
            color: Palette.gray.withAlphaComponent(alpha * 0.85)
        )
    }

    private func drawItem(idx: Int, item: UsageItemData, cx: CGFloat, cy: CGFloat, alpha: CGFloat) {
        let view = activeViewProvider?(item) ?? UsageViewData(key: "none", slot: nil, sub: "", mode: "percent", percent: nil, used_percent: nil, remaining_percent: nil, center: "--", status: "none", tip1: item.label, tip2: "", stale: false)
        let ringColor = Palette.forStatus(view.status).withAlphaComponent(alpha)

        if hoveredIndex == idx {
            let hr = NSRect(x: cx - 25, y: cy - 18, width: 50, height: 54)
            let hp = NSBezierPath(roundedRect: hr, xRadius: 10, yRadius: 10)
            NSColor(calibratedWhite: 1.0, alpha: 0.08 * alpha).setFill()
            hp.fill()
        }

        let radius: CGFloat = 14.2
        let bgRing = NSBezierPath()
        bgRing.appendArc(withCenter: NSPoint(x: cx, y: cy), radius: radius, startAngle: 0, endAngle: 360)
        bgRing.lineWidth = 2.4
        Palette.dimRing.withAlphaComponent(alpha).setStroke()
        bgRing.stroke()

        if let pct = view.percent, pct > 0 {
            let frac = min(1.0, max(0.0, CGFloat(pct) / 100.0))
            let arc = NSBezierPath()
            arc.appendArc(
                withCenter: NSPoint(x: cx, y: cy),
                radius: radius,
                startAngle: -90,
                endAngle: -90 + 360 * frac,
                clockwise: false
            )
            arc.lineWidth = 2.5
            arc.lineCapStyle = .round
            ringColor.setStroke()
            arc.stroke()
        }

        if item.active == true {
            drawPulseDot(cx: cx + 13.5, cy: cy - 12.5, alpha: alpha, radius: 2.8)
        }

        let centerStr = view.center ?? "--"
        let cFontSize: CGFloat = centerStr.count >= 4 ? 8.0 : 9.2
        drawCentered(
            centerStr,
            cx: cx,
            y: cy - cFontSize * 0.65,
            font: NSFont.monospacedDigitSystemFont(ofSize: cFontSize, weight: .semibold),
            color: Palette.white.withAlphaComponent(alpha)
        )

        drawCentered(
            item.label,
            cx: cx,
            y: cy + 16,
            font: NSFont.systemFont(ofSize: 8.5, weight: .medium),
            color: Palette.name.withAlphaComponent(alpha)
        )

        let subColor = (view.stale == true ? Palette.amber : Palette.sub).withAlphaComponent(alpha)
        drawCentered(
            view.sub ?? "",
            cx: cx,
            y: cy + 26.5,
            font: NSFont.systemFont(ofSize: 7.4, weight: .regular),
            color: subColor
        )
    }

    private func drawCentered(_ text: String, cx: CGFloat, y: CGFloat, font: NSFont, color: NSColor) {
        let p = NSMutableParagraphStyle()
        p.alignment = .center
        let attrs: [NSAttributedString.Key: Any] = [
            .font: font,
            .foregroundColor: color,
            .paragraphStyle: p
        ]
        (text as NSString).draw(in: NSRect(x: cx - 29, y: y, width: 58, height: 14), withAttributes: attrs)
    }

    func itemIndex(at localPoint: NSPoint) -> Int? {
        let rf = UsageNotchView.fillet
        if side == "top" {
            for idx in 0..<items.count {
                let cx = rf + 38 + CGFloat(idx) * UsageNotchView.step
                if abs(localPoint.x - cx) <= 28 { return idx }
            }
            return nil
        }
        for idx in 0..<items.count {
            let cy = rf + 28 + CGFloat(idx) * UsageNotchView.step
            if localPoint.y >= cy - 18 && localPoint.y <= cy + 38 {
                return idx
            }
        }
        return nil
    }

    func isGear(at localPoint: NSPoint) -> Bool {
        let rf = UsageNotchView.fillet
        if side == "top" {
            let bodyW = UsageNotchView.topBodyWidth(for: items.count)
            return localPoint.x >= rf + bodyW - 34
        }
        let bodyH = UsageNotchView.bodyHeight(for: items.count)
        return localPoint.y >= rf + bodyH - UsageNotchView.gearH - 2
    }

    func itemAnchorRectOnScreen(index: Int) -> NSRect? {
        guard let win = window, index >= 0 && index < items.count else { return nil }
        let rf = UsageNotchView.fillet
        let localRect: NSRect
        if side == "top" {
            let cx = rf + 38 + CGFloat(index) * UsageNotchView.step
            localRect = NSRect(x: cx - 26, y: 0, width: 52, height: bounds.height)
        } else {
            let cyFlipped = rf + 28 + CGFloat(index) * UsageNotchView.step
            localRect = NSRect(x: 0, y: cyFlipped - 16, width: bounds.width, height: 32)
        }
        let winRect = convert(localRect, to: nil)
        return win.convertToScreen(winRect)
    }

    override func rightMouseDown(with event: NSEvent) {
        onRightClick?()
    }

    override func mouseDown(with event: NSEvent) {
        if event.modifierFlags.contains(.control) {
            onRightClick?()
            return
        }
        mouseDownPoint = NSEvent.mouseLocation
        let local = convert(event.locationInWindow, from: nil)
        mouseDownOnGear = isGear(at: local)
        dragging = false
    }

    override func mouseDragged(with event: NSEvent) {
        guard let start = mouseDownPoint else { return }
        let cur = NSEvent.mouseLocation
        let threshold: CGFloat = mouseDownOnGear ? 14 : 6
        if !dragging && hypot(cur.x - start.x, cur.y - start.y) > threshold {
            dragging = true
        }
        if dragging {
            onDragDelta?(cur)
        }
    }

    override func mouseUp(with event: NSEvent) {
        let wasGear = mouseDownOnGear
        defer {
            mouseDownPoint = nil
            mouseDownOnGear = false
            dragging = false
        }
        if dragging {
            onDragEnd?(NSEvent.mouseLocation)
            return
        }
        let local = convert(event.locationInWindow, from: nil)
        if wasGear || isGear(at: local) {
            onGearClick?()
        } else if let idx = itemIndex(at: local) {
            onItemClick?(idx, event.modifierFlags)
        }
    }
}

// MARK: - App Controller

final class AppDelegate: NSObject, NSApplicationDelegate {
    private let prefs = AppPrefs()
    private var panel: NSPanel!
    private var notchView: UsageNotchView!
    private let tooltip = TooltipPanel()
    private var statusItem: NSStatusItem?

    private var allItems: [UsageItemData] = []
    private var visibleItems: [UsageItemData] = []
    private var viewOverrides: [String: Int] = [:]
    private var recommendedSlot = "week"

    private var targetW: CGFloat = UsageNotchView.restW
    private var currentW: CGFloat = UsageNotchView.restW
    private var closeDeadline: Date?
    private var isCollecting = false
    private var isMenuOpen = false
    private var animTimer: Timer?
    private var pollTimer: Timer?
    private var mouseTimer: Timer?
    private var pulsePollTimer: Timer?
    private var mouseTimerFast = false
    private var pinnedScreenID: CGDirectDisplayID?

    private let configDir: URL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".config/ai-usage-notch", isDirectory: true)
    private var configFile: URL { configDir.appendingPathComponent("config.json") }

    func applicationDidFinishLaunching(_ notification: Notification) {
        ensureConfigFile()
        setupStatusItem()
        setupPanel()
        setupTimers()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(screenParamsChanged),
            name: NSApplication.didChangeScreenParametersNotification,
            object: nil
        )
        refreshUsage(forcePlan: false)
    }

    @objc private func screenParamsChanged() {
        repositionPanel()
    }

    private func ensureConfigFile() {
        let fm = FileManager.default
        try? fm.createDirectory(at: configDir, withIntermediateDirectories: true)
        if !fm.fileExists(atPath: configFile.path) {
            if let example = Bundle.main.path(forResource: "config.example", ofType: "json"),
               let data = fm.contents(atPath: example) {
                try? data.write(to: configFile)
            } else {
                let def = "{\n  \"refresh_sec\": 120,\n  \"claude_oauth\": true,\n  \"cursor_api\": true,\n  \"copilot_api\": true,\n  \"hide\": []\n}\n"
                try? def.data(using: .utf8)?.write(to: configFile)
            }
        }
    }

    private func setupStatusItem() {
        guard prefs.showMenuBarIcon else {
            if let s = statusItem {
                NSStatusBar.system.removeStatusItem(s)
                statusItem = nil
            }
            return
        }
        if statusItem != nil { return }
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let btn = item.button {
            btn.image = NSImage(systemSymbolName: "gauge.with.dots.needle.67percent", accessibilityDescription: "AI Usage Notch")
                ?? NSImage(systemSymbolName: "circle.dashed", accessibilityDescription: "AI Usage Notch")
            btn.image?.isTemplate = true
            btn.action = #selector(statusItemClicked)
            btn.target = self
        }
        statusItem = item
    }

    @objc private func statusItemClicked() {
        guard let btn = statusItem?.button else { return }
        let menu = buildMenu()
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: btn.bounds.height + 4), in: btn)
    }

    private func setupPanel() {
        notchView = UsageNotchView(frame: NSRect(x: 0, y: 0, width: UsageNotchView.openW, height: 220))
        notchView.side = prefs.side
        notchView.items = placeholderItems()
        notchView.activeViewProvider = { [weak self] item in
            self?.activeView(for: item) ?? item.views[0]
        }
        notchView.onItemClick = { [weak self] idx, mods in
            self?.handleItemClick(index: idx, modifiers: mods)
        }
        notchView.onGearClick = { [weak self] in
            self?.showContextMenu()
        }
        notchView.onRightClick = { [weak self] in
            self?.showContextMenu()
        }
        notchView.onDragDelta = { [weak self] screenPt in
            self?.handleDrag(to: screenPt)
        }
        notchView.onDragEnd = { [weak self] screenPt in
            self?.handleDragEnd(at: screenPt)
        }

        panel = NSPanel(
            contentRect: NSRect(x: 0, y: 0, width: UsageNotchView.openW, height: 220),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.contentView = notchView
        repositionPanel()
        panel.orderFrontRegardless()
    }

    private func placeholderItems() -> [UsageItemData] {
        let names = [("claude", "Claude"), ("codex", "Codex"), ("gemini", "Gemini")]
        return names.map { id, label in
            UsageItemData(
                id: id,
                label: label,
                plan_label: nil,
                present: true,
                sub_ended: false,
                custom: false,
                active: false,
                active_sessions: 0,
                views: [UsageViewData(
                    key: "init",
                    slot: "week",
                    sub: L("読込中", "loading"),
                    mode: "percent",
                    percent: nil,
                    used_percent: nil,
                    remaining_percent: nil,
                    center: "--",
                    status: "none",
                    tip1: "\(label)  " + L("読み込み中...", "loading..."),
                    tip2: L("しばらくお待ちください", "One moment"),
                    stale: false
                )]
            )
        }
    }

    private func displayID(for screen: NSScreen) -> CGDirectDisplayID? {
        (screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value
    }

    private func activeScreen() -> NSScreen {
        if let pid = pinnedScreenID,
           let matched = NSScreen.screens.first(where: { displayID(for: $0) == pid }) {
            return matched
        }
        if let primary = NSScreen.screens.first {
            pinnedScreenID = displayID(for: primary)
            return primary
        }
        return NSScreen.main!
    }

    private func screenContaining(_ pt: NSPoint) -> NSScreen {
        NSScreen.screens.first(where: { $0.frame.contains(pt) }) ?? activeScreen()
    }

    private func hasAdjacentScreen(on side: String, of screen: NSScreen) -> Bool {
        let f = screen.frame
        for other in NSScreen.screens where other !== screen {
            let of = other.frame
            let verticalOverlap = min(f.maxY, of.maxY) - max(f.minY, of.minY) > 40
            if !verticalOverlap { continue }
            if side == "right" && abs(of.minX - f.maxX) <= 4 { return true }
            if side == "left" && abs(of.maxX - f.minX) <= 4 { return true }
        }
        return false
    }

    private func readRefreshIntervalSec() -> TimeInterval {
        if let data = try? Data(contentsOf: configFile),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let sec = obj["refresh_sec"] as? NSNumber {
            return min(3600.0, max(30.0, sec.doubleValue))
        }
        return 120.0
    }

    private func effectivePlacement() -> String {
        switch prefs.dockMode {
        case "top": return "top"
        case "left": return "left"
        case "right": return "right"
        default:
            let scr = activeScreen()
            if scr.safeAreaInsets.top > 0 { return "top" }
            return prefs.side
        }
    }

    private func restExtent(for placement: String) -> CGFloat {
        placement == "top" ? UsageNotchView.restHTop : UsageNotchView.restW
    }

    private func openExtent(for placement: String) -> CGFloat {
        placement == "top" ? UsageNotchView.openHTop : UsageNotchView.openW
    }

    private func repositionPanel() {
        let scr = activeScreen()
        let sf = scr.visibleFrame
        let full = scr.frame
        let placement = effectivePlacement()
        let count = visibleItems.isEmpty ? notchView.items.count : visibleItems.count

        if placement == "top" {
            let bodyW = UsageNotchView.topBodyWidth(for: count)
            let totalW = bodyW + UsageNotchView.fillet * 2
            let h = UsageNotchView.openHTop
            let x = full.midX - totalW / 2
            let topAnchorY = scr.safeAreaInsets.top > 0 ? (full.maxY - scr.safeAreaInsets.top) : sf.maxY
            let y = topAnchorY - h
            panel.setFrame(NSRect(x: x, y: y, width: totalW, height: h), display: true)
            notchView.frame = NSRect(x: 0, y: 0, width: totalW, height: h)
        } else {
            let bodyH = UsageNotchView.bodyHeight(for: count)
            let totalH = bodyH + UsageNotchView.fillet * 2
            let w = UsageNotchView.openW
            let x = (placement == "left") ? full.minX : (full.maxX - w)
            var y = sf.minY + sf.height * (1.0 - prefs.yFrac) - totalH / 2
            y = max(sf.minY + 8, min(sf.maxY - totalH - 8, y))
            panel.setFrame(NSRect(x: x, y: y, width: w, height: totalH), display: true)
            notchView.frame = NSRect(x: 0, y: 0, width: w, height: totalH)
        }

        if notchView.side != placement {
            let rest = restExtent(for: placement)
            currentW = rest
            targetW = rest
            notchView.currentW = rest
        }
        notchView.side = placement
        notchView.needsDisplay = true
    }

    private func setupTimers() {
        scheduleMouseTimer(fast: false)
        schedulePollTimer()
        pulsePollTimer = Timer.scheduledTimer(withTimeInterval: 5.0, repeats: true) { [weak self] _ in
            self?.refreshActivePulseOnly()
        }
        pulsePollTimer?.tolerance = 1.0
    }

    private func schedulePollTimer() {
        pollTimer?.invalidate()
        let interval = readRefreshIntervalSec()
        pollTimer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] _ in
            self?.refreshUsage(forcePlan: false)
        }
        pollTimer?.tolerance = min(10.0, interval * 0.1)
    }

    private func scheduleMouseTimer(fast: Bool) {
        if mouseTimer != nil && mouseTimerFast == fast { return }
        mouseTimer?.invalidate()
        mouseTimerFast = fast
        let interval: TimeInterval = fast ? (1.0 / 30.0) : 0.10
        mouseTimer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] _ in
            self?.tickMouse()
        }
        mouseTimer?.tolerance = fast ? 0.005 : 0.03
    }

    private func ensureAnimTimerRunning() {
        if animTimer != nil { return }
        animTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            self?.tickAnim()
        }
    }

    private func hasRecentFile(in root: URL, maxDepth: Int, suffix: String, cutoff: Date) -> Bool {
        let fm = FileManager.default
        guard fm.fileExists(atPath: root.path) else { return false }
        var queue: [(URL, Int)] = [(root, 0)]
        var visited = 0
        while !queue.isEmpty && visited < 400 {
            let (dir, depth) = queue.removeFirst()
            guard let urls = try? fm.contentsOfDirectory(
                at: dir,
                includingPropertiesForKeys: [.isDirectoryKey, .contentModificationDateKey],
                options: [.skipsPackageDescendants]
            ) else { continue }
            for u in urls {
                visited += 1
                if visited >= 400 { break }
                let vals = try? u.resourceValues(forKeys: [.isDirectoryKey, .contentModificationDateKey])
                if vals?.isDirectory == true {
                    if depth < maxDepth {
                        queue.append((u, depth + 1))
                    }
                } else if u.lastPathComponent.hasSuffix(suffix),
                          let mdate = vals?.contentModificationDate,
                          mdate >= cutoff {
                    return true
                }
            }
        }
        return false
    }

    private func refreshActivePulseOnly() {
        guard !allItems.isEmpty else { return }
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let home = FileManager.default.homeDirectoryForCurrentUser
            let cutoff = Date().addingTimeInterval(-90)
            let claudeActive = self?.hasRecentFile(in: home.appendingPathComponent(".claude/projects"), maxDepth: 2, suffix: ".jsonl", cutoff: cutoff) ?? false
            let codexActive = self?.hasRecentFile(in: home.appendingPathComponent(".codex/sessions"), maxDepth: 4, suffix: ".jsonl", cutoff: cutoff) ?? false
            let geminiActive = (self?.hasRecentFile(in: home.appendingPathComponent(".gemini/tmp"), maxDepth: 3, suffix: ".json", cutoff: cutoff) ?? false)
                || (self?.hasRecentFile(in: home.appendingPathComponent(".gemini"), maxDepth: 4, suffix: "transcript.jsonl", cutoff: cutoff) ?? false)
            let map: [String: Bool] = ["claude": claudeActive, "codex": codexActive, "gemini": geminiActive]

            DispatchQueue.main.async {
                guard let self = self else { return }
                var changed = false
                let updated: [UsageItemData] = self.allItems.map { item in
                    guard let live = map[item.id] else { return item }
                    if (item.active ?? false) != live {
                        changed = true
                        return UsageItemData(
                            id: item.id,
                            label: item.label,
                            plan_label: item.plan_label,
                            present: item.present,
                            sub_ended: item.sub_ended,
                            custom: item.custom,
                            active: live,
                            active_sessions: live ? max(1, item.active_sessions ?? 1) : 0,
                            views: item.views
                        )
                    }
                    return item
                }
                if changed {
                    self.allItems = updated
                    self.applyVisibility()
                    if self.notchView.items.contains(where: { $0.active == true }) {
                        self.ensureAnimTimerRunning()
                    }
                }
            }
        }
    }

    private func tickMouse() {
        if isMenuOpen { return }
        let m = NSEvent.mouseLocation
        let pf = panel.frame
        let scr = activeScreen()
        let placement = notchView.side
        let rest = restExtent(for: placement)
        let open = openExtent(for: placement)
        let isExpanded = currentW > rest + 2

        let edgeHotRect: NSRect
        if placement == "top" {
            if isExpanded {
                let hotH = currentW + 12
                edgeHotRect = NSRect(x: pf.minX, y: pf.maxY - hotH, width: pf.width, height: hotH + max(24, scr.safeAreaInsets.top + 4))
            } else if scr.safeAreaInsets.top > 0 {
                // Only trigger inside the physical MacBook notch / menu bar center so browser tabs below don't accidentally open it
                let notchW: CGFloat = min(pf.width, 220)
                edgeHotRect = NSRect(
                    x: scr.frame.midX - notchW / 2,
                    y: scr.frame.maxY - scr.safeAreaInsets.top - 2,
                    width: notchW,
                    height: scr.safeAreaInsets.top + 4
                )
            } else {
                let hotH: CGFloat = 14
                edgeHotRect = NSRect(x: pf.minX, y: pf.maxY - hotH, width: pf.width, height: hotH + 6)
            }
        } else {
            let sharedEdge = hasAdjacentScreen(on: placement, of: scr)
            let restHotW: CGFloat = sharedEdge ? 6 : 16
            let hotW = isExpanded ? (currentW + 10) : restHotW
            if placement == "left" {
                edgeHotRect = NSRect(x: pf.minX - 2, y: pf.minY, width: hotW, height: pf.height)
            } else {
                edgeHotRect = NSRect(x: pf.maxX - hotW, y: pf.minY, width: hotW + 2, height: pf.height)
            }
        }

        let inside = edgeHotRect.contains(m)
        if inside {
            closeDeadline = nil
            if targetW != open {
                targetW = open
                ensureAnimTimerRunning()
            }
            scheduleMouseTimer(fast: true)
            if currentW > open * 0.75 {
                let winPt = panel.convertPoint(fromScreen: m)
                let local = notchView.convert(winPt, from: nil)
                let idx = notchView.itemIndex(at: local)
                if idx != notchView.hoveredIndex {
                    notchView.hoveredIndex = idx
                    notchView.needsDisplay = true
                    updateTooltip(for: idx)
                }
            }
        } else {
            if notchView.hoveredIndex != nil {
                notchView.hoveredIndex = nil
                notchView.needsDisplay = true
                tooltip.orderOut(nil)
            }
            if targetW > rest {
                if closeDeadline == nil {
                    closeDeadline = Date().addingTimeInterval(0.32)
                } else if let dl = closeDeadline, Date() >= dl {
                    targetW = rest
                    closeDeadline = nil
                    ensureAnimTimerRunning()
                }
            } else if currentW <= rest + 0.5 {
                scheduleMouseTimer(fast: false)
            }
        }
    }

    private func tickAnim() {
        var dirty = false
        var keepRunning = false
        if notchView.items.contains(where: { $0.active == true }) {
            notchView.pulsePhase += 0.08
            dirty = true
            keepRunning = true
        }
        let diff = targetW - currentW
        if abs(diff) >= 0.25 {
            currentW += diff * 0.24
            notchView.currentW = currentW
            dirty = true
            keepRunning = true
        } else if currentW != targetW {
            currentW = targetW
            notchView.currentW = currentW
            dirty = true
        }
        if dirty {
            notchView.needsDisplay = true
        }
        if !keepRunning {
            animTimer?.invalidate()
            animTimer = nil
        }
    }

    private func updateTooltip(for index: Int?) {
        guard let idx = index, idx >= 0, idx < notchView.items.count,
              let anchor = notchView.itemAnchorRectOnScreen(index: idx) else {
            tooltip.orderOut(nil)
            return
        }
        let item = notchView.items[idx]
        let view = activeView(for: item)
        tooltip.show(
            tip1: view.tip1 ?? item.label,
            tip2: view.tip2 ?? "",
            anchorRect: anchor,
            side: notchView.side,
            screenFrame: activeScreen().visibleFrame
        )
    }

    private func activeView(for item: UsageItemData) -> UsageViewData {
        if item.views.isEmpty {
            return UsageViewData(key: "none", slot: nil, sub: "", mode: "percent", percent: nil, used_percent: nil, remaining_percent: nil, center: "--", status: "none", tip1: item.label, tip2: "", stale: false)
        }
        if let ov = viewOverrides[item.id], ov >= 0, ov < item.views.count {
            return item.views[ov]
        }
        let targetSlot = prefs.userPinnedSlot ? prefs.slot : recommendedSlot
        if let hit = item.views.first(where: { ($0.slot ?? $0.key) == targetSlot }) {
            return hit
        }
        return item.views[0]
    }

    private func handleItemClick(index: Int, modifiers: NSEvent.ModifierFlags) {
        if modifiers.contains(.option) {
            refreshUsage(forcePlan: true)
            return
        }
        guard index >= 0 && index < notchView.items.count else { return }
        let item = notchView.items[index]
        if modifiers.contains(.shift) && item.views.count > 1 {
            let cur = viewOverrides[item.id] ?? (item.views.firstIndex(where: { ($0.slot ?? $0.key) == prefs.slot }) ?? 0)
            viewOverrides[item.id] = (cur + 1) % item.views.count
        } else {
            viewOverrides.removeAll()
            let slots = ["5h", "week", "extra"]
            let curSlot = prefs.userPinnedSlot ? prefs.slot : recommendedSlot
            let nextIdx = ((slots.firstIndex(of: curSlot) ?? 0) + 1) % slots.count
            prefs.slot = slots[nextIdx]
            prefs.userPinnedSlot = true
        }
        notchView.needsDisplay = true
        updateTooltip(for: index)
    }

    private func handleDrag(to screenPt: NSPoint) {
        tooltip.orderOut(nil)
        if notchView.side == "top" { return }
        let scr = screenContaining(screenPt)
        pinnedScreenID = displayID(for: scr)
        let sf = scr.visibleFrame
        let yFrac = 1.0 - ((screenPt.y - sf.minY) / max(1, sf.height))
        prefs.yFrac = yFrac
        repositionPanel()
    }

    private func handleDragEnd(at screenPt: NSPoint) {
        let scr = screenContaining(screenPt)
        pinnedScreenID = displayID(for: scr)
        let full = scr.frame
        if notchView.side == "top" {
            let relX = (screenPt.x - full.minX) / max(1, full.width)
            if relX < 0.25 {
                prefs.dockMode = "left"
                prefs.side = "left"
            } else if relX > 0.75 {
                prefs.dockMode = "right"
                prefs.side = "right"
            }
            repositionPanel()
            return
        }
        let newSide = (screenPt.x < full.midX) ? "left" : "right"
        prefs.side = newSide
        if prefs.dockMode == "left" || prefs.dockMode == "right" {
            prefs.dockMode = newSide
        }
        repositionPanel()
    }

    private func notify(title: String, body: String) {
        let safeT = title.replacingOccurrences(of: "\"", with: "\\\"")
        let safeB = body.replacingOccurrences(of: "\"", with: "\\\"")
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        proc.arguments = ["-e", "display notification \"\(safeB)\" with title \"\(safeT)\""]
        try? proc.run()
    }

    // MARK: - Context Menu

    private func buildMenu() -> NSMenu {
        let menu = NSMenu()
        let titleItem = NSMenuItem(title: "AI Usage Notch", action: nil, keyEquivalent: "")
        titleItem.isEnabled = false
        menu.addItem(titleItem)
        menu.addItem(.separator())

        // Slot switcher
        let slotHeader = NSMenuItem(title: L("時間軸", "Time Window"), action: nil, keyEquivalent: "")
        slotHeader.isEnabled = false
        menu.addItem(slotHeader)
        let curSlot = prefs.userPinnedSlot ? prefs.slot : recommendedSlot
        for (slotKey, label) in [("5h", L("5時間 / 本日", "5h / Today")), ("week", L("週間", "Weekly")), ("extra", L("月間 / クレジット / 別枠", "Monthly / Credits / Extra"))] {
            let mi = NSMenuItem(title: "  " + label, action: #selector(selectSlot(_:)), keyEquivalent: "")
            mi.target = self
            mi.representedObject = slotKey
            mi.state = (curSlot == slotKey) ? .on : .off
            menu.addItem(mi)
        }

        menu.addItem(.separator())
        let aiHeader = NSMenuItem(title: L("表示するAI", "Providers"), action: nil, keyEquivalent: "")
        aiHeader.isEnabled = false
        menu.addItem(aiHeader)
        for item in allItems {
            let suffix = (item.present == false) ? L(" (未検出)", " (not detected)") : ""
            let mi = NSMenuItem(title: "  \(item.label)\(suffix)", action: #selector(toggleProvider(_:)), keyEquivalent: "")
            mi.target = self
            mi.representedObject = item.id
            mi.state = isItemVisible(item) ? .on : .off
            menu.addItem(mi)
        }

        menu.addItem(.separator())
        let refreshItem = NSMenuItem(title: L("今すぐ更新（プラン再確認）", "Refresh Now (Re-check Plans)"), action: #selector(menuRefresh), keyEquivalent: "r")
        refreshItem.target = self
        menu.addItem(refreshItem)

        let posHeader = NSMenuItem(title: L("表示位置", "Placement"), action: nil, keyEquivalent: "")
        posHeader.isEnabled = false
        menu.addItem(posHeader)
        for (modeKey, label) in [
            ("auto", L("自動（MacBookは上部ノッチ / 外部画面は端）", "Auto (Top Notch on MacBook / Side on Monitor)")),
            ("top", L("上部ノッチ（横並び）", "Top Notch (Horizontal)")),
            ("right", L("右端（縦並び）", "Right Edge (Vertical)")),
            ("left", L("左端（縦並び）", "Left Edge (Vertical)"))
        ] {
            let mi = NSMenuItem(title: "  " + label, action: #selector(selectDockMode(_:)), keyEquivalent: "")
            mi.target = self
            mi.representedObject = modeKey
            mi.state = (prefs.dockMode == modeKey) ? .on : .off
            menu.addItem(mi)
        }

        menu.addItem(.separator())
        let slItem = NSMenuItem(title: L("CLI ステータスラインコマンドをコピー", "Copy CLI Statusline Command"), action: #selector(copyStatuslineCommand), keyEquivalent: "")
        slItem.target = self
        menu.addItem(slItem)

        let barItem = NSMenuItem(title: L("メニューバーアイコンを表示", "Show Menu Bar Icon"), action: #selector(toggleMenuBarIcon), keyEquivalent: "")
        barItem.target = self
        barItem.state = prefs.showMenuBarIcon ? .on : .off
        menu.addItem(barItem)

        let loginItem = NSMenuItem(title: L("ログイン時に自動起動", "Launch at Login"), action: #selector(toggleLaunchAtLogin), keyEquivalent: "")
        loginItem.target = self
        loginItem.state = (SMAppService.mainApp.status == .enabled) ? .on : .off
        menu.addItem(loginItem)

        let cfgItem = NSMenuItem(title: L("設定ファイルを開く (config.json)", "Open config.json"), action: #selector(openConfig), keyEquivalent: ",")
        cfgItem.target = self
        menu.addItem(cfgItem)

        let updItem = NSMenuItem(title: L("アップデートを確認...", "Check for Updates..."), action: #selector(menuCheckUpdates), keyEquivalent: "")
        updItem.target = self
        menu.addItem(updItem)

        menu.addItem(.separator())
        let quitItem = NSMenuItem(title: L("AI Usage Notch を終了", "Quit AI Usage Notch"), action: #selector(quitApp), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)
        return menu
    }

    private func showContextMenu() {
        tooltip.orderOut(nil)
        closeDeadline = nil
        isMenuOpen = true
        defer {
            isMenuOpen = false
        }
        let menu = buildMenu()
        let pt: NSPoint
        if notchView.side == "top" {
            pt = NSPoint(x: notchView.bounds.width - 28, y: notchView.bounds.height - 6)
        } else {
            pt = NSPoint(x: notchView.side == "left" ? notchView.bounds.width : 0, y: notchView.bounds.height - 20)
        }
        menu.popUp(positioning: nil, at: pt, in: notchView)
    }

    @objc private func selectSlot(_ sender: NSMenuItem) {
        guard let slotKey = sender.representedObject as? String else { return }
        viewOverrides.removeAll()
        prefs.slot = slotKey
        prefs.userPinnedSlot = true
        notchView.needsDisplay = true
    }

    @objc private func toggleProvider(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String else { return }
        var hidden = prefs.hiddenIds
        var shown = prefs.forceShownIds
        if let item = allItems.first(where: { $0.id == id }), isItemVisible(item) {
            hidden.insert(id)
            shown.remove(id)
        } else {
            hidden.remove(id)
            shown.insert(id)
        }
        prefs.hiddenIds = hidden
        prefs.forceShownIds = shown
        applyVisibility()
        refreshUsage(forcePlan: false)
    }

    @objc private func menuRefresh() {
        refreshUsage(forcePlan: true)
    }

    @objc private func selectDockMode(_ sender: NSMenuItem) {
        guard let mode = sender.representedObject as? String else { return }
        prefs.dockMode = mode
        if mode == "left" || mode == "right" {
            prefs.side = mode
        }
        repositionPanel()
    }

    @objc private func copyStatuslineCommand() {
        let py = findPython() ?? "python3"
        let script = collectorScriptPath() ?? "/Applications/AI Usage Notch.app/Contents/Resources/scripts/collect.py"
        let cmd = "\"\(py)\" \"\(script)\" --statusline"
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(cmd, forType: .string)
        notify(title: L("CLI コマンドをコピーしました", "CLI statusline command copied"), body: L("tmux / Starship / Claude Code に貼り付けてください", "Paste into tmux, Starship, or Claude Code statusLine"))
    }

    @objc private func toggleLaunchAtLogin() {
        do {
            if SMAppService.mainApp.status == .enabled {
                try SMAppService.mainApp.unregister()
                notify(title: L("自動起動をオフにしました", "Launch at Login disabled"), body: "AI Usage Notch")
            } else {
                try SMAppService.mainApp.register()
                notify(title: L("ログイン時の自動起動をオンにしました", "Launch at Login enabled"), body: "AI Usage Notch")
            }
        } catch {
            notify(title: L("自動起動の切替に失敗しました", "Could not update Launch at Login"), body: error.localizedDescription)
        }
    }

    @objc private func menuCheckUpdates() {
        checkForUpdates(silent: false)
    }

    private func checkForUpdates(silent: Bool) {
        let current = (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "1.1.0"
        if silent {
            let last = UserDefaults.standard.double(forKey: "notch.lastUpdateCheck")
            if Date().timeIntervalSince1970 - last < 86400 { return }
            UserDefaults.standard.set(Date().timeIntervalSince1970, forKey: "notch.lastUpdateCheck")
        }
        guard let url = URL(string: "https://api.github.com/repos/nick353/ai-usage-notch/releases/latest") else { return }
        var req = URLRequest(url: url)
        req.setValue("AIUsageNotch/\(current)", forHTTPHeaderField: "User-Agent")
        URLSession.shared.dataTask(with: req) { data, _, _ in
            guard let data = data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let tag = obj["tag_name"] as? String else { return }
            let latest = tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
            let htmlUrl = (obj["html_url"] as? String) ?? "https://github.com/nick353/ai-usage-notch/releases/latest"
            DispatchQueue.main.async {
                if latest.compare(current, options: .numeric) == .orderedDescending {
                    if !silent {
                        NSApp.activate(ignoringOtherApps: true)
                        let a = NSAlert()
                        a.messageText = L("新しいバージョン v\(latest) が利用可能です", "New version v\(latest) available")
                        a.informativeText = L("現在: v\(current) → 最新: v\(latest)\nbrew upgrade --cask ai-usage-notch またはリリースページから更新できます。", "Current: v\(current) → Latest: v\(latest)\nUpdate via brew upgrade --cask ai-usage-notch or GitHub Releases.")
                        a.addButton(withTitle: L("リリースを開く", "Open Release Page"))
                        a.addButton(withTitle: L("閉じる", "Close"))
                        if a.runModal() == .alertFirstButtonReturn, let u = URL(string: htmlUrl) {
                            NSWorkspace.shared.open(u)
                        }
                    }
                } else if !silent {
                    NSApp.activate(ignoringOtherApps: true)
                    let a = NSAlert()
                    a.messageText = L("最新バージョンです (v\(current))", "You're up to date (v\(current))")
                    a.informativeText = "AI Usage Notch"
                    a.runModal()
                }
            }
        }.resume()
    }

    @objc private func toggleMenuBarIcon() {
        prefs.showMenuBarIcon.toggle()
        setupStatusItem()
    }

    @objc private func openConfig() {
        ensureConfigFile()
        NSWorkspace.shared.open(configFile)
    }

    @objc private func quitApp() {
        NSApp.terminate(nil)
    }

    private func isItemVisible(_ item: UsageItemData) -> Bool {
        if prefs.hiddenIds.contains(item.id) { return false }
        if prefs.forceShownIds.contains(item.id) { return true }
        return item.present ?? true
    }

    private func applyVisibility() {
        var list = allItems.filter { isItemVisible($0) }
        if list.isEmpty {
            list = [UsageItemData(
                id: "none",
                label: L("なし", "None"),
                plan_label: nil,
                present: true,
                sub_ended: false,
                custom: false,
                active: false,
                active_sessions: 0,
                views: [UsageViewData(
                    key: "none",
                    slot: "week",
                    sub: "",
                    mode: "percent",
                    percent: nil,
                    used_percent: nil,
                    remaining_percent: nil,
                    center: "--",
                    status: "none",
                    tip1: L("表示するAIがありません", "No AI providers enabled"),
                    tip2: L("下の ••• から有効にしてください", "Enable providers from •••"),
                    stale: false
                )]
            )]
        }
        visibleItems = list
        notchView.items = list
        repositionPanel()
    }

    // MARK: - Python Collector Runner

    private func findPython() -> String? {
        for cand in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/Library/Frameworks/Python.framework/Versions/Current/bin/python3"] {
            if FileManager.default.isExecutableFile(atPath: cand) {
                return cand
            }
        }
        // Only use /usr/bin/python3 if Xcode Command Line Tools are installed (avoids macOS CLT install popup shim)
        let cltPaths = ["/Library/Developer/CommandLineTools/usr/bin/python3", "/Applications/Xcode.app/Contents/Developer/usr/bin/python3"]
        if cltPaths.contains(where: { FileManager.default.isExecutableFile(atPath: $0) }),
           FileManager.default.isExecutableFile(atPath: "/usr/bin/python3") {
            return "/usr/bin/python3"
        }
        return nil
    }

    private func errorPlaceholderItem(title: String, tip1: String, tip2: String) -> UsageItemData {
        UsageItemData(
            id: "error",
            label: title,
            plan_label: nil,
            present: true,
            sub_ended: false,
            custom: false,
            active: false,
            active_sessions: 0,
            views: [UsageViewData(
                key: "error",
                slot: "week",
                sub: L("要確認", "setup"),
                mode: "percent",
                percent: nil,
                used_percent: nil,
                remaining_percent: nil,
                center: "!",
                status: "warn",
                tip1: tip1,
                tip2: tip2,
                stale: true
            )]
        )
    }

    private func collectorScriptPath() -> String? {
        if let res = Bundle.main.resourcePath {
            let bundled = (res as NSString).appendingPathComponent("scripts/collect.py")
            if FileManager.default.fileExists(atPath: bundled) { return bundled }
        }
        let dev = (FileManager.default.currentDirectoryPath as NSString).appendingPathComponent("scripts/collect.py")
        if FileManager.default.fileExists(atPath: dev) { return dev }
        return nil
    }

    private func refreshUsage(forcePlan: Bool) {
        guard !isCollecting, let script = collectorScriptPath() else { return }
        schedulePollTimer()
        guard let py = findPython() else {
            allItems = []
            visibleItems = [errorPlaceholderItem(
                title: "Python",
                tip1: L("Python 3 が見つかりません", "Python 3 not found"),
                tip2: L("brew install python または xcode-select --install で導入してください", "Run brew install python or xcode-select --install")
            )]
            notchView.items = visibleItems
            repositionPanel()
            return
        }
        isCollecting = true
        notchView.loading = true
        notchView.needsDisplay = true

        let hidden = prefs.hiddenIds
        let cfgPath = configFile.path

        DispatchQueue.global(qos: .utility).async { [weak self] in
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: py)
            var args = [script, "--lang", isJapanese ? "ja" : "en"]
            if forcePlan {
                args.append("--refresh-plan")
            } else if !hidden.isEmpty {
                args.append("--skip")
                args.append(hidden.sorted().joined(separator: ","))
            }
            proc.arguments = args
            var env = ProcessInfo.processInfo.environment
            env["AIUSAGE_CONFIG_PATH"] = cfgPath
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + (env["PATH"] ?? "")
            proc.environment = env

            let pipe = Pipe()
            proc.standardOutput = pipe
            proc.standardError = FileHandle.nullDevice

            var decoded: UsagePayload?
            do {
                try proc.run()
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                proc.waitUntilExit()
                if proc.terminationStatus == 0 {
                    decoded = try? JSONDecoder().decode(UsagePayload.self, from: data)
                }
            } catch {
                decoded = nil
            }

            DispatchQueue.main.async {
                guard let self = self else { return }
                self.isCollecting = false
                self.notchView.loading = false
                if let payload = decoded {
                    self.allItems = payload.items
                    if let rec = payload.recommended_slot, !self.prefs.userPinnedSlot {
                        self.recommendedSlot = rec
                    }
                    self.applyVisibility()
                    if self.notchView.items.contains(where: { $0.active == true }) {
                        self.ensureAnimTimerRunning()
                    }
                } else {
                    if self.allItems.isEmpty {
                        self.visibleItems = [self.errorPlaceholderItem(
                            title: L("エラー", "Error"),
                            tip1: L("使用量の取得に失敗しました", "Could not read AI usage"),
                            tip2: L("••• から「今すぐ更新」を試すか config.json を確認してください", "Try Refresh Now from ••• or check config.json")
                        )]
                        self.notchView.items = self.visibleItems
                        self.repositionPanel()
                    } else {
                        self.notchView.needsDisplay = true
                    }
                }
            }
        }
    }
}

// MARK: - Main Entry

@main
struct AIUsageNotchEntry {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let delegate = AppDelegate()
        app.delegate = delegate
        app.run()
    }
}
