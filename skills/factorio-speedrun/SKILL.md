---
name: factorio-speedrun
description: Playbook for launching a Factorio rocket as fast as possible through the fac CLI. Phase order with exit checks and research batches, fac command habits, and references for the opening, layouts, ratios, research queue, troubleshooting, the endgame and seed 1 coordinates. Use when playing factobot toward a rocket launch, or planning any factory build through fac.
---

# Factorio rocket speedrun through fac

You win by launching a rocket with a fish in it at the lowest game tick you can. The game runs in real time and never pauses: every command, every wait and every pause to think costs game time. Factorio 2.1.24, base game, peaceful, no enemies.

## Player profile

The rules that save the most time, highest first.

1. **Count turns, not commands.** Each of your turns (thinking plus one shell call) costs 13 to 20 s of game time; a `fac` call inside that shell call costs well under a second. So put a whole build, a whole refuel round or a whole belt line into one shell call (a `for` loop of `fac` calls is fine), and make each call do a lot: `mine --count` in the hundreds, `craft --count` for a whole batch, `insert` without a count to hand over everything you carry.
2. **Think in plans, act in bursts.** A two-minute pause to deliberate is 7,200 ticks of a stalled factory, and thinking time grows with every word you write. Plan a phase once, write down the coordinates, then issue its commands back to back. Re-plan only when a check fails.
3. **Machines and belts carry, not you.** Inside a cell use direct insertion: drill into furnace, furnace to inserter to assembler, assembler to inserter to lab. Between places use a belt: `fac place transport-belt X1,Y1 --to X2,Y2 --wait` lays a whole straight run in one call while you run beside it, so a 50-tile belt costs one call and its walking time, while plates carried by hand cost a walk plus a `take` and an `insert` per machine on every visit for the rest of the run. Never end a smelting row in chests you empty by hand, and never feed science assemblers by hand past the red milestone. Two test runs that did both spent a quarter of the hour on collect-and-carry turns, and their labs sat empty for 8 to 9 minutes whenever the carrying fell behind.
4. **Build the base where the plates are, from coordinates you don't have to derive.** Every assembler and lab after the first lab goes next to the iron smelting, between an iron belt and a copper belt; seed-1.md has that base tested with coordinates (smelting rows, both belts, red cells, green block, labs), so copy it instead of working out geometry, which took most of the long thinking pauses in four test runs (one think over a green layout lasted 398 s). The red milestone goes there too: lay the pole line to the base while `automation` runs and hand-feed the strip's first red cell (opening.md). A run that built its own milestone cell at the base after a one-call pole line got there at 10:26, the best of four; one whose base inserter sat a tile outside a pole's area took until 14:43.
5. **Build each cell from one standing spot, outside the build.** Build and interact reach is 10 tiles. One `walk`, then 10 to 30 `place` and `insert` calls. Never leave a one-tile corridor between two rows of buildings or put a pole in one: once both rows stand, `walk` can't get you in or out, and a test run lost about 4 minutes and most of its 230 reach errors to such corridors in its iron rows. Build rows back to back or at least 2 tiles apart, and place from spots outside the block.
6. **Hand-craft buildings; let machines make science and intermediates.** One `craft` call queues minutes of crafting that runs while you walk and mine. Hand-craft no science beyond the 10 red packs the first research needs. Hand-crafting is a bottleneck of its own: put a gear and a circuit assembler at the base early and take from them, since an electric drill crafts in 2 s from gears and circuits you carry and in 8 s from plates.
7. **Mine huge rocks first.** 6 s for about 37 coal and 37 stone, 25 times faster than ore. Trees only for pole wood: one tree makes 8 small poles.
8. **Keep the burner phase small,** 8 to 12 pairs, and switch to electric drills right after `electric-mining-drill`. Pick the burner drills up as soon as electric drills replace them; every burner left running costs a coal insert per visit.
9. **Plan coal like ore.** Every stone furnace burns 1.35 coal/min and every boiler up to 27/min. One electric drill on coal (30/min) fuels 22 stone furnaces or one boiler. Give each furnace a full stack (50 coal, 37 minutes) when you place it.
10. **Power by steam with one offshore pump.** In 2.x one pump feeds 200 boilers. Never hand-feed boilers past the first lab: feed them from a chest early, then by electric drills dropping coal straight into boilers on the coal patch (layouts.md). Add a cell before the load reaches capacity: 20 electric drills alone draw 1.8 MW, one boiler's worth.
11. **Never let a lab idle.** Queue research in batches of up to 7 (research.md) and top up before the queue drains. Queue the technology that unlocks the next pack early, and red-only extras nobody needs yet later. Research speed 1 and 2 are the cheapest throughput in the game.
12. **Oil gates blue.** `oil-processing` fires only when a powered pumpjack extracts crude, and plastics and everything after it can't be queued before that. Get a pumpjack running as soon as `oil-gathering` is done.
13. **Steel early.** The first 50 steel fire the steel axe (hand mining twice as fast), and steel is most of purple's cost.
14. **Purple before yellow,** so the two module 3 technologies research while you build yellow.
15. **Four productivity module 3 in the silo,** then a raw fish as the payload. No satellite, no landing pad.
16. **Size the factory to the turn budget.** A few hundred machines in total, added stage by stage at the sizes in production.md, never a runner's 2,000 entities.

## Phases

Work through these in order. Each ends on a check you can see in fac; don't start the next phase on an assumption. "Queue" names the research batch from research.md to issue at that point. Four one-hour test runs reached the red milestone at 10:26 to 14:43 and green packs in the labs at 30:09 to 48:03, and none finished `oil-gathering` by 60:00. The third belted its plates and got green first, then ran one green assembler (0.08/s) for 15 minutes and ended the hour on the same research as the others: build the science to the sizes in production.md before anything else. The fourth built copper before the iron belt, so its hand-fed red cells ran dry and the labs got no red from 18:00 to 26:00.

| # | Phase | Exit check | Queue |
|---|---|---|---|
| 1 | **Rocks and fuel**: huge and big rocks on the way to iron | `fac inventory coal stone` shows 150+ of each | |
| 2 | **Burners**: drill-into-furnace pairs on iron and copper, coal drills into chests | `fac research steam-power --show` and `fac research electronics --show` say researched; `fac observe` gives each drill `status: working` | |
| 3 | **Power and first lab**: pump, boiler, engine, pole, lab, 10 hand-made red packs | `fac inspect` on the lab says `working`; `fac research` shows `automation` progressing | Q1 |
| 4 | **Red automation milestone**: an assembler makes red packs into the lab | the lab keeps `working` after the hand-made packs are gone; the assembler's `crafter_output` refills | |
| 5 | **Electric mining**: the iron block and its belt first (the red cells take their iron off it), then the copper block and belt, burners picked up, coal-fed power cells | every drill `working` in `fac observe`; no machine says `low_power` | |
| 6 | **Green**: the tested green block from seed-1.md (4 green assemblers fed by assemblers from the iron and copper belts, one inserter each into a lab); red cells swapped to assembler 2 after `automation-2` | red at 0.3/s (3 AM1 or 2 AM2; on seed 1 the strip's two red cells on AM2) and 4 green assemblers `working`; green packs in the labs' `lab_input`; `fac research logistic-science-pack --show` says researched | Q2, then Q3 when Q2 is down to 1 or 2 |
| 7 | **Steel and axe**: the steel row from seed-1.md, inserters taking iron off the belt; take steel straight from the furnaces | `fac research steel-axe --show` says researched; steel furnaces replace the stone ones after `advanced-material-processing` | |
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
- **Craft while walking and mining.** Queue the next batch of buildings before every walk; crafting runs alongside, first in first out, and crafts intermediates for you, taking any gears and circuits you carry first: insert gears meant for a machine before you queue drills or inserters. Craft jobs report `eta_tick`: walk and build until then instead of waiting on the craft. Never `sleep` with the character standing still (a belted test run still slept 8 minutes waiting on crafts): if a craft gates the next build, start a long `mine --count` on stone or ore in reach, or do a collection round, and come back at `eta_tick`.
- **A new `walk` or `mine` replaces the running one.** Start a long `mine` with no `--wait`, then do the in-reach `place`, `insert` and `take` work while it runs, and walk last. Use `--wait` when the next command needs the result, for example each rock.
- **Keep each shell call under your shell tool's timeout.** `fac ... --wait` blocks up to 600 s, but a shell tool may cut a call at 300 s or less. Wait in steps of about 240 s, or give the shell call a longer timeout, and do useful work between steps instead of waiting at all.
- **Verify builds and plan rounds from `observe`.** `fac observe` gives every machine a `status` (working, no_fuel, no_power, full_output, no_ingredients and so on), so one observe shows which furnaces need coal or emptying; plan a refuel and collect round from it instead of polling machines with `take`. After each cell, `fac inspect` the drills, bridging inserters, boilers and the far consumer of a pole chain for detail (troubleshooting.md). A fix caught at build time is one command; caught later it is minutes of stalled production.
- **Read belts directly.** `fac inspect` on a belt shows each lane's items, and `fac observe` gives each belt run an `items` total, so one observe shows whether a trunk carries plates. `fac take X,Y` on a belt tile in reach picks its items up; take plates for hand-crafting that way or from a chest an inserter fills, never by mining belt tiles.
- **Read rejections.** They name the limit and often the fix: an offshore pump rejection names the nearest spot and direction that fit; a locked recipe names the technology.
- **Read the JSON directly, loop in the shell, never hide failures.** Every command prints one JSON object and exits nonzero on an error. In a loop, print the failures: define `f(){ r=$(fac "$@") || echo "$*: $r"; }` once and run `f place ...` in place of `fac place ... >/dev/null`, which hid 130 reach errors in one test run until inventory counts didn't add up. The shell has no `bc`; write half-tile coordinates out in full, since `$((y-1)).5` is a tile off for negative y. Straight lines need no loop: `fac place ITEM X1,Y1 --to X2,Y2` lays belts or pipes tile by tile and poles with `--spacing N` (7 for small poles), as a job that walks you along the line and stops at a tree, rock or empty inventory, saying where the next one goes; mine the obstacle and rerun (what is placed stays). The job ends with you beside the far end; if it can't get there it says `stopped_short` and how far away you stand. If `place` answers `enclosed`, the building you just placed shut you in: mine it or the one it names before walking on.
- **Insert what you have.** `insert X,Y ITEM N` with fewer than N carried inserts what you have and reports `short`, so a refuel loop never skips a machine.
- **Power and reach.** `fac inspect` on any pole or powered machine shows the network's `power` (demand, capacity, satisfaction): add a boiler and two engines before satisfaction drops below 1. A reach rejection names where you stand and a point you could reach it from; walk there and retry.
- **Look before walking far.** `fac map` shows patches and water on the explored map; `fac observe --radius 32` shows rocks, trees, fish and what is in reach. Walking reveals the map around you; one `walk` goes up to 500 tiles. `fac inventory` (or `fac inventory coal iron-plate`) is the cheap way to check what you carry.
- **Check progress** with `fac research` (current technology, progress, queue, what is available and what each leads to) and `fac inspect` on a lab or the silo. `fac research TECH --show` looks a technology up without queueing it, including everything it still `needs` in queueable order.
- **Re-running is safe.** Placing a building where the same one already stands, facing the same way, answers `already_there` and costs nothing, so after a context reset you can replay a build list.

## Silo, fish and underground-belt commands

<!-- These forms come from the fac endgame change (launch, fish, modules, payload, underground belt type). If fac's --help differs after integration, fix them here; nothing else in this skill repeats the flags. -->

- Fish: `fac mine X,Y --wait` on an entity of type `fish` from `fac observe`, standing within 10 tiles; one fish gives 5 raw fish.
- Underground belt: `fac place underground-belt X,Y --direction D` places the entrance; add `--belt-type output` for the exit. Both face the way items travel, exit after entrance, at most 4 tiles between for yellow belts.
- Modules: `fac insert X,Y productivity-module-3 --count 4` puts modules into a machine's module slots (the silo, assemblers, labs).
- Rocket ingredients: `fac insert SILO_X,SILO_Y processing-unit` (and `low-density-structure`, `rocket-fuel`). The silo holds at most 104 processing units, 54 LDS and 24 rocket fuel at a time, 2 crafts of fuel (15 s with the prod 3s), so feed it from chests with a fast inserter per ingredient rather than by hand (endgame.md).
- Payload: `fac insert SILO_X,SILO_Y raw-fish --count 1`.
- Launch: `fac launch SILO_X,SILO_Y`, within 10 tiles of the silo, once `rocket.status` in `fac inspect` is `rocket_ready`. While the rocket still rises, `launch` is refused with "still rising"; retry a few seconds later. The run ends about 19 s after the launch, when the rocket reaches space.

## References

Load these when a phase needs them; each is short and self-contained.

- [references/seed-1.md](references/seed-1.md): seed 1 coordinates for ore, water, oil, rocks, trees and fish, tested placements, and a tested base layout (smelting onto belts, red cells, labs, the green block and a steel row). Read it first on seed 1.
- [references/opening.md](references/opening.md): tick 0 to the red milestone, step by step with numbers.
- [references/layouts.md](references/layouts.md): fac's direction rules and placeable cells (burner columns, power, coal-fed boilers, science cells, lab chains, oil).
- [references/production.md](references/production.md): machine stats, recipes, stack sizes, ratios per pack, planned factory sizes per stage, oil and power.
- [references/research.md](references/research.md): trigger technologies, the queue in batches of at most 7, what to skip, lab counts.
- [references/troubleshooting.md](references/troubleshooting.md): symptoms mapped to `fac inspect` fields and the fix.
- [references/endgame.md](references/endgame.md): oil, blue, purple, yellow, rocket inputs, silo and launch.
