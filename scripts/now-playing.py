#!/usr/bin/python3 -I
"""What the Mac is playing outside Spotify, such as a YouTube video in Chrome, for the bar's song item (Enes's pick A, Dec 2026,
design/now-playing-options.html). Read-only unless told otherwise, local and free.

  now-playing.py [--art ID]             {app, name, title, artist, playing, pos, dur, artid, art} or null; art (a data: URL) is left
                                        out when ID is already its artid
  now-playing.py --play|--pause APP     only while APP (a bundle id) is still what's playing; then prints the state as above
  now-playing.py --seek APP SECONDS
  now-playing.py --tab APP TITLE        shows the browser tab with TITLE, else just the app; prints {tab: true|false}
  now-playing.py --test

It asks MediaRemote, Apple's private framework behind Control Center's Now Playing. Since macOS 15.4 only Apple's own programs may
read it, so this must run on macOS's Python (/usr/bin/python3), never Homebrew's. A macOS update can break it: it then prints null.
"""
import base64
import ctypes as C
import json
import subprocess
import sys
import time

SPOTIFY = "com.spotify.client"  # the page reads Spotify itself
# browsers with Chrome's AppleScript: their tabs can be picked by title
CHROMIUM = {"com.google.Chrome", "com.brave.Browser", "com.microsoft.edgemac", "com.vivaldi.Vivaldi"}
INFO = "kMRMediaRemoteNowPlayingInfo"
PLAY, PAUSE = 0, 1
MIMES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png"}

objc = C.CDLL("/usr/lib/libobjc.A.dylib")
objc.objc_getClass.restype = objc.sel_registerName.restype = C.c_void_p
objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [C.c_char_p]


def msg(obj, sel, *args, ret=C.c_void_p, types=()):
    if not obj:
        return None if ret in (C.c_void_p, C.c_char_p) else 0
    fn = C.CFUNCTYPE(ret, C.c_void_p, C.c_void_p, *types)(("objc_msgSend", objc))
    return fn(obj, objc.sel_registerName(sel.encode()), *args)


def text(s):
    b = msg(s, "UTF8String", ret=C.c_char_p)
    return b.decode("utf-8", "replace") if b else ""


def nsstr(s):
    return msg(objc.objc_getClass(b"NSString"), "stringWithUTF8String:", s.encode(), types=(C.c_char_p,))


class Desc(C.Structure):
    _fields_ = [("reserved", C.c_ulong), ("size", C.c_ulong)]


class Block(C.Structure):  # an Objective-C block that captures nothing
    _fields_ = [("isa", C.c_void_p), ("flags", C.c_int), ("reserved", C.c_int), ("invoke", C.c_void_p), ("desc", C.POINTER(Desc))]


def data_url(raw):
    mime = next((m for head, m in MIMES.items() if raw.startswith(head)), None)
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}" if mime else ""


def artwork(request, path):
    """The cover's bytes: the one read that only answers through a callback."""
    got = []

    def done(_block, art, _err):
        data = msg(art, "imageData")
        n = msg(data, "length", ret=C.c_ulong)
        got.append(C.string_at(msg(data, "bytes"), n) if n else b"")

    fn = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p, C.c_void_p)(done)
    desc = Desc(0, C.sizeof(Block))
    isa = C.addressof(C.c_void_p.in_dll(C.CDLL(None), "_NSConcreteGlobalBlock"))
    block = Block(isa, 1 << 28, 0, C.cast(fn, C.c_void_p).value, C.pointer(desc))
    req = msg(msg(request, "alloc"), "initWithPlayerPath:", path, types=(C.c_void_p,))
    msg(req, "requestNowPlayingItemArtworkWithCompletion:", C.addressof(block), ret=None, types=(C.c_void_p,))
    end = time.time() + 1
    while not got and time.time() < end:
        time.sleep(0.01)
    return got[0] if got else b""


def load():
    C.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
    return C.CDLL("/System/Library/PrivateFrameworks/MediaRemote.framework/MediaRemote")


def current():
    request = objc.objc_getClass(b"MRNowPlayingRequest")
    path = msg(request, "localNowPlayingPlayerPath")
    client = msg(path, "client")
    return request, path, client, text(msg(client, "bundleIdentifier"))


def position(elapsed, age, playing, dur):
    """macOS gives the position at its last change; a playing one has moved on since."""
    pos = elapsed + (max(0, age) if playing else 0)
    return round(min(pos, dur) if dur else pos, 1)


def read(known=""):
    request, path, client, app = current()
    if not app or app == SPOTIFY:
        return None
    info = msg(msg(request, "localNowPlayingItem"), "nowPlayingInfo")
    get = lambda k: msg(info, "objectForKey:", nsstr(INFO + k), types=(C.c_void_p,))
    num = lambda k: msg(get(k), "doubleValue", ret=C.c_double)
    title = text(get("Title"))
    if not title:
        return None
    playing = bool(msg(request, "localIsPlaying", ret=C.c_bool))
    dur = num("Duration")
    dur = dur if 0 < dur < 1e6 else 0  # a live stream has no length
    age = -msg(get("Timestamp"), "timeIntervalSinceNow", ret=C.c_double)
    artid = text(get("ArtworkIdentifier")) or title
    out = {"app": app, "name": text(msg(client, "displayName")) or app, "title": title, "artist": text(get("Artist")),
           "playing": playing, "pos": position(num("ElapsedTime"), age, playing, dur), "dur": dur, "artid": artid}
    if artid != known:
        out["art"] = data_url(artwork(request, path))
    return out


def act(lib, app, verb, secs=0.0):
    if current()[3] != app:  # something else took over: never press its buttons
        return
    if verb == "seek":
        lib.MRMediaRemoteSetElapsedTime.argtypes = [C.c_double]
        lib.MRMediaRemoteSetElapsedTime.restype = None
        lib.MRMediaRemoteSetElapsedTime(max(0.0, secs))
    else:
        lib.MRMediaRemoteSendCommand.argtypes = [C.c_int, C.c_void_p]
        lib.MRMediaRemoteSendCommand.restype = C.c_bool
        lib.MRMediaRemoteSendCommand(PLAY if verb == "play" else PAUSE, None)
    time.sleep(0.5)  # the browser reports the change a moment later


TAB_JS = """function run([app, title]) {
  const b = Application(app);
  for (const w of b.windows()) {
    const i = w.tabs.title().findIndex((t) => t.includes(title));
    if (i >= 0) { w.activeTabIndex = i + 1; w.index = 1; b.activate(); return "yes"; }
  }
  return "no";
}"""


def show_tab(app, title):
    if app in CHROMIUM:
        r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", TAB_JS, app, title], capture_output=True, text=True)
        if r.stdout.strip() == "yes":
            return {"tab": True}
    r = subprocess.run(["/usr/bin/open", "-b", app], capture_output=True, text=True)
    return {"tab": False, **({"error": r.stderr.strip()[:160]} if r.returncode else {})}


def test():
    assert position(10, 5, True, 100) == 15 and position(10, 5, False, 100) == 10
    assert position(98, 5, True, 100) == 100 and position(98, 5, True, 0) == 103 and position(10, -3, True, 100) == 10
    assert data_url(b"\xff\xd8\xff\xe0") == "data:image/jpeg;base64,/9j/4A==" and data_url(b"<svg onload=1>") == "" == data_url(b"")
    assert msg(None, "length", ret=C.c_ulong) == 0 and text(None) == ""
    load()
    assert text(nsstr("çalıyor")) == "çalıyor"
    for sel in ("localNowPlayingPlayerPath", "localNowPlayingItem", "localIsPlaying"):  # gone after a macOS update?
        assert msg(objc.objc_getClass(b"MRNowPlayingRequest"), "respondsToSelector:", objc.sel_registerName(sel.encode()), ret=C.c_bool, types=(C.c_void_p,)), sel
    print("ok")


def main(a):
    if a[:1] == ["--test"]:
        return test()
    if a[:1] == ["--tab"] and len(a) == 3:
        return print(json.dumps(show_tab(a[1], a[2])))
    lib = load()
    if not msg(objc.objc_getClass(b"MRNowPlayingRequest"), "respondsToSelector:", objc.sel_registerName(b"localNowPlayingPlayerPath"), ret=C.c_bool, types=(C.c_void_p,)):
        return print("null")
    known = ""
    if a[:1] == ["--art"] and len(a) == 2:
        known = a[1]
    elif a[:1] in (["--play"], ["--pause"]) and len(a) == 2:
        act(lib, a[1], a[0][2:])
    elif a[:1] == ["--seek"] and len(a) == 3:
        act(lib, a[1], "seek", float(a[2]))
    elif a:
        sys.exit(__doc__)
    print(json.dumps(read(known)))


if __name__ == "__main__":
    main(sys.argv[1:])
