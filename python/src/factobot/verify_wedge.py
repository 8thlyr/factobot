"""Replay the 11/15 cliff in a throwaway seed-1 world.

The body stopped at (214.12, 321.79), 0.01 tiles from the cliff at (214, 322.5),
where the pathfinder refused every route. A walk away from the cliff must end
`done` and move the body. This boots the game; it is not part of `mise run test`.
"""

from __future__ import annotations

from factobot.harness import start_world


def main() -> int:
    with start_world(seed=1, speed=20) as world:
        world.lua(
            "game.surfaces[1].request_to_generate_chunks({214.12, 321.79}, 2); "
            "game.surfaces[1].force_generate_chunk_requests(); "
            "storage.agent.character.teleport({214.12, 321.79})"
        )
        job = world.agent.call("walk", {"x": 0, "y": 320})
        done = world.agent.call("wait", {"id": job["id"], "timeout": 120})
        print(done)
        if done.get("state") != "done" or done.get("distance_walked", 0) <= 1:
            print("FAIL: the body did not walk clear of the cliff")
            return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
