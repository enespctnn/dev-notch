// Injected by Dev Notch before poll-control.html runs: the part of the artifact `desktop` API the page uses,
// answered by PollNotch.swift through the "pc" message handler. desktop.native tells the page where it runs.
(() => {
  const call = (op, args = {}) => window.webkit.messageHandlers.pc.postMessage({ op, ...args });
  const ok = async () => {};
  const trayFns = new Map();
  window.__pcTrayClick = (id) => trayFns.get(id)?.({});
  const menu = (items) => items.map((it) => {
    const o = { label: it.label ?? "", type: it.type ?? "normal", checked: !!it.checked, enabled: it.enabled !== false };
    if (it.click) { const id = String(trayFns.size + 1); trayFns.set(id, it.click); o.id = id; }
    if (it.submenu) o.submenu = menu(it.submenu);
    return o;
  });
  const perms = { "full-access": "granted", overlay: "granted", "menu-bar": "granted", shortcuts: "unavailable", notifications: "unavailable" };
  const desktop = Object.freeze({
    native: true,
    resources: window.__pcRes || "", // the app bundle's Resources: bundled page and bin/ scripts
    label: window.__pcLabel || "", // this build's login item, which Open at login edits
    nativeMode: () => call("mode"),
    bars: (b) => call("setBars", b), // for the other monitors' picture of the closed bar: {rects: [left half, right half], size: {displayId: {w, h, flat}}}
    cursor: (on) => call("cursor", { on }),
    clipImage: (png) => call("clipImage", { png }), // png: base64; Dev Notch only
    files: { pick: () => call("pickFiles"), keep: (name, b64) => call("keepFile", { name, b64 }) }, // Dev Notch only: files for an answer, as {path, name, size, thumb}
    notify: (id, title, body) => call("notify", { id, title, body }), // a macOS notification from Dev Notch; a click calls window.pcNote(id)
    calendar: (days = 7) => call("calendar", { days }), // Dev Notch only: {events} from macOS Calendar, or {denied: true}
    // Dev Notch only: the integrated terminal's pseudo-terminals (PollNotch.swift); output arrives as window.pcPty(id, base64)
    pty: { store: (p) => call("ptyStore", { p }), open: (o) => call("ptyOpen", o), list: () => call("ptyList"), read: (id) => call("ptyRead", { id }), write: (id, d) => call("ptyWrite", { id, d }),
      resize: (id, cols, rows) => call("ptyResize", { id, cols, rows }), kill: (id) => call("ptyKill", { id }), drop: (id) => call("ptyDrop", { id }) },
    share: (png, url, r) => call("share", { png, url, r }), // the macOS share menu by the button at r (page coordinates)
    install: { state: async () => "installed" },
    permissions: { state: async (n) => (n ? perms[n] : { ...perms }), request: async () => ({ ...perms }), manage: ok },
    window: {
      setOptions: (o) => call("setOptions", { o }),
      getOptions: async () => ({ options: {}, applied: {} }),
      setBounds: (b) => call("setBounds", { b }), getBounds: () => call("getBounds"),
      show: () => call("show"), hide: () => call("hide"),
      drag: (double = false) => call("drag", { double }), // Dev Notch only: the header moves the window like a title bar
      open: (name) => call("openWindow", { name }), // Dev Notch only: the page again with #name, in its own window (Cleanup)
      setVisibleOnAllWorkspaces: ok, setIgnoreMouseEvents: ok,
    },
    screen: { getAllDisplays: () => call("displays") },
    app: { dock: { setIcon: async () => ({ written: false }), setBadge: async () => false } },
    childProcess: { exec: (cmd, o = {}) => call("exec", { cmd, timeout: o.timeout ?? 20000 }) },
    fs: { readdir: (p) => call("readdir", { p }), readFile: (p) => call("readFile", { p }), stat: (p) => call("stat", { p }), exists: (p) => call("exists", { p }) },
    shell: { openPath: (p) => call("openPath", { p }), showItemInFolder: (p) => call("reveal", { p }), trashItem: (p) => call("trash", { p }) },
    tray: { set: (o) => { trayFns.clear(); return call("tray", { title: o.title ?? "", tip: o.toolTip ?? "", icon: o.icon ?? "", frames: o.frames ?? [], menu: menu(o.menu ?? []) }); }, remove: () => call("trayRemove") },
    os: { platform: async () => "darwin", arch: async () => "arm64" },
  });
  window.claude = { use: async (name) => (name === "desktop" ? desktop : null) };
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: (t) => call("clip", { t }) } });
})();
