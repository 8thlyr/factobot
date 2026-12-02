# Speedrun target: a rocket near 2:00

Read this only for a record attempt. The phase table in `SKILL.md` is the tested
6:20 plan. This file is the target a human 2.x world record implies, derived
from `docs/human-baselines.md` and `research/speedrun-2h.md`; no factobot world
has hit these numbers yet. Do not turn them into exit checks until a run
observes them. When a number here and the run's own `fac stats` disagree,
believe the run.

## Deadlines

| Phase | 2:00 deadline |
|---|---|
| Red automated by machine | 0:12 |
| Green and 32 labs | 0:33 |
| Steel and steel axe | 0:25 |
| Oil flowing | 0:48 |
| Blue science | 1:01 |
| Purple and yellow inputs | 1:25 |
| Rocket inputs in chests | 1:50 |
| Launch | 1:59 |

## Sizes

| Item | Target |
|---|---|
| Red packs | 60/min, 7 AM2 |
| Green packs | 70/min, 9-10 AM2 |
| Labs | 32 at 0:33, 48-64 by 1:01 |
| Blue packs | 62/min, 17 AM2, 12 AC, 12 engine |
| Purple packs | 53/min, 9 AM2 |
| Yellow packs | 48/min, 8 AM2 |
| Processing units | 56/min, 3 blocks |
| Low density structures | 57/min, 3 rows |
| Rocket fuel | 21/min, 7 AM2; solid fuel 180/min |
| Plastic | 700-1000/min, 6 plants |
| Crude | 150-160/s, 16 pumpjacks at 1600% |
| Refineries | 9-10 |
| Iron plates | ~90/s, 12 columns, ~180 drills |
| Copper plates | ~86/s, 12 columns, ~172 drills |
| Power | 80-90 MW, 45-50 boilers, 90-100 engines |

The endgame window is about 22 minutes for `rocket-silo` (60,000 lab-seconds)
plus about 9 minutes for the 72 rocket-part crafts. With speed 1.5 labs, 16
labs take 41.7 minutes and cannot fit; 32 labs take 20.8 minutes and just fit;
48-64 leave slack.

## Build in rows and blocks

`fac place --to` places any building in a row, one building per spacing, while
you walk beside the line. A block is a handful of row commands, not one command
per entity:

```sh
fac place stone-furnace -35,41 --to -13,41 --wait
fac place small-electric-pole -35.5,34.5 --to -11.5,34.5 --spacing 4 --wait
```

Put a whole block's rows in one shell call, then run the factory check and look
at it. The model's per-turn thinking time is the cost; a `fac` call is well
under a second. If a block needs mixed rows (machines, inserters on both sides,
poles, belts), write the row commands with offsets from the anchor in
`notes.md`, and issue them in one script.

Once the iron and copper trunks reach the science anchor and the pole line
reaches it, run `scripts/science-block.py AX AY` from the skill directory. It
lays the tested red, green and 16-lab block with the tested standing spots.
`--dry-run` prints the commands. Do not redesign that block by hand.

## Probe lesson, 2026-12-02

A 65-minute probe with a camera and a frame every 10 game seconds reached red
at 0:11 and green at 0:24, on the 2h pace. Then it spent the next 40 minutes on
a mall, steel and the oil outpost: 11 labs and 2 pumpjacks at 1:05, 0
refineries, and `oil-processing` at 1:02. Blue was not reached at 1:05. The loss
was not the opening; it was the lab count and the oil chain.

Build the red and green pack lines first, then the 32-lab row in the same pass.
Do not let the lab row delay green: the 2h pace is green at 0:24 and 32 labs at
0:33. A second probe on 2026-12-02 with the earlier lab-first wording reached
green at 0:32 and only 3 labs at 0:33, 7.5 minutes behind the first probe's
green, before an API rate limit ended it. Start the oil outpost before 0:48,
while green is still being built; at 1:02 it is already behind.

Reach errors were 48 of 193 failed calls. After a reach error, walk to the spot
the error names before the next placement. A failed place is a build turn.

## Order of work

1. Labs and pack lines first: 32 labs by 0:33, doubled by 1:01; all five pack
   lines sized for 48/min minimum, built for 55-70/min.
2. Start the three processing-unit blocks and three LDS rows at blue. Do not
   wait for purple.
3. Build purple and yellow as one mixed block feeding the same labs. The WR
   does both in one step.
4. Nine to ten refineries on advanced oil with cracking, 16 pumpjacks at 1600%,
   six plastic plants.
5. Build the silo inputs (LDS, processing units, rocket fuel) while
   `rocket-silo` researches, and set the silo recipe the tick it is placed.
6. Take research speed 1 and 2 before blue. With 16 labs the research floor
   barely fits without them.
7. Stock 1,000 steel and 1,000 concrete in chests before queueing
   `rocket-silo`. Do not take silo steel off a belt after the research.

## What to check

After every block, `fac stats` the pack and its key inputs, and compare
`made_10m` with the target above. A rate below the target at the phase deadline
is the next build, not a wait. Never sleep in a tool call to watch a line; the
game runs while you sleep. If two walks from one spot answer `no path`, you are
against terrain: step one tile each way, or let the harness free the body, and
never retry the same walk.
