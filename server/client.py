"""LANBossfight33 Standalone Console Client (no game needed!).

Features:
  - Auto-detects UI language from the OS (English default, Russian if OS is Russian).
    Override via environment variable LANBOSSFIGHT_LANG=en|ru.
  - Offers to open the browser Web UI (http://<host>:8033) for convenience!
  - Non-blocking keyboard input on Windows (msvcrt) so updated requests NEVER overlap prompts!
  - Displays full turn order queue (1:1 from HUD) + heroes' HP, shields, AP, and buffs/debuffs.
  - Lets Player 2 choose BOTH the attack AND the target hero (or Auto for AoE/default).

Usage:
    python client.py [host_ip] [port]
Default: 127.0.0.1 9033
"""

from __future__ import annotations

import json
import locale
import os
import socket
import sys
import threading
import time
import webbrowser

try:
    import msvcrt
    HAS_MSVCRT = True
except ImportError:
    HAS_MSVCRT = False

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9033
HTTP_PORT = 8033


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

STRINGS = {
    "en": {
        "none": "none",
        "turn_suffix": "t",
        "queue_empty": "  (turn order is empty for now)",
        "role_enemy_slot": "ENEMY, slot {spot}",
        "role_enemy": "ENEMY",
        "role_player": "player",
        "prefix_now": "  > Now: ",
        "picking_now": "  [<<< PICKING NOW]",
        "pause_hard": "PAUSED — game is waiting for your choice",
        "pause_live": "ENEMY TURN — choose an attack",
        "request": "Request",
        "turn": "Turn",
        "enemy": "ENEMY",
        "slot_cap": "Slot",
        "slot_low": "slot",
        "party_title": "  PLAYER HEROES:",
        "dead": "DEAD",
        "shield": "Shield",
        "buffs": "Buffs/debuffs",
        "order_title": "  TURN ORDER:",
        "ai_option": "  [ 0] Let AI choose (or press r)",
        "step1_prompt": "Step 1/2 — Choose attack (1-{max_idx}, r=AI) + Enter: {typed}",
        "chosen_attack": "  Selected attack: [{idx}] {name}",
        "auto_target_opt": "  [0 / Enter] Auto (default target / AoE)",
        "step2_prompt": "Step 2/2 — Choose target (1-{max_h}, 0/Enter=auto) + Enter: {typed}",
        "waiting_title": "  LANBossfight33 — Waiting for next enemy turn...",
        "web_hint": "  Web UI (easy click controls): {url}",
        "host_prompt": "Host IP [{default}]: ",
        "web_promo": "\nIt's easier to pick attacks and targets in a browser: {url}",
        "open_web_prompt": "Open web UI in browser? [Y/n]: ",
        "opened_web": "Opened {url}!",
        "keep_console_prompt": "Keep console client open too? [y/N]: ",
        "open_web_fail": "Could not open browser ({exc}), continuing in console.",
        "connecting": "Connecting to {host}:{port}...",
        "connected": "Connected! Waiting for enemy turn...",
        "sent": "Sent...",
        "server_closed": "Server closed the connection.",
        "answered": "[OK] {enemy}: {name} | target: {target}",
        "auto": "auto",
        "enemy_fallback": "enemy",
        "ai_random": "AI/random",
        "err_num_or_r": "Enter a number or 'r'.",
        "err_range": "Enter a number from 1 to {max_idx}.",
        "err_hero_or_0": "Enter a hero number or 0/Enter for auto.",
        "err_hero_range": "Enter a number from 1 to {max_h} (or 0).",
        "err_hero_dead": "{name} is dead — pick a living hero or 0.",
        "exit": "Exiting.",
    },
    "ru": {
        "none": "нет",
        "turn_suffix": "х",
        "queue_empty": "  (очередь ходов пока пуста)",
        "role_enemy_slot": "ВРАГ, слот {spot}",
        "role_enemy": "ВРАГ",
        "role_player": "игрок",
        "prefix_now": "  > Сейчас: ",
        "picking_now": "  [<<< ВЫБИРАЕШЬ СЕЙЧАС]",
        "pause_hard": "ПАУЗА — игра ждёт твой выбор",
        "pause_live": "ХОД ВРАГА — выбери атаку",
        "request": "Запрос",
        "turn": "Ход",
        "enemy": "ВРАГ",
        "slot_cap": "Слот",
        "slot_low": "слот",
        "party_title": "  ГЕРОИ ИГРОКА:",
        "dead": "МЁРТВ",
        "shield": "Щит",
        "buffs": "Бафы/дебафы",
        "order_title": "  ПОРЯДОК ХОДОВ:",
        "ai_option": "  [ 0] Пусть AI выберет сам (или клавиша r)",
        "step1_prompt": "Шаг 1/2 — Выбери атаку (1-{max_idx}, r=AI) + Enter: {typed}",
        "chosen_attack": "  Выбрана атака: [{idx}] {name}",
        "auto_target_opt": "  [0 / Enter] Авто (цель по умолчанию / AoE)",
        "step2_prompt": "Шаг 2/2 — Выбери цель (1-{max_h}, 0/Enter=авто) + Enter: {typed}",
        "waiting_title": "  LANBossfight33 — Ожидание следующего хода врага...",
        "web_hint": "  Веб-интерфейс (удобно кликать мышкой): {url}",
        "host_prompt": "IP хоста [{default}]: ",
        "web_promo": "\nУдобнее выбирать атаки и цели в браузере: {url}",
        "open_web_prompt": "Открыть веб-интерфейс в браузере? [Y/n]: ",
        "opened_web": "Открыл {url}!",
        "keep_console_prompt": "Оставить консольный клиент тоже? [y/N]: ",
        "open_web_fail": "Не удалось открыть браузер ({exc}), продолжаю в консоли.",
        "connecting": "Подключение к {host}:{port}...",
        "connected": "Подключено! Ожидаю ход врага...",
        "sent": "Отправлено...",
        "server_closed": "Сервер закрыл соединение.",
        "answered": "[OK] {enemy}: {name} | цель: {target}",
        "auto": "авто",
        "enemy_fallback": "враг",
        "ai_random": "AI/случайно",
        "err_num_or_r": "Введи число или 'r'.",
        "err_range": "Нужно число от 1 до {max_idx}.",
        "err_hero_or_0": "Введи номер героя или 0/Enter для авто.",
        "err_hero_range": "Нужно число от 1 до {max_h} (или 0).",
        "err_hero_dead": "{name} мёртв — выбери живого героя или 0.",
        "exit": "Выход.",
    },
}


def tr(key: str, **kwargs: object) -> str:
    text = STRINGS.get(SYS_LANG, STRINGS["en"])[key]
    return text.format(**kwargs) if kwargs else text


def clear_screen() -> None:
    if os.name == "nt":
        os.system("cls")
    else:
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


def format_num(value: int) -> str:
    if SYS_LANG == "ru":
        return f"{value:,}".replace(",", " ")
    return f"{value:,}"


def format_buffs(buffs: list[dict]) -> str:
    if not buffs:
        return tr("none")
    items: list[str] = []
    for b in buffs:
        name = b.get("name", "?")
        extra = []
        stacks = int(b.get("stacks", 0) or 0)
        turns = int(b.get("turns", 0) or 0)
        perm = bool(b.get("perm"))
        if stacks > 1:
            extra.append(f"x{stacks}")
        if not perm and turns > 0:
            extra.append(f"{turns}{tr('turn_suffix')}")
        items.append(name + (f" ({' '.join(extra)})" if extra else ""))
    return ", ".join(items)


def format_turn_order(turn_order: list[dict]) -> list[str]:
    if not turn_order:
        return [tr("queue_empty")]
    lines: list[str] = []
    for idx, t in enumerate(turn_order):
        name = t.get("name", "?")
        is_enemy = bool(t.get("is_enemy"))
        spot = t.get("spot", -1)
        is_cur = bool(t.get("is_current"))
        is_tgt = bool(t.get("is_target"))

        if is_enemy and spot >= 0:
            role = tr("role_enemy_slot", spot=spot)
        elif is_enemy:
            role = tr("role_enemy")
        else:
            role = tr("role_player")
        prefix = tr("prefix_now") if is_cur else f"    {idx + 1}.      "
        suffix = tr("picking_now") if is_tgt else ""
        lines.append(f"{prefix}{name} ({role}){suffix}")
    return lines


def render_request(req: dict, step: str, chosen_skill_idx: int | None, chosen_skill_name: str,
                   typed: str = "", status_msg: str = "") -> None:
    clear_screen()
    boss_tag = " [BOSS]" if req.get("is_boss") else ""
    spot = req.get("spot_index", -1)
    spot_tag = f" [{tr('slot_cap')} {spot}]" if spot is not None and spot >= 0 else ""
    pause_tag = tr("pause_hard") if req.get("paused", False) else tr("pause_live")
    hp = int(req.get("hp", 0) or 0)
    max_hp = int(req.get("max_hp", 0) or 0)
    hp_str = f"{format_num(hp)}/{format_num(max_hp)}" if max_hp else format_num(hp)

    print("=" * 72)
    print(f"  {pause_tag}  |  {tr('request')} #{req.get('request_id')}  |  {tr('turn')} #{req.get('turn_count', 0)}")
    print(f"  {tr('enemy')}: {req.get('enemy_name')}{spot_tag}{boss_tag}  |  HP: {hp_str}")

    heroes = req.get("heroes") or []
    if heroes:
        print("-" * 72)
        print(tr("party_title"))
        for h in heroes:
            if h.get("dead"):
                print(f"    [x] {h.get('name')} ({tr('slot_low')} {h.get('spot')}) — {tr('dead')}")
            else:
                hhp = f"{format_num(int(h.get('hp', 0) or 0))}/{format_num(int(h.get('max_hp', 0) or 0))}"
                bstr = format_buffs(h.get("buffs") or [])
                print(f"    [{h.get('index')}] {h.get('name')} ({tr('slot_low')} {h.get('spot')}) | "
                      f"HP {hhp} | {tr('shield')}: {h.get('shields', 0)} | AP: {h.get('ap', 0)}")
                print(f"        {tr('buffs')}: {bstr}")

    print("-" * 72)
    print(tr("order_title"))
    for line in format_turn_order(req.get("turn_order") or []):
        print(line)
    print("-" * 72)

    if step == "skill":
        for sk in req.get("skills", []):
            print(f"  [{sk['index']:2d}] {sk['name']}")
        print(tr("ai_option"))
        print("=" * 72)
        if status_msg:
            print(f"  {status_msg}")
        max_idx = len(req.get("skills", []))
        sys.stdout.write(tr("step1_prompt", max_idx=max_idx, typed=typed))
    else:
        print(tr("chosen_attack", idx=chosen_skill_idx, name=chosen_skill_name))
        print(tr("auto_target_opt"))
        print("=" * 72)
        if status_msg:
            print(f"  {status_msg}")
        max_h = len(heroes)
        sys.stdout.write(tr("step2_prompt", max_h=max_h, typed=typed))
    sys.stdout.flush()


def render_waiting(web_url: str, status_msg: str = "") -> None:
    clear_screen()
    print("=" * 72)
    print(tr("waiting_title"))
    print(tr("web_hint", url=web_url))
    print("=" * 72)
    if status_msg:
        print(f"\n  {status_msg}")
    sys.stdout.flush()


def format_answered_msg(msg: dict) -> str:
    if msg.get("enemy_name"):
        enemy = str(msg["enemy_name"])
        spot = msg.get("spot_index", -1)
        if spot is not None and int(spot) >= 0:
            enemy = f"{enemy} [{tr('slot_cap')} {spot}]"
    else:
        enemy = str(msg.get("enemy_label") or tr("enemy_fallback"))

    if msg.get("mode") == "auto":
        skill_name = tr("ai_random")
    else:
        skill_name = str(msg.get("name") or f"#{msg.get('choice_index', 0)}")

    if "target_spot" in msg:
        tspot = int(msg.get("target_spot", -1))
        if tspot < 0:
            tgt = tr("auto")
        else:
            tgt = str(msg.get("target_name") or f"{tr('slot_low')} {tspot}")
    else:
        raw_tgt = str(msg.get("target_label") or "")
        tgt = tr("auto") if raw_tgt in ("", "auto", "авто") else raw_tgt

    return tr("answered", enemy=enemy, name=skill_name, target=tgt)


def main() -> None:
    host = sys.argv[1] if len(sys.argv) > 1 else input(tr("host_prompt", default=DEFAULT_HOST)).strip() or DEFAULT_HOST
    port = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_PORT
    web_url = f"http://{host}:{HTTP_PORT}"

    print(tr("web_promo", url=web_url))
    open_web = input(tr("open_web_prompt")).strip().lower()
    if open_web in ("", "y", "yes", "д", "да"):
        try:
            webbrowser.open(web_url)
            print(tr("opened_web", url=web_url))
            keep = input(tr("keep_console_prompt")).strip().lower()
            if keep not in ("y", "yes", "д", "да"):
                return
        except Exception as exc:
            print(tr("open_web_fail", exc=exc))

    print(tr("connecting", host=host, port=port))
    sock = socket.create_connection((host, port), timeout=10)
    sock.settimeout(None)

    active_req: dict | None = None
    step = "skill"  # "skill" -> "target"
    chosen_skill_idx: int | None = None
    chosen_skill_mode = "pick"
    chosen_skill_name = ""
    last_status = tr("connected")
    dirty = True
    typed = ""
    state_lock = threading.Lock()
    stop_event = threading.Event()

    def send_choice(req: dict, idx: int, mode: str, target_spot: int) -> None:
        nonlocal active_req, step, chosen_skill_idx, chosen_skill_name, last_status, dirty, typed
        payload = {
            "type": "choice",
            "request_id": req["request_id"],
            "choice_index": idx,
            "mode": mode,
            "target_spot": target_spot,
        }
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        active_req = None
        step = "skill"
        chosen_skill_idx = None
        chosen_skill_name = ""
        typed = ""
        last_status = tr("sent")
        dirty = True

    def reader() -> None:
        nonlocal active_req, step, chosen_skill_idx, chosen_skill_name, last_status, dirty, typed
        buf = b""
        try:
            while not stop_event.is_set():
                chunk = sock.recv(4096)
                if not chunk:
                    with state_lock:
                        last_status = tr("server_closed")
                        dirty = True
                    stop_event.set()
                    return
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    try:
                        msg = json.loads(raw.decode("utf-8", errors="replace"))
                    except json.JSONDecodeError:
                        continue
                    mtype = msg.get("type")
                    if mtype == "request":
                        new_req = msg["data"]
                        with state_lock:
                            if not (active_req and active_req.get("request_id") == new_req.get("request_id")):
                                typed = ""
                                step = "skill"
                                chosen_skill_idx = None
                                chosen_skill_name = ""
                            active_req = new_req
                            dirty = True
                    elif mtype == "answered":
                        with state_lock:
                            last_status = format_answered_msg(msg)
                            if active_req and active_req.get("request_id") == msg.get("request_id"):
                                active_req = None
                                step = "skill"
                                typed = ""
                            dirty = True
        except OSError:
            stop_event.set()

    threading.Thread(target=reader, daemon=True).start()

    try:
        while not stop_event.is_set():
            with state_lock:
                if dirty:
                    dirty = False
                    if active_req is not None:
                        render_request(active_req, step, chosen_skill_idx, chosen_skill_name, typed=typed, status_msg=last_status)
                    else:
                        render_waiting(web_url, status_msg=last_status)

            if HAS_MSVCRT:
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("\x00", "\xe0"):
                        if msvcrt.kbhit():
                            msvcrt.getwch()
                        continue
                    if ch == "\x03":
                        raise KeyboardInterrupt
                    with state_lock:
                        req = active_req
                        if req is None:
                            continue
                        if ch in ("\r", "\n"):
                            raw = typed.strip().lower()
                            typed = ""
                            if step == "skill":
                                max_idx = len(req.get("skills", []))
                                if raw in ("r", "auto", "ai", "0"):
                                    chosen_skill_idx = 0
                                    chosen_skill_mode = "auto"
                                    chosen_skill_name = tr("ai_random")
                                    if req.get("heroes"):
                                        step = "target"
                                        last_status = ""
                                        dirty = True
                                    else:
                                        send_choice(req, 0, "auto", -1)
                                else:
                                    try:
                                        idx = int(raw)
                                    except ValueError:
                                        last_status = tr("err_num_or_r")
                                        dirty = True
                                        continue
                                    if 1 <= idx <= max_idx:
                                        chosen_skill_idx = idx
                                        chosen_skill_mode = "pick"
                                        chosen_skill_name = next((s["name"] for s in req["skills"] if s["index"] == idx), f"#{idx}")
                                        if req.get("heroes"):
                                            step = "target"
                                            last_status = ""
                                            dirty = True
                                        else:
                                            send_choice(req, idx, "pick", -1)
                                    else:
                                        last_status = tr("err_range", max_idx=max_idx)
                                        dirty = True
                            else:
                                # step == "target"
                                heroes = req.get("heroes") or []
                                if raw in ("", "0", "a", "auto"):
                                    send_choice(req, chosen_skill_idx or 0, chosen_skill_mode, -1)
                                else:
                                    try:
                                        hidx = int(raw)
                                    except ValueError:
                                        last_status = tr("err_hero_or_0")
                                        dirty = True
                                        continue
                                    target = next((h for h in heroes if h.get("index") == hidx), None)
                                    if not target:
                                        last_status = tr("err_hero_range", max_h=len(heroes))
                                        dirty = True
                                    elif target.get("dead"):
                                        last_status = tr("err_hero_dead", name=target.get("name"))
                                        dirty = True
                                    else:
                                        send_choice(req, chosen_skill_idx or 0, chosen_skill_mode, int(target["spot"]))
                        elif ch == "\b":
                            if typed:
                                typed = typed[:-1]
                                sys.stdout.write("\b \b")
                                sys.stdout.flush()
                        elif ch.isprintable():
                            typed += ch
                            sys.stdout.write(ch)
                            sys.stdout.flush()
                else:
                    time.sleep(0.04)
            else:
                time.sleep(0.1)
    except (KeyboardInterrupt, EOFError):
        print(f"\n{tr('exit')}")
    finally:
        stop_event.set()
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    main()
