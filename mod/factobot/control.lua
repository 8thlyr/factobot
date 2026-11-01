-- factobot game bridge.
--
-- The daemon calls `/factobot <method> <json params>` over RCON. Each call
-- prints exactly one JSON line: {"ok":true,"result":...} or
-- {"ok":false,"error":"..."}. Only RCON may call it; players get an error.

local methods = {}

function methods.status()
  return {
    tick = game.tick,
    tick_paused = game.tick_paused,
    speed = game.speed,
    game_version = script.active_mods["base"],
    mod_version = script.active_mods["factobot"],
    connected_players = #game.connected_players,
  }
end

local function reply(payload)
  rcon.print(helpers.table_to_json(payload))
end

commands.add_command("factobot", "factobot daemon interface (RCON only)", function(command)
  if command.player_index ~= nil then
    game.get_player(command.player_index).print("factobot: this command is for the daemon only")
    return
  end

  local name, raw_params = (command.parameter or ""):match("^(%S+)%s*(.*)$")
  local method = name and methods[name]
  if not method then
    reply({ ok = false, error = "unknown mod method: " .. tostring(name) })
    return
  end

  local params = nil
  if raw_params ~= "" and raw_params ~= "null" then
    params = helpers.json_to_table(raw_params)
    if params == nil then
      reply({ ok = false, error = "params are not valid JSON" })
      return
    end
  end

  local ok, result = pcall(method, params)
  if ok then
    reply({ ok = true, result = result })
  else
    reply({ ok = false, error = tostring(result) })
  end
end)
