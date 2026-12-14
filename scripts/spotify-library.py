#!/usr/bin/env python3
"""Prints Spotify's "Your Library" sidebar as JSON, read from the desktop app's local cache: no login, no Web API.

The app keeps the library in a LevelDB under ~/Library/Application Support/Spotify/PersistentCache/Users/<id>-user/primary.ldb:
  !pl#slc#…:rootlist#  your playlists, in sidebar order     !col#col.alb#<uri>  saved albums (name, artist, added)
  !col#art#<uri>       followed artists (added)              !rp#ctx#<uri> / !yl#rpp#<uri>  when a list was last played
Sorted like the sidebar's Recents: last played or added, newest first. Names and covers for playlists and artists come from
Spotify's public oEmbed, cached in ~/Library/Application Support/dev-notch/spotify-meta.json. Read-only: it never writes Spotify's files.
--test runs the decoders' self-check. This is Spotify's private format: if an update changes it, the list just comes back shorter.
"""
import glob, json, os, re, struct, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

HOME = os.path.expanduser("~")
META = f"{HOME}/Library/Application Support/dev-notch/spotify-meta.json"


def varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1; r |= (c & 0x7F) << s; s += 7
        if c < 0x80: return r, i


def unsnappy(b):
    _, i = varint(b, 0); out = bytearray()
    while i < len(b):
        t = b[i]; i += 1; k = t & 3
        if k == 0:
            n = t >> 2
            if n >= 60: w = n - 59; n = int.from_bytes(b[i:i + w], "little"); i += w
            n += 1; out += b[i:i + n]; i += n; continue
        if k == 1: n = ((t >> 2) & 7) + 4; o = ((t >> 5) << 8) | b[i]; i += 1
        elif k == 2: n = (t >> 2) + 1; o = int.from_bytes(b[i:i + 2], "little"); i += 2
        else: n = (t >> 2) + 1; o = int.from_bytes(b[i:i + 4], "little"); i += 4
        for _ in range(n): out.append(out[-o])
    return bytes(out)


def proto(b):
    """protobuf fields as {number: [values]}: ints for varints, bytes for length-delimited."""
    f, i = {}, 0
    while i < len(b):
        tag, i = varint(b, i); n, w = tag >> 3, tag & 7
        if w == 0: v, i = varint(b, i)
        elif w == 2: ln, i = varint(b, i); v = b[i:i + ln]; i += ln
        elif w == 1: v = b[i:i + 8]; i += 8
        elif w == 5: v = b[i:i + 4]; i += 4
        else: break
        f.setdefault(n, []).append(v)
    return f


# LevelDB: sorted tables (*.ldb) plus the write-ahead log (*.log); the newest sequence number wins, type 0 is a deletion
def _block(f, off, size):
    return unsnappy(f[off:off + size]) if f[off + size] == 1 else f[off:off + size]


def _entries(blk):
    nr = struct.unpack("<I", blk[-4:])[0]; end = len(blk) - 4 - 4 * nr; i = 0; key = b""
    while i < end:
        sh, i = varint(blk, i); ns, i = varint(blk, i); vl, i = varint(blk, i)
        key = key[:sh] + blk[i:i + ns]; i += ns
        yield key, blk[i:i + vl]; i += vl


def _table(path, pfx):
    f = open(path, "rb").read(); foot = f[-48:]
    _, j = varint(foot, 0); _, j = varint(foot, j); io, j = varint(foot, j); isz, j = varint(foot, j)
    prev = b""
    for sep, h in _entries(_block(f, io, isz)):
        if sep[:-8] >= pfx and prev[:len(pfx)] <= pfx:  # block holds keys in (prev, sep]
            o, k = varint(h, 0); s, _ = varint(h, k)
            yield from _entries(_block(f, o, s))
        prev = sep[:-8]


def _wal(path):
    f = open(path, "rb").read(); buf = b""; i = 0
    while i + 7 <= len(f):
        if 32768 - i % 32768 < 7: i += 32768 - i % 32768; continue
        n = int.from_bytes(f[i + 4:i + 6], "little"); t = f[i + 6]; d = f[i + 7:i + 7 + n]; i += 7 + n
        if t == 0: continue
        buf = d if t in (1, 2) else buf + d
        if t not in (1, 4): continue
        r, buf = buf, b""
        seq = int.from_bytes(r[:8], "little"); j = 12
        while j < len(r):
            typ = r[j]; j += 1; kl, j = varint(r, j); k = r[j:j + kl]; j += kl; v = None
            if typ == 1: vl, j = varint(r, j); v = r[j:j + vl]; j += vl
            yield k, seq, v; seq += 1


def load(d, prefixes):
    best = {}
    def put(k, seq, v):
        if k.startswith(prefixes) and (k not in best or best[k][0] < seq): best[k] = (seq, v)
    for p in glob.glob(f"{d}/*.ldb"):
        try:
            for pfx in prefixes:
                for k, v in _table(p, pfx):
                    tag = struct.unpack("<Q", k[-8:])[0]; put(k[:-8], tag >> 8, v if tag & 0xFF else None)
        except (OSError, IndexError, struct.error): pass  # Spotify compacted it away mid-read, or a torn file
    for p in glob.glob(f"{d}/*.log"):
        try:
            for k, seq, v in _wal(p): put(k, seq, v)
        except (OSError, IndexError): pass
    return {k: v for k, (_, v) in best.items() if v is not None}


def s(b): return b.decode("utf-8", "replace") if isinstance(b, bytes) else ""


def library():
    dirs = glob.glob(f"{HOME}/Library/Application Support/Spotify/PersistentCache/Users/*-user/primary.ldb")
    if not dirs: return []
    d = max(dirs, key=os.path.getmtime)
    user = re.search(r"/Users/([^/]+)-user/", d).group(1)
    kv = load(d, (b"!pl#slc#", b"!col#col.alb#", b"!col#art#", b"!rp#ctx#", b"!yl#rpp#"))  # !pl#slc#'<uri># holds each playlist's name
    played = {}
    for k, v in kv.items():
        if k.startswith(b"!rp#ctx#"):
            f = proto(v); played[s(f.get(1, [b""])[0])] = f.get(2, [0])[0]
        elif k.startswith(b"!yl#rpp#"):
            u = s(k).split("#")[2][1:]; played[u] = max(played.get(u, 0), proto(v).get(1, [0])[0])
    items = []
    root = kv.get(f"!pl#slc#2spotify:user:{user}:rootlist#".encode())
    if root:
        for it in proto(proto(root).get(5, [b""])[0]).get(3, []):
            f = proto(it); uri = s(f.get(1, [b""])[0])
            if uri.startswith("spotify:playlist:"):  # folders (start-group/end-group) are flattened
                added = proto(f[2][0]).get(2, [0])[0] // 1000 if 2 in f else 0
                pl = kv.get(f"!pl#slc#'{uri}#".encode())
                name = s(proto(proto(pl).get(3, [b""])[0]).get(1, [b""])[0]) if pl else ""
                items.append({"uri": uri, "kind": "playlist", "name": name, "added": added})
    for k, v in kv.items():
        f = proto(v)
        if k.startswith(b"!col#col.alb#"):
            items.append({"uri": s(f[1][0]), "kind": "album", "name": s(f.get(2, [b""])[0]), "sub": s(f.get(5, [b""])[0]), "added": f.get(6, [0])[0]})
        elif k.startswith(b"!col#art#"):
            items.append({"uri": s(f[1][0]), "kind": "artist", "sub": "Artist", "added": f.get(2, [0])[0]})
    for it in items: it["t"] = max(it["added"], played.get(it["uri"], 0))
    liked = f"spotify:user:{user}:collection"
    liked = {"uri": liked, "kind": "liked", "name": "Liked Songs", "sub": "Playlist", "t": played.get(liked, 0)}
    return sorted([liked] + items, key=lambda it: -it["t"])


def oembed(uri):
    _, kind, ident = uri.split(":")
    try:
        with urllib.request.urlopen(f"https://open.spotify.com/oembed?url=https://open.spotify.com/{kind}/{ident}", timeout=6) as r:
            d = json.load(r)
        return uri, {"name": d.get("title") or "", "img": d.get("thumbnail_url") or ""}
    except Exception:
        return uri, {"name": "", "img": "", "failed": int(time.time())}  # private or gone: retried after a day


# an album's, playlist's or artist's tracks from Spotify's public embed page (what its share iframe shows): no login.
# shortcut: the page's __NEXT_DATA__ is Spotify's private shape (and lists at most ~100 tracks), so an update can break it.
def tracks(uri):
    _, kind, ident = uri.split(":")
    with urllib.request.urlopen(f"https://open.spotify.com/embed/{kind}/{ident}", timeout=10) as r:
        return page_tracks(r.read().decode("utf-8", "replace"))


def page_tracks(html):
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    pp = json.loads(m.group(1))["props"]["pageProps"]
    # Blends, Daily Mixes and other made-for-you playlists have no public page: Spotify answers 404
    if "state" not in pp: return {"private": True, "tracks": []}
    e = pp["state"]["data"]["entity"]
    return {"name": e.get("name") or e.get("title") or "", "sub": e.get("subtitle") or "", "date": (e.get("releaseDate") or {}).get("isoString", "")[:4],
            "tracks": [{"uri": t["uri"], "name": t.get("title") or "", "sub": t.get("subtitle") or "", "ms": t.get("duration") or 0, "ok": t.get("isPlayable", True)} for t in e.get("trackList") or []]}


def main():
    items = library()
    try: meta = json.load(open(META))
    except (OSError, ValueError): meta = {}
    day = time.time() - 86400
    missing = [it["uri"] for it in items if it["kind"] != "liked" and (it["uri"] not in meta or meta[it["uri"]].get("failed", time.time()) < day)]
    if missing:
        with ThreadPoolExecutor(8) as ex:
            for uri, m in ex.map(oembed, missing):
                meta[uri] = m
        os.makedirs(os.path.dirname(META), exist_ok=True)
        tmp = META + ".tmp"; json.dump(meta, open(tmp, "w")); os.replace(tmp, META)
    for it in items:
        m = meta.get(it["uri"], {})
        it["name"] = it.get("name") or m.get("name") or it["kind"].title()
        it["img"] = m.get("img", "")
        it.setdefault("sub", "Playlist")
    json.dump(items, sys.stdout, ensure_ascii=False)


def test():
    assert varint(b"\xac\x02", 0) == (300, 2)
    assert unsnappy(b"\x06\x04ab\x01\x02") == b"ababab"  # literal "ab", then copy 4 from offset 2
    f = proto(b"\x0a\x03abc\x10\x96\x01")
    assert f == {1: [b"abc"], 2: [150]}
    page = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps({"props": {"pageProps": {"state": {"data": {"entity": {"name": "A", "subtitle": "B", "releaseDate": {"isoString": "2020-01-01"}, "trackList": [{"uri": "spotify:track:x", "title": "T", "subtitle": "B", "duration": 1000}]}}}}}}) + "</script>"
    assert page_tracks('<script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"status":404}}}</script>') == {"private": True, "tracks": []}
    assert page_tracks(page) == {"name": "A", "sub": "B", "date": "2020", "tracks": [{"uri": "spotify:track:x", "name": "T", "sub": "B", "ms": 1000, "ok": True}]}
    print("ok")


if __name__ == "__main__":
    if "--test" in sys.argv: test()
    elif "--tracks" in sys.argv:
        uri = sys.argv[sys.argv.index("--tracks") + 1]
        if not re.fullmatch(r"spotify:(album|playlist|artist):[A-Za-z0-9]{10,40}", uri): sys.exit("not an album, playlist or artist")
        json.dump(tracks(uri), sys.stdout, ensure_ascii=False)
    else: main()
