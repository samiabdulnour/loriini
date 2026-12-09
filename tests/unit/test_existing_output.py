"""D223: what a project holds under a run's prefix, and setting it aside."""

from __future__ import annotations

from typing import Any

import pytest

from sun_study.archicad import existing
from sun_study.archicad.connection import CommandFailedError


def _item(guid: str, name: str, kind: str, children: list[dict[str, Any]] = ()) -> dict[str, Any]:  # type: ignore[assignment]
    return {
        "navigatorItemId": {"guid": guid},
        "name": name,
        "type": kind,
        "children": [{"navigatorItem": child} for child in children],
    }


class Project:
    """Enough of Archicad to list attributes and navigator trees and rename them."""

    def __init__(self, *, refuse: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        self.refuse = refuse
        self.calls: list[tuple[str, Any]] = []
        self.attributes = {
            "Layer": [
                "Shadow | Shadow Diagram.EXISTING",
                "01 | Wall.External",
                "Shadow 2 | Shadow Diagram.X",
            ],
            "LayerCombination": ["Shadow | EXISTING", "DA PLANS"],
            "PenTable": ["Shadow | EXISTING"],
            "Surface": [],
            "BuildingMaterial": [],
        }
        self.trees = {
            "PublicViewMap": _item(
                "v0",
                "root",
                "RootItem",
                [
                    _item(
                        "f1",
                        "Shadow | Shadow Plans",
                        "FolderItem",
                        [
                            _item("v1", "Shadow | 21 Jun 09:00", "DocumentFrom3DItem"),
                        ],
                    ),
                    _item("v2", "DA PLANS", "StoryItem"),
                ],
            ),
            "LayoutBook": _item(
                "b0",
                "root",
                "RootItem",
                [
                    _item(
                        "l1",
                        "Shadow | 21 Jun",
                        "LayoutItem",
                        [_item("d1", "Shadow | 21 Jun 09:00", "DrawingItem")],
                    ),
                    _item("l2", "A101 Site Plan", "LayoutItem"),
                ],
            ),
            "ProjectMap": _item(
                "p0",
                "root",
                "RootItem",
                [
                    _item("p1", "Shadow | 21 Jun 09:00", "DocumentFrom3DItem"),
                    _item("p2", "Shadow | 21 Jun SHADOWS", "WorksheetDrawingItem"),
                ],
            ),
        }

    def _items(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        def walk(item: dict[str, Any]) -> None:
            out.append(item)
            for child in item.get("children") or []:
                walk(child["navigatorItem"])

        for tree in self.trees.values():
            walk(tree)
        return out

    def _rename_item(self, guid: str, new: str) -> None:
        for item in self._items():
            if item["navigatorItemId"]["guid"] == guid:
                item["name"] = new

    def run_tapir(self, command: str, parameters: dict[str, Any] | None = None) -> Any:
        self.calls.append((command, parameters))
        assert parameters is not None or command == "", command
        p: dict[str, Any] = parameters or {}
        if command == "GetAttributesByType":
            return {"attributes": [{"name": n} for n in self.attributes[p["attributeType"]]]}
        if command == "GetNavigatorItemTree":
            return {"navigatorItemTree": self.trees[p["navigatorMapId"]]}
        if command == "GetDatabaseIdFromNavigatorItemId":
            ids = [one["navigatorItemId"]["guid"] for one in p["navigatorItemIds"]]
            return {"databases": [{"databaseId": {"guid": f"db-{i}"}} for i in ids]}
        if command == "RenameNavigatorItem":
            guid = p["navigatorItemId"]["guid"]
            # Archicad's way: success either way, whether it renamed or not.
            if guid not in self.refuse:
                self._rename_item(guid, p["newName"])
            return {"success": True}
        raise AssertionError(command)

    def run_loriini(self, command: str, parameters: dict[str, Any] | None = None) -> Any:
        self.calls.append((command, parameters))
        p: dict[str, Any] = parameters or {}
        if command == "RenameAttributes":
            results = []
            for job in p["attributes"]:
                names = self.attributes[job["attributeType"]]
                ok = job["name"] not in self.refuse
                if ok:
                    names[names.index(job["name"])] = job["newName"]
                results.append({"success": ok})
            return {"results": results}
        if command == "RenameDatabase":
            guid = p["databaseId"]["guid"]
            if guid in self.refuse:
                raise CommandFailedError("not reserved", 1)
            self._rename_item(guid.removeprefix("db-"), p["name"])
            return {"success": True}
        raise AssertionError(command)


def test_everything_carrying_the_prefix_is_found_and_nothing_else() -> None:
    found = existing.find(Project(), "Shadow |")  # type: ignore[arg-type]
    assert sorted((one.group, one.name) for one in found.found) == [
        ("DocumentFrom3D", "Shadow | 21 Jun 09:00"),
        ("Layer", "Shadow | Shadow Diagram.EXISTING"),
        ("LayerCombination", "Shadow | EXISTING"),
        ("Layout", "Shadow | 21 Jun"),
        ("PenTable", "Shadow | EXISTING"),
        ("Worksheet", "Shadow | 21 Jun SHADOWS"),
        ("view", "Shadow | 21 Jun 09:00"),
        ("view", "Shadow | Shadow Plans"),
    ]
    assert found.counts() == [
        "1 layers",
        "1 layer combinations",
        "1 pen sets",
        "2 views and folders in the View Map",
        "1 layouts",
        "1 3D documents",
        "1 worksheets",
    ]
    assert found.examples(2) == ["Shadow | 21 Jun", "Shadow | 21 Jun 09:00"]


def test_a_project_without_the_prefix_has_nothing_to_ask_about() -> None:
    assert not existing.find(Project(), "Sun View |")  # type: ignore[arg-type]


def test_the_names_proposed_are_ones_nothing_has_yet() -> None:
    names = ["Shadow | A", "Shadow 2 | B", "Shadow old | C"]
    assert existing.new_prefix("Shadow |", names) == "Shadow 3 |"
    assert existing.old_prefix("Shadow |", names) == "Shadow old 2 |"
    assert existing.new_prefix("14", []) == "14 2"


@pytest.mark.parametrize(
    ("other", "problem"),
    [
        ("Shadow old |", ""),
        ("  ", "the name is empty"),
        ("Shadow |", "it is 'Shadow |' itself"),
        ("Shadow | old", "it starts with 'Shadow |'"),
    ],
)
def test_a_second_prefix_that_would_still_be_found_is_refused(other: str, problem: str) -> None:
    said = existing.other_prefix_problem("Shadow |", other)
    assert said.startswith(problem) if problem else said == ""


def test_the_old_set_is_renamed_aside_by_kind() -> None:
    project = Project()
    found = existing.find(project, "Shadow |")  # type: ignore[arg-type]
    project.calls.clear()
    done = existing.rename_aside(project, found, "Shadow old |")  # type: ignore[arg-type]
    assert done.done == 8 and done.failed == []
    renames = [(c, p) for c, p in project.calls if c.startswith("Rename")]
    attributes = [job for c, p in renames if c == "RenameAttributes" for job in p["attributes"]]
    assert {
        "attributeType": "Layer",
        "name": "Shadow | Shadow Diagram.EXISTING",
        "newName": "Shadow old | Shadow Diagram.EXISTING",
    } in attributes
    databases = {(p["windowType"], p["name"]) for c, p in renames if c == "RenameDatabase"}
    assert databases == {
        ("Layout", "Shadow old | 21 Jun"),
        ("DocumentFrom3D", "Shadow old | 21 Jun 09:00"),
        ("Worksheet", "Shadow old | 21 Jun SHADOWS"),
    }
    views = {p["newName"] for c, p in renames if c == "RenameNavigatorItem"}
    assert views == {"Shadow old | Shadow Plans", "Shadow old | 21 Jun 09:00"}


def test_what_cannot_be_renamed_is_listed_and_the_rest_still_is() -> None:
    """Teamwork renames only what is reserved."""
    project = Project(refuse={"Shadow | EXISTING", "db-l1", "f1"})
    found = existing.find(project, "Shadow |")  # type: ignore[arg-type]
    done = existing.rename_aside(project, found, "Shadow old |")  # type: ignore[arg-type]
    assert done.done == 4
    assert sorted(done.failed) == [
        "Shadow | 21 Jun (not reserved)",
        "Shadow | EXISTING",
        "Shadow | EXISTING",
        "Shadow | Shadow Plans",
    ]


def test_a_rename_answered_as_done_but_not_done_is_still_counted_as_left() -> None:
    """The navigator's rename answers success either way: the count comes
    from the project read back, not from the answers."""
    project = Project(refuse={"f1"})
    found = existing.find(project, "Shadow |")  # type: ignore[arg-type]
    done = existing.rename_aside(project, found, "Shadow old |")  # type: ignore[arg-type]
    assert done.done == 7
    assert done.failed == ["Shadow | Shadow Plans"]
