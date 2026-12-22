-- LANBossfight33 v8 - UE4SS Lua Mod (Dummy-Trap Architecture)
-- Pauses RIGHT BEFORE EVERY SINGLE enemy attack — Turn 1, back-to-back enemies,
-- double-turn bosses, summoned minions, zero NextCharacterTurns guesswork!
--
-- How it works:
--   1. When enemies spawn (no pause!), pin all real UBP_RoutedEventInstance_C objects
--      in GameInstance.ReferencedObjects (100% GC-safe) and create one EMPTY dummy
--      UBP_RoutedEventInstance_C (0 listeners on OnExecuteSkill).
--   2. Point every entry in enemy.BP_EventRoutingSystemComponent_AISkills.SkillInstances
--      to the EMPTY dummy.
--   3. When ANY enemy takes its turn and AI calls ExecuteEventFromHandle:
--        - dummy:ExecuteSkill() fires -> NOTHING happens (no banner, no anim, no damage!)
--        - Our POST-hook fires for THIS EXACT enemy -> pauses game and sends its skill list!
--   4. When Player 2 picks skill #K (or 0/r for AI's rolled skill):
--        - Unpause game
--        - Update LastExecutedEventHandle & call chosen_inst:ExecuteSkill() directly!
--        - SkillInstances stays trapped on dummy for the enemy's next turn!
--   5. On battle_end / F9 / F10: restore all original SkillInstances & release GC pins.

local function resolve_mod_dir()
    local ok, info = pcall(function() return debug.getinfo(1, "S") end)
    if ok and info and info.source then
        local path = info.source:gsub("^@", "")
        path = path:gsub("/", "\\")
        local dir = path:match("^(.*)[\\/][^\\/]+[\\/][^\\/]+$")
        if dir and dir ~= "" then
            return dir .. "\\"
        end
    end
    return "ue4ss\\Mods\\LANBossfight33\\"
end

local MOD_DIR = resolve_mod_dir()
local IPC_DIR = MOD_DIR .. "ipc\\"
local REQUEST_PATH = IPC_DIR .. "request.json"
local RESPONSE_PATH = IPC_DIR .. "response.json"
local SCREEN_PATH = IPC_DIR .. "screen.jpg"
local LOG_PATH = IPC_DIR .. "debug.log"

local MOD_ENABLED = true
-- false = cinematic live standoff (camera orbits, characters idle/breathe, enemy waits for Player 2!)
-- true  = hard freeze via GameplayStatics:SetGamePaused (toggle anytime with F12)
local USE_HARD_PAUSE = false

-- Currently paused waiting for Player 2:
-- { id, enemy, comp, comp_addr, skills, info, ai_guid }
local ACTIVE_REQ = nil
local HANDLING_CHOICE = false
local CURRENT_REQUEST_ID = 0

-- Queued enemies that hit dummy while ANOTHER enemy was already paused waiting for Player 2 (rare safety)
local WAITING_QUEUE = {}

-- comp_addr -> { comp, enemy_name, spot, entries = { { index, name, guid, guid_str, orig_inst } }, dummy }
local TRAPPED_COMPS = {}

-- Addresses we pushed into GameInstance.ReferencedObjects
local PINNED_ADDRS = {}
local PINNED_GI = nil
local ORIGINAL_GI_REF_COUNT = nil
local GLOBAL_DUMMY_INSTANCE = nil

local CACHED_BM = nil
local HOOKED_PATHS = {}
local TURN_HANDLED = {}
local GAME_IS_PAUSED_BY_MOD = false
local LAST_BATTLE_ID = 0

local function detect_orphelin_pak()
    local p = MOD_DIR .. "..\\..\\..\\..\\..\\Content\\Paks\\~Mods\\~LANBossfight33_OrphelinFix_P.utoc"
    local f = io.open(p, "rb")
    if f then
        f:close()
        return true
    end
    return false
end

local ORPHELIN_FIX_ACTIVE = detect_orphelin_pak()

local function log(msg)
    local ok_t, ts = pcall(os.date, "[%H:%M:%S] ")
    if not ok_t or not ts then ts = "[??:??:??] " end
    local line = ts .. tostring(msg)
    print("[LANBossfight33] " .. line .. "\n")
    local f = io.open(LOG_PATH, "a")
    if f then
        f:write(line .. "\n")
        f:close()
    end
end

local function fstr_to_lua(fstr)
    if fstr == nil then return "" end
    local ok, s = pcall(function()
        if type(fstr) == "string" then return fstr end
        if fstr.ToString then return fstr:ToString() end
        return tostring(fstr)
    end)
    return ok and s or ""
end

local function fname_to_lua(fn)
    if fn == nil then return "" end
    local ok, s = pcall(function()
        if type(fn) == "string" then return fn end
        if fn.ToString then return fn:ToString() end
        return tostring(fn)
    end)
    return ok and s or ""
end

local function ftext_to_lua(ft)
    if ft == nil then return "" end
    local ok, s = pcall(function()
        if type(ft) == "string" then return ft end
        if ft.ToString then return ft:ToString() end
        return tostring(ft)
    end)
    return ok and s or ""
end

local function obj_addr(obj)
    if not obj then return 0 end
    local ok, a = pcall(function() return obj:GetAddress() end)
    return ok and a or 0
end

local function is_valid_uobj(obj)
    if obj == nil then return false end
    local ok, v = pcall(function() return obj:IsValid() end)
    return ok and v == true
end

local function json_escape(s)
    s = tostring(s or "")
    s = s:gsub("\\", "\\\\")
    s = s:gsub('"', '\\"')
    s = s:gsub("\r", "\\r")
    s = s:gsub("\n", "\\n")
    s = s:gsub("\t", "\\t")
    s = s:gsub("[%c]", function(c)
        return string.format("\\u%04x", string.byte(c))
    end)
    return s
end

local function write_file_atomic(path, content)
    local tmp = path .. ".tmp"
    local f = io.open(tmp, "wb")
    if not f then
        f = io.open(path, "wb")
        if not f then
            log("ERROR: cannot write " .. path)
            return false
        end
        f:write(content)
        f:close()
        return true
    end
    f:write(content)
    f:close()
    os.remove(path)
    if not os.rename(tmp, path) then
        local f2 = io.open(path, "wb")
        if f2 then
            f2:write(content)
            f2:close()
        end
        os.remove(tmp)
    end
    return true
end

local function read_file(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local data = f:read("*a")
    f:close()
    return data
end

local function delete_file(path)
    pcall(function() os.remove(path) end)
end

local function cleanup_ipc()
    delete_file(REQUEST_PATH)
    delete_file(RESPONSE_PATH)
    delete_file(SCREEN_PATH)
end

local function parse_response(raw)
    if not raw or raw == "" then return nil end
    local req_id = tonumber(raw:match('"request_id"%s*:%s*(%d+)'))
    local choice_idx = tonumber(raw:match('"choice_index"%s*:%s*(-?%d+)'))
    local mode = raw:match('"mode"%s*:%s*"([^"]+)"') or "pick"
    local target_spot = tonumber(raw:match('"target_spot"%s*:%s*(-?%d+)'))
    if target_spot == nil then target_spot = -1 end
    if not req_id then return nil end
    return { request_id = req_id, choice_index = choice_idx, mode = mode, target_spot = target_spot }
end

local function get_world_context()
    local pc = nil
    pcall(function()
        local UEHelpers = require("UEHelpers")
        pc = UEHelpers.GetPlayerController()
    end)
    if is_valid_uobj(pc) then return pc end
    local engine = nil
    pcall(function() engine = FindFirstOf("GameEngine") end)
    if is_valid_uobj(engine) then return engine end
    return nil
end

local function get_game_instance(bm)
    if is_valid_uobj(bm) then
        local gi = nil
        pcall(function() gi = bm.GameInstanceReference end)
        if is_valid_uobj(gi) then return gi end
    end
    local gi2 = nil
    pcall(function() gi2 = FindFirstOf("GameInstance") end)
    if is_valid_uobj(gi2) then return gi2 end
    return nil
end

local function pin_in_game_instance(gi, obj)
    if not is_valid_uobj(gi) or not is_valid_uobj(obj) then return false end
    local a = obj_addr(obj)
    if a == 0 or PINNED_ADDRS[a] then return PINNED_ADDRS[a] == true end

    local ok = false
    pcall(function()
        local arr = gi.ReferencedObjects
        if arr == nil then return end
        if ORIGINAL_GI_REF_COUNT == nil then
            ORIGINAL_GI_REF_COUNT = arr:GetArrayNum()
            PINNED_GI = gi
        end
        local before = arr:GetArrayNum()
        local tried = pcall(function() arr:Add(obj) end)
        if not tried or arr:GetArrayNum() == before then
            pcall(function() arr[before + 1] = obj end)
        end
        if arr:GetArrayNum() > before then
            PINNED_ADDRS[a] = true
            ok = true
        end
    end)
    return ok
end

local function release_gi_pins()
    if is_valid_uobj(PINNED_GI) and ORIGINAL_GI_REF_COUNT ~= nil then
        pcall(function()
            local arr = PINNED_GI.ReferencedObjects
            if arr == nil then return end
            local cur = arr:GetArrayNum()
            if cur > ORIGINAL_GI_REF_COUNT then
                local keep = {}
                for i = 1, ORIGINAL_GI_REF_COUNT do
                    local it = nil
                    pcall(function() it = arr[i] end)
                    if it then table.insert(keep, it) end
                end
                if pcall(function() arr:Empty() end) then
                    for _, it in ipairs(keep) do
                        local added = pcall(function() arr:Add(it) end)
                        if not added then
                            pcall(function() arr[arr:GetArrayNum() + 1] = it end)
                        end
                    end
                    log(string.format("Released GI GC pins (%d -> %d)", cur, arr:GetArrayNum()))
                end
            end
        end)
    end
    PINNED_ADDRS = {}
    PINNED_GI = nil
    ORIGINAL_GI_REF_COUNT = nil
    GLOBAL_DUMMY_INSTANCE = nil
end

local function set_game_paused(paused)
    if paused and GAME_IS_PAUSED_BY_MOD then return end
    local ok, err = pcall(function()
        local gs = StaticFindObject("/Script/Engine.Default__GameplayStatics")
        local ctx = get_world_context()
        if not is_valid_uobj(gs) or not is_valid_uobj(ctx) then
            log("WARN: set_game_paused missing gs/ctx")
            return
        end
        gs:SetGamePaused(ctx, paused)
        GAME_IS_PAUSED_BY_MOD = paused
        log("SetGamePaused(" .. tostring(paused) .. ") OK")
    end)
    if not ok then
        log("ERROR: set_game_paused failed: " .. tostring(err))
    end
end

local function read_guid_table(guid_struct)
    if not guid_struct then return nil end
    local ok, tbl = pcall(function()
        return { A = guid_struct.A, B = guid_struct.B, C = guid_struct.C, D = guid_struct.D }
    end)
    if ok and tbl and tbl.A ~= nil and tbl.B ~= nil and tbl.C ~= nil and tbl.D ~= nil then
        return tbl
    end
    return nil
end

local function guids_equal(g1, g2)
    return g1 and g2 and g1.A == g2.A and g1.B == g2.B and g1.C == g2.C and g1.D == g2.D
end

local function guid_to_str(g)
    if not g then return "00000000-00000000-00000000-00000000" end
    local function u32(x)
        if x < 0 then return x + 4294967296 end
        return x
    end
    return string.format("%08X-%08X-%08X-%08X", u32(g.A), u32(g.B), u32(g.C), u32(g.D))
end

local function is_zero_guid(g)
    return (not g) or (g.A == 0 and g.B == 0 and g.C == 0 and g.D == 0)
end

local function is_enemy_char(ch)
    if not is_valid_uobj(ch) then return false end
    local is_e = false
    pcall(function() is_e = ch["Enemy?"] == true end)
    return is_e
end

local function get_char_info(ch, bm)
    local info = {
        name = "Unknown",
        id = "",
        hp = 0,
        max_hp = 0,
        is_enemy = is_enemy_char(ch),
        is_boss = false,
        is_dead = false,
        is_stun = false,
        spot_index = -1,
        turn_count = 0,
        addr = obj_addr(ch),
    }
    pcall(function() info.is_dead = ch["Dead?"] == true end)
    pcall(function() info.spot_index = tonumber(ch.BattleSpotIndex) or -1 end)
    pcall(function()
        local b = bm or ch.BattleManagerReference
        if is_valid_uobj(b) then
            info.turn_count = tonumber(b.TurnCount) or 0
        end
    end)
    pcall(function()
        local stats = ch.AC_jRPG_CharacterStats
        if is_valid_uobj(stats) then
            local disp = ftext_to_lua(stats.CharacterDisplayName)
            local hid = fname_to_lua(stats.CharacterHardcodedName)
            if disp ~= "" then info.name = disp
            elseif hid ~= "" then info.name = hid end
            info.id = hid
            info.hp = tonumber(stats.CurrentHP) or 0
            info.is_boss = stats.IsBoss == true
            info.is_stun = stats.IsStun == true
            pcall(function()
                local out = { MaxHP = 0 }
                stats:GetMaxHP(out)
                local m = tonumber(out.MaxHP or out[1]) or 0
                if m > 0 then info.max_hp = m end
            end)
        end
    end)
    return info
end

local function get_active_battle_manager()
    if is_valid_uobj(CACHED_BM) then return CACHED_BM end
    CACHED_BM = nil
    pcall(function()
        local bm = FindFirstOf("AC_jRPG_BattleManager_C")
        if is_valid_uobj(bm) then CACHED_BM = bm end
    end)
    return CACHED_BM
end

local function is_battle_active(bm)
    if not is_valid_uobj(bm) then return false end
    local init = false
    local ending = false
    local has_enemies = false
    pcall(function() init = bm.IsBattleInitialized == true end)
    pcall(function() ending = bm.HasBattleStartedEndFlow == true end)
    pcall(function()
        if bm.Enemies and bm.Enemies:GetArrayNum() > 0 then has_enemies = true end
    end)
    return (init or has_enemies) and not ending
end

local function get_or_create_dummy(sample_inst, gi)
    if is_valid_uobj(GLOBAL_DUMMY_INSTANCE) then
        return GLOBAL_DUMMY_INSTANCE
    end
    local dummy = nil
    local ok, err = pcall(function()
        local cls = sample_inst:GetClass()
        dummy = StaticConstructObject(cls, gi)
    end)
    if not ok or not is_valid_uobj(dummy) then
        log("ERROR: StaticConstructObject for dummy failed: " .. tostring(err))
        return nil
    end
    pcall(function() dummy.DebugName = "__LANBOSS_DUMMY__" end)
    local pinned = pin_in_game_instance(gi, dummy)
    GLOBAL_DUMMY_INSTANCE = dummy
    log(string.format("DUMMY CREATED addr=%d pinned=%s", obj_addr(dummy), tostring(pinned)))
    return dummy
end

-- Trap an enemy's BP_EventRoutingSystemComponent_AISkills with our empty dummy (idempotent!)
local function trap_enemy(enemy, bm, reason)
    if not MOD_ENABLED then return false end
    if not is_valid_uobj(enemy) or not is_enemy_char(enemy) then return false end
    local comp = nil
    pcall(function() comp = enemy.BP_EventRoutingSystemComponent_AISkills end)
    if not is_valid_uobj(comp) then return false end
    local c_addr = obj_addr(comp)
    if c_addr == 0 or TRAPPED_COMPS[c_addr] ~= nil then return false end

    local gi = get_game_instance(bm)
    if not is_valid_uobj(gi) then return false end

    local info = get_char_info(enemy, bm)
    local entries = {}
    local sample_inst = nil
    local pinned_count = 0

    pcall(function()
        local smap = comp.SkillInstances
        if smap == nil then return end
        smap:ForEach(function(key_elem, val_elem)
            local key = key_elem:get()
            local val = nil
            pcall(function() val = val_elem:get() end)
            local g = nil
            local dname = ""
            pcall(function() g = read_guid_table(key.GUID_2_DFA374874639D7D56F0B8E8613D03461) end)
            pcall(function() dname = fstr_to_lua(key.DebugName_5_D63B100D4FC5622781141188F0888B8E) end)
            if is_valid_uobj(val) and dname == "" then
                pcall(function() dname = fstr_to_lua(val.DebugName) end)
            end
            if g and not is_zero_guid(g) and is_valid_uobj(val) then
                if not sample_inst then sample_inst = val end
                if pin_in_game_instance(gi, val) then
                    pinned_count = pinned_count + 1
                end
                table.insert(entries, {
                    index = #entries + 1,
                    name = (dname ~= "" and dname or ("Skill #" .. (#entries + 1))),
                    guid = g,
                    guid_str = guid_to_str(g),
                    orig_inst = val,
                })
            end
        end)
    end)

    if #entries == 0 or not is_valid_uobj(sample_inst) then
        return false
    end

    local dummy = get_or_create_dummy(sample_inst, gi)
    if not is_valid_uobj(dummy) then return false end

    local dummy_addr = obj_addr(dummy)
    local verified = 0
    local total = 0
    pcall(function()
        local smap = comp.SkillInstances
        if smap == nil then return end
        smap:ForEach(function(_, val_elem)
            total = total + 1
            if pcall(function() val_elem:set(dummy) end) then
                local check_a = 0
                pcall(function() check_a = obj_addr(val_elem:get()) end)
                if check_a == dummy_addr then verified = verified + 1 end
            end
        end)
    end)

    if verified == 0 then
        log("ERROR: trap_enemy verified=0 for " .. info.name)
        return false
    end

    TRAPPED_COMPS[c_addr] = {
        comp = comp,
        enemy = enemy,
        enemy_name = info.name,
        spot = info.spot_index,
        entries = entries,
        dummy = dummy,
    }
    local names_dbg = {}
    for _, e in ipairs(entries) do
        table.insert(names_dbg, tostring(e.name))
    end
    log(string.format("TRAPPED [%s] '%s' [spot=%d] skills=%d pinned=%d/%d dummy_set=%d/%d names=[%s]",
        reason, info.name, info.spot_index, #entries, pinned_count, #entries, verified, total,
        table.concat(names_dbg, ", ")))
    return true
end

local function trap_all_enemies(bm, reason)
    if not is_valid_uobj(bm) then return end
    pcall(function()
        local arr = bm.Enemies
        if arr then
            for i = 1, arr:GetArrayNum() do
                trap_enemy(arr[i], bm, reason)
            end
        end
    end)
    pcall(function()
        local arr = bm.NextCharacterTurns
        if arr then
            for i = 1, arr:GetArrayNum() do
                trap_enemy(arr[i], bm, reason)
            end
        end
    end)
end

local function restore_all_trapped(reason)
    for c_addr, rec in pairs(TRAPPED_COMPS) do
        local comp = rec.comp
        if is_valid_uobj(comp) then
            local restored = 0
            local total = #rec.entries
            pcall(function()
                local smap = comp.SkillInstances
                if smap == nil then return end
                smap:ForEach(function(key_elem, val_elem)
                    local key = key_elem:get()
                    local g = nil
                    pcall(function() g = read_guid_table(key.GUID_2_DFA374874639D7D56F0B8E8613D03461) end)
                    if not g then return end
                    for _, entry in ipairs(rec.entries) do
                        if guids_equal(g, entry.guid) then
                            if is_valid_uobj(entry.orig_inst) then
                                if pcall(function() val_elem:set(entry.orig_inst) end) then
                                    restored = restored + 1
                                end
                            end
                            break
                        end
                    end
                end)
            end)
            log(string.format("RESTORED '%s' [spot=%d] (%d/%d) reason=%s",
                tostring(rec.enemy_name), rec.spot or -1, restored, total, tostring(reason)))
        end
    end
    TRAPPED_COMPS = {}
    release_gi_pins()
end

local function build_turn_order(bm, target_enemy_addr)
    local list = {}
    if not is_valid_uobj(bm) then return list end

    local function push_stats_entry(stats, is_current)
        if not is_valid_uobj(stats) then return false end
        local name = "Unknown"
        local is_enemy = false
        local spot = -1
        pcall(function()
            local disp = ftext_to_lua(stats.CharacterDisplayName)
            local hid = fname_to_lua(stats.CharacterHardcodedName)
            if disp ~= "" then name = disp
            elseif hid ~= "" then name = hid end
        end)
        pcall(function()
            local ch = stats:GetOwner()
            if is_valid_uobj(ch) then
                is_enemy = is_enemy_char(ch)
                spot = tonumber(ch.BattleSpotIndex) or -1
            end
        end)
        if spot == -1 then
            pcall(function()
                if stats.IsBoss == true then is_enemy = true end
            end)
        end
        table.insert(list, {
            name = name,
            is_enemy = is_enemy,
            spot = spot,
            is_current = is_current,
            is_target = is_current,
            armed = "",
        })
        return true
    end

    -- Prefer the exact left-side HUD Turn Order widget (1:1 with what Player 1 sees!)
    local used_hud = false
    pcall(function()
        local widget = FindFirstOf("WBP_HUD_TurnOrder_C")
        if not is_valid_uobj(widget) then return end
        local plist = widget.Portraits_List
        local pmap = widget.PortraitsToCharacters
        if not plist or not pmap then return end
        local n = math.min(plist:GetArrayNum(), 8)
        if n <= 0 then return end

        -- Build pointer -> CharacterStats map
        local stats_by_portrait = {}
        pmap:ForEach(function(k_elem, v_elem)
            local kp = obj_addr(k_elem:get())
            local vp = v_elem:get()
            if kp ~= 0 and is_valid_uobj(vp) then
                stats_by_portrait[kp] = vp
            end
        end)

        for i = 1, n do
            local p = plist[i]
            local pa = obj_addr(p)
            local stats = stats_by_portrait[pa]
            if is_valid_uobj(stats) then
                if push_stats_entry(stats, i == 1) then
                    used_hud = true
                end
            end
        end
    end)

    if used_hud and #list > 0 then
        -- Ensure row 1 is marked current/target and matches the active enemy clearly
        return list
    end

    -- Fallback: CurrentCharacter + bm.NextCharacterTurns
    local function push_char_entry(ch, is_current)
        if not is_valid_uobj(ch) then return end
        local ci = get_char_info(ch, bm)
        table.insert(list, {
            name = ci.name,
            is_enemy = ci.is_enemy,
            spot = ci.spot_index,
            is_current = is_current,
            is_target = is_current,
            armed = "",
        })
    end

    pcall(function()
        local cur = bm.CurrentCharacter
        if is_valid_uobj(cur) then push_char_entry(cur, true) end
    end)
    pcall(function()
        local arr = bm.NextCharacterTurns
        if arr then
            for i = 1, math.min(arr:GetArrayNum(), 7) do
                push_char_entry(arr[i], false)
            end
        end
    end)
    return list
end

local function clean_buff_class_name(obj)
    local cn = ""
    pcall(function() cn = obj:GetClass():GetFName():ToString() end)
    cn = cn:gsub("^BP_BattleBuff_", "")
    cn = cn:gsub("^BP_BattleModifierBuff_", "")
    cn = cn:gsub("_C$", "")
    cn = cn:gsub("_", " ")
    return cn
end

local function collect_character_buffs(stats)
    local buffs = {}
    if not is_valid_uobj(stats) then return buffs end
    pcall(function()
        local bc = stats.BattleBuffComponent
        if not is_valid_uobj(bc) then return end
        local arr = bc.ActiveBattleBuffs
        if not arr then return end
        local n = arr:GetArrayNum()
        for i = 1, math.min(n, 40) do
            local wrapper = arr[i]
            if is_valid_uobj(wrapper) then
                local inst = nil
                pcall(function() inst = wrapper.BattleBuffInstance end)
                if is_valid_uobj(inst) then
                    local removed = false
                    pcall(function() removed = inst.IsMarkedForRemoval == true end)
                    if not removed then
                        local bname = ""
                        local is_perm = false
                        local stacks = 0
                        local turns = 0
                        local btype = 0
                        local has_widget = false
                        local has_icon = false
                        pcall(function() bname = ftext_to_lua(inst.Name) end)
                        pcall(function() is_perm = inst.IsPermanent == true end)
                        pcall(function() stacks = tonumber(inst.StackCount) or 0 end)
                        pcall(function() turns = tonumber(inst.TurnDuration) or 0 end)
                        pcall(function() btype = tonumber(inst.Type) or 0 end)
                        pcall(function()
                            if inst.BuffSlotWidgets and inst.BuffSlotWidgets:GetArrayNum() > 0 then
                                has_widget = true
                            end
                        end)
                        pcall(function()
                            if is_valid_uobj(inst.Icon) then
                                has_icon = true
                            end
                        end)

                        -- Show ONLY real visible combat buffs/debuffs (skip Pictos, Luminas, weapon passives!)
                        local is_real_status = has_widget or (has_icon and not is_perm and turns > 0)
                        if is_real_status then
                            if bname == "" then
                                bname = clean_buff_class_name(inst)
                            end
                            if bname ~= "" then
                                table.insert(buffs, {
                                    name = bname,
                                    stacks = stacks,
                                    turns = turns,
                                    perm = is_perm,
                                    type = btype,
                                })
                            end
                        end
                    end
                end
            end
        end
    end)
    return buffs
end

local function collect_heroes_state(bm)
    local heroes = {}
    if not is_valid_uobj(bm) then return heroes end
    local seen = {}

    local function push_hero(ch)
        if not is_valid_uobj(ch) or is_enemy_char(ch) then return end
        local a = obj_addr(ch)
        if a == 0 or seen[a] then return end
        seen[a] = true

        local ci = get_char_info(ch, bm)
        local shields = 0
        local ap = 0
        local buffs = {}
        pcall(function()
            local stats = ch.AC_jRPG_CharacterStats
            if is_valid_uobj(stats) then
                shields = tonumber(stats.CurrentShieldPoints) or 0
                ap = math.floor(tonumber(stats.CurrentAP) or 0)
                buffs = collect_character_buffs(stats)
            end
        end)
        table.insert(heroes, {
            index = #heroes + 1,
            obj = ch,
            name = ci.name,
            spot = ci.spot_index,
            hp = math.floor(ci.hp),
            max_hp = math.floor(ci.max_hp),
            shields = shields,
            ap = ap,
            dead = ci.is_dead,
            buffs = buffs,
        })
    end

    pcall(function()
        local arr = bm.PlayerCharacters
        if arr then
            for i = 1, arr:GetArrayNum() do push_hero(arr[i]) end
        end
    end)
    if #heroes == 0 then
        pcall(function()
            local arr = bm.AllPlayerCharactersBySpotIndex
            if arr then
                for i = 1, arr:GetArrayNum() do push_hero(arr[i]) end
            end
        end)
    end
    table.sort(heroes, function(a, b) return a.spot < b.spot end)
    for i, h in ipairs(heroes) do h.index = i end
    return heroes
end

local function clear_target_overrides(enemy, bm)
    if is_valid_uobj(enemy) then
        pcall(function()
            if enemy.TargetsAcquisitionOverride then
                enemy.TargetsAcquisitionOverride:Empty()
            end
        end)
        pcall(function() enemy.DEBUG_RandomHeroAcquireOverride = nil end)
    end
    if is_valid_uobj(bm) then
        pcall(function() bm.DEBUG_RandomHeroAcquireOverride = nil end)
    end
end

local function apply_target_override(enemy, bm, target_spot)
    clear_target_overrides(enemy, bm)
    if not target_spot or target_spot < 0 or not is_valid_uobj(bm) then
        return nil
    end
    local heroes = collect_heroes_state(bm)
    local target_hero = nil
    for _, h in ipairs(heroes) do
        if h.spot == target_spot and not h.dead and is_valid_uobj(h.obj) then
            target_hero = h
            break
        end
    end
    if not target_hero then
        log("WARN: target_spot=" .. tostring(target_spot) .. " not found/alive; using auto")
        return nil
    end
    local applied = false
    pcall(function()
        local arr = enemy.TargetsAcquisitionOverride
        if arr then
            arr:Empty()
            local ok_add = pcall(function() arr:Add(target_hero.obj) end)
            if not ok_add or arr:GetArrayNum() == 0 then
                pcall(function() arr[1] = target_hero.obj end)
            end
            if arr:GetArrayNum() > 0 then applied = true end
        end
    end)
    pcall(function() enemy.DEBUG_RandomHeroAcquireOverride = target_hero.obj end)
    pcall(function() bm.DEBUG_RandomHeroAcquireOverride = target_hero.obj end)
    log(string.format("TARGET OVERRIDE -> '%s' [spot=%d] (TargetsAcquisitionOverride=%s)",
        target_hero.name, target_hero.spot, tostring(applied)))
    return target_hero
end

local function build_request_json(req_id, info, skills, turn_order, heroes)
    local parts = {}
    table.insert(parts, "{")
    table.insert(parts, '"request_id":' .. tostring(req_id) .. ",")
    table.insert(parts, '"enemy_name":"' .. json_escape(info.name) .. '",')
    table.insert(parts, '"enemy_id":"' .. json_escape(info.id) .. '",')
    table.insert(parts, '"hp":' .. tostring(math.floor(info.hp)) .. ",")
    table.insert(parts, '"max_hp":' .. tostring(math.floor(info.max_hp)) .. ",")
    table.insert(parts, '"is_boss":' .. (info.is_boss and "true" or "false") .. ",")
    table.insert(parts, '"spot_index":' .. tostring(info.spot_index) .. ",")
    table.insert(parts, '"turn_count":' .. tostring(info.turn_count) .. ",")
    table.insert(parts, '"paused":' .. (USE_HARD_PAUSE and "true" or "false") .. ",")
    table.insert(parts, '"waiting":true,')
    table.insert(parts, '"heroes":[')
    for i, h in ipairs(heroes or {}) do
        if i > 1 then table.insert(parts, ",") end
        table.insert(parts, '{"index":' .. tostring(h.index) ..
            ',"name":"' .. json_escape(h.name) ..
            '","spot":' .. tostring(h.spot) ..
            ',"hp":' .. tostring(h.hp) ..
            ',"max_hp":' .. tostring(h.max_hp) ..
            ',"shields":' .. tostring(h.shields) ..
            ',"ap":' .. tostring(h.ap) ..
            ',"dead":' .. (h.dead and "true" or "false") ..
            ',"buffs":[')
        for j, b in ipairs(h.buffs or {}) do
            if j > 1 then table.insert(parts, ",") end
            table.insert(parts, '{"name":"' .. json_escape(b.name) ..
                '","stacks":' .. tostring(b.stacks) ..
                ',"turns":' .. tostring(b.turns) ..
                ',"perm":' .. (b.perm and "true" or "false") ..
                ',"type":' .. tostring(b.type) .. '}')
        end
        table.insert(parts, "]}")
    end
    table.insert(parts, '],"turn_order":[')
    for i, t in ipairs(turn_order or {}) do
        if i > 1 then table.insert(parts, ",") end
        table.insert(parts, '{"name":"' .. json_escape(t.name) ..
            '","is_enemy":' .. (t.is_enemy and "true" or "false") ..
            ',"spot":' .. tostring(t.spot) ..
            ',"is_current":' .. (t.is_current and "true" or "false") ..
            ',"is_target":' .. (t.is_target and "true" or "false") ..
            ',"armed":""}')
    end
    table.insert(parts, '],"skills":[')
    for i, sk in ipairs(skills) do
        if i > 1 then table.insert(parts, ",") end
        table.insert(parts, '{"index":' .. tostring(sk.index) ..
            ',"name":"' .. json_escape(sk.name) ..
            '","guid":"' .. json_escape(sk.guid_str) .. '"}')
    end
    table.insert(parts, "]}")
    return table.concat(parts)
end

local function find_entry_by_guid(entries, g)
    if not g then return nil end
    for _, entry in ipairs(entries) do
        if guids_equal(entry.guid, g) then return entry end
    end
    return nil
end

local function show_pause_request(rec, ai_guid, ai_name, bm)
    local info = get_char_info(rec.enemy, bm)
    local skills = {}
    for _, entry in ipairs(rec.entries) do
        table.insert(skills, {
            index = entry.index,
            name = entry.name,
            guid = entry.guid,
            guid_str = entry.guid_str,
            orig_inst = entry.orig_inst,
        })
    end

    CURRENT_REQUEST_ID = CURRENT_REQUEST_ID + 1
    ACTIVE_REQ = {
        id = CURRENT_REQUEST_ID,
        enemy = rec.enemy,
        comp = rec.comp,
        comp_addr = obj_addr(rec.comp),
        skills = skills,
        info = info,
        ai_guid = ai_guid,
        ai_name = ai_name,
    }

    -- Clear any previous turn's target override cleanly before collecting new state
    clear_target_overrides(rec.enemy, bm)

    local order = build_turn_order(bm, obj_addr(rec.enemy))
    local heroes = collect_heroes_state(bm)
    log(string.format("[WAIT] req=%d Enemy='%s' [spot=%d] turn=%d HP %.0f/%.0f heroes=%d hard_pause=%s (AI wanted '%s')",
        ACTIVE_REQ.id, info.name, info.spot_index, info.turn_count, info.hp, info.max_hp,
        #heroes, tostring(USE_HARD_PAUSE), tostring(ai_name)))

    delete_file(RESPONSE_PATH)
    write_file_atomic(REQUEST_PATH, build_request_json(ACTIVE_REQ.id, info, skills, order, heroes))
    if USE_HARD_PAUSE then
        set_game_paused(true)
    end
end

local function execute_chosen_skill(req, target_entry, target_spot, reason)
    local sk_to_run = target_entry
    if not sk_to_run then
        sk_to_run = find_entry_by_guid(req.skills, req.ai_guid)
    end
    if not sk_to_run and #req.skills > 0 then
        sk_to_run = req.skills[math.random(#req.skills)]
    end
    if not sk_to_run or not is_valid_uobj(sk_to_run.orig_inst) then
        log("ERROR: no valid skill instance to execute (" .. tostring(reason) .. ")")
        return
    end

    local bm = get_active_battle_manager()
    local chosen_hero = apply_target_override(req.enemy, bm, target_spot)
    local tgt_label = chosen_hero and (chosen_hero.name .. " [spot=" .. chosen_hero.spot .. "]") or "auto"

    -- Copy chosen skill's handle into comp.LastExecutedEventHandle for game logic that checks it
    pcall(function()
        if is_valid_uobj(req.comp) then
            local dst = req.comp.LastExecutedEventHandle
            dst.GUID_2_DFA374874639D7D56F0B8E8613D03461.A = sk_to_run.guid.A
            dst.GUID_2_DFA374874639D7D56F0B8E8613D03461.B = sk_to_run.guid.B
            dst.GUID_2_DFA374874639D7D56F0B8E8613D03461.C = sk_to_run.guid.C
            dst.GUID_2_DFA374874639D7D56F0B8E8613D03461.D = sk_to_run.guid.D
            pcall(function() dst.DebugName_5_D63B100D4FC5622781141188F0888B8E = sk_to_run.name end)
        end
    end)

    log(string.format("[FIRE] req=%d (%s) '%s' [spot=%d]: AI wanted '%s' -> EXECUTING '%s' target=%s",
        req.id, tostring(reason), req.info.name, req.info.spot_index,
        tostring(req.ai_name), tostring(sk_to_run.name), tgt_label))

    local ok, err = pcall(function()
        sk_to_run.orig_inst:ExecuteSkill()
    end)
    if not ok then
        log("ERROR executing orig_inst:ExecuteSkill(): " .. tostring(err))
    end
end

local function handle_choice(target_entry, target_spot, reason)
    if not ACTIVE_REQ or HANDLING_CHOICE then return end
    local req = ACTIVE_REQ
    HANDLING_CHOICE = true
    ACTIVE_REQ = nil
    delete_file(RESPONSE_PATH)

    ExecuteInGameThread(function()
        local ok_all, err_all = pcall(function()
            if GAME_IS_PAUSED_BY_MOD then
                set_game_paused(false)
            end
            execute_chosen_skill(req, target_entry, target_spot, reason)

            -- If another trapped enemy somehow queued while we were paused, handle it right away!
            if #WAITING_QUEUE > 0 then
                local nxt = table.remove(WAITING_QUEUE, 1)
                local bm = get_active_battle_manager()
                show_pause_request(nxt.rec, nxt.ai_guid, nxt.ai_name, bm)
            end
        end)
        HANDLING_CHOICE = false
        if not ok_all then
            log("ERROR in handle_choice: " .. tostring(err_all))
            set_game_paused(false)
        end
    end)
end

local function ensure_battle_tracked(bm, tag)
    local bm_addr = obj_addr(bm)
    if bm_addr ~= 0 and bm_addr ~= LAST_BATTLE_ID then
        LAST_BATTLE_ID = bm_addr
        ACTIVE_REQ = nil
        HANDLING_CHOICE = false
        WAITING_QUEUE = {}
        TRAPPED_COMPS = {}
        TURN_HANDLED = {}
        release_gi_pins()
        log("New battle tracked via " .. tag .. " (bm=" .. tostring(bm_addr) .. ")")
    end
end

local function is_orphelin_enemy(ch)
    if not is_valid_uobj(ch) then return false end
    local cls_name = ""
    pcall(function()
        local c = ch:GetClass()
        if is_valid_uobj(c) then cls_name = fstr_to_lua(c:GetFName()) end
    end)
    return cls_name:find("^BP_EnemyBattle_Orphelin") ~= nil
end

local HOOK_DEFS = {
    {
        path = "/Game/jRPGTemplate/Blueprints/Components/AC_jRPG_BattleManager.AC_jRPG_BattleManager_C:SpawnEnemies",
        cb = function(ctx)
            pcall(function()
                local bm = ctx:get()
                CACHED_BM = bm
                ensure_battle_tracked(bm, "SpawnEnemies")
                trap_all_enemies(bm, "SpawnEnemies")
            end)
        end,
    },
    {
        path = "/Game/jRPGTemplate/Blueprints/Components/AC_jRPG_BattleManager.AC_jRPG_BattleManager_C:OnAllBattleStartEventsTriggered",
        cb = function(ctx)
            pcall(function()
                local bm = ctx:get()
                CACHED_BM = bm
                ensure_battle_tracked(bm, "OnAllBattleStartEventsTriggered")
                trap_all_enemies(bm, "OnAllBattleStartEventsTriggered")
            end)
        end,
    },
    {
        path = "/Game/jRPGTemplate/Blueprints/Components/AC_jRPG_BattleManager.AC_jRPG_BattleManager_C:UpdateCharacterNextTurns",
        cb = function(ctx)
            pcall(function()
                local bm = ctx:get()
                CACHED_BM = bm
                if is_battle_active(bm) then
                    ensure_battle_tracked(bm, "UpdateCharacterNextTurns")
                    trap_all_enemies(bm, "UpdateCharacterNextTurns")
                end
            end)
        end,
    },
    {
        path = "/Game/jRPGTemplate/Blueprints/Basics/BP_jRPG_Enemy_Battle_Base.BP_jRPG_Enemy_Battle_Base_C:OnTurnStart",
        cb = function(ctx)
            pcall(function()
                local enemy = ctx:get()
                local bm = get_active_battle_manager()
                if is_valid_uobj(bm) then
                    ensure_battle_tracked(bm, "OnTurnStart")
                end
                trap_enemy(enemy, bm, "OnTurnStart")
                local info = get_char_info(enemy, bm)
                local comp = nil
                pcall(function() comp = enemy.BP_EventRoutingSystemComponent_AISkills end)
                local c_addr = obj_addr(comp)
                if c_addr ~= 0 then TURN_HANDLED[c_addr] = false end
                local trapped = (c_addr ~= 0 and TRAPPED_COMPS[c_addr] ~= nil)
                local cls_name = "?"
                pcall(function()
                    local c = enemy:GetClass()
                    if is_valid_uobj(c) then cls_name = fstr_to_lua(c:GetFName()) end
                end)
                log(string.format("[TURN] '%s' [spot=%d] turn=%d HP %.0f/%.0f dead=%s stun=%s trapped=%s class=%s",
                    info.name, info.spot_index, info.turn_count, info.hp, info.max_hp,
                    tostring(info.is_dead), tostring(info.is_stun), tostring(trapped), cls_name))
            end)
        end,
    },
    -- MAIN TRIGGER: fires immediately after dummy:ExecuteSkill() (0 side effects!)
    -- Pauses RIGHT NOW on THIS exact enemy's turn and asks Player 2 which attack to execute!
    {
        path = "/Game/Gameplay/Battle/EventRoutingSystem/BP_EventRoutingSystemComponent.BP_EventRoutingSystemComponent_C:ExecuteEventFromHandle",
        cb = function(ctx, handle_param)
            pcall(function()
                local comp = ctx:get()
                local comp_addr = obj_addr(comp)
                local ai_name = ""
                local ai_guid = nil
                pcall(function()
                    local h = handle_param:get()
                    ai_name = fstr_to_lua(h.DebugName_5_D63B100D4FC5622781141188F0888B8E)
                    ai_guid = read_guid_table(h.GUID_2_DFA374874639D7D56F0B8E8613D03461)
                end)

                local bm = get_active_battle_manager()
                if is_valid_uobj(bm) and is_battle_active(bm) then
                    ensure_battle_tracked(bm, "ExecuteEventFromHandle")
                end

                local rec = TRAPPED_COMPS[comp_addr]
                if not rec then
                    -- Enemy wasn't trapped yet (rare late spawn): trap it for all future turns!
                    local owner = nil
                    pcall(function() owner = comp:GetOwner() end)
                    log(string.format("[UNTRAPPED] comp=%d ran '%s' -> trapping for future turns", comp_addr, ai_name))
                    if is_valid_uobj(owner) then
                        trap_enemy(owner, bm, "late_trap")
                    end
                    return
                end

                TURN_HANDLED[comp_addr] = true

                if not MOD_ENABLED then
                    -- Mod toggled off: just run the AI's skill directly!
                    local orig = find_entry_by_guid(rec.entries, ai_guid)
                    if orig and is_valid_uobj(orig.orig_inst) then
                        pcall(function() orig.orig_inst:ExecuteSkill() end)
                    end
                    return
                end

                if ACTIVE_REQ ~= nil or HANDLING_CHOICE then
                    table.insert(WAITING_QUEUE, { rec = rec, ai_guid = ai_guid, ai_name = ai_name })
                    log(string.format("[QUEUED] '%s' [spot=%d] (waiting=%d)",
                        rec.enemy_name, rec.spot or -1, #WAITING_QUEUE))
                    return
                end

                show_pause_request(rec, ai_guid, ai_name, bm)
            end)
        end,
    },
    -- Companion hook for enemies whose PerformActionByAI was silenced by ~LANBossfight33_OrphelinFix_P
    -- (Orphelin calls Skill_Combo* directly instead of ExecuteEventFromHandle).
    {
        path = "/Game/jRPGTemplate/Blueprints/Basics/BP_jRPG_Character_Battle_Base.BP_jRPG_Character_Battle_Base_C:PerformActionByAI_Internal",
        cb = function(ctx)
            local ok_e, err_e = pcall(function()
                if not ORPHELIN_FIX_ACTIVE then return end
                local ch = ctx:get()
                if not is_enemy_char(ch) or not is_orphelin_enemy(ch) then return end
                local comp = nil
                pcall(function() comp = ch.BP_EventRoutingSystemComponent_AISkills end)
                local c_addr = obj_addr(comp)
                if c_addr == 0 or TURN_HANDLED[c_addr] == true then return end
                local rec = TRAPPED_COMPS[c_addr]
                if not rec or #rec.entries == 0 then return end
                TURN_HANDLED[c_addr] = true

                if not MOD_ENABLED then
                    local pick = rec.entries[math.random(#rec.entries)]
                    if pick and is_valid_uobj(pick.orig_inst) then
                        log(string.format("[ORPHELIN F10_OFF] '%s' -> executing '%s'", rec.enemy_name, pick.name))
                        pcall(function() pick.orig_inst:ExecuteSkill() end)
                    end
                    return
                end

                if ACTIVE_REQ ~= nil or HANDLING_CHOICE then
                    table.insert(WAITING_QUEUE, { rec = rec, ai_guid = nil, ai_name = "random" })
                    log(string.format("[QUEUED] '%s' [spot=%d] (Orphelin, waiting=%d)",
                        rec.enemy_name, rec.spot or -1, #WAITING_QUEUE))
                    return
                end

                local bm = get_active_battle_manager()
                show_pause_request(rec, nil, "random", bm)
            end)
            if not ok_e then
                log("ERROR in PerformActionByAI_Internal hook: " .. tostring(err_e))
            end
        end,
    },
}

local function register_missing_hooks()
    local missing = 0
    for _, def in ipairs(HOOK_DEFS) do
        if not HOOKED_PATHS[def.path] then
            local obj = StaticFindObject(def.path)
            if is_valid_uobj(obj) then
                local ok, err = pcall(function()
                    RegisterHook(def.path, def.cb)
                end)
                if ok then
                    HOOKED_PATHS[def.path] = true
                    log("Hooked ONCE: " .. def.path)
                else
                    log("Failed hook " .. def.path .. ": " .. tostring(err))
                    missing = missing + 1
                end
            else
                missing = missing + 1
            end
        end
    end
    return missing == 0
end

-- Failsafe: if paused, fire the AI's rolled skill and unpause cleanly!
RegisterKeyBind(Key.F9, function()
    log("F9 -> unpause & let AI execute its rolled attack")
    if ACTIVE_REQ ~= nil then
        handle_choice(nil, -1, "F9_AI_FALLBACK")
    else
        ExecuteInGameThread(function() set_game_paused(false) end)
    end
end)

-- Toggle mod ON/OFF (restores original SkillInstances when OFF!)
RegisterKeyBind(Key.F10, function()
    MOD_ENABLED = not MOD_ENABLED
    log("F10 -> MOD_ENABLED=" .. tostring(MOD_ENABLED))
    ExecuteInGameThread(function()
        if not MOD_ENABLED then
            if ACTIVE_REQ ~= nil then
                local req = ACTIVE_REQ
                ACTIVE_REQ = nil
                HANDLING_CHOICE = false
                cleanup_ipc()
                set_game_paused(false)
                execute_chosen_skill(req, nil, -1, "F10_OFF")
            end
            restore_all_trapped("F10_OFF")
        else
            local bm = get_active_battle_manager()
            if is_valid_uobj(bm) and is_battle_active(bm) then
                trap_all_enemies(bm, "F10_ON")
            end
        end
    end)
end)

-- Status dump
RegisterKeyBind(Key.F11, function()
    ExecuteInGameThread(function()
        local trapped_n = 0
        for _ in pairs(TRAPPED_COMPS) do trapped_n = trapped_n + 1 end
        local pin_n = 0
        for _ in pairs(PINNED_ADDRS) do pin_n = pin_n + 1 end
        log(string.format("[F11] enabled=%s trapped=%d pinned=%d waiting=%s queue=%d dummy=%d",
            tostring(MOD_ENABLED), trapped_n, pin_n, tostring(ACTIVE_REQ ~= nil),
            #WAITING_QUEUE, obj_addr(GLOBAL_DUMMY_INSTANCE)))
    end)
end)

-- Toggle hard freeze vs cinematic live wait (F12)
RegisterKeyBind(Key.F12, function()
    USE_HARD_PAUSE = not USE_HARD_PAUSE
    log("F12 -> USE_HARD_PAUSE=" .. tostring(USE_HARD_PAUSE))
    ExecuteInGameThread(function()
        if ACTIVE_REQ ~= nil then
            set_game_paused(USE_HARD_PAUSE)
        elseif not USE_HARD_PAUSE and GAME_IS_PAUSED_BY_MOD then
            set_game_paused(false)
        end
    end)
end)

pcall(function() math.randomseed(os.time()) end)
log("=== LANBossfight33 v9 initializing (Dummy-Trap cinematic standoff, F12=hard pause, orphelin_pak=" .. tostring(ORPHELIN_FIX_ACTIVE) .. ") ===")
cleanup_ipc()
if type(RegisterUnloadHook) == "function" then
    pcall(RegisterUnloadHook, cleanup_ipc)
end

local all_hooked = false
local hook_check_done_logged = false
local tick_count = 0

LoopAsync(100, function()
    tick_count = tick_count + 1
    if not all_hooked and (tick_count == 1 or tick_count % 15 == 0) then
        ExecuteInGameThread(function()
            if all_hooked then return end
            all_hooked = register_missing_hooks()
            if all_hooked and not hook_check_done_logged then
                hook_check_done_logged = true
                log("All " .. tostring(#HOOK_DEFS) .. " battle hooks active (0 duplicates).")
            end
        end)
    end

    if MOD_ENABLED and not HANDLING_CHOICE then
        ExecuteInGameThread(function()
            if HANDLING_CHOICE then return end
            local bm = get_active_battle_manager()
            if not is_valid_uobj(bm) then
                if next(TRAPPED_COMPS) ~= nil or ACTIVE_REQ ~= nil then
                    TRAPPED_COMPS = {}
                    ACTIVE_REQ = nil
                    WAITING_QUEUE = {}
                    release_gi_pins()
                    LAST_BATTLE_ID = 0
                    cleanup_ipc()
                    if GAME_IS_PAUSED_BY_MOD then set_game_paused(false) end
                end
                return
            end
            if is_battle_active(bm) then
                ensure_battle_tracked(bm, "poll_init")
                trap_all_enemies(bm, "poll")
            else
                if next(TRAPPED_COMPS) ~= nil or ACTIVE_REQ ~= nil then
                    log("Battle ended -> restoring SkillInstances & releasing GI GC pins")
                    restore_all_trapped("battle_end")
                    ACTIVE_REQ = nil
                    WAITING_QUEUE = {}
                    LAST_BATTLE_ID = 0
                    cleanup_ipc()
                    if GAME_IS_PAUSED_BY_MOD then set_game_paused(false) end
                end
            end
        end)
    end

    if ACTIVE_REQ ~= nil and not HANDLING_CHOICE then
        local raw = read_file(RESPONSE_PATH)
        if raw and raw ~= "" then
            local resp = parse_response(raw)
            if resp and resp.request_id == ACTIVE_REQ.id then
                if resp.mode == "auto" or resp.choice_index == 0 then
                    handle_choice(nil, resp.target_spot, "PLAYER2_AUTO")
                elseif resp.choice_index and resp.choice_index >= 1 and resp.choice_index <= #ACTIVE_REQ.skills then
                    handle_choice(ACTIVE_REQ.skills[resp.choice_index], resp.target_spot, "PLAYER2_PICK")
                else
                    log("WARN: invalid choice_index=" .. tostring(resp.choice_index))
                    delete_file(RESPONSE_PATH)
                end
            end
        end
    end
    return false
end)
