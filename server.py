"""Perde - ikinize ozel, anlik ekran yayini.

Iki yayin yolu var:
  1. Tarayicidan paylasim: goruntu tarayicidan tarayiciya dogrudan gider (WebRTC, P2P).
     Bu sunucu sadece iki tarafin birbirini bulmasi icin kisa mesajlari tasir.
  2. OBS: OBS yayini WHIP ile buraya gonderir, gomulu MediaMTX onu izleyiciye WebRTC ile aktarir.
     MediaMTX yalnizca bu surecin icinden (127.0.0.1) erisilir; disariya sadece medya portu (8189) acilir.

Calistirma:  pip install -r requirements.txt  &&  python server.py
Ortam degiskenleri:
  PORT             (varsayilan 3000)
  PUBLIC_IP        OBS yolu icin sunucunun disaridan gorunen IP adresi (ya da alan adi)
  MAX_VIEWERS      oda basina izleyici siniri (varsayilan 5)
  STUN_URLS        virgulle ayrilmis stun adresleri
  TURN_URLS        virgulle ayrilmis turn adresleri (istege bagli)
  TURN_USERNAME / TURN_CREDENTIAL
  MEDIAMTX_BIN     mediamtx calistirilabilir dosyasinin yolu (yoksa PATH'te ve bu klasorde aranir)
"""

import asyncio
import base64
import hashlib
import hmac
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout, WSMsgType, web

HERE = Path(__file__).parent
PORT = int(os.environ.get("PORT", "3000"))
MAX_VIEWERS = int(os.environ.get("MAX_VIEWERS", "5"))
INDEX = HERE / "public" / "index.html"

MTX_CONFIG = HERE / "mediamtx.yml"
MTX_HTTP = "http://127.0.0.1:8889"   # WHIP / WHEP
MTX_API = "http://127.0.0.1:9997"    # hangi yayin canli?

ROOM_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
SESSION_RE = re.compile(r"^[0-9A-Za-z-]{8,64}$")

# Kod: 4000 hatali katilim, 4001 ayni kimlikle yeni baglanti geldi, 4002 oda dolu
BAD_JOIN, REPLACED, FULL = 4000, 4001, 4002

PAGE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
}


def _split(value):
    return [s.strip() for s in value.split(",") if s.strip()]


def ice_servers():
    servers = [{"urls": _split(os.environ.get(
        "STUN_URLS", "stun:stun.l.google.com:19302,stun:stun.cloudflare.com:3478"))}]
    turn = _split(os.environ.get("TURN_URLS", ""))
    if turn:
        servers.append({
            "urls": turn,
            "username": os.environ.get("TURN_USERNAME", ""),
            "credential": os.environ.get("TURN_CREDENTIAL", ""),
        })
    return servers


ICE = ice_servers()


class Room:
    __slots__ = ("host", "viewers", "obs")

    def __init__(self):
        self.host = None
        self.viewers = {}
        self.obs = False   # OBS bu odaya su an yayin yapiyor mu


rooms = {}
state = {"mtx": False, "http": None}
_tasks = set()


def room_id_for(key):
    """Oda kimligi yayinci anahtarindan turetilir: linki bilen izler, sadece anahtari bilen yayinlar."""
    digest = hashlib.sha256(("perde:" + key).encode()).digest()
    return base64.urlsafe_b64encode(digest).decode()[:12]


def valid_key(key):
    return isinstance(key, str) and 16 <= len(key) <= 128


# ---------------------------------------------------------------- sinyal (WebSocket)

async def send(ws, obj):
    try:
        await ws.send_json(obj)
    except (ConnectionError, RuntimeError, TypeError):
        pass


def kick(ws, code, reason):
    task = asyncio.create_task(ws.close(code=code, message=reason.encode()))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def forget_if_empty(rid):
    room = rooms.get(rid)
    if room is not None and room.host is None and not room.viewers:
        del rooms[rid]


async def join(ws, msg):
    """Ilk mesaji isler. (rol, oda, izleyici_kimligi) ya da None dondurur."""
    if not isinstance(msg, dict) or msg.get("type") != "join":
        return None

    if msg.get("role") == "host":
        key = msg.get("key")
        if not valid_key(key):
            return None
        rid = room_id_for(key)
        room = rooms.setdefault(rid, Room())
        old, room.host = room.host, ws
        if old is not None:
            kick(old, REPLACED, "replaced")
        await send(ws, {"type": "welcome", "room": rid, "ice": ICE, "viewers": list(room.viewers),
                        "whip": state["mtx"], "obs": room.obs})
        if old is None:
            for viewer in list(room.viewers.values()):
                await send(viewer, {"type": "host-joined"})
        return "host", rid, None

    if msg.get("role") == "viewer":
        rid, vid = msg.get("room"), msg.get("id")
        if not (isinstance(rid, str) and ROOM_RE.match(rid)):
            return None
        if not (isinstance(vid, str) and ID_RE.match(vid)):
            return None
        room = rooms.setdefault(rid, Room())
        old = room.viewers.get(vid)
        if old is None and len(room.viewers) >= MAX_VIEWERS:
            forget_if_empty(rid)
            await ws.close(code=FULL, message=b"full")
            return None
        room.viewers[vid] = ws
        if old is not None:
            kick(old, REPLACED, "replaced")
        await send(ws, {"type": "welcome", "ice": ICE, "host": room.host is not None, "obs": room.obs})
        if old is None and room.host is not None:
            await send(room.host, {"type": "viewer-joined", "id": vid})
        return "viewer", rid, vid

    return None


async def leave(ws, role, rid, vid):
    room = rooms.get(rid)
    if room is None:
        return
    if role == "host":
        if room.host is ws:
            room.host = None
            for viewer in list(room.viewers.values()):
                await send(viewer, {"type": "host-left"})
    elif room.viewers.get(vid) is ws:
        del room.viewers[vid]
        if room.host is not None:
            await send(room.host, {"type": "viewer-left", "id": vid})
    forget_if_empty(rid)


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=64 * 1024)
    await ws.prepare(request)

    try:
        first = await ws.receive_json(timeout=10)
    except (asyncio.TimeoutError, TypeError, ValueError, RuntimeError):
        await ws.close(code=BAD_JOIN, message=b"join")
        return ws

    joined = await join(ws, first)
    if joined is None:
        if not ws.closed:
            await ws.close(code=BAD_JOIN, message=b"join")
        return ws
    role, rid, vid = joined

    try:
        async for raw in ws:
            if raw.type != WSMsgType.TEXT:
                continue
            try:
                msg = raw.json()
            except ValueError:
                continue
            if not isinstance(msg, dict) or msg.get("type") != "signal":
                continue
            room = rooms.get(rid)
            if room is None:
                continue
            if role == "host":
                if room.host is not ws:
                    continue
                target = room.viewers.get(msg.get("to"))
                if target is not None:
                    await send(target, {"type": "signal", "data": msg.get("data")})
            elif room.viewers.get(vid) is ws and room.host is not None:
                await send(room.host, {"type": "signal", "from": vid, "data": msg.get("data")})
    finally:
        await leave(ws, role, rid, vid)
    return ws


# ---------------------------------------------------------------- OBS yolu (WHIP giris, WHEP izleme)

FORWARD_REQUEST = ("Content-Type", "If-Match", "If-None-Match")
FORWARD_RESPONSE = ("Content-Type", "ETag", "Accept-Patch", "Link", "ID")


async def live_proxy(request):
    """/live/<oda>/whip  -> OBS yayini gonderir (Bearer = yayinci anahtari)
       /live/<oda>/whep  -> izleyici alir (linki bilen izler)"""
    if not state["mtx"]:
        return web.Response(status=503, text="OBS girisi bu sunucuda kapali\n")
    room, kind = request.match_info["room"], request.match_info["kind"]
    session = request.match_info.get("session")
    if not ROOM_RE.match(room) or (session is not None and not SESSION_RE.match(session)):
        return web.Response(status=404)

    if kind == "whip" and request.method == "POST":
        auth = request.headers.get("Authorization", "")
        key = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        if not valid_key(key) or not hmac.compare_digest(room_id_for(key), room):
            return web.Response(status=401, headers={"WWW-Authenticate": "Bearer"},
                                text="Bearer token gecersiz\n")

    url = f"{MTX_HTTP}/{room}/{kind}" + (f"/{session}" if session else "")
    headers = {h: request.headers[h] for h in FORWARD_REQUEST if h in request.headers}
    try:
        async with state["http"].request(request.method, url, headers=headers,
                                         data=await request.read()) as upstream:
            body = await upstream.read()
            out = {h: upstream.headers[h] for h in FORWARD_RESPONSE if h in upstream.headers}
            location = upstream.headers.get("Location")
            if location:
                out["Location"] = "/live" + urlsplit(location).path
            return web.Response(status=upstream.status, body=body, headers=out)
    except (ClientError, asyncio.TimeoutError):
        return web.Response(status=502, text="Medya sunucusuna ulasilamadi\n")


async def poll_obs():
    """MediaMTX'e saniyede bir 'hangi yayinlar canli' diye sorar, degisimi odadakilere bildirir."""
    while True:
        await asyncio.sleep(1)
        if not rooms:
            continue
        try:
            async with state["http"].get(MTX_API + "/v3/paths/list",
                                         params={"itemsPerPage": "1000"}) as response:
                if response.status != 200:
                    continue
                data = await response.json()
            live = {item.get("name") for item in data.get("items", []) if item.get("ready")}
        except (ClientError, asyncio.TimeoutError, ValueError, AttributeError):
            continue
        for rid, room in list(rooms.items()):
            flag = rid in live
            if flag == room.obs:
                continue
            room.obs = flag
            for peer in [room.host, *room.viewers.values()]:
                if peer is not None:
                    await send(peer, {"type": "obs", "live": flag})


def find_mediamtx():
    explicit = os.environ.get("MEDIAMTX_BIN")
    if explicit:
        return explicit if Path(explicit).is_file() else None
    for name in ("mediamtx", "mediamtx.exe"):
        if (HERE / name).is_file():
            return str(HERE / name)
    return shutil.which("mediamtx")


async def supervise(binary, env):
    while True:
        proc = await asyncio.create_subprocess_exec(binary, str(MTX_CONFIG), env=env)
        try:
            code = await proc.wait()
        except asyncio.CancelledError:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 5)
            except (ProcessLookupError, asyncio.TimeoutError):
                pass
            raise
        print(f"MediaMTX kapandi (kod {code}); 2 sn sonra yeniden baslatiliyor", flush=True)
        await asyncio.sleep(2)


async def media_server(app):
    state["http"] = ClientSession(timeout=ClientTimeout(total=10))
    background = []
    binary = find_mediamtx()
    if binary:
        env = dict(os.environ)
        if env.get("PUBLIC_IP") and not env.get("MTX_WEBRTCADDITIONALHOSTS"):
            env["MTX_WEBRTCADDITIONALHOSTS"] = env["PUBLIC_IP"]
        state["mtx"] = True
        background = [asyncio.create_task(supervise(binary, env)), asyncio.create_task(poll_obs())]
        print("OBS girisi acik (MediaMTX)", flush=True)
    else:
        print("MediaMTX bulunamadi: OBS girisi kapali, tarayicidan paylasim calisir", flush=True)
    print(f"Perde hazir: http://localhost:{PORT}", flush=True)

    yield

    for task in background:
        task.cancel()
    await asyncio.gather(*background, return_exceptions=True)
    await state["http"].close()


# ---------------------------------------------------------------- sayfa

async def index(request):
    return web.Response(text=INDEX.read_text(encoding="utf-8"), content_type="text/html",
                        charset="utf-8", headers=PAGE_HEADERS)


async def healthz(request):
    return web.Response(text="ok\n")


def make_app():
    app = web.Application(client_max_size=256 * 1024)
    app.cleanup_ctx.append(media_server)
    app.router.add_get("/", index)
    app.router.add_get("/index.html", index)
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/ws", ws_handler)
    for method in ("POST", "OPTIONS"):
        app.router.add_route(method, "/live/{room}/{kind:whip|whep}", live_proxy)
    for method in ("PATCH", "DELETE", "OPTIONS"):
        app.router.add_route(method, "/live/{room}/{kind:whip|whep}/{session}", live_proxy)
    return app


if __name__ == "__main__":
    # host=None: IPv4 ve IPv6'nin ikisini de dinler (konteyner ici saglik kontrolu localhost -> ::1 kullanabiliyor).
    web.run_app(make_app(), host=None, port=PORT, print=None, access_log=None)
