# Layouts you can place entity by entity

Read this before building a cell. Positions are entity centers as `fac place` takes them, x east and y south. 1x1, 3x3 and 5x5 entities center on `.5`; 2x2 entities (furnaces, burner drills) center on whole numbers. "Tested" means built in a factobot test world and confirmed working with `fac inspect`; everything else follows fac's direction rules but has not been built, so inspect it as you go. Source: `research/layout-and-logistics.md`, plus seed 1 tests.

## Directions in fac

| Entity | `--direction D` means |
|---|---|
| Transport belt | items flow toward D; which lane things land on is in belts.md |
| Inserter (all kinds) | picks up from the D side, drops on the opposite side |
| Burner or electric drill | output chute faces D |
| Offshore pump | D points at the water; a rejection names the nearest spot and direction that fit |
| Boiler | steam leaves on the D side; water enters and passes through on the two short ends |
| Steam engine | joins on its two short ends; north equals south, east equals west |
| Pipe-to-ground | the pipe end faces D, the underground end the opposite way; each piece of a pair faces away from its partner, at most 10 tiles apart (9 tiles between) (tested) |
| Underground belt | both pieces face the way items travel; the entrance comes first, then the exit, at most 4 tiles between for yellow; the exit needs the underground belt flag in SKILL.md |
| Refinery, chemical plant, pumpjack, AM2 with a fluid recipe | fluid ports rotate with D (below) |
| Furnace, chest, lab, pole, pipe, AM1 | direction has no effect |

`fac rotate` turns a quarter turn clockwise; twice reverses an inserter or belt. Rotating a belt picks up the items on it.

Drop points: a burner drill facing east at (x, y) drops into a 2x2 furnace at (x + 2, y); north (x, y - 2), south (x, y + 2), west (x - 2, y). An electric drill facing north at (x.5, y.5) drops at (x.5, y - 1.35), into a furnace at (x + 1, y - 2). A drill also drops straight into a chest, a belt, or a boiler's fuel slot. `drops_into` names the building a drill or inserter feeds, even before it has power or fuel; `drops_at` means nothing is at the drop point, so fix it before moving on.

Reach: build and interact reach are 10 tiles to the entity's edge, so pick one standing spot per cell and place everything from there. Small poles connect up to 7.5 tiles apart and power anything whose edge is within 2.5 tiles of the pole; medium 9 and 3.5; big 32 and 2.

## Burner drill into furnace (tested)

Drill at (x, y) facing east, stone furnace at (x + 2, y). Repeat every 2 tiles in y for a column. Add a second column 4 tiles west (drills at x - 4 into furnaces at x - 2). 2 placements and 2 coal inserts per pair, 0.25 plates/s. Empty each furnace every 6 minutes or it stalls at 100 plates. Seed 1 coordinates are in seed-1.md.

## Coal drill into a chest (tested)

Burner drill facing north at (x, y) into a wooden chest at (x - 0.5, y - 1.5), or facing east into a chest at (x + 1.5, y - 0.5). Nets 0.21 coal/s into an 800-coal buffer; refuel the drill from its own chest every 22 minutes. Electric drills do the same at 0.5/s with no fuel.

## Coal pair (self-fuelling)

Two burner drills fully on coal: one at (x, y) facing east, one at (x + 2, y) facing west. Each fills the other's fuel slot; they stop when both slots hold 50 (about 4 minutes). `fac take X,Y coal` from each drill. Use only where you pass often; the chest version needs fewer visits.

## Steam power, water to the east (tested on seed 1)

Pump P = (px, py) facing east, on the shore:

| Entity | Position | Direction |
|---|---|---|
| offshore-pump | (px, py) | east |
| boiler | (px - 2, py - 0.5) | north |
| steam-engine | (px - 2, py - 4) | north |
| steam-engine | (px - 2, py - 9) | north |
| burner-inserter | (px - 2, py + 1) | south (takes from the chest, drops into the boiler) |
| wooden-chest (coal) | (px - 2, py + 2) | |
| small-electric-pole | (px - 4, py - 7) | |

Put 1 coal in the burner inserter and up to 800 in the chest: that lasts about 4 hours at early loads, 30 minutes at full load. Check the boiler's `pipes_to` lists `offshore-pump` and `steam-engine`. Other shores rotate every offset and direction clockwise per quarter turn [untested]:

| Water side | Boiler | Engine 1 | Engine 2 | Pole | Burner inserter | Chest |
|---|---|---|---|---|---|---|
| south | (+0.5, -2) E | (+4, -2) E | (+9, -2) E | (+7, -4) | (-1, -2) W | (-2, -2) |
| west | (+2, +0.5) S | (+2, +4) S | (+2, +9) S | (+4, +7) | (+2, -1) N | (+2, -2) |
| north | (-0.5, +2) W | (-4, +2) W | (-9, +2) W | (-7, +4) | (+1, +2) E | (+2, +2) |

## Coal-fed power cells (tested on seed 1)

Each cell burns coal it mines itself, so boilers need no fuel inserts while the load stays under the cells' capacity with some margin. Cells sit on coal, 4 tiles apart in x, all facing south; for a cell at x:

- electric-mining-drill (x, y) facing south, on coal;
- boiler (x, y + 2.5) facing south;
- steam-engine (x, y + 6) and (x, y + 11) facing south.

In each 1-tile gap between cells (x + 2): a pipe at (x + 2, y + 2) joining the two boilers' water ends, and small poles at (x + 2, y), (x + 2, y + 6), (x + 2, y + 11). Pipe water to the free water end of the first or last boiler, the tile 2 east or west of its center at y + 2. Start each boiler with 5 coal; the drill (0.5 coal/s) outruns a boiler at full load (0.45 coal/s), but only on full power: the drill slows with the network's satisfaction, so an overload starves the boilers and the cell blacks out for good. To restart it, cut the load and put 5 coal into each boiler. Add a cell before the load reaches capacity (SKILL.md rule 10). 1.8 MW per cell.

Build the block from outside it. Stand north of the drills, about (x, y - 2.5) of the middle cell, for the drills, boilers, pipes, the first engines and the poles at y and y + 6; then walk around the block and stand south of it, about (x, y + 15.5), for the second engines and the poles at y + 11 [standing spots from the reach rule, untested]. Never walk into a gap between engines: once the cell beside you is complete, `walk` finds no way out and you have to pick up a pole to leave (this cost a test run several turns).

## Electric drill, furnace, inserter, belt (n cells, tested on seed 1)

For cell k = 0 .. n - 1, along a patch edge:

| Entity | Position | Direction |
|---|---|---|
| electric-mining-drill | (3k + 0.5, 0.5) | north |
| stone-furnace or steel-furnace | (3k + 1, -2) | |
| inserter | (3k + 0.5, -3.5) | south (takes from the furnace) |
| transport-belt | (x, -4.5) for x = 0.5 .. e | east |
| small-electric-pole | (6j + 2.5, -2.5), one per 2 cells | |

A second row mirrors the first on the belt's other side: drill (3k + 0.5, -9.5) facing south, furnace (3k + 1, -7), inserter (3k + 0.5, -5.5) facing north, small poles (6j + 2.5, -6.5). Both rows together fill both belt lanes: each inserter drops onto the far lane, so the first row fills the left (north) lane and the second the right one (`drops_into.lane` on each inserter says so). With the rows on different ores the belt carries iron on one lane and copper on the other, which suits machines that use both (belts.md); never let a second item onto a lane that already has one. Place each row from spots 3 tiles beyond its drill centers (y -12.5 and y 3.5 here), one spot per 3 cells; the finished block can't be walked through, so going from one side to the other means walking around its end. seed-1.md has this block on the iron and the copper patch with coordinates and standing spots.

At the belt end: inserters from the belt straight into the consumers, the gear assembler of a red cell or the first machines of the green block, or into a buffer chest beside them. About 6.5 placements per cell. One yellow inserter takes only about 0.86 items/s off a belt, about 2.7 stone-furnace cells' worth; give a long row several consumers or a fast inserter. Don't drop the belt and empty furnaces or chests by hand instead: in two test runs, rows ending in chests meant 11,000 to 16,000 iron plates taken by hand and carried to the science block, with about a quarter of the hour spent on collect-and-carry turns. Furnace fuel: one 50-coal insert per furnace per 37 minutes; for long-running rows add a coal belt with a burner inserter into each furnace, or switch to electric furnaces after `advanced-material-processing-2`.

## Red science cell, no belts

| Entity | Position | Direction |
|---|---|---|
| wooden-chest (iron plates) | (1.5, 0.5) | |
| inserter | (1.5, 1.5) | north |
| assembling-machine-1, `iron-gear-wheel` | (1.5, 3.5) | |
| inserter (gears to red) | (3.5, 3.5) | west |
| wooden-chest (copper plates) | (5.5, 0.5) | |
| inserter | (5.5, 1.5) | north |
| assembling-machine-1, `automation-science-pack` | (5.5, 3.5) | |
| inserter (red to lab) | (7.5, 3.5) | west |
| lab | (9.5, 3.5) | |
| small-electric-pole | (3.5, 1.5), (7.5, 1.5) | |

11 placements, 2 `fac recipe`, 2 chest fills. 0.1 red/s. For more red, build a second cell rather than squeezing an assembler into this one: seed-1.md's belt-fed strip has a tested second cell 8 tiles east of the first.

Past the milestone, replace the two chests with belts: an iron belt along the north side of the cell and a copper belt along the south side, with the assemblers between them taking from each through an inserter, since an inserter takes only what its machine uses. A long-handed inserter (unlocked by `automation`) picks up 2 tiles away and drops 2 tiles away on the other side, so it passes packs over a belt into a lab beyond it. seed-1.md has this strip tested with coordinates.

## Lab chain

Labs every 4 tiles in a row: lab (x, y), inserter (x + 2, y) facing west, lab (x + 4, y), and so on, with a small pole above each inserter at (x + 2, y - 2). Feed packs into the first lab; each inserter passes every pack type on to the next lab. 3 placements per lab.

## Green science block

Grid of 3x3 machines on a 4-tile pitch, inserters in the gaps.

| Entity | Position | Direction |
|---|---|---|
| AM1 `copper-cable` | (1.5, 1.5) | |
| copper chest; inserter | (1.5, -1.5); (1.5, -0.5) | north |
| inserter, cable to circuit | (3.5, 1.5) | west |
| AM1 `electronic-circuit` | (5.5, 1.5) | |
| iron chest; inserter | (5.5, -1.5); (5.5, -0.5) | north |
| inserter, circuit to inserter machine | (5.5, 3.5) | north |
| AM1 `inserter` | (5.5, 5.5) | |
| iron chest; inserter | (2.5, 5.5); (3.5, 5.5) | west |
| AM1 `iron-gear-wheel` | (9.5, 5.5) | |
| iron chest; inserter | (9.5, 2.5); (9.5, 3.5) | north |
| inserter, gears to inserter machine | (7.5, 5.5) | east |
| inserter, gears to belt machine | (9.5, 7.5) | north |
| AM1 `transport-belt` | (9.5, 9.5) | |
| iron chest; inserter | (12.5, 9.5); (11.5, 9.5) | east |
| inserter, belts to green | (7.5, 9.5) | east |
| inserter, inserters to green | (5.5, 7.5) | north |
| AM1 `logistic-science-pack` | (5.5, 9.5) | |
| inserter, green to lab | (5.5, 11.5) | north |
| lab | (5.5, 13.5) | |
| small-electric-pole | (3.5, -0.5), (3.5, 3.5), (7.5, 3.5), (7.5, 7.5), (11.5, 7.5), (7.5, 11.5) | |

About 30 placements for 0.083 green/s. For the first green research only, a cheaper start: one green assembler fed from one chest of hand-crafted inserters and belts (an inserter takes only what the recipe uses, so one chest serves both).

At size, on belts (tested on seed 1: 0.33 green/s from four AM1 green assemblers, 0.49/s from four AM2; coordinates in seed-1.md): put the cable, circuit, inserter and gear assemblers in the strip between the iron and copper belts, as for red. A long-handed inserter on the iron side lifts the inserter assembler's output over the iron belt onto a feed belt laid right beside it. On the feed belt's far side, a gear assembler and a belt assembler take iron through long-handed inserters that reach over the feed belt to the iron belt, and the belt assembler drops its belts onto the feed belt from that side. Inserters and belts then ride separate lanes, so neither can fill the belt and starve the other. Run the feed belt past the green assemblers and stand each one directly above a lab, with one inserter straight into it, so green never shares a belt or a lane with red. The block has no chest, so nothing needs filling by hand.

## Fluid ports

Offsets from the center for direction north; rotate (dx, dy) to (-dy, dx) per quarter turn clockwise. The pipe goes on the tile just outside the port.

| Machine | Inputs | Outputs |
|---|---|---|
| Refinery (5x5) | box 1 (-1, +2), box 2 (+1, +2); pipe tiles (x - 1, y + 3), (x + 1, y + 3) | box 1 (-2, -2), box 2 (0, -2), box 3 (+2, -2); pipe tiles (x - 2, y - 3), (x, y - 3), (x + 2, y - 3) |
| Chemical plant (3x3) | (-1, -1), (+1, -1); pipe tiles (x - 1, y - 2), (x + 1, y - 2) | (-1, +1), (+1, +1); pipe tiles (x - 1, y + 2), (x + 1, y + 2) |
| Pumpjack (3x3) | | (+1, -1); pipe tile (x + 1, y - 2) |
| AM2 with a fluid recipe | (0, -1); pipe tile (x, y - 2) | (0, +1) |

Basic oil: crude into input box 2, petroleum out of output box 3. Advanced oil: water into box 1, crude into box 2; heavy, light and petroleum out of boxes 1, 2 and 3. Chemical plants take water on input 1 and the oil on input 2 for `sulfur`, `heavy-oil-cracking` and `light-oil-cracking`, and a single-fluid recipe (`plastic-bar`, `lubricant`, solid fuel) on either input (read from the game on 2.1.24; seed-1.md's "Blue block" lists every port). Keep every header one tile away from ports it must not touch, so a later recipe switch can't mix fluids. After `fac recipe`, inspect: `status` must not be `fluid_ingredient_shortage`.

## Two basic refineries and a plastic plant

On seed 1, build seed-1.md's "Oil: field, crude line, refineries by the lake" instead of this block. That site is the one the blue block's plastic and sulfur chests are measured against, and it includes the sulfur plant chemical science needs. This block is the port pattern for a map without those coordinates: plastic only, so add a sulfur plant on the same petroleum header (water on input 1, petroleum on input 2; ports in the table above) before you build blue.

| Entity | Position | Direction |
|---|---|---|
| oil-refinery (R1, R2) | (0.5, 0.5), (5.5, 0.5) | north, recipe `basic-oil-processing` |
| crude header pipes | y = 4.5 for x = 1.5 .. 6.5, plus stubs (1.5, 3.5), (6.5, 3.5) | fed from the pumpjacks |
| petroleum header pipes | y = -3.5 for x = 2.5 .. 7.5, plus stubs (2.5, -2.5), (7.5, -2.5), (5.5, -4.5) | |
| chemical-plant | (4.5, -6.5) | south, recipe `plastic-bar` |
| fast-inserter, coal in | (6.5, -6.5) | east, from a coal chest at (7.5, -6.5) |
| fast-inserter, plastic out | (4.5, -8.5) | south, into a chest at (4.5, -9.5) |
| small-electric-pole | (3.5, 3.5), (8.5, -1.5), (6.5, -8.5) | |

40 crude/s (400% of pumpjack yield) in, 18 petroleum/s, about 1.8 plastic/s with fast inserters (about 0.86/s with yellow ones, which move 0.86 items/s each). Power about 1.4 MW (1.05 MW plus 4 or more pumpjacks), within one boiler's 1.8 MW. Use pipe-to-ground pairs on the long run from the pumpjacks.

## Inserter habits

- An inserter takes only what its target uses and tops a machine up to about 2 crafts of input; chests fill completely. Extra input belongs in a chest.
- An inserter puts items on the far lane of a belt it faces across, so a row of inserters fills one lane (7.5/s). belts.md has every lane rule and tested patterns for sideloading, merging and splitting lanes.
- At least one boiler feeder must be a burner inserter, or a blackout never recovers.
