---
name: factorio-speedrun
description: Playbook for launching a Factorio rocket as fast as possible through the fac CLI. Phase order with exit checks and research batches, fac command habits, and references for the opening, layouts, ratios, research queue, troubleshooting, the endgame and seed 1 coordinates. Use when playing factobot toward a rocket launch, or planning any factory build through fac.
---

# Factorio rocket speedrun through fac

You win by launching a rocket with a fish in it at the lowest game tick you can. The game runs in real time and never pauses: every command, every wait and every pause to think costs game time. Factorio 2.1.24, base game, peaceful, no enemies.

## Player profile

The rules that save the most time, highest first.

1. **Count commands, not resources.** At 10 to 30 s of game time per command, the factory is limited by how many commands you issue. Make each one do a lot: `mine --count` in the hundreds, `craft --count` for a whole batch, `insert` without `--count` to hand over everything you carry.
2. **Think in plans, act in bursts.** A two-minute pause to deliberate is 7,200 ticks of a stalled factory. Plan a phase once, write down the coordinates, then issue its commands back to back. Re-plan only when a check fails.
3. **Direct insertion, almost no belts.** Drill into furnace, furnace or chest to inserter to assembler, assembler to inserter to lab, lab to inserter to lab. A belt costs one command per tile; use belts only for steady flows that run for hours.
4. **Build each cell from one standing spot.** Build and interact reach is 10 tiles. One `walk`, then 10 to 30 `place` and `insert` calls.
5. **Hand-craft buildings; let machines make science.** One `craft` call queues minutes of crafting that runs while you walk and mine. Hand-craft no science beyond the 10 red packs the first research needs: each hand-made pack delays its milestone by one machine pack.
6. **Mine huge rocks first.** 6 s for about 37 coal and 37 stone, 25 times faster than ore. Trees only for pole wood: one tree makes 8 small poles.
7. **Keep the burner phase small,** 8 to 12 pairs, and switch to electric drills right after `electric-mining-drill`. Every burner pair costs upkeep commands.
8. **Power by steam with one offshore pump.** In 2.x one pump feeds 200 boilers. Never hand-feed boilers past the first lab: feed them from a chest early, then by electric drills dropping coal straight into boilers on the coal patch (layouts.md).
9. **Never let a lab idle.** Queue research in batches of up to 7 (research.md) and top up before the queue drains. Research speed 1 and 2 are the cheapest throughput in the game.
10. **Oil gates blue.** `oil-processing` fires only when a powered pumpjack extracts crude, and plastics and everything after it can't be queued before that. Get a pumpjack running as soon as `oil-gathering` is done.
11. **Steel early.** The first 50 steel fire the steel axe (hand mining twice as fast), and steel is most of purple's cost.
12. **Purple before yellow,** so the two module 3 technologies research while you build yellow.
13. **Four productivity module 3 in the silo,** then a raw fish as the payload. No satellite, no landing pad.
14. **Size the factory to the command budget.** A few hundred machines in total, added stage by stage at the sizes in production.md, never a runner's 2,000 entities.

## Phases

Work through these in order. Each ends on a check you can see in fac; don't start the next phase on an assumption. "Queue" names the research batch from research.md to issue at that point.

| # | Phase | Exit check | Queue |
|---|---|---|---|
| 1 | **Rocks and fuel**: huge and big rocks on the way to iron | `fac inventory coal stone` shows 150+ of each | |
| 2 | **Burners**: drill-into-furnace pairs on iron and copper, coal drills into chests | `fac research steam-power --show` and `fac research electronics --show` say researched; `fac observe` gives each drill `status: working` | |
| 3 | **Power and first lab**: pump, boiler, engine, pole, lab, 10 hand-made red packs | `fac inspect` on the lab says `working`; `fac research` shows `automation` progressing | Q1 |
| 4 | **Red automation milestone**: an assembler makes red packs into the lab | the lab keeps `working` after the hand-made packs are gone; the assembler's `crafter_output` refills | |
| 5 | **Electric mining**: pole line to the iron and copper, electric drills into furnaces, burners picked up, coal-fed power cells | every drill `working` in `fac observe`; no machine says `low_power` | |
| 6 | **Green**: red and green assembler cells feeding a lab chain | green packs in the labs' `lab_input`; `fac research logistic-science-pack --show` says researched | Q2, then Q3 when Q2 is down to 1 or 2 |
| 7 | **Steel and axe**: steel furnaces stockpiling in chests | `fac research steel-axe --show` says researched; steel furnaces placed after `advanced-material-processing` | |
| 8 | **Oil**: powered pumpjacks on the best wells, basic refinery, plastic and sulfur | `fac research oil-processing --show` says researched | Q4 at once |
| 9 | **Blue**: advanced circuits, engines, blue assemblers; refineries switched to advanced oil with cracking | blue packs in the labs' `lab_input` | Q5, then Q6 |
| 10 | **Purple**: electric furnaces, productivity module 1, rails, purple assemblers | purple packs in the labs | Q7, then Q8 |
| 11 | **Yellow**: LDS, processing units, robot frames, yellow assemblers | yellow packs in the labs | Q9 (`rocket-silo`) |
| 12 | **Rocket inputs**: 4 productivity module 3, about 720 each of processing units, LDS and rocket fuel, silo materials in chests, 1 raw fish | chests (`fac inspect`) and `fac inventory` hold them | |
| 13 | **Silo**: craft, place, insert modules, ingredients and the fish | `fac research rocket-silo --show` says researched; `fac inspect` on the silo shows `rocket.status` `rocket_ready` and the fish under `payload` (`parts` counts up to 100, then drops back to 0 once the rocket stands in the silo) | |
| 14 | **Launch** | `fac launch` accepted | |

Read opening.md for phases 1 to 4 and endgame.md before phase 8. Research one batch at a time, but build ahead of research: start each phase's build while the previous research batch still runs.

## fac habits

- **Batch work per command.** Full stacks into fuel slots (50 coal), `take` with no item to empty an output, one `craft --count N` per batch, `mine --count 200` on an ore tile next to a build site. `insert X,Y ITEM 50` and `take X,Y ITEM 100` take the count as a plain argument.
- **Craft while walking and mining.** Queue the next batch of buildings before every walk; crafting runs alongside, first in first out, and crafts intermediates for you. Craft jobs report `eta_tick`: walk and build until then instead of waiting on the craft.
- **A new `walk` or `mine` replaces the running one.** Start a long `mine` with no `--wait`, then do the in-reach `place`, `insert` and `take` work while it runs, and walk last. Use `--wait` when the next command needs the result, for example each rock.
- **Keep each shell call under your shell tool's timeout.** `fac ... --wait` blocks up to 600 s, but a shell tool may cut a call at 300 s or less. Wait in steps of about 240 s, or give the shell call a longer timeout, and do useful work between steps instead of waiting at all.
- **Verify builds and plan rounds from `observe`.** `fac observe` gives every machine a `status` (working, no_fuel, no_power, full_output, no_ingredients and so on), so one observe shows which furnaces need coal or emptying; plan a refuel and collect round from it instead of polling machines with `take`. After each cell, `fac inspect` the drills, bridging inserters, boilers and the far consumer of a pole chain for detail (troubleshooting.md). A fix caught at build time is one command; caught later it is minutes of stalled production.
- **Read rejections.** They name the limit and often the fix: an offshore pump rejection names the nearest spot and direction that fit; a locked recipe names the technology.
- **Read the JSON directly.** Every command prints one JSON object; no shell pipes or scripts are needed.
- **Look before walking far.** `fac map` shows patches and water on the explored map; `fac observe --radius 32` shows rocks, trees, fish and what is in reach. Walking reveals the map around you; one `walk` goes up to 500 tiles. `fac inventory` (or `fac inventory coal iron-plate`) is the cheap way to check what you carry.
- **Check progress** with `fac research` (current technology, progress, queue, what is available and what each leads to) and `fac inspect` on a lab or the silo. `fac research TECH --show` looks a technology up without queueing it, including everything it still `needs` in queueable order.
- **Re-running is safe.** Placing a building where the same one already stands, facing the same way, answers `already_there` and costs nothing, so after a context reset you can replay a build list.

## Silo, fish and underground-belt commands

<!-- These forms come from the fac endgame change (launch, fish, modules, payload, underground belt type). If fac's --help differs after integration, fix them here; nothing else in this skill repeats the flags. -->

- Fish: `fac mine X,Y --wait` on an entity of type `fish` from `fac observe`, standing within 10 tiles; one fish gives 5 raw fish.
- Underground belt: `fac place underground-belt X,Y --direction D` places the entrance; add `--belt-type output` for the exit. Both face the way items travel, exit after entrance, at most 4 tiles between for yellow belts.
- Modules: `fac insert X,Y productivity-module-3 --count 4` puts modules into a machine's module slots (the silo, assemblers, labs).
- Rocket ingredients: `fac insert SILO_X,SILO_Y processing-unit` (and `low-density-structure`, `rocket-fuel`).
- Payload: `fac insert SILO_X,SILO_Y raw-fish --count 1`.
- Launch: `fac launch SILO_X,SILO_Y`, within 10 tiles of the silo, once `rocket.status` in `fac inspect` is `rocket_ready`. While the rocket still rises, `launch` is refused with "still rising"; retry a few seconds later. The run ends about 19 s after the launch, when the rocket reaches space.

## References

Load these when a phase needs them; each is short and self-contained.

- [references/seed-1.md](references/seed-1.md): seed 1 coordinates for ore, water, oil, rocks, trees and fish, tested placements, and a recommended base site. Read it first on seed 1.
- [references/opening.md](references/opening.md): tick 0 to the red milestone, step by step with numbers.
- [references/layouts.md](references/layouts.md): fac's direction rules and placeable cells (burner columns, power, coal-fed boilers, science cells, lab chains, oil).
- [references/production.md](references/production.md): machine stats, recipes, stack sizes, ratios per pack, planned factory sizes per stage, oil and power.
- [references/research.md](references/research.md): trigger technologies, the queue in batches of at most 7, what to skip, lab counts.
- [references/troubleshooting.md](references/troubleshooting.md): symptoms mapped to `fac inspect` fields and the fix.
- [references/endgame.md](references/endgame.md): oil, blue, purple, yellow, rocket inputs, silo and launch.
