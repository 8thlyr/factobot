# Troubleshooting with `fac inspect`

Read this when something stopped producing, or right after a build to check it. `fac inspect X,Y` works on anything within 32 tiles and returns `status`, `direction`, `drops_into` or `drops_at`, `burning`, `pipes_to`, `fluids`, `recipe` and `inventories` (named `fuel`, `crafter_input`, `crafter_output`, `chest`, `lab_input`, `lab_modules` and so on). `status` is the game's entity status, e.g. `working`, `no_fuel`, `no_power`, except that a machine connected to no generator shows `not_plugged_in_electric_network`.

## The check after each build

One `inspect` per key entity, not per entity:

- every drill: `drops_into` names the furnace, chest, belt or boiler you meant;
- every inserter that bridges two machines: `drops_into` names the target;
- the boiler: `pipes_to` lists `offshore-pump` and `steam-engine`;
- one consumer at the far end of each pole chain: `status` is `working`, not `not_plugged_in_electric_network` or `no_power`;
- every fluid machine after `fac recipe`: `status` is not `fluid_ingredient_shortage`, and `pipes_to` names the pipes you laid.

## Symptom to cause

| Symptom | Inspect shows | Cause and fix |
|---|---|---|
| Drill mines one ore, then stops | `drops_at` instead of `drops_into` | Output points at nothing. `fac rotate` until `drops_into` names the target, or move the target to the drop point (layouts.md). |
| Drill idle on ore | `no_minable_resources` | Placed off the ore or the area is mined out. Pick it up with `fac mine` and place it again. |
| Burner machine idle | `no_fuel`, `burning` empty, `fuel` empty | Insert a full stack: 50 coal lasts a burner drill 22 min, a furnace 37 min, a boiler 111 s at full load. |
| Furnace idle, drill backed up | furnace `crafter_output` holds 100 plates | Output slot full after 400 s of one burner drill. `fac take` it, or add inserter to chest. |
| Furnace makes bricks or steel | `crafter_input` holds stone or plates | Only ore goes into iron and copper furnaces. Once `steel-processing` is done, iron plates in a furnace become steel. |
| Furnace stuck on the old ore | `crafter_input` holds the other ore | One ore type per furnace. Take the input out. |
| Inserter moves nothing or the wrong way | `drops_into` names the wrong entity, or `drops_at` | An inserter facing D picks up from the D side. `fac rotate` twice reverses it. |
| Machine idle with power poles nearby | `not_plugged_in_electric_network`, and no `power` field | No pole reaches it: no pole within 2.5 tiles of the machine's edge. One tile off is enough: a test run spent 2 minutes and about 10 turns on an inserter one tile outside a pole's area. |
| Machine idle on a pole, no generator | `not_plugged_in_electric_network`, and `power.capacity_kw` is 0 | The pole's network has no generator: the pole chain breaks somewhere (small poles connect at most 7.5 tiles apart). |
| Machine idle on a pole, engines idle | `no_power`, and `power.capacity_kw` is 0 | The network reaches the engines but they make nothing: no steam (next rows). |
| Everything slow | `low_power` or `no_power`, and `power.satisfaction` below 1 with `power.capacity_kw` above 0 in `fac inspect` on any pole | Grid overloaded or boilers short of coal. Add a boiler and 2 engines (1.8 MW) per 20 electric drills' worth of load (production.md), or fuel the boilers. |
| Engines idle, lab `no_power` | boiler `pipes_to` lacks the pump or the engine; engine `fluids` has no steam | Pump, boiler and engines are off their port tiles. Use the tested power block (layouts.md). |
| Power dies and never comes back | the inserter feeding the boiler is electric | Feed at least one boiler with a burner inserter, and give that inserter 1 coal. |
| Assembler idle | `no_recipe`, or `item_ingredient_shortage` with `missing` naming the short ingredient | `fac recipe X,Y NAME`; follow the `missing` ingredient back: check the feeding inserter's `drops_into` and `status`, and `fac stats ITEM` for whether anything makes it. |
| Refinery or chemical plant idle | `fluid_ingredient_shortage`, `fluids` empty (a chemical plant also missing its coal or iron shows `item_ingredient_shortage` instead) | Pipe is not on the port tile for that recipe's fluid box (layouts.md), or the pumpjack is unpowered. |
| Refinery stops after running | `fluids` shows a full output box | Every product needs a sink: a tank, cracking, or a consumer. |
| A fluid disappeared | a pipe's `fluids` shows the wrong fluid | Two fluids touched and mixed. Keep one empty tile, or an underground pipe, between fluid lines. |
| Lab idle | `no_research_in_progress` or `missing_science_packs` | Queue research (`fac research`), or feed packs. Each lab needs every pack type the current technology uses; in a lab chain, packs enter at the first lab and pass down the chain, so green fed into the middle never reaches the labs before it. |
| Research progress hasn't moved between two checks | `fac research` shows the same `progress` | Labs are starved: the science assemblers lack an ingredient (`fac observe --problems` near them lists them with `missing`), or power is `low_power`. `fac stats` with the packs the technology needs (`fac stats automation-science-pack logistic-science-pack chemical-science-pack`) shows which has `made_1m` 0; a plain `fac stats` leaves out a pack never made. Fix the feed before building anything else. |
| Research slower than the science assemblers make packs | every lab `working`; green or red assemblers `full_output` | Too few labs, not too few packs: 0.3 packs/s on a 30 s technology needs 9 labs at speed 1 (research.md). A test run read six busy labs as a red shortage and ran at 12 packs/min for 20 minutes. |
| Items stop at an underground belt | both pieces are entrances | Place the exit with the underground belt flag in SKILL.md. |
| `mine` job failed early | the job's result says the inventory is full | Empty into a chest; 80 slots hold 4,000 ore. |
| `mine` job vanished | `fac jobs` is empty | A new `walk` cancels a running `mine`. Do in-reach work while mining; walk afterwards. |
| `walk` fails with no path at once | `distance_walked` 0 | You are closed in, usually in a one-tile gap between machines; the error says whether you or the target is closed in. Pick up the pole, chest or inserter beside you with `fac mine`, step out, and put it back from outside. A target inside a block fails the same way: walk to a free tile next to the block instead. |
| `walk --wait` comes back `running` after 60 s with hundreds of tiles in `distance_walked`, though `position` is next to the target | the job's `position` is within 2 or 3 tiles of `target` | The walk circles a point it can't settle on (within 2 of a huge rock's center, a spot among trees). Twice in a test run this cost a minute each. Don't wait again: mine or build from where you stand, since a new `mine` or `walk` replaces the job. |
| A loop placed or filled fewer things than planned | inventory counts don't add up; `fac observe` lacks some buildings | The loop sent its errors to `/dev/null` (out of reach, standing there, out of items). Rerun it printing failures with SKILL.md's `f` helper; placing again is safe, since standing buildings answer `already_there`. |
| Recipe locked | `rejected` names the technology, and for a trigger what to do (`oil-refinery` and `chemical-plant`: `oil-processing` when you extract crude-oil with a pumpjack; `plastic-bar`: research `plastics`; `advanced-circuit` and `chemical-science-pack` name those technologies) | A lab technology: `fac research TECH` queues it; `--show` lists `needs`. A trigger technology such as `oil-processing` can't be queued: it finishes by itself once a powered pumpjack extracts crude, and then the recipe unlocks. |
| Tried to mine crude oil, or to insert petroleum | `crude-oil can't be mined by hand` and a pumpjack, or `<fluid> is a fluid` | Place a pumpjack on the well and pipe the fluid. `fac inspect` shows `fluids` and `pipes_to`. `fac recipe` on the refinery (`basic-oil-processing`) or chemical plant (`plastic-bar`, `sulfur`). |
| `plastics`, `advanced-circuit`, `sulfur-processing` or `chemical-science-pack` will not queue | the rejection names `oil-processing` and says it unlocks when you extract crude-oil with a pumpjack; `fac research oil-processing --show` is not researched | The trigger has not fired. A pumpjack `fac inspect` must show `working` and `crude-oil` in `fluids`. `no_power` or `not_plugged_in_electric_network`: either one means it is not mining. `not_plugged_in_electric_network` means no generator reaches it: on seed 1 that is the big-pole line, which waits on `electric-energy-distribution-1` (seed-1.md). `no_power` means it is on the grid but the grid makes too little (engines without steam or boilers out of coal; rows above). |
| Refinery `full_output` right after the first craft | `fluids` holds petroleum and `pipes_to` misses the petroleum pipe | The pipe is on an unused output. A south-facing refinery puts basic petroleum out at x - 2, y + 3 (seed-1.md). x + 2, y + 3 is the unused port. |
| Plastic or sulfur stopped | `no_power`, `not_plugged_in_electric_network`, `full_output`, `item_ingredient_shortage` or `fluid_ingredient_shortage` in `fac observe` or `fac inspect` | Power, a chest that can take the output, coal into the plastic plant (`item_ingredient_shortage`), petroleum into both, water into sulfur. Both plants short of petroleum for part of the time is the shared 18 petroleum/s measured in seed-1.md. A plant that stays on `fluid_ingredient_shortage` is missing its petroleum or water pipe. |
| Advanced circuits or blue packs stopped | assembler `item_ingredient_shortage` in `fac observe` | Advanced circuits need plastic, circuits and cable. `chemical-science-pack` needs engines, advanced circuits and sulfur. `fac research chemical-science-pack --show` still `locked`, or `needs` listing `oil-processing`, means the pumpjack check has not passed. |
| Labs idle once blue research is current | `missing_science_packs`, and `lab_input` has no `chemical-science-pack` | The pack belt has to reach lab one's entry (seed-1.md). Packs fed into the middle of the chain never reach the labs before it. |
