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

| Field center | Distance | Wells | Total yield | Wells (position: yield) |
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

Coal into chests (4 drills, each nets about 13 coal/min): burner drill at (32, 52) facing north into a wooden chest at (31.5, 50.5); burner drills at (42, 62), (42, 64), (42, 66) facing east into wooden chests at (43.5, 61.5), (43.5, 63.5), (43.5, 65.5). None of them is in the way of the coal-fed power cells below.

First power at the east shore (water to the east): offshore pump (54.5, -0.5) facing east, boiler (52.5, -1) facing north, steam engines (52.5, -4.5) and (52.5, -9.5) facing north, burner inserter (52.5, 0.5) facing south, wooden chest of coal (52.5, 1.5), small pole (50.5, -7.5), lab (47.5, -7.5). Put 1 coal into the burner inserter and the rest in the chest.

First assembler-made red pack, beside that lab: small pole (45.5, -9.5), assembling machine 1 (47.5, -11.5) with `fac recipe 47.5,-11.5 automation-science-pack`, inserter (47.5, -9.5) facing north into the lab. Hand-insert copper plates and gears into the assembler. Tested: the lab started researching with the assembler's first pack, which is the red milestone.

Coal-fed power on the coal patch (3 cells, 5.4 MW, no coal handling ever): each cell is an electric drill dropping coal straight into its boiler. For cell x = 30.5, 34.5, 38.5:

- electric mining drill (x, 55.5) facing south;
- boiler (x, 58) facing south;
- steam engines (x, 61.5) and (x, 66.5) facing south.

Between cells, at x = 32.5 and 36.5: a pipe at (x, 57.5) joining the boilers, and small poles at (x, 55.5), (x, 61.5), (x, 66.5). Water comes from a second offshore pump at (60.5, 27.5) facing east:

- pipe (59.5, 27.5);
- pipe-to-ground pairs going south: (59.5, 28.5) north with (59.5, 38.5) south; (59.5, 39.5) north with (59.5, 49.5) south; (59.5, 50.5) north with (59.5, 56.5) south;
- pipe (59.5, 57.5);
- pipe-to-ground pairs going west: (58.5, 57.5) east with (48.5, 57.5) west; (47.5, 57.5) east with (40.5, 57.5) west, which joins the east boiler.

Mine three things on that route first: the trees at (59.63, 27.88) and (59.19, 29.25) and the huge rock at (59.44, 38.13). Start the cells with 5 coal in each boiler; the drills keep them full from then on (tested: 28 coal in each boiler after a minute). Connect a pole chain from this block to the rest of the grid. The north edge fits only these 3 cells; more coal power means a second block of the same cells elsewhere on the patch, or a coal belt. Place the drills, boilers, pipes, first engines and the poles at y 55.5 and 61.5 standing at about (34.5, 53), north of the block, and the engines and poles at y 66.5 standing at about (34.5, 71), south of it [standing spots from the reach rule]. A test run walked to (36, 62), between the engines, placed the last engine and was closed in.

## Recommended plan for seed 1

- **Base:** the open desert directly east of the iron patch, x -38 to -5, y -25 to 25. It is clear of trees, rocks and water. Iron smelting sits on the patch edge, the stone patch is about 30 tiles to the southwest, and the assemblers and labs go between the furnaces and spawn. Every assembler and lab after the red milestone goes here, not at the shore: a test run that built its science next to the milestone lab at (47.5, -7.5) carried every plate 90 to 100 tiles by hand and spent a quarter of its first hour on collect-and-carry turns.
- **Opening fuel:** the huge rock at (-1.06, -44.69) on the way to the iron, then the west cluster after the first burner pair is running. Together that is about 220 coal and 260 stone for about 10 commands.
- **Copper:** smelt on the copper north edge with the furnace rows' inserters dropping onto a belt, and run that belt from about (-21, 73) north to the base, about 50 tiles, as soon as the copper rows are electric. A straight belt needs no undergrounds unless it crosses another belt.
- **Power:** the tested shore block at (54.5, -0.5) for the first lab, with small poles west to the base (55 to 85 tiles, 8 to 12 poles; chop wood at (48.69, 17.25)). When load passes about 1.5 MW, build the coal-fed block on the coal patch and tie it in.
- **Oil:** pumpjacks on the (278, -69) field, about 300 tiles east of the base. The nearest water to the field is the east lake's east shore at (98.5, -3.5), 191 tiles away, and advanced oil processing, cracking, sulfur and acid all need water. Either pipe crude west to refineries on that shore (about 17 pipe-to-ground pairs) or pipe water east to refineries at the field; one pipe segment carries far more than you need but must fit in a 320 by 320 tile box. Bring power out with big poles after `electric-energy-distribution-1` (32 tiles each). Carry plastic and sulfur to the base; the distance is too far to belt.
