"""Teamwork reservations (D247): what a run reserves, when, and what it never does.

There is no BIMcloud here, so the add-on's three commands are scripted and
what Loriini asks of them is read back -- which is the part that decides
whether a colleague's reservation is ever taken, and whether anything is
released or sent behind the person's back.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sun_study import asking
from sun_study.archicad import teamwork
from sun_study.archicad.connection import ArchicadConnection


class Fake:
    """Answers each command from a function of its parameters, and keeps
    every command it was sent, in order."""

    def __init__(self, answers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]]) -> None:
        self.answers = answers
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert payload["command"] == "API.ExecuteAddOnCommand"
        name = payload["parameters"]["addOnCommandId"]["commandName"]
        parameters = payload["parameters"]["addOnCommandParameters"]
        self.sent.append((name, parameters))
        answer = self.answers.get(name, _succeeded)(parameters)
        return {"succeeded": True, "result": {"addOnCommandResponse": answer}}

    def names(self) -> list[str]:
        return [name for name, _ in self.sent]

    def of(self, name: str) -> list[dict[str, Any]]:
        return [parameters for sent, parameters in self.sent if sent == name]


def _succeeded(_parameters: dict[str, Any]) -> dict[str, Any]:
    return {"success": True}


JANE = {"userId": 7, "userName": "Jane Citizen"}


def _project(
    *,
    teamwork_project: bool = True,
    held: dict[str, dict[str, Any]] | None = None,
    elements_held: dict[str, dict[str, Any]] | None = None,
) -> Fake:
    """A Teamwork project in which ``held`` sets and elements are somebody
    else's and everything else is free, and becomes this user's once asked."""
    held = held or {}
    elements_held = elements_held or {}
    mine: set[str] = set()

    def status(parameters: dict[str, Any]) -> dict[str, Any]:
        if not teamwork_project:
            return {"success": True, "isTeamwork": False, "isOnline": False}
        names = parameters.get("objectSets", list(teamwork.OBJECT_SETS))
        return {
            "success": True,
            "isTeamwork": True,
            "isOnline": True,
            "objectSets": [
                {
                    "name": name,
                    "status": "others" if name in held else ("mine" if name in mine else "free"),
                    "holders": [held[name]] if name in held else [],
                    "canModify": True,
                }
                for name in names
            ],
            "ids": [],
            "elements": [],
            "hotlinks": {"ownerId": 0},
        }

    def reserve(parameters: dict[str, Any]) -> dict[str, Any]:
        if not teamwork_project:
            return {"success": True, "isTeamwork": False, "isOnline": False}
        sets = []
        for name in parameters.get("objectSets", []):
            if name in held:
                sets.append(
                    {"name": name, "result": "held", "status": "others", "holders": [held[name]]}
                )
            else:
                result = "already" if name in mine else "reserved"
                mine.add(name)
                sets.append({"name": name, "result": result, "status": "mine", "holders": []})
        answer: dict[str, Any] = {
            "success": True,
            "isTeamwork": True,
            "isOnline": True,
            "objectSets": sets,
            "ids": [],
        }
        asked = [one["guid"] for one in parameters.get("elements", [])]
        if asked:
            conflicts = [
                {**elements_held[guid], "guid": guid} for guid in asked if guid in elements_held
            ]
            answer["elements"] = {
                "asked": len(asked),
                "reserved": len(asked) - len(conflicts),
                "conflicts": conflicts,
            }
        return answer

    return Fake({"GetTeamworkStatus": status, "ReserveTeamwork": reserve})


def _guarded(
    fake: Fake, mode: str = "reserve"
) -> tuple[ArchicadConnection, teamwork.Guard, list[tuple[str, bool]]]:
    said: list[tuple[str, bool]] = []
    connection = ArchicadConnection(fake)
    guard = teamwork.Guard(mode=mode, report=lambda text, warning: said.append((text, warning)))
    guard.install(connection)
    return connection, guard, said


COMBINATION = {
    "layerCombinationDataArray": [{"name": "X", "layers": []}],
    "overwriteExisting": True,
}


def test_an_object_set_is_found_by_its_identifier_its_label_or_a_short_name() -> None:
    assert teamwork.object_set("LayerSettingsDialog") == "LayerSettingsDialog"
    assert teamwork.object_set("layer settings") == "LayerSettingsDialog"
    assert teamwork.object_set("Pens") == "PenTables"
    assert teamwork.object_set("pen sets") == "PenTables"
    assert teamwork.object_set("project location") == "GeoLocation"
    with pytest.raises(ValueError, match="no Teamwork object set called 'walls'"):
        teamwork.object_set("walls")


def test_what_a_command_writes_is_read_off_its_name_and_for_a_rename_its_kinds() -> None:
    assert teamwork.sets_written("CreateLayerCombinations", COMBINATION) == ("LayerSettingsDialog",)
    assert teamwork.sets_written("CreatePenTables", {}) == ("PenTables",)
    assert teamwork.sets_written("GetLayers", {}) == ()
    renames = {
        "attributes": [
            {"attributeType": "Layer", "name": "a", "newName": "b"},
            {"attributeType": "PenTable", "name": "c", "newName": "d"},
            {"attributeType": "Layer Combination", "name": "e", "newName": "f"},
        ]
    }
    assert teamwork.sets_written("RenameAttributes", renames) == (
        "LayerSettingsDialog",
        "PenTables",
    )


def test_the_elements_a_command_changes_are_found_wherever_tapir_puts_them() -> None:
    delete = {"elements": [{"elementId": {"guid": "A"}}, {"elementId": {"guid": "B"}}]}
    details = {"elementsWithDetails": [{"elementId": {"guid": "C"}, "details": {"layerIndex": 3}}]}
    ifc = {"values": [{"guid": "D", "propertySet": "P", "name": "N", "text": "t"}]}
    assert teamwork.element_guids("DeleteElements", delete) == ["A", "B"]
    assert teamwork.element_guids("SetDetailsOfElements", details) == ["C"]
    assert teamwork.element_guids("SetIfcProperties", ifc) == ["D"]
    # Reading elements changes nothing, so nothing is reserved for it.
    assert teamwork.element_guids("GetDetailsOfElements", delete) == []


def test_the_mode_is_reserve_unless_the_environment_says_check_or_off() -> None:
    assert teamwork.mode_from_environment({}) == "reserve"
    assert teamwork.mode_from_environment({teamwork.MODE_VAR: " Check "}) == "check"
    assert teamwork.mode_from_environment({teamwork.MODE_VAR: "off"}) == "off"
    assert teamwork.mode_from_environment({teamwork.MODE_VAR: "yes please"}) == "reserve"


def test_a_set_is_reserved_once_just_before_the_first_command_that_writes_it() -> None:
    fake = _project()
    connection, guard, said = _guarded(fake)

    connection.run_tapir("GetLayers", {})
    assert "ReserveTeamwork" not in fake.names(), "a read reserves nothing"

    connection.run_tapir("CreateLayerCombinations", COMBINATION)
    connection.run_tapir("CreateLayerCombinations", COMBINATION)

    assert fake.names() == [
        "GetLayers",
        "GetTeamworkStatus",
        "ReserveTeamwork",
        "CreateLayerCombinations",
        "CreateLayerCombinations",
    ]
    assert fake.of("ReserveTeamwork") == [{"objectSets": ["LayerSettingsDialog"]}]
    assert guard.reserved == ["LayerSettingsDialog"]
    assert any("reserved Layer Settings" in text and not warning for text, warning in said)


def test_somebody_elses_set_is_never_taken_and_the_run_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(asking, "window_listening", lambda: False)
    fake = _project(held={"PenTables": JANE})
    connection, guard, said = _guarded(fake)

    connection.run_tapir("CreatePenTables", {"penTableDataArray": []})

    assert fake.names()[-1] == "CreatePenTables", (
        "the write is still sent, and meets Archicad's answer"
    )
    assert guard.refused == {"PenTables": (teamwork.Holder(7, "Jane Citizen"),)}
    assert any("Pen Sets is reserved by Jane Citizen" in text and warning for text, warning in said)
    assert "ReleaseTeamwork" not in fake.names()
    assert any("reserved by Jane Citizen" in line for line in guard.summary())


def test_from_the_window_the_person_can_try_again_once_their_colleague_releases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = {"LayerSettingsDialog": JANE}
    fake = _project(held=held)
    asked: list[str] = []

    def ask(title: str, text: str, choices: Any, **_: Any) -> asking.Answer:
        asked.append(title)
        held.clear()  # Jane releases while the question is open
        return asking.Answer("again")

    monkeypatch.setattr(asking, "ask", ask)
    connection, guard, _ = _guarded(fake)
    connection.run_tapir("CreateLayers", {"layerDataArray": []})

    assert asked == ["Reserved by Jane Citizen"]
    assert len(fake.of("ReserveTeamwork")) == 2
    assert guard.reserved == ["LayerSettingsDialog"]
    assert guard.refused == {}


def test_cancelling_the_question_stops_the_run_before_the_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _project(held={"LayerSettingsDialog": JANE})
    monkeypatch.setattr(asking, "ask", lambda *a, **k: asking.Answer("cancel"))
    connection, _, _ = _guarded(fake)
    with pytest.raises(SystemExit) as stopped:
        connection.run_tapir("CreateLayers", {"layerDataArray": []})
    assert stopped.value.code == asking.CANCELLED_EXIT
    assert "CreateLayers" not in fake.names()


def test_check_says_what_is_not_reserved_and_takes_nothing() -> None:
    fake = _project()
    connection, _, said = _guarded(fake, mode="check")
    connection.run_tapir("CreateLayerCombinations", COMBINATION)
    connection.run_tapir("DeleteElements", {"elements": [{"elementId": {"guid": "A"}}]})

    assert "ReserveTeamwork" not in fake.names()
    assert any("Layer Settings: free" in text and warning for text, warning in said)


def test_off_asks_nothing_at_all() -> None:
    fake = _project()
    connection, _, _ = _guarded(fake, mode="off")
    connection.run_tapir("CreateLayerCombinations", COMBINATION)
    assert fake.names() == ["CreateLayerCombinations"]


def test_a_solo_project_is_asked_once_and_then_left_alone() -> None:
    fake = _project(teamwork_project=False)
    connection, guard, said = _guarded(fake)
    connection.run_tapir("CreateLayerCombinations", COMBINATION)
    connection.run_tapir("CreatePenTables", {})
    connection.run_tapir("DeleteElements", {"elements": [{"elementId": {"guid": "A"}}]})

    assert fake.names().count("GetTeamworkStatus") == 1
    assert "ReserveTeamwork" not in fake.names()
    assert guard.state == "solo"
    assert said == []


def test_an_add_on_from_before_the_teamwork_commands_is_said_once_and_the_run_goes_on() -> None:
    fake = Fake(
        {"GetTeamworkStatus": lambda _p: {"error": {"code": 4010, "message": "not registered"}}}
    )
    connection, guard, said = _guarded(fake)
    connection.run_tapir("CreateLayerCombinations", COMBINATION)
    connection.run_tapir("CreatePenTables", {})

    assert guard.state == "unavailable"
    assert fake.names() == ["GetTeamworkStatus", "CreateLayerCombinations", "CreatePenTables"]
    assert len(said) == 1 and "cannot reserve" in said[0][0]


def test_the_elements_a_run_changes_are_reserved_once_and_a_colleagues_are_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _project(elements_held={"B": JANE})
    connection, guard, said = _guarded(fake)
    doomed = {"elements": [{"elementId": {"guid": "A"}}, {"elementId": {"guid": "B"}}]}
    connection.run_tapir("DeleteElements", doomed)
    connection.run_tapir("DeleteElements", doomed)

    reserved = fake.of("ReserveTeamwork")
    assert reserved == [{"objectSets": [], "elements": [{"guid": "A"}, {"guid": "B"}]}]
    assert guard.elements_refused == {"B": teamwork.Holder(7, "Jane Citizen")}
    assert any("1 of 2 elements are reserved by Jane Citizen" in text for text, _ in said)


def test_a_failure_to_reserve_never_stops_the_write() -> None:
    fake = Fake(
        {
            "GetTeamworkStatus": lambda _p: {"success": True, "isTeamwork": True, "isOnline": True},
            "ReserveTeamwork": lambda _p: {"error": {"code": -1, "message": "server error"}},
        }
    )
    connection, _, said = _guarded(fake)
    connection.run_tapir("CreateLayerCombinations", COMBINATION)
    assert fake.names()[-1] == "CreateLayerCombinations"
    assert any("could not reserve before CreateLayerCombinations" in text for text, _ in said)


def test_status_reads_who_holds_what() -> None:
    fake = _project(held={"PenTables": JANE})
    found = teamwork.status(ArchicadConnection(fake), ["LayerSettingsDialog", "PenTables"])
    assert found.teamwork and found.online
    assert [lock.describe() for lock in found.sets] == [
        "Layer Settings: free",
        "Pen Sets: reserved by Jane Citizen",
    ]
    assert found.held_by_others() == [found.sets[1]]


def test_release_is_sent_only_when_asked_and_says_it_sends() -> None:
    fake = Fake(
        {
            "ReleaseTeamwork": lambda p: {
                "success": True,
                "isTeamwork": True,
                "isOnline": True,
                "objectSets": [
                    {"name": n, "result": "released", "status": "free", "holders": []}
                    for n in p["objectSets"]
                ],
                "ids": [],
            }
        }
    )
    done = teamwork.release(ArchicadConnection(fake), ["LayerSettingsDialog"])
    assert fake.of("ReleaseTeamwork") == [{"objectSets": ["LayerSettingsDialog"]}]
    assert done.sets[0].describe() == "Layer Settings: released, and its changes sent"


# -- the command line --------------------------------------------------------


def _invoke(monkeypatch: pytest.MonkeyPatch, fake: Fake, *args: str) -> Any:
    from typer.testing import CliRunner

    from sun_study import cli

    monkeypatch.setattr(cli, "_open_connection", lambda *a, **k: ArchicadConnection(fake))
    return CliRunner().invoke(cli.app, ["teamwork", *args])


def test_the_teamwork_command_says_who_holds_what(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _project(held={"PenTables": JANE})
    result = _invoke(monkeypatch, fake, "status", "--set", "layers,pens")
    assert result.exit_code == 0, result.output
    assert "Layer Settings: free" in result.output
    assert "Pen Sets: reserved by Jane Citizen" in result.output
    assert fake.of("GetTeamworkStatus") == [{"objectSets": ["LayerSettingsDialog", "PenTables"]}]


def test_reserve_with_nothing_named_takes_what_a_run_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _project()
    result = _invoke(monkeypatch, fake, "reserve")
    assert result.exit_code == 0, result.output
    assert fake.of("ReserveTeamwork") == [{"objectSets": list(teamwork.RUN_SETS)}]
    assert "Layer Settings: reserved" in result.output


def test_reserve_ends_in_one_when_a_colleague_holds_what_was_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _project(held={"PenTables": JANE})
    result = _invoke(monkeypatch, fake, "reserve", "--set", "pens")
    assert result.exit_code == 1
    assert "Pen Sets: reserved by Jane Citizen, so not taken" in result.output


def test_an_unknown_action_or_set_is_refused_before_archicad_is_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _project()
    assert _invoke(monkeypatch, fake, "grab").exit_code == 2
    assert _invoke(monkeypatch, fake, "reserve", "--set", "walls").exit_code == 2
    assert fake.sent == []


def test_a_refused_pen_set_is_put_down_to_what_archicad_said() -> None:
    from sun_study import cli

    assert "not reserved by you in Teamwork" in cli._pen_set_refused(
        "LoriiniTapir command CreatePenTables failed: Failed to modify. (code -2130312910)"
    )
    assert cli._pen_set_refused("") == "this Archicad cannot make a pen set"
    assert cli._pen_set_refused("disk full") == "Archicad refused the pen set (disk full)"
