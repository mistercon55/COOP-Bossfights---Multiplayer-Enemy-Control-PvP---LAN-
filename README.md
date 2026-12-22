<p align="center">
  <img src="screenshots/00_header_1300x372.png" alt="COOP Bossfights — Multiplayer Enemy Control for Clair Obscur: Expedition 33" width="100%" />
</p>

<h1 align="center">COOP Bossfights — Multiplayer Enemy Control (PvP / LAN)</h1>

<p align="center">
  Turn <em>Clair Obscur: Expedition 33</em> into a real-time multiplayer PvP / Co-op bossfight.<br/>
  A second player controls <strong>every enemy &amp; boss attack and target</strong> in real time from any browser — <strong>no second copy of the game required!</strong>
</p>

<p align="center">
  <img alt="Game" src="https://img.shields.io/badge/Game-Expedition%2033%20(UE%205.4)-e6c07b?style=flat-square" />
  <img alt="Version" src="https://img.shields.io/badge/Release-v1.0.1-6ec1e4?style=flat-square" />
  <img alt="Languages" src="https://img.shields.io/badge/UI-Auto%20EN%20%2F%20RU-8cd9a0?style=flat-square" />
  <img alt="License" src="https://img.shields.io/badge/License-MIT-9aa3b2?style=flat-square" />
</p>

---

## Quick Setup Guide (For Complete Beginners)

> **Download ready-to-play archives from the [Releases](../../releases) page!**  
> The **Standalone** zip already bundles **RE-UE4SS v4.0.0** and **CPython 3.11** — you do **NOT** need to install Python or UE4SS manually.

### Player 1 (Host — owns the game)
1. Download **`LANBossfight33_v1.0.1_ALL-IN-ONE_Standalone.zip`** from **Releases**.
2. In Steam: right-click *Clair Obscur: Expedition 33* → **Manage** → **Browse local files** (folder containing `Expedition33_Steam.exe`).
3. Extract **ALL** contents of the zip directly into that folder (replace files if prompted).
   - *Already have your own RE-UE4SS installed?* Only copy `Start_Server.bat`, `Sandfall/Binaries/Win64/ue4ss/Mods/LANBossfight33/`, and `Sandfall/Content/Paks/~Mods/~LANBossfight33_OrphelinFix_P.*`.
4. Double-click **`Start_Server.bat`** and keep the window open. If Windows Firewall asks, allow access on **Private networks**.
5. **Playing over the Internet?** Install a free virtual LAN tool (**Radmin VPN**, **ZeroTier**, or **Hamachi**) on both PCs and join the same network.
6. Launch the game and enter any battle!

### Player 2 (Enemy Controller — NO game needed!)
1. Open the **`Browser UI`** link shown in your friend's `Start_Server.bat` window (e.g. `http://26.xxx.xxx.xxx:8033`) in **any web browser** on PC or phone.
2. On every enemy turn: click a **hero card** (or leave **Auto**) → click an **attack**!

---

## Быстрая установка для чайников (Русский)

> **Скачай готовые архивы на странице [Releases](../../releases)!**  
> В **Standalone**-архиве уже есть **RE-UE4SS v4.0.0** и **CPython 3.11** — Python и UE4SS ставить **НЕ нужно**.

1. **Игрок 1 (хост):**
   - Скачай **`LANBossfight33_v1.0.1_ALL-IN-ONE_Standalone.zip`**.
   - Steam → правый клик по игре → **Управление** → **Просмотреть локальные файлы**.
   - Распакуй **ВСЁ** из архива прямо в эту папку (рядом с `Expedition33_Steam.exe`).
   - *(Если уже стоит свой RE-UE4SS — скопируй `Start_Server.bat`, `Sandfall/Binaries/Win64/ue4ss/Mods/LANBossfight33/` и `Sandfall/Content/Paks/~Mods/~LANBossfight33_OrphelinFix_P.*`.)*
   - Запусти **`Start_Server.bat`** и разреши доступ в брандмауэре Windows для **частных сетей**.
   - Для игры через интернет оба подключитесь к одной сети в бесплатном **Radmin VPN** (IP обычно начинается на `26.`).
   - Запускай игру и начинай любой бой!
2. **Игрок 2 (игра не нужна!):**
   - Просто открой ссылку `http://<IP_ХОСТА>:8033` в любом браузере (на ПК или телефоне), выбери героя (или **Авто**) и атаку!

---

## Features
- **Every Enemy, Every Turn** — Regular enemies, bosses, multi-boss fights, back-to-back turns, double turns, and summoned minions.
- **Zero-Install Web UI (PC & Mobile)** — Clean dark interface with one-click target & attack selection (`http://<HOST_IP>:8033`).
- **Cinematic Live Standoff** — Camera keeps orbiting and characters idle/breathe instead of freezing the frame (toggle hard pause with `F12`).
- **Game-Window-Only Screenshot** — Uses Win32 `PrintWindow` (`PW_RENDERFULLCONTENT`) with a manual **Refresh frame** button (zero desktop/taskbar clutter in **Borderless Window** mode).
- **Party Status Cards** — Live HP/Max HP, Shields, AP, and active combat buffs/debuffs (passive Pictos/Luminas filtered out).
- **HUD-Synced Turn Order** — Mirrors the game's left-side `WBP_HUD_TurnOrder_C` bar 1:1.
- **Auto EN / RU Language Detection** — Defaults to English and auto-switches to Russian on Russian OS/browser locales (`EN / RU` toggle in browser, or `LANBOSSFIGHT_LANG=en|ru`).
- **Clean Launch & Safe Restore** — Standalone disables UE4SS debug console windows; original enemy skill delegates are pinned in `GameInstance.ReferencedObjects` during combat and restored cleanly on battle end / `F10`.
- **Zero `pip` Dependencies** — Pure Python 3.10+ standard library + built-in Win32 DLLs (`gdi32`, `gdiplus`, `user32`, `kernel32`).

## In-Game Hotkeys (Host)
| Key | Action |
|-----|--------|
| `F9` | Failsafe: let the AI execute its originally rolled attack for this turn |
| `F10` | Toggle mod **ON / OFF** (restores original enemy skills when OFF) |
| `F11` | Write current mod status to `ipc/debug.log` |
| `F12` | Toggle between **cinematic live standoff** (default) and **hard freeze** (`SetGamePaused`) |

## Release Packages
| File | Description |
|------|-------------|
| `LANBossfight33_v1.0.1_ALL-IN-ONE_Standalone.zip` | **Recommended** — Mod + Orphelin IoStore fix + Host server + **RE-UE4SS v4.0.0** + **CPython 3.11** (zero installs!) |
| `LANBossfight33_v1.0.1_Client.zip` | **Optional** — Standalone console client for Player 2 with bundled **CPython 3.11** (TCP `9033`) |
| `LANBossfight33_v1.0.1_Light.zip` | **Light** — Mod + Orphelin IoStore fix + Host server only (requires RE-UE4SS for UE 5.4 and Python 3.10+) |

## What's New in v1.0.1
- **Full `Orphelin` support (Chromatic / Hammer / Nail / Spoon / Big / RenoirDraft):** Orphelin calls `Skill_Combo*` directly from `PerformActionByAI` instead of going through `ExecuteEventFromHandle`. A tiny **82 KB** IoStore patch (`~LANBossfight33_OrphelinFix_P.*` in `Sandfall/Content/Paks/~Mods/`, zero `.dll`s) silences that bypass so all 6 skills + target selection now work seamlessly in the browser (and auto-picks a random skill when toggled OFF via `F10`).
- **Auto IPC cleanup:** `request.json`, `response.json`, and `screen.jpg` are cleared on mod start, battle end, map teardown, `F10_OFF`, and unload.
- **Stability & logging fixes:** Guarded `os.date` with `pcall` inside `log()`, fixed duplicate `"All N battle hooks active"` log line, and added concise `[TURN]` log lines with enemy class/state.

## How It Works (Dummy-Trap Architecture)
RE-UE4SS Blueprint function hooks (`RegisterHook("/Game/...", ...)`) run **POST** in UE 5.4, which is too late to cancel an already-started attack. Instead:
1. When enemies spawn, all real `UBP_RoutedEventInstance_C*` delegates in `BP_EventRoutingSystemComponent_AISkills.SkillInstances` are pinned inside `GameInstance.ReferencedObjects` (GC-safe) and replaced with one empty dummy instance.
2. When any enemy tries to act, `dummy:ExecuteSkill()` fires as a clean no-op (zero banner, zero animation, zero damage). Its POST-hook catches **that exact enemy**, writes `ipc/request.json`, and waits for Player 2.
3. On Player 2's choice, the mod applies optional target overrides (`TargetsAcquisitionOverride` / `DEBUG_RandomHeroAcquireOverride`) and invokes `orig_inst:ExecuteSkill()` directly.
4. On battle end / `F10`, all original `SkillInstances` are restored and GC pins are released.

## Screenshots
| Main UI (Buffs & 8-Slot Turn Order) | Multi-Enemy Turn Order |
|---|---|
| ![Main UI](screenshots/01_main_ui_buffs_turn_order.png) | ![Multi Enemy](screenshots/02_multi_enemy_turn_order.png) |

| Target Selection (Lampmaster) | Gargant Boss |
|---|---|
| ![Target Selection](screenshots/03_target_selection_lampmaster.png) | ![Gargant](screenshots/04_boss_gargant.png) |

> **Spoiler note:** `screenshots/05_boss_painted_love_SPOILER.png` contains a late-game boss.

## Repository Structure
```text
mod/LANBossfight33/
  enabled.txt
  Scripts/main.lua          # Portable UE4SS Lua mod (auto-detects MOD_DIR/ipc & Orphelin pak)
  ipc/.gitkeep
paks/~Mods/
  ~LANBossfight33_OrphelinFix_P.{pak,ucas,utoc}  # 82 KB IoStore fix for Orphelin PerformActionByAI bypass
server/
  host_server.py            # TCP 9033 + HTTP 8033 Web UI + PrintWindow capture (EN/RU)
  client.py                 # Optional console client (non-blocking msvcrt input, EN/RU)
  start_server.bat
  start_client.bat
screenshots/                # Clean showcase & Nexus header/thumbnail assets
```

## Compatibility & Known Notes
- Compatible with **ReShade** (`dxgi.dll`) and **ClairObscurFix** (`dsound.dll`) — UE4SS uses `dwmapi.dll`.
- Use **Borderless Window** mode for the cleanest game-window-only screenshot capture.
- On **Turn 1**, Turn Order occasionally lists only the active enemy before populating fully on subsequent turns.
- If combining UE4SS + ReShade triggers a rare `gameoverlayrenderer64.dll` stack overflow at launch, disable the Steam Overlay for *Expedition 33*.

## Credits & Licenses
- **Mod & Server:** [MIT License](LICENSE)
- **RE-UE4SS v4.0.0** (bundled in Standalone Release archive) — MIT License — https://github.com/UE4SS-RE/RE-UE4SS
- **CPython 3.11** (bundled in Standalone & Client Release archives) — PSF License — https://www.python.org/
- *Clair Obscur: Expedition 33* belongs to **Sandfall Interactive**.
