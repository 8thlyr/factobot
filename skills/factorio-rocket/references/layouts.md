# Layouts you can place entity by entity

Read this before building a block. Every position is an offset (dx, dy) from an anchor you choose on your map, x east and y south, as `fac place` takes entity centers: 1x1, 3x3 and 5x5 entities center on `.5`, 2x2 entities (furnaces, burner drills) on whole numbers. Add the offsets to your anchor and write the anchor into `notes.md`. "Tested" means built with `fac` in a factobot test world, run for several game minutes and checked with `fac inspect`, `fac observe` and a screenshot; anything else follows fac's direction rules but has not been built, so check it as you go. The drawings show belts running east; to turn a block, turn every offset and every direction the same way, then check `drops_into` and `picks_from` on what you place, since only the drawn orientation was tested unless a section says otherwise.

## Directions in fac

| Entity | `--direction D` means |
|---|---|
| Transport belt | items flow toward D; which lane things land on is in belts.md |
| Inserter (all kinds) | picks up from the D side, drops on the opposite side |
| Burner or electric drill | output chute faces D |
| Offshore pump | D points at the water; a rejection names the nearest spot and direction that fit |
| Boiler | steam leaves on the D side; water enters and passes through on the two short ends |
| Steam engine | joins on its two short ends; north equals south, east equals west |
| Pipe-to-ground | the pipe end faces D, the underground end the opposite way; each piece of a pair faces away from its partner, at most 10 tiles apart (9 tiles between) |
| Underground belt | both pieces face the way items travel; the entrance comes first, then the exit with `--belt-type output`, at most 4 tiles between for yellow |
| Refinery, chemical plant, pumpjack, assembling machine 2 with a fluid recipe | fluid ports rotate with D ("Fluid ports" below) |
| Furnace, chest, lab, pole, pipe, assembling machine 1 | direction has no effect |

`fac rotate` turns a quarter turn clockwise; twice reverses an inserter or belt. Rotating a belt picks up the items on it.

Drop points: a burner drill facing east at (x, y) drops into a 2x2 furnace at (x + 2, y); north (x, y - 2), south (x, y + 2), west (x - 2, y). An electric drill facing north at (x.5, y.5) drops at (x.5, y - 1.35). A drill also drops straight onto a belt or into a chest. `drops_into` names the building or belt lane a drill or inserter feeds, even before it has power or fuel; `drops_at` means nothing is at the drop point, so fix it before moving on.

Reach: build and interact reach are 10 tiles to the entity's edge, so pick a standing spot outside the block and place everything from there. Small poles connect up to 7.5 tiles apart and power anything whose edge is within 2.5 tiles of the pole; medium 9 and 3.5; big 32 and 2.

## Burner start (phase 2 only)

These need your hands, so they are for the first half hour and come down when the electric rows run.

**Burner drill into furnace (tested).** Drill at (x, y) facing east, stone furnace at (x + 2, y). Repeat every 2 tiles in y for a column, and add a second column 4 tiles west. 0.25 plates/s a pair. Take the plates every 6 minutes or the furnace stalls at 100.

**Coal drill into a chest (tested).** Burner drill facing north at (x, y) into a wooden chest at (x - 0.5, y - 1.5), or facing east into a chest at (x + 1.5, y - 0.5). Nets 0.21 coal/s; refuel the drill from its own chest on each pass.

**Coal pair.** Two burner drills fully on coal facing each other, one at (x, y) facing east and one at (x + 2, y) facing west, fuel each other and stop when both hold 50 coal. `fac take X,Y coal` from each.

## Steam power: the first boiler (tested, water to the east)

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

Put 1 coal in the burner inserter and coal in the chest; the chest is the one thing you fill by hand until the coal belt arrives, so write it under `HAND`. Check the boiler's `pipes_to` lists `offshore-pump` and `steam-engine`. `fac place offshore-pump` on a spot that does not fit names the nearest spot and direction that do. For water on another side, turn every offset and direction together [untested]. One boiler with two engines gives 1.8 MW.

## Red science cell, hand-fed (the milestone cell)

| Entity | Position | Direction |
|---|---|---|
| assembling-machine-1, `iron-gear-wheel` | (1.5, 3.5) | |
| inserter (gears to red) | (3.5, 3.5) | west |
| assembling-machine-1, `automation-science-pack` | (5.5, 3.5) | |
| inserter (red to lab) | (7.5, 3.5) | west |
| lab | (9.5, 3.5) | |
| small-electric-pole | (3.5, 1.5), (7.5, 1.5) | |

Insert iron plates into the gear assembler and copper plates into the red assembler by hand until the plate belts arrive. 0.1 red/s. Place it where the trunks will run (base-plan.md): an iron belt along one side and a copper belt along the other, with an inserter from each into the two assemblers, then replace your hands and nothing has to move.

## Lab chain

Labs every 4 tiles in a row: lab (x, y), inserter (x + 2, y) facing west, lab (x + 4, y), and so on, with a small pole above each inserter at (x + 2, y - 2). Packs fed into the first lab pass down the chain; a pack put into a later lab never reaches the labs before it, so every pack type enters at lab one.

## Inserter habits

- An inserter takes only what its target uses and tops a machine up to about 2 crafts of input; chests fill completely.
- An inserter moves about 0.85 items/s between chests or machines and a little less off a belt, a long-handed one 1.25, a burner inserter 0.8 (measured), a fast one about 2.5. A machine that needs more gets a second inserter.
- An inserter puts items on the far lane of a belt it faces across, so a row of inserters fills one lane (7.5/s). belts.md has every lane rule.
- A long-handed inserter picks up 2 tiles away and drops 2 tiles away on the other side, so it reaches over a belt.
- One item per inserter where it matters: an inserter taking from a chest that holds two items delivers the first until its lane is full, and the second never arrives.
- The inserters that feed boilers are burner inserters, or a blackout never recovers.
