-- The agent's body and its actions (decisions 30 to 34).
--
-- The agent is a `character` entity with no player attached. Its actions run
-- as jobs in game time: `walk` and `mine` use the body, so a new one cancels
-- the running one, and `craft` goes into the character's own hand-craft
-- queue. The engine enforces walking speed, reach, mining speed and craft
-- times; this file only starts actions, steers along paths and keeps score.

local M = {}

local CHUNK = 32
local CHART_CHUNK_RADIUS = 2 -- a player's character reveals 5x5 chunks
local WAYPOINT_REACHED = 0.3
local ARRIVED = 0.25 -- steps are 0.15 tiles, so steering always closes to this
local STUCK_TICKS = 120
local PATH_TIMEOUT_TICKS = 600 -- the pathfinder answers well within this for allowed walks
local WALK_MAX_DISTANCE = 500
local MAX_KEPT_JOBS = 100
local OBSERVE_RADIUS = 10
local OBSERVE_MAX_RADIUS = 32
local OBSERVE_MAX_ENTITIES = 50
local MINE_MAX_COUNT = 1000
local CRAFT_MAX_COUNT = 1000
local WALK_MAX_WITHIN = 10
-- A target point this much beyond mining reach can't be in reach whatever is
-- there: the largest hand-minable box (huge rock) is under 2 tiles from centre.
local MINE_SELECT_MARGIN = 2
local HAND_MINABLE = { resource = true, tree = true, ["simple-entity"] = true }

-- Errors the agent caused carry a code the daemon passes on.
local function fail(code, message)
  error({ code = code, message = message }, 0)
end

local function reject(message)
  fail("rejected", message)
end

local function bad_params(message)
  fail("bad_request", message)
end

local function round(value)
  return math.floor(value * 100 + 0.5) / 100
end

local function point(position)
  return { x = round(position.x), y = round(position.y) }
end

local function distance(a, b)
  local dx, dy = a.x - b.x, a.y - b.y
  return math.sqrt(dx * dx + dy * dy)
end

local function number_param(params, key, default, min, max)
  local value = params[key]
  if value == nil then
    if default == nil then
      bad_params(key .. " is required")
    end
    return default
  end
  if type(value) ~= "number" or value ~= value or value < min or value > max then
    bad_params(string.format("%s must be a number from %s to %s", key, min, max))
  end
  return value
end

local function position_param(params)
  local x = number_param(params, "x", nil, -1e6, 1e6)
  local y = number_param(params, "y", nil, -1e6, 1e6)
  return { x = x, y = y }
end

-- Body -----------------------------------------------------------------------

local function state()
  storage.agent = storage.agent
    or {
      jobs = {},
      next_job = 1,
      oldest_job = 1,
      craft_jobs = {}, -- running craft job ids, in queue order
      crafts = { queued = 0, completed = 0 },
      explored = {},
    }
  return storage.agent
end

---@return LuaEntity
local function body()
  local character = state().character
  if not (character and character.valid) then
    fail("unavailable", "the agent has no body")
  end
  ---@cast character LuaEntity
  return character
end

-- Mark chunks between two chunk positions as explored: the agent's map
-- queries see them. The headless server builds no chart of its own when no
-- client is connected (probed: `force.chart` leaves `is_chunk_charted`
-- false), so the mod keeps the explored set. It still charts the area for
-- any viewer that is watching.
local function reveal(surface, force, left, top, right, bottom)
  local explored = state().explored
  for cx = left, right do
    for cy = top, bottom do
      explored[cx .. "," .. cy] = { x = cx, y = cy }
    end
  end
  force.chart(
    surface,
    { { left * CHUNK, top * CHUNK }, { (right + 1) * CHUNK - 1, (bottom + 1) * CHUNK - 1 } }
  )
end

-- Reveal the area a freeplay player starts with (tiles around a point).
function M.reveal_start(surface, force, origin, radius)
  reveal(
    surface,
    force,
    math.floor((origin.x - radius) / CHUNK),
    math.floor((origin.y - radius) / CHUNK),
    math.floor((origin.x + radius) / CHUNK),
    math.floor((origin.y + radius) / CHUNK)
  )
end

-- A player's character reveals the 5x5 chunks around it, and the game
-- generates the terrain there.
local function chart_around(character)
  local cx = math.floor(character.position.x / CHUNK)
  local cy = math.floor(character.position.y / CHUNK)
  local s = state()
  if s.chunk and s.chunk.x == cx and s.chunk.y == cy then
    return
  end
  s.chunk = { x = cx, y = cy }
  local surface = character.surface
  surface.request_to_generate_chunks(character.position, CHART_CHUNK_RADIUS)
  surface.force_generate_chunk_requests()
  reveal(
    surface,
    character.force,
    cx - CHART_CHUNK_RADIUS,
    cy - CHART_CHUNK_RADIUS,
    cx + CHART_CHUNK_RADIUS,
    cy + CHART_CHUNK_RADIUS
  )
end

-- Create the body at the spawn point with freeplay's starting items, once.
function M.ensure_body()
  local s = state()
  if s.character and s.character.valid then
    return
  end
  local surface = game.surfaces[1]
  local force = game.forces["player"]
  local spawn = force.get_spawn_position(surface)
  local position = surface.find_non_colliding_position("character", spawn, 10, 0.5) or spawn
  local character =
    surface.create_entity({ name = "character", position = position, force = force })
  if not character then
    error("could not create the agent's character")
  end
  local items = remote.interfaces["freeplay"] and remote.call("freeplay", "get_created_items") or {}
  for name, count in pairs(items) do
    character.insert({ name = name, count = count })
  end
  s.character = character
  s.chunk = nil
  chart_around(character)
end

-- Jobs -----------------------------------------------------------------------

local function new_job(kind, fields)
  local s = state()
  local job = fields
  job.id = s.next_job
  job.kind = kind
  job.state = "running"
  job.started_tick = game.tick
  s.next_job = s.next_job + 1
  s.jobs[job.id] = job
  -- Keep the latest jobs only; a job still running stays until it ends.
  while s.next_job - s.oldest_job > MAX_KEPT_JOBS do
    local old = s.jobs[s.oldest_job]
    if old and old.state == "running" then
      break
    end
    s.jobs[s.oldest_job] = nil
    s.oldest_job = s.oldest_job + 1
  end
  return job
end

local function finish(job, final_state, fields)
  job.state = final_state
  job.ended_tick = game.tick
  for key, value in pairs(fields or {}) do
    job[key] = value
  end
  local s = state()
  if s.body_job == job.id then
    s.body_job = nil
  end
end

local function stop_body(character)
  character.walking_state = { walking = false, direction = defines.direction.north }
  character.mining_state = { mining = false }
end

-- Cancel the walk or mine job using the body, if any.
local function release_body(character, reason)
  local s = state()
  local job = s.body_job and s.jobs[s.body_job]
  if job and job.state == "running" then
    if job.kind == "mine" then
      job.mined = M.mined_so_far(character, job)
      job.entity = nil
    end
    finish(job, "cancelled", { error = reason })
  end
  s.body_job = nil
  stop_body(character)
end

-- What a job looks like to the agent.
local function describe(job)
  local view = {
    id = job.id,
    kind = job.kind,
    state = job.state,
    started_tick = job.started_tick,
    ended_tick = job.ended_tick,
    error = job.error,
  }
  if job.kind == "walk" then
    view.target = job.target
    view.position = job.position
    view.distance_walked = job.walked and round(job.walked)
  elseif job.kind == "mine" then
    view.target = { name = job.target_name, position = job.target_position }
    view.count = job.count
    view.mined = job.mined
  elseif job.kind == "craft" then
    view.recipe = job.recipe
    view.count = job.count
    local remaining = job.done_at - state().crafts.completed
    view.crafts_ahead = job.state == "running" and math.max(remaining, 0) or 0
  end
  return view
end

-- Walking --------------------------------------------------------------------

-- The eight directions a player can walk, by sector of the angle from east,
-- clockwise (the map's y axis points south).
local SECTORS = {
  defines.direction.east,
  defines.direction.southeast,
  defines.direction.south,
  defines.direction.southwest,
  defines.direction.west,
  defines.direction.northwest,
  defines.direction.north,
  defines.direction.northeast,
}

local function direction_towards(from, to)
  local angle = math.atan2(to.y - from.y, to.x - from.x)
  local sector = math.floor(angle / (math.pi / 4) + 0.5) % 8
  return SECTORS[sector + 1]
end

local function generate_route_chunks(surface, from, to)
  local steps = math.max(1, math.ceil(distance(from, to) / CHUNK))
  for i = 0, steps do
    local t = i / steps
    surface.request_to_generate_chunks(
      { from.x + (to.x - from.x) * t, from.y + (to.y - from.y) * t },
      1
    )
  end
  surface.force_generate_chunk_requests()
end

local function request_route(character, job)
  local surface = character.surface
  generate_route_chunks(surface, character.position, job.target)
  local prototype = character.prototype
  job.path_request = surface.request_path({
    bounding_box = prototype.collision_box,
    collision_mask = prototype.collision_mask,
    start = character.position,
    goal = job.target,
    force = character.force,
    radius = job.within,
    entity_to_ignore = character,
    can_open_gates = true,
    -- Not prefer_straight_paths: on open ground it gave a 75-tile route
    -- for a 38-tile walk (diagonal first, then straight back).
    pathfind_flags = { cache = false, no_break = true },
  })
end

local function walk(params)
  local character = body()
  local target = position_param(params)
  local within = number_param(params, "within", 1, 0, WALK_MAX_WITHIN)
  local away = distance(character.position, target)
  if away > WALK_MAX_DISTANCE then
    reject(
      string.format(
        "that is %.0f tiles away; one walk goes at most %d tiles",
        away,
        WALK_MAX_DISTANCE
      )
    )
  end
  release_body(character, "replaced by a new walk")
  local job = new_job("walk", { target = target, within = within, walked = 0 })
  state().body_job = job.id
  request_route(character, job)
  return describe(job)
end

local function step_walk(character, job)
  local path = job.path
  if not path then
    if game.tick - job.started_tick > PATH_TIMEOUT_TICKS then
      finish(job, "failed", { error = "no path: the pathfinder gave no route in 10 seconds" })
    end
    return -- waiting for the pathfinder
  end
  local position = character.position
  if job.last_position then
    job.walked = job.walked + distance(position, job.last_position)
  end
  job.last_position = { x = position.x, y = position.y }
  job.position = point(position)

  if distance(position, job.progress_position) > 0.05 then
    job.progress_position = { x = position.x, y = position.y }
    job.progress_tick = game.tick
  elseif game.tick - job.progress_tick > STUCK_TICKS then
    stop_body(character)
    finish(job, "failed", { error = "stuck: no progress for 2 seconds" })
    return
  end

  local waypoint = path[job.waypoint]
  local last = job.waypoint == #path
  while not last and distance(position, waypoint) < WAYPOINT_REACHED do
    job.waypoint = job.waypoint + 1
    waypoint = path[job.waypoint]
    last = job.waypoint == #path
  end
  if last and distance(position, waypoint) < ARRIVED then
    stop_body(character)
    finish(job, "done")
    return
  end
  local direction = direction_towards(position, waypoint)
  if direction ~= job.direction then
    job.direction = direction
    character.walking_state = { walking = true, direction = direction }
  end
end

function M.on_path(event)
  local s = state()
  local job
  for _, candidate in pairs(s.jobs) do
    if candidate.path_request == event.id then
      job = candidate
      break
    end
  end
  if not (job and job.state == "running") then
    return
  end
  job.path_request = nil
  local character = s.character
  if not (character and character.valid) then
    return
  end
  if event.try_again_later then
    request_route(character, job)
    return
  end
  if not event.path then
    finish(job, "failed", { error = "no path: nothing walkable reaches that point" })
    return
  end
  local path = {}
  for i, waypoint in ipairs(event.path) do
    path[i] = { x = waypoint.position.x, y = waypoint.position.y }
  end
  job.path = path
  job.waypoint = 1
  job.progress_position = { x = character.position.x, y = character.position.y }
  job.progress_tick = game.tick
end

-- Mining ---------------------------------------------------------------------

local function products_of(entity)
  local names = {}
  for _, product in pairs(entity.prototype.mineable_properties.products or {}) do
    if product.type == "item" then
      names[#names + 1] = product.name
    end
  end
  return names
end

local function item_counts(character, names)
  local counts = {}
  for _, name in ipairs(names) do
    counts[name] = character.get_item_count(name)
  end
  return counts
end

-- Items gained from a mine job so far, as a list of {name, count}.
function M.mined_so_far(character, job)
  local mined = {}
  for name, before in pairs(job.items_before) do
    local gained = character.get_item_count(name) - before
    if gained > 0 then
      mined[#mined + 1] = { name = name, count = gained }
    end
  end
  table.sort(mined, function(a, b)
    return a.name < b.name
  end)
  return mined
end

-- Distance from a point to the nearest point of an entity's bounding box.
local function distance_to_box(position, entity)
  local box = entity.bounding_box
  local dx = math.max(box.left_top.x - position.x, 0, position.x - box.right_bottom.x)
  local dy = math.max(box.left_top.y - position.y, 0, position.y - box.right_bottom.y)
  return math.sqrt(dx * dx + dy * dy)
end

local function mine(params)
  local character = body()
  local target = position_param(params)
  local count = math.floor(number_param(params, "count", 1, 1, MINE_MAX_COUNT))
  -- The engine measures mining reach from the character to the target's
  -- collision box, with the same distance for ore, trees and rocks (probed).
  local reach = character.resource_reach_distance
  -- Check the point first, so a far-off target reveals nothing about what is there.
  local point_away = distance(character.position, target)
  if point_away > reach + MINE_SELECT_MARGIN then
    reject(
      string.format("that point is %.2f tiles away; mining reaches %.1f tiles", point_away, reach)
    )
  end
  character.update_selected_entity(target)
  local entity = character.selected
  if not entity then
    reject(string.format("nothing to mine at %.2f, %.2f", target.x, target.y))
  end
  ---@cast entity LuaEntity
  if not HAND_MINABLE[entity.type] then
    reject(entity.name .. " is not a resource, tree or rock; only those can be mined by hand")
  end
  local mineable = entity.prototype.mineable_properties
  local category = entity.type == "resource" and entity.prototype.resource_category
  local hand_categories = character.prototype.resource_categories or {}
  if
    not mineable.minable
    or mineable.required_fluid
    or (category and not hand_categories[category])
  then
    reject(entity.name .. " can't be mined by hand")
  end
  local away = distance_to_box(character.position, entity)
  if away > reach then
    reject(
      string.format("%s is %.2f tiles away; mining reaches %.1f tiles", entity.name, away, reach)
    )
  end

  release_body(character, "replaced by mining")
  local job = new_job("mine", {
    target_name = entity.name,
    target_position = point(entity.position),
    count = entity.type == "resource" and count or nil,
    entity = entity,
    start_amount = entity.type == "resource" and entity.amount or nil,
    items_before = item_counts(character, products_of(entity)),
    product = products_of(entity)[1],
  })
  state().body_job = job.id
  character.mining_state = { mining = true, position = entity.position }
  return describe(job)
end

local function end_mine(character, job, final_state, err)
  stop_body(character)
  job.entity = nil
  finish(job, final_state, { mined = M.mined_so_far(character, job), error = err })
end

local function step_mine(character, job)
  local entity = job.entity
  if not entity.valid then
    end_mine(character, job, "done")
  elseif job.start_amount and job.start_amount - entity.amount >= job.count then
    end_mine(character, job, "done")
  elseif job.product and not character.can_insert({ name = job.product, count = 1 }) then
    end_mine(character, job, "failed", "inventory full")
  else
    job.mined = M.mined_so_far(character, job)
  end
end

-- Crafting -------------------------------------------------------------------

local function queued_crafts(character)
  local total = 0
  for _, entry in pairs(character.crafting_queue or {}) do
    total = total + entry.count
  end
  return total
end

-- The hand-craft queue is first in first out, so a craft job is done once
-- every craft queued up to and including its own has completed.
local function count_completed_crafts(character)
  local crafts = state().crafts
  local queued = queued_crafts(character)
  if queued < crafts.queued then
    crafts.completed = crafts.completed + (crafts.queued - queued)
  end
  crafts.queued = queued
end

local function missing_ingredients(character, recipe)
  local parts = {}
  for _, ingredient in pairs(recipe.ingredients) do
    parts[#parts + 1] = string.format(
      "%s %d (have %d)",
      ingredient.name,
      ingredient.amount,
      character.get_item_count(ingredient.name)
    )
  end
  return table.concat(parts, ", ")
end

local function craft(params)
  local character = body()
  if type(params.recipe) ~= "string" then
    bad_params("recipe is required")
  end
  local count = math.floor(number_param(params, "count", 1, 1, CRAFT_MAX_COUNT))
  local prototype = prototypes.recipe[params.recipe]
  if not prototype then
    reject("no recipe called " .. params.recipe)
  end
  ---@cast prototype LuaRecipePrototype
  local recipe = character.force.recipes[params.recipe]
  if not recipe.enabled then
    reject(params.recipe .. " is not unlocked yet")
  end
  local by_hand = false
  for _, category in pairs(prototype.categories) do
    by_hand = by_hand or character.prototype.crafting_categories[category] ~= nil
  end
  if not by_hand or prototype.hidden_from_player_crafting then
    reject(
      params.recipe
        .. " can't be crafted by hand; it needs a machine ("
        .. table.concat(prototype.categories, ", ")
        .. ")"
    )
  end
  local craftable = character.get_craftable_count(params.recipe)
  if craftable < count then
    reject(
      string.format(
        "can hand-craft %d %s right now, not %d; one craft needs %s",
        craftable,
        params.recipe,
        count,
        missing_ingredients(character, prototype)
      )
    )
  end

  count_completed_crafts(character)
  local started = character.begin_crafting({ recipe = params.recipe, count = count })
  if started == 0 then
    reject(string.format("the game would not start crafting %s", params.recipe))
  end
  local s = state()
  s.crafts.queued = queued_crafts(character)
  local job = new_job("craft", {
    recipe = params.recipe,
    count = started,
    done_at = s.crafts.completed + s.crafts.queued,
  })
  s.craft_jobs[#s.craft_jobs + 1] = job.id
  return describe(job)
end

-- Craft jobs finish in the order they were queued.
local function step_crafts()
  local s = state()
  local pending = s.craft_jobs
  while pending[1] do
    local job = s.jobs[pending[1]]
    if job and job.state == "running" then
      if s.crafts.completed < job.done_at then
        return
      end
      finish(job, "done")
    end
    table.remove(pending, 1)
  end
end

-- Observation ----------------------------------------------------------------

local function inventory_list(character)
  local items = {}
  for _, stack in pairs(character.get_main_inventory().get_contents()) do
    items[#items + 1] = { name = stack.name, count = stack.count }
  end
  table.sort(items, function(a, b)
    return a.name < b.name
  end)
  return items
end

local function running_jobs()
  local list = {}
  for _, job in pairs(state().jobs) do
    if job.state == "running" then
      list[#list + 1] = describe(job)
    end
  end
  table.sort(list, function(a, b)
    return a.id < b.id
  end)
  return list
end

local function observe(params)
  local character = body()
  local radius = number_param(params, "radius", OBSERVE_RADIUS, 1, OBSERVE_MAX_RADIUS)
  local here = character.position
  local surface = character.surface

  local entities = {}
  local found = surface.find_entities_filtered({ position = here, radius = radius })
  local resources = {}
  for _, entity in pairs(found) do
    if entity.type == "resource" then
      local summary = resources[entity.name]
      if not summary then
        summary = { name = entity.name, tiles = 0, amount = 0 }
        resources[entity.name] = summary
      end
      summary.tiles = summary.tiles + 1
      summary.amount = summary.amount + entity.amount
      local away = distance(here, entity.position)
      if not summary.distance or away < summary.distance then
        summary.distance = away
        summary.nearest = point(entity.position)
      end
    elseif entity ~= character then
      entities[#entities + 1] = {
        name = entity.name,
        type = entity.type,
        position = point(entity.position),
        distance = distance(here, entity.position),
      }
    end
  end
  table.sort(entities, function(a, b)
    return a.distance < b.distance
  end)
  local shown = {}
  for i = 1, math.min(#entities, OBSERVE_MAX_ENTITIES) do
    local entity = entities[i]
    entity.distance = round(entity.distance)
    shown[i] = entity
  end
  local resource_list = {}
  for _, summary in pairs(resources) do
    summary.distance = round(summary.distance)
    resource_list[#resource_list + 1] = summary
  end
  table.sort(resource_list, function(a, b)
    return a.distance < b.distance
  end)

  local crafting = {}
  for _, entry in pairs(character.crafting_queue or {}) do
    crafting[#crafting + 1] =
      { recipe = entry.recipe, count = entry.count, prerequisite = entry.prerequisite }
  end

  return {
    position = point(here),
    reach = {
      build = character.build_distance,
      interact = character.reach_distance,
      mine = character.resource_reach_distance,
    },
    inventory = inventory_list(character),
    crafting = crafting,
    jobs = running_jobs(),
    radius = radius,
    entities = shown,
    entities_not_shown = #entities - #shown,
    resources = resource_list,
  }
end

-- Resource patches in explored chunks, grouped by touching chunks, nearest
-- first. This is what a player sees of resources in the map view.
local function map()
  local character = body()
  local surface = character.surface
  local here = character.position
  local cells = {} -- name -> "x,y" -> cell

  for key, chunk in pairs(state().explored) do
    if surface.is_chunk_generated(chunk) then
      local area =
        { { chunk.x * CHUNK, chunk.y * CHUNK }, { (chunk.x + 1) * CHUNK, (chunk.y + 1) * CHUNK } }
      for _, entity in pairs(surface.find_entities_filtered({ area = area, type = "resource" })) do
        local p = entity.position
        -- The area also catches tiles touching its edge; count each tile in its own chunk only.
        if math.floor(p.x / CHUNK) == chunk.x and math.floor(p.y / CHUNK) == chunk.y then
          local by_name = cells[entity.name]
          if not by_name then
            by_name = {}
            cells[entity.name] = by_name
          end
          local cell = by_name[key]
          if not cell then
            cell = {
              x = chunk.x,
              y = chunk.y,
              tiles = 0,
              amount = 0,
              sum_x = 0,
              sum_y = 0,
              min_x = math.huge,
              min_y = math.huge,
              max_x = -math.huge,
              max_y = -math.huge,
            }
            by_name[key] = cell
          end
          cell.tiles = cell.tiles + 1
          cell.amount = cell.amount + entity.amount
          cell.sum_x, cell.sum_y = cell.sum_x + p.x, cell.sum_y + p.y
          cell.min_x, cell.min_y = math.min(cell.min_x, p.x), math.min(cell.min_y, p.y)
          cell.max_x, cell.max_y = math.max(cell.max_x, p.x), math.max(cell.max_y, p.y)
          local away = distance(here, p)
          if not cell.distance or away < cell.distance then
            cell.distance, cell.nearest = away, p
          end
        end
      end
    end
  end

  local patches = {}
  for name, by_name in pairs(cells) do
    local seen = {}
    for key, start in pairs(by_name) do
      if not seen[key] then
        seen[key] = true
        local patch = {
          name = name,
          tiles = 0,
          amount = 0,
          sum_x = 0,
          sum_y = 0,
          min_x = math.huge,
          min_y = math.huge,
          max_x = -math.huge,
          max_y = -math.huge,
        }
        local stack = { start }
        while #stack > 0 do
          local cell = table.remove(stack)
          patch.tiles = patch.tiles + cell.tiles
          patch.amount = patch.amount + cell.amount
          patch.sum_x, patch.sum_y = patch.sum_x + cell.sum_x, patch.sum_y + cell.sum_y
          patch.min_x, patch.min_y =
            math.min(patch.min_x, cell.min_x), math.min(patch.min_y, cell.min_y)
          patch.max_x, patch.max_y =
            math.max(patch.max_x, cell.max_x), math.max(patch.max_y, cell.max_y)
          if not patch.distance or cell.distance < patch.distance then
            patch.distance, patch.nearest = cell.distance, cell.nearest
          end
          for dx = -1, 1 do
            for dy = -1, 1 do
              local next_key = (cell.x + dx) .. "," .. (cell.y + dy)
              if by_name[next_key] and not seen[next_key] then
                seen[next_key] = true
                stack[#stack + 1] = by_name[next_key]
              end
            end
          end
        end
        patches[#patches + 1] = {
          name = name,
          tiles = patch.tiles,
          amount = patch.amount,
          nearest = point(patch.nearest),
          distance = round(patch.distance),
          center = point({ x = patch.sum_x / patch.tiles, y = patch.sum_y / patch.tiles }),
          area = {
            left_top = point({ x = patch.min_x, y = patch.min_y }),
            right_bottom = point({ x = patch.max_x, y = patch.max_y }),
          },
        }
      end
    end
  end
  table.sort(patches, function(a, b)
    return a.distance < b.distance
  end)
  return { position = point(here), patches = patches }
end

-- Job queries ----------------------------------------------------------------

local function find_job(params)
  local id = number_param(params, "id", nil, 1, math.huge)
  local job = state().jobs[id]
  if not job then
    reject("no job " .. id)
  end
  return job
end

local function job(params)
  return describe(find_job(params))
end

local function jobs()
  return { running = running_jobs() }
end

local function cancel(params)
  local character = body()
  local found = find_job(params)
  if found.state ~= "running" then
    reject(string.format("job %d is already %s", found.id, found.state))
  end
  if found.kind == "craft" then
    reject("crafts can't be cancelled")
  end
  release_body(character, "cancelled by the agent")
  return describe(found)
end

-- Every tick: steer the walk, watch the mining, count finished crafts, and
-- chart around the body.
function M.on_tick()
  local s = storage.agent
  local character = s and s.character
  if not (character and character.valid) then
    return
  end
  local current = s.body_job and s.jobs[s.body_job]
  if current and current.state == "running" then
    if current.kind == "walk" then
      step_walk(character, current)
    else
      step_mine(character, current)
    end
  end
  count_completed_crafts(character)
  step_crafts()
  chart_around(character)
end

-- Agent methods, called with the params table (empty when the call had none).
M.methods = {
  observe = observe,
  map = map,
  walk = walk,
  mine = mine,
  craft = craft,
  job = job,
  jobs = jobs,
  cancel = cancel,
}

return M
