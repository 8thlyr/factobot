# Oil to launch

Read this when you start the oil phase, and again before building purple, yellow and the silo. Recipes and ratios are in production.md, fluid ports in layouts.md, commands for the silo in SKILL.md.

## Oil

`oil-processing` finishes only when a powered pumpjack extracts crude. Until `fac research oil-processing --show` says researched, Q4 queues nothing and the rejection names `oil-processing` and says it unlocks when you extract crude-oil with a pumpjack.

1. Run research.md's Q2 check so `oil-gathering` is ahead of `electric-energy-distribution-1` in `fac research`'s `queue`. Craft pumpjacks (5 steel, 10 gears, 5 circuits, 10 pipes each) when `oil-gathering` is researched, and big poles once `electric-energy-distribution-1` is researched. On seed 1 the poles are the tested line in seed-1.md. Until that line joins the shore grid, the field shows `not_plugged_in_electric_network`.
2. Place pumpjacks on the richest wells (seed-1.md lists them; elsewhere `fac map` shows `crude-oil` and `fac inspect` on a well shows its amount) and pipe the crude. If the poles are not researched yet, place the jacks and pipes, keep building the base, and power them the moment `fac research electric-energy-distribution-1 --show` says researched. Do not queue Q4 in that gap.
3. Hard check, standing within 32 tiles of a jack: `fac inspect` shows `working` and `crude-oil` in `fluids`. Anything else means it is not mining. `not_plugged_in_electric_network` is the pole line: fix it and inspect again. `no_power` means the jack is on the grid but the grid makes too little: fuel the boilers or add a boiler and 2 engines (troubleshooting.md). When the inspect passes, `fac research oil-processing --show` says researched.
4. Queue Q4 at once: `plastics`, `advanced-circuit`, `sulfur-processing`, `chemical-science-pack`, then the rest of the batch. `fac research chemical-science-pack --show` lists any of those still in `needs`. Craft refineries (15 steel, 10 gears, 10 bricks, 10 circuits, 10 pipes) and chemical plants. Basic oil processing first: crude into input box 2, petroleum out of box 3. Petroleum feeds plastic plants (coal by inserter) and sulfur plants (water). On seed 1 build the whole tested site, sulfur included. layouts.md's two-refinery block has no sulfur plant, and chemical science needs one. Sulfur plus iron plus water makes sulfuric acid.
5. Every fluid product needs a sink, or the refinery stops at `full_output`. A storage tank on an output buys hours. On seed 1 the sinks are the two chemical plants. Before the blue block, `fac observe` the refineries and both plants and fix `no_power`, `full_output`, `fluid_ingredient_shortage` that stays on (no crude, petroleum or water; a plant short part of the time is normal on seed 1, seed-1.md) and `item_ingredient_shortage` (plastic with no coal). The chests at (44.5, -12.5) and (54.5, -11.5) should hold plastic and sulfur.

## Blue (chemical science)

Start once `fac research chemical-science-pack --show` is `queued`, `current` or `researched` and the oil chests hold plastic and sulfur. `fac observe` on an advanced-circuit assembler at `item_ingredient_shortage` is missing plastic, circuits or cable; on a chemical-science assembler it is missing engines, advanced circuits or sulfur.

Two packs per craft from 2 engines, 3 advanced circuits and 1 sulfur, 24 s. Engines come only from assemblers (10 s, steel, gear, 2 pipes). Advanced circuits need plastic: carry plastic in stacks of 100 from the oil site, or pipe petroleum to the plastic plants at the base. Target 0.25 blue/s: about 4 blue AM2, 4 engine AM2 (or 5 AM1), 3 advanced-circuit AM2 plus their cable and circuit supply. Once `advanced-oil-processing` is researched (Q6 in research.md), switch refineries to it (water into box 1) and add cracking: refinery : heavy cracking : light cracking about 8 : 2 : 7.

## Purple (production science) before yellow

Three packs per craft from 1 electric furnace, 1 productivity module 1 and 30 rails, 21 s. Steel is the cost: 8.3 steel per pack. Build steel smelting early and let it stockpile in chests. Purple first lets `productivity-module-3` and `speed-module-3` (36,000 lab-seconds) research while you build yellow.

## Yellow (utility science)

Three packs per craft from 3 LDS, 2 processing units and 1 flying robot frame, 21 s. Frames need electric engines (lubricant from heavy oil) and batteries (acid). Hand-feeding frames into the yellow assemblers is fine: 334 frames (1000 / 3 crafts, rounded up) cover all the yellow research.

## Rocket inputs, built while `rocket-silo` researches

- 4 productivity module 3 for the silo: 64 prod 1, then 16 prod 2, then 4 prod 3 (420 advanced circuits, 100 processing units, 320 circuits in total). They let 72 crafts make the 100 parts.
- About 720 each of processing units, LDS and rocket fuel (with the prod 3s). Rocket fuel: solid fuel from light oil in chemical plants, then 10 solid fuel + 10 light oil per rocket fuel in an AM2, 15 s.
- For the silo itself: 1000 steel, 1000 concrete (100 crafts of 5 bricks, 1 iron ore, 100 water in an AM2), 100 pipes, 200 processing units, 200 electric engines. Buffer them in chests ahead of time; the craft is a 30 s hand-craft once all of it is in your inventory (27 slots).
- 1 raw fish. Mine it early, at the first power plant, so it is in your inventory at the end.

## Silo and launch

1. Hand-craft `rocket-silo` and place it (9x9) within reach of where the inputs arrive.
2. Insert the 4 productivity module 3 first, before any ingredient.
3. Feed processing units, LDS and rocket fuel. The silo holds at most 104 processing units, 54 LDS and 24 rocket fuel at a time and refuses more, and each craft takes 10 of each, so a hand insert of rocket fuel lasts 2 crafts, 15 s. Stage the 720 of each in chests beside the silo with a fast inserter per ingredient from chest to silo (each goes in at about 1.3 per second); fed by hand, rocket fuel alone needs about 36 inserts spread over the build. Crafts take 7.5 s each with the prod 3s and make 1.4 parts each, so the 72 crafts take about 9 minutes.
4. Insert the fish as the payload (it can go in while parts build).
5. `fac inspect` the silo: its `rocket` field shows status, parts and parts required, and the payload. When all parts are built and the rocket has risen, launch it (SKILL.md). The game counts the launch about 19 s later.
6. A rejected launch names the reason: parts still building, rocket still rising, or no payload. Fix that one thing and launch again.
