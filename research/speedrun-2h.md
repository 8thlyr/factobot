# A 2h rocket target: the factory the human WR implies

Research date: 2026-12-02. This is a target derived from the human 2.x
Default Settings world record, not a factobot run result. Nothing here has been
observed in a factobot world yet. Treat the numbers as a design brief for the
next game-verified run, not as skill exit checks.

Sources: `docs/human-baselines.md` sections 3a and 3c (WR splits and science
cost), `research/speedrun-routes.md` (route and machine counts), and the
2026-12-02 forensics run over the 11/15 playtest. The arithmetic is marked
`[DERIVED]` where it comes from those tables.

## Phase deadlines

Fractions are the 2.x WR's own splits (`docs/human-baselines.md:141`) applied
to a 2:00 clock.

| Phase | WR anchor | 2:00 deadline | Skill "By" today |
|---|---|---|---|
| Red automated by machine | "Mini science" ~10:30 | **0:12** | 0:20 |
| Green + 32 labs | "Labs" 32:57 (0.272) | **0:33** | 0:50 |
| Steel / steel axe | ~25:00 | **0:25** | 1:00 |
| Oil flowing | ~48:00 | **0:48** | 1:25 |
| Blue science | "Blue science" 1:01:35 (0.508) | **1:01** | 2:00 |
| Purple + yellow inputs | "Mixed" 1:26:11 (0.711) | **1:25** | 3:15 / 4:30 |
| Rocket inputs in chests | — | **1:50** | 6:05 |
| Launch | "Win" 2:01:17 overlay, 1:59:01 official | **1:59** | 6:20 |

## Endgame: the 33-minute rule

The WR's endgame is short: "Mixed" 1:26:11 to "Win" 2:01:17 is 35 minutes.
`rocket-silo` is 1,000 units at 60 s, 60,000 lab-seconds. With speed 1.5 labs:

| Labs | Silo tech time | Pack draw per type | Against a 22-minute window |
|---|---|---|---|
| 16 (skill) | 41.7 min | 24/min | +20 min |
| 24 | 27.8 min | 36/min | +6 min |
| **32** | **20.8 min** | **48/min** | fits |
| 64 (WR) | 10.4 min | 96/min | slack |

32 labs is the floor; 48 to 64 is the working number. The skill's 16 labs and
15/min pack lines cannot fit the endgame window. This one row is most of the
difference between the skill's 6:20 design and a 2h design.

## Required rates and counts

Machine counts are `skills/factorio-rocket/references/production.md:78-82` at
the required rate, except where the WR's own counts are cited.

| Item | 2h spec | Skill today |
|---|---|---|
| Red packs | 60/min = 7 AM2 | 18/min, 2 AM2 |
| Green packs | 70/min = 9-10 AM2 | 30/min, 4 AM2 |
| Labs | 32 at 0:33, 48-64 by 1:01 | 16 |
| Blue packs | 62/min = 17 AM2, 12 AC, 12 engine | 15/min, 4 AM2 |
| Purple packs | 53/min = 9 AM2 | 15/min, 3-4 AM2 |
| Yellow packs | 48/min = 8 AM2 | 15/min, 3 AM2 |
| Processing units | 56/min = 3 blocks | 18/min, 1 block |
| Low density structures | 57/min = 3 rows | 18/min, 1 row |
| Rocket fuel | 21/min = 7 AM2; solid fuel 180/min | 9/min, 3 RF + 3 solid |
| Plastic | 700-1000/min = 6 plants | 310/min, 3-4 plants |
| Crude | 150-160/s, 16 pumpjacks at 1600% | 80/s, 8 pumpjacks at 800% |
| Refineries | 9-10 | 4 |
| Iron plates | ~90/s = 12 columns, ~180 drills | 31/s, 165 drills total |
| Copper plates | ~86/s = 12 columns, ~172 drills | 27/s, 5 columns, 75 drills |
| Power | 80-90 MW = 45-50 boilers, 90-100 engines | 28.8 MW, 16 boilers |

PU/LDS cross-check `[DERIVED]`: 667 PU for 1,000 yellow packs plus 720 rocket
parts plus 200 silo plus 100 prod modules = 1,687; LDS 1,000 + 720 = 1,720.
Over the 30-minute endgame window that is 56 and 57/min, which is three blocks
and three rows at the measured 18/min each.

## The binding constraint is build throughput

The WR-sized factory is roughly 3,300 entities: about 360 drills, 310 furnaces,
150 assemblers, 1,000 inserters and 1,500 belts. Even the skill's lean factory
is about 700 machines plus inserters.

The 11/15 run placed 553 entities with `fac place` and 48 `place_line` calls in
7.27 hours, about 2.3 entities a minute. That run lost 6h09m to one cliff trap,
so it is not a clean baseline, but it shows the shape of the problem: a
119-minute run affords about 275 single placements at that rate, or about 600
at five seconds an action. The 2h factory needs an order of magnitude more
placement per model turn.

`fac place --to` already places any building in a row, one building per
spacing, while the body walks beside the line. A block should therefore be a
handful of row commands, not one command per entity:

```sh
fac place stone-furnace -35,41 --to -13,41 --wait     # one furnace row
fac place inserter -35.5,39.5 --to -35.5,39.5          # one inserter
fac place small-electric-pole -35.5,34.5 --to -11.5,34.5 --spacing 4 --wait
```

The skill's layouts need to become data at this level: a block is a list of
row commands with fixed offsets from an anchor, so one model turn can issue a
whole block and the next turn checks it. That is the "best harness" lever the
user cares about: the model's per-action thinking time, not the RCON round trip
(measured at 10.7 s of lost game time in 7h16m).

If rows are not enough, the next primitive is a `fac build` that takes a JSON
list of `{item,x,y,direction}` and walks to a standing spot for each group.
Do not add it until a row-based run shows where it actually loses time.

## What to change first

1. **Labs and pack lines.** 32 labs by 0:33, doubled by 1:01; pack lines sized
   for 48/min minimum, built for 55-70/min.
2. **Endgame blocks.** Three processing-unit blocks and three LDS rows, started
   at blue, not during purple. Nine to ten refineries on advanced oil with
   cracking, 16 pumpjacks at 1600%, six plastic plants.
3. **Mixed purple and yellow.** One block feeding the same labs; the WR builds
   them together. The skill's separate phases cost about 88 minutes.
4. **Silo inputs before the silo.** Build LDS, processing units and rocket fuel
   while `rocket-silo` researches; set the silo recipe the tick it is placed.
5. **Research speed 1 and 2 early.** They pay for themselves on the remaining
   research; with 16 labs the research floor barely fits without them.
6. **Steel and concrete into chests before the silo.** A test run took its silo
   steel off belts after the research and waited 17 minutes.

## Verification plan

The numbers above are derived, not observed. A run that uses them must first
replay the opening on a fixed seed and check the phase deadlines, then run the
endgame on a save that already has blue. Do not put these rates into the skill's
exit checks until a factobot world has hit them.
