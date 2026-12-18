"""D223: the pop-ups a study puts up, and what it does with the answers."""

from __future__ import annotations

import gc
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import typer

from sun_study import asking, cli
from sun_study.archicad import connection as wire
from sun_study.archicad import naming
from sun_study.archicad.connection import ArchicadConnection, CommandFailedError
from sun_study.asking import Answer, Choice, Message
from tests.unit.test_existing_output import Project

# -- an open dialog in Archicad -------------------------------------------


class _DialogOpen:
    """Archicad with Layer Settings open for ``refusals`` requests."""

    def __init__(self, refusals: int) -> None:
        self.refusals = refusals
        self.sent = 0

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.sent += 1
        if self.sent <= self.refusals:
            return {
                "succeeded": False,
                "error": {"code": wire.BUSY_STATUS_CODE, "message": "Invalid program status"},
            }
        return {"succeeded": True, "result": {"ok": True}}


def test_from_the_window_an_open_dialog_is_waited_out_with_a_pop_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(asking.ASK_DIR_VAR, str(tmp_path))
    monkeypatch.setattr(wire, "_sleep", lambda _s: None)
    monkeypatch.setattr(wire, "_clock", lambda: 0.0)
    transport = _DialogOpen(refusals=5)
    assert ArchicadConnection(transport).run_official("API.GetProjectInfo") == {"ok": True}
    assert transport.sent == 6
    shown = [asking.parse(line) for line in capsys.readouterr().out.splitlines()]
    assert [one.kind for one in shown if one] == ["notice", "settled"]
    assert shown[0] is not None and "Close the dialog in Archicad" in shown[0].title


def test_without_a_window_an_open_dialog_still_fails_at_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(asking.ASK_DIR_VAR, raising=False)
    transport = _DialogOpen(refusals=5)
    with pytest.raises(CommandFailedError, match="Close the dialog in Archicad"):
        ArchicadConnection(transport).run_official("API.GetProjectInfo")
    assert transport.sent == 1
    assert capsys.readouterr().out == ""


def test_a_dialog_left_open_past_the_wait_still_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(asking.ASK_DIR_VAR, str(tmp_path))
    ticks = iter(range(0, 10_000))
    monkeypatch.setattr(wire, "_sleep", lambda _s: None)
    monkeypatch.setattr(wire, "_clock", lambda: float(next(ticks)))
    with pytest.raises(CommandFailedError):
        ArchicadConnection(_DialogOpen(refusals=100_000)).run_official("API.GetProjectInfo")


# -- earlier output under the prefix --------------------------------------


@pytest.fixture
def shadow_run(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(cli, "_settled_prefixes", set())
    monkeypatch.delenv(cli.IF_EXISTS_VAR, raising=False)
    monkeypatch.delenv(asking.ASK_DIR_VAR, raising=False)
    naming.set_prefix("Shadow |")
    yield
    naming.set_prefix(naming.DEFAULT_PREFIX)


def _answered(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answer: Answer) -> list[Any]:
    """A window that answers every question with ``answer``; what it was asked."""
    asked: list[Any] = []
    monkeypatch.setenv(asking.ASK_DIR_VAR, str(tmp_path))

    def ask(title: str, text: str, choices: Any, **kw: Any) -> Answer:
        asked.append((title, text, list(choices), kw))
        return answer

    monkeypatch.setattr(asking, "ask", ask)
    return asked


@pytest.mark.usefixtures("shadow_run")
def test_from_the_command_line_nothing_is_looked_up_and_the_run_builds_over_as_before() -> None:
    project = Project()
    cli._settle_existing(project)  # type: ignore[arg-type]
    assert project.calls == []
    assert naming.prefix() == "Shadow |"


@pytest.mark.usefixtures("shadow_run")
def test_the_window_offers_the_three_choices_with_free_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = _answered(monkeypatch, tmp_path, Answer("overwrite"))
    cli._settle_existing(Project())  # type: ignore[arg-type]
    ((title, text, choices, kw),) = asked
    assert "Shadow |" in title and "1 layouts" in text
    assert [one.key for one in choices] == ["overwrite", "rename-old", "rename-new"]
    # ``Shadow 2 |`` is taken in the project, so the next is offered.
    assert [one.field for one in choices] == ["", "Shadow old |", "Shadow 3 |"]
    assert kw["topic"] == "Shadow |"
    assert "this run builds over them" in capsys.readouterr().out


@pytest.mark.usefixtures("shadow_run")
def test_a_new_name_chosen_is_the_prefix_the_run_goes_on_under(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _answered(monkeypatch, tmp_path, Answer("rename-new", "Shadow  Trial |"))
    project = Project()
    cli._settle_existing(project)  # type: ignore[arg-type]
    assert naming.prefix() == "Shadow Trial |"
    assert not [call for call in project.calls if call[0].startswith("Rename")]
    # Asked once a process: a second connection does not ask again.
    cli._settle_existing(project)  # type: ignore[arg-type]


@pytest.mark.usefixtures("shadow_run")
def test_keeping_the_old_set_renames_it_and_the_run_keeps_its_prefix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _answered(monkeypatch, tmp_path, Answer("rename-old", "Shadow SSDA |"))
    project = Project()
    cli._settle_existing(project)  # type: ignore[arg-type]
    assert naming.prefix() == "Shadow |"
    renamed = [p for c, p in project.calls if c == "RenameDatabase"]
    assert {"Shadow SSDA | 21 Jun", "Shadow SSDA | 21 Jun 09:00"} <= {p["name"] for p in renamed}
    assert "8 of 8 renamed 'Shadow SSDA | ...'" in capsys.readouterr().out


@pytest.mark.usefixtures("shadow_run")
def test_a_name_that_would_still_be_found_is_replaced_by_the_proposal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _answered(monkeypatch, tmp_path, Answer("rename-old", "Shadow | old"))
    project = Project()
    cli._settle_existing(project)  # type: ignore[arg-type]
    assert "will not do as a name" in capsys.readouterr().out
    names = {p["name"] for c, p in project.calls if c == "RenameDatabase"}
    assert "Shadow old | 21 Jun" in names


@pytest.mark.usefixtures("shadow_run")
def test_cancel_stops_the_run_before_anything_is_made(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _answered(monkeypatch, tmp_path, Answer("cancel"))
    project = Project()
    with pytest.raises(typer.Exit) as stopped:
        cli._settle_existing(project)  # type: ignore[arg-type]
    assert stopped.value.exit_code == asking.CANCELLED_EXIT
    assert not [call for call in project.calls if call[0].startswith("Rename")]


@pytest.mark.usefixtures("shadow_run")
def test_the_command_line_can_say_the_same_without_being_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(cli.IF_EXISTS_VAR, "rename-new")
    cli._settle_existing(Project())  # type: ignore[arg-type]
    assert naming.prefix() == "Shadow 3 |"


# -- the window's side ----------------------------------------------------


def test_a_failed_runs_pop_up_shows_its_last_worded_lines() -> None:
    # The window imports tkinter, which the Linux runners do not have.
    pytest.importorskip("tkinter", reason="this machine has no tkinter")
    from sun_study.app.window import last_words

    lines = [
        "── Shadow diagram ──",
        "sun-study shadow-plans --port 19723",
        "",
        "  made 12 documents",
        Message("notice", "1-1", title="t", text="x").encode(),
        "  Archicad refused the fills: Invalid program status",
        "",
    ]
    assert last_words(lines) == [
        "made 12 documents",
        "Archicad refused the fills: Invalid program status",
    ]


@pytest.fixture
def root() -> Any:
    tk = pytest.importorskip("tkinter", reason="this machine has no tkinter")
    try:
        window = tk.Tk()
    except tk.TclError:  # pragma: no cover - a machine with no display
        pytest.skip("no display for Tk")
    window.withdraw()
    from sun_study.app import theme

    theme.apply(window)
    yield window
    window.destroy()
    del window
    gc.collect()


def _question() -> Message:
    return Message(
        "ask",
        "9-1",
        title="Already in the project: Shadow | ...",
        text="What should this run do with them?",
        choices=(
            Choice("overwrite", "Build over them"),
            Choice("rename-old", "Keep them, renamed to", "Shadow old |"),
            Choice("rename-new", "Leave them, and name this run's output", "Shadow 2 |"),
        ),
        topic="Shadow |",
    )


def test_the_question_answers_the_choice_with_its_name(root: Any) -> None:
    from sun_study.app import popups

    got: list[Answer] = []
    box = popups.Question(root, _question(), on_answer=got.append)
    box.choice.set("rename-new")
    box.fields["rename-new"].set("  Shadow   Trial | ")
    box._go()
    assert got == [Answer("rename-new", "Shadow Trial |")]


def test_the_question_refuses_a_name_that_will_not_do(root: Any) -> None:
    from sun_study.app import popups
    from sun_study.archicad.existing import other_prefix_problem

    got: list[Answer] = []
    box = popups.Question(
        root, _question(), on_answer=got.append, check=lambda t: other_prefix_problem("Shadow |", t)
    )
    box.choice.set("rename-old")
    box.fields["rename-old"].set("Shadow | old")
    box._go()
    assert got == []
    assert "will not do" in str(box.problem.cget("text"))
    box._cancel()
    assert got == [Answer("cancel")]


def test_a_notice_offers_stop(root: Any) -> None:
    from sun_study.app import popups

    stopped: list[bool] = []
    box = popups.Notice(
        root,
        Message("notice", "9-2", title="Close the dialog in Archicad", text="Close it."),
        on_stop=lambda: stopped.append(True),
    )
    box._stop()
    assert stopped == [True]


@pytest.mark.usefixtures("shadow_run")
def test_a_name_already_in_use_is_not_where_the_old_set_goes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ``Shadow 2 |`` is in the project already (D238): renamed onto it, the
    # earlier set would be mixed into that one.
    _answered(monkeypatch, tmp_path, Answer("rename-old", "Shadow 2 |"))
    project = Project()
    cli._settle_existing(project)  # type: ignore[arg-type]
    assert "is in the project already" in capsys.readouterr().out
    names = {p["name"] for c, p in project.calls if c == "RenameDatabase"}
    assert "Shadow old | 21 Jun" in names
    assert not any(name.startswith("Shadow 2 |") for name in names)


def test_the_ifc_export_does_not_ask_about_output_it_does_not_make(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It makes QA_ groups and files, nothing under the prefix; asked from the
    window, its "Keep them, renamed" would have renamed a solar study (D244)."""
    from typer.testing import CliRunner

    from sun_study.archicad.connection import ArchicadError

    asked: list[Any] = []
    monkeypatch.setattr(cli, "_settle_existing", asked.append)

    class NoArchicad:
        def __getattr__(self, _name: str) -> Any:
            def refuse(*_args: Any, **_kwargs: Any) -> Any:
                raise ArchicadError("no Archicad here")

            return refuse

    monkeypatch.setattr(cli, "_open_connection", lambda *_a, **_k: NoArchicad())

    CliRunner().invoke(cli.app, ["ifc-export", "--apartment-layer", "Zones - Apartments"])

    assert asked == []


@pytest.mark.usefixtures("shadow_run")
def test_a_prefix_with_nothing_under_it_is_told_to_the_window_as_built_over(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """D247: the window ran the context sheet and then the site sheet under
    'Style 2 |'; the first found nothing and asked nothing, the second asked
    about the first one's sheets. The first now tells the window."""
    asked = _answered(monkeypatch, tmp_path, Answer("overwrite"))
    naming.set_prefix("Style 2 |")
    cli._settle_existing(Project())  # type: ignore[arg-type]
    assert asked == []
    told = [asking.parse(line) for line in capsys.readouterr().out.splitlines()]
    assert [(one.kind, one.topic) for one in told if one] == [("decided", "Style 2 |")]
