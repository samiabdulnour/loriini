"""Teamwork: what this user holds, and reserving what a run writes (D247).

In a Teamwork (BIMcloud) project Archicad writes only to what the user has
reserved -- layers and layer combinations, pen sets, surfaces, properties,
each a *lockable object set*, and every element -- and answers anything else
with ``APIERR_NOTMINE``. A run used to rely on somebody having opened Layer
Settings and reserved it by hand, and failed halfway when nobody had: on
Darlinghurst, 17 December 2026, the ground's layer combination was refused,
and the stack's pen set was made in the office's colours instead.

The add-on's ``GetTeamworkStatus``, ``ReserveTeamwork`` and
``ReleaseTeamwork`` (``archicad-addon/Src/TeamworkCommands.cpp``) reach
Archicad's own reservation calls. On top of them:

* :func:`status`, :func:`reserve`, :func:`release` -- one call each, for the
  ``teamwork`` command and anybody else.
* :class:`Guard` -- watches a run's commands and, just before the first one
  that writes an object set, reserves it; before a command that changes or
  deletes elements, reserves those. What somebody else holds is never taken:
  it is reported with their name, asked about from the window, and the run
  goes on as it would have. Nothing is ever released or sent by a run;
  reserved stays reserved until the person releases it, or sends with
  release, in Archicad.

What the API cannot reserve -- views in the View Map, layouts in the Layout
Book -- stays the person's to reserve by hand. A run makes its own views and
layouts, which are the maker's anyway; only rebuilding ones somebody else
made needs them reserved first.

Views and layouts aside, :data:`MODE_VAR` says how a run behaves: ``reserve``
(the default), ``check`` -- say what is not reserved and take nothing -- or
``off``.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sun_study import asking
from sun_study.archicad.connection import ArchicadConnection, ArchicadError, CommandFailedError

__all__ = [
    "ALIASES",
    "ELEMENT_WRITERS",
    "MODES",
    "MODE_VAR",
    "NOTMINE",
    "OBJECT_SETS",
    "RUN_SETS",
    "SET_WRITERS",
    "AddOnTooOldError",
    "Done",
    "ElementLock",
    "ElementsDone",
    "Guard",
    "Holder",
    "Lock",
    "Outcome",
    "Status",
    "element_guids",
    "mode_from_environment",
    "object_set",
    "release",
    "reserve",
    "sets_written",
    "status",
]

#: How a run treats Teamwork: ``reserve`` what it writes as it goes,
#: ``check`` and say what is not reserved, or leave it ``off``.
MODE_VAR = "SUN_STUDY_TEAMWORK"
MODES = ("reserve", "check", "off")

#: Every lockable object set the kits list, 26 to 30: Archicad's identifier,
#: and what Archicad's own dialogs call it. One a version lacks is answered
#: "unknown", never an error.
OBJECT_SETS: dict[str, str] = {
    "LayerSettingsDialog": "Layer Settings",
    "PenTables": "Pen Sets",
    "FillTypes": "Fill Types",
    "LineTypes": "Line Types",
    "Surfaces": "Surfaces",
    "BuildingMaterials": "Building Materials",
    "Composites": "Composites",
    "Profiles": "Complex Profiles",
    "ZoneCategories": "Zone Categories",
    "ClassificationsAndProperties": "Classifications and Properties",
    "ProjectInfo": "Project Info",
    "GeoLocation": "Project Location",
    "PreferencesDialog": "Project Preferences",
    "Favorites": "Favorites",
    "GraphicOverrides": "Graphic Overrides",
    "MEPSystems": "MEP Systems",
    "ModelViewOptions": "Model View Options",
    "MarkupStyles": "Markup Styles",
    "OperationProfiles": "Operation Profiles",
    "Cities": "Cities",
    "IssueTags": "Issue Tags",
    "ProjectLibraryList": "Project Library List",
}

#: What a drawing study writes nearly every time: its layer combinations,
#: and its pen set. Looked at as a run starts, so somebody else holding one
#: is said before anything is drawn; reserved by ``teamwork reserve`` when
#: nothing else is named.
RUN_SETS = ("LayerSettingsDialog", "PenTables")

#: Short names for the command line, beside the identifiers and the labels.
ALIASES: dict[str, str] = {
    "layers": "LayerSettingsDialog",
    "layer-settings": "LayerSettingsDialog",
    "combinations": "LayerSettingsDialog",
    "pens": "PenTables",
    "pen-sets": "PenTables",
    "pen-tables": "PenTables",
    "fills": "FillTypes",
    "lines": "LineTypes",
    "materials": "BuildingMaterials",
    "building-materials": "BuildingMaterials",
    "profiles": "Profiles",
    "zones": "ZoneCategories",
    "zone-categories": "ZoneCategories",
    "properties": "ClassificationsAndProperties",
    "classifications": "ClassificationsAndProperties",
    "project-info": "ProjectInfo",
    "location": "GeoLocation",
    "project-location": "GeoLocation",
    "preferences": "PreferencesDialog",
    "overrides": "GraphicOverrides",
    "graphic-overrides": "GraphicOverrides",
    "mep": "MEPSystems",
    "model-view-options": "ModelViewOptions",
    "mvo": "ModelViewOptions",
    "markup": "MarkupStyles",
    "issue-tags": "IssueTags",
    "library": "ProjectLibraryList",
    "library-list": "ProjectLibraryList",
}

#: What each command that writes an object set needs reserved first. Read
#: off the commands the studies send; a command not here writes no set.
SET_WRITERS: dict[str, tuple[str, ...]] = {
    "CreateLayers": ("LayerSettingsDialog",),
    "CreateLayerCombinations": ("LayerSettingsDialog",),
    "ModifyLayers": ("LayerSettingsDialog",),
    "CreatePenTables": ("PenTables",),
    "CreateBuildingMaterials": ("BuildingMaterials",),
    "CreateSurfaces": ("Surfaces",),
    "CreateComposites": ("Composites",),
    "CreateProfiles": ("Profiles",),
    "CreateFillTypes": ("FillTypes",),
    "CreateLineTypes": ("LineTypes",),
    "CreateZoneCategories": ("ZoneCategories",),
    "CreatePropertyDefinitions": ("ClassificationsAndProperties",),
    "CreatePropertyGroups": ("ClassificationsAndProperties",),
    "DeletePropertyDefinitions": ("ClassificationsAndProperties",),
    "DeletePropertyGroups": ("ClassificationsAndProperties",),
    "SetGeoLocation": ("GeoLocation",),
}

#: ``RenameAttributes`` renames whatever kind it is given: the set is the kind's.
_ATTRIBUTE_SETS: dict[str, str] = {
    "layer": "LayerSettingsDialog",
    "layercombination": "LayerSettingsDialog",
    "pentable": "PenTables",
    "fill": "FillTypes",
    "line": "LineTypes",
    "surface": "Surfaces",
    "material": "Surfaces",
    "buildingmaterial": "BuildingMaterials",
    "composite": "Composites",
    "profile": "Profiles",
    "zonecategory": "ZoneCategories",
    "markupstyle": "MarkupStyles",
    "operationprofile": "OperationProfiles",
    "mepsystem": "MEPSystems",
    "city": "Cities",
}

#: Commands that change or delete elements named by guid. Their elements are
#: reserved first; an element made this session is the maker's already, and
#: costs one short call.
ELEMENT_WRITERS: frozenset[str] = frozenset(
    {
        "DeleteElements",
        "SetDetailsOfElements",
        "MoveElements",
        "RotateElements",
        "SetPropertyValuesOfElements",
        "SetGDLParametersOfElements",
        "SetClassificationsOfElements",
        "SetIfcProperties",
        "CreateGroups",
    }
)

#: What the add-on's own commands are called, so the guard never watches them.
_OWN = frozenset({"GetTeamworkStatus", "ReserveTeamwork", "ReleaseTeamwork"})

#: Archicad's answer for a write to something not reserved.
NOTMINE = -2130312910


class AddOnTooOldError(ArchicadError):
    """The installed add-on predates the Teamwork commands."""


@dataclass(frozen=True)
class Holder:
    """A team member, as Archicad names them."""

    user_id: int
    name: str

    def __str__(self) -> str:
        return self.name or f"team member {self.user_id}"


@dataclass(frozen=True)
class Lock:
    """One object set or other lockable, as it stands.

    ``status`` is Archicad's: ``free``, ``mine`` (reserved by this user),
    ``others``, ``offline`` (the server is not answering), ``none`` (not a
    lockable Archicad knows), or ``unknown`` (no object set by that name in
    this version).
    """

    name: str
    status: str
    holders: tuple[Holder, ...] = ()
    can_modify: bool = True

    @property
    def label(self) -> str:
        return OBJECT_SETS.get(self.name, self.name)

    def describe(self) -> str:
        if self.status == "mine":
            return f"{self.label}: reserved by you"
        if self.status == "others":
            return f"{self.label}: reserved by {_names(self.holders)}"
        if self.status == "free":
            right = "" if self.can_modify else " (your role may not edit it)"
            return f"{self.label}: free{right}"
        if self.status == "offline":
            return f"{self.label}: the server is not answering"
        return f"{self.label}: not in this Archicad"


@dataclass(frozen=True)
class ElementLock:
    """One element: its lockable status and the member who has it."""

    guid: str
    status: str
    exists: bool
    owner: Holder | None = None
    holders: tuple[Holder, ...] = ()


@dataclass(frozen=True)
class Status:
    """What ``GetTeamworkStatus`` answered."""

    teamwork: bool
    online: bool
    sets: tuple[Lock, ...] = ()
    ids: tuple[Lock, ...] = ()
    elements: tuple[ElementLock, ...] = ()
    hotlink_owner: Holder | None = None

    def held_by_others(self) -> list[Lock]:
        return [one for one in self.sets if one.status == "others"]

    def set(self, name: str) -> Lock | None:
        for one in self.sets:
            if one.name == name:
                return one
        return None


@dataclass(frozen=True)
class Outcome:
    """What reserving or releasing one lockable came to.

    ``result`` is ``reserved``, ``already`` (was this user's), ``held``
    (somebody else's), ``denied`` (this user's role may not edit it),
    ``offline``, ``unknown``, ``released``, ``notMine`` (nothing to release)
    or ``failed``.
    """

    name: str
    result: str
    status: str = ""
    holders: tuple[Holder, ...] = ()
    code: int | None = None

    @property
    def label(self) -> str:
        return OBJECT_SETS.get(self.name, self.name)

    @property
    def ok(self) -> bool:
        return self.result in ("reserved", "already", "released", "notMine")

    def describe(self) -> str:
        words = {
            "reserved": "reserved",
            "already": "already reserved by you",
            "held": f"reserved by {_names(self.holders)}, so not taken",
            "denied": "your role in this project may not edit it",
            "offline": "the server is not answering",
            "unknown": "not in this Archicad",
            "released": "released, and its changes sent",
            "notMine": "not reserved by you, nothing to release",
            "failed": "Archicad refused" + (f" (code {self.code})" if self.code else ""),
        }
        return f"{self.label}: {words.get(self.result, self.result)}"


@dataclass(frozen=True)
class ElementsDone:
    """What reserving or releasing elements came to."""

    asked: int
    done: int
    conflicts: tuple[tuple[str, Holder], ...] = ()
    code: int | None = None

    def holders(self) -> list[Holder]:
        seen: dict[int, Holder] = {}
        for _, holder in self.conflicts:
            seen.setdefault(holder.user_id, holder)
        return list(seen.values())


@dataclass(frozen=True)
class Done:
    """What ``ReserveTeamwork`` or ``ReleaseTeamwork`` answered."""

    teamwork: bool
    online: bool
    sets: tuple[Outcome, ...] = ()
    ids: tuple[Outcome, ...] = ()
    elements: ElementsDone | None = None
    hotlinks: Outcome | None = None

    def outcomes(self) -> list[Outcome]:
        return [*self.sets, *self.ids, *([self.hotlinks] if self.hotlinks else [])]


def object_set(name: str) -> str:
    """Archicad's identifier for ``name``: an identifier, a label as the
    dialogs give it, or a short name from :data:`ALIASES`, any case."""
    key = " ".join(name.split()).casefold()
    for identifier, label in OBJECT_SETS.items():
        if key in (identifier.casefold(), label.casefold()):
            return identifier
    if key.replace(" ", "-") in ALIASES:
        return ALIASES[key.replace(" ", "-")]
    known = ", ".join(sorted({*ALIASES, *OBJECT_SETS}))
    raise ValueError(f"no Teamwork object set called {name!r}; one of {known}")


def mode_from_environment(environ: Mapping[str, str] | None = None) -> str:
    """The run's mode from :data:`MODE_VAR`; ``reserve`` when unset or unrecognised."""
    text = ((environ if environ is not None else os.environ).get(MODE_VAR) or "").strip()
    return text.casefold() if text.casefold() in MODES else "reserve"


def sets_written(command: str, parameters: Mapping[str, Any]) -> tuple[str, ...]:
    """The object sets ``command`` writes, given its parameters."""
    if command == "RenameAttributes":
        kinds = {
            str(job.get("attributeType", "")).replace(" ", "").casefold()
            for job in parameters.get("attributes") or ()
            if isinstance(job, Mapping)
        }
        return tuple(sorted({_ATTRIBUTE_SETS[kind] for kind in kinds if kind in _ATTRIBUTE_SETS}))
    return SET_WRITERS.get(command, ())


def element_guids(command: str, parameters: Mapping[str, Any]) -> list[str]:
    """Every element guid ``command`` would change, in the order given.

    Tapir names an element ``{"elementId": {"guid": ...}}`` wherever it sits
    in the parameters; the add-on's ``SetIfcProperties`` names it ``guid`` in
    each of its ``values``.
    """
    if command not in ELEMENT_WRITERS:
        return []
    found: dict[str, None] = {}
    if command == "SetIfcProperties":
        for value in parameters.get("values") or ():
            if isinstance(value, Mapping) and value.get("guid"):
                found[str(value["guid"])] = None
        return list(found)
    for guid in _element_ids(parameters):
        found[guid] = None
    return list(found)


def _element_ids(value: Any) -> Iterator[str]:
    if isinstance(value, Mapping):
        identifier = value.get("elementId")
        if isinstance(identifier, Mapping) and identifier.get("guid"):
            yield str(identifier["guid"])
        for key, inner in value.items():
            if key != "elementId":
                yield from _element_ids(inner)
    elif isinstance(value, list | tuple):
        for inner in value:
            yield from _element_ids(inner)


# -- the three calls ----------------------------------------------------------


def _ask(
    connection: ArchicadConnection, command: str, parameters: dict[str, Any]
) -> dict[str, Any]:
    try:
        answer = connection.run_loriini(command, parameters)
    except CommandFailedError as error:
        if _not_registered(error):
            raise AddOnTooOldError(
                "The installed Loriini add-on has no Teamwork commands; install the current "
                "one (Options > Add-On Manager) to reserve from Loriini."
            ) from error
        raise
    if not isinstance(answer, dict):
        raise ArchicadError(f"{command} answered {answer!r}")
    return answer


def _not_registered(error: ArchicadError) -> bool:
    text = str(error).casefold()
    return (
        getattr(error, "code", None) == 4010
        or "not registered" in text
        or "no add-on response" in text
        or "unknown command" in text
    )


def _guid_list(guids: Iterable[str]) -> list[dict[str, str]]:
    return [{"guid": guid} for guid in guids]


def status(
    connection: ArchicadConnection,
    sets: Sequence[str] | None = None,
    *,
    ids: Sequence[str] = (),
    elements: Sequence[str] = (),
) -> Status:
    """Teamwork or not, and the state of ``sets`` (every known one when
    ``None``), of any other lockable by guid, and of ``elements``. Reads only."""
    parameters: dict[str, Any] = {}
    if sets is not None:
        parameters["objectSets"] = list(sets)
    if ids:
        parameters["ids"] = _guid_list(ids)
    if elements:
        parameters["elements"] = _guid_list(elements)
    answer = _ask(connection, "GetTeamworkStatus", parameters)
    if not answer.get("isTeamwork"):
        return Status(teamwork=False, online=False)
    owner = answer.get("hotlinks") or {}
    return Status(
        teamwork=True,
        online=bool(answer.get("isOnline")),
        sets=tuple(_lock(one, "name") for one in answer.get("objectSets") or ()),
        ids=tuple(_lock(one, "guid") for one in answer.get("ids") or ()),
        elements=tuple(_element(one) for one in answer.get("elements") or ()),
        hotlink_owner=(
            Holder(int(owner["ownerId"]), str(owner.get("ownerName", "")))
            if isinstance(owner, dict) and int(owner.get("ownerId") or 0) > 0
            else None
        ),
    )


def reserve(
    connection: ArchicadConnection,
    sets: Sequence[str] = (),
    *,
    ids: Sequence[str] = (),
    elements: Sequence[str] = (),
    hotlinks: bool = False,
) -> Done:
    """Reserve ``sets`` by identifier, other lockables by guid, ``elements``,
    and the Hotlink management. What somebody else holds is reported, not
    taken; no dialog is shown."""
    return _act(connection, "ReserveTeamwork", sets, ids, elements, hotlinks)


def release(
    connection: ArchicadConnection,
    sets: Sequence[str] = (),
    *,
    ids: Sequence[str] = (),
    elements: Sequence[str] = (),
    hotlinks: bool = False,
) -> Done:
    """Release what is named. Archicad sends an object set's changes to the
    server as it releases it: this is a send, and nothing calls it unasked."""
    return _act(connection, "ReleaseTeamwork", sets, ids, elements, hotlinks)


def _act(
    connection: ArchicadConnection,
    command: str,
    sets: Sequence[str],
    ids: Sequence[str],
    elements: Sequence[str],
    hotlinks: bool,
) -> Done:
    parameters: dict[str, Any] = {"objectSets": list(sets)}
    if ids:
        parameters["ids"] = _guid_list(ids)
    if elements:
        parameters["elements"] = _guid_list(elements)
    if hotlinks:
        parameters["hotlinks"] = True
    answer = _ask(connection, command, parameters)
    if not answer.get("isTeamwork"):
        return Done(teamwork=False, online=False)
    return Done(
        teamwork=True,
        online=bool(answer.get("isOnline")),
        sets=tuple(_outcome(one, "name") for one in answer.get("objectSets") or ()),
        ids=tuple(_outcome(one, "guid") for one in answer.get("ids") or ()),
        elements=_elements_done(answer.get("elements")),
        hotlinks=(
            _outcome({**answer["hotlinks"], "name": "Hotlink management"}, "name")
            if isinstance(answer.get("hotlinks"), dict)
            else None
        ),
    )


def _holders(rows: Any) -> tuple[Holder, ...]:
    return tuple(
        Holder(int(row.get("userId", 0)), str(row.get("userName", "")))
        for row in rows or ()
        if isinstance(row, dict)
    )


def _lock(row: dict[str, Any], key: str) -> Lock:
    return Lock(
        name=str(row.get(key, "")),
        status=str(row.get("status", "none")),
        holders=_holders(row.get("holders")),
        can_modify=bool(row.get("canModify", True)),
    )


def _element(row: dict[str, Any]) -> ElementLock:
    owner_id = int(row.get("ownerId") or 0)
    return ElementLock(
        guid=str(row.get("guid", "")),
        status=str(row.get("status", "none")),
        exists=bool(row.get("exists", True)),
        owner=Holder(owner_id, str(row.get("ownerName", ""))) if owner_id > 0 else None,
        holders=_holders(row.get("holders")),
    )


def _outcome(row: dict[str, Any], key: str) -> Outcome:
    code = row.get("code")
    return Outcome(
        name=str(row.get(key, "")),
        result=str(row.get("result", "failed")),
        status=str(row.get("status", "")),
        holders=_holders(row.get("holders")),
        code=int(code) if isinstance(code, int | float) else None,
    )


def _elements_done(row: Any) -> ElementsDone | None:
    if not isinstance(row, dict):
        return None
    asked = int(row.get("asked") or 0)
    conflicts = tuple(
        (str(one.get("guid", "")), Holder(int(one.get("userId", 0)), str(one.get("userName", ""))))
        for one in row.get("conflicts") or ()
        if isinstance(one, dict)
    )
    if "reserved" in row:
        done = int(row.get("reserved") or 0)
    else:
        done = asked if row.get("result") == "released" else 0
    code = row.get("code")
    return ElementsDone(
        asked=asked,
        done=done,
        conflicts=conflicts,
        code=int(code) if isinstance(code, int | float) else None,
    )


def _names(holders: Sequence[Holder]) -> str:
    return " and ".join(str(one) for one in holders) or "another team member"


# -- the guard ------------------------------------------------------------------


Report = Callable[[str, bool], None]
"""Says a line to the person: the text, and whether it is a warning."""


@dataclass
class Guard:
    """Reserves what a run writes, just before it writes it.

    Installed on a connection (:meth:`install`), it sees every Tapir and
    add-on command. The first time it sees anything at all it asks whether
    the project is a Teamwork project; a solo project, or an add-on from
    before the Teamwork commands, switches it off for good and it costs
    nothing more. After that, a command that writes an object set has the
    set reserved before it is sent, once per run; a command that changes
    elements has those reserved, each guid once.

    Somebody else's set is never taken. From the window the person is asked
    whether to try again -- once they have asked their colleague to release
    it -- or go on without it; on the command line it is said, with the
    name, and the run goes on: the command that follows fails as it always
    did, and every study already lives with that.
    """

    mode: str = "reserve"
    report: Report = field(default=lambda text, warning: None)
    state: str = "unknown"
    """``unknown`` until the first command, then ``teamwork``, ``solo`` or
    ``unavailable``."""
    reserved: list[str] = field(default_factory=list)
    """Object sets this run reserved, in order."""
    refused: dict[str, tuple[Holder, ...]] = field(default_factory=dict)
    checked: set[str] = field(default_factory=set)
    elements_done: set[str] = field(default_factory=set)
    elements_refused: dict[str, Holder] = field(default_factory=dict)
    _busy: bool = False

    def install(self, connection: ArchicadConnection) -> Guard:
        connection.before_write = self.before
        return self

    def before(
        self, connection: ArchicadConnection, command: str, parameters: Mapping[str, Any]
    ) -> None:
        if (
            self.mode == "off"
            or self._busy
            or command in _OWN
            or self.state in ("solo", "unavailable")
        ):
            return
        sets = [one for one in sets_written(command, parameters) if one not in self.checked]
        guids = (
            [guid for guid in element_guids(command, parameters) if guid not in self.elements_done]
            if self.mode == "reserve"
            else []
        )
        if not sets and not guids:
            return
        self._busy = True
        try:
            if self.state == "unknown" and not self._learn(connection):
                return
            if sets:
                self._sets(connection, sets)
            if guids:
                self._elements(connection, guids)
        except ArchicadError as error:
            # Never the reason a run stops: the write goes ahead and meets
            # Archicad's own answer, as it did before there was a guard.
            self.report(f"  Teamwork: could not reserve before {command} ({error})", True)
        finally:
            self._busy = False

    def _learn(self, connection: ArchicadConnection) -> bool:
        try:
            found = status(connection, [])
        except AddOnTooOldError:
            self.state = "unavailable"
            self.report(
                "  Teamwork: the installed Loriini add-on cannot reserve; install the current "
                "one, or reserve Layer Settings and Pen Sets by hand before a run",
                True,
            )
            return False
        self.state = "teamwork" if found.teamwork else "solo"
        return found.teamwork

    def _sets(self, connection: ArchicadConnection, sets: list[str]) -> None:
        self.checked.update(sets)
        if self.mode == "check":
            for lock in status(connection, sets).sets:
                if lock.status != "mine":
                    self.report(
                        f"  Teamwork: {lock.describe()} -- Archicad will refuse what this run "
                        f"writes to it; reserve it, or run with {MODE_VAR}=reserve",
                        True,
                    )
            return
        while True:
            done = reserve(connection, sets)
            waiting = []
            for outcome in done.sets:
                if outcome.result == "reserved":
                    self.reserved.append(outcome.name)
                    self.report(
                        f"  Teamwork: reserved {outcome.label} for this run; it stays yours "
                        "until you release it in Archicad",
                        False,
                    )
                elif outcome.result == "held":
                    waiting.append(outcome)
                elif not outcome.ok:
                    self.report(f"  Teamwork: {outcome.describe()}", True)
            if not waiting:
                return
            if self._ask_again(waiting):
                sets = [one.name for one in waiting]
                continue
            for outcome in waiting:
                self.refused[outcome.name] = outcome.holders
                self.report(
                    f"  Teamwork: {outcome.label} is reserved by {_names(outcome.holders)}: "
                    "what this run writes to it will be refused until they release it",
                    True,
                )
            return

    def _ask_again(self, waiting: Sequence[Outcome]) -> bool:
        names = ", ".join(one.label for one in waiting)
        who = _names(tuple({h.user_id: h for one in waiting for h in one.holders}.values()))
        reply = asking.ask(
            f"Reserved by {who}",
            f"{names} {'is' if len(waiting) == 1 else 'are'} reserved by {who} in Teamwork, "
            "and Archicad will refuse what this run writes there. Ask them to release it, "
            "then try again -- or go on without it.",
            [
                asking.Choice("again", "Try again"),
                asking.Choice("without", "Go on without it"),
            ],
            topic="teamwork",
        )
        if reply is not None and reply.key == "cancel":
            # Not an ArchicadError: those the guard reports and lets the run
            # past. A cancel stops it, before the write, as the window's own
            # Cancel does everywhere else.
            self.report(f"  Cancelled: {names} reserved by {who} in Teamwork.", True)
            raise SystemExit(asking.CANCELLED_EXIT)
        return reply is not None and reply.key == "again"

    def _elements(self, connection: ArchicadConnection, guids: list[str]) -> None:
        done = reserve(connection, elements=guids).elements
        self.elements_done.update(guids)
        if done is None or not done.conflicts:
            return
        for guid, holder in done.conflicts:
            self.elements_refused[guid] = holder
        self.report(
            f"  Teamwork: {len(done.conflicts)} of {done.asked} elements are reserved by "
            f"{_names(done.holders())} and cannot be changed by this run",
            True,
        )

    def summary(self) -> list[str]:
        """What the run reserved and could not, for its last lines."""
        lines = []
        if self.reserved:
            labels = ", ".join(OBJECT_SETS.get(one, one) for one in self.reserved)
            lines.append(
                f"  Teamwork: this run reserved {labels}; release them in Archicad when "
                "colleagues need them"
            )
        for name, holders in self.refused.items():
            lines.append(
                f"  Teamwork: {OBJECT_SETS.get(name, name)} was reserved by {_names(holders)}, "
                "so what this run writes there was refused"
            )
        if self.elements_refused:
            who = _names(tuple({h.user_id: h for h in self.elements_refused.values()}.values()))
            lines.append(
                f"  Teamwork: {len(self.elements_refused)} elements reserved by {who} were "
                "left as they were"
            )
        return lines
