// Dev Notch: shows poll-control.html either in a borderless panel above the menu bar, over the MacBook notch,
// or in an ordinary window. The page is the same file the Claude artifact publishes, loaded from disk, so edits
// need no republish and nothing asks for permission. shim.js gives the page the subset of the artifact `desktop`
// API it uses (exec, fs, window bounds and layout, displays, tray, clipboard), answered here.
// Build: ./build.sh for this Mac, ./build.sh --release for the download (dist/).
import Cocoa
import WebKit

let home = FileManager.default.homeDirectoryForCurrentUser.path
let here = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath().deletingLastPathComponent()
let resources = here.deletingLastPathComponent().appendingPathComponent("Resources").path
// a path argument loads that page (the dev build points at the source folder); the download loads its own bundled copy
let pagePath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : resources + "/index.html"
let WINDOW_SIZE = NSSize(width: 680, height: 480)

func expandPath(_ p: String) -> String {
    if p.hasPrefix("~/") { return home + p.dropFirst(1) }
    return p.hasPrefix("/") ? p : home + "/" + p
}
func fsError(_ path: String, _ error: Error) -> String {
    FileManager.default.fileExists(atPath: path) ? "EIO: \(error.localizedDescription)" : "ENOENT: no such file or directory, \(path)"
}

// The page works in top-left coordinates of the primary screen (Electron's); Cocoa's origin is bottom-left.
var primaryHeight: CGFloat { NSScreen.screens.first?.frame.height ?? 0 }
func topLeft(_ r: NSRect) -> [String: Double] {
    ["x": Double(r.minX), "y": Double(primaryHeight - r.maxY), "width": Double(r.width), "height": Double(r.height)]
}
func notchScreen() -> NSScreen { NSScreen.screens.first { $0.safeAreaInsets.top > 0 } ?? NSScreen.main ?? NSScreen.screens[0] }

func run(_ cmd: String, timeout: Double) -> [String: Any] {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/sh")
    p.arguments = ["-c", cmd]
    p.currentDirectoryURL = URL(fileURLWithPath: home)
    let out = Pipe(), err = Pipe()
    p.standardOutput = out; p.standardError = err; p.standardInput = FileHandle.nullDevice
    do { try p.run() } catch { return ["stdout": "", "stderr": "\(error)", "code": 127, "truncated": false] }
    var o = Data(), e = Data()
    let g = DispatchGroup()
    g.enter(); DispatchQueue.global().async { o = out.fileHandleForReading.readDataToEndOfFile(); g.leave() }
    g.enter(); DispatchQueue.global().async { e = err.fileHandleForReading.readDataToEndOfFile(); g.leave() }
    let kill = DispatchWorkItem { if p.isRunning { p.terminate() } }
    DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: kill)
    p.waitUntilExit(); kill.cancel()
    _ = g.wait(timeout: .now() + 2) // a child left running in the background may hold the pipe open
    let signaled = p.terminationReason == .uncaughtSignal
    return ["stdout": String(decoding: o, as: UTF8.self), "stderr": String(decoding: e, as: UTF8.self),
            "code": signaled ? NSNull() : Int(p.terminationStatus), "signal": signaled ? "SIGTERM" : NSNull(), "truncated": false]
}

final class Panel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, WKScriptMessageHandlerWithReply, WKNavigationDelegate {
    var win: NSWindow!
    var web: WKWebView!
    var status: NSStatusItem?
    var inside = false
    var lastPt: [Int] = []
    var hit = NSSize(width: 380, height: 34) // notch mode: the visible part of the panel, centred at its top
    func hitRect() -> NSRect {
        let f = win.frame
        return NSRect(x: f.midX - hit.width / 2, y: f.maxY - hit.height, width: hit.width, height: hit.height)
    }
    var mode = UserDefaults.standard.string(forKey: "mode") == "window" ? "window" : "notch"

    func applicationDidFinishLaunching(_ n: Notification) {
        let uc = WKUserContentController()
        uc.addScriptMessageHandler(self, contentWorld: .page, name: "pc")
        let shim = "window.__pcRes = \(resources.debugDescription);\n" + ((try? String(contentsOfFile: resources + "/shim.js", encoding: .utf8)) ?? "")
        uc.addUserScript(WKUserScript(source: shim, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let cfg = WKWebViewConfiguration()
        cfg.userContentController = uc
        cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")
        web = WKWebView(frame: NSRect(origin: .zero, size: WINDOW_SIZE), configuration: cfg)
        web.autoresizingMask = [.width, .height]
        web.setValue(false, forKey: "drawsBackground")
        web.navigationDelegate = self
        makeWindow()
        let url = URL(fileURLWithPath: pagePath)
        web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())

        // A non-key panel gets no hover events, so in notch mode the pointer is watched here and passed to the page.
        Timer.scheduledTimer(withTimeInterval: 0.08, repeats: true) { [weak self] _ in
            guard let self = self, self.mode == "notch", self.win.isVisible else { return }
            let hit = self.hitRect(), at = NSEvent.mouseLocation, now = NSMouseInRect(at, hit, false)
            // clicks outside the visible pill or panel go through to the apps below
            if self.win.ignoresMouseEvents == now { self.win.ignoresMouseEvents = !now }
            if now != self.inside { self.inside = now; self.web.evaluateJavaScript("window.pcHover && window.pcHover(\(now), \(Int(at.x - hit.minX)))") }
            // while collapsed, moving off the cup onto the rest of the pill still opens it
            else if now && hit.height < 60 { self.web.evaluateJavaScript("window.pcHover && window.pcHover(true, \(Int(at.x - hit.minX)))") }
            // while open, the pointer's spot in the page stands in for CSS :hover (see pcPoint in the page)
            if now && hit.height >= 60 {
                let pt = [Int(at.x - hit.minX), Int(hit.maxY - at.y)]
                if pt != self.lastPt { self.lastPt = pt; self.web.evaluateJavaScript("window.pcPoint && window.pcPoint(\(pt[0]), \(pt[1]))") }
            } else if !self.lastPt.isEmpty { self.lastPt = []; self.web.evaluateJavaScript("window.pcPoint && window.pcPoint(-1, -1)") }
        }
    }

    // Notch: a borderless panel at status-bar level (above the menu bar). Window: an ordinary titled window.
    func makeWindow() {
        let old = win
        if mode == "notch" {
            // The panel stays at the open size so it never resizes (a resize repaints the page blank for a frame:
            // the flash on hover); the page reports the visible shape through setBounds, kept in hit.
            let s = notchScreen()
            hit = NSSize(width: 380, height: max(34, s.safeAreaInsets.top))
            let p = Panel(contentRect: NSRect(x: s.frame.midX - WINDOW_SIZE.width / 2, y: s.frame.maxY - WINDOW_SIZE.height, width: WINDOW_SIZE.width, height: WINDOW_SIZE.height),
                          styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            p.level = .statusBar
            p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = false
            p.isMovable = false
            p.hidesOnDeactivate = false
            p.becomesKeyOnlyIfNeeded = true
            win = p
        } else {
            let w = NSWindow(contentRect: NSRect(origin: .zero, size: WINDOW_SIZE), styleMask: [.titled, .closable, .miniaturizable, .resizable],
                             backing: .buffered, defer: false)
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
            w.backgroundColor = .black
            w.appearance = NSAppearance(named: .darkAqua)
            w.minSize = NSSize(width: 520, height: 360)
            w.setFrameAutosaveName("DevNotchWindow")
            if w.frame.origin == .zero { w.center() }
            w.delegate = self
            win = w
        }
        win.isReleasedWhenClosed = false
        web.removeFromSuperview()
        web.frame = win.contentView!.bounds
        win.contentView!.addSubview(web)
        old?.orderOut(nil)
        inside = false
        show()
    }
    func show() {
        if mode == "notch" { win.orderFrontRegardless() }
        else { NSApp.activate(ignoringOtherApps: true); win.makeKeyAndOrderFront(nil) }
    }
    // Closing the window only hides it: the menu bar item brings it back.
    func windowShouldClose(_ w: NSWindow) -> Bool { w.orderOut(nil); return false }

    // Links open in the default browser, never inside the app.
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, ["http", "https"].contains(u.scheme ?? "") { NSWorkspace.shared.open(u); return decisionHandler(.cancel) }
        decisionHandler(.allow)
    }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { w.reload() }

    func userContentController(_ uc: WKUserContentController, didReceive m: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
        guard let b = m.body as? [String: Any], let op = b["op"] as? String else { return replyHandler(nil, "EINVAL: bad message") }
        let path = expandPath(b["p"] as? String ?? "")
        let fm = FileManager.default
        switch op {
        case "exec":
            let cmd = b["cmd"] as? String ?? "", timeout = (b["timeout"] as? Double ?? 20000) / 1000
            DispatchQueue.global().async { let r = run(cmd, timeout: timeout); DispatchQueue.main.async { replyHandler(r, nil) } }
        case "readdir":
            do {
                let names = try fm.contentsOfDirectory(atPath: path)
                replyHandler(names.map { name -> [String: Any] in
                    let t = (try? fm.attributesOfItem(atPath: path + "/" + name))?[.type] as? FileAttributeType
                    return ["name": name, "isFile": t == .typeRegular, "isDirectory": t == .typeDirectory, "isSymbolicLink": t == .typeSymbolicLink]
                }, nil)
            } catch { replyHandler(nil, fsError(path, error)) }
        case "readFile":
            do { replyHandler(try String(contentsOfFile: path, encoding: .utf8), nil) } catch { replyHandler(nil, fsError(path, error)) }
        case "stat":
            do {
                let a = try fm.attributesOfItem(atPath: path), t = a[.type] as? FileAttributeType
                let ms = ((a[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0) * 1000
                replyHandler(["size": (a[.size] as? NSNumber)?.doubleValue ?? 0, "mtimeMs": ms, "ctimeMs": ms, "birthtimeMs": ((a[.creationDate] as? Date)?.timeIntervalSince1970 ?? 0) * 1000,
                              "mode": (a[.posixPermissions] as? NSNumber)?.intValue ?? 0, "isFile": t == .typeRegular, "isDirectory": t == .typeDirectory, "isSymbolicLink": t == .typeSymbolicLink], nil)
            } catch { replyHandler(nil, fsError(path, error)) }
        case "exists":
            replyHandler(fm.fileExists(atPath: path), nil)
        case "mode":
            replyHandler(mode, nil)
        case "setOptions":
            // frame:false means the notch layout, anything else the window; a change rebuilds the window and reloads the page
            let want = ((b["o"] as? [String: Any])?["frame"] as? Bool) == false ? "notch" : "window"
            if want == mode { return replyHandler(["applied": "now", "reloading": false], nil) }
            mode = want
            UserDefaults.standard.set(mode, forKey: "mode")
            replyHandler(["applied": "now", "reloading": true], nil)
            DispatchQueue.main.async { self.makeWindow(); self.web.reload() }
        case "displays":
            replyHandler(NSScreen.screens.map { s -> [String: Any] in
                let notch = s.safeAreaInsets.top
                // the camera housing's width: the screen minus the usable strips either side of it
                let notchWidth = notch > 0 ? s.frame.width - s.auxiliaryTopLeftArea!.width - s.auxiliaryTopRightArea!.width : 0
                let id = (s.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.intValue ?? 0
                // On the notch screen the work area is the whole screen: the panel may cover the menu bar there.
                return ["id": id, "label": s.localizedName, "bounds": topLeft(s.frame), "workArea": topLeft(notch > 0 ? s.frame : s.visibleFrame),
                        "internal": notch > 0, "notch": Double(notch), "notchWidth": Double(notchWidth), "scaleFactor": Double(s.backingScaleFactor)]
            }, nil)
        case "setBounds" where mode == "notch":
            let nb = b["b"] as? [String: Double] ?? [:]
            hit = NSSize(width: nb["width"] ?? hit.width, height: nb["height"] ?? hit.height)
            replyHandler(nil, nil)
        case "setBounds":
            let cur = topLeft(win.frame), nb = b["b"] as? [String: Double] ?? [:]
            let x = nb["x"] ?? cur["x"]!, y = nb["y"] ?? cur["y"]!, w = nb["width"] ?? cur["width"]!, h = nb["height"] ?? cur["height"]!
            win.setFrame(NSRect(x: x, y: Double(primaryHeight) - y - h, width: w, height: h), display: true, animate: false)
            replyHandler(nil, nil)
        case "getBounds":
            replyHandler(topLeft(mode == "notch" ? hitRect() : win.frame), nil)
        case "show":
            show(); replyHandler(nil, nil)
        case "hide":
            win.orderOut(nil); replyHandler(nil, nil)
        case "openPath":
            NSWorkspace.shared.open(URL(fileURLWithPath: path)); replyHandler(nil, nil)
        case "reveal":
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]); replyHandler(nil, nil)
        case "trash":
            do { try fm.trashItem(at: URL(fileURLWithPath: path), resultingItemURL: nil); replyHandler(nil, nil) } catch { replyHandler(nil, fsError(path, error)) }
        case "clip":
            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(b["t"] as? String ?? "", forType: .string); replyHandler(nil, nil)
        case "tray":
            setTray(b); replyHandler(true, nil)
        case "trayRemove":
            if let s = status { NSStatusBar.system.removeStatusItem(s); status = nil }
            replyHandler(nil, nil)
        default:
            replyHandler(nil, "ENOSYS: \(op) is not available in Dev Notch")
        }
    }

    func setTray(_ b: [String: Any]) {
        if status == nil { status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength) }
        guard let button = status?.button else { return }
        button.title = b["title"] as? String ?? ""
        button.toolTip = b["tip"] as? String
        if let icon = b["icon"] as? String, let comma = icon.firstIndex(of: ","),
           let data = Data(base64Encoded: String(icon[icon.index(after: comma)...])), let img = NSImage(data: data) {
            img.size = NSSize(width: 18, height: 18); img.isTemplate = true
            button.image = img; button.imagePosition = .imageLeft
        }
        let menu = buildMenu(b["menu"] as? [[String: Any]] ?? [])
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Quit Dev Notch", action: #selector(NSApplication.terminate(_:)), keyEquivalent: ""))
        status?.menu = menu
    }
    func buildMenu(_ items: [[String: Any]]) -> NSMenu {
        let menu = NSMenu()
        menu.autoenablesItems = false
        for it in items {
            if it["type"] as? String == "separator" { menu.addItem(.separator()); continue }
            let mi = NSMenuItem(title: it["label"] as? String ?? "", action: nil, keyEquivalent: "")
            mi.isEnabled = it["enabled"] as? Bool ?? true
            mi.state = (it["checked"] as? Bool ?? false) ? .on : .off
            if let id = it["id"] as? String { mi.representedObject = id; mi.target = self; mi.action = #selector(trayClick(_:)) }
            if let sub = it["submenu"] as? [[String: Any]] { mi.submenu = buildMenu(sub) }
            menu.addItem(mi)
        }
        return menu
    }
    @objc func trayClick(_ mi: NSMenuItem) {
        guard let id = mi.representedObject as? String else { return }
        web.evaluateJavaScript("window.__pcTrayClick && window.__pcTrayClick(\(id.debugDescription))")
    }
}

let supportDir = NSHomeDirectory() + "/Library/Application Support/dev-notch"
try? FileManager.default.createDirectory(atPath: supportDir, withIntermediateDirectories: true)
// The download opens at login through its own LaunchAgent, written once on first launch (DevNotchLabel in Info.plist;
// the dev build has none, since build.sh writes its plist). Settings' Open at login flips RunAtLoad in it.
if let label = Bundle.main.object(forInfoDictionaryKey: "DevNotchLabel") as? String {
    let plist = NSHomeDirectory() + "/Library/LaunchAgents/\(label).plist"
    let exe = Bundle.main.executablePath ?? CommandLine.arguments[0]
    var cur = (NSDictionary(contentsOfFile: plist) as? [String: Any]) ?? [:]
    // first launch, or the app was moved since: point the login item at this copy
    if (cur["ProgramArguments"] as? [String])?.first != exe {
        if cur.isEmpty {
            cur = ["Label": label, "RunAtLoad": true, "ProcessType": "Interactive", "KeepAlive": ["SuccessfulExit": false],
                   "StandardErrorPath": NSHomeDirectory() + "/Library/Logs/dev-notch.log"]
        }
        cur["ProgramArguments"] = [exe]
        try? FileManager.default.createDirectory(atPath: NSHomeDirectory() + "/Library/LaunchAgents", withIntermediateDirectories: true)
        (cur as NSDictionary).write(toFile: plist, atomically: true)
    }
}

// One Dev Notch at a time: a second copy (opened from Finder, or a leftover) would draw a second notch. Exit 0 so launchd doesn't restart it.
let lockFd = open(supportDir + "/app.lock", O_CREAT | O_RDWR, 0o600)
if lockFd < 0 || flock(lockFd, LOCK_EX | LOCK_NB) != 0 { exit(0) }

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory) // no Dock icon; the menu bar item and the notch are the way in
app.run()
