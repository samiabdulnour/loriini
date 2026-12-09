"""D222: a command that needs a floor plan in front waits for one, if asked."""

from __future__ import annotations

import time
from typing import Any

import pytest
import typer

from sun_study import cli
from sun_study.archicad.connection import ArchicadError


class Front:
    """Answers ``GetCurrentWindowType`` from a script, one answer a call; an
    exception in the script is raised, as Archicad refuses with a dialog open."""

    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)
        self.asked = 0

    def run_tapir(self, command: str, _body: dict[str, Any]) -> dict[str, Any]:
        assert command == "GetCurrentWindowType"
        self.asked += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return {"currentWindowType": answer}


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A clock that moves only when the wait sleeps."""
    now = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


def test_a_floor_plan_in_front_goes_straight_on(clock: list[float]) -> None:
    front = Front("FloorPlan")
    cli._await_floor_plan(front, 0.0, "why")  # type: ignore[arg-type]
    assert front.asked == 1 and clock[0] == 0.0


def test_with_no_wait_a_layout_in_front_stops_the_run_at_once(
    clock: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    front = Front("Layout")
    with pytest.raises(typer.Exit) as stopped:
        cli._await_floor_plan(front, 0.0, "a 3D Document is made from the 3D window.")  # type: ignore[arg-type]
    assert stopped.value.exit_code == 2
    assert front.asked == 1 and clock[0] == 0.0
    assert "Layout in front. Click a floor plan tab first" in capsys.readouterr().err


def test_given_a_wait_the_run_starts_once_a_floor_plan_is_clicked(
    clock: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    """As on 4 November 2026, Run pressed with a layout in front: the run
    says what to click, waits, and goes on when it is clicked."""
    front = Front("Layout", "Layout", "3DModel", "FloorPlan")
    cli._await_floor_plan(front, 300.0, "why")  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert front.asked == 4
    assert "Click a floor plan tab: the run starts as soon as one is in front" in out
    assert "(waiting up to 5 min)" in out
    assert "a floor plan is in front; going on" in out
    assert clock[0] == pytest.approx(3 * cli.PLAN_POLL_S)


def test_a_wait_that_runs_out_stops_as_before(clock: list[float]) -> None:
    front = Front("Layout")
    with pytest.raises(typer.Exit):
        cli._await_floor_plan(front, 10.0, "why")  # type: ignore[arg-type]
    assert clock[0] >= 10.0


def test_a_dialog_open_is_waited_out_too(clock: list[float]) -> None:
    """Archicad refuses the question while a dialog is open; within the
    wait that is one more reason to wait, not a failed run."""
    busy = ArchicadError("Invalid program status (ongoing user input)")
    front = Front(busy, busy, "FloorPlan")
    cli._await_floor_plan(front, 60.0, "why")  # type: ignore[arg-type]
    assert front.asked == 3


def test_with_no_wait_a_refused_question_is_raised_as_it_was() -> None:
    front = Front(ArchicadError("Invalid program status (ongoing user input)"))
    with pytest.raises(ArchicadError):
        cli._await_floor_plan(front, 0.0, "why")  # type: ignore[arg-type]


def test_from_the_window_the_wait_is_a_pop_up_that_closes_itself(
    clock: list[float],
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """D223: the note at the foot of the window is where a run reports, not
    where a person looks; the pop-up is, and it goes once a plan is clicked."""
    from sun_study import asking

    monkeypatch.setenv(asking.ASK_DIR_VAR, str(tmp_path))
    front = Front("Layout", "Layout", "FloorPlan")
    cli._await_floor_plan(front, 300.0, "why")  # type: ignore[arg-type]
    said = [asking.parse(line) for line in capsys.readouterr().out.splitlines()]
    shown = [one for one in said if one is not None]
    assert [one.kind for one in shown] == ["notice", "settled"]
    assert shown[0].title == "Click a floor plan tab in Archicad"
    assert "Layout in front" in shown[0].text
