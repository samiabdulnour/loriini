"""The term this build runs under, and what it does and does not say.

Two properties, and they pull in opposite directions, which is why both are
pinned here rather than left to whoever edits ``licence.py`` next.

*Silent while valid.* Nothing counts down. A tool that warns about its own
expiry every run is noise on a tool somebody uses twice a week for a year, and
the term is not the subject of the software.

*Plain when it fires.* The person it stops is an architect on a deadline. A
build that refuses to run and says why costs them a phone call; one that
refuses and pretends to be broken costs them a day.
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from sun_study import AUTHOR, licence, licence_public_key
from sun_study.cli import app

runner = CliRunner()


# The build now carries a public key (licence_public_key.py), and a keyed build
# asks for its key before the term applies -- test_licence_keys covers that.
# These tests are about the term itself, so they run as the build without keys.
@pytest.fixture(autouse=True)
def _a_build_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(licence_public_key, "PUBLIC_KEY", None)
    monkeypatch.setattr(licence_public_key, "SERVICE", None)


# Two of the tests below reach the window, and reaching it imports tkinter,
# which the Linux runners do not carry. The rest of this module is about the
# term and has nothing to do with Tk, so the skip is per test rather than over
# the file.
def _tkinter_imports() -> bool:
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    return True


needs_tk = pytest.mark.skipif(not _tkinter_imports(), reason="this machine has no tkinter")


def test_the_build_runs_up_to_the_last_day_of_its_term() -> None:
    assert not licence.has_expired(dt.date(2026, 12, 31))


def test_the_build_stops_on_the_date_itself() -> None:
    """The date is the end of the term, not the last day of it."""
    assert licence.has_expired(dt.date(2027, 1, 1))
    assert licence.has_expired(dt.date(2027, 6, 30))


def test_check_is_silent_inside_the_term() -> None:
    """Raises nothing -- the run proceeds as though this module were not
    there."""
    licence.check(dt.date(2026, 12, 31))


def test_check_raises_once_the_term_is_over() -> None:
    with pytest.raises(licence.LicenceExpiredError):
        licence.check(dt.date(2027, 1, 2))


def test_what_it_says_names_the_date_the_reason_and_who_to_ask() -> None:
    """Everything needed to act on it, and nothing that reads as a fault to be
    worked around: there is no setting to change and no bug to report."""
    said = licence.explain()

    assert "01 January 2027" in said
    assert AUTHOR in said
    assert "licence" in said.lower()
    assert "Nothing is wrong with the model" in said


# ---------------------------------------------------------------------------
# Silent while valid. The half that is easy to break by accident.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("command", ["--help", "rulesets"])
def test_nothing_on_screen_mentions_the_term(command: str) -> None:
    """A banner, a countdown or a line in --help would all be regressions.

    The tool is inside its term when this suite runs, and inside its term it
    must look exactly as it did before the term existed.
    """
    invocation = runner.invoke(app, [command])

    assert invocation.exit_code == 0
    lowered = invocation.output.lower()
    for word in ("licence", "license", "expire", "expiry", "2027"):
        assert word not in lowered, f"{word!r} reached the screen inside the term"


def test_the_expiry_is_not_advertised_in_any_command_help() -> None:
    """Not on the commands a colleague runs either -- --help is read far more
    often than it is written, and one stray line there is the whole warning
    this is meant not to give."""
    for command in ("massing", "archicad-run", "run", "info"):
        invocation = runner.invoke(app, [command, "--help"])
        assert invocation.exit_code == 0
        assert "2027" not in invocation.output
        assert "licence" not in invocation.output.lower()


# ---------------------------------------------------------------------------
# The entry points. Both doors, because the packaged build uses both.
# ---------------------------------------------------------------------------
EXPIRED_CLOCK = """
import datetime as dt
from sun_study import licence, licence_public_key

licence_public_key.PUBLIC_KEY = None
licence_public_key.SERVICE = None

class Frozen(dt.date):
    @classmethod
    def today(cls):
        return cls(2027, 3, 1)

dt.date = Frozen
licence.dt.date = Frozen
"""


def _run_entry_point(entry: str) -> subprocess.CompletedProcess[str]:
    """The real ``main`` of one entry point, with the clock wound forward."""
    script = f"{EXPIRED_CLOCK}\n{entry}\n"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_the_command_line_refuses_and_says_why() -> None:
    """A non-zero exit, so a scripted run cannot mistake it for a study that
    found nothing, and the reason on stderr where a script's log keeps it."""
    finished = _run_entry_point(
        "import sys; sys.argv = ['sun-study', 'rulesets']\n"
        "from sun_study.cli import main\n"
        "try:\n"
        "    main()\n"
        "except SystemExit as stop:\n"
        "    print('exit', stop.code)\n"
    )

    assert "01 January 2027" in finished.stderr
    assert AUTHOR in finished.stderr
    assert "exit 4" in finished.stdout


def test_an_expired_build_stops_before_it_opens_anything() -> None:
    """Before the banner and before any Archicad call.

    A build past its term must not get as far as reading somebody's project,
    let alone writing to it -- so the refusal happens at the door rather than
    in the middle of a run that has already rearranged their layers.
    """
    finished = _run_entry_point(
        "import sys; sys.argv = ['sun-study', 'archicad-info']\n"
        "from sun_study.cli import main\n"
        "try:\n"
        "    main()\n"
        "except SystemExit:\n"
        "    pass\n"
    )

    assert "01 January 2027" in finished.stderr
    assert "port" not in finished.stdout.lower(), "it should never have reached Archicad"


def test_the_window_child_process_refuses_too() -> None:
    """A run launched from the window starts at the packaged executable's own
    entry, not at ``sun-study``, and has to be refused there all the same."""
    finished = _run_entry_point(
        "import os, sys\n"
        "os.environ['SUN_STUDY_RUN_CLI'] = '1'\n"
        "sys.frozen = True\n"
        "sys.argv = ['sun-study', 'rulesets']\n"
        "from sun_study.app.__main__ import main\n"
        "try:\n"
        "    main()\n"
        "except SystemExit as stop:\n"
        "    print('exit', stop.code)\n"
    )

    assert "01 January 2027" in finished.stderr
    assert "exit 4" in finished.stdout


def test_a_window_run_that_crashes_says_so_and_ends(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Escaped, the exception reached the packaged bootloader, which put up a
    box nobody could see and kept the run -- and the window's Stop -- alive
    behind it (the sample's IFC export, D244)."""
    from sun_study import cli
    from sun_study.app import __main__ as entry

    def crash() -> None:
        raise PermissionError(5, "Access is denied", r"C:\Program Files\Graphisoft\QA")

    monkeypatch.setenv("SUN_STUDY_RUN_CLI", "1")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["Loriini.exe", "ifc-export"])
    monkeypatch.setattr(licence, "check", lambda **_kw: None)
    monkeypatch.setattr(cli, "app", crash)

    with pytest.raises(SystemExit) as ended:
        entry.main()

    assert ended.value.code == 1
    said = capsys.readouterr().err
    assert "PermissionError" in said and "Access is denied" in said


def test_a_stop_that_escapes_ends_the_run_as_a_stop(capsys: pytest.CaptureFixture[str]) -> None:
    from sun_study.app import __main__ as entry

    def stopped() -> None:
        raise KeyboardInterrupt("stopped by signal 2")

    with pytest.raises(SystemExit) as ended:
        entry._run_heard(stopped)

    assert ended.value.code == 130 and "stopped." in capsys.readouterr().err


def test_a_run_that_ends_itself_keeps_its_own_code() -> None:
    from sun_study.app import __main__ as entry

    def partial() -> None:
        raise SystemExit(3)

    with pytest.raises(SystemExit) as ended:
        entry._run_heard(partial)

    assert ended.value.code == 3


@needs_tk
def test_the_window_says_it_in_a_box_and_never_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    """The half a print cannot reach.

    A gui-script has no console, so an expired build that only printed would
    look like an executable that does nothing when double-clicked -- which is
    precisely the inscrutable failure this is meant not to be.
    """
    from sun_study.app import __main__ as entry

    monkeypatch.setattr(licence, "has_expired", lambda today=None: True)

    said: list[str] = []
    monkeypatch.setattr(entry, "_say_and_stop", said.append)

    opened = []
    monkeypatch.setattr("sun_study.app.window.launch", lambda: opened.append(True), raising=False)

    entry.main()

    assert said and "01 January 2027" in said[0]
    assert not opened, "an expired build must not get as far as a window"


@needs_tk
def test_the_window_opens_as_normal_inside_the_term(monkeypatch: pytest.MonkeyPatch) -> None:
    """The other side of it, so a broken check cannot lock everybody out."""
    from sun_study.app import __main__ as entry

    monkeypatch.setattr(licence, "has_expired", lambda today=None: False)

    opened = []
    # `launch` takes the study a palette button asked for, and a plain run
    # passes nothing. Recorded rather than ignored, so this also pins that an
    # ordinary start does not arrive preselected.
    monkeypatch.setattr("sun_study.app.window.launch", lambda study="": opened.append(study))
    monkeypatch.setattr(sys, "argv", ["Loriini.exe"])

    entry.main()

    assert opened == [""], "opened, and not preselected to any one study"


# ---------------------------------------------------------------------------
# The terms, which are a different question from the term and are answered on
# request rather than never.
# ---------------------------------------------------------------------------
def test_the_summary_says_what_somebody_may_actually_do_with_it() -> None:
    """The question a colleague has is "may I give this to the consultant".
    The clauses that answer it are the ones that have to be in there."""
    said = " ".join(licence.SUMMARY).lower()

    assert "source-available" in said
    assert "paid licence" in said
    assert "written permission" in said
    assert "no warranty" in said


@pytest.mark.parametrize("clause", licence.SUMMARY + licence.TERMS_SUMMARY)
def test_the_summary_never_mentions_the_term(clause: str) -> None:
    """The silence, in the one place it would be easiest to break.

    An info box a person opens to read the licence must not be where they
    learn the build stops working in a year. That is the countdown this
    module refuses to give, and a date on a screen nobody was looking at it
    for is exactly the nag the docstring rules out.
    """
    lowered = clause.lower()
    for word in ("expire", "expiry", "2027", "term ends", "stops running"):
        assert word not in lowered, f"{word!r} reached the licence summary"


def test_the_full_text_is_the_file_itself() -> None:
    """The summary is a summary and says so; this is what it summarises."""
    whole = licence.full_text()

    assert whole is not None, "a checkout has a LICENSE file at its root"
    assert "SOURCE-AVAILABLE LICENCE" in whole
    assert "NO WARRANTY" in whole


def test_a_build_that_takes_keys_shows_the_terms_it_was_sold_under(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A keyed build was bought. Its user agreed to the terms at the checkout,
    not to the licence on the source, and the box must not tell them
    otherwise."""
    monkeypatch.setattr(licence_public_key, "PUBLIC_KEY", "ab" * 32)

    said = " ".join(licence.summary()).lower()
    assert licence.summary() == licence.TERMS_SUMMARY
    assert "per seat" in said
    assert "fourteen days" in said
    assert "not validated for submission" in said
    assert "czech republic" in said
    for gone in ("paid licence", "source-available", "written permission"):
        assert gone not in said, f"{gone!r} is the source licence"
    assert "mit" not in said.replace(",", " ").replace(".", " ").split()

    whole = licence.full_text()
    assert whole is not None, "a checkout has site/terms.html"
    assert whole.startswith("Loriini: the licence terms, as at https://loriini.app/terms")
    assert "governed by the law of the Czech Republic" in " ".join(whole.split())
    assert "SOURCE-AVAILABLE LICENCE" not in whole


def test_a_build_without_keys_keeps_the_source_licence() -> None:
    """The checkout itself, under the fixture above: the source licence still
    governs the source, and the box still says so."""
    assert licence.summary() == licence.SUMMARY


def test_the_terms_text_reads_as_a_text_file() -> None:
    """Headings underlined, items numbered, links spelt out, and nothing from
    the page's navigation."""
    from sun_study import terms

    text = terms.text()
    assert text is not None
    assert "LICENCE TERMS\n=============" in text
    assert "1. What is licensed\n-------------------" in text
    assert "privacy note\n(https://loriini.app/privacy)" in text or (
        "privacy note (https://loriini.app/privacy)" in text
    )
    assert "Home" not in text.split("\n")[:3]
    assert max(len(line) for line in text.splitlines()) <= terms.WIDTH + 3


def test_a_build_without_the_file_still_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """A licence file that did not make it into a bundle costs the button
    that shows it, and nothing else: the window still opens and the summary
    is still in the executable."""
    monkeypatch.setattr(licence, "file", lambda: None)

    assert licence.full_text() is None
    assert licence.SUMMARY


@needs_tk
def test_the_info_box_says_the_terms_and_not_the_date(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both halves in one place, because they are one decision.

    The box exists to answer "what may I do with this, and whose data is on
    my sheet". It is not where the build's own term gets announced.
    """
    import tkinter as tk

    from sun_study.app import about, theme

    try:
        root = tk.Tk()
    except tk.TclError:  # pragma: no cover - a machine with no display
        pytest.skip("no display for Tk")
    root.withdraw()
    theme.apply(root)
    box = about.show(root)
    try:
        said = _text_of(box)
        assert "Source-available" in said
        assert f"{licence.EXPIRES:%Y}" not in said
        for word in ("expire", "expiry", "licence period"):
            assert word not in said.lower()
    finally:
        box._close()
        root.destroy()


def _text_of(widget: object) -> str:
    """Every word under a widget. The box is forty labels and what matters is
    that a sentence did or did not reach the screen."""
    import tkinter as tk

    said = []
    for child in widget.winfo_children():  # type: ignore[attr-defined]
        try:
            text = child.cget("text")
        except tk.TclError:  # pragma: no cover - a widget with no text option
            text = ""
        if text:
            said.append(str(text))
        said.append(_text_of(child))
    return "\n".join(said)
