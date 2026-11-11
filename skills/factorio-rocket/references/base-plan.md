# Planning the base

Read this in phase 1, before the first assembler goes down, and again before each new block. A factory that reaches a rocket is about ten times the size of the one that makes red and green science, and it grows for hours. Where the first blocks stand decides whether the later ones fit beside a belt or end up across the map with you carrying between them. Every map is different, so this file gives no coordinates: it gives the shape, and you fit it to what `fac map` and your screenshots show.

## Survey

Before you choose, write into `notes.md`:

- from `fac map`: every patch of iron, copper, coal and stone with its center, nearest tile, bounding box and amount; every body of water; crude oil once you have seen it (it is often 200 tiles or more away, so one long `fac walk` in a direction `fac map` shows nothing in is a normal part of the survey, done once power and red science run). `fac map iron-ore` adds the nearest patch's shape, row by row;
- from a walk and `fac screenshot --zoom 0.5`: where the ground between the patches is open, and where trees, rocks, cliffs or water are in the way.

Amounts matter. The run uses about 250k iron ore, 190k copper ore, 100k coal and 20k stone. A patch much smaller than that will run out, and your plan has to say where the next one's belt comes in.

## The site

Choose one site for everything that is not mining or oil. Good sites:

- open ground at least 150 tiles long and 60 wide, with the long side pointing away from the ore so the trunks can keep growing (the direction they run is called downstream below);
- its upstream end 10 to 30 tiles from the iron patch, and no farther from the copper than it must be: iron is used most, and every tile between patch and base is a belt tile you craft;
- not on ore, and not between a patch and the side of it you will mine;
- water within a pole line's reach (power comes over poles, so the boilers stay at the shore and only wire comes to the base).

## The shape

Two plate trunks run side by side from the smelters, downstream, 6 tiles apart: the iron trunk and the copper trunk. The strip between them takes 3x3 machines, each with an inserter from the iron trunk on one side and an inserter from the copper trunk on the other, so a machine there never needs a belt of its own for plates. Labs stand in a chain on the outer side of the iron trunk and take packs over it through long-handed inserters. references/layouts.md has every block with its offsets; the drawing shows trunks running east, so mirror or turn it to suit your site and keep it that way for the whole base.

```
 upstream (ore side)                                             downstream: keep free
                                                                 for the next blocks
              [lab][lab][lab][lab] ...   lab chain, entry at lab one for belts of packs
 iron    ====================================================>   iron trunk
 column     red   red   green block   mall   steel   blue ...    the strip
 copper  ====================================================>   copper trunk
 column
            corridor: keep 8 tiles free along the outside of each trunk and of the
            lab chain for feeder belts (coal, steel, plastic and sulfur, packs)

 ore belts come in upstream from the patches; the coal belt passes the boilers at the
 shore first and then the furnace columns; the oil site sends plastic and sulfur in
 on one belt; power comes in on poles.
```

What goes where, in the order you build it:

1. **Smelting, upstream.** Furnace columns fed by an ore belt with coal on its other lane, plates out onto the trunks (layouts.md). Smelt at the base end of the ore belt, not on the patch, so that when a patch runs low you bring the next patch's ore to the same furnaces.
2. **Red and green, first on the trunks**, with the lab chain beside them.
3. **The mall**: assemblers that fill chests with gears, circuits, inserters, belts and pipes for you to build with.
4. **Steel**, then **blue**, **purple** and **yellow**, each farther downstream, each taking plates from the trunks and its other inputs from a feeder belt in the corridor, each sending its packs back along the corridor on a belt to lab one.
5. **The silo** at the downstream end or beside the corridor, with its three ingredients arriving on belts.

Oil is processed at the oil field or at water near it, because fluids need pipes and refineries need water. What leaves the oil site is solid and rides a belt: plastic and sulfur first, later solid fuel or rocket fuel. Machines that need a fluid as an ingredient (sulfuric acid for batteries and processing units, lubricant for electric engines) go where that fluid is, at the oil site, or get the fluid by pipe; decide which when you plan the block, and write it down.

## Keeping it buildable

- **Never build across the trunks' line downstream.** No pole, chest, lab or pipe within the strip's width ahead of the trunks' ends. Extending a trunk is one `fac place ... --to` call when the way is clear.
- **Keep the corridors free** of everything but the belts they are for. Put poles in the gaps beside inserters, not in a lane a belt will need.
- **Leave walking room.** You build from outside a block, 2 or more tiles clear along its edge, and a finished block can't be walked through. Plan where you stand before you place.
- **Cross belts with underground belts** (4 tiles between the pieces) and pipes with pipe-to-ground. Plan crossings at the block edges, not through the middle.
- **Write each block into `notes.md` when it runs**: anchor, extent, what each belt lane carries, standing spots. The next block is placed against those numbers, not against your memory.

## Supply and demand

A transport belt carries 15 items/s, 7.5 on each lane. One ore lane feeds 24 stone furnaces or 12 steel furnaces (7.5 plates/s). Rough plate needs, from references/production.md:

| Stage running | Iron plates/s | Copper plates/s |
|---|---|---|
| Red and green at 0.3/s each | 2.3 | 0.8 |
| plus blue at 0.25/s | 5.3 | 2.6 |
| plus purple at 0.25/s | 18 | 7.4 |
| plus yellow at 0.25/s | 27 | 20 |

So one iron trunk and one copper trunk carry the factory through blue. Purple and yellow need more than a trunk holds: give them their own smelting and their own pair of trunks beside the first (a second copy of the same shape), or run them at half the rate. Decide before you build purple, and check the patch amounts.

Upstream takes first. A machine near the smelters gets its plates before one far downstream, so when supply is short the far end starves: its belt `fill` is near 0 while the upstream end is full. The fix is more smelting or a second trunk, never a detour. When everything is `working` and the trunk is packed to its end, supply is ahead: build the next consumer.

## When a patch runs out

`fac inspect` on an ore tile shows its amount, and a mined-out drill shows `no_minable_resources` and a red triangle in a screenshot. Before a patch is half gone, find the next one in `fac map` and plan its belt to the same furnace columns. Move the drills there; leave the furnaces and the trunk where they are.
