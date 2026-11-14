"""Timelapse framing and captions: the picture keeps the whole factory in view, and
captions name what happened during the run, at the tick it happened."""

from __future__ import annotations

from typing import Any

from factobot.timelapse import Box, milestone_events, next_frame


def test_the_frame_grows_to_hold_the_factory_and_never_shrinks() -> None:
    frame = next_frame(None, None, (10.0, 5.0))
    assert frame.center == (10.0, 5.0)
    assert round(frame.width / frame.height, 6) == round(16 / 9, 6)

    # An outpost far to the east: the frame zooms out over several frames.
    factory = Box(-20, -10, 300, 40)
    widths = []
    for _ in range(30):
        previous = frame
        frame = next_frame(frame, factory, (0.0, 0.0))
        assert frame.left <= previous.left and frame.right >= previous.right
        assert frame.top <= previous.top and frame.bottom >= previous.bottom
        assert round(frame.width / frame.height, 6) == round(16 / 9, 6)
        widths.append(frame.width)
    assert widths[0] < widths[-1] / 2, "it moved there in one jump"
    assert frame.left <= factory.left and frame.right >= factory.right - 0.5
    assert frame.top <= factory.top and frame.bottom >= factory.bottom

    # The factory loses its outpost: the picture stays where it was.
    assert next_frame(frame, Box(0, 0, 40, 30), (0.0, 0.0)) == frame


def _frame(
    tick: int, counts: dict[str, int], automated: dict[str, int], **more: Any
) -> dict[str, Any]:
    return {"tick": tick, "counts": counts, "automated": automated, **more}


def test_captions_name_each_first_at_its_own_tick() -> None:
    frames = [
        _frame(0, {}, {}),
        _frame(1800, {"generator": 1}, {}),
        _frame(3600, {"generator": 2, "assembling-machine": 1}, {"automation-science-pack": 3100}),
        _frame(5400, {"generator": 2, "rocket-silo": 1}, {}, rocket_launched_tick=5300),
    ]
    events = [(event.frame, event.tick, event.title) for event in milestone_events(frames)]
    assert events == [
        (1, 1800, "Steam power online"),
        (2, 3600, "First assembling machine"),
        (2, 3100, "Red science automated"),
        (3, 5400, "Rocket silo built"),
        (3, 5300, "Rocket launched"),
    ]


def test_a_run_from_a_save_gets_no_caption_for_what_it_already_had() -> None:
    frames = [
        _frame(900_000, {"generator": 4, "lab": 10}, {"automation-science-pack": 200_000}),
        _frame(
            901_800,
            {"generator": 4, "lab": 10, "pumpjack": 2},
            {"automation-science-pack": 200_000},
        ),
    ]
    assert [event.title for event in milestone_events(frames)] == ["Oil pumping"]
