"""What a project already holds under a run's prefix, and setting it aside.

A run finds its own earlier work by name -- everything it makes starts with
the prefix (``naming``) -- and builds over it: the layouts, views, documents
and layers of the same name are reused and their contents replaced. That
was the only behaviour, and it is the right one for a rerun of the same
study; it is the wrong one when last week's set is the one a consultant
signed off and this week's is a trial. Since the Loriini add-on learnt to
rename attributes and databases (``RenameAttributes``, ``RenameDatabase``),
the old set can be moved aside instead -- renamed under a prefix of its own,
geometry and all, since a fill stays on its layer when the layer is renamed
-- or the new set given a new prefix. D223.

``find`` says what is there; ``new_prefix`` and ``old_prefix`` propose names
nothing in the project has yet; ``rename_aside`` does the renaming, and says
what it could not, since Teamwork renames only what is reserved.
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sun_study.archicad.connection import ArchicadConnection, ArchicadError
from sun_study.archicad.layout import _walk

#: The attribute kinds a run creates under its prefix: the layers and their
#: combinations, the pen sets of the shadow rows, and the surfaces and
#: building materials the massing is coloured with. ``RenameAttributes``
#: takes each of them.
ATTRIBUTE_KINDS = ("Layer", "LayerCombination", "PenTable", "Surface", "BuildingMaterial")

#: Project Map and Layout Book items whose name lives in their database:
#: renamed with ``RenameDatabase``, since the navigator's own rename answers
#: success for these and changes nothing. The value is its window type.
DATABASE_KINDS = {
    "LayoutItem": "Layout",
    "DocumentFrom3DItem": "DocumentFrom3D",
    "WorksheetDrawingItem": "Worksheet",
    "WorksheetItem": "Worksheet",
}

#: Layout Book items renamed as navigator items: the subsets and folders.
BOOK_KINDS = frozenset({"SubSetItem", "FolderItem"})

#: A drawing placed on a layout carries the view's name but is the layout's,
#: and goes where the layout goes.
NOT_OURS = frozenset({"DrawingItem"})

#: How each kind is counted to a person.
_GROUPS = {
    "Layer": "layers",
    "LayerCombination": "layer combinations",
    "PenTable": "pen sets",
    "Surface": "surfaces",
    "BuildingMaterial": "building materials",
    "view": "views and folders in the View Map",
    "Layout": "layouts",
    "DocumentFrom3D": "3D documents",
    "Worksheet": "worksheets",
    "book": "subsets in the Layout Book",
}


def carries(name: str, prefix: str) -> bool:
    """Whether ``name`` is one a run under ``prefix`` makes or reuses.

    The same test the clean-up has always used (``views.remove_previous``):
    the prefix and a space, so ``Shadow |`` does not claim ``Shadow 2 | ...``.
    """
    return name.startswith(f"{prefix} ")


@dataclass(frozen=True)
class Found:
    """One thing in the project that carries the prefix."""

    group: str
    """What it is counted as: an attribute kind, ``view``, ``book``, or the
    window type of a database."""
    name: str
    ident: str = ""
    """The navigator item id, for anything that is not an attribute."""

    @property
    def is_attribute(self) -> bool:
        return self.group in ATTRIBUTE_KINDS

    @property
    def is_database(self) -> bool:
        return self.group in DATABASE_KINDS.values()


@dataclass(frozen=True)
class Existing:
    """What a project holds under one prefix."""

    prefix: str
    found: tuple[Found, ...] = ()
    names: frozenset[str] = field(default_factory=frozenset)
    """Every name looked at, the prefix's or not: what a proposed prefix is
    checked against."""

    def __bool__(self) -> bool:
        return bool(self.found)

    def counts(self) -> list[str]:
        """``12 layers``, ``40 views and folders in the View Map``, ..."""
        tally = Counter(one.group for one in self.found)
        return [f"{tally[group]} {words}" for group, words in _GROUPS.items() if tally[group]]

    def examples(self, most: int = 6) -> list[str]:
        """A few of the names, the sheets and documents first: what a person
        recognises."""
        order = ["Layout", "DocumentFrom3D", "Worksheet", "view", "LayerCombination", "Layer"]
        ranked = sorted(
            self.found,
            key=lambda one: order.index(one.group) if one.group in order else len(order),
        )
        return [one.name for one in ranked[:most]]


def _tree(connection: ArchicadConnection, map_id: str) -> list[Any]:
    response = connection.run_tapir("GetNavigatorItemTree", {"navigatorMapId": map_id})
    root = response.get("navigatorItemTree") if isinstance(response, dict) else None
    return list(_walk(root)) if isinstance(root, dict) else []


def find(connection: ArchicadConnection, prefix: str) -> Existing:
    """Everything in the project carrying ``prefix``.

    A kind that cannot be read is skipped rather than failing the run: this
    is a courtesy before the work, and the work itself still finds its own by
    name as it always did.
    """
    found: list[Found] = []
    names: set[str] = set()
    for kind in ATTRIBUTE_KINDS:
        try:
            response = connection.run_tapir("GetAttributesByType", {"attributeType": kind})
        except ArchicadError:
            continue
        for one in (response or {}).get("attributes") or ():
            name = str((one or {}).get("name") or "")
            names.add(name)
            if carries(name, prefix):
                found.append(Found(kind, name))
    for map_id in ("PublicViewMap", "LayoutBook", "ProjectMap"):
        try:
            items = _tree(connection, map_id)
        except ArchicadError:
            continue
        for item in items:
            names.add(item.name)
            if not carries(item.name, prefix) or item.kind in NOT_OURS:
                continue
            if map_id == "PublicViewMap":
                # First, and whatever its kind: a view keeps the kind of what
                # it was made from, so a 3D Document's view reports as a
                # ``DocumentFrom3DItem`` -- and is still only a view, renamed
                # as one, while its document is renamed in the Project Map.
                found.append(Found("view", item.name, item.identifier))
            elif item.kind in DATABASE_KINDS:
                found.append(Found(DATABASE_KINDS[item.kind], item.name, item.identifier))
            elif item.kind in BOOK_KINDS:
                found.append(Found("book", item.name, item.identifier))
    return Existing(prefix, tuple(found), frozenset(names))


def _stem(prefix: str) -> tuple[str, str]:
    """``Shadow |`` as ``("Shadow", " |")``: where a word goes in, before the bar."""
    if prefix.endswith("|"):
        return prefix[:-1].rstrip(), " |"
    return prefix, ""


def _free(candidates: Iterable[str], names: Iterable[str]) -> str:
    taken = tuple(names)
    for candidate in candidates:
        if not any(carries(name, candidate) for name in taken):
            return candidate
    raise AssertionError("an endless supply of candidates ran out")  # pragma: no cover


def new_prefix(prefix: str, names: Iterable[str]) -> str:
    """A prefix for this run's output that nothing has yet: ``Shadow 2 |``."""
    stem, bar = _stem(prefix)
    return _free((f"{stem} {n}{bar}" for n in itertools.count(2)), names)


def old_prefix(prefix: str, names: Iterable[str]) -> str:
    """Where the earlier set goes: ``Shadow old |``, then ``Shadow old 2 |``."""
    stem, bar = _stem(prefix)
    words = ("old" if n == 1 else f"old {n}" for n in itertools.count(1))
    return _free((f"{stem} {word}{bar}" for word in words), names)


def other_prefix_problem(prefix: str, other: str) -> str:
    """Why ``other`` will not do as the second prefix, or ``""`` if it will.

    It must say something, differ from ``prefix``, and not start with it: a
    set renamed to ``Shadow | old`` would still be found as this run's.
    """
    other = " ".join(other.split())
    if not other:
        return "the name is empty"
    if other == prefix:
        return f"it is {prefix!r} itself"
    if carries(other, prefix):
        return f"it starts with {prefix!r}, so a run under {prefix!r} would still find it"
    return ""


@dataclass
class Renamed:
    """What ``rename_aside`` did, as the project tells it afterwards."""

    done: int = 0
    failed: list[str] = field(default_factory=list)
    """What still carries the prefix, with Archicad's reason where it gave one."""


def _renamed(name: str, prefix: str, other: str) -> str:
    return other + name[len(prefix) :]


def rename_aside(connection: ArchicadConnection, existing: Existing, other: str) -> Renamed:
    """Rename everything ``existing`` found from its prefix to ``other``.

    Attributes in one request a kind, since each is an undo step of its own;
    databases and navigator items one at a time, since each is a call of its
    own anyway. Nothing that fails stops the rest.

    What was done is read back from the project, not from the answers.
    Archicad answers success for renames it does not do -- the Project Map's
    own rename of a schedule, on the sample project on 9 December 2026, as
    ``DeleteNavigatorItems`` does for a view a drawing holds -- so the count
    is what no longer carries the prefix, and what still does is listed: in
    Teamwork, mostly what is not reserved. The run builds over those, as it
    always did.
    """
    prefix = existing.prefix
    other = " ".join(other.split())
    reasons: dict[str, str] = {}

    by_kind: dict[str, list[Found]] = {}
    for one in existing.found:
        if one.is_attribute:
            by_kind.setdefault(one.group, []).append(one)
    for kind, ones in by_kind.items():
        jobs = [
            {"attributeType": kind, "name": one.name, "newName": _renamed(one.name, prefix, other)}
            for one in ones
        ]
        try:
            connection.run_loriini("RenameAttributes", {"attributes": jobs})
        except ArchicadError as error:
            reasons.update({one.name: str(error) for one in ones})

    databases = [one for one in existing.found if one.is_database]
    guids = _database_ids(connection, databases)
    for one in databases:
        guid = guids.get(one.ident)
        if not guid:
            reasons[one.name] = "no database found for it"
            continue
        try:
            connection.run_loriini(
                "RenameDatabase",
                {
                    "databaseId": {"guid": guid},
                    "windowType": one.group,
                    "name": _renamed(one.name, prefix, other),
                },
            )
        except ArchicadError as error:
            reasons[one.name] = str(error)

    for one in existing.found:
        if one.group not in {"view", "book"}:
            continue
        try:
            connection.run_tapir(
                "RenameNavigatorItem",
                {
                    "navigatorItemId": {"guid": one.ident},
                    "newName": _renamed(one.name, prefix, other),
                },
            )
        except ArchicadError as error:
            reasons[one.name] = str(error)

    left = find(connection, prefix).found
    return Renamed(
        done=max(0, len(existing.found) - len(left)),
        failed=[
            f"{one.name} ({reasons[one.name]})" if one.name in reasons else one.name for one in left
        ],
    )


def _database_ids(connection: ArchicadConnection, databases: Sequence[Found]) -> dict[str, str]:
    """The database guid behind each navigator item, in one request."""
    if not databases:
        return {}
    try:
        response = connection.run_tapir(
            "GetDatabaseIdFromNavigatorItemId",
            {"navigatorItemIds": [{"navigatorItemId": {"guid": one.ident}} for one in databases]},
        )
    except ArchicadError:
        return {}
    answers = (response or {}).get("databases") or []
    out: dict[str, str] = {}
    for one, answer in zip(databases, answers, strict=False):
        guid = ((answer or {}).get("databaseId") or {}).get("guid")
        if guid:
            out[one.ident] = str(guid)
    return out
