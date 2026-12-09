"""D224: a study makes what it can and lists what it could not.

The user's rule, 9 December 2026: better something with an element missing
than nothing at all. And every known stop that a person can clear gets a
pop-up saying how.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
import typer

from sun_study import asking, cli
from sun_study.archicad import saving
from sun_study.archicad import site_analysis as site
from sun_study.archicad.connection import ArchicadConnection, ArchicadError, CommandFailedError
from sun_study.archicad.shadow_plans import (
    LEFT_OUT,
    PlanSet,
    ShadowPlanSettings,
    make_shadow_plan_stack,
    make_shadow_plans,
)
from tests.unit.test_shadow_plans import PlanTransport, _plans


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(asking.ASK_DIR_VAR, str(tmp_path))
    return tmp_path


def _shown(out: str) -> list[asking.Message]:
    return [one for one in map(asking.parse, out.splitlines()) if one is not None]


# -- the save -------------------------------------------------------------------


class Saving:
    """Archicad refusing the save ``refusals`` times, with ``front`` in front."""

    def __init__(self, refusals: int, front: str = "3DModel") -> None:
        self.refusals = refusals
        self.front = front
        self.saves = 0

    def run_tapir(self, command: str, _parameters: dict[str, Any] | None = None) -> Any:
        if command == "GetCurrentWindowType":
            return {"currentWindowType": self.front}
        assert command == "SaveProject"
        self.saves += 1
        if self.saves <= self.refusals:
            raise CommandFailedError("Failed to save the project: Archicad error -2130312310", -1)
        return {"success": True}


@pytest.fixture
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [0.0]
    monkeypatch.setattr(saving, "_clock", lambda: now[0])
    monkeypatch.setattr(saving, "_sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


@pytest.mark.usefixtures("no_waiting")
def test_from_the_window_a_refused_save_says_what_to_click_and_saves_once_it_can(
    window: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The communal open space run of 21 October 2026: the 3D window in
    front, the save refused, the sheets left without their tables."""
    archicad = Saving(refusals=3)
    saving.save_project(archicad)  # type: ignore[arg-type]
    assert archicad.saves == 4
    shown = _shown(capsys.readouterr().out)
    assert [one.kind for one in shown] == ["notice", "settled"]
    assert "3D window is in front" in shown[0].text


def test_without_a_window_a_refused_save_is_raised_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(asking.ASK_DIR_VAR, raising=False)
    archicad = Saving(refusals=1)
    with pytest.raises(ArchicadError):
        saving.save_project(archicad)  # type: ignore[arg-type]
    assert archicad.saves == 1


@pytest.mark.usefixtures("window", "no_waiting")
def test_a_save_that_never_goes_through_is_raised_after_the_wait() -> None:
    archicad = Saving(refusals=10_000, front="FloorPlan")
    with pytest.raises(ArchicadError):
        saving.save_project(archicad, wait_s=20)  # type: ignore[arg-type]
    assert archicad.saves == 1 + int(20 / saving.SAVE_PAUSE_S)


# -- the shadow plans ------------------------------------------------------------


class Refusing(PlanTransport):
    """A project that will not make the documents whose names hold ``word``."""

    def __init__(self, word: str) -> None:
        super().__init__()
        self.word = word

    def _answer(self, command: str, given: dict[str, Any]) -> dict[str, Any]:
        if command == "CreateDocumentFrom3D" and self.word in given["name"]:
            return {"error": {"code": -1, "message": "out of memory"}}
        return super()._answer(command, given)


def test_an_hour_archicad_refuses_is_left_out_and_the_others_made() -> None:
    transport = Refusing("12:00")
    made, said = make_shadow_plans(
        ArchicadConnection(transport),
        _plans([9, 12, 15]),
        settings=ShadowPlanSettings("04 | Shadow Diagrams"),
    )
    assert [one.plan.label for one in made] == ["9AM", "3PM"]
    (note,) = said
    assert note.startswith(LEFT_OUT) and "12:00" in note and "out of memory" in note


def test_with_not_one_hour_made_the_refusal_is_raised() -> None:
    with pytest.raises(ArchicadError, match="out of memory"):
        make_shadow_plans(
            ArchicadConnection(Refusing("Shadow Plan")),
            _plans([9, 12]),
            settings=ShadowPlanSettings("04 | Shadow Diagrams"),
        )


def test_a_row_archicad_refuses_is_left_out_of_the_stack_and_the_others_stack() -> None:
    transport = Refusing("LEP")
    stack, said = make_shadow_plan_stack(
        ArchicadConnection(transport),
        _plans([9, 12]),
        settings=ShadowPlanSettings("04 | Shadow Diagrams"),
        members=[
            PlanSet("EXISTING", "Shadow | EXISTING", 3),
            PlanSet("LEP", "Shadow | LEP", 4),
            PlanSet("PROPOSED", "Shadow | PROPOSED", 5),
        ],
    )
    assert [label for label, _ in stack.piles] == ["EXISTING", "PROPOSED"]
    assert any(note.startswith(f"{LEFT_OUT}the row 'LEP'") for note in said)


def test_the_run_lists_what_was_left_out_and_ends_partial(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_left_out", [])
    cli._note_made([f"{LEFT_OUT}Shadow | Shadow Plan 21 Jun 12:00: out of memory", "re-set 3"])
    with pytest.raises(typer.Exit) as ended:
        cli._finish_partial(cli._left_out)
    assert ended.value.exit_code == asking.PARTIAL_EXIT
    out = capsys.readouterr().out
    assert "finished, with 1 part missing" in out
    assert "- Shadow | Shadow Plan 21 Jun 12:00: out of memory" in out


def test_a_run_with_nothing_missing_ends_as_ever() -> None:
    cli._finish_partial([])


def test_a_drawing_step_that_fails_is_a_failure_not_the_end_of_the_study() -> None:
    def refused() -> bool:
        raise ArchicadError("refused")

    assert cli._step_failed(refused)
    assert cli._step_failed(lambda: True)
    assert not cli._step_failed(lambda: False)


# -- the worksheet that has to be opened by hand -------------------------------------


def test_the_new_worksheet_wait_is_a_pop_up_that_closes_once_it_is_open(
    window: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Four site runs in the logs sat on this with only the note to say so."""
    looks = iter([("", "FloorPlan", ""), ("", "FloorPlan", ""), ("WS", "Worksheet", "")])
    monkeypatch.setattr(site, "_standing_in", lambda _c: next(looks))
    monkeypatch.setattr(site, "_enter", lambda _c, _d: False)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    site._wait_until_in_front(object(), "WS", "Site | Context", wait_s=600, say=None)  # type: ignore[arg-type]
    shown = _shown(capsys.readouterr().out)
    assert [one.kind for one in shown] == ["notice", "settled"]
    assert "Site | Context" in shown[0].text and "Project Map" in shown[0].text


# -- the window ------------------------------------------------------------------


def test_the_box_at_the_end_lists_each_study_and_why() -> None:
    pytest.importorskip("tkinter", reason="this machine has no tkinter")
    from sun_study.app.window import failure_text

    text = failure_text(
        [
            ("Sun views", ["Archicad refused the fills"]),
            ("Site analysis (finished, with parts missing)", ["- the summary of controls"]),
        ]
    )
    assert text.splitlines()[0] == "Sun views:"
    assert "  Archicad refused the fills" in text
    assert "Site analysis (finished, with parts missing):" in text


# -- the sun views ---------------------------------------------------------------


def test_a_sun_view_hour_archicad_refuses_is_left_out_and_the_others_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import datetime as dt

    from sun_study.archicad import sun_eyes
    from sun_study.archicad.views import StoreyView

    zone = dt.timezone(dt.timedelta(hours=10))
    eyes = [
        sun_eyes.SunEye(
            when=dt.datetime(2026, 6, 21, hour, 0, tzinfo=zone),
            true_bearing_deg=0.0,
            project_bearing_deg=0.0,
            altitude_deg=30.0,
        )
        for hour in (9, 12, 15)
    ]

    class Archicad:
        def run_loriini(self, command: str, parameters: dict[str, Any]) -> Any:
            assert command == "CreateDocumentFrom3D"
            if "12:00" in parameters["name"]:
                raise CommandFailedError("refused", -1)
            return {"databaseId": {"guid": parameters["name"]}}

        def run_tapir(self, command: str, parameters: dict[str, Any]) -> Any:
            return {"executionResults": [{"success": True}]}

    monkeypatch.setattr(sun_eyes, "three_d_sources", lambda _c: [])
    monkeypatch.setattr(sun_eyes, "_document_item", lambda _c, name: name)
    monkeypatch.setattr(
        sun_eyes,
        "views_for_sources",
        lambda _c, sources, **_k: [StoreyView(0, name, f"NAV-{name}") for _, name in sources],
    )
    monkeypatch.setattr(sun_eyes, "_check", lambda response, _what: response)
    skipped: list[tuple[str, str]] = []
    made = sun_eyes.make_sun_eye_documents(
        Archicad(),  # type: ignore[arg-type]
        eyes,
        settings=sun_eyes.SunEyeSettings(layer_combination="combo"),
        skipped=skipped,
    )
    assert [eye.when.hour for eye, _view, _reused in made] == [9, 15]
    assert [label for label, _why in skipped] == [eyes[1].label]
