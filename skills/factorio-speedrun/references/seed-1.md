# Seed 1 map notes

Read this before your first move on seed 1, the speedrun's default seed. Everything here was measured in factobot test worlds of seed 1 on 2026-11-03 with the benchmark's own map settings, so it saves the walking and `fac map`/`fac observe` calls a first look would cost. On another seed none of it holds: scout with `fac map` and `fac observe --radius 32`.

Coordinates are map tiles, x east and y south, spawn at (0, 0). "Tested" means the exact placement was built in a seed 1 test world and `fac inspect` showed it working.

## What you see at tick 0

`fac map` already shows every patch below except the oil, which appears once you walk out toward it. You start at (0, 0) on red desert with 1 burner mining drill, 1 stone furnace, 8 iron plates and 1 wood. The nearest ore is 39 tiles away and the nearest tree 51; there are no cliffs within 160 tiles.

## Ore, water and oil

| Resource | Center | Nearest tile | Bounding box | Tiles | Amount |
|---|---|---|---|---|---|
| Iron ore | (-55, -3) | (-38.5, -2.5), 39 tiles | (-71.5, -20.5) to (-38.5, 15.5) | 832 | 463k |
| Water (east lake) | (76, 2) | (55.5, -0.5), 56 tiles | (55.5, -31.5) to (98.5, 32.5) | 1,870 | |
| Coal | (35, 62) | (31.5, 50.5), 60 tiles | (26.5, 50.5) to (44.5, 71.5) | 278 | 191k |
| Stone | (-72, 16) | (-62.5, 11.5), 64 tiles | (-81.5, 6.5) to (-62.5, 25.5) | 263 | 251k |
| Copper ore | (-21, 87) | (-19.5, 74.5), 77 tiles | (-33.5, 74.5) to (-9.5, 98.5) | 384 | 296k |
| Copper ore (second) | (175, 21) | (170.5, 18.5), 172 tiles | | 80 | 107k |
| Stone (second) | (118, -185) | (112.5, -181.5) | | 154 | 286k |
| Coal (second) | (73, -219) | (67.5, -209.5), 220 tiles | | 397 | 1.12M |
| Uranium | (143, 76) | | | 33 | ignore |

The first iron, copper, coal and stone patches cover the whole run (it needs about 250k iron ore, 190k copper ore, 100k coal and 20k stone).

Patch edges, for lining up drills:

- Iron east edge (easternmost ore x per row): x -38.5 at y -5.5 to -2.5, -39.5 at y -6.5 and -1.5 to -0.5, -40.5 at y 0.5 to 2.5, -41.5 at y -7.5 and 3.5, -42.5 to -44.5 further out to y -14.5 and 10.5. West edge x -68.5 to -71.5.
- Copper north edge (northernmost ore y per column): y 74.5 for x -23.5 to -19.5, 75.5 for x -25.5 to -24.5 and -18.5.
- Coal north edge: y 50.5 for x 31.5 to 33.5, 51.5 for x 30.5 and 34.5 to 35.5, 52.5 to 53.5 for x 29.5 and 36.5 to 38.5.
- Stone east edge: x -62.5 for y 11.5 to 17.5.
- East lake west shore (first water x per row): 55.5 for y -4.5 to 0.5, 56.5 to 58.5 for y 1.5 to 11.5, 59.5 for y 12.5 to 19.5. The shore nearest the coal is at (61.5, 28.5).

### Crude oil

Nearest fields, yield = amount / 3,000 in percent (100% is 10 crude/s per pumpjack at first):

| Field center | Nearest well distance | Wells | Total yield | Wells (position: yield) |
|---|---|---|---|---|
| (278, -69) | 278 | 11 | 1,604% | (268.5, -73.5): 91, (271.5, -62.5): 75, (275.5, -62.5): 116, (274.5, -69.5): 146, (278.5, -64.5): 176, (275.5, -77.5): 119, (281.5, -61.5): 157, (279.5, -70.5): 211, (284.5, -64.5): 223, (281.5, -77.5): 173, (288.5, -76.5): 117 |
| (197, 285) | 338 | 7 | 996% | |
| (347, 62) | 346 | 5 | 674% | |
| (676, -109) | 668 | 11 | 1,943% | |

Use the (278, -69) field. Tested: one `fac walk 266,-70` from spawn at tick 0 arrives in 33 s (296 tiles), after which `fac map` lists the field, and a pumpjack places on the well at (268.5, -73.5). The run needs about 40 crude/s for blue and 70 to 110 later, so 4 to 6 of the richest wells are enough: (284.5, -64.5), (279.5, -70.5), (278.5, -64.5), (281.5, -77.5), (281.5, -61.5).

## Rocks (coal and stone)

Huge rocks give 24 to 50 coal plus 24 to 50 stone in 6 s; big rocks 20 stone in 4 s. They show in `fac observe`, never in `fac map`. Mine with `fac mine X,Y --wait`, standing within 2.7 tiles of the rock.

| Kind | Position | From spawn |
|---|---|---|
| Huge | (-1.06, -44.69) | 45 |
| Huge | (40.00, -33.63) | 52 |
| Huge | (57.56, 25.00) | 63 |
| Huge | (59.44, 38.13) | 71 (on the water pipe route to the coal power plant: mine it anyway) |
| Huge | (-67.75, -65.06) | 94 |
| Huge cluster, 30 tiles west of the iron patch | (-99.19, -5.56), (-101.31, -1.06), (-101.38, 4.44), (-103.56, -3.75), (-108.69, -3.63) | 99 to 109 |
| Big | (20.81, -23.69), (31.00, -27.38), (36.88, -34.00), (50.06, -31.06) | 32 to 59 |
| Big, by the iron patch | (-82.13, -19.69), (-84.88, -16.31), (-104.38, 5.63), (-104.88, -1.25) | 84 to 105 |
| Big, by the shore | (56.38, 27.19), (53.50, 34.13), (56.31, 31.31), (60.38, 36.00), (62.63, 33.63) | 63 to 71 |
| Big sand | (19.50, 39.19), (18.25, 40.75) | 44 |

In the west cluster one standing spot at about (-103, -1.5) reaches three rocks: (-101.31, -1.06), (-104.88, -1.25) and (-103.56, -3.75). A second spot at about (-102.5, 5) reaches (-101.38, 4.44) and (-104.38, 5.63). [Positions measured; the shared standing spots are inferred from the 2.7 reach.]

## Trees (wood for small poles)

One tree gives 4 wood, and 1 wood makes 2 small poles. Nearest groups:

| Group center | Trees | Nearest tree |
|---|---|---|
| (53, 23), by the east shore | 18 | (48.69, 17.25) |
| (46, 23) | 4 | (46.63, 20.44) |
| (55, 13) | 6 | (52.44, 15.56) |
| (24, 56), west of the coal | 24 | (25.56, 49.94) |
| (-8, 73) and (6, 72), by the copper | 17 and 18 | (-7.81, 65.75), (2.38, 65.19) |

There are no trees on or next to the iron patch.

## Fish (rocket payload)

Fish swim in the east lake near the west shore, for example around (58, 1), (62, 7), (63, -3) at map creation. They move, so look for entities of type `fish` in `fac observe` while you stand at the shore, then mine one (5 raw fish) with the command in SKILL.md. Do it while building the first power plant.

## Tested placements

Burner iron, two columns on the east edge (12 pairs, all working):

- Drills at (-42, y) facing east into stone furnaces at (-40, y), for y = -6, -4, -2, 0, 2, 4.
- Drills at (-46, y) facing east into stone furnaces at (-44, y), same y.
- Standing at about (-37, -1), just off the ore, puts all 24 entities in build and interact reach.

Burner copper on the north edge (3 pairs): drills at (-24, 76), (-22, 76), (-20, 76) facing north into furnaces at (-24, 74), (-22, 74), (-20, 74).

Coal into chests (4 drills, each nets about 13 coal/min): burner drill at (32, 52) facing north into a wooden chest at (31.5, 50.5); burner drills at (42, 62), (42, 64), (42, 66) facing east into wooden chests at (43.5, 61.5), (43.5, 63.5), (43.5, 65.5). None of them is in the way of the three coal-fed power cells below, but the three east drills and their chests stand where the optional fourth cell's engines go. Put any further coal drills outside x 28 to 44, y 53 to 69: a test run added six at (38, 60) to (38, 70) and couldn't build the third power cell until it picked them up at 47:34.

Electric coal drills into chests, for the furnace coal once power reaches the patch (built in a test run, all four working): drills at (30.5, 51.5), (33.5, 51.5), (36.5, 51.5), (39.5, 51.5) facing north into iron chests at (x, 49.5), small poles at (32.5, 49.5) and (38.5, 49.5). Mine the tree at (33.88, 49.75) first. Together 2 coal/s, enough for about 90 stone furnaces.

First power at the east shore (water to the east): offshore pump (54.5, -0.5) facing east, boiler (52.5, -1) facing north, steam engines (52.5, -4.5) and (52.5, -9.5) facing north, burner inserter (52.5, 0.5) facing south, wooden chest of coal (52.5, 1.5), small pole (50.5, -7.5), lab (47.5, -7.5). Put 1 coal into the burner inserter and the rest in the chest.

First assembler-made red pack beside that lab, the fallback when the pole line to the base isn't up yet (the milestone now goes in the base strip, below): small pole (45.5, -9.5), assembling machine 1 (47.5, -11.5) with `fac recipe 47.5,-11.5 automation-science-pack`, inserter (47.5, -9.5) facing north into the lab. Hand-insert copper plates and gears into the assembler. Tested: the lab started researching with the assembler's first pack, which is the red milestone.

Coal-fed power on the coal patch (3 cells, 5.4 MW, no coal handling ever): each cell is an electric drill dropping coal straight into its boiler. For cell x = 30.5, 34.5, 38.5:

- electric mining drill (x, 55.5) facing south;
- boiler (x, 58) facing south;
- steam engines (x, 61.5) and (x, 66.5) facing south.

Between cells, at x = 32.5 and 36.5: a pipe at (x, 57.5) joining the boilers, and small poles at (x, 55.5), (x, 61.5), (x, 66.5). Water comes from a second offshore pump at (60.5, 27.5) facing east:

- pipe (59.5, 27.5);
- pipe-to-ground pairs going south: (59.5, 28.5) north with (59.5, 38.5) south; (59.5, 39.5) north with (59.5, 49.5) south; (59.5, 50.5) north with (59.5, 56.5) south;
- pipe (59.5, 57.5);
- pipe-to-ground pairs going west: (58.5, 57.5) east with (48.5, 57.5) west; (47.5, 57.5) east with (40.5, 57.5) west, which joins the east boiler.

Mine three things on that route first: the trees at (59.63, 27.88) and (59.19, 29.25) and the huge rock at (59.44, 38.13). Start the cells with 5 coal in each boiler; the drills keep them full from then on (tested: 28 coal in each boiler after a minute). Connect a pole chain from this block to the rest of the grid. A fourth cell fits at x = 42.5 (built in a test run, boiler working; not checked that its drill keeps it fuelled) once you pick up the opening's three burner drills at (42, 62), (42, 64), (42, 66) and their chests, which its engines overlap: pipe (40.5, 57.5) joins it to the third, and the water then enters through a pipe-to-ground at (44.5, 57.5) facing west, paired with (47.5, 57.5). x = 26.5 has trees and no coal under the drill. Place the drills, boilers, pipes, first engines and the poles at y 55.5 and 61.5 standing at about (34.5, 53), north of the block, and the engines and poles at y 66.5 standing at about (34.5, 71), south of it [standing spots from the reach rule]. A test run walked to (36, 62), between the engines, placed the last engine and was closed in.

## Base layout (tested in a seed 1 world)

Built entity by entity with fac in a fresh seed 1 world on 2026-11-03, with the items given and power from a test source: every drill showed `drops_into` its furnace and `working`, iron and copper plates reached the belt ends at x -0.5, two red cells filled four labs, and the labs researched `electric-mining-drill`. Not yet played in a run. Coordinates use x = 3k + 0.5 for the cell number k.

The idea: both smelting blocks put plates on belts. The iron belt runs east along y -4.5, the copper belt east along y 1.5, and everything that makes science stands in the strip between them, taking iron through inserters at y -3.5 facing north and copper through inserters at y 0.5 facing south. Labs stand north of the iron belt.

**Iron block**, 19 cells, about 5.9 plates/s on both lanes, 1.7 MW:

- north row, k = -23 to -15: electric drill (x, -9.5) facing south, stone furnace (x + 0.5, -7), inserter (x, -5.5) facing north;
- south row, k = -23 to -14: electric drill (x, 0.5) facing north, stone furnace (x + 0.5, -2), inserter (x, -3.5) facing south;
- small poles at (x + 2, -6.5) and (x + 2, -2.5) for k = -23, -21, -19, -17, -15, that is x + 2 = -66.5, -60.5, -54.5, -48.5, -42.5;
- belt: from (-66, -2.5), `fac place transport-belt -68.5,-4.5 --to -0.5,-4.5 --wait` (69 belts in one call).

Stand at (-66, -12.5), (-57, -12.5) and (-48, -12.5) for three north cells each, west to east, and at (-66, 3.5), (-57, 3.5), (-48, 3.5) and (-42, 3.5) for the south row; every placement and a 50-coal insert into each furnace worked from there. The block can't be walked through: from the north side to the south side is about 50 tiles around.

The opening's burner columns stand at x -47 to -39, y -7 to 5. Cells with k up to -17 miss them, so build those first. The belt needs the burner pairs at y = -4 gone (drills (-46, -4) and (-42, -4), furnaces (-44, -4) and (-40, -4)), and cells k = -16 to -14 need all of the burners gone.

**Copper block**, 15 cells across the middle of the patch (its north tip is only 4 drills wide), about 4.7 plates/s:

- north row, k = -10 to -4: drill (x, 84.5) facing south, furnace (x + 0.5, 87), inserter (x, 88.5) facing north, poles (x + 2, 87.5) for k = -10, -8, -6, -4;
- south row, k = -11 to -4: drill (x, 94.5) facing north, furnace (x + 0.5, 92), inserter (x, 90.5) facing south, poles (x + 2, 91.5) for k = -11, -9, -7, -5;
- standing spots (-27, 81.5), (-18, 81.5), (-12, 81.5) for the north row and (-29, 97.5), (-20, 97.5), (-12, 97.5) for the south row.

The copper belt to the base is three lines, with a walk to each line's start before placing it: mine the big sand rock at (-33.62, 89.56), then `fac place transport-belt -11.5,89.5 --to -35.5,89.5`, `fac place transport-belt -36.5,89.5 --to -36.5,2.5` (88 belts; x -35.5 and -37.5 have trees at y 54 to 56, x -36.5 is clear) and `fac place transport-belt -36.5,1.5 --to -0.5,1.5`. The corners turn by themselves.

**Power**: from the shore block's pole, `fac place small-electric-pole 49.5,-11.5 --to -36.5,-11.5 --spacing 7` (14 poles, the line is clear), and `fac place small-electric-pole -35.5,3.5 --to -35.5,87.5 --spacing 7` (13 poles, clear) toward the copper. The iron block's west cells join the shore line through a pole at (-43.5, -11.5) (tested: with the opening's burner columns still standing, which block the block's poles at x -42.5, the poles at x -66.5 to -48.5 were on the line's network with it and on their own without it; a pole at (-39.5, -8.5) alone did not join them). The test powered the blocks from a test source, so three joins are derived from the 7.5-tile wire reach, not tested: the copper line's last pole to the copper pole at (-30.5, 91.5), and poles at (-39.5, -8.5) and (-37.5, -1.5) joining both lines to the iron block once its poles at x -42.5 stand. The lab poles at y -8.5 reach the shore line's pole at (-27.5, -11.5). Keep the shore line at y -11.5: a line at y -7.5, as a test run built, runs through the lab row.

**Red cells and labs** in the strip:

- gear assembler (-30.5, -1.5) with `iron-gear-wheel`, inserter (-30.5, -3.5) facing north for its iron;
- inserter (-28.5, -1.5) facing west, gears into the red assembler;
- red assembler (-26.5, -1.5) with `automation-science-pack`, inserter (-26.5, 0.5) facing south for its copper;
- long-handed inserter (-26.5, -3.5) facing south: it reaches over the iron belt and drops red packs into the lab at (-26.5, -6.5);
- small poles (-28.5, -3.5) and (-24.5, 0.5);
- a second cell 8 tiles east: the same with every x + 8;
- labs (-26.5, -6.5), (-22.5, -6.5), (-18.5, -6.5), (-14.5, -6.5), inserters facing west between them at (-24.5, -6.5), (-20.5, -6.5), (-16.5, -6.5), and small poles at (-24.5, -8.5), (-20.5, -8.5), (-16.5, -8.5);
- labs five and six, placed in a run and fed through the chain: lab (-10.5, -6.5) with inserter (-12.5, -6.5) facing west and small pole (-12.5, -8.5), then lab (-10.5, -10.5) with inserter (-10.5, -8.5) facing south. Six labs ran 12 units/min of each pack on 30 s technologies, a third below what the two AM2 red cells make. A lab at (-6.5, -6.5) would sit on the green block's feed belt at (-5.5, -5.5), and one at (-6.5, -10.5) on the shore line's pole at (-6.5, -11.5). The same run extended both belts to x 30.5 and placed six more labs along y -6.5 at x 6.5 to 26.5 with their own red and green assemblers (52:54 to 57:38); they had not run by 60:00. Build labs five to sixteen from "Lab row and oil" below instead: it puts lab six one tile further north, at (-10.5, -11.5), so the chain can reach over the feed belt.

Stand at (-24, 3.5) for the strip and (-22, -10.5) for the labs, the latter only until the green assemblers go in, since one of them then stands there; walking between the two crosses the strip. Each red assembler makes 0.1 packs/s, and one gear assembler makes 1 gear/s.

**The first cell as the red milestone** (derived from the tested cell; a test run built exactly this and reached the milestone at 10:15, 41 s after `automation`, another built its own chest-fed cell and got there at 10:26, and a third built this cell without the gear assembler and got there at 11:20): once the shore line along y -11.5 is up, place the first cell's gear assembler, gear inserter, red assembler and long-handed inserter (`automation` unlocks it), the poles (-28.5, -3.5) and (-24.5, -8.5), and the lab (-26.5, -6.5). Then `fac insert -30.5,-1.5 iron-plate 100` and `fac insert -26.5,-1.5 copper-plate 50`, and top them up on each pass until the belts arrive. Feed the gear assembler plates, not gears you crafted: the red assembler took only 26 of 50 gears, the craft queue spends carried gears on drills first, and the run that hand-fed gears found them "depleted but already used in crafting" (20:05) while its labs got no red from 18:00 to 26:00. The cell's belt inserters take over from then on, so nothing has to be moved; a test run tore its milestone cell and labs down at 29:35 to rebuild them on its belt.

**Green block and steel** (tested in a seed 1 world on 2026-11-03): built with fac from the standing spots below on top of the tested base layout above, fed only by its iron and copper belts, with no chest anywhere. After a few game-minutes all four green assemblers showed `working`, green packs reached all four labs, and the block made 19.7 green/min (0.33/s) with four AM1 green assemblers, then 29.3/min (0.49/s) after the four were swapped for AM2; the recipe's maximum is 20 and 30. Those rates were measured with extra red packs in the labs and lab speed raised, so that green alone set the pace. With only the two red cells, the labs used 13.3 red and 13.3 green per minute and the green assemblers waited for space: red then sets the rate, 12/min from two AM1 red assemblers [about 18/min with AM2, from the recipe, not run]. Swap the red assemblers to AM2 once `automation-2` is in. The steel row made 14.7 steel/min alongside, upstream of the science, and nothing downstream went short of iron.

How it works: the strip east of the second red cell makes cable, circuits, inserters and gears from the two belts. A long-handed inserter lifts the inserters over the iron belt onto a feed belt laid along y -5.5. North of the feed belt a gear assembler and a belt assembler take iron through long-handed inserters that reach over the feed belt to the iron belt, and the belt assembler drops belts onto the feed belt from the north. An inserter drops onto the far lane, so inserters ride the north lane and belts the south lane, and neither can block the other. The feed belt runs east, north along x 3.5 and back west along y -13.5, past four green assemblers that stand directly above the four labs, each putting its packs straight into the lab below. Red keeps its long-handed inserters from the south and the lab chain, so green never takes red's space. It needs `logistic-science-pack` and `automation` (long-handed inserters), and items for 10 assemblers, 23 inserters, 3 long-handed inserters, 50 belts, 6 small poles and 4 stone furnaces.

Stand at (-8, 3.5), south of the copper belt, for the strip:

- assembler (-14.5, -1.5) with `copper-cable`, inserter (-14.5, 0.5) facing south for its copper;
- inserters (-12.5, -2.5) and (-12.5, -0.5) facing west, cable into the circuit assembler (two, since one inserter moves only about 0.83 items/s), and a small pole (-12.5, -1.5);
- assembler (-10.5, -1.5) with `electronic-circuit`, inserter (-10.5, -3.5) facing north for its iron;
- inserter (-8.5, -1.5) facing west, circuits on, and a small pole (-8.5, -3.5);
- assembler (-6.5, -1.5) with `inserter`, inserter (-7.5, -3.5) facing north for its iron, long-handed inserter (-5.5, -3.5) facing south, which drops its inserters over the iron belt onto the feed belt;
- inserter (-4.5, -1.5) facing east, gears into the inserter assembler, and a small pole (-4.5, -3.5);
- assembler (-2.5, -1.5) with `iron-gear-wheel`, inserters (-3.5, -3.5) and (-2.5, -3.5) facing north for its iron.

Stand at (-2, -12.5) for the north row and the feed belt:

- `fac place transport-belt 0.5,-4.5 --to 2.5,-4.5`, the iron belt 3 tiles longer;
- assembler (-2.5, -8.5) with `iron-gear-wheel`, long-handed inserter (-2.5, -6.5) facing south for its iron;
- inserter (-0.5, -8.5) facing west, gears into the belt assembler;
- assembler (1.5, -8.5) with `transport-belt`, long-handed inserter (1.5, -6.5) facing south for its iron, inserter (0.5, -6.5) facing north, which drops its belts onto the feed belt, and a small pole (-0.5, -6.5);
- the feed belt: `fac place transport-belt -5.5,-5.5 --to 2.5,-5.5`, then `fac place transport-belt 3.5,-5.5 --to 3.5,-12.5`, then `fac place transport-belt 3.5,-13.5 --to -25.5,-13.5` (30 belts; you walk west along it). The corners turn by themselves.

Then `fac walk -20.5,-15.5` before placing the green assemblers: the last belt line can leave you standing where one goes. From there, for x = -25.5, -22.5, -18.5, -15.5:

- assembler (x, -10.5) with `logistic-science-pack`;
- inserter (x, -12.5) facing north, from the feed belt;
- inserter (x, -8.5) facing north, packs into the lab below.

The green assemblers need no poles of their own: the shore line's poles at y -11.5 and the lab poles at y -8.5 power them, which is one more reason to run the shore line along y -11.5. The two western ones touch; that is intended.

Steel, standing at (-34, -13.5): stone furnaces (-37, -7), (-35, -7), (-33, -7), (-31, -7) with 50 coal each, inserters (-36.5, -5.5), (-34.5, -5.5), (-32.5, -5.5), (-30.5, -5.5) facing south for their iron, small poles (-35.5, -5.5) and (-31.5, -5.5). Take the steel straight from the furnaces (`fac take -37,-7`); each holds 100. Steel furnaces after `advanced-material-processing` fit the same spots and make twice as much from twice the iron [not run].

All four standing spots reached each other with `fac walk` in the test (strip, north row, greens, steel and back). Build all four green assemblers at once: a test run that ran on one green assembler from 28:03 to 44:00 got 0.08 green/s, and `engine` took 16 minutes. Never drop gears or circuits onto the iron or copper belt: the smelting rows fill both lanes with plates, and a run that designed its own strip that way lost 42:32 to 48:24 to the jam and its fixes.

**Mall**, placed in a run at 51:01 with AM2 (AM1 fits the same spots), its circuits flowing by 51:46. Stand at (-31, 14), south of the copper belt's corner: cable assembler (-33.5, 4.5) with inserter (-35.5, 4.5) facing west for copper off the north-south copper belt; circuit assembler (-29.5, 4.5) with inserters (-31.5, 3.5) and (-31.5, 5.5) facing west for its cable; iron chest (-29.5, 7.5) with inserter (-29.5, 6.5) facing south into the circuit assembler; inserter (-27.5, 4.5) facing west into an output chest (-26.5, 4.5); gear assembler (-29.5, 10.5) with inserter (-29.5, 8.5) facing north from the same iron chest and inserter (-27.5, 10.5) facing west into an output chest (-26.5, 10.5); small poles (-31.5, 4.5), (-27.5, 6.5) and (-27.5, 12.5). Fill the iron chest with plates by hand (the run put in 1,600) and take circuits and gears from the two output chests before you queue drills, inserters or labs.

## Recommended plan for seed 1

- **Base:** the open desert directly east of the iron patch, x -38 to 0, y -25 to 25, clear of trees, rocks and water; the tested layout is above, and its green block reaches x 3.5, which is clear too. Every assembler and lab after the first lab goes here, the milestone cell included, not at the shore: a test run that built its science next to the milestone lab at (47.5, -7.5) carried every plate 90 to 100 tiles by hand and spent a quarter of its first hour on collect-and-carry turns, and a second run that built at the base but ended its rows in chests spent the same quarter carrying.
- **Opening fuel:** the huge rock at (-1.06, -44.69) on the way to the iron, then the west cluster after the first burner pair is running. Together that is about 220 coal and 260 stone for about 10 commands.
- **Copper:** the copper block and belt above, right after the iron block and its belt run (opening.md). Pick the burner copper pairs up when the block runs.
- **Power:** the tested shore block at (54.5, -0.5) for the first lab, with the pole line above to the base (chop wood at (48.69, 17.25)). When load passes about 1.5 MW, build the coal-fed block on the coal patch and tie it in.
- **Oil:** the tested site in "Lab row and oil" below: five pumpjacks on the (278, -69) field, crude by pipe-to-ground west along y -67.5 and south along x 57.5 to two refineries on the lake's north-west shore at x 46 to 57, y -25 to -20, power out to the field by big poles after `electric-energy-distribution-1`. Plastic and sulfur end in chests at (44.5, -12.5) and (54.5, -11.5), beside the shore power block. Run the live check at the end of that section before queueing chemical science: a pumpjack with no power never fires `oil-processing`.
- **Blue:** the tested block in "Blue block" below, east of the green block, once `chemical-science-pack` is in: 0.24 blue/s from the base belts, with plastic and sulfur carried from the oil site's chests to two chests at the refill spot (7, -3).

## Lab row and oil

Both were built entity by entity with fac in seed 1 test worlds on 2026-11-03, from the standing spots given (the test moved the body between spots without walking, so the walks are untested; every placement went through fac's reach check), with the items given and power from a test source. "Facing" for an inserter is the side it picks up from.

### Lab row: 16 labs on one chain

All 16 labs form one chain: red still enters labs one and three from the red cells, green labs one to four from the green assemblers, and everything else enters lab one from the west. Inserters pass packs from lab to lab, east along y -6.5 to lab five, north into lab six, over the feed belt into lab seven at (-10.5, -16.5), and from there west and east along y -16.5 and north into one more lab. A pack that enters lab one reaches all 16; one put into a later lab never reaches the labs before it, so blue, purple and yellow must come in at lab one too.

1. Spine: once `fast-inserter` is researched, swap the three inserters between labs one to four, (-24.5, -6.5), (-20.5, -6.5) and (-16.5, -6.5), for fast inserters facing west (`fac mine X,-6.5`, then `fac place fast-inserter X,-6.5 --direction west`). Stand at (-22.5, 2.6), south of the copper belt, for the first two and at (-14.5, 2.6) for the third. With basic inserters there, the 16 labs all ran at lab speed 1 on red and green, but at lab speed 1.5 only 11 to 13 of 16 worked, short of red after lab three: a basic inserter moves about 0.83 packs/s.
2. Entry for the other packs, standing at (-30, -9.5): a belt end or an iron chest at (-29.5, -6.5), fast inserter (-28.5, -6.5) facing west into lab one, small pole (-28.5, -7.5). Keep x -30 to -29 free from y -30 down to -6 for a belt coming down to it.
3. Labs five and six, standing at (-7.5, -9.5): lab (-10.5, -6.5), fast inserter (-12.5, -6.5) facing west, small pole (-12.5, -8.5); lab six at (-10.5, -11.5) with long-handed inserters (-11.5, -8.5), (-10.5, -8.5) and (-9.5, -8.5) facing south. Lab six at T6's (-10.5, -10.5) can't pass packs over the feed belt; if it stands there, pick it and its inserter (-10.5, -8.5) up.
4. Over the feed belt, standing at (-10.5, -20.5): long-handed inserters (-11.5, -14.5), (-10.5, -14.5) and (-9.5, -14.5) facing south, lab seven (-10.5, -16.5), small poles (-12.5, -14.5) and (-8.5, -14.5). Three long-handed inserters side by side, because one moves only about 1.2 packs/s and these carry the packs for ten or eleven labs.
5. From the same spot: labs (-14.5, -16.5) and (-18.5, -16.5) with fast inserters (-12.5, -16.5) and (-16.5, -16.5) facing east; labs (-6.5, -16.5) and (-2.5, -16.5) with fast inserters (-8.5, -16.5) and (-4.5, -16.5) facing west; small poles (-16.5, -14.5) and (-4.5, -14.5).
6. Standing at (-22.5, -20.5): labs (-22.5, -16.5) and (-26.5, -16.5), fast inserters (-20.5, -16.5) and (-24.5, -16.5) facing east, small poles (-20.5, -14.5) and (-24.5, -14.5).
7. Standing at (1.5, -20.5): labs (1.5, -16.5) and (5.5, -16.5), fast inserters (-0.5, -16.5) and (3.5, -16.5) facing west, small poles (-0.5, -14.5) and (3.5, -14.5).
8. Standing at (-6, -21): lab (-10.5, -20.5), fast inserter (-10.5, -18.5) facing south, small pole (-8.5, -18.5).

That is 12 labs, 14 fast inserters, 6 long-handed inserters and 11 small poles on top of the base layout. The row covers x -28 to 7, y -22 to -14, all of it north of the feed belt; the blue block keeps x 8 and east.

Measured, with packs topped up in labs one and three every 10 s so that supply wasn't the limit: all 16 labs `working` in every 10 s sample for 3 game-minutes, using 32.0 red and 32.0 green a minute at lab speed 1 on a 30 s technology (`logistics-2`), the most 16 labs can use. At lab speed 1.5 (what the research speed technologies give) on a red, green and blue 30 s technology (`advanced-material-processing-2`), with blue only in the entry chest, all 16 again worked in every sample and used 48.0 of each pack a minute, again the maximum.

Supply is the limit, not the chain: 16 labs on 30 s technologies need 32 red and 32 green a minute, and the base's two red cells make 12 a minute with AM1 or 18 with AM2, the four green assemblers 20 or 30. With only the base making packs (two AM1 red cells), the 16 labs used 12.5 of each a minute and most of them waited. Extra red cells are not part of this test; until they exist, put red into the entry chest. [INFERENCE] With all five packs at lab speed 1.5, the inserter from lab one to lab two would carry at least 2.25 packs/s of blue, purple and yellow for the 15 labs after it, at the limit of a fast inserter's 2.3, so purple and yellow on 16 labs likely need a second entry or a belt-fed row (untested).

### Oil: field, crude line, refineries by the lake

Five pumpjacks on the best wells feed one crude line underground to two refineries on the lake's north-west shore, just north of the shore power block; a chemical plant makes plastic and one makes sulfur with water from its own offshore pump. Power comes from the base grid through the shore pole line and big poles.

**Field**, standing at (283, -71); first mine the tree at (278.1, -63.9) from about (279.5, -62.2), it stands on a pumpjack's spot:

- pumpjacks (284.5, -64.5), (278.5, -64.5) and (281.5, -61.5) facing north, (279.5, -70.5) and (281.5, -77.5) facing south (a pumpjack facing north outputs at x + 1, y - 2; facing south at x - 1, y + 2);
- pipes (285.5, -66.5), (279.5, -66.5), (282.5, -63.5) to (282.5, -66.5) and (278.5, -68.5), and the collector `fac place pipe 285.5,-67.5 --to 278.5,-67.5`;
- pipe-to-ground (280.5, -75.5) facing north with (280.5, -68.5) facing south, under the pumpjack at (279.5, -70.5);
- small poles (280.5, -64.5), (281.5, -68.5), (286.5, -67.5) and (283.5, -74.5), and a big pole at (276, -64).

**Crude line**, 20 pipe-to-ground pairs west along y -67.5: for k = 0 to 19 one facing east at x = 277.5 - 11k and its partner facing west at x = 267.5 - 11k (277.5 with 267.5, 266.5 with 256.5, and so on to 68.5 with 58.5), each pair placed standing at (x - 5, -70) of the east one. Trees block three ends: (255.69, -66.94) at x 255.5, (157.88, -67.37) at x 157.5, and (114.25, -67.5) at x 113.5; the rejection names them, mine and place again. Then a pipe at (57.5, -67.5) and four pairs south along x 57.5, each facing north then south: (57.5, -66.5) with (57.5, -56.5), (57.5, -55.5) with (57.5, -45.5), (57.5, -44.5) with (57.5, -34.5), and (57.5, -33.5) with (57.5, -27.5), standing at (55, midpoint).

**Refineries**, standing at (51, -29.5): `fac place pipe 57.5,-26.5 --to 47.5,-26.5`, pipes (53.5, -25.5) and (47.5, -25.5), oil refineries (54.5, -22.5) and (48.5, -22.5) facing south with `fac recipe X,Y basic-oil-processing`, small pole (57.5, -22.5). A refinery facing south takes crude at x - 1, y - 3 and puts basic processing's petroleum out at x - 2, y + 3. A first build piped x + 2, y + 3 (an unused output) and both refineries stopped `full_output` with 135 petroleum inside; `fac inspect` on the refinery lists the pipes it joins in `pipes_to`.

**Chemical plants**, standing at (50, -16):

- petroleum: pipes (52.5, -19.5) and (46.5, -19.5), `fac place pipe 57.5,-18.5 --to 44.5,-18.5`, pipes (57.5, -17.5) to (57.5, -13.5), (56.5, -13.5) and (44.5, -17.5), small pole (51.5, -19.5);
- sulfur: chemical plant (54.5, -14.5) facing east with `sulfur` (water goes in at x + 2, y - 1, petroleum at x + 2, y + 1); offshore pump (59.5, -15.5) facing east; pipe-to-ground (58.5, -15.5) facing east with (56.5, -15.5) facing west, so the water passes under the petroleum pipe; inserter (54.5, -12.5) facing north into an iron chest at (54.5, -11.5); small pole (52.5, -13.5);
- plastic: chemical plant (45.5, -15.5) facing north with `plastic-bar` (it took petroleum through the pipe at (44.5, -17.5)); iron chest of coal (42.5, -15.5) with inserter (43.5, -15.5) facing west; inserter (44.5, -13.5) facing north into an iron chest at (44.5, -12.5); small pole (45.5, -13.5).

**Big poles**, standing at (59, -19.5) once `electric-energy-distribution-1` is done: `fac place big-electric-pole 59,-22 --to 59,-64 --spacing 30` (poles at y -22, -52 and -64), then `fac place big-electric-pole 59,-64 --to 276,-64 --spacing 30` (x 89 to 269 every 30, then 276, already there). The second line stops at (179, -64) on the trees at (178.19, -64.81) and (179.94, -65.38): mine both and start the line again from 179,-64. The small pole (57.5, -22.5) joins the big poles to the site, and (52.5, -13.5) and (45.5, -13.5) join it to the shore line's pole at (49.5, -11.5).

All of it: 5 pumpjacks, 2 oil refineries, 2 chemical plants, 1 offshore pump, 52 pipe-to-ground, 52 pipes, 11 big and 8 small poles, 3 inserters and 3 iron chests.

Measured over 3 game-minutes after the first minute: every pumpjack `working` or waiting for space in a full pipe, 83 crude/s pumped while the line filled (the five wells are rated 94), both refineries `working` on 40 crude/s, 18 petroleum/s made and used, 42.7 plastic/min (0.71/s), 43.3 sulfur/min (0.72/s), 10.8 water/s and 0.36 coal/s. Both chemical plants showed `fluid_ingredient_shortage` part of the time, sharing the 18 petroleum/s. The site draws about 1.3 MW.

Live check before you walk away. `fac inspect` reaches 32 tiles, so the field and the lake are separate looks. From (283, -71), `fac inspect 284.5,-64.5` (each of the five jacks is within 32 tiles of that spot): `working`, with `crude-oil` in `fluids`. `not_plugged_in_electric_network` means the big-pole line is not on the shore grid yet; `no_power` means it is, but the grid makes too little (engines without steam or boilers out of coal; troubleshooting.md); a grid with too few engines for the load shows `low_power` instead. Either way `oil-processing` stays locked. Queue Q4 only after `fac research oil-processing --show` says researched. From (50, -16), inspect the refineries (54.5, -22.5) and (48.5, -22.5) and the plants (45.5, -15.5) and (54.5, -14.5). Fix `no_power`, `full_output`, `fluid_ingredient_shortage` and `item_ingredient_shortage`. `full_output` on a refinery is the unused port at x + 2, y + 3; petroleum leaves at x - 2, y + 3. `fluid_ingredient_shortage` that never clears is a missing crude, petroleum or water feed; part of the time on both plants is the shared petroleum measured above. Plastic with no coal shows `item_ingredient_shortage` on the plant fed from the chest at (42.5, -15.5). The chests (44.5, -12.5) and (54.5, -11.5) then hold the plastic and sulfur the blue block carries to (7, -3).

Where the products end up: the plastic chest (44.5, -12.5) and the sulfur chest (54.5, -11.5) are 5 to 10 tiles from the shore power block, about 41 tiles east of the green block's east edge at x 3.5 and about 55 from the lab row's middle. Blue at 0.25/s needs 0.75 plastic/s and 0.125 sulfur/s; the coal chest needs about 0.36 coal/s at this rate, so 1,600 coal (a full iron chest) lasts about 75 minutes, carried from the electric coal drills' chests at y 49.5, about 65 tiles south.

Not tested: a belt from these chests to the blue block; walking between the standing spots and the long walk out (about 35 s each way); this site on the real grid instead of the test source (it adds about 1.3 MW); a third refinery at (42.5, -22.5) facing south, with the crude pipe extended to (41.5, -26.5), a drop pipe at (41.5, -25.5), a pipe at its petroleum port (40.5, -19.5) and the petroleum pipe along y -18.5 extended west to x 40.5; advanced oil processing, cracking and sulfuric acid (a refinery facing south takes water at x + 1, y - 3, the tile just south of the crude pipe along y -26.5, so water there needs its own pipe-to-ground); stopping the sulfur plant once its chest holds enough, so plastic gets all the petroleum [INFERENCE: picking up its output inserter (54.5, -12.5) stops it once the plant's output fills].

## Blue block

Built entity by entity with fac in a seed 1 test world on 2026-11-03, on top of the tested base layout (iron and copper blocks, two red cells on AM2, the green block on AM2, labs one to four) and fed only by the base's iron and copper belts. Plastic and sulfur came from two chests filled by hand, since that world had no oil site; in a run they come from the chests at the oil site in "Lab row and oil" above. The test moved the body between standing spots without walking and placed every entity through fac's reach check; afterwards one `fac walk` tour went through all the standing spots below and back, and both supply chests took an `insert` from the refill spot. "Facing" for an inserter is the side it picks up from, as `fac place --direction` takes it. Needs `automation-2`, `engine`, `advanced-circuit` and `chemical-science-pack`; no fast inserters.

Measured after 8 game-minutes of warm-up, over 5 game-minutes: every blue, engine and advanced circuit assembler `working`, 14.4 blue packs/min made (0.24/s) and 14.0/min used by the labs, with red and green made at 14.0 and 13.8/min alongside from the base's own cells. The recipe's maximum for four AM2 is 15/min. The base iron belt is then the limit: it ran empty between x 20 and 28 and the circuit assembler waited for iron. With the iron block's 19 stone furnaces swapped for steel furnaces (done with Lua, as if after `advanced-material-processing`), the block made 15.2/min, the labs used 14.8/min and the iron belt stayed full to its end. The labs ran with lab speed raised so that they were not the limit.

How it works: the strip between the iron belt (y -4.5) and the copper belt (y 1.5) east of x 8 makes cable, circuits and advanced circuits. Circuits and plastic ride the belt at y 2.5, one per lane, and long-handed inserters reach over the copper belt for them; each cable assembler feeds the advanced circuit assemblers on both sides directly. Advanced circuits go north over the iron belt onto the belt at y -5.5, which runs west and then north along x 16.5. North of the iron belt, four stone furnaces make steel and an assembler each makes gears and pipes, taking iron with long-handed inserters reaching over the y -5.5 belt; steel runs on one belt, gears and pipes on another (pipes join it from the side, so they take the other lane), both north along x 22.5 and 23.5. Four engine assemblers between those belts and x 16.5 drop engines onto the x 16.5 belt's other lane, and four blue assemblers west of it take engines and advanced circuits off it with long-handed inserters, sulfur from a belt along x 9.5, and put packs on a belt along x 15.5 that runs north, west along y -29.5 and south along x -29.5 to lab one's entry. Every belt that carries an ingredient ends inside the block, so nothing but blue packs leaves it.

Before you start, extend the base belts, walking to each line's start first (a line must start within reach): `fac place transport-belt 3.5,-4.5 --to 38.5,-4.5` from (3.5, -2.5), `fac place transport-belt 0.5,1.5 --to 33.5,1.5` from (0.5, 3.5), and the circuit and plastic belt `fac place transport-belt 12.5,2.5 --to 36.5,2.5` from (12.5, 4).

**Strip, west half**, standing at (16.5, 4.5):

- cable assembler (9.5, -1.5) with `copper-cable`, inserters (9.5, 0.5) and (10.5, 0.5) facing south for its copper;
- inserters (11.5, -2.5), (11.5, -1.5) and (11.5, -0.5) facing west, cable into the circuit assembler (three, since one inserter moves only about 0.83 items/s);
- circuit assembler (13.5, -1.5) with `electronic-circuit`, inserters (12.5, -3.5) and (13.5, -3.5) facing north for its iron, long-handed inserter (14.5, 0.5) facing north, which drops circuits on the belt at y 2.5;
- wooden chest (12.5, 4.5) for plastic, inserter (12.5, 3.5) facing south onto the same belt;
- advanced circuit assembler (17.5, -1.5) with `advanced-circuit`, long-handed inserters (16.5, 0.5) facing south (circuits and plastic in) and (17.5, -3.5) facing south (advanced circuits out, onto y -5.5);
- inserter (19.5, -1.5) facing east, cable assembler (21.5, -1.5) with `copper-cable` and inserter (21.5, 0.5) facing south, inserter (23.5, -1.5) facing west;
- small poles (11.5, -3.5), (11.5, 0.5), (11.5, 3.5), (15.5, -1.5), (19.5, 0.5), (23.5, 0.5).

**Strip, east half**, standing at (31, 4):

- advanced circuit assemblers (25.5, -1.5) and (29.5, -1.5), each with long-handed inserters at (x - 1, 0.5) and (x, -3.5) facing south as for the first;
- inserter (31.5, -1.5) facing east, cable assembler (33.5, -1.5) with inserter (33.5, 0.5) facing south, inserter (35.5, -1.5) facing west;
- advanced circuit assembler (37.5, -1.5), long-handed inserters (36.5, 0.5) and (37.5, -3.5) facing south;
- small poles (27.5, -1.5), (31.5, 0.5), (35.5, 0.5), (39.5, -1.5). Leave (27.5, -1.5)'s column otherwise empty: an inserter there would move advanced circuits between the two assemblers.

**Advanced circuit belt**: `fac place transport-belt 37.5,-5.5 --to 17.5,-5.5` from (38.5, -7), then `fac place transport-belt 16.5,-5.5 --to 16.5,-27.5` from (17.5, -7); the corner turns by itself.

**Rock**: stand at (22.5, -25.5) and `fac mine 20.81,-23.69 --wait` (a big rock, 20 stone) before laying the belts along x 22.5: it stands where engine assembler three goes. Mined from that spot before the belts it took 4 s; with the steel belt already laid along x 22.5, the same spot is on the belt and the mine job was still running 10 s later [INFERENCE: the belt carried the body away].

**Steel, gears and pipes**, standing at (31.5, -13.5):

- stone furnaces (25, -8), (27, -8), (29, -8), (31, -8) with 50 coal each; for each furnace at x, long-handed inserter (x - 0.5, -6.5) facing south for its iron and inserter (x - 0.5, -9.5) facing south, steel onto the belt at y -10.5. Four stone furnaces make 15 steel/min, one per blue pack; a stone furnace makes steel in 16 s, so two make only half. Two steel furnaces at (25, -8) and (27, -8) should do the same [not run];
- gear assembler (34.5, -8.5) with `iron-gear-wheel`, long-handed inserters (34.5, -6.5) facing south for its iron and (34.5, -10.5) facing south, gears onto the belt at y -12.5;
- pipe assembler (38.5, -8.5) with `pipe`, long-handed inserter (38.5, -6.5) facing south for its iron, inserter (37.5, -10.5) facing south onto a single belt (37.5, -11.5) facing north, which joins the y -12.5 belt from the side;
- small poles (25.5, -9.5), (29.5, -9.5), (25.5, -6.5), (29.5, -6.5), (36.5, -6.5), (36.5, -10.5);
- belts: `fac place transport-belt 30.5,-10.5 --to 23.5,-10.5` from (31, -12) and `fac place transport-belt 22.5,-10.5 --to 22.5,-27.5` from (21, -9.5) for steel; `fac place transport-belt 38.5,-12.5 --to 24.5,-12.5` from (39, -14) and `fac place transport-belt 23.5,-12.5 --to 23.5,-27.5` from (24.5, -13.5) for gears and pipes; then `fac place transport-belt 37.5,-11.5 --direction north` back at (31.5, -13.5). The steel belt must turn north west of the gear belt, as here, or the two cross.

**Engines**, standing at (25, -20.5), for y = -14.5, -18.5, -22.5, -26.5:

- assembler (19.5, y) with `engine-unit`;
- inserter (17.5, y) facing east, engines onto the x 16.5 belt;
- inserter (21.5, y) facing east, steel in; long-handed inserter (21.5, y - 1) facing east, gears and pipes in;
- small poles (19.5, -16.5), (19.5, -20.5), (19.5, -24.5), (19.5, -28.5).

**Blue packs**, standing at (7, -21), for the same y:

- assembler (12.5, y) with `chemical-science-pack`;
- long-handed inserter (14.5, y - 1) facing east, engines and advanced circuits in from x 16.5;
- inserter (14.5, y) facing west, packs out onto x 15.5;
- inserter (10.5, y) facing west, sulfur in;
- small poles (12.5, -16.5), (12.5, -20.5), (12.5, -24.5), (12.5, -28.5);
- sulfur belt `fac place transport-belt 9.5,-13.5 --to 9.5,-27.5` from (8, -13.5); then, standing at (7, -14), wooden chest (9.5, -11.5) for sulfur and inserter (9.5, -12.5) facing south onto the belt's start.

**Packs to the labs**: `fac place transport-belt 15.5,-14.5 --to 15.5,-28.5` from (15.5, -12.5), `fac place transport-belt 15.5,-29.5 --to -28.5,-29.5` from (16.5, -30.5) and `fac place transport-belt -29.5,-29.5 --to -29.5,-6.5` from (-30.5, -30.5). The last belt ends at lab one's entry, (-29.5, -6.5) in "Lab row and oil" (its inserter and pole are listed there; the test used a plain inserter (-28.5, -6.5) facing west and a pole (-28.5, -7.5)). Blue then reaches every lab through the chain.

**Refill spot** (7, -3): both supply chests are in reach. Blue at 15/min used 48 plastic and 7.6 sulfur a minute, so 1,600 plastic (a full wooden chest) lasts about 33 minutes and 400 sulfur about 50. The oil site's single plastic plant makes 42.7/min [measured in "Lab row and oil"], enough for about 13 blue/min; a second plastic plant, or the sulfur plant stopped once its chest holds a few hundred, closes the gap [not run]. The stone furnaces burn 50 coal in about 37 minutes.

All of it: 18 assembling machine 2, 4 stone furnaces, 36 inserters, 24 long-handed inserters, 24 small poles, 2 wooden chests and about 300 belts (the run to the labs is 84 of them), plus 200 coal, 1,600 plastic and 400 sulfur to start. It draws about 3 MW [INFERENCE from 18 AM2 at 150 kW and the inserters], so add power cells before building it. It takes about 3 iron/s off the base belt (15 steel, 15 gears for engines, 30 pipes and about 45 circuits a minute) and about 2 copper/s; with red and green running at the same rate the 19-cell iron block on stone furnaces is just enough, so swap its furnaces for steel furnaces before red and green go faster.

The footprint is x 8 to 40 in the strip, x 9 to 40, y -29.5 to -5 north of the iron belt, and the pack belt along y -29.5 and x -29.5; nothing east of x 40, so the oil site at x 42 and east is clear. Not tested: building it on the real power grid, walking the standing spots in build order (only the finished block's tour was walked), steel furnaces in the steel row, and a belt from the oil site's chests instead of carried plastic and sulfur.

**Advanced oil processing and cracking** [ports read from the game, flow not run]: `get_fluid_box_pipe_connections` on 2.1.24 gives, for a refinery facing north, crude in at (x + 1, y + 3) on both recipes; with `advanced-oil-processing` water in at (x - 1, y + 3), heavy oil out at (x - 2, y - 3), light oil at (x, y - 3) and petroleum at (x + 2, y - 3), basic processing's petroleum port. Facing south every offset flips: crude (x - 1, y - 3), water (x + 1, y - 3), heavy (x + 2, y + 3), light (x, y + 3), petroleum (x - 2, y + 3), so the oil site's refineries keep their crude and petroleum pipes and need water at (x + 1, y - 3), under the crude pipe along y -26.5 by pipe-to-ground, and a sink on each of (x + 2, y + 3) and (x, y + 3) before the switch, or they stop at `full_output`. A chemical plant facing north takes its inputs on its north side and gives its outputs at (x - 1, y + 2) and (x + 1, y + 2): `heavy-oil-cracking` water at (x - 1, y - 2) and heavy oil at (x + 1, y - 2), `light-oil-cracking` water at (x - 1, y - 2) and light oil at (x + 1, y - 2), `sulfur` water at (x - 1, y - 2) and petroleum at (x + 1, y - 2); `plastic-bar`, `lubricant` and `solid-fuel-from-light-oil` take their one fluid at either input. Facing south, swap left and right and north and south. These match the fluid port table in layouts.md.
