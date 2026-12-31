// Dev Notch: shows poll-control.html either in a borderless panel above the menu bar, over the MacBook notch,
// or in an ordinary window. The page is the same file the Claude artifact publishes, loaded from disk, so edits
// need no republish and nothing asks for permission. shim.js gives the page the subset of the artifact `desktop`
// API it uses (exec, fs, window bounds and layout, displays, tray, clipboard), answered here.
// Build: ./build.sh for this Mac, ./build.sh --release for the download (dist/).
import Cocoa
import WebKit
import UserNotifications
import EventKit
import QuickLookThumbnailing

let home = FileManager.default.homeDirectoryForCurrentUser.path
let here = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath().deletingLastPathComponent()
let resources = here.deletingLastPathComponent().appendingPathComponent("Resources").path
// a path argument loads that page (the dev build points at the source folder); the download loads its own bundled copy
let pagePath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1]
    : (Bundle.main.object(forInfoDictionaryKey: "DevNotchPage") as? String) ?? resources + "/index.html"
let WINDOW_SIZE = NSSize(width: 680, height: 480)

func expandPath(_ p: String) -> String {
    if p.hasPrefix("~/") { return home + p.dropFirst(1) }
    return p.hasPrefix("/") ? p : home + "/" + p
}
// what a file chip shows: {path, name, size, thumb: a small PNG as base64, "" when macOS can't draw one}
func fileCards(_ urls: [URL], _ done: @escaping ([[String: Any]]) -> Void) {
    var out = urls.map { u -> [String: Any] in
        ["path": u.path, "name": u.lastPathComponent, "size": (try? u.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0, "thumb": ""]
    }
    let g = DispatchGroup()
    for (i, u) in urls.enumerated() {
        g.enter()
        let r = QLThumbnailGenerator.Request(fileAt: u, size: CGSize(width: 34, height: 26), scale: 2, representationTypes: .thumbnail)
        QLThumbnailGenerator.shared.generateBestRepresentation(for: r) { t, _ in
            let png = t.flatMap { NSBitmapImageRep(cgImage: $0.cgImage).representation(using: .png, properties: [:]) }?.base64EncodedString() ?? ""
            DispatchQueue.main.async { out[i]["thumb"] = png; g.leave() }
        }
    }
    g.notify(queue: .main) { done(out) }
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

func screenID(_ s: NSScreen) -> Int { (s.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.intValue ?? 0 }

// whether a picture shows anything on the bar's black
func hasInk(_ img: NSImage) -> Bool {
    guard let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return false }
    var px = [UInt8](repeating: 0, count: cg.width * cg.height)
    return px.withUnsafeMutableBytes { b in
        guard let c = CGContext(data: b.baseAddress, width: cg.width, height: cg.height, bitsPerComponent: 8, bytesPerRow: cg.width,
                                space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return true }
        c.draw(cg, in: CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
        return b.contains { $0 > 40 }
    }
}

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

// Calendar (Enes's pick A + macOS Calendar, Dec 2026, design/calendar-options.html): the events of every calendar this Mac's
// Calendar has (Google through Internet Accounts), read-only, from the start of today for `days` days. Each read also writes
// dev-notch/calendar.json for the daily brief job (calendar-brief.py), which has no Calendar access of its own: when the events
// changed, or every 10 minutes so its age says how fresh it is.
let eventStore = EKEventStore()
var calLast = Data(), calWrote = Date.distantPast
func calendarEvents(days: Double, done: @escaping (Any?, String?) -> Void) {
    let read = {
        let start = Calendar.current.startOfDay(for: Date()), end = start.addingTimeInterval(days * 86400)
        let hex = { (c: CGColor?) -> String in
            guard let c = c.flatMap({ NSColor(cgColor: $0)?.usingColorSpace(.sRGB) }) else { return "" }
            return String(format: "#%02x%02x%02x", Int(c.redComponent * 255), Int(c.greenComponent * 255), Int(c.blueComponent * 255))
        }
        let list = eventStore.events(matching: eventStore.predicateForEvents(withStart: start, end: end, calendars: nil)).map { e -> [String: Any] in
            let people = (e.attendees ?? []).map { p -> [String: Any] in ["name": p.name ?? "", "status": p.participantStatus.rawValue, "me": p.isCurrentUser] }
            return ["id": "\(e.eventIdentifier ?? "")@\(Int(e.startDate.timeIntervalSince1970))", "title": e.title ?? "",
                    "start": e.startDate.timeIntervalSince1970, "end": e.endDate.timeIntervalSince1970, "allDay": e.isAllDay,
                    "cal": e.calendar?.title ?? "", "color": hex(e.calendar?.cgColor), "loc": e.location ?? "",
                    "notes": String((e.notes ?? "").prefix(800)), "url": e.url?.absoluteString ?? "", "people": people,
                    "org": e.organizer?.name ?? "", "mine": e.organizer?.isCurrentUser ?? false,
                    "free": e.availability == .free, "canceled": e.status == .canceled]
        }
        if let d = try? JSONSerialization.data(withJSONObject: list, options: [.sortedKeys]), d != calLast || Date().timeIntervalSince(calWrote) > 600 {
            calLast = d; calWrote = Date()
            try? d.write(to: URL(fileURLWithPath: supportDir + "/calendar.json"), options: .atomic)
        }
        done(["events": list], nil)
    }
    // 3 is .fullAccess on macOS 14 and .authorized before it; 0 is .notDetermined
    switch EKEventStore.authorizationStatus(for: .event).rawValue {
    case 3: read()
    case 0:
        let then = { (ok: Bool, _: Error?) in ok ? read() : done(["denied": true], nil) }
        if #available(macOS 14, *) { eventStore.requestFullAccessToEvents(completion: then) } else { eventStore.requestAccess(to: .event, completion: then) }
    default: done(["denied": true], nil)
    }
}

// Remembers the last mouse-down so a drag the page asks for (desktop.window.drag) can hand it to performDrag.
final class Web: WKWebView {
    var lastDown: NSEvent?
    override func mouseDown(with e: NSEvent) { lastDown = e; super.mouseDown(with: e) }
}

final class Panel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

// Integrated terminal (Enes's pick B, Dec 2026, design/terminal-options.html): shells and commands in pseudo-terminals the app
// owns, so they outlive the page (parking, reloads). The page draws them with xterm.js; output reaches it as window.pcPty(id, b64).
// Scripts open one by dropping a file in dev-notch/term/ (line 1 cwd, 2 title, 3 from, the rest the command); app.pid there
// tells them Dev Notch is running (else they fall back to Terminal or run headless).
let termDir = home + "/Library/Application Support/dev-notch/term"
final class Pty {
    let id: Int, title: String, cmd: String, cwd: String, from: String, at = Date().timeIntervalSince1970 * 1000
    var pid: pid_t = -1, fd: Int32 = -1, code: Int32? = nil, ended: Double? = nil
    var out = Data() // typed or pasted, not taken by the terminal yet (its queue is about 1 KB)
    func flush() {
        while !out.isEmpty, fd >= 0 {
            let n = out.withUnsafeBytes { write(fd, $0.baseAddress!, $0.count) }
            if n > 0 { out = Data(out.dropFirst(n)) }
            else if n < 0 && errno == EINTR { continue }
            else if n < 0 && errno == EAGAIN { DispatchQueue.main.asyncAfter(deadline: .now() + 0.01) { [weak self] in self?.flush() }; return }
            else { out = Data() }
        }
    }
    var key: String { "\(Int(at))-\(id)" } // its row in the history
    var kept = 0 // history: 1 its row was written, 2 it was closed
    var buf = Data(), src: DispatchSourceRead?, proc: DispatchSourceProcess?
    init(id: Int, title: String, cmd: String, cwd: String, from: String) { self.id = id; self.title = title; self.cmd = cmd; self.cwd = cwd; self.from = from }
    var info: [String: Any] {
        ["id": id, "key": key, "title": title, "cmd": cmd, "cwd": cwd, "from": from, "at": at, "pid": Int(pid), "ended": ended ?? NSNull(), "code": code.map { Int($0) } ?? NSNull()]
    }
}
var ptys: [Int: Pty] = [:], ptyNext = 1
// The history (Enes's pick, Dec 2026, design/terminal-history-options.html): notchdb.py keeps a row per terminal and its masked output,
// 7 days. The output reaches it on stdin, so nothing unmasked touches the disk. The page says where the script is (ptyStore).
var ptyStore = ""
let ptyStoreQ = DispatchQueue(label: "pty-store") // one at a time: a terminal's row is there before it closes
func ptyDB(_ args: [String], _ input: Data) {
    let p = Process(), i = Pipe()
    p.executableURL = URL(fileURLWithPath: ptyStore); p.arguments = args
    p.standardInput = i; p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
    _ = fcntl(i.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1) // a script that failed early must not take the app with it
    guard (try? p.run()) != nil else { return }
    try? i.fileHandleForWriting.write(contentsOf: input)
    try? i.fileHandleForWriting.close()
    p.waitUntilExit()
}
func ptyKeep(_ p: Pty, quitting: Bool = false) {
    guard !ptyStore.isEmpty else { return } // kept once the page has said where the script is
    if p.kept == 0 {
        p.kept = 1
        let d = (try? JSONSerialization.data(withJSONObject: ["key": p.key, "at": p.at, "title": p.title, "cmd": p.cmd, "cwd": p.cwd, "from": p.from])) ?? Data()
        ptyStoreQ.async { ptyDB(["--term-open"], d) }
    }
    if p.kept == 1, p.ended != nil || quitting {
        p.kept = 2
        let args = ["--term-close", p.key, "\(quitting && p.ended == nil ? -1 : p.code ?? -1)", "\(Int(p.ended ?? Date().timeIntervalSince1970 * 1000))"], out = p.buf
        ptyStoreQ.async { ptyDB(args, out); DispatchQueue.main.async { ptyPush("window.pcPtyKept && window.pcPtyKept()") } }
    }
}
var ptyPush: (String) -> Void = { _ in } // evaluates JS in the main page
let PTY_KEEP = 1 << 20 // output kept per terminal for re-attaching

func ptyOpen(cmd: String, cwd: String, title: String, from: String, cols: Int, rows: Int) -> Pty? {
    let shell = ProcessInfo.processInfo.environment["SHELL"].flatMap { $0.isEmpty ? nil : $0 } ?? "/bin/zsh"
    // a login, interactive shell, so PATH, nvm and aliases match what you get in Terminal
    let args = cmd.isEmpty ? [shell, "-l"] : [shell, "-l", "-i", "-c", cmd]
    var env = ProcessInfo.processInfo.environment
    env["TERM"] = "xterm-256color"; env["COLORTERM"] = "truecolor"; env["TERM_PROGRAM"] = "DevNotch"
    if env["LANG"] == nil { env["LANG"] = "en_US.UTF-8" }
    // the app runs under launchd: without these the scripts would think launchd ran them and send their output to the job log
    env.removeValue(forKey: "DEV_NOTCH_JOB"); env.removeValue(forKey: "XPC_SERVICE_NAME")
    let dir = FileManager.default.fileExists(atPath: expandPath(cwd)) ? expandPath(cwd) : home
    // everything the child needs is built before the fork: after it only async-signal-safe calls are allowed
    let cArgs = args.map { strdup($0) } + [nil], cEnv = env.map { strdup("\($0.key)=\($0.value)") } + [nil], cDir = strdup(dir), cShell = strdup(shell)
    defer { (cArgs + cEnv).forEach { free($0) }; free(cDir); free(cShell) }
    var ws = winsize(ws_row: UInt16(max(rows, 5)), ws_col: UInt16(max(cols, 20)), ws_xpixel: 0, ws_ypixel: 0)
    var master: Int32 = -1
    let pid = forkpty(&master, nil, nil, &ws)
    if pid < 0 { return nil }
    if pid == 0 { chdir(cDir); execve(cShell, cArgs, cEnv); _exit(127) }
    let p = Pty(id: ptyNext, title: title.isEmpty ? (cmd.isEmpty ? (shell as NSString).lastPathComponent : cmd) : title, cmd: cmd, cwd: dir, from: from)
    ptyNext += 1; p.pid = pid; p.fd = master
    _ = fcntl(master, F_SETFD, FD_CLOEXEC) // the next terminal's child must not hold this one open
    _ = fcntl(master, F_SETFL, fcntl(master, F_GETFL) | O_NONBLOCK)
    let s = DispatchSource.makeReadSource(fileDescriptor: master, queue: .main)
    s.setEventHandler {
        var chunk = [UInt8](repeating: 0, count: 65536)
        let n = read(master, &chunk, chunk.count)
        if n > 0 {
            p.buf.append(contentsOf: chunk[0..<n])
            if p.buf.count > PTY_KEEP { // drop the oldest output, from a line start so replay doesn't begin mid-sequence
                let cut = p.buf.count - PTY_KEEP
                let nl = p.buf[(p.buf.startIndex + cut)...].firstIndex(of: 10).map { $0 + 1 } ?? p.buf.startIndex + cut
                p.buf = Data(p.buf[nl...])
            }
            ptyPush("window.pcPty && window.pcPty(\(p.id), \"\(Data(chunk[0..<n]).base64EncodedString())\")")
        } else if n == 0 || (errno != EAGAIN && errno != EINTR) { s.cancel() } // every writer closed the terminal
    }
    s.setCancelHandler { close(master); p.fd = -1 }
    s.resume(); p.src = s
    let pr = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: .main)
    pr.setEventHandler {
        var st: Int32 = 0
        waitpid(pid, &st, 0)
        // exited normally: its code; killed: 128 + the signal, as shells report it
        p.code = (st & 0x7f) == 0 ? (st >> 8) & 0xff : 128 + (st & 0x7f); p.ended = Date().timeIntervalSince1970 * 1000
        pr.cancel()
        // a background child (nohup) may keep the terminal open; the shell is done, so stop reading after what's queued
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { p.src?.cancel(); ptyKeep(p) }
        ptyPush("window.pcPtyEnd && window.pcPtyEnd(\(p.id), \(p.code ?? -1))")
    }
    pr.resume(); p.proc = pr
    ptys[p.id] = p
    ptyKeep(p)
    ptyPush("window.pcPtyNew && window.pcPtyNew(\(p.id))")
    return p
}
func ptyKill(_ p: Pty) {
    guard p.ended == nil else { return }
    kill(-p.pid, SIGHUP); kill(p.pid, SIGHUP) // its whole process group: forkpty made the shell a session leader
    DispatchQueue.main.asyncAfter(deadline: .now() + 3) { if p.ended == nil { kill(-p.pid, SIGKILL); kill(p.pid, SIGKILL) } }
}
// requests from scripts: a file per terminal in termDir, read and removed here
func ptyRequests() {
    let fm = FileManager.default
    for name in ((try? fm.contentsOfDirectory(atPath: termDir)) ?? []).sorted() where name.hasSuffix(".req") {
        let f = termDir + "/" + name
        let text = (try? String(contentsOfFile: f, encoding: .utf8)) ?? ""
        try? fm.removeItem(atPath: f)
        let l = text.components(separatedBy: "\n")
        guard l.count >= 4 else { continue }
        let cmd = l[3...].joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        if !cmd.isEmpty { _ = ptyOpen(cmd: cmd, cwd: l[0], title: l[1], from: l[2], cols: 100, rows: 30) }
    }
}
var termWatch: DispatchSourceFileSystemObject?
func ptyWatch() {
    try? FileManager.default.createDirectory(atPath: termDir, withIntermediateDirectories: true)
    try? "\(getpid())".write(toFile: termDir + "/app.pid", atomically: true, encoding: .utf8)
    let dfd = open(termDir, O_EVTONLY)
    guard dfd >= 0 else { return }
    let s = DispatchSource.makeFileSystemObjectSource(fileDescriptor: dfd, eventMask: .write, queue: .main)
    s.setEventHandler { ptyRequests() }
    s.resume(); termWatch = s
    ptyRequests()
}

// one above the menu bar macOS draws over a full screen app: at the same level it covered the bar on the MacBook (Dec 28, 2026)
let BAR_LEVEL = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 1)

// A desktop switch slides every ordinary window along, also one that joins all desktops, so on the MacBook the bar left the screen
// and jumped back (Enes's report, Dec 28, 2026). Windows in a space of our own stay put. Level 0 is the desktops' own, so menus
// still open above the bar. The calls are private: without them the bar slides again and nothing else changes.
let holdStill: ((NSWindow) -> Void)? = {
    func fn<T>(_ name: String, _ type: T.Type) -> T? { dlsym(UnsafeMutableRawPointer(bitPattern: -2), name).map { unsafeBitCast($0, to: type) } } // -2: RTLD_DEFAULT
    guard let conn = fn("_CGSDefaultConnection", (@convention(c) () -> Int32).self),
          let create = fn("CGSSpaceCreate", (@convention(c) (Int32, Int, CFDictionary?) -> UInt64).self),
          let level = fn("CGSSpaceSetAbsoluteLevel", (@convention(c) (Int32, UInt64, Int32) -> Void).self),
          let show = fn("CGSShowSpaces", (@convention(c) (Int32, CFArray) -> Void).self),
          let add = fn("CGSAddWindowsToSpaces", (@convention(c) (Int32, CFArray, CFArray) -> Void).self) else { return nil }
    let c = conn(), id = create(c, 1, nil)
    guard id != 0 else { return nil }
    level(c, id, 0); show(c, [id] as CFArray)
    return { add(c, [$0.windowNumber] as CFArray, [id] as CFArray) }
}()

final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, WKScriptMessageHandlerWithReply, WKNavigationDelegate, UNUserNotificationCenterDelegate {
    var win: NSWindow!
    var web: Web!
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
        UNUserNotificationCenter.current().delegate = self
        let uc = WKUserContentController()
        uc.addScriptMessageHandler(self, contentWorld: .page, name: "pc")
        let label = (Bundle.main.object(forInfoDictionaryKey: "DevNotchLabel") as? String) ?? Bundle.main.bundleIdentifier ?? ""
        let shim = "window.__pcRes = \(resources.debugDescription); window.__pcLabel = \(label.debugDescription);\n" + ((try? String(contentsOfFile: resources + "/shim.js", encoding: .utf8)) ?? "")
        uc.addUserScript(WKUserScript(source: shim, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let cfg = WKWebViewConfiguration()
        cfg.userContentController = uc
        cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")
        web = Web(frame: NSRect(origin: .zero, size: WINDOW_SIZE), configuration: cfg)
        web.autoresizingMask = [.width, .height]
        web.setValue(false, forKey: "drawsBackground")
        web.navigationDelegate = self
        makeWindow()
        let url = URL(fileURLWithPath: pagePath)
        web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        ptyPush = { [weak self] js in self?.web.evaluateJavaScript(js) }
        ptyWatch()

        // A non-key panel gets no hover events, so in notch mode the pointer is watched here and passed to the page.
        // It checks every 80ms only while the pointer is near the bar or the panel is open; otherwise once a second,
        // and a global mouse-move monitor (no permission needed) wakes it as soon as the pointer heads for the notch.
        watchTimer(fast: false)
        NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved, .leftMouseDragged]) { [weak self] _ in
            guard let self = self else { return }
            self.follow()
            guard !self.fastWatch, self.near() else { return }
            self.watch(); self.watchTimer(fast: true)
        }
        // a monitor plugged in or the lid closed: the notch moves to the screen it belongs on (macOS sends several in a row)
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            self?.screenWork?.cancel()
            let w = DispatchWorkItem { [weak self] in
                guard let self = self, self.mode == "notch", !NSScreen.screens.isEmpty, self.screensKey() != self.screensWere else { return }
                if self.win.frame != self.notchFrame() { self.makeWindow() } else { self.syncCopies() }
                self.web.evaluateJavaScript("window.pcScreens && window.pcScreens()")
            }
            self?.screenWork = w
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5, execute: w)
        }
        // an app went full screen or left it: looked at again a second later, since some windows grow after the switch
        for name in [NSWorkspace.activeSpaceDidChangeNotification, NSWorkspace.didActivateApplicationNotification] {
            NSWorkspace.shared.notificationCenter.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.showBars()
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self?.showBars() }
            }
        }
        // nothing to show while the screen sleeps or is locked: the page stops refreshing until it wakes
        let ws = NSWorkspace.shared.notificationCenter, dn = DistributedNotificationCenter.default()
        for (c, name, v) in [(ws, NSWorkspace.screensDidSleepNotification, true), (ws, NSWorkspace.screensDidWakeNotification, false),
                             (dn, Notification.Name("com.apple.screenIsLocked"), true), (dn, Notification.Name("com.apple.screenIsUnlocked"), false)] as [(NotificationCenter, Notification.Name, Bool)] {
            c.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.web.evaluateJavaScript("window.pcAsleep && window.pcAsleep(\(v))")
                self?.asleep = v; self?.trayStep()
            }
        }
    }

    var screenWork: DispatchWorkItem?
    var watchT: Timer?, fastWatch = false
    func near() -> Bool {
        let h = hitRect()
        return h.height >= 60 || NSMouseInRect(NSEvent.mouseLocation, h.insetBy(dx: -150, dy: -150), false)
    }
    func watchTimer(fast: Bool) {
        if watchT != nil && fast == fastWatch { return }
        watchT?.invalidate(); fastWatch = fast
        let t = Timer(timeInterval: fast ? 0.08 : 1, repeats: true) { [weak self] _ in self?.watch() }
        t.tolerance = fast ? 0.02 : 0.3 // lets macOS batch the wake-ups
        RunLoop.main.add(t, forMode: .common); watchT = t
    }
    func watch() {
        guard mode == "notch", win.isVisible else { return }
        follow()
        if moving || win.alphaValue == 0 { win.ignoresMouseEvents = true; return watchTimer(fast: false) }
        watchTimer(fast: near())
        let hit = hitRect(), at = NSEvent.mouseLocation, now = NSMouseInRect(at, hit, false)
        // clicks outside the visible pill or panel go through to the apps below
        if win.ignoresMouseEvents == now { win.ignoresMouseEvents = !now }
        if now != inside { inside = now; web.evaluateJavaScript("window.pcHover && window.pcHover(\(now), \(Int(at.x - hit.minX)))") }
        // while collapsed, moving off the cup onto the rest of the pill still opens it
        else if now && hit.height < 60 { web.evaluateJavaScript("window.pcHover && window.pcHover(true, \(Int(at.x - hit.minX)))") }
        // while open, the pointer's spot in the page stands in for CSS :hover (see pcPoint in the page)
        if now && hit.height >= 60 {
            let pt = [Int(at.x - hit.minX), Int(hit.maxY - at.y)]
            if pt != lastPt { lastPt = pt; web.evaluateJavaScript("window.pcPoint && window.pcPoint(\(pt[0]), \(pt[1]))") }
        } else if !lastPt.isEmpty { lastPt = []; web.evaluateJavaScript("window.pcPoint && window.pcPoint(-1, -1)") }
    }

    // the open panel grows with the monitor (Enes's ask, Dec 24, 2026): 45% of its width, which is 680 on a 14" MacBook, up to 1200
    func panelWidth(_ s: NSScreen) -> CGFloat { min(1200, max(WINDOW_SIZE.width, (s.frame.width * 0.225).rounded() * 2)) } // even, so it stays centred on whole pixels
    // as tall as the screen allows (less room for the Dock): the open panel's height is the page's choice, per tab, within it
    func notchFrame() -> NSRect {
        let s = liveScreen(), size = NSSize(width: panelWidth(s), height: max(WINDOW_SIZE.height, min(s.frame.height - 90, 1100)))
        return NSRect(x: s.frame.midX - size.width / 2, y: s.frame.maxY - size.height, width: size.width, height: size.height)
    }
    // A bar on every monitor (Enes's pick A, Dec 2026, design/monitors-options.html). There is one page: its panel moves to the
    // monitor the pointer is on while the bar is closed. The other monitors show a still picture of the closed bar, taken again
    // only when the bar changed (setBars). Not a web view each: two of them took 40 MB and 11% CPU (Enes's ask, Dec 17, 2026).
    var live: Int?, moving = false, screensWere = ""
    var copies: [Int: NSPanel] = [:]
    var barSize: [String: [String: Any]] = [:], barParts: [NSImage?] = [nil, nil] // each monitor's bar size; the bar's two halves
    var liveFrame = NSRect.zero // the panel's monitor, so a pointer move within it costs nothing
    func liveScreen() -> NSScreen { NSScreen.screens.first { screenID($0) == live } ?? notchScreen() }
    func screensKey() -> String { NSScreen.screens.map { "\(screenID($0)) \($0.frame) \($0.safeAreaInsets.top)" }.joined(separator: ";") }
    func follow() {
        guard mode == "notch", !moving, hit.height < 60, !NSMouseInRect(NSEvent.mouseLocation, liveFrame, false), win.isVisible,
              let s = NSScreen.screens.first(where: { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) }), screenID(s) != screenID(liveScreen()) else { return }
        moving = true; inside = false; lastPt = []
        web.evaluateJavaScript("window.pcHover && window.pcHover(false)")
        showBars() // the picture takes over on the monitor it leaves
        win.alphaValue = 0; win.ignoresMouseEvents = true // hidden until the page has drawn itself for this monitor; the picture shows meanwhile
        live = screenID(s); liveFrame = s.frame
        win.setFrame(notchFrame(), display: true)
        web.callAsyncJavaScript("if (window.pcScreens) await window.pcScreens(); await new Promise(r => setTimeout(r, 60))", in: nil, in: .page) { [weak self] _ in
            self?.moving = false; self?.showBars(); self?.watch()
        }
    }
    // On a monitor without a camera the bar hides while an app is full screen there: a window exactly as big as the monitor.
    func fullScreen(_ s: NSScreen) -> Bool {
        guard s.safeAreaInsets.top == 0 else { return false }
        let f = topLeft(s.frame)
        let ws = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return ws.contains { w in
            guard w[kCGWindowLayer as String] as? Int == 0, let b = w[kCGWindowBounds as String] as? [String: Double] else { return false }
            return b["X"] == f["x"] && b["Y"] == f["y"] && b["Width"] == f["width"] && b["Height"] == f["height"]
        }
    }
    // Mission Control hides transient windows but not those in a space of our own, so this unseen one tells when it's open
    lazy var marker: NSPanel = {
        let p = NSPanel(contentRect: NSRect(origin: notchScreen().frame.origin, size: NSSize(width: 2, height: 2)), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.level = .statusBar
        p.collectionBehavior = [.canJoinAllSpaces, .transient, .fullScreenAuxiliary, .ignoresCycle]
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = false
        p.hidesOnDeactivate = false; p.ignoresMouseEvents = true; p.isReleasedWhenClosed = false
        NotificationCenter.default.addObserver(forName: NSWindow.didChangeOcclusionStateNotification, object: p, queue: .main) { [weak self] _ in self?.showBars() }
        p.orderFrontRegardless()
        return p
    }()
    func missionControl() -> Bool {
        let w = CGWindowListCopyWindowInfo([.optionIncludingWindow], CGWindowID(marker.windowNumber)) as? [[String: Any]]
        return w?.first.map { $0[kCGWindowIsOnscreen as String] as? Bool != true } ?? false
    }
    func showBars() {
        guard mode == "notch", win != nil else { return }
        if missionControl() { win.alphaValue = 0; copies.values.forEach { $0.alphaValue = 0 }; return }
        let at = screenID(liveScreen())
        for s in NSScreen.screens { if let c = copies[screenID(s)] { c.alphaValue = screenID(s) == at && !moving || fullScreen(s) ? 0 : 1 } }
        // an open panel always shows: a notification's click may open it over a full screen app
        if !moving { win.alphaValue = hit.height < 60 && fullScreen(liveScreen()) ? 0 : 1 }
    }
    func syncCopies() {
        screensWere = screensKey(); liveFrame = liveScreen().frame
        let want = mode == "notch" && NSScreen.screens.count > 1 ? NSScreen.screens : []
        for (id, c) in copies where !want.contains(where: { screenID($0) == id }) { c.orderOut(nil); copies[id] = nil }
        for s in want where copies[screenID(s)] == nil {
            let p = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            p.level = BAR_LEVEL
            p.collectionBehavior = [.canJoinAllSpaces, .transient, .fullScreenAuxiliary, .ignoresCycle] // transient: hidden in Mission Control when holdStill is missing (else showBars does it)
            p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = false
            p.hidesOnDeactivate = false; p.ignoresMouseEvents = true; p.isReleasedWhenClosed = false
            p.contentView = NSImageView()
            copies[screenID(s)] = p
        }
        drawCopies()
        for c in copies.values { c.order(.below, relativeTo: win.windowNumber); holdStill?(c) }
        showBars()
    }
    // the bar's two halves as pictures, at twice the size so they stay sharp on a Retina screen when taken on an ordinary one.
    // The panel can move or open before a picture is ready, and then it shows an empty part of the page: such a picture is dropped
    // and the page asked again, or the other monitors kept a black bar until the bar next changed (Dec 24, 2026).
    var barTake = 0, barBlank = 0
    func takeBars(_ rects: [[Double]]) {
        barTake += 1
        let take = barTake, at = win.frame
        guard !moving, hit.height < 60 else { return retakeBars() }
        for (i, r) in rects.prefix(2).enumerated() {
            guard r.count == 4, r[2] >= 1, r[3] >= 1 else { barParts[i] = nil; drawCopies(); continue }
            let c = WKSnapshotConfiguration()
            c.rect = NSRect(x: r[0], y: r[1], width: r[2], height: r[3])
            c.snapshotWidth = NSNumber(value: r[2] * 2)
            web.takeSnapshot(with: c) { [weak self] img, _ in
                guard let self = self, take == self.barTake else { return } // a newer one is on its way
                guard !self.moving, self.win.frame == at, self.hit.height < 60 else { return self.retakeBars() }
                guard let img = img, hasInk(img) else {
                    self.barBlank += 1
                    NSLog("bar picture %d came out blank (%d in a row)", i, self.barBlank)
                    if self.barBlank <= 5 { self.retakeBars() }
                    return
                }
                self.barBlank = 0
                img.size = NSSize(width: r[2], height: r[3])
                self.barParts[i] = img; self.drawCopies()
            }
        }
    }
    func retakeBars() { web.evaluateJavaScript("window.pcBars && window.pcBars()") }
    func drawCopies() {
        for s in NSScreen.screens {
            guard let p = copies[screenID(s)], let b = barSize[String(screenID(s))], let w = b["w"] as? Double, let h = b["h"] as? Double else { continue }
            let parts = barParts, r: CGFloat = b["flat"] as? Bool == true ? 11 : 16
            p.setFrame(NSRect(x: s.frame.midX - w / 2, y: s.frame.maxY - h, width: w, height: h), display: false)
            (p.contentView as? NSImageView)?.image = NSImage(size: NSSize(width: w, height: h), flipped: false) { _ in
                NSColor.black.setFill()
                NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: w, height: h + r), xRadius: r, yRadius: r).fill() // only the bottom corners are round
                for (i, part) in parts.enumerated() {
                    guard let part = part else { continue }
                    part.draw(in: NSRect(x: i == 0 ? 14 : w - 14 - part.size.width, y: ((h - part.size.height) / 2).rounded(), width: part.size.width, height: part.size.height))
                }
                return true
            }
        }
    }
    // Notch: a borderless panel at BAR_LEVEL (above the menu bar). Window: an ordinary titled window.
    func makeWindow() {
        let old = win
        if mode == "notch" {
            // The panel stays at the open size so it never resizes (a resize repaints the page blank for a frame:
            // the flash on hover); the page reports the visible shape through setBounds, kept in hit.
            let s = liveScreen()
            hit = NSSize(width: 380, height: max(34, s.safeAreaInsets.top))
            let p = Panel(contentRect: notchFrame(),
                          styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            p.level = BAR_LEVEL
            p.collectionBehavior = [.canJoinAllSpaces, .transient, .fullScreenAuxiliary, .ignoresCycle] // transient: hidden in Mission Control when holdStill is missing (else showBars does it)
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = false
            p.isMovable = false
            p.hidesOnDeactivate = false
            p.becomesKeyOnlyIfNeeded = true
            win = p
            NSApp.setActivationPolicy(.accessory) // the notch is reached from the menu bar item: no Dock icon
            NSApp.mainMenu = notchMenu
        } else {
            // a real app window: the page draws its header beside the traffic lights (fullSizeContentView), the green
            // button enters full screen (an accessory app's windows only zoom), and it has a Dock icon, ⌘-Tab and the menu bar
            let w = NSWindow(contentRect: NSRect(origin: .zero, size: WINDOW_SIZE), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                             backing: .buffered, defer: false)
            w.collectionBehavior = [.fullScreenPrimary, .managed]
            w.tabbingMode = .disallowed
            NSApp.setActivationPolicy(.regular)
            NSApp.mainMenu = mainMenu
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
            w.backgroundColor = .black
            w.appearance = NSAppearance(named: .darkAqua)
            w.minSize = NSSize(width: 520, height: 360)
            // where you left it: AppKit's own restore moves the window to the active monitor, so the saved place ("x y w h …") is
            // used as it is while its title bar is on a connected one
            let was = (UserDefaults.standard.string(forKey: "NSWindow Frame DevNotchWindow") ?? "").split(separator: " ").compactMap { Double($0) }
            if !w.setFrameUsingName("DevNotchWindow") { w.center() }
            w.setFrameAutosaveName("DevNotchWindow")
            if was.count >= 4 {
                let r = NSRect(x: was[0], y: was[1], width: was[2], height: was[3])
                if NSScreen.screens.contains(where: { $0.visibleFrame.intersects(NSRect(x: r.minX, y: r.maxY - 34, width: r.width, height: 34)) }) { w.setFrame(r, display: false) }
            }
            w.delegate = self
            win = w
        }
        win.isReleasedWhenClosed = false
        web.removeFromSuperview()
        web.frame = win.contentView!.bounds
        win.contentView!.addSubview(web)
        old?.orderOut(nil)
        inside = false
        fitZoom()
        if moving { win.alphaValue = 0 } // switchMode or follow shows it once the page has drawn itself
        show()
        syncCopies()
    }
    // The page moves to the other layout's window without a reload (Enes's ask, Dec 17, 2026). A picture of what you see covers
    // the swap, then shrinks into the bar or grows into the window while it fades; the real window waits, invisible, for the page
    // to lay itself out (pcMode). With reduced motion, or nothing on screen to start from, it just switches.
    var afterFull: (() -> Void)?
    func switchMode(_ want: String, _ done: @escaping () -> Void) {
        if moving { return DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { self.switchMode(want, done) } }
        if want == mode { return done() }
        if mode == "window", win.styleMask.contains(.fullScreen) { // out of full screen first, or its empty space stays behind
            afterFull = { self.switchMode(want, done) }
            return win.toggleFullScreen(nil)
        }
        moving = true
        let from = mode == "notch" ? hitRect() : win.frame
        let swap = { (img: NSImage?) in
            let ghost = img.map { self.picture($0, from) }
            self.mode = want
            UserDefaults.standard.set(want, forKey: "mode")
            // the bar comes up on the monitor the pointer is on, where follow() would move it anyway
            if want == "notch", let s = NSScreen.screens.first(where: { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) }) { self.live = screenID(s) }
            self.lastPt = []
            self.makeWindow()
            ghost?.orderFrontRegardless() // changing the activation policy reorders the app's windows
            self.web.callAsyncJavaScript("if (window.pcMode) await window.pcMode(m); await new Promise(r => setTimeout(r, 60))", arguments: ["m": want], in: nil, in: .page) { _ in
                done()
                let end = { self.moving = false; self.win.alphaValue = 1; self.showBars(); self.watch() }
                guard let ghost = ghost else { return end() }
                let bar = want == "notch" && self.hit.height < 60 // the bar is there at once; a panel or window fades in
                if bar { self.win.alphaValue = 1 }
                NSAnimationContext.runAnimationGroup({ c in
                    c.duration = 0.3
                    c.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                    ghost.animator().setFrame(want == "notch" ? self.hitRect() : self.win.frame, display: true)
                    ghost.animator().alphaValue = 0
                    if !bar { self.win.animator().alphaValue = 1 }
                }, completionHandler: { ghost.orderOut(nil); end() })
            }
        }
        if !win.isVisible || win.isMiniaturized || win.alphaValue == 0 || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion { return swap(nil) }
        let c = WKSnapshotConfiguration()
        c.rect = mode == "notch" ? NSRect(x: (web.bounds.width - hit.width) / 2, y: 0, width: hit.width, height: hit.height) : web.bounds
        web.takeSnapshot(with: c) { img, _ in swap(img) }
    }
    func picture(_ img: NSImage, _ at: NSRect) -> NSPanel {
        let p = NSPanel(contentRect: at, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.level = BAR_LEVEL
        p.collectionBehavior = [.canJoinAllSpaces, .transient, .fullScreenAuxiliary, .ignoresCycle]
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = false
        p.hidesOnDeactivate = false; p.ignoresMouseEvents = true; p.isReleasedWhenClosed = false
        let v = NSView()
        v.wantsLayer = true; v.layer?.contents = img; v.layer?.contentsGravity = .resize
        v.layer?.cornerRadius = 12; v.layer?.masksToBounds = true
        p.contentView = v
        p.orderFrontRegardless(); p.displayIfNeeded(); CATransaction.flush() // drawn before the real window goes
        return p
    }
    func show() {
        if mode == "notch" { win.orderFrontRegardless(); holdStill?(win) }
        else { NSApp.activate(ignoringOtherApps: true); win.makeKeyAndOrderFront(nil) }
    }
    // Cleanup gets its own ordinary window, the same page with #cleanup, so a review isn't cut short when the notch folds.
    // It shares the main web view's configuration, so the shim and the "pc" handler work there too.
    var cleanWin: NSWindow?
    func openCleanup() {
        NSApp.activate(ignoringOtherApps: true)
        if let w = cleanWin { return w.makeKeyAndOrderFront(nil) } // the page reloads its report on focus
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 920, height: 620), styleMask: [.titled, .closable, .miniaturizable, .resizable],
                         backing: .buffered, defer: false)
        w.title = "Cleanup"
        w.appearance = NSAppearance(named: .darkAqua)
        w.backgroundColor = .black
        w.minSize = NSSize(width: 460, height: 340)
        w.isReleasedWhenClosed = false
        w.setFrameAutosaveName("DevNotchCleanup")
        if w.frame.origin == .zero { w.center() }
        let v = WKWebView(frame: w.contentView!.bounds, configuration: web.configuration)
        v.autoresizingMask = [.width, .height]
        v.setValue(false, forKey: "drawsBackground")
        v.navigationDelegate = self
        w.contentView!.addSubview(v)
        var u = URLComponents(url: URL(fileURLWithPath: pagePath), resolvingAgainstBaseURL: false)!
        u.fragment = "cleanup"
        v.loadFileURL(u.url!, allowingReadAccessTo: URL(fileURLWithPath: pagePath).deletingLastPathComponent())
        cleanWin = w
        w.makeKeyAndOrderFront(nil)
    }
    // Closing the window only hides it: the menu bar item or the Dock icon brings it back.
    func windowShouldClose(_ w: NSWindow) -> Bool { w.orderOut(nil); return false }
    // quitting ends every terminal: their output so far goes to the history first
    func applicationWillTerminate(_ n: Notification) {
        ptys.values.forEach { ptyKeep($0, quitting: true) }
        let done = DispatchSemaphore(value: 0)
        ptyStoreQ.async { done.signal() }
        _ = done.wait(timeout: .now() + 4) // launchd gives an app 5 s before it kills it
    }
    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows: Bool) -> Bool { if !win.isVisible { show() }; return true }
    // the page drops the traffic lights' room in its header while the window is full screen
    func windowDidEnterFullScreen(_ n: Notification) { if n.object as? NSWindow === win { web.evaluateJavaScript("document.documentElement.classList.add('fs')") } }
    // Text, padding and gaps grow with the window (Enes's pick A, Dec 2026): pageZoom is Safari's ⌘+, so the page's px,
    // media queries and pointer math stay consistent. The notch is always 1. ⌘+/⌘−/⌘0 scale on top of it (UserDefaults zoom).
    func fitZoom() {
        let w = win.frame.width, auto: CGFloat = w < 1300 ? 1 : w < 1700 ? 1.1 : 1.2
        web.pageZoom = mode == "window" ? auto * CGFloat(UserDefaults.standard.object(forKey: "zoom") as? Double ?? 1) : 1
    }
    func windowDidResize(_ n: Notification) { if n.object as? NSWindow === win { fitZoom() } }
    @objc func zoomBy(_ mi: NSMenuItem) {
        let cur = UserDefaults.standard.object(forKey: "zoom") as? Double ?? 1
        let next = mi.tag == 0 ? 1 : min(1.6, max(0.8, cur * (mi.tag > 0 ? 1.1 : 1 / 1.1)))
        UserDefaults.standard.set(next, forKey: "zoom"); fitZoom()
    }
    func windowDidExitFullScreen(_ n: Notification) { if n.object as? NSWindow === win { web.evaluateJavaScript("document.documentElement.classList.remove('fs')"); afterFull?(); afterFull = nil } }
    // menu commands the page handles (pcCmd): Settings, Refresh, Find, the rail's tabs, the layout switch
    @objc func pageCmd(_ mi: NSMenuItem) {
        if !win.isVisible { show() }
        web.evaluateJavaScript("window.pcCmd && window.pcCmd(\((mi.representedObject as? String ?? "").debugDescription))")
    }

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
        case "ptyOpen":
            let p = ptyOpen(cmd: b["cmd"] as? String ?? "", cwd: b["cwd"] as? String ?? "~", title: b["title"] as? String ?? "", from: b["from"] as? String ?? "",
                            cols: b["cols"] as? Int ?? 100, rows: b["rows"] as? Int ?? 30)
            replyHandler(p?.info, p == nil ? "EIO: couldn't open a terminal" : nil)
        case "ptyStore":
            if ptyStore.isEmpty, fm.isExecutableFile(atPath: path) {
                ptyStore = path
                let first = ptys.values.map { $0.at }.min() ?? Date().timeIntervalSince1970 * 1000
                ptyStoreQ.async { ptyDB(["--term-lost", "\(Int(first))"], Data()) } // left open by a crash: only one copy runs, so they're gone
                ptys.values.sorted { $0.id < $1.id }.forEach { ptyKeep($0) }
            }
            replyHandler(nil, nil)
        case "ptyList":
            replyHandler(ptys.values.sorted { $0.id < $1.id }.map { $0.info }, nil)
        case "ptyRead":
            replyHandler(ptys[b["id"] as? Int ?? 0]?.buf.base64EncodedString() ?? "", nil)
        case "ptyWrite":
            if let p = ptys[b["id"] as? Int ?? 0], p.fd >= 0, let d = (b["d"] as? String)?.data(using: .utf8) {
                let waiting = !p.out.isEmpty
                p.out.append(d)
                if !waiting { p.flush() } // else the retry under way takes it, in order
            }
            replyHandler(nil, nil)
        case "ptyResize":
            if let p = ptys[b["id"] as? Int ?? 0], p.fd >= 0 {
                var ws = winsize(ws_row: UInt16(max(b["rows"] as? Int ?? 30, 5)), ws_col: UInt16(max(b["cols"] as? Int ?? 100, 20)), ws_xpixel: 0, ws_ypixel: 0)
                _ = ioctl(p.fd, TIOCSWINSZ, &ws)
            }
            replyHandler(nil, nil)
        case "ptyKill":
            if let p = ptys[b["id"] as? Int ?? 0] { ptyKill(p) }
            replyHandler(nil, nil)
        case "ptyDrop": // only an ended terminal leaves the list
            if let id = b["id"] as? Int, ptys[id]?.ended != nil { ptys.removeValue(forKey: id) }
            replyHandler(nil, nil)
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
            // frame:false means the notch layout, anything else the window; a change moves the page into the other window
            let want = ((b["o"] as? [String: Any])?["frame"] as? Bool) == false ? "notch" : "window"
            switchMode(want) { replyHandler(["applied": "now", "reloading": false], nil) }
        case "displays":
            replyHandler(NSScreen.screens.map { s -> [String: Any] in
                let notch = s.safeAreaInsets.top
                // the camera housing's width: the screen minus the usable strips either side of it
                let notchWidth = notch > 0 ? s.frame.width - s.auxiliaryTopLeftArea!.width - s.auxiliaryTopRightArea!.width : 0
                // On the notch screen the work area is the whole screen: the panel may cover the menu bar there.
                return ["id": screenID(s), "live": s == liveScreen(), "panel": Double(panelWidth(s)), "menuBar": Double(s.frame.maxY - s.visibleFrame.maxY), "label": s.localizedName, "bounds": topLeft(s.frame), "workArea": topLeft(notch > 0 ? s.frame : s.visibleFrame),
                        "internal": notch > 0, "notch": Double(notch), "notchWidth": Double(notchWidth), "scaleFactor": Double(s.backingScaleFactor)]
            }, nil)
        case "setBounds" where mode == "notch":
            let nb = b["b"] as? [String: Double] ?? [:]
            hit = NSSize(width: nb["width"] ?? hit.width, height: nb["height"] ?? hit.height)
            showBars()
            replyHandler(nil, nil)
        case "setBars": // where the closed bar's halves are in the page, and the bar's size on each monitor
            if m.webView === web { barSize = b["size"] as? [String: [String: Any]] ?? [:]; takeBars(b["rects"] as? [[Double]] ?? []) }
            replyHandler(nil, nil)
        case "setBounds": // the window's place is yours: only the notch's shape comes from the page
            replyHandler(nil, nil)
        case "getBounds":
            replyHandler(topLeft(mode == "notch" ? hitRect() : win.frame), nil)
        case "show":
            show(); replyHandler(nil, nil)
        case "hide":
            win.orderOut(nil); replyHandler(nil, nil)
        case "drag":
            // the page's header is the title bar: a press on its empty part moves the window, a double click acts as
            // the system setting says (Desktop & Dock > Double-click a window's title bar to)
            if mode == "window", let e = web.lastDown {
                if (b["double"] as? Bool) == true {
                    let act = UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "Maximize"
                    if act == "Minimize" { win.miniaturize(nil) } else if act != "None" { win.zoom(nil) }
                } else if NSEvent.pressedMouseButtons & 1 == 1 { // released before this arrived: nothing to drag
                    // macOS keeps the release for itself once a drag starts, and the page would think the button is still down
                    if let up = NSEvent.mouseEvent(with: .leftMouseUp, location: e.locationInWindow, modifierFlags: e.modifierFlags, timestamp: ProcessInfo.processInfo.systemUptime,
                                                   windowNumber: win.windowNumber, context: nil, eventNumber: e.eventNumber, clickCount: e.clickCount, pressure: 0) { web.mouseUp(with: up) }
                    win.performDrag(with: e)
                }
            }
            replyHandler(nil, nil)
        case "openWindow":
            openCleanup(); replyHandler(nil, nil)
        case "openPath":
            NSWorkspace.shared.open(URL(fileURLWithPath: path)); replyHandler(nil, nil)
        case "reveal":
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]); replyHandler(nil, nil)
        case "trash":
            do { try fm.trashItem(at: URL(fileURLWithPath: path), resultingItemURL: nil); replyHandler(nil, nil) } catch { replyHandler(nil, fsError(path, error)) }
        case "cursor":  // the panel never becomes key, so CSS cursor:pointer doesn't show over the notch bar's items
            ((b["on"] as? Bool ?? false) ? NSCursor.pointingHand : NSCursor.arrow).set(); replyHandler(nil, nil)
        case "clip":
            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(b["t"] as? String ?? "", forType: .string); replyHandler(nil, nil)
        case "clipImage":
            guard let d = Data(base64Encoded: b["png"] as? String ?? ""), let img = NSImage(data: d) else { return replyHandler(nil, "EINVAL: bad image") }
            NSPasteboard.general.clearContents(); NSPasteboard.general.writeObjects([img]); replyHandler(nil, nil)
        case "pickFiles": // the question sheet's paperclip: files stay where they are, the page gets their paths
            let p = NSOpenPanel()
            p.allowsMultipleSelection = true; p.canChooseDirectories = false; p.prompt = "Attach"
            p.level = NSWindow.Level(rawValue: BAR_LEVEL.rawValue + 1) // over the open notch
            NSApp.activate(ignoringOtherApps: true)
            p.begin { r in
                if self.win.isVisible { self.win.makeKeyAndOrderFront(nil) }
                fileCards(r == .OK ? p.urls : []) { replyHandler($0, nil) }
            }
        case "keepFile": // a pasted or dropped file has no path: it waits in dev-notch/attach until it's sent (card-flow.py's answer())
            guard let d = Data(base64Encoded: b["b64"] as? String ?? "") else { return replyHandler(nil, "EINVAL: bad file") }
            let name = ((b["name"] as? String ?? "") as NSString).lastPathComponent
            let dir = URL(fileURLWithPath: supportDir + "/attach/" + UUID().uuidString), f = dir.appendingPathComponent(["", ".", "..", "/"].contains(name) ? "file" : name)
            do {
                try fm.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                try d.write(to: f)
                fileCards([f]) { replyHandler($0.first, nil) }
            } catch { replyHandler(nil, fsError(f.path, error)) }
        case "share":
            var items: [Any] = []
            if let d = Data(base64Encoded: b["png"] as? String ?? ""), let img = NSImage(data: d) { items.append(img) }
            if let u = URL(string: b["url"] as? String ?? "") { items.append(u) }
            let r = b["r"] as? [String: Double] ?? [:]  // WKWebView is flipped, so page coordinates are view coordinates
            NSSharingServicePicker(items: items).show(relativeTo: NSRect(x: r["x"] ?? 0, y: r["y"] ?? 0, width: r["width"] ?? 1, height: r["height"] ?? 1), of: web, preferredEdge: .maxY)
            replyHandler(nil, nil)
        case "notify":
            // macOS's own banner, credited to Dev Notch (osascript's were Script Editor's); asks for permission the first time
            let c = UNUserNotificationCenter.current()
            c.requestAuthorization(options: [.alert, .sound]) { ok, _ in
                guard ok else { return }
                let n = UNMutableNotificationContent()
                n.title = b["title"] as? String ?? "Dev Notch"; n.body = b["body"] as? String ?? ""; n.sound = .default
                c.add(UNNotificationRequest(identifier: b["id"] as? String ?? UUID().uuidString, content: n, trigger: nil))
            }
            replyHandler(nil, nil)
        case "calendar":
            calendarEvents(days: b["days"] as? Double ?? 7) { r, e in DispatchQueue.main.async { replyHandler(r, e) } }
        case "tray":
            setTray(b); replyHandler(true, nil)
        case "trayRemove":
            if let s = status { NSStatusBar.system.removeStatusItem(s); status = nil }
            trayFrames = []; trayKey = ["unset"]; trayStep()
            replyHandler(nil, nil)
        default:
            replyHandler(nil, "ENOSYS: \(op) is not available in Dev Notch")
        }
    }

    // banners show even while Dev Notch is the active app; a click opens that notification in the panel
    func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification, withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) { done([.banner, .list, .sound]) }
    func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void) {
        let id = r.notification.request.identifier
        DispatchQueue.main.async { self.web.evaluateJavaScript("window.pcNote && window.pcNote(\(id.debugDescription))"); done() }
    }

    // The menu bar icon can't play a GIF, so animated frames are swapped by a one-shot timer, each held for its ms.
    // It sleeps for the whole of a long frame and stops while the screen sleeps or is locked.
    var trayFrames: [(NSImage, Double)] = [], trayKey = ["unset"], trayFi = 0, trayT: Timer?, asleep = false
    func trayImage(_ s: String?) -> NSImage? {
        guard let s = s, let comma = s.firstIndex(of: ","), let data = Data(base64Encoded: String(s[s.index(after: comma)...])),
              let img = NSImage(data: data) else { return nil }
        img.size = NSSize(width: 18, height: 18); img.isTemplate = true
        return img
    }
    func trayStep() {
        trayT?.invalidate(); trayT = nil
        guard !asleep, trayFrames.count > 1, let button = status?.button else { return }
        let (img, ms) = trayFrames[trayFi % trayFrames.count]
        button.image = img; trayFi = (trayFi + 1) % trayFrames.count
        let t = Timer(timeInterval: max(ms, 50) / 1000, repeats: false) { [weak self] _ in self?.trayStep() }
        t.tolerance = 0.03
        RunLoop.main.add(t, forMode: .common); trayT = t
    }

    func setTray(_ b: [String: Any]) {
        if status == nil { status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength) }
        guard let button = status?.button else { return }
        button.title = b["title"] as? String ?? ""
        button.toolTip = b["tip"] as? String
        button.imagePosition = .imageLeft
        let frames = b["frames"] as? [[String: Any]] ?? []
        let key = frames.map { "\($0["ms"] ?? "")\($0["icon"] ?? "")" }
        if key != trayKey { // the menu is rebuilt often; restart the animation only when its frames change
            trayKey = key; trayFi = 0
            trayFrames = frames.compactMap { f in trayImage(f["icon"] as? String).map { ($0, (f["ms"] as? NSNumber)?.doubleValue ?? 100) } }
            if trayFrames.count < 2, let img = trayImage(b["icon"] as? String) { button.image = img }
            trayStep()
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
// Opened where it was downloaded, macOS runs a quarantined app from a random read-only path that is gone after it quits (App
// Translocation), so the login item and every job would point at nothing. Moving it in Finder ends that.
if Bundle.main.bundlePath.contains("/AppTranslocation/") {
    _ = NSApplication.shared
    NSApp.activate(ignoringOtherApps: true)
    let a = NSAlert()
    a.messageText = "Move Dev Notch to your Applications folder"
    a.informativeText = "Drag Dev Notch there in Finder, then open it again. From where it is now, macOS would run it from a temporary place and its jobs would stop working."
    a.addButton(withTitle: "Quit")
    a.runModal()
    exit(0)
}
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
        if cur["RunAtLoad"] as? Bool == false { cur.removeValue(forKey: "KeepAlive") } // SuccessfulExit alone makes launchd start it at login
        try? FileManager.default.createDirectory(atPath: NSHomeDirectory() + "/Library/LaunchAgents", withIntermediateDirectories: true)
        (cur as NSDictionary).write(toFile: plist, atomically: true)
    }
}

// One Dev Notch at a time: a second copy (opened from Finder, or a leftover) would draw a second notch. Exit 0 so launchd doesn't restart it.
let lockFd = open(supportDir + "/app.lock", O_CREAT | O_RDWR | O_CLOEXEC, 0o600) // a terminal left running must not keep the lock
if lockFd < 0 || flock(lockFd, LOCK_EX | LOCK_NB) != 0 { exit(0) }

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
// The main menu: the standard App, Edit, View and Window menus with their usual shortcuts (Apple HIG, The menu bar).
// In notch mode the app is an accessory and never shows it, but ⌘C, ⌘V and the rest still reach the focused web view,
// so text fields in the page can paste. Page commands go to window.pcCmd.
func item(_ title: String, _ action: String?, _ key: String = "", _ mods: NSEvent.ModifierFlags = .command, cmd: String? = nil) -> NSMenuItem {
    let it = NSMenuItem(title: title, action: action.map { Selector($0) }, keyEquivalent: key)
    it.keyEquivalentModifierMask = mods
    if let c = cmd { it.representedObject = c; it.target = delegate; it.action = #selector(App.pageCmd(_:)) }
    return it
}
func zoomItem(_ title: String, _ key: String, _ tag: Int) -> NSMenuItem {
    let it = NSMenuItem(title: title, action: #selector(App.zoomBy(_:)), keyEquivalent: key)
    it.tag = tag; it.target = delegate
    return it
}
func menu(_ title: String, _ items: [NSMenuItem]) -> NSMenuItem {
    let m = NSMenu(title: title), it = NSMenuItem(title: title, action: nil, keyEquivalent: "")
    items.forEach(m.addItem); it.submenu = m
    return it
}
let mainMenu = NSMenu(), editMenu = menu("Edit", [
    item("Undo", "undo:", "z"), item("Redo", "redo:", "z", [.command, .shift]), .separator(),
    item("Cut", "cut:", "x"), item("Copy", "copy:", "c"), item("Paste", "paste:", "v"), item("Select All", "selectAll:", "a"), .separator(),
    item("Find", nil, "f", cmd: "find")])
mainMenu.addItem(menu("Dev Notch", [
    item("About Dev Notch", "orderFrontStandardAboutPanel:"), .separator(),
    item("Settings…", nil, ",", cmd: "settings"), .separator(),
    item("Hide Dev Notch", "hide:", "h"), item("Hide Others", "hideOtherApplications:", "h", [.command, .option]),
    item("Show All", "unhideAllApplications:"), .separator(),
    item("Quit Dev Notch", "terminate:", "q")]))
mainMenu.addItem(editMenu)
mainMenu.addItem(menu("View", [item("Refresh", nil, "r", cmd: "refresh"), .separator(),
    zoomItem("Actual Size", "0", 0), zoomItem("Zoom In", "+", 1), zoomItem("Zoom Out", "-", -1), .separator(),
    item("Use as Notch", nil, cmd: "mode"), item("Enter Full Screen", "toggleFullScreen:", "f", [.command, .control])]))
let windowMenu = menu("Window", [
    item("Close", "performClose:", "w"), item("Minimize", "performMiniaturize:", "m"), item("Zoom", "performZoom:"), .separator(),
    item("Bring All to Front", "arrangeInFront:")])
mainMenu.addItem(windowMenu)
app.windowsMenu = windowMenu.submenu
// the notch keeps only Edit: ⌘H or ⌘W there would hide the bar itself (makeWindow picks the menu)
let notchMenu = NSMenu()
notchMenu.addItem(editMenu.copy() as! NSMenuItem)
// launchd (a restart, a new build) and logout stop the app with SIGTERM: quit the ordinary way, so the terminals are kept. A handler, not
// SIG_IGN: the programs the app starts would inherit that and couldn't be stopped with SIGTERM
signal(SIGTERM) { _ in }
let termSig = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
termSig.setEventHandler { NSApp.terminate(nil) }
termSig.resume()
app.run()
