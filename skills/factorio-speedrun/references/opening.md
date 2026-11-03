# Opening: tick 0 to the first assembler-made red pack

Read this at the start of a run. It is written for seed 1 (coordinates from seed-1.md); on another seed keep the order and the numbers and find your own positions. Source: `research/early-game.md` and `research/speedrun-routes.md`.

The opening is bound by turns and walking, not by resources. In a test run (claude-opus-5-5 through a shell) this sequence reached the red milestone at 10:49 game time in 49 turns and 348 `fac` calls, about 13 s per turn. A second run built its milestone assembler at the base, missed a pole's reach by one tile, ran out of coal on the way, and got there at 14:43. A third laid the shore-to-base pole line in one `place --to` call while `automation` ran, built a chest-fed red cell and a second lab at the base, and got there at 10:26. So every turn must do a lot, and nothing waits for a command that could have been issued earlier.

## Numbers that drive the opening

- You start with 1 burner drill, 1 stone furnace, 8 iron plates, 1 wood.
- Hand-mining: 2 s per ore. A huge rock: 6 s for about 37 coal and 37 stone. A big rock: 4 s for 20 stone. A tree: 1.1 s for 4 wood.
- A burner pair (drill into furnace) makes 0.25 plates/s, burns 3.6 coal/min, costs 9 iron and 10 stone, and stalls after 400 s if nobody takes the plates.
- A coal drill into a chest nets about 13 coal/min, enough for 3.5 burner pairs.
- Trigger technologies: smelting 50 iron plates unlocks pipes, the offshore pump, boiler and steam engine; smelting 10 copper plates unlocks cables, circuits, inserters, labs and small poles; crafting the first lab unlocks the red pack recipe. Nothing in the power block or the lab can be crafted before these fire.
- Shopping list to the milestone: lab (36 iron, 15 copper), offshore pump (7 iron), boiler (4 iron, 5 stone), 1 steam engine (31 iron; the second waits until load needs it), burner inserter (3 iron), iron chest (8 iron), 2 small poles (your 1 wood, 1 copper), 10 red packs (20 iron, 10 copper); then for the base cell 16 more small poles (8 wood, 8 copper), 2 assembling machine 1 (44 iron, 9 copper), an inserter and a long-handed inserter (11 iron, 3 copper) and a second lab, plus iron and copper plates for the first machine packs. About 200 iron and 60 copper.

## The sequence on seed 1

Each line is one or a few commands. Queue crafts the moment their ingredients exist; they run while you walk and mine.

1. `fac walk -1,-44.7 --within 2 --wait`, then `fac mine -1.06,-44.69 --wait`: the huge rock north of spawn. `fac craft stone-furnace --count 3`.
2. `fac walk -37,-1 --wait` (the iron east edge). Place the kit drill at (-42, -2) facing east and a furnace at (-40, -2); 10 coal into the drill, 5 into the furnace. Place furnaces at (-40, -4) and (-40, 0) with 5 coal each for hand-smelting. Start `fac mine -38.5,-3.5 --count 30` (no `--wait`), place and insert while it runs, then put the ore into the two spare furnaces.
3. The rock cluster west of the iron: `fac walk -103,-1.5 --wait` and mine (-101.31, -1.06), (-104.88, -1.25), (-103.56, -3.75) with `--wait` each; `fac walk -102.5,5 --wait` and mine (-101.38, 4.44), (-104.38, 5.63); then walk within 2 of (-99.19, -5.56) and (-108.69, -3.63) and mine them. About 185 coal and 225 stone. Queue `fac craft stone-furnace --count 20` on the way.
4. Back at (-37, -1): `fac take` each furnace. `steam-power` fires around 50 plates. Craft burner drills as iron allows (9 iron each) and fill the column: drills at (-42, y) facing east into furnaces at (-40, y), then (-46, y) into (-44, y), for y = -6 to 4. Aim for 8 iron pairs; 10 coal per drill and 5 per furnace. Restart the hand-mine on (-38.5, -3.5) whenever you stand there.
5. Copper: craft 3 drills and carry 3 furnaces and 45 coal. `fac walk -22,71 --wait`; place drills at (-24, 76), (-22, 76), (-20, 76) facing north into furnaces at (-24, 74), (-22, 74), (-20, 74). `electronics` fires after 10 plates, under a minute later.
6. Coal: craft 4 drills and 4 iron chests (your wood goes to poles). `fac walk 38,58 --wait`; drill (32, 52) north into a chest at (31.5, 50.5); drills (42, 62), (42, 64), (42, 66) east into chests at (43.5, 61.5), (43.5, 63.5), (43.5, 65.5). 5 coal each to start. Take the coal they make on every pass. More coal drills go outside x 28 to 41, y 53 to 69, where the power cells will stand.
7. Loop iron, copper, coal: take plates, refuel from the coal chests, top up the burner column. Queue the power and lab crafts as each trigger fires: `offshore-pump`, `boiler`, `steam-engine`, `burner-inserter`, `iron-chest`, `small-electric-pole` (2 from your 1 wood), `lab`, then `automation-science-pack --count 10` once the lab is crafted.
8. Power: `fac walk 49,-3 --wait` and build the tested shore block from seed-1.md: pump (54.5, -0.5) east, boiler (52.5, -1) north, engine (52.5, -4.5) north, burner inserter (52.5, 0.5) south, chest (52.5, 1.5) with 50 coal, 1 coal in the burner inserter, pole (50.5, -7.5), lab (47.5, -7.5). Insert the 10 red packs and queue research batch Q1 (research.md). Mine a fish from the shore while you are here (command in SKILL.md).
9. While `automation` runs (100 s): chop 7 trees near (48.69, 17.25) for 28 wood (56 poles: the line to the base, the line to the copper and the block poles; a test run ran out of poles at 20:15), mine the huge rock at (57.56, 25.00), and take plates on a loop. Then craft 2 `assembling-machine-1`, an `inserter`, a `long-handed-inserter` and a second `lab`, and lay the pole line to the base: `fac place small-electric-pole 49.5,-11.5 --to -36.5,-11.5 --spacing 7 --wait`.
10. The milestone cell at the base, the first red cell of seed-1.md's strip with its head lab: gear assembler, gear inserter, red assembler, long-handed inserter, poles (-28.5, -3.5) and (-24.5, -8.5), lab (-26.5, -6.5). Insert iron plates into the gear assembler and copper plates into the red assembler. `fac inspect` each inserter for `no_power` before you walk off. The lab's next research unit uses a machine pack: that is the red milestone. Check with `fac inspect -26.5,-6.5` (status `working`) and `fac research` (progress moving). If wood or poles run short, the tested shore cell in seed-1.md is the fallback.

Coal balance: 11 burner pairs burn about 40 coal/min, 4 coal drills make about 51/min, and the rocks cover the start. The coal chests are about 100 tiles from the iron, so every refuel is a round trip: take all the coal on each pass and give each burner 20 to 30 coal, not 5. If the chests run low, mine more huge rocks before hand-mining coal.

## Right after the milestone

- Queue the next research before the current one ends; an idle lab is lost time.
- Electric mining drills (25 red packs) come first: build the iron block from seed-1.md under the pole line you already laid, west cells first, picking up the burner drills in its way in one loop.
- Stop building at the shore. Feeding the shore lab and a shore cell by hand starved research for minutes at a time in a test run (about 500 hand-crafted gears inserted by hand, red output zero in 9 of the first 37 minutes). Build the second red cell, the green block and every further lab at the base between the iron and copper belts (seed-1.md), and once the base labs run, pick up the shore lab (`fac mine` returns it with what it holds) and reuse it there.
- Make the furnace rows end on a belt, not in chests (layouts.md), and lay the copper block and its belt to the base as soon as the iron block runs. A second test run built its base next to the iron but still ended its rows in chests, and carried 11,000 iron and 4,000 copper plates by hand.
- Keep hand-crafted science to the 10 red packs: each extra hand-made pack delays its milestone by one machine pack.
- Smelt 50 steel as soon as `steel-processing` is done (5 furnaces with 50 iron plates each): it fires the steel axe, which doubles hand-mining speed.
