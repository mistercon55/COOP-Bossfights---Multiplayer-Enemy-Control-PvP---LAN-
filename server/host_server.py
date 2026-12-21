"""LANBossfight33 Host Server.

Bridges the UE4SS Lua mod (via ipc/request.json and ipc/response.json) with Player 2
over the local network (LAN):
  - TCP JSON-lines server on port 9033 (for client.py console client)
  - Optional HTTP web UI on port 8033 (works from any phone/PC browser on LAN)
"""

from __future__ import annotations

import json
import locale
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional


def detect_system_lang() -> str:
    """Detect UI language from environment override or OS locale ('ru' or 'en')."""
    env_override = os.environ.get("LANBOSSFIGHT_LANG", "").strip().lower()
    if env_override.startswith("ru"):
        return "ru"
    if env_override.startswith("en"):
        return "en"
    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # Primary language ID 0x19 = LANG_RUSSIAN
            if (lang_id & 0x3FF) == 0x19:
                return "ru"
            return "en"
        except Exception:
            pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(var, "").strip().lower()
        if val.startswith("ru"):
            return "ru"
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("ru") or "russian" in loc:
            return "ru"
    except Exception:
        pass
    return "en"


SYS_LANG = detect_system_lang()

HOST_STRINGS = {
    "en": {
        "ai_random": "AI/random",
        "auto": "auto",
        "slot": "slot",
        "slot_cap": "Slot",
        "target": "target",
        "server_title": "LANBossfight33 Host Server",
        "console_client": "Console client",
        "browser_ui": "Browser UI",
        "local_test": "Local test",
        "ipc_folder": "IPC folder",
        "language": "Language",
        "waiting": "Waiting for enemy turns and Player 2...",
        "stopping": "Stopping server.",
        "tcp_connected": "Player 2 connected from",
        "tcp_disconnected": "Player 2 disconnected:",
        "turn_enemy": "Enemy",
    },
    "ru": {
        "ai_random": "AI/случайно",
        "auto": "авто",
        "slot": "слот",
        "slot_cap": "Слот",
        "target": "цель",
        "server_title": "LANBossfight33 Host Server",
        "console_client": "Консольный клиент",
        "browser_ui": "Браузер (Web UI)",
        "local_test": "Локальный тест",
        "ipc_folder": "Папка IPC",
        "language": "Язык",
        "waiting": "Ожидание ходов врагов и Игрока 2...",
        "stopping": "Остановка сервера.",
        "tcp_connected": "Игрок 2 подключился:",
        "tcp_disconnected": "Игрок 2 отключился:",
        "turn_enemy": "Враг",
    },
}


def tr(key: str) -> str:
    return HOST_STRINGS.get(SYS_LANG, HOST_STRINGS["en"])[key]

BASE_DIR = Path(__file__).resolve().parent.parent
IPC_DIR = BASE_DIR / "ipc"
REQUEST_PATH = IPC_DIR / "request.json"
RESPONSE_PATH = IPC_DIR / "response.json"
SCREENSHOT_PATH = IPC_DIR / "screen.jpg"

TCP_PORT = 9033
HTTP_PORT = 8033

state_lock = threading.Lock()
screenshot_lock = threading.Lock()
latest_screenshot: Optional[bytes] = None
latest_screenshot_ts: float = 0.0
current_request: Optional[dict] = None
last_answered_id: int = 0
tcp_clients: list[socket.socket] = []


def _find_game_window() -> Optional[tuple[int, int, int, int, int]]:
    """Return (hwnd, x, y, w, h) for the Expedition 33 window, ignoring Explorer/console windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[tuple[int, int, int, int, int]] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        cbuf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cbuf, 128)
        cls = cbuf.value
        if cls in ("CabinetWClass", "ExploreWClass", "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.lower()
        if cls == "UnrealWindow" or "expedition 33" in title or "clair obscur" in title:
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                if w >= 320 and h >= 200:
                    # Prefer UnrealWindow exact match first
                    if cls == "UnrealWindow":
                        found.insert(0, (hwnd, rect.left, rect.top, w, h))
                        return False
                    found.append((hwnd, rect.left, rect.top, w, h))
        return True

    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    return found[0] if found else None


def capture_screenshot(max_width: int = 960) -> Optional[bytes]:
    """Capture ONLY the Expedition 33 window via PrintWindow (PW_RENDERFULLCONTENT),
    falling back to StretchBlt of the window/screen if DX12 returns a blank frame."""
    global latest_screenshot, latest_screenshot_ts
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    with screenshot_lock:
        try:
            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32
            gdiplus = ctypes.windll.gdiplus

            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass

            # 64-bit safe signatures
            user32.GetDC.argtypes = [wintypes.HWND]
            user32.GetDC.restype = wintypes.HDC
            user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
            user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
            user32.PrintWindow.restype = wintypes.BOOL
            gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
            gdi32.CreateCompatibleDC.restype = wintypes.HDC
            gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
            gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
            gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
            gdi32.SelectObject.restype = wintypes.HGDIOBJ
            gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
            gdi32.StretchBlt.argtypes = [
                wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.DWORD,
            ]
            gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
            gdi32.GetPixel.restype = wintypes.DWORD
            gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
            gdi32.DeleteDC.argtypes = [wintypes.HDC]
            gdiplus.GdipCreateBitmapFromHBITMAP.argtypes = [wintypes.HBITMAP, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
            gdiplus.GdipDisposeImage.argtypes = [ctypes.c_void_p]

            class GdiplusStartupInput(ctypes.Structure):
                _fields_ = [
                    ("GdiplusVersion", ctypes.c_uint32),
                    ("DebugEventCallback", ctypes.c_void_p),
                    ("SuppressBackgroundThread", wintypes.BOOL),
                    ("SuppressExternalCodecs", wintypes.BOOL),
                ]

            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", ctypes.c_uint32),
                    ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            win = _find_game_window()
            if win:
                hwnd, sx, sy, sw, sh = win
            else:
                hwnd = None
                sx, sy = 0, 0
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
            if sw <= 0 or sh <= 0:
                return None

            nw = min(max_width, sw)
            nh = max(1, int(sh * (nw / sw)))

            hdc_scr = user32.GetDC(None)
            hdc_dst = gdi32.CreateCompatibleDC(hdc_scr)
            hbmp_dst = gdi32.CreateCompatibleBitmap(hdc_scr, nw, nh)
            old_dst = gdi32.SelectObject(hdc_dst, hbmp_dst)
            gdi32.SetStretchBltMode(hdc_dst, 4)  # HALFTONE

            captured_window_only = False
            if hwnd:
                hdc_win = gdi32.CreateCompatibleDC(hdc_scr)
                hbmp_win = gdi32.CreateCompatibleBitmap(hdc_scr, sw, sh)
                old_win = gdi32.SelectObject(hdc_win, hbmp_win)
                try:
                    # PW_RENDERFULLCONTENT (2) captures ONLY this window even when obscured!
                    ok = user32.PrintWindow(hwnd, hdc_win, 2)
                    if ok:
                        non_black = False
                        for gx in (1, 2, 3, 4):
                            for gy in (1, 2, 3, 4):
                                px = gdi32.GetPixel(hdc_win, (sw * gx) // 5, (sh * gy) // 5)
                                if px != 0 and px != 0xFFFFFFFF:
                                    non_black = True
                                    break
                            if non_black:
                                break
                        if non_black:
                            gdi32.StretchBlt(hdc_dst, 0, 0, nw, nh, hdc_win, 0, 0, sw, sh, 0x00CC0020)
                            captured_window_only = True
                finally:
                    gdi32.SelectObject(hdc_win, old_win)
                    gdi32.DeleteObject(hbmp_win)
                    gdi32.DeleteDC(hdc_win)

            if not captured_window_only:
                # Fallback if PrintWindow returned black (e.g. exclusive fullscreen DX12)
                gdi32.StretchBlt(hdc_dst, 0, 0, nw, nh, hdc_scr, sx, sy, sw, sh, 0x00CC0020)

            gdi32.SelectObject(hdc_dst, old_dst)

            token = ctypes.c_size_t()
            si = GdiplusStartupInput(1, None, False, False)
            gdiplus.GdiplusStartup(ctypes.byref(token), ctypes.byref(si), None)
            try:
                gpbmp = ctypes.c_void_p()
                if gdiplus.GdipCreateBitmapFromHBITMAP(hbmp_dst, None, ctypes.byref(gpbmp)) == 0 and gpbmp:
                    jpg_clsid = GUID(0x557CF401, 0x1A04, 0x11D3, (ctypes.c_ubyte * 8)(0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E))
                    IPC_DIR.mkdir(parents=True, exist_ok=True)
                    tmp = SCREENSHOT_PATH.with_suffix(".jpg.tmp")
                    st = gdiplus.GdipSaveImageToFile(gpbmp, ctypes.c_wchar_p(str(tmp)), ctypes.byref(jpg_clsid), None)
                    gdiplus.GdipDisposeImage(gpbmp)
                    if st == 0 and tmp.exists():
                        data = tmp.read_bytes()
                        try:
                            os.replace(tmp, SCREENSHOT_PATH)
                        except OSError:
                            pass
                        latest_screenshot = data
                        latest_screenshot_ts = time.time()
                        return data
            finally:
                gdiplus.GdiplusShutdown(token)
                gdi32.DeleteObject(hbmp_dst)
                gdi32.DeleteDC(hdc_dst)
                user32.ReleaseDC(None, hdc_scr)
        except Exception as exc:
            print(f"[SCREENSHOT] Error: {exc}")
        return None


def get_lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and ip not in ips:
            ips.append(ip)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips or ["127.0.0.1"]


def write_response(request_id: int, choice_index: int, mode: str = "pick", target_spot: int = -1) -> bool:
    global last_answered_id, current_request
    with state_lock:
        if current_request is None or current_request.get("request_id") != request_id:
            return False
        if last_answered_id == request_id:
            return False
        payload = {
            "request_id": request_id,
            "choice_index": choice_index,
            "mode": mode,
            "target_spot": int(target_spot),
        }
        tmp = RESPONSE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, RESPONSE_PATH)
        last_answered_id = request_id
        chosen_name = tr("ai_random")
        if mode == "pick":
            for sk in current_request.get("skills", []):
                if sk.get("index") == choice_index:
                    chosen_name = sk.get("name", f"#{choice_index}")
                    break
        target_name = ""
        target_label = tr("auto")
        if target_spot >= 0:
            for h in current_request.get("heroes", []):
                if h.get("spot") == target_spot:
                    target_name = h.get("name", "")
                    target_label = target_name or f"{tr('slot')} {target_spot}"
                    break
            else:
                target_label = f"{tr('slot')} {target_spot}"
        enemy_name = current_request.get("enemy_name", "")
        enemy_label = enemy_name
        spot = current_request.get("spot_index", -1)
        if spot is not None and spot >= 0:
            enemy_label = f"{enemy_name} [{tr('slot_cap')} {spot}]"
        print(f"[SENT] req={request_id} ({enemy_label}) -> {mode} #{choice_index} ({chosen_name}) | {tr('target')}: {target_label}")
        current_request = None
        broadcast({
            "type": "answered",
            "request_id": request_id,
            "choice_index": choice_index,
            "mode": mode,
            "name": chosen_name,
            "enemy_name": enemy_name,
            "spot_index": spot,
            "enemy_label": enemy_label,
            "target_spot": int(target_spot),
            "target_name": target_name,
            "target_label": target_label,
        })
        return True


def broadcast(msg: dict) -> None:
    line = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
    dead: list[socket.socket] = []
    for sock in list(tcp_clients):
        try:
            sock.sendall(line)
        except OSError:
            dead.append(sock)
    for sock in dead:
        try:
            tcp_clients.remove(sock)
            sock.close()
        except (ValueError, OSError):
            pass


def ipc_watcher() -> None:
    global current_request, last_answered_id
    last_seen_sig: tuple[int, int] | None = None
    IPC_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            if REQUEST_PATH.exists():
                st = REQUEST_PATH.stat()
                raw = REQUEST_PATH.read_text(encoding="utf-8", errors="replace").strip()
                if raw:
                    data = json.loads(raw)
                    rid = int(data.get("request_id", 0))
                    sig = (st.st_mtime_ns, rid)
                    if rid > 0 and sig != last_seen_sig:
                        last_seen_sig = sig
                        # Capture a fresh frame of the game shortly after the enemy turn starts
                        threading.Thread(target=lambda: (time.sleep(0.15), capture_screenshot()), daemon=True).start()
                        with state_lock:
                            if rid < last_answered_id:
                                last_answered_id = 0
                            current_request = data
                            print(f"\n[TURN] req={rid} {tr('turn_enemy')}: {data.get('enemy_name')} "
                                  f"(HP {data.get('hp')}/{data.get('max_hp')}) "
                                  f"skills={len(data.get('skills', []))}")
                            for sk in data.get("skills", []):
                                print(f"   {sk['index']}. {sk['name']}")
                            broadcast({"type": "request", "data": data})
        except (json.JSONDecodeError, OSError, ValueError):
            pass
        time.sleep(0.1)


def handle_tcp_client(conn: socket.socket, addr: tuple[str, int]) -> None:
    print(f"[TCP] {tr('tcp_connected')} {addr[0]}:{addr[1]}")
    with state_lock:
        tcp_clients.append(conn)
        if current_request is not None:
            try:
                conn.sendall((json.dumps({"type": "request", "data": current_request}, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass
    buf = b""
    try:
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                raw_line, buf = buf.split(b"\n", 1)
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if msg.get("type") == "choice":
                    rid = int(msg.get("request_id", 0))
                    idx = int(msg.get("choice_index", 0))
                    mode = str(msg.get("mode", "pick"))
                    tspot = int(msg.get("target_spot", -1))
                    ok = write_response(rid, idx, mode, tspot)
                    conn.sendall((json.dumps({"type": "ack", "ok": ok, "request_id": rid}) + "\n").encode("utf-8"))
    except OSError:
        pass
    finally:
        print(f"[TCP] {tr('tcp_disconnected')} {addr[0]}:{addr[1]}")
        with state_lock:
            if conn in tcp_clients:
                tcp_clients.remove(conn)
        try:
            conn.close()
        except OSError:
            pass


def tcp_server() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", TCP_PORT))
    srv.listen(8)
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_tcp_client, args=(conn, addr), daemon=True).start()


HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LANBossfight33 — Enemy Control</title>
<style>
  body{font-family:system-ui,-apple-system,sans-serif;background:#11131a;color:#eee;max-width:780px;margin:1.25rem auto;padding:0 1rem}
  .header{display:flex;justify-content:space-between;align-items:center;gap:.5rem;margin:0 0 .9rem}
  h1{font-size:1.2rem;color:#e6c07b;margin:0}
  .lang-btn{font-size:.76rem;padding:.24rem .55rem;border:1px solid #3c4560;border-radius:6px;background:#1b1f2a;color:#c8d0e0;cursor:pointer}
  .lang-btn:hover{border-color:#e6c07b;color:#fff}
  .card{background:#1b1f2a;border:1px solid #2e3447;border-radius:10px;padding:1rem 1.2rem;margin-bottom:1rem}
  .meta{color:#9aa3b2;font-size:.88rem;margin-bottom:.6rem}
  .section-title{color:#9aa3b2;font-size:.78rem;text-transform:uppercase;letter-spacing:.04em;margin:.7rem 0 .35rem}
  .heroes{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:.5rem;margin-bottom:.4rem}
  .hero{background:#141824;border:1px solid #2c354c;border-radius:8px;padding:.55rem .7rem;cursor:pointer;transition:.12s}
  .hero:hover{border-color:#6ec1e4}
  .hero.sel{border-color:#e6c07b;background:#2a2417;box-shadow:0 0 0 1px #e6c07b}
  .hero.dead{opacity:.45;cursor:not-allowed}
  .hero-top{display:flex;justify-content:space-between;align-items:center;font-weight:600;font-size:.93rem}
  .hpbar{height:6px;background:#262c3d;border-radius:3px;margin:.3rem 0;overflow:hidden}
  .hpfill{height:100%;background:linear-gradient(90deg,#3da35d,#74c67a)}
  .stats{font-size:.8rem;color:#b8c2d4;display:flex;gap:.55rem;flex-wrap:wrap;margin-bottom:.25rem}
  .buffs{display:flex;flex-wrap:wrap;gap:.25rem;margin-top:.25rem}
  .buff{font-size:.72rem;padding:.12rem .38rem;border-radius:4px;background:#25334a;color:#cbe0ff;border:1px solid #385074}
  .buff.debuff{background:#3d2228;color:#ffb8c2;border-color:#6c333f}
  .auto-tgt{display:inline-block;font-size:.82rem;padding:.32rem .65rem;border-radius:6px;border:1px solid #3c4560;background:#1c2231;color:#ccc;cursor:pointer;margin-bottom:.3rem}
  .auto-tgt.sel{border-color:#e6c07b;background:#2a2417;color:#ffe09c}
  .order{background:#141720;border:1px solid #262c3d;border-radius:8px;padding:.55rem .8rem;margin:.45rem 0 .7rem;font-size:.86rem}
  .row{padding:.16rem .35rem;border-radius:4px;margin:.1rem 0}
  .row.enemy{color:#f5b7b1}
  .row.player{color:#a9cce3}
  .row.target{background:#3a2f18;color:#ffd97d;font-weight:600}
  .row.current{border-left:3px solid #6ec1e4;padding-left:.5rem}
  .skills{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:.4rem}
  button.sk{display:block;width:100%;text-align:left;padding:.7rem .85rem;border:1px solid #3c4560;border-radius:8px;background:#23293a;color:#fff;font-size:.93rem;cursor:pointer}
  button.sk:hover{background:#323c56;border-color:#e6c07b}
  button.auto{margin-top:.5rem;width:100%;padding:.7rem;border:1px solid #6e4f7a;border-radius:8px;background:#2d2633;color:#d9b8e6;font-size:.93rem;cursor:pointer}
  button.auto:hover{background:#3b3044}
  .badge{background:#7a2323;color:#fff;padding:.12rem .45rem;border-radius:4px;font-size:.73rem;margin-left:.4rem}
  .shot-box{margin-top:.85rem;border-top:1px solid #2e3447;padding-top:.75rem}
  .shot-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:.4rem}
  .shot-btn{font-size:.8rem;padding:.28rem .65rem;border:1px solid #3c4560;border-radius:6px;background:#23293a;color:#ddd;cursor:pointer}
  .shot-btn:hover{border-color:#e6c07b}
  .shot-img{display:block;width:100%;border-radius:8px;border:1px solid #2e3447;background:#0d0f15}
  .wait{color:#8c96a8;text-align:center;padding:2rem 0}
</style>
</head>
<body>
<div class="header">
  <h1 id="pageTitle">LANBossfight33 — Enemy Control</h1>
  <button id="langBtn" class="lang-btn" onclick="toggleLang()">EN / RU</button>
</div>
<div id="root" class="card"><div class="wait">Waiting for enemy turn…</div></div>
<script>
const I18N = {
  en: {
    locale: 'en-US',
    docTitle: 'LANBossfight33 — Enemy Control',
    headerTitle: 'LANBossfight33 — Enemy Control',
    waiting: 'Waiting for enemy turn…',
    sent: 'Sent! Waiting for next turn…',
    slotCap: 'Slot',
    slotLow: 'slot',
    paused: 'PAUSED',
    waitingChoice: 'waiting for choice',
    turn: 'Turn',
    request: 'Request',
    targetSection: 'Attack target (click a hero, or leave "Auto" for AoE/default behavior)',
    autoTarget: 'Auto / default',
    dead: 'DEAD',
    turnSuffix: 't',
    orderTitle: 'Turn order (synced with game HUD):',
    nowPrefix: '▶ Now: ',
    roleEnemy: 'ENEMY',
    rolePlayer: 'player',
    pickingNow: '← PICKING NOW',
    chooseAttack: 'Choose an attack',
    aiChoose: '🎲 Let AI choose the attack',
    playerView: 'Player View',
    refreshFrame: '🔄 Refresh frame',
    gameScreenAlt: 'Game screen',
  },
  ru: {
    locale: 'ru-RU',
    docTitle: 'LANBossfight33 — Выбор атаки',
    headerTitle: 'LANBossfight33 — Контроль врагов',
    waiting: 'Ожидание хода врага…',
    sent: 'Отправлено! Ожидание следующего хода…',
    slotCap: 'Слот',
    slotLow: 'слот',
    paused: 'ПАУЗА',
    waitingChoice: 'ожидание выбора',
    turn: 'Ход',
    request: 'Запрос',
    targetSection: 'Цель атаки (нажми на персонажа, либо оставь «Авто» для AoE/обычного поведения)',
    autoTarget: 'Авто / по умолчанию',
    dead: 'МЁРТВ',
    turnSuffix: 'х',
    orderTitle: 'Порядок ходов (как в игре):',
    nowPrefix: '▶ Сейчас: ',
    roleEnemy: 'ВРАГ',
    rolePlayer: 'игрок',
    pickingNow: '← ВЫБИРАЕШЬ СЕЙЧАС',
    chooseAttack: 'Выбери атаку',
    aiChoose: '🎲 Пусть AI выберет атаку сам',
    playerView: 'Вид от лица игрока',
    refreshFrame: '🔄 Обновить кадр',
    gameScreenAlt: 'Экран игры',
  }
};

function detectBrowserLang(){
  try {
    const saved = localStorage.getItem('lb33_lang');
    if(saved === 'en' || saved === 'ru') return saved;
  } catch(e){}
  const langs = (navigator.languages && navigator.languages.length) ? navigator.languages : [navigator.language || 'en'];
  for(const l of langs){
    if(String(l).toLowerCase().startsWith('ru')) return 'ru';
  }
  return 'en';
}

let lang = detectBrowserLang();
function t(key){ return (I18N[lang] || I18N.en)[key]; }

function applyStaticLang(){
  document.documentElement.lang = lang;
  document.title = t('docTitle');
  const h = document.getElementById('pageTitle');
  if(h) h.textContent = t('headerTitle');
  const b = document.getElementById('langBtn');
  if(b) b.textContent = lang === 'ru' ? 'RU / EN' : 'EN / RU';
}

function toggleLang(){
  lang = lang === 'ru' ? 'en' : 'ru';
  try { localStorage.setItem('lb33_lang', lang); } catch(e){}
  applyStaticLang();
  if(currentReq){
    render(currentReq);
  } else {
    document.getElementById('root').innerHTML = `<div class="wait">${esc(t(lastSig === 'SENT' ? 'sent' : 'waiting'))}</div>`;
  }
}

let lastReqId = 0;
let lastSig = "";
let selectedTargetSpot = -1;
let currentReq = null;

function selectTarget(spot){
  selectedTargetSpot = spot;
  if(currentReq) render(currentReq);
}

function isDebuff(b){
  const n = (b.name||"").toLowerCase();
  const tp = b.type || 0;
  if (/^burn$|ожог|^mark$|метк|^stun$|оглуш|defenceless|уязв|powerless|слаб|^slow$|замед|poison|яд|bleed|кровот|frozen|замор|blight|exhaust|silence|немот|invert|инверт|cursed|прокл|fragil|charm|dizzy/.test(n)) return true;
  return tp === 2 || tp === 3;
}

function render(req){
  currentReq = req;
  const loc = t('locale');
  const root = document.getElementById('root');
  const boss = req.is_boss ? '<span class="badge">BOSS</span>' : '';
  const spot = (req.spot_index !== undefined && req.spot_index >= 0) ? ` [${t('slotCap')} ${req.spot_index}]` : '';
  const ptag = req.paused ? ` · <span style="color:#f0a860">${t('paused')}</span>` : ` · <span style="color:#8cd9a0">${t('waitingChoice')}</span>`;
  let html = `<div><strong>${esc(req.enemy_name)}${spot}</strong>${boss}</div>`;
  html += `<div class="meta">HP: ${req.hp.toLocaleString(loc)}${req.max_hp>0?' / '+req.max_hp.toLocaleString(loc):''} · ${t('turn')} #${req.turn_count} · ${t('request')} #${req.request_id}${ptag}</div>`;

  if(req.heroes && req.heroes.length){
    html += `<div class="section-title">${esc(t('targetSection'))}</div>`;
    html += `<div class="auto-tgt ${selectedTargetSpot===-1?'sel':''}" onclick="selectTarget(-1)">${esc(t('autoTarget'))}</div>`;
    html += `<div class="heroes">`;
    for(const h of req.heroes){
      const pct = h.max_hp>0 ? Math.max(0, Math.min(100, Math.round(h.hp*100/h.max_hp))) : 100;
      const sel = (!h.dead && selectedTargetSpot===h.spot) ? 'sel' : '';
      const deadCls = h.dead ? 'dead' : '';
      const click = h.dead ? '' : `onclick="selectTarget(${h.spot})"`;
      html += `<div class="hero ${sel} ${deadCls}" ${click}>`;
      html += `<div class="hero-top"><span>${esc(h.name)}</span><span>${h.dead?esc(t('dead')):h.hp.toLocaleString(loc)+'/'+h.max_hp.toLocaleString(loc)}</span></div>`;
      html += `<div class="hpbar"><div class="hpfill" style="width:${h.dead?0:pct}%"></div></div>`;
      html += `<div class="stats"><span>🛡 ${h.shields}</span><span>⚡ ${h.ap} AP</span><span>${esc(t('slotCap'))} ${h.spot}</span></div>`;
      if(h.buffs && h.buffs.length){
        html += `<div class="buffs">`;
        for(const b of h.buffs){
          const extra = [];
          if(b.stacks > 1) extra.push('×'+b.stacks);
          if(!b.perm && b.turns > 0) extra.push(b.turns+t('turnSuffix'));
          html += `<span class="buff ${isDebuff(b)?'debuff':''}">${esc(b.name)}${extra.length?' '+extra.join(' '):''}</span>`;
        }
        html += `</div>`;
      }
      html += `</div>`;
    }
    html += `</div>`;
  }

  if(req.turn_order && req.turn_order.length){
    html += `<div class="order"><div style="color:#9aa3b2;font-size:.78rem;margin-bottom:.2rem">${esc(t('orderTitle'))}</div>`;
    req.turn_order.forEach((item, i) => {
      const cls = ['row', item.is_enemy?'enemy':'player', item.is_target?'target':'', item.is_current?'current':''].join(' ');
      const prefix = item.is_current ? t('nowPrefix') : `${i+1}. `;
      const role = item.is_enemy ? (item.spot>=0 ? `${t('roleEnemy')}, ${t('slotLow')} ${item.spot}` : t('roleEnemy')) : t('rolePlayer');
      const mark = item.is_target ? ` <b>${esc(t('pickingNow'))}</b>` : '';
      html += `<div class="${cls}">${prefix}${esc(item.name)} (${role})${mark}</div>`;
    });
    html += `</div>`;
  }

  html += `<div class="section-title">${esc(t('chooseAttack'))}</div><div class="skills">`;
  for(const sk of req.skills){
    html += `<button class="sk" onclick="send(${req.request_id},${sk.index},'pick')"><b>${sk.index}.</b> ${esc(sk.name)}</button>`;
  }
  html += `</div>`;
  html += `<button class="auto" onclick="send(${req.request_id},0,'auto')">${esc(t('aiChoose'))}</button>`;
  html += `<div class="shot-box"><div class="shot-head"><span class="section-title" style="margin:0">${esc(t('playerView'))}</span><button class="shot-btn" onclick="refreshShot()">${esc(t('refreshFrame'))}</button></div><img id="shotImg" class="shot-img" src="/api/screenshot?req=${req.request_id}&t=${Date.now()}" alt="${esc(t('gameScreenAlt'))}" onerror="this.style.display='none'"></div>`;
  root.innerHTML = html;
}

function refreshShot(){
  const img = document.getElementById('shotImg');
  if(!img) return;
  img.style.display = 'block';
  img.src = `/api/screenshot?fresh=1&t=${Date.now()}`;
}

async function poll(){
  try {
    const r = await fetch('/api/state');
    const s = await r.json();
    if(!s.request){
      if(lastSig !== "WAIT" && lastSig !== "SENT"){
        lastSig = "WAIT";
        lastReqId = 0;
        currentReq = null;
        document.getElementById('root').innerHTML = `<div class="wait">${esc(t('waiting'))}</div>`;
      }
      return;
    }
    const req = s.request;
    const sig = req.request_id + ":" + req.paused;
    if(sig === lastSig) return;
    if(req.request_id !== lastReqId){
      lastReqId = req.request_id;
      selectedTargetSpot = -1;
    }
    lastSig = sig;
    render(req);
  } catch(e){}
}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
async function send(rid,idx,mode){
  await fetch('/api/choose',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:rid,choice_index:idx,mode,target_spot:selectedTargetSpot})});
  lastSig = "SENT";
  currentReq = null;
  document.getElementById('root').innerHTML = `<div class="wait">${esc(t('sent'))}</div>`;
}
applyStaticLang();
document.getElementById('root').innerHTML = `<div class="wait">${esc(t('waiting'))}</div>`;
setInterval(poll, 250);
poll();
</script>
</body>
</html>
"""


class WebHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/api/screenshot"):
            fresh = "fresh=1" in self.path
            data = None
            if fresh or latest_screenshot is None or (time.time() - latest_screenshot_ts) > 2.0:
                data = capture_screenshot()
            if data is None:
                data = latest_screenshot
            if data:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
        elif self.path == "/api/state":
            with state_lock:
                body = json.dumps({"request": current_request}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:
        if self.path == "/api/choose":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            try:
                msg = json.loads(raw.decode("utf-8"))
                ok = write_response(int(msg["request_id"]), int(msg.get("choice_index", 0)), str(msg.get("mode", "pick")), int(msg.get("target_spot", -1)))
                body = json.dumps({"ok": ok}).encode("utf-8")
                self.send_response(200)
            except Exception as exc:
                body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                self.send_response(400)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


def main() -> None:
    IPC_DIR.mkdir(parents=True, exist_ok=True)
    if RESPONSE_PATH.exists():
        RESPONSE_PATH.unlink()

    ips = get_lan_ips()
    print("=" * 58)
    print(f"  {tr('server_title')}")
    print("=" * 58)
    for ip in ips:
        print(f"  {tr('console_client')}: python client.py {ip}")
        print(f"  {tr('browser_ui')}:     http://{ip}:{HTTP_PORT}")
    print(f"  {tr('local_test')}:     python client.py 127.0.0.1")
    print(f"  {tr('ipc_folder')}:     {IPC_DIR}")
    print(f"  {tr('language')}:       {SYS_LANG} (override: LANBOSSFIGHT_LANG=en|ru)")
    print("=" * 58)
    print(tr("waiting"))

    threading.Thread(target=ipc_watcher, daemon=True).start()
    threading.Thread(target=tcp_server, daemon=True).start()

    httpd = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), WebHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print(f"\n{tr('stopping')}")


if __name__ == "__main__":
    main()
