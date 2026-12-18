"""A run goes into the Archicad project it was started for, or nowhere.

The window passes the port it read at Refresh. If that Archicad had closed by
the time Run was pressed, the command fell through to "the one Archicad that
is running" -- another project -- switched its layers, drew its sheets and
saved it. These pin the two things that stop that: a port somebody named is
never traded for another, and a run told which project it is for reads the
name before it does anything else.

Every Archicad here is a small HTTP server on a port of its own that writes
down what it is asked, so "touched nothing" is something the test can read.
"""

from __future__ import annotations

import contextlib
import http.server
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

import pytest
import typer
from typer.testing import CliRunner

import sun_study.cli as cli
from sun_study.archicad import naming
from sun_study.archicad.connection import (
    DEFAULT_PORT,
    UNTITLED,
    ArchicadNotRunningError,
    HttpTransport,
    find_instances,
    is_project,
    project_identity,
)

runner = CliRunner()

#: Nothing listens here: a port below 1024 nobody has bound.
GONE = 1

TOWER = "C:/Jobs/2401/Tower.pln"
DEPOT = "C:/Jobs/2377/Depot.pln"
PROJECT_A: dict[str, Any] = {"projectName": "Tower", "projectPath": TOWER, "isUntitled": False}
PROJECT_B: dict[str, Any] = {"projectName": "Depot", "projectPath": DEPOT, "isUntitled": False}
LAST_MONTHS_COPY: dict[str, Any] = {
    "projectName": "Tower",
    "projectPath": "C:/Jobs/2401/Archive/Tower.pln",
    "isUntitled": False,
}
NEVER_SAVED: dict[str, Any] = {"isUntitled": True}

#: What the port scan asks of an Archicad, and all a stopped run may have
#: asked of one it was not started for: whether it is there, and its name.
THE_SCAN = {"API.IsAlive", "GetProjectInfo"}

#: The eight commands the window runs, each with the least it will start on.
WINDOW_COMMANDS: dict[str, list[str]] = {
    "massing": ["--timezone", "Australia/Sydney", "--export", "native"],
    "archicad-run": ["--timezone", "Australia/Sydney"],
    "shadow-plans": ["--layer-combination", "01 | Plans - DA"],
    "shadows": [],
    "sun-views": [],
    "site": ["1 Test St, Newtown NSW 2042"],
    "yield": [],
    "ifc-export": ["--apartment-layer", "06 | Zone.Units"],
}


class Archicad:
    """One fake Archicad: its port, and every command it has been sent."""

    def __init__(self, port: int, asked: list[str]) -> None:
        self.port = port
        self.asked = asked


@contextlib.contextmanager
def archicad(info: dict[str, Any] | None) -> Iterator[Archicad]:
    """An Archicad with this project open; ``None`` for one that will not say."""
    asked: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            add_on = (payload.get("parameters") or {}).get("addOnCommandId") or {}
            name = add_on.get("commandName") or payload.get("command")
            asked.append(name)
            answer: dict[str, Any] = {}
            if name == "API.IsAlive":
                body = {"succeeded": True, "result": {"isAlive": True}}
            elif name == "GetProjectInfo" and info is None:
                body = {"succeeded": False, "error": {"code": 1, "message": "no"}}
            else:
                if name == "GetAddOnVersion":
                    answer = {"version": "1.5.8"}
                elif name == "GetProjectInfo":
                    answer = dict(info or {})
                body = {"succeeded": True, "result": {"addOnCommandResponse": answer}}
            encoded = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            """Silence: ``http.server`` names the parameter, not this."""

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Archicad(int(server.server_address[1]), asked)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def names_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """A command files its layers under the study it is, and the name stays
    set after it: left as ``yield`` set it, the next file's sun views were
    named for the Yield."""
    for kept in ("_prefix", "_context_prefix", "_day"):
        monkeypatch.setattr(naming, kept, getattr(naming, kept))


@pytest.fixture
def running(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The ports the scan looks at: the fakes a test adds, and never the
    machine's own. A test must not reach the Archicad somebody has open."""
    ports: list[int] = []
    monkeypatch.setattr(
        cli, "find_instances", lambda *a, **k: find_instances(ports=list(ports), **k)
    )
    return ports


@pytest.fixture
def nothing_on_the_default_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first Archicad started has closed, whatever this machine has open."""

    class NotThere(HttpTransport):
        def send(self, payload: dict[str, Any]) -> dict[str, Any]:
            if self.port == DEFAULT_PORT:
                raise ArchicadNotRunningError("Could not reach Archicad's JSON API")
            return super().send(payload)

    monkeypatch.setattr(cli, "HttpTransport", NotThere)


#: One command that only connects, so a run that is let through can be seen to
#: have been: the real ones go on to an export no fake can answer.
connecting = typer.Typer()


@connecting.command()
def connect(
    port: Annotated[int, typer.Option("--port")] = DEFAULT_PORT,
    expect_project: cli.ExpectProject = None,
) -> None:
    cli._connect(port, switch_database=False)
    typer.echo("CONNECTED")


@connecting.command()
def other() -> None:
    """Only so ``connect`` is a command with a name, as the real ones are."""


def started_for(*args: str) -> Any:
    return runner.invoke(connecting, ["connect", *args])


# -- a port somebody named is that Archicad and no other -------------------------


@pytest.mark.parametrize("command", WINDOW_COMMANDS)
def test_a_run_given_a_port_whose_archicad_has_gone_stops_and_touches_nothing(
    command: str, running: list[int], tmp_path: Path
) -> None:
    """Even with another Archicad running, which is the case that did the
    damage: it was the only one left, so the run went into it."""
    extra = ["--out", str(tmp_path)] if command == "site" else []
    with archicad(PROJECT_B) as still_open:
        running.append(still_open.port)
        result = runner.invoke(
            cli.app, [command, *WINDOW_COMMANDS[command], *extra, "--port", str(GONE)]
        )

    assert result.exit_code == 2, result.output
    said = " ".join(result.output.split())
    assert f"Nothing is answering on port {GONE}" in said
    assert "the Archicad this run was started for is no longer there" in said
    assert "no other Archicad was touched" in said
    assert "Press Refresh" in said
    assert f"Still running, and not touched: port {still_open.port} -- Depot" in said
    assert "using the one Archicad that is running" not in said
    assert set(still_open.asked) <= THE_SCAN, "the other project was only asked its name"


def test_a_port_named_is_held_to_even_when_it_is_the_default_one(
    running: list[int], nothing_on_the_default_port: None
) -> None:
    """The window always names its port, and the first Archicad started is on
    the default. Typed out, 19723 is as much a choice as any other."""
    with archicad(PROJECT_B) as still_open:
        running.append(still_open.port)
        result = started_for("--port", str(DEFAULT_PORT))

    assert result.exit_code == 2, result.output
    assert "CONNECTED" not in result.output
    assert set(still_open.asked) <= THE_SCAN


def test_a_named_port_with_no_archicad_anywhere_still_says_what_to_check(
    running: list[int],
) -> None:
    """At a terminal the port may be mistyped or the JSON interface off, and
    the setting to look at is still worth naming."""
    result = started_for("--port", str(GONE))

    assert result.exit_code == 2
    said = " ".join(result.output.split())
    assert "no longer there" in said
    assert "JSON interface" in said


def test_a_run_given_no_port_still_finds_the_one_archicad_that_is_running(
    running: list[int], nothing_on_the_default_port: None
) -> None:
    """The convenience this was always for: one Archicad, on a port that is
    not the default because another was started first and has since closed."""
    with archicad(PROJECT_B) as only:
        running.append(only.port)
        result = started_for()

    assert result.exit_code == 0, result.output
    said = " ".join(result.output.split())
    assert f"nothing on port {DEFAULT_PORT}; using the one Archicad that is running" in said
    assert f"port {only.port} -- Depot" in said
    assert "CONNECTED" in said
    assert "GetAddOnVersion" in only.asked


def test_a_run_given_no_port_but_told_its_project_will_not_take_another(
    running: list[int], nothing_on_the_default_port: None
) -> None:
    """The one Archicad running is only the right one if it has the project."""
    with archicad(PROJECT_B) as only:
        running.append(only.port)
        refused = started_for("--expect-project", TOWER)
        taken = started_for("--expect-project", DEPOT)

    assert refused.exit_code == 2
    assert "CONNECTED" not in refused.output
    assert taken.exit_code == 0, taken.output


# -- and the project on it is the one the run was started for --------------------


@pytest.mark.parametrize("command", WINDOW_COMMANDS)
def test_a_run_whose_port_now_holds_a_different_project_stops_before_changing_anything(
    command: str, running: list[int], tmp_path: Path
) -> None:
    """Archicad A closed and B, started later, was given its port; or somebody
    opened another file in the same Archicad. Two reads, and no more."""
    extra = ["--out", str(tmp_path)] if command == "site" else []
    with archicad(PROJECT_B) as now:
        running.append(now.port)
        result = runner.invoke(
            cli.app,
            [
                command,
                *WINDOW_COMMANDS[command],
                *extra,
                "--port",
                str(now.port),
                "--expect-project",
                TOWER,
            ],
        )

    assert result.exit_code == 2, result.output
    said = " ".join(result.output.split())
    assert "This run was started for C:/Jobs/2401/Tower.pln" in said
    assert f"the Archicad on port {now.port} now has C:/Jobs/2377/Depot.pln open" in said
    assert "stopped without changing anything there" in said
    assert "Press Refresh" in said
    assert now.asked == ["GetAddOnVersion", "GetProjectInfo"]


@pytest.mark.parametrize(
    "expected",
    ["C:/Jobs/2401/Tower.pln", "c:/jobs/2401/tower.pln", "Tower", " Tower "],
    ids=["its path", "its path in another case", "its name", "its name with spaces round it"],
)
def test_a_run_goes_on_when_the_project_open_is_the_one_it_was_started_for(
    expected: str, running: list[int]
) -> None:
    with archicad(PROJECT_A) as now:
        result = started_for("--port", str(now.port), "--expect-project", expected)

    assert result.exit_code == 0, result.output
    assert "CONNECTED" in result.output


def test_last_months_copy_of_the_same_file_name_is_a_different_project(
    running: list[int],
) -> None:
    """Why the window sends the path: an office keeps the archived copy of a
    job under the same name, and opens it beside the live one to compare."""
    with archicad(LAST_MONTHS_COPY) as now:
        by_path = started_for("--port", str(now.port), "--expect-project", TOWER)
        by_name = started_for("--port", str(now.port), "--expect-project", "Tower")

    assert by_path.exit_code == 2
    assert "C:/Jobs/2401/Archive/Tower.pln" in " ".join(by_path.output.split())
    assert by_name.exit_code == 0, "a name is all a name can tell apart"


def test_a_project_never_saved_is_known_only_as_untitled(running: list[int]) -> None:
    """It has no name and no path. A run started for one goes on into one, and
    two of them cannot be told apart; saved since, it has a name the window
    has not read, and Refresh is what reads it."""
    with archicad(NEVER_SAVED) as now:
        same = started_for("--port", str(now.port), "--expect-project", UNTITLED)
        named = started_for("--port", str(now.port), "--expect-project", "Tower")
    with archicad(PROJECT_A) as saved_since:
        saved = started_for("--port", str(saved_since.port), "--expect-project", UNTITLED)

    assert same.exit_code == 0, same.output
    assert named.exit_code == 2
    assert "now has Untitled open" in " ".join(named.output.split())
    assert saved.exit_code == 2
    assert "This run was started for Untitled" in " ".join(saved.output.split())


def test_an_archicad_that_will_not_name_its_project_is_not_the_right_one(
    running: list[int],
) -> None:
    """Not knowing is not the same as knowing it is right."""
    with archicad(None) as now:
        result = started_for("--port", str(now.port), "--expect-project", "Tower")
    with archicad({"isUntitled": False}) as nothing_open:
        empty = started_for("--port", str(nothing_open.port), "--expect-project", "Tower")

    assert result.exit_code == 2
    assert "Could not read which project is open" in " ".join(result.output.split())
    assert empty.exit_code == 2
    assert "has no project open" in " ".join(empty.output.split())


def test_a_run_told_no_project_checks_none(running: list[int]) -> None:
    """A command typed at a terminal is as it was: the option is the window's
    to send, and nothing is asked of a run that does not carry it."""
    with archicad(PROJECT_B) as now:
        result = started_for("--port", str(now.port))

    assert result.exit_code == 0, result.output
    assert "GetProjectInfo" not in now.asked


def test_every_command_that_takes_a_port_can_be_told_its_project() -> None:
    """One rule, so a command added later is not the one left out."""
    group = typer.main.get_command(cli.app)
    takes_port = {
        name
        for name, command in group.commands.items()  # type: ignore[attr-defined]
        if any("--port" in getattr(param, "opts", ()) for param in command.params)
    }
    told = {
        name
        for name, command in group.commands.items()  # type: ignore[attr-defined]
        if any("--expect-project" in getattr(param, "opts", ()) for param in command.params)
    }
    assert set(WINDOW_COMMANDS) <= takes_port
    assert told == takes_port


# -- what "the same project" is read from -----------------------------------------


def test_a_project_is_known_by_its_path_then_its_name_then_as_untitled() -> None:
    assert project_identity(PROJECT_A) == "C:/Jobs/2401/Tower.pln"
    assert project_identity({"projectName": "Tower", "isUntitled": False}) == "Tower"
    assert project_identity(NEVER_SAVED) == UNTITLED
    assert project_identity({"isUntitled": False}) == ""
    assert project_identity({}) == ""


def test_the_same_project_is_its_path_or_its_name_and_nothing_looser() -> None:
    assert is_project("C:/Jobs/2401/Tower.pln", PROJECT_A)
    assert is_project("Tower", PROJECT_A)
    assert not is_project("Tow", PROJECT_A), "not a part of the name"
    assert not is_project("C:/Jobs/2401/Tower.pln", LAST_MONTHS_COPY)
    assert not is_project("Tower", PROJECT_B)
    assert is_project(UNTITLED, NEVER_SAVED)
    assert not is_project(UNTITLED, PROJECT_A)
    assert not is_project("Tower", NEVER_SAVED)
    assert not is_project("Tower", {}), "no project open is no project"
    assert not is_project("", PROJECT_A)


def test_the_window_is_told_the_path_where_archicad_gives_one() -> None:
    """``probe.options`` reads the name the window shows and, beside it, what
    a run is told to expect -- from the one answer, so they cannot disagree."""
    from sun_study.app import probe

    with archicad(PROJECT_A) as here:
        found = probe.options(here.port)

    assert found.project == "Tower"
    assert found.project_identity == "C:/Jobs/2401/Tower.pln"
