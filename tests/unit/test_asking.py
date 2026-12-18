"""D223: a study asks the window, and the window answers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sun_study import asking
from sun_study.asking import Answer, Choice, Message


def test_a_message_goes_out_on_one_line_and_comes_back_whole() -> None:
    sent = Message(
        "ask",
        "7-1",
        title="Already in the project: Shadow | ...",
        text="What should this run do with them?",
        detail=("Shadow | 21 Jun 09:00", "Shadow | Shadow Plans"),
        choices=(
            Choice("overwrite", "Build over them"),
            Choice("rename-old", "Keep them", "Shadow old |"),
        ),
        topic="Shadow |",
    )
    line = sent.encode()
    assert "\n" not in line and line.startswith(asking.MARK)
    assert line.isascii()
    assert asking.parse(line) == sent


def test_ordinary_lines_and_broken_ones_are_not_messages() -> None:
    assert asking.parse("  made 12 documents") is None
    assert asking.parse(asking.MARK + "{not json") is None
    assert asking.parse(asking.MARK + json.dumps({"kind": "shout"})) is None


def test_with_no_window_nothing_is_asked_or_shown(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(asking.ASK_DIR_VAR, raising=False)
    assert not asking.window_listening()
    assert asking.ask("t", "x", [Choice("a", "A")]) is None
    assert asking.notice("t", "x") is None
    asking.settled("1-1")
    assert capsys.readouterr().out == ""


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(asking.ASK_DIR_VAR, str(tmp_path))
    return tmp_path


def test_a_question_waits_for_the_window_to_answer(
    window: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def the_window_answers(_seconds: float) -> None:
        asked = asking.parse(capsys.readouterr().out.strip())
        assert asked is not None and asked.kind == "ask"
        asking.answer(window, asked.ident, Answer("rename-new", "Shadow 2 |"))

    monkeypatch.setattr(asking, "_sleep", the_window_answers)
    got = asking.ask("t", "x", [Choice("rename-new", "New", "Shadow 2 |")], topic="Shadow |")
    assert got == Answer("rename-new", "Shadow 2 |")
    assert list(window.iterdir()) == []  # the answer is taken, not left lying


def test_a_question_nobody_answers_is_cancelled(
    window: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [0.0]
    monkeypatch.setattr(asking, "_clock", lambda: now[0])
    monkeypatch.setattr(asking, "_sleep", lambda s: now.__setitem__(0, now[0] + s))
    assert asking.ask("t", "x", [Choice("a", "A")], wait_s=10) == Answer("cancel")


def test_a_notice_is_shown_and_then_taken_down(
    window: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ident = asking.notice("Close the dialog in Archicad", "Close it.")
    asking.settled(ident)
    shown, taken = (asking.parse(line) for line in capsys.readouterr().out.splitlines())
    assert shown is not None and shown.kind == "notice" and shown.ident == ident
    assert taken is not None and taken.kind == "settled" and taken.ident == ident
    assert shown.readable() == "  [Close the dialog in Archicad] Close it."


def test_a_later_study_on_the_same_prefix_is_answered_as_the_first() -> None:
    """The shadow diagram and its every-hour drawing share ``Shadow |``."""
    assert asking.repeat_answer(Answer("rename-new", "Shadow 2 |")) == Answer(
        "rename-new", "Shadow 2 |"
    )
    assert asking.repeat_answer(Answer("overwrite")) == Answer("overwrite")
    # The old set is already aside; what is there now is the first study's.
    assert asking.repeat_answer(Answer("rename-old", "Shadow old |")) == Answer("overwrite")


def test_a_topic_settled_without_asking_is_told_and_kept_unless_answered(
    window: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """D247: the context sheet found nothing under its prefix and asked
    nothing; the site sheet after it then asked about the context sheet's own
    output. The first study now tells the window, which answers the second."""
    asking.decided("Style 2 |", Answer("overwrite"))
    (told,) = (asking.parse(line) for line in capsys.readouterr().out.splitlines())
    assert told is not None and told.kind == "decided" and told.topic == "Style 2 |"
    assert told.readable() == ""

    answers: dict[str, Answer] = {}
    asking.keep_decided(answers, told)
    assert answers == {"Style 2 |": Answer("overwrite")}
    assert asking.repeat_answer(answers["Style 2 |"]) == Answer("overwrite")

    # A question already answered on the topic comes first.
    answers = {"Style 2 |": Answer("rename-new", "Style 3 |")}
    asking.keep_decided(answers, told)
    assert answers == {"Style 2 |": Answer("rename-new", "Style 3 |")}


def test_nothing_is_told_with_no_window(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(asking.ASK_DIR_VAR, raising=False)
    asking.decided("Shadow |", Answer("overwrite"))
    assert capsys.readouterr().out == ""
