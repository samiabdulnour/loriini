"""Shadow plans as 3D Documents: the hours, the documents, the rerun, the sheets.

Roadmap R1. What is worth proving without a live Archicad is everything
Loriini decides: which hours are drawn and what each is called, that every
document is made looking straight down with its own sun and with the shadows
switched on, that a rerun re-sets the documents it finds instead of piling up
copies, that an older add-on is said plainly, and how the plans are dealt
onto sheets. What Archicad then draws is for the workstation (see
``docs/shadow-plans.md``).
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from sun_study.archicad import naming
from sun_study.archicad.connection import ArchicadConnection, ArchicadError
from sun_study.archicad.read import GeoLocation
from sun_study.archicad.shadow_plans import (
    MADE_WHOLE,
    OVERHEAD_DEG,
    STACK_SURFACES,
    LegendRow,
    MadePlan,
    PlanSet,
    ShadowPlan,
    ShadowPlanSettings,
    Stack,
    ground_combination,
    hidden_among,
    legend_combinations,
    legend_from_existing_and_proposed,
    make_shadow_plan_stack,
    make_shadow_plans,
    make_stack_sheets,
    plan_sheet_groups,
    shadow_plans,
    site_context_layers,
    stack_labels,
    stack_order,
    stack_sheet_groups,
)
from sun_study.archicad.views import StoreyView
from sun_study.core.shadow import BASELINE, SCENARIO

SYDNEY = GeoLocation(
    latitude_deg=-33.866667,
    longitude_deg=151.216667,
    altitude_m=0.0,
    north_radians=math.radians(49.052),
)
ZONE = ZoneInfo("Australia/Sydney")


def moments(day: dt.date, hours: list[int]) -> tuple[list[dt.datetime], list[str]]:
    times = [dt.datetime.combine(day, dt.time(hour), tzinfo=ZONE) for hour in hours]
    labels = [f"{h if h <= 12 else h - 12}{'AM' if h < 12 else 'PM'}" for h in hours]
    return times, labels


class PlanTransport:
    """A project whose Project Map grows as documents are made.

    Answers by what is asked rather than by command name alone, because the
    one tree command serves the Project Map and the View Map, and the Project
    Map has to hold a document once -- and only once -- it has been made.
    """

    def __init__(self, existing: tuple[str, ...] = (), *, has_set_command: bool = True) -> None:
        #: Document name -> navigator id, in the Project Map.
        self.documents: dict[str, str] = {name: f"NAV-{name}" for name in existing}
        self.has_set_command = has_set_command
        self.refuse_create = False
        #: The add-on found the document showing part of the model (D248).
        self.made_whole = False
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["command"] != "API.ExecuteAddOnCommand":
            return {"succeeded": True, "result": {}}
        name = payload["parameters"]["addOnCommandId"]["commandName"]
        given = payload["parameters"].get("addOnCommandParameters") or {}
        self.sent.append((name, given))
        return {"succeeded": True, "result": {"addOnCommandResponse": self._answer(name, given)}}

    def _answer(self, command: str, given: dict[str, Any]) -> dict[str, Any]:
        if command == "GetCurrentWindowType":
            return {"currentWindowType": "FloorPlan"}
        if command == "GetAttributesByType":
            # A project with no fill to find by name: the shadows keep the pen
            # asked for and nothing else.
            return {"attributes": []}
        if command == "GetNavigatorItemTree":
            children: list[dict[str, Any]] = []
            if given.get("navigatorMapId") == "ProjectMap":
                children = [
                    {
                        "navigatorItem": {
                            "name": name,
                            "type": "DocumentFrom3DItem",
                            "navigatorItemId": {"guid": guid},
                        }
                    }
                    for name, guid in self.documents.items()
                ]
            return {"navigatorItemTree": {"rootItem": {"name": "root", "children": children}}}
        if command == "CreateDocumentFrom3D":
            if self.refuse_create:
                return {"error": {"code": 4002, "message": "unexpected property 'sunShadows'"}}
            self.documents[given["name"]] = f"NAV-{given['name']}"
            return {
                "success": True,
                "databaseId": {"guid": f"DB-{given['name']}"},
                "effects3D": 7,
                "shadowFill": {"fillIndex": 65, "fillPen": 3, "backgroundPen": 0, "contourPen": 3},
                "madeWhole": self.made_whole,
            }
        if command == "SetDocumentFrom3D":
            if not self.has_set_command:
                return {
                    "error": {
                        "code": 4010,
                        "message": "does not have the registered Add-On command",
                    }
                }
            return {
                "success": True,
                "effects3D": given.get("effects3D", 3),
                "madeWhole": self.made_whole,
            }
        if command == "GetDatabaseIdFromNavigatorItemId":
            navigator = given["navigatorItemIds"][0]["navigatorItemId"]["guid"]
            return {"databases": [{"databaseId": {"guid": f"DB-of-{navigator}"}}]}
        if command == "CreateViewMapFolder":
            return {"navigatorItemId": {"guid": "FOLDER"}}
        if command == "CreateViewsInViewMap":
            return {
                "navigatorItems": [
                    {"navigatorItemId": {"guid": f"VIEW-{view['name']}"}}
                    for view in given["viewsData"]
                ]
            }
        if command == "SetViewSettings":
            return {
                "executionResults": [
                    {"success": True} for _ in given["navigatorItemIdsWithViewSettings"]
                ]
            }
        if command == "GetPlace":
            # A Sydney project keeping AEST (D135): the hours go over unchanged.
            return {"success": True, "timeZoneInMinutes": 600, "summerTime": False}
        if command == "GetRenovationFilters":
            # Asked only to name the filter the run pins (D228); a project
            # whose filters go unnamed is named by guid.
            return {"renovationFilters": []}
        raise AssertionError(f"unscripted command {command!r}")

    def asked(self, command: str) -> list[dict[str, Any]]:
        return [given for name, given in self.sent if name == command]


SS = naming.prefix()


# -- the hours -----------------------------------------------------------------


def test_the_hours_are_the_shadow_diagrams_and_the_sun_down_is_left_out() -> None:
    times, labels = moments(dt.date(2024, 6, 21), [6, 9, 12, 15, 18])
    up, down = shadow_plans(SYDNEY, times, labels)

    assert [plan.label for plan in up] == ["9AM", "12PM", "3PM"]
    assert [plan.label for plan in down] == ["6AM", "6PM"]
    assert all(plan.altitude_deg > 0 for plan in up)
    # About 32.7 degrees at noon on the winter solstice in Sydney.
    assert up[1].altitude_deg == pytest.approx(32.7, abs=0.5)


def test_a_plan_is_named_captioned_and_referenced_for_its_hour() -> None:
    plan = ShadowPlan(when=dt.datetime(2024, 6, 21, 9, tzinfo=ZONE), label="9AM", altitude_deg=19.0)
    assert plan.caption == "JUNE 21 -9AM"  # the fills' sheets' own words
    assert plan.name() == f"{SS} Shadow Plan 21 Jun 09:00"
    assert plan.name("Existing") == f"{SS} Shadow Plan Existing 21 Jun 09:00"
    assert plan.reference == "SP0621-0900"
    assert plan.sun_for_archicad() == {
        "year": 2024,
        "month": 6,
        "day": 21,
        "hour": 9,
        "minute": 0,
        "second": 0,
        "summerTime": False,
    }


def test_a_plan_view_carries_no_3d_style() -> None:
    """Tapir refuses a 3D style on a view of a document, as the sun views
    found; a plan's drawing settings are the document's own."""
    settings = ShadowPlanSettings(
        layer_combination="04 | Shadow Diagrams",
        renovation_filter_guid="PLANNED",
        graphic_override="Shadow Plans",
        scale=1000,
    ).for_view()
    assert "d3styleName" not in settings
    assert settings["layerCombination"] == "04 | Shadow Diagrams"
    assert settings["drawingScale"] == 1000
    assert settings["renovationFilterGuid"] == {"guid": "PLANNED"}
    assert settings["graphicOverrideCombination"] == "Shadow Plans"


# -- the documents -------------------------------------------------------------------


def _plans(hours: list[int]) -> list[ShadowPlan]:
    times, labels = moments(dt.date(2024, 6, 21), hours)
    return shadow_plans(SYDNEY, times, labels)[0]


def test_every_document_looks_straight_down_with_its_own_sun_and_shadows_on() -> None:
    transport = PlanTransport()
    settings = ShadowPlanSettings(
        "04 | Shadow Diagrams", shadow_fill={"fillIndex": 65, "fillPen": 3}
    )

    made, said = make_shadow_plans(
        ArchicadConnection(transport), _plans([9, 12, 15]), settings=settings
    )

    created = transport.asked("CreateDocumentFrom3D")
    assert [c["name"] for c in created] == [
        f"{SS} Shadow Plan 21 Jun 09:00",
        f"{SS} Shadow Plan 21 Jun 12:00",
        f"{SS} Shadow Plan 21 Jun 15:00",
    ]
    assert all(c["viewAltitude"] == OVERHEAD_DEG for c in created)
    assert all(c["sunShadows"] is True for c in created)
    assert all(c["shadowFill"] == {"fillIndex": 65, "fillPen": 3} for c in created)
    assert [c["sun"]["hour"] for c in created] == [9, 12, 15]
    assert [c["referenceId"] for c in created] == ["SP0621-0900", "SP0621-1200", "SP0621-1500"]
    assert not transport.asked("SetDocumentFrom3D"), "nothing to re-set on a first run"
    assert said == []

    assert [one.reused for one in made] == [False, False, False]
    assert [one.effects for one in made] == [7, 7, 7]
    # One view per document, in the set's own folder, pinned as asked.
    views = transport.asked("CreateViewsInViewMap")
    assert [v["name"] for call in views for v in call["viewsData"]] == [c["name"] for c in created]
    assert transport.asked("CreateViewMapFolder") == [{"folderName": f"{SS} Shadow Plans"}]
    pinned = transport.asked("SetViewSettings")[-1]["navigatorItemIdsWithViewSettings"]
    assert all(p["viewSettings"]["layerCombination"] == "04 | Shadow Diagrams" for p in pinned)


def test_a_labelled_sets_folder_goes_in_the_runs_one_folder() -> None:
    """D221: a stack of five rows made eleven folders at the View Map root on
    Darlinghurst. A labelled set's folder is made inside the run's own
    ``<prefix> Shadow Plans``, so a run is one folder to look in or delete."""
    transport = PlanTransport()
    settings = ShadowPlanSettings("04 | Shadow Diagrams")

    make_shadow_plans(
        ArchicadConnection(transport), _plans([9]), settings=settings, set_label="EXISTING"
    )

    assert transport.asked("CreateViewMapFolder") == [
        {"folderName": f"{SS} Shadow Plans"},
        {"folderName": f"{SS} Shadow Plans EXISTING", "parentNavigatorItemId": {"guid": "FOLDER"}},
    ], "the run's folder first, then the set's inside it"


def test_a_rerun_re_sets_what_it_finds_and_copies_the_shadow_switch() -> None:
    """A 3D Document cannot be deleted through the API, so a rerun finds the
    last run's. It re-aims them and copies the shadow switch from one it made
    itself, rather than making a second document under the same name."""
    plans = _plans([9, 12])
    transport = PlanTransport(existing=(plans[0].name(),))

    made, said = make_shadow_plans(
        ArchicadConnection(transport), plans, settings=ShadowPlanSettings("04 | Shadow Diagrams")
    )

    assert [c["name"] for c in transport.asked("CreateDocumentFrom3D")] == [plans[1].name()]
    (reset,) = transport.asked("SetDocumentFrom3D")
    assert reset["databaseId"] == {"guid": f"DB-of-NAV-{plans[0].name()}"}
    assert reset["viewAltitude"] == OVERHEAD_DEG
    assert reset["sun"]["hour"] == 9
    assert reset["effects3D"] == 7, "copied from the document this run made"
    assert [one.reused for one in made] == [True, False]
    assert said == []


def test_a_rerun_that_made_nothing_says_the_shadows_are_as_they_were() -> None:
    plans = _plans([9, 12])
    transport = PlanTransport(existing=tuple(plan.name() for plan in plans))

    made, said = make_shadow_plans(
        ArchicadConnection(transport), plans, settings=ShadowPlanSettings("04 | Shadow Diagrams")
    )

    assert not transport.asked("CreateDocumentFrom3D")
    assert all("effects3D" not in reset for reset in transport.asked("SetDocumentFrom3D"))
    assert [one.reused for one in made] == [True, True]
    assert len(said) == 1 and "as the last run left them" in said[0]


def test_an_add_on_without_the_re_set_keeps_the_documents_and_says_so() -> None:
    plans = _plans([9])
    transport = PlanTransport(existing=(plans[0].name(),), has_set_command=False)

    made, said = make_shadow_plans(
        ArchicadConnection(transport), plans, settings=ShadowPlanSettings("04 | Shadow Diagrams")
    )

    assert made[0].reused and made[0].effects is None
    assert len(said) == 1 and "no SetDocumentFrom3D" in said[0]


def test_an_add_on_that_cannot_turn_the_shadows_on_is_said_plainly() -> None:
    transport = PlanTransport()
    transport.refuse_create = True
    with pytest.raises(ArchicadError, match="install the current build"):
        make_shadow_plans(
            ArchicadConnection(transport),
            _plans([9]),
            settings=ShadowPlanSettings("04 | Shadow Diagrams"),
        )


# -- the sheets ------------------------------------------------------------------------


def _made(day: dt.date, hours: list[int], set_label: str = "") -> list[MadePlan]:
    times, labels = moments(day, hours)
    plans = shadow_plans(SYDNEY, times, labels)[0]
    tag = f"{set_label}-" if set_label else ""
    return [
        MadePlan(
            plan=plan,
            view=StoreyView(0, plan.name(set_label), f"VIEW-{tag}{plan.stamp}"),
            reused=False,
        )
        for plan in plans
    ]


def test_a_sheet_is_a_day_dealt_as_the_fills_are() -> None:
    made = _made(dt.date(2024, 6, 21), list(range(9, 16))) + _made(dt.date(2024, 12, 21), [12])

    groups, cells = plan_sheet_groups(made, sheets="two")

    assert [name for name, _ in groups] == [
        f"{SS} Shadow Plans - JUNE 21 (1 of 2)",
        f"{SS} Shadow Plans - JUNE 21 (2 of 2)",
        f"{SS} Shadow Plans - DECEMBER 21",
    ]
    assert [caption for _, caption in groups[0][1]] == [
        "JUNE 21 -9AM",
        "JUNE 21 -10AM",
        "JUNE 21 -11AM",
        "JUNE 21 -12PM",
    ]
    assert cells == 4, "every sheet shares the fullest sheet's grid"


def test_a_labelled_set_has_sheets_of_its_own() -> None:
    groups, _ = plan_sheet_groups(
        _made(dt.date(2024, 6, 21), [9, 12]), sheets="each", set_label="Proposed"
    )
    assert [name for name, _ in groups] == [
        f"{SS} Shadow Plans Proposed - JUNE 21 9AM",
        f"{SS} Shadow Plans Proposed - JUNE 21 12PM",
    ]


# -- the command ---------------------------------------------------------------------


def test_the_command_draws_the_hours_the_sun_is_up_and_mends_what_it_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End to end over the scripted project: the hour before sunrise is said
    and skipped, the fill asked for reaches every document, the storey filter
    is taken off after the documents exist (D98), and the log says how long."""
    from typer.testing import CliRunner

    from sun_study import cli

    transport = PlanTransport()
    order: list[str] = []

    def mend(_connection: object) -> tuple[int, int, str]:
        order.append("mend")
        return 2, 2, ""

    sheets: list[Any] = []

    def place(_connection: object, made: Any, **kwargs: Any) -> tuple[list[Any], list[str]]:
        sheets.append((list(made), kwargs))
        return [], []

    monkeypatch.setattr(cli, "_connect", lambda *a, **k: ArchicadConnection(transport))
    monkeypatch.setattr(cli, "read_geo_location", lambda *a, **k: SYDNEY)

    def unfilter(_connection: object) -> str:
        order.append("unfilter")
        return ""

    monkeypatch.setattr(cli, "show_every_storey", unfilter)
    monkeypatch.setattr(cli, "mend_document_filters", mend)
    monkeypatch.setattr(cli, "planned_renovation_filter", lambda *a, **k: "PLANNED")
    monkeypatch.setattr(cli, "make_shadow_plan_sheets", place)
    # The command sets the global layer prefix to the shadow diagram's; put
    # it back after, so the site tests that follow see their own.
    monkeypatch.setattr(naming, "_prefix", naming.prefix())

    result = CliRunner().invoke(
        cli.app,
        [
            "shadow-plans",
            "--shadow-date",
            "06-21",
            "--shadow-hour",
            "6,9,12",
            "--shadow-pen",
            "3",
            "--label",
            "Proposed",
            "--layer-combination",
            "04 | Shadow Diagrams",
            # The combination is taken as it is: what it hides is the live
            # project's business, and the scripted one has no layers to read.
            "--no-site-context",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "JUNE 21 -6AM: the sun is below the horizon" in result.output
    created = transport.asked("CreateDocumentFrom3D")
    assert [c["sun"]["hour"] for c in created] == [9, 12]
    assert all(c["shadowFill"] == {"fillPen": 3} for c in created)
    pinned = transport.asked("SetViewSettings")[-1]["navigatorItemIdsWithViewSettings"]
    assert [p["viewSettings"]["layerCombination"] for p in pinned] == [
        "04 | Shadow Diagrams"
    ] * 2, "the plans show the combination the run was given"
    assert all("Proposed" in c["name"] for c in created)
    assert order == ["unfilter", "mend"], "the filter off before, and mended after"
    ((placed, kwargs),) = sheets
    assert [one.plan.label for one in placed] == ["9AM", "12PM"]
    assert kwargs["set_label"] == "Proposed"
    assert "timing: made the documents in" in result.output
    assert "timing: the whole run took" in result.output


def test_the_command_asks_for_the_combination_before_it_touches_archicad(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """There is no office combination to fall back on (D156): which one shows
    the ground under the buildings is the project's to say. A run that names
    none is a usage error, said before Archicad is asked anything, rather than
    plans pinned to a combination the project may not have."""
    from typer.testing import CliRunner

    from sun_study import cli

    connected: list[object] = []
    monkeypatch.setattr(cli, "_connect", lambda *a, **k: connected.append(a))
    monkeypatch.setattr(naming, "_prefix", naming.prefix())

    result = CliRunner().invoke(
        cli.app, ["shadow-plans", "--shadow-date", "06-21", "--shadow-hour", "9,12"]
    )

    assert result.exit_code == 2, result.output
    assert "--layer-combination" in result.output
    assert connected == [], "it asked Archicad before saying what was missing"


def test_the_context_the_site_tools_drew_is_shown_when_the_combination_hides_it() -> None:
    """Redfern, 8 October 2026: the office's combination hid every layer the
    site tools had drawn the context on, and the plans held the proposal's
    slab on a blank page. What the project has and the combination hides is
    what the plans switch on; a layer the project lacks is nobody's."""
    wanted = site_context_layers()
    # Under the office's site group when it has one, the template's words alone
    # when it has none (D156).
    assert [w.removeprefix(naming.context_prefix()).lstrip() for w in wanted] == [
        "Site Context.Terrain",
        "Site Context.Roads",
        "Site Context.Buildings",
        "Site Context.Future buildings",
    ]
    names = {"t": wanted[0], "b": wanted[2], "s": "01 | Floor.Structural"}
    hidden = {"t": True, "b": False, "s": False}
    assert hidden_among(wanted, names, hidden) == [wanted[0]]
    assert hidden_among(wanted, names, {"t": False, "b": False}) == []
    assert hidden_among(("01 | Floor.Structural",), names, {"s": True}) == ["01 | Floor.Structural"]


# -- the stack -----------------------------------------------------------------------

EXISTING = LegendRow("EXISTING", ("03 | Site Context.Buildings",), BASELINE)
FUTURE = LegendRow("FUTURE", ("03 | Site Context.Future",), BASELINE)
TOD = LegendRow("TOD", ("20 | Massing.TOD",), SCENARIO)
PROPOSED = LegendRow("PROPOSED", ("20 | Massing.Envelope", "20 | Massing.Podium"), SCENARIO)


def test_the_proposals_are_named_proposed_and_numbered_in_the_order_given() -> None:
    """Whatever the office calls its massings this week, the sets are
    Proposed 1, 2, 3 -- or Proposed alone when there is one."""
    assert stack_labels(0) == []
    assert stack_labels(1) == ["Proposed"]
    assert stack_labels(3) == ["Proposed 1", "Proposed 2", "Proposed 3"]


def test_existing_and_proposed_are_one_source_and_a_scenario_each() -> None:
    rows = legend_from_existing_and_proposed(
        ["03 | Site Context.Buildings"], [["20 | Massing.SEARs"], ["20 | Massing.Envelope"]]
    )
    assert [(row.label, row.role) for row in rows] == [
        ("Existing", BASELINE),
        ("Proposed 1", SCENARIO),
        ("Proposed 2", SCENARIO),
    ]
    assert legend_from_existing_and_proposed([], [["P"]])[0] == LegendRow(
        "Proposed", ("P",), SCENARIO
    )


def test_sources_accumulate_and_scenarios_stand_on_every_source() -> None:
    """A source shows itself and every earlier source; a scenario shows every
    source and itself; each hides the other rows. What the base combination
    hides that every set needs rides along as also_show."""
    rows = legend_combinations(
        [EXISTING, FUTURE, TOD, PROPOSED], also_show=["03 | Site Context.Terrain"]
    )
    assert [label for label, _, _ in rows] == ["EXISTING", "FUTURE", "TOD", "PROPOSED"]
    existing, future, tod, proposed = rows
    assert existing[1] == ("03 | Site Context.Terrain", "03 | Site Context.Buildings")
    assert existing[2] == (
        "03 | Site Context.Future",
        "20 | Massing.TOD",
        "20 | Massing.Envelope",
        "20 | Massing.Podium",
    )
    assert future[1][-2:] == ("03 | Site Context.Buildings", "03 | Site Context.Future")
    assert tod[1] == (
        "03 | Site Context.Terrain",
        "03 | Site Context.Buildings",
        "03 | Site Context.Future",
        "20 | Massing.TOD",
    )
    assert tod[2] == ("20 | Massing.Envelope", "20 | Massing.Podium")
    assert proposed[2] == ("20 | Massing.TOD",)


def test_the_legend_order_is_kept_however_the_roles_are_interleaved() -> None:
    rows = legend_combinations([TOD, EXISTING])
    assert [label for label, _, _ in rows] == ["TOD", "EXISTING"]
    assert rows[0][1] == ("03 | Site Context.Buildings", "20 | Massing.TOD")


def test_a_layer_two_scenarios_share_is_shown_by_both() -> None:
    first = LegendRow("A", ("20 | Podium", "20 | Tower A"), SCENARIO)
    second = LegendRow("B", ("20 | Podium", "20 | Tower B"), SCENARIO)
    (_, show_a, hide_a), (_, show_b, hide_b) = legend_combinations([first, second])
    assert "20 | Podium" in show_a and "20 | Podium" not in hide_a
    assert "20 | Podium" in show_b and "20 | Podium" not in hide_b
    assert hide_a == ("20 | Tower B",) and hide_b == ("20 | Tower A",)


def test_the_stack_reads_scenarios_first_then_sources_last_to_first() -> None:
    """Bottom to top. The first source is on top, so its shadow is drawn in
    its colour; each later source is seen only where those above cast nothing;
    the scenarios lie under every source, the last named over the earlier."""
    order = stack_order([EXISTING, FUTURE, TOD, PROPOSED])
    assert [row.label for row in order] == ["TOD", "PROPOSED", "FUTURE", "EXISTING"]
    assert [row.label for row in stack_order([EXISTING])] == ["EXISTING"]


def test_a_stack_makes_a_set_per_row_and_lets_the_lower_ones_show_through() -> None:
    """Each set under its own combination and label, each solid in its own
    pen, every set's surfaces filled in the transparent pen: the shadows are
    drawn, in the row's pen, and nothing else is (D142)."""
    transport = PlanTransport()
    settings = ShadowPlanSettings("04 | Shadow Diagrams", shadow_fill={"fillIndex": 1})

    stack, said = make_shadow_plan_stack(
        ArchicadConnection(transport),
        _plans([9, 12]),
        settings=settings,
        members=[
            PlanSet("PROPOSED", f"{SS} Shadow Plans PROPOSED", 95),
            PlanSet("FUTURE", f"{SS} Shadow Plans FUTURE", 94),
            PlanSet("EXISTING", f"{SS} Shadow Plans EXISTING", 93),
        ],
    )

    assert said == []
    assert [label for label, _ in stack.piles] == ["PROPOSED", "FUTURE", "EXISTING"]
    created = transport.asked("CreateDocumentFrom3D")
    assert [c["name"] for c in created[::2]] == [
        f"{SS} Shadow Plan PROPOSED 21 Jun 09:00",
        f"{SS} Shadow Plan FUTURE 21 Jun 09:00",
        f"{SS} Shadow Plan EXISTING 21 Jun 09:00",
    ]
    assert all("fillUncutSurfaces" not in c for c in created)
    assert [c["uncutSurfaces"] for c in created[::2]] == [STACK_SURFACES] * 3
    assert STACK_SURFACES == {"fill": True, "fillType": "penColor", "pen": 0}
    assert [c["shadowFill"] for c in created[::2]] == [
        {"fillIndex": 1, "fillPen": 95, "backgroundPen": 95},
        {"fillIndex": 1, "fillPen": 94, "backgroundPen": 94},
        {"fillIndex": 1, "fillPen": 93, "backgroundPen": 93},
    ]
    pinned = transport.asked("SetViewSettings")
    combinations = dict.fromkeys(
        row["viewSettings"]["layerCombination"]
        for ask in pinned
        for row in ask["navigatorItemIdsWithViewSettings"]
    )
    assert list(combinations) == [
        f"{SS} Shadow Plans PROPOSED",
        f"{SS} Shadow Plans FUTURE",
        f"{SS} Shadow Plans EXISTING",
    ], "each set's views pinned to its own combination"


def test_a_rerun_of_a_stack_re_sets_the_surfaces_too() -> None:
    """A document an earlier run made is put back the way this run wants it."""
    transport = PlanTransport(
        existing=(
            f"{SS} Shadow Plan PROPOSED 21 Jun 09:00",
            f"{SS} Shadow Plan EXISTING 21 Jun 09:00",
        )
    )
    make_shadow_plan_stack(
        ArchicadConnection(transport),
        _plans([9]),
        settings=ShadowPlanSettings("04 | Shadow Diagrams"),
        members=[PlanSet("PROPOSED", "P", 94), PlanSet("EXISTING", "X", 93)],
    )
    lowest, upper = transport.asked("SetDocumentFrom3D")
    assert lowest["uncutSurfaces"] == STACK_SURFACES == upper["uncutSurfaces"]
    assert upper["shadowFill"] == {"fillPen": 93, "backgroundPen": 93}


def test_a_row_already_there_takes_the_shadow_switch_from_a_row_made_this_run() -> None:
    """A new row (TOD) made below a row an earlier run made (EXISTING): the
    existing row's documents are re-set with the switch the new documents
    were made with, and the run does not say every document was there."""
    transport = PlanTransport(existing=(f"{SS} Shadow Plan EXISTING 21 Jun 09:00",))
    _, said = make_shadow_plan_stack(
        ArchicadConnection(transport),
        _plans([9]),
        settings=ShadowPlanSettings("04 | Shadow Diagrams"),
        members=[PlanSet("TOD", "T", 95), PlanSet("EXISTING", "X", 93)],
    )
    (reset,) = transport.asked("SetDocumentFrom3D")
    assert reset["effects3D"] == 7, "the switch of the TOD document just made"
    assert not any("already there" in line for line in said)


def _stack(day: dt.date, hours: list[int], *labels: str) -> Stack:
    """A stack of the labels, bottom to top, every set with every hour."""
    return Stack(piles=tuple((label, tuple(_made(day, hours, label))) for label in labels))


def test_a_combined_sheet_holds_every_set_of_an_hour_in_one_cell() -> None:
    """Named for the combined set; each cell's pile reads bottom to top, the
    top drawing named for the hour alone as the cell's one title (D148) and
    the ones under it apart for the hour and the set, since a sheet finds its
    drawings by name."""
    stack = _stack(dt.date(2024, 6, 21), [9, 12, 15], "PROPOSED", "FUTURE", "EXISTING")

    groups, cells = stack_sheet_groups(stack, sheets="one")

    assert [name for name, _ in groups] == [f"{SS} Shadow Plans Combined - JUNE 21"]
    assert cells == 3
    first_cell = groups[0][1][0]
    assert first_cell == [
        ("VIEW-PROPOSED-21 Jun 09:00", "JUNE 21 -9AM PROPOSED"),
        ("VIEW-FUTURE-21 Jun 09:00", "JUNE 21 -9AM FUTURE"),
        ("VIEW-EXISTING-21 Jun 09:00", "JUNE 21 -9AM"),
    ]
    assert [len(pile) for pile in groups[0][1]] == [3, 3, 3]
    names = [name for pile in groups[0][1] for _, name in pile]
    assert len(set(names)) == len(names), "no two drawings of a sheet share a name"


def test_an_hour_a_set_lacks_is_left_out_of_that_cell() -> None:
    day = dt.date(2024, 6, 21)
    stack = Stack(
        piles=(
            ("PROPOSED", tuple(_made(day, [9, 12], "PROPOSED"))),
            ("EXISTING", tuple(_made(day, [9], "EXISTING"))),
        )
    )
    groups, _ = stack_sheet_groups(stack, sheets="one")
    assert [len(pile) for pile in groups[0][1]] == [2, 1]
    assert groups[0][1][1] == [("VIEW-PROPOSED-21 Jun 12:00", "JUNE 21 -12PM")], (
        "the set left on top of a cell carries its title"
    )


def test_the_combined_sheets_remove_their_stale_sheets_and_clear_the_upper_drawings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sun_study.archicad import shadow_plans as module

    removed: list[tuple[str, set[str]]] = []
    placed: list[Any] = []

    def forget(_connection: object, stem: str, keep: Any) -> list[str]:
        removed.append((stem, set(keep)))
        return [f"{stem}OLD"]

    def place(_connection: object, groups: Any, **kwargs: Any) -> list[Any]:
        placed.append((groups, kwargs))
        return []

    from sun_study.archicad.layout import LayoutReport

    redrawn: list[str] = []

    def place_one(_connection: object, groups: Any, **kwargs: Any) -> list[Any]:
        place(_connection, groups, **kwargs)
        return [
            LayoutReport(name, 2, (), 500.0, (), database_id=f"DB-{name}") for name, _ in groups
        ]

    def redraw(_connection: object, database_id: str) -> str | None:
        redrawn.append(database_id)
        return "could not redraw"

    titled: list[tuple[str, Any]] = []

    def one_title(_connection: object, database_id: str, piles: Any) -> str | None:
        titled.append((database_id, piles))
        return "could not title"

    monkeypatch.setattr(module, "remove_stale_layouts", forget)
    monkeypatch.setattr(module, "place_stacks_on_sheets", place_one)
    monkeypatch.setattr(module, "update_drawings", redraw)
    monkeypatch.setattr(module, "one_title_per_pile", one_title)
    stack = _stack(dt.date(2024, 6, 21), [9, 12], "PROPOSED", "EXISTING")

    reports, gone, said = make_stack_sheets(
        ArchicadConnection(PlanTransport()), stack, sheets="one", scale=500.0
    )

    assert len(reports) == 1
    assert redrawn == [f"DB-{SS} Shadow Plans Combined - JUNE 21"], "every sheet redrawn"
    ((titled_sheet, titled_piles),) = titled
    assert titled_sheet == f"DB-{SS} Shadow Plans Combined - JUNE 21"
    assert [name for _, name in titled_piles[0]] == ["JUNE 21 -9AM PROPOSED", "JUNE 21 -9AM"]
    assert said == ["could not title", "could not redraw"]

    assert removed == [
        (f"{SS} Shadow Plans Combined - ", {f"{SS} Shadow Plans Combined - JUNE 21"})
    ]
    assert gone == [f"{SS} Shadow Plans Combined - OLD"]
    ((groups, kwargs),) = placed
    assert len(groups) == 1 and kwargs["cells"] == 2 and kwargs["scale"] == 500.0
    assert kwargs["transparent_above_lowest"] is True


class ArrangeTransport:
    """Answers ArrangeDrawings and records what was asked."""

    def __init__(self) -> None:
        self.asked: list[dict[str, Any]] = []

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        given = payload["parameters"].get("addOnCommandParameters") or {}
        if "drawings" not in given:
            # The read of the drawings' levels before a stacking: none is
            # on top yet, so the stacking is asked for.
            return {"succeeded": True, "result": {"addOnCommandResponse": {}}}
        self.asked.append(given)
        return {
            "succeeded": True,
            "result": {
                "addOnCommandResponse": {"success": True, "arranged": len(given["drawings"])}
            },
        }


def test_the_stacking_order_is_asked_of_the_add_on_only_when_wanted() -> None:
    """An add-on built before the switch refuses a field it does not know, so
    the plain placement sends none."""
    from sun_study.archicad.sun_eyes import arrange_drawings

    transport = ArrangeTransport()
    cell = (0.1, 0.1, 0.4, 0.4)
    arrange_drawings(ArchicadConnection(transport), "LAYOUT", [("A", cell)])
    arrange_drawings(
        ArchicadConnection(transport), "LAYOUT", [("P", cell), ("E", cell)], stack=True
    )
    plain, stacked = transport.asked
    assert "stack" not in plain
    assert stacked["stack"] is True
    assert [d["guid"] for d in stacked["drawings"]] == ["P", "E"], "bottom to top"
    assert stacked["drawings"][0]["frame"] == stacked["drawings"][1]["frame"]
    assert all("transparentBackground" not in d for d in stacked["drawings"])


def test_a_transparent_background_is_sent_per_drawing_only_when_asked() -> None:
    from sun_study.archicad.sun_eyes import arrange_drawings

    transport = ArrangeTransport()
    cell = (0.1, 0.1, 0.4, 0.4)
    arrange_drawings(
        ArchicadConnection(transport),
        "LAYOUT",
        [("P", cell), ("F", cell), ("E", cell)],
        stack=True,
        transparent=[False, True, True],
    )
    (asked,) = transport.asked
    assert [d["transparentBackground"] for d in asked["drawings"]] == [False, True, True]
    with pytest.raises(ValueError, match="2 transparency flags for 1 drawings"):
        arrange_drawings(
            ArchicadConnection(transport), "LAYOUT", [("P", cell)], transparent=[False, True]
        )


def cli_module() -> Any:
    from sun_study import cli

    return cli


#: How the stacked runs below are given their ground, unless a test says.
_UNDER_A_COMBINATION = ("--layer-combination", "04 | Shadow Diagrams", "--no-site-context")


def _stacked_command(
    monkeypatch: pytest.MonkeyPatch,
    *legend_args: str,
    ground_args: tuple[str, ...] = _UNDER_A_COMBINATION,
    pen_set_made: bool = True,
) -> tuple[Any, PlanTransport, list[tuple[str, list[str], list[str], str]], list[Any]]:
    """Run shadow-plans over the scripted project with the given legend;
    ``pen_set_made`` False is an Archicad before 27, which cannot make one."""
    from typer.testing import CliRunner

    from sun_study import cli

    transport = PlanTransport()
    combinations: list[tuple[str, list[str], list[str], str]] = []

    def pin(_connection: object, name: str, *, show: Any, hide: Any, base: str = "") -> str:
        combinations.append((name, list(show), list(hide), base))
        return name

    sheets: list[Any] = []

    def place(
        _connection: object, stack: Any, **kwargs: Any
    ) -> tuple[list[Any], list[str], list[str]]:
        sheets.append((stack, kwargs))
        return [], [], []

    monkeypatch.setattr(cli, "_connect", lambda *a, **k: ArchicadConnection(transport))
    monkeypatch.setattr(cli, "read_geo_location", lambda *a, **k: SYDNEY)
    monkeypatch.setattr(cli, "show_every_storey", lambda _c: "")
    monkeypatch.setattr(cli, "mend_document_filters", lambda _c: (0, 0, ""))
    monkeypatch.setattr(cli, "planned_renovation_filter", lambda *a, **k: "PLANNED")
    monkeypatch.setattr(cli, "ensure_layer_combination", pin)
    from sun_study.archicad.layout import NavigatorItem
    from sun_study.archicad.plan_sheet import PlanWindow

    pen_sets: list[tuple[str, str, dict[int, Any]]] = []

    def make_pen_set(_c: object, name: str, source: str, colours: Any) -> int | None:
        pen_sets.append((name, source, dict(colours)))
        return 42 if pen_set_made else None

    monkeypatch.setattr(cli, "pen_table", lambda _c, **_k: ())
    monkeypatch.setattr(cli, "_pen_source", lambda _c, _p: ("PT-GUID", "Office Pens"))
    monkeypatch.setattr(cli, "legend_pen_set", make_pen_set)
    monkeypatch.setattr(cli, "plan_window", lambda _c, _n: PlanWindow(-100.0, -60.0, 100.0, 140.0))
    monkeypatch.setattr(cli, "master_layouts", lambda _c: ())
    monkeypatch.setattr(
        cli,
        "choose_master",
        lambda _m, wanted: NavigatorItem("MASTER", wanted or "A1", "MasterLayoutItem", ""),
    )
    monkeypatch.setattr(cli, "cell_size_mm", lambda *_a, **_k: (230.0, 540.0))
    from sun_study.archicad import context_model

    monkeypatch.setattr(context_model, "boundary_layer", lambda *_a: None)
    monkeypatch.setattr(cli, "make_stack_sheets", place)
    monkeypatch.setattr(naming, "_prefix", naming.prefix())
    monkeypatch.setattr(cli, "_PEN_SETS_MADE", pen_sets, raising=False)

    result = CliRunner().invoke(
        cli.app,
        [
            "shadow-plans",
            "--shadow-date",
            "06-21",
            "--shadow-hour",
            "9,12",
            *ground_args,
            *legend_args,
        ],
    )
    return result, transport, combinations, sheets


def test_the_terrain_is_the_base_every_rows_combination_is_made_from(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D218: named, the ground is a combination of the run's own -- the
    terrain on, everything else off -- and every row's is made from it, so
    the documents show the terrain and the rows and nothing else. The site
    tools' context is not switched on behind it: a neighbour shown that way
    would cast a shadow no row owns."""
    grounds: list[list[str]] = []

    def ground(_connection: object, layers: Any) -> str:
        grounds.append(list(layers))
        return "Shadow | Shadow Plans Terrain"

    def no_context(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the site context was looked for under --terrain")

    monkeypatch.setattr(cli_module(), "ground_combination", ground)
    monkeypatch.setattr(cli_module(), "combination_states", no_context)

    result, _transport, combinations, _sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-scenario",
        "PROPOSED=20 | Massing.Envelope",
        ground_args=("--terrain", "03 | Site Context.Terrain", "--terrain", "03 | Roads"),
    )

    assert result.exit_code == 0, result.output
    assert grounds == [["03 | Site Context.Terrain", "03 | Roads"]]
    assert [row[3] for row in combinations] == ["Shadow | Shadow Plans Terrain"] * 2
    assert combinations[1][1] == ["03 | Site Context.Buildings", "20 | Massing.Envelope"]
    assert "the ground: '03 | Site Context.Terrain', '03 | Roads', in every document" in (
        result.output
    )


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--terrain", "T"], "nothing casts a shadow"),
        (["--terrain", "T", "--existing", "B"], "nothing casts a shadow"),
        (
            ["--terrain", "T", "--layer-combination", "C", "--shadow-scenario", "P=M"],
            "not both",
        ),
        (["--terrain", "T", "--shadow-source", "EXISTING=B,t"], "in a legend row"),
        (["--shadow-scenario", "P=M"], "--terrain"),
        (["--terrain", "T", "--shadow-scenario", "P=M", "--flat", "--live", "Q"], "no legend row"),
    ],
)
def test_the_terrain_is_refused_before_archicad_is_asked_anything(
    monkeypatch: pytest.MonkeyPatch, args: list[str], said: str
) -> None:
    """D218: the terrain with no row casts nothing, beside a combination it
    is two answers to one question, and in a row it would be a caster; none
    is run, and none of it needs Archicad to tell."""
    from typer.testing import CliRunner

    from sun_study import cli

    connected: list[object] = []
    monkeypatch.setattr(cli, "_connect", lambda *a, **k: connected.append(a))
    monkeypatch.setattr(naming, "_prefix", naming.prefix())

    result = CliRunner().invoke(cli.app, ["shadow-plans", "--shadow-date", "06-21", *args])

    assert result.exit_code == 2, result.output
    # The error comes in a box as wide as the terminal, and on an 80-column
    # runner the box's border cuts the sentence: read the words, not the box.
    words = " ".join(result.output.replace("│", " ").split())
    assert said in words
    assert connected == [], "it asked Archicad before saying what was wrong"


def test_the_terrains_combination_shows_the_terrain_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D218: every layer of the project is said, the terrain on and the rest
    off, whatever the plan shows now; a terrain the project lacks is refused,
    since the shadows would land on nothing."""
    from sun_study.archicad import shadow_plans as module

    made: list[tuple[str, list[str], list[str], str]] = []

    def pin(_connection: object, name: str, *, show: Any, hide: Any, base: str = "") -> str:
        made.append((name, list(show), list(hide), base))
        return name

    monkeypatch.setattr(
        module, "layer_names", lambda _c: ["03 | Site Context.Terrain", "Trees", "Furniture"]
    )
    monkeypatch.setattr(module, "ensure_layer_combination", pin)
    monkeypatch.setattr(naming, "_prefix", naming.SHADOW_PREFIX)

    name = ground_combination(ArchicadConnection(PlanTransport()), ["03 | site context.terrain"])

    assert made == [
        (name, ["03 | Site Context.Terrain"], ["Trees", "Furniture"], ""),
    ], "spelt as the project spells it, and everything else off"
    assert name.endswith("Shadow Plans Terrain")
    with pytest.raises(ArchicadError, match="No layer named 'Terain'"):
        ground_combination(ArchicadConnection(PlanTransport()), ["Terain"])


def test_the_stacked_command_takes_the_shadow_diagrams_legend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End to end: --shadow-source and --shadow-scenario as the shadow diagram
    takes them, a combination per row made from the base, a set of documents
    per row in stacking order, the lowest filled and the rest transparent, and
    one combined sheet set."""
    result, transport, combinations, sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-source",
        "FUTURE=03 | Site Context.Future",
        "--shadow-scenario",
        "TOD=20 | Massing.TOD",
        "--shadow-scenario",
        "PROPOSED=20 | Massing.Envelope, 20 | Massing.Podium",
        "--label",
        "Ignored",
    )

    assert result.exit_code == 0, result.output
    assert "--label 'Ignored' is set aside" in result.output
    prefix = naming.SHADOW_PREFIX
    assert [row[0] for row in combinations] == [
        f"{prefix} Shadow Plans EXISTING",
        f"{prefix} Shadow Plans FUTURE",
        f"{prefix} Shadow Plans TOD",
        f"{prefix} Shadow Plans PROPOSED",
    ]
    assert all(row[3] == "04 | Shadow Diagrams" for row in combinations)
    assert combinations[1][1] == ["03 | Site Context.Buildings", "03 | Site Context.Future"]
    assert combinations[3][2] == ["20 | Massing.TOD"]
    created = transport.asked("CreateDocumentFrom3D")
    assert [c["name"] for c in created[::2]] == [
        f"{prefix} Shadow Plan TOD 21 Jun 09:00",
        f"{prefix} Shadow Plan PROPOSED 21 Jun 09:00",
        f"{prefix} Shadow Plan FUTURE 21 Jun 09:00",
        f"{prefix} Shadow Plan EXISTING 21 Jun 09:00",
    ], "made bottom to top"
    assert [c["uncutSurfaces"] for c in created[::2]] == [STACK_SURFACES] * 4
    pens = {c["name"].split()[-4]: c["shadowFill"]["fillPen"] for c in created[::2]}
    assert list(pens) == ["TOD", "PROPOSED", "FUTURE", "EXISTING"]
    assert len(set(pens.values())) == 4, "a pen of its own for every row"
    ((stack, kwargs),) = sheets
    assert [label for label, _ in stack.piles] == ["TOD", "PROPOSED", "FUTURE", "EXISTING"]
    assert kwargs["sheets"] == "two"
    assert "TOD < PROPOSED < FUTURE < EXISTING" in result.output
    # D143: a 200 m window in a 230 mm cell is 1:1000; the drawings print in
    # the stack's own pen set; the legend is in the legend's words and colours.
    assert kwargs["scale"] == 1000.0
    assert kwargs["window"].centre == (0.0, 40.0)
    assert kwargs["pen_table_index"] == 42
    assert kwargs["legend"][0] == ("EXISTING NEIGHBOURING BUILDINGS", (235, 235, 235))
    # D156: the row's own words, not one council's controls.
    assert [words for words, _ in kwargs["legend"]][2:] == [
        "TOD BUILDING ENVELOPE",
        "PROPOSED BUILDING ENVELOPE",
    ]
    ((name, source, colours),) = cli_module()._PEN_SETS_MADE
    assert name == f"{prefix} Shadow Plans" and source == "PT-GUID"
    assert set(colours.values()) == {
        (235, 235, 235),
        (216, 216, 216),
        (207, 215, 224),
        (156, 172, 191),
    }, "every row's pen set to its legend colour"
    assert "drawn at 1:1000" in result.output


def test_existing_and_proposed_still_make_a_stack_and_take_their_pens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, transport, combinations, sheets = _stacked_command(
        monkeypatch,
        "--existing",
        "03 | Site Context.Buildings",
        "--proposed",
        "20 | Massing.SEARs",
        "--proposed",
        "20 | Massing.Envelope, 20 | Massing.Podium",
        "--proposed-pen",
        "150",
    )

    assert result.exit_code == 0, result.output
    prefix = naming.SHADOW_PREFIX
    assert [row[0] for row in combinations] == [
        f"{prefix} Shadow Plans Existing",
        f"{prefix} Shadow Plans Proposed 1",
        f"{prefix} Shadow Plans Proposed 2",
    ]
    assert combinations[2][2] == ["20 | Massing.SEARs"]
    created = transport.asked("CreateDocumentFrom3D")
    pens = [c["shadowFill"]["fillPen"] for c in created[::2]]
    assert pens[0] == 150, "the pen given for Proposed 1, at the bottom"
    assert "pen 150  given" in result.output
    ((_, _, colours),) = cli_module()._PEN_SETS_MADE
    assert 150 not in colours, "a pen somebody gave keeps its own colour"
    ((stack, _),) = sheets
    assert [label for label, _ in stack.piles] == ["Proposed 1", "Proposed 2", "Existing"]


def test_a_row_given_a_colour_is_drawn_in_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """D246. Asked on Darlinghurst, 17 Dec 2026: existing dark grey, the LEP
    envelope mid grey, LEP + 30% orange and the proposal blue. By name the
    legend makes EXISTING its lightest grey, and a row it does not know takes
    the next grey or blue by its place, so the sheet came out the other way
    round from the office's markup."""
    result, transport, _, sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-source",
        "LEP ENVELOPE=01 | Floor.Structural",
        "--shadow-scenario",
        "LEP + 30%=01 | Floor.Structural",
        "--shadow-scenario",
        "PROPOSED=01 | Floor.Structural",
        "--row-colour",
        "existing=#5a5a5a",
        "--row-colour",
        "LEP ENVELOPE=150,150,150",
        "--row-colour",
        "LEP + 30%=#f08c28",
        "--row-colour",
        "PROPOSED=#3c78c8",
    )

    assert result.exit_code == 0, result.output
    ((_, kwargs),) = sheets
    assert kwargs["legend"] == [
        ("EXISTING NEIGHBOURING BUILDINGS", (90, 90, 90)),
        ("LEP ENVELOPE", (150, 150, 150)),
        ("LEP + 30%", (240, 140, 40)),
        ("PROPOSED BUILDING ENVELOPE", (60, 120, 200)),
    ], "the row's own colour on the legend, matched by the label however it is cased"
    ((_, _, colours),) = cli_module()._PEN_SETS_MADE
    assert set(colours.values()) == {(90, 90, 90), (150, 150, 150), (240, 140, 40), (60, 120, 200)}
    created = transport.asked("CreateDocumentFrom3D")
    assert len({c["shadowFill"]["fillPen"] for c in created[::2]}) == 4


def test_with_no_pen_set_made_the_drawings_print_in_the_table_the_pens_came_from(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D246. Archicad 26 cannot make the stack's pen set, so each row's pen
    is the nearest the source table has -- and a drawing on a layout prints
    in the layout's pen set unless it is given one (D244). The sheets are
    told the source table's index, so the pens print as they were matched."""
    cli = cli_module()
    monkeypatch.setattr(cli, "pen_table_index", lambda _c, guid: 7 if guid == "PT-GUID" else None)
    result, _, _, sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-scenario",
        "PROPOSED=20 | Massing.Envelope",
    )
    assert result.exit_code == 0, result.output
    ((_, made),) = sheets
    assert made["pen_table_index"] == 42, "the stack's own pen set, where one was made"

    result, _, _, sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-scenario",
        "PROPOSED=20 | Massing.Envelope",
        pen_set_made=False,
    )
    assert result.exit_code == 0, result.output
    assert "cannot make a pen set" in result.output
    ((_, kwargs),) = sheets
    assert kwargs["pen_table_index"] == 7


def test_a_row_colour_names_a_row_and_a_colour(monkeypatch: pytest.MonkeyPatch) -> None:
    for wrong in ("FUTURE=#808080", "EXISTING=grey"):
        result, _, _, _ = _stacked_command(
            monkeypatch,
            "--shadow-source",
            "EXISTING=03 | Site Context.Buildings",
            "--shadow-scenario",
            "PROPOSED=20 | Massing.Envelope",
            "--row-colour",
            wrong,
        )
        assert result.exit_code != 0, wrong
        assert "--row-colour takes LABEL=COLOUR" in result.output or "a colour is" in result.output


def test_the_two_ways_of_naming_the_legend_do_not_mix(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _, _, _ = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--proposed",
        "20 | Massing.SEARs",
    )
    assert result.exit_code != 0
    assert "Name the legend one way" in result.output


def test_the_sun_date_is_in_archicads_own_clock_when_the_add_on_reports_one() -> None:
    """D135. Archicad reads a sun date in the project location's time zone.
    The sample project keeps UTC+3 while its hours were asked for in Dubai
    (UTC+4), and every document was drawn an hour late. With the clock
    known, 09:00 Dubai goes over as 08:00 in Archicad's clock, daylight
    saving off, and the document is still named for 09:00."""
    dubai = ZoneInfo("Asia/Dubai")
    plan = ShadowPlan(
        when=dt.datetime(2024, 6, 21, 9, tzinfo=dubai),
        label="9AM",
        altitude_deg=43.6,
        clock_minutes=180,
    )
    assert plan.sun_for_archicad() == {
        "year": 2024,
        "month": 6,
        "day": 21,
        "hour": 8,
        "minute": 0,
        "second": 0,
        "summerTime": False,
    }
    assert plan.name() == f"{SS} Shadow Plan 21 Jun 09:00"
    assert plan.reference == "SP0621-0900"


def test_daylight_saving_is_folded_into_archicads_clock_rather_than_flagged() -> None:
    """A Sydney 21 December 09:00 is AEDT, UTC+11; a project keeping AEST,
    UTC+10, is handed 08:00 with the flag off, which is the same instant."""
    plan = ShadowPlan(
        when=dt.datetime(2024, 12, 21, 9, tzinfo=ZONE),
        label="9AM",
        altitude_deg=50.0,
        clock_minutes=600,
    )
    sent = plan.sun_for_archicad()
    assert (sent["day"], sent["hour"], sent["summerTime"]) == (21, 8, False)


def test_without_a_clock_the_wall_clock_and_its_daylight_flag_go_over_as_before() -> None:
    plan = ShadowPlan(
        when=dt.datetime(2024, 12, 21, 9, tzinfo=ZONE), label="9AM", altitude_deg=50.0
    )
    sent = plan.sun_for_archicad()
    assert (sent["hour"], sent["summerTime"]) == (9, True)


def test_shadow_plans_carry_the_clock_onto_every_plan() -> None:
    moments = [dt.datetime(2024, 6, 21, hour, tzinfo=ZONE) for hour in (9, 12)]
    up, _ = shadow_plans(SYDNEY, moments, ["9AM", "12PM"], clock_minutes=600)
    assert [plan.clock_minutes for plan in up] == [600, 600]
    assert [plan.sun_for_archicad()["hour"] for plan in up] == [9, 12]


class RedrawTransport:
    """Answers UpdateDrawings with success, or with Tapir's error, and records it."""

    def __init__(self, *, refuse: bool = False) -> None:
        self.refuse = refuse
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = payload["parameters"]["addOnCommandId"]["commandName"]
        given = payload["parameters"].get("addOnCommandParameters") or {}
        self.sent.append((name, given))
        if name == "GetAddOnVersion":
            answer: dict[str, Any] = {"version": "1.5.8"}
        elif self.refuse:
            answer = {"error": {"code": 1, "message": "needs Archicad 27"}}
        else:
            answer = {"success": True}
        return {"succeeded": True, "result": {"addOnCommandResponse": answer}}


def test_a_sheet_is_redrawn_through_tapir_and_a_refusal_is_said_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D142: a drawing of a 3D Document is not redrawn when the document is
    re-set, so the combined sheet asks for it; an Archicad that cannot is
    told about, and the sheet stands."""
    from sun_study.archicad import layout as module

    monkeypatch.setattr(
        module,
        "_drawings_by_name",
        lambda _c, _d: {"A": {"elementId": {"guid": "G1"}}, "B": {"elementId": {"guid": "G2"}}},
    )
    ok = RedrawTransport()
    assert module.update_drawings(ArchicadConnection(ok), "LAYOUT") is None
    asked = [given for name, given in ok.sent if name == "UpdateDrawings"]
    assert asked == [{"elements": [{"elementId": {"guid": "G1"}}, {"elementId": {"guid": "G2"}}]}]

    note = module.update_drawings(ArchicadConnection(RedrawTransport(refuse=True)), "LAYOUT")
    assert note is not None and "redrawn" in note

    monkeypatch.setattr(module, "_drawings_by_name", lambda _c, _d: {})
    quiet = RedrawTransport()
    assert module.update_drawings(ArchicadConnection(quiet), "LAYOUT") is None
    assert not [name for name, _ in quiet.sent if name == "UpdateDrawings"]


class TitleTransport:
    """A sheet of drawings with titles; answers the reads and records the set."""

    def __init__(self, drawings: dict[str, dict[str, Any]], *, refuse: bool = False) -> None:
        self.drawings = drawings
        self.refuse = refuse
        self.set: list[dict[str, Any]] = []

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = payload["parameters"]["addOnCommandId"]["commandName"]
        given = payload["parameters"].get("addOnCommandParameters") or {}
        names = list(self.drawings)
        if name == "GetAddOnVersion":
            answer: dict[str, Any] = {"version": "1.5.8"}
        elif name == "GetElementsByType":
            answer = {"elements": [{"elementId": {"guid": f"G-{n}"}} for n in names]}
        elif name == "GetDetailsOfElements":
            answer = {
                "detailsOfElements": [
                    {"details": {"customName": n, **self.drawings[n]}} for n in names
                ]
            }
        elif name == "SetDetailsOfElements":
            self.set = given["elementsWithDetails"]
            answer = {"executionResults": [{"success": not self.refuse} for _ in self.set]}
        else:
            answer = {"success": True}
        return {"succeeded": True, "result": {"addOnCommandResponse": answer}}


def _titled(index: int, numbered: bool = True) -> dict[str, Any]:
    return {"titleLibraryPartIndex": index, "isInNumbering": numbered}


def test_only_the_top_drawing_of_a_cell_keeps_its_title() -> None:
    """D148: every drawing of a stacked cell sits on one frame, so their titles
    printed over each other. The ones under the top lose theirs and leave the
    numbering; a top drawing that lost its title on an earlier run, as the one
    under another, is given back the title the others wore."""
    from sun_study.archicad.layout import one_title_per_pile

    transport = TitleTransport(
        {
            "9AM TOD": _titled(32),
            "9AM": _titled(32),
            "12PM TOD": _titled(0, numbered=False),
            "12PM": _titled(0, numbered=False),
        }
    )
    piles = [[("V1", "9AM TOD"), ("V2", "9AM")], [("V3", "12PM TOD"), ("V4", "12PM")]]

    assert one_title_per_pile(ArchicadConnection(transport), "LAYOUT", piles) is None

    changed = {
        one["elementId"]["guid"]: one["details"]["typeSpecificDetails"] for one in transport.set
    }
    assert changed == {
        "G-9AM TOD": {"titleLibraryPartIndex": 0, "isInNumbering": False},
        "G-12PM": {"titleLibraryPartIndex": 32, "isInNumbering": True},
    }, "the drawings already right are left alone"


def test_a_sheet_whose_titles_are_right_is_not_touched_and_a_refusal_is_said() -> None:
    from sun_study.archicad.layout import one_title_per_pile

    right = TitleTransport({"9AM TOD": _titled(0, numbered=False), "9AM": _titled(32)})
    piles = [[("V1", "9AM TOD"), ("V2", "9AM")]]
    assert one_title_per_pile(ArchicadConnection(right), "LAYOUT", piles) is None
    assert right.set == []

    refused = TitleTransport({"9AM TOD": _titled(32), "9AM": _titled(32)}, refuse=True)
    note = one_title_per_pile(ArchicadConnection(refused), "LAYOUT", piles)
    assert note is not None and "title" in note


def test_a_cell_holds_the_live_rows_under_the_worksheet_and_the_linework_over_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D219: the rows kept live are their documents of the hour, stacked
    under the worksheet's drawing in the stack's order; every drawing above
    the lowest is clear, only the documents print in the stack's pen set,
    the base document's linework is on top, and the sheet is redrawn."""
    from sun_study.archicad import shadow_flat
    from sun_study.archicad.layout import LayoutReport
    from sun_study.archicad.plan_sheet import PlanWindow

    june = dt.date(2024, 6, 21)
    option = _made(june, [9, 12], "PROPOSED 2")
    proposed = _made(june, [9, 12], "PROPOSED")
    placed: list[list[tuple[str, str]]] = []
    arranged: list[dict[str, Any]] = []
    redrawn: list[str] = []

    def lay_out(_c: object, views: Any, **_k: Any) -> LayoutReport:
        placed.append(list(views))
        return LayoutReport(_k["layout_name"], len(views), (), 500.0, (), database_id="SHEET")

    monkeypatch.setattr(shadow_flat, "remove_stale_layouts", lambda *_a, **_k: [])
    monkeypatch.setattr(shadow_flat, "_worksheet_view", lambda _c, item, _n: f"VIEW-{item}")
    monkeypatch.setattr(shadow_flat, "layout_from_views", lay_out)
    monkeypatch.setattr(shadow_flat, "layout_sheet", lambda *_a: (None, None))
    monkeypatch.setattr(
        shadow_flat,
        "sheet_cells_for",
        lambda *_a, **_k: [(0.0, 0.0, 0.2, 0.2), (0.2, 0.0, 0.4, 0.2)],
    )
    monkeypatch.setattr(
        shadow_flat,
        "_drawings",
        lambda *_a: {name: {"guid": name} for pile in placed[-1:] for _, name in pile},
    )
    monkeypatch.setattr(
        shadow_flat, "_arrange", lambda _c, _l, drawings, **_k: arranged.extend(drawings)
    )
    monkeypatch.setattr(shadow_flat, "one_title_per_pile", lambda *_a: None)
    monkeypatch.setattr(shadow_flat, "update_drawings", lambda _c, sheet: redrawn.append(sheet))
    monkeypatch.setattr(shadow_flat, "ensure_model_database", lambda _c: None)

    class Answering:
        def run_tapir(self, *_a: Any) -> dict[str, Any]:
            return {}

    reports, _, _ = shadow_flat.make_flat_sheets(
        Answering(),  # type: ignore[arg-type]
        option,
        {"JUNE 21": [("WORKSHEET", "Shadow | Shadow Plans Flat - JUNE 21")]},
        StoreyView(0, "BASE", "BASE-VIEW"),
        sheets="one",
        scale=500.0,
        window=PlanWindow(-50.0, -50.0, 50.0, 50.0),
        live=[("PROPOSED 2", option), ("PROPOSED", proposed)],
        order=("PROPOSED 2", "PROPOSED", 0),
        pen_table_index=42,
    )

    assert len(reports) == 1
    nine = [one for one in arranged if one["guid"].startswith("JUNE 21 -9AM")]
    assert [one["guid"] for one in nine] == [
        "JUNE 21 -9AM PROPOSED 2",
        "JUNE 21 -9AM PROPOSED",
        "JUNE 21 -9AM SHADOWS",
        "JUNE 21 -9AM",
    ], "the live rows bottom to top, the worksheet over them, the linework on top"
    assert [one["transparentBackground"] for one in nine] == [False, True, True, True]
    assert [one.get("penTableIndex") for one in nine] == [42, 42, None, None]
    assert redrawn == ["SHEET"], "documents on the sheet are redrawn"
    assert placed[0][:4] == [
        (option[0].view.navigator_id, "JUNE 21 -9AM PROPOSED 2"),
        (proposed[0].view.navigator_id, "JUNE 21 -9AM PROPOSED"),
        ("VIEW-WORKSHEET", "JUNE 21 -9AM SHADOWS"),
        ("BASE-VIEW", "JUNE 21 -9AM"),
    ], "each row's own document of the hour is placed"


def test_a_live_design_lies_between_the_options_fills_and_the_contexts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D220: the options as fills, the design live over them and the
    context as fills over that -- two worksheets in the cell, the live
    design's documents between them, the linework on top. Asked on
    Darlinghurst, where D219 drew the live design as fills."""
    from sun_study.archicad import shadow_flat
    from sun_study.archicad.layout import LayoutReport
    from sun_study.archicad.plan_sheet import PlanWindow

    june = dt.date(2024, 6, 21)
    option = _made(june, [9, 12], "14 ST")
    proposed = _made(june, [9, 12], "CURRENT PROPOSED")
    placed: list[list[tuple[str, str]]] = []
    arranged: list[dict[str, Any]] = []
    scaled: list[str] = []

    def lay_out(_c: object, views: Any, **_k: Any) -> LayoutReport:
        placed.append(list(views))
        return LayoutReport(_k["layout_name"], len(views), (), 500.0, (), database_id="SHEET")

    monkeypatch.setattr(shadow_flat, "remove_stale_layouts", lambda *_a, **_k: [])
    monkeypatch.setattr(shadow_flat, "_worksheet_view", lambda _c, item, _n: f"VIEW-{item}")
    monkeypatch.setattr(shadow_flat, "layout_from_views", lay_out)
    monkeypatch.setattr(shadow_flat, "layout_sheet", lambda *_a: (None, None))
    monkeypatch.setattr(
        shadow_flat,
        "sheet_cells_for",
        lambda *_a, **_k: [(0.0, 0.0, 0.2, 0.2), (0.2, 0.0, 0.4, 0.2)],
    )
    monkeypatch.setattr(
        shadow_flat,
        "_drawings",
        lambda *_a: {name: {"guid": name} for pile in placed[-1:] for _, name in pile},
    )
    monkeypatch.setattr(
        shadow_flat, "_arrange", lambda _c, _l, drawings, **_k: arranged.extend(drawings)
    )
    monkeypatch.setattr(shadow_flat, "one_title_per_pile", lambda *_a: None)
    monkeypatch.setattr(shadow_flat, "update_drawings", lambda *_a: None)
    monkeypatch.setattr(shadow_flat, "ensure_model_database", lambda _c: None)

    class Answering:
        def run_tapir(self, _command: str, body: dict[str, Any]) -> dict[str, Any]:
            for one in body.get("navigatorItemIdsWithViewSettings", []):
                scaled.append(one["navigatorItemId"]["guid"])
            return {}

    levels, bands = shadow_flat.fill_bands(
        ["LEP + 30%", "12 ST", "14 ST", "CURRENT PROPOSED", "EXISTING"], ["CURRENT PROPOSED"]
    )
    assert bands == (("LEP + 30%", "12 ST", "14 ST"), ("EXISTING",))
    shadow_flat.make_flat_sheets(
        Answering(),  # type: ignore[arg-type]
        option,
        {
            "JUNE 21": [
                ("UNDER", "Shadow | Shadow Plans Flat - JUNE 21 UNDER CURRENT PROPOSED"),
                ("TOP", "Shadow | Shadow Plans Flat - JUNE 21"),
            ]
        },
        StoreyView(0, "BASE", "BASE-VIEW"),
        sheets="one",
        scale=500.0,
        window=PlanWindow(-50.0, -50.0, 50.0, 50.0),
        live=[("CURRENT PROPOSED", proposed)],
        order=levels,
        pen_table_index=42,
    )

    nine = [one for one in arranged if one["guid"].startswith("JUNE 21 -9AM")]
    assert [one["guid"] for one in nine] == [
        "JUNE 21 -9AM SHADOWS UNDER CURRENT PROPOSED",
        "JUNE 21 -9AM CURRENT PROPOSED",
        "JUNE 21 -9AM SHADOWS",
        "JUNE 21 -9AM",
    ], "the options' fills, the live design, the context's fills, the linework"
    assert [one["transparentBackground"] for one in nine] == [False, True, True, True]
    assert [one.get("penTableIndex") for one in nine] == [None, 42, None, None], (
        "only the live design's documents print in the stack's pen set"
    )
    # Both worksheets are put by the hour's place in them, the document by
    # the project's origin.
    assert nine[0]["x"] == nine[2]["x"] and nine[0]["y"] == nine[2]["y"]
    assert placed[0][:4] == [
        ("VIEW-UNDER", "JUNE 21 -9AM SHADOWS UNDER CURRENT PROPOSED"),
        (proposed[0].view.navigator_id, "JUNE 21 -9AM CURRENT PROPOSED"),
        ("VIEW-TOP", "JUNE 21 -9AM SHADOWS"),
        ("BASE-VIEW", "JUNE 21 -9AM"),
    ]
    assert sorted(scaled) == ["VIEW-TOP", "VIEW-UNDER"], "both worksheets' views get the scale"


def test_archicad_26_reads_the_documents_and_keeps_the_rows_live_if_none_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D240 kept every row live before Archicad 27: a document's drawing is
    drawn only when its layout is opened, and the promo sample's EXISTING row
    read 0 pieces every hour. D246: Darlinghurst, on the same Archicad 26,
    read thousands of pieces an hour, so the version alone does not say. The
    run reads; only when every document reads as empty are the rows kept
    live, stacked, and the run says why."""
    from shapely.geometry import Polygon

    from sun_study.archicad import shadow_flat
    from sun_study.archicad.connection import ArchicadConnection

    cli = cli_module()
    monkeypatch.setattr(ArchicadConnection, "archicad_version", property(lambda _self: 26))
    asked: list[dict[str, Any]] = []

    def reads(*_a: Any, **kwargs: Any) -> None:
        asked.append(kwargs)

    monkeypatch.setattr(cli, "_flat_shadow_plans", reads)
    legend = (
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-scenario",
        "PROPOSED=20 | Massing.Envelope",
        "--flat",
        "--live",
        "PROPOSED",
        "--under-design",
    )
    result, _transport, _combinations, sheets = _stacked_command(monkeypatch, *legend)
    assert result.exit_code == 0, result.output
    ((kwargs,),) = [asked]
    assert kwargs["stack_if_unread"] is True, "read, and told to fall back if nothing reads"
    assert not sheets, "drawn flat: no stacked sheets"

    monkeypatch.undo()
    monkeypatch.setattr(ArchicadConnection, "archicad_version", property(lambda _self: 26))

    def nothing(_c: Any, rows: Any, **_k: Any) -> tuple[dict[Any, Any], dict[Any, Any]]:
        return {(row.label, one.plan.when): Polygon() for row in rows for one in row.documents}, {}

    monkeypatch.setattr(shadow_flat, "read_shadows", nothing)
    monkeypatch.setattr(shadow_flat, "make_base_document", lambda *_a, **_k: None)
    result, _transport, _combinations, sheets = _stacked_command(monkeypatch, *legend)
    assert result.exit_code == 0, result.output
    assert "every document read as empty" in result.output
    assert "Every row is kept live" in " ".join(result.output.split())
    assert sheets, "the documents are stacked on the sheets"


def test_archicad_26_stops_an_every_hour_only_run_before_it_makes_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D244: the every-hour drawing is read out of the documents, which
    Archicad 26 does not draw until their layout is opened. On the promo
    sample the run found that out after asking about the earlier output and
    making its ground's layer combination, and left the combination behind.
    It stops now as soon as it knows the version: nothing asked, nothing
    made."""
    from typer.testing import CliRunner

    from sun_study import cli
    from sun_study.archicad.connection import ArchicadConnection

    made: list[str] = []
    # The command names its prefix before it connects; put it back after.
    monkeypatch.setattr(naming, "_prefix", naming.prefix())
    monkeypatch.setattr(ArchicadConnection, "archicad_version", property(lambda _self: 26))
    monkeypatch.setattr(
        cli, "_open_connection", lambda *a, **k: ArchicadConnection(PlanTransport())
    )
    monkeypatch.setattr(cli, "_settle_existing", lambda _c: made.append("asked"))

    def ground(*_a: object, **_k: object) -> str:
        made.append("ground")
        return "G"

    def combination(*_a: object, **_k: object) -> str:
        made.append("combination")
        return "C"

    monkeypatch.setattr(cli, "ground_combination", ground)
    monkeypatch.setattr(cli, "ensure_layer_combination", combination)

    result = CliRunner().invoke(
        cli.app,
        [
            "shadow-plans",
            "--shadow-date",
            "06-21",
            "--shadow-hour",
            "9,12",
            "--terrain",
            "03 | Site Context.Terrain",
            "--shadow-scenario",
            "PROPOSED=20 | Massing.Envelope",
            "--every-hour-only",
        ],
    )

    assert result.exit_code == 2, result.output
    assert "needs Archicad 27 or later" in " ".join(result.output.split())
    assert made == [], "nothing asked about the earlier output, and nothing made"


def test_what_stands_is_cast_onto_the_live_designs_roofs_not_the_ground_under_it() -> None:
    """D246. Asked on Darlinghurst, 17 Dec 2026: "existing neighbour shadow
    should not look like its cast on all of our proposed design". The
    neighbours' documents have no design in them, so their shadow across the
    site lay on the ground under it, and the dark grey fill covered its roofs.
    Every row drawn as fills comes off the design's footprint, and what
    stands gets back only what falls on the roofs: the design's own
    documents there, less the design's shadow on its own lower roofs."""

    from shapely.geometry import box

    from sun_study.archicad import shadow_flat

    nine = dt.datetime(2024, 6, 21, 9, tzinfo=ZoneInfo("Australia/Sydney"))
    footprint = box(0, 0, 20, 20)
    whole = {
        # The neighbour's shadow covers the whole site and runs on past it.
        ("EXISTING", nine): box(-10, -10, 30, 10),
        ("LEP", nine): box(-10, -10, 30, 12),
        ("LEP + 30%", nine): box(0, -30, 20, 5),
        # With the design built: the neighbour's shadow reaches its roofs
        # only along the near edge (y 0..3), and the design's own shadow on
        # a lower roof is y 15..20, x 0..5.
        ("PROPOSED", nine): box(0, 0, 20, 3).union(box(0, 15, 5, 20)).union(box(0, -25, 20, 0)),
    }
    alone = {("PROPOSED", nine): box(0, 15, 5, 20).union(box(0, -25, 20, 0))}
    out, on_roofs = shadow_flat.onto_design(
        whole,
        alone,
        design="PROPOSED",
        footprint=footprint,
        receives="EXISTING",
        cut=["EXISTING", "LEP", "LEP + 30%"],
        hours=[nine],
    )
    existing = out[("EXISTING", nine)]
    assert existing.intersection(footprint).area == pytest.approx(60.0), (
        "on the footprint only the strip the neighbour shades on the roofs, 20 x 3"
    )
    assert existing.difference(footprint).area == pytest.approx(
        whole[("EXISTING", nine)].difference(footprint).area
    )
    assert out[("LEP", nine)].intersection(footprint).area == pytest.approx(0.0)
    assert out[("LEP + 30%", nine)].intersection(footprint).area == pytest.approx(0.0)
    assert on_roofs == {nine: pytest.approx(60.0)}
    assert out[("PROPOSED", nine)] is whole[("PROPOSED", nine)], "the live design is left alone"

    unchanged, said = shadow_flat.onto_design(
        whole,
        alone,
        design="PROPOSED",
        footprint=box(0, 0, 0, 0),
        receives="EXISTING",
        cut=["EXISTING"],
        hours=[nine],
    )
    assert unchanged == whole and said == {}, "no footprint read: drawn as the documents saw it"


def test_a_live_design_gets_its_footprint_read_and_the_fills_taken_off_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D246, the run: with the design live and what stands drawn as fills,
    the design's documents are read as well, and a document of it with no
    ground, under its own filter, gives its footprint."""
    from types import SimpleNamespace

    from shapely.geometry import box

    from sun_study.archicad import shadow_flat

    footprints: list[dict[str, Any]] = []
    read: list[list[str]] = []
    drawn: list[dict[Any, Any]] = []

    def footprint_document(_c: Any, _plan: Any, **kwargs: Any) -> Any:
        footprints.append(kwargs)
        return SimpleNamespace(view=SimpleNamespace(navigator_id="FOOT"))

    def reads(_c: Any, rows: Any, **_k: Any) -> tuple[dict[Any, Any], dict[Any, Any]]:
        read.append([row.label for row in rows if row.documents])
        whole = {
            (row.label, one.plan.when): box(-10, -10, 30, 10)
            for row in rows
            for one in row.documents
        }
        own = {(row.label, one.plan.when): box(0, -20, 20, 0) for row in rows for one in row.alone}
        return whole, own

    def worksheet(_c: Any, _rows: Any, _hours: Any, whole: Any, _own: Any, **_k: Any) -> Any:
        drawn.append(dict(whole))
        return "WS", 1, 0, 0.0

    monkeypatch.setattr(shadow_flat, "make_roofs_document", footprint_document)
    monkeypatch.setattr(shadow_flat, "read_shadows", reads)
    monkeypatch.setattr(shadow_flat, "read_roofs", lambda *_a, **_k: box(0, 0, 20, 20))
    monkeypatch.setattr(shadow_flat, "make_base_document", lambda *_a, **_k: None)
    monkeypatch.setattr(shadow_flat, "draw_flat_worksheet", worksheet)
    monkeypatch.setattr(shadow_flat, "make_flat_sheets", lambda *_a, **_k: ([], [], []))
    result, _transport, _combinations, _sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-scenario",
        "PROPOSED=20 | Massing.Envelope",
        "--flat",
        "--live",
        "PROPOSED",
    )

    assert result.exit_code == 0, result.output
    ((kwargs,),) = [footprints]
    assert kwargs["standing"] == ("20 | Massing.Envelope",) or list(kwargs["standing"]) == [
        "20 | Massing.Envelope"
    ]
    assert kwargs["label"] == "PROPOSED ROOFS"
    assert read == [["EXISTING", "PROPOSED"]], "the live design's documents are read too"
    assert "PROPOSED stands on 400 m2" in result.output
    assert drawn, result.output
    for (label, _when), shape in drawn[0].items():
        if label == "EXISTING":
            assert shape.intersection(box(0, 0, 20, 20)).area == pytest.approx(200.0), (
                "on the footprint only what falls on the roofs, less the design's own"
            )


def test_a_design_drawn_as_fills_gets_what_stands_cast_onto_its_roofs_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D251: with every row drawn as fills -- the design too, hatched -- the
    neighbours' shadow covered the design's whole footprint, as on the ground
    the design's documents do not show (Darlinghurst, 21 Dec 2026: "the
    shadow is casted on proposed"). The footprint is read as for a live
    design, what stands is kept to what falls on the roofs, and the design's
    own fill is left as its documents saw it."""
    from types import SimpleNamespace

    from shapely.geometry import box

    from sun_study.archicad import shadow_flat

    footprints: list[dict[str, Any]] = []
    drawn: list[dict[Any, Any]] = []

    def footprint_document(_c: Any, _plan: Any, **kwargs: Any) -> Any:
        footprints.append(kwargs)
        return SimpleNamespace(view=SimpleNamespace(navigator_id="FOOT"))

    # Without the design the neighbour's shadow lies across the site, y 0..10;
    # with it built, it reaches the roofs along the near edge only, y 0..3.
    seen = {"EXISTING": box(-10, -10, 30, 10), "DPHI": box(-10, -10, 30, 0).union(box(0, 0, 20, 3))}

    def reads(_c: Any, rows: Any, **_k: Any) -> tuple[dict[Any, Any], dict[Any, Any]]:
        whole = {
            (row.label, one.plan.when): seen[row.label] for row in rows for one in row.documents
        }
        own = {(row.label, one.plan.when): box(0, -20, 20, 0) for row in rows for one in row.alone}
        return whole, own

    def worksheet(_c: Any, _rows: Any, _hours: Any, whole: Any, _own: Any, **_k: Any) -> Any:
        drawn.append(dict(whole))
        return "WS", 1, 0, 0.0

    monkeypatch.setattr(shadow_flat, "make_roofs_document", footprint_document)
    monkeypatch.setattr(shadow_flat, "read_shadows", reads)
    monkeypatch.setattr(shadow_flat, "read_roofs", lambda *_a, **_k: box(0, 0, 20, 20))
    monkeypatch.setattr(shadow_flat, "make_base_document", lambda *_a, **_k: None)
    monkeypatch.setattr(shadow_flat, "draw_flat_worksheet", worksheet)
    monkeypatch.setattr(shadow_flat, "make_flat_sheets", lambda *_a, **_k: ([], [], []))
    result, _transport, _combinations, _sheets = _stacked_command(
        monkeypatch,
        "--shadow-source",
        "EXISTING=03 | Site Context.Buildings",
        "--shadow-scenario",
        "DPHI=20 | Massing.Envelope",
        "--flat",
    )

    assert result.exit_code == 0, result.output
    assert [kwargs["label"] for kwargs in footprints] == ["DPHI ROOFS"]
    assert "DPHI stands on 400 m2" in result.output
    assert drawn, result.output
    site = box(0, 0, 20, 20)
    for (label, _when), shape in drawn[0].items():
        if label == "EXISTING":
            assert shape.intersection(site).area == pytest.approx(60.0), (
                "on the footprint only what falls on the roofs, 20 x 3, not the 20 x 10 "
                "it threw across the bare site"
            )
            assert shape.difference(site).area == pytest.approx(600.0)
        if label == "DPHI":
            assert shape.equals(seen["DPHI"]), "the design's own fill is not cut"


def test_the_grounds_combination_is_not_written_again_for_the_layer_nothing_hides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D246. The ground's combination hides every layer but the terrain,
    and the ARCHICAD layer, asked hidden, stays shown: the combination never
    matched what was asked and was written over on every run. In Teamwork
    that is refused once the layer settings are not reserved ("Failed to
    modify", Darlinghurst, 17 Dec 2026), though nothing in it was to change."""
    from sun_study.archicad import views

    def layer(guid: str, name: str, index: int, hidden: bool) -> dict[str, Any]:
        return {
            "attributeId": {"guid": guid},
            "name": name,
            "isHidden": hidden,
            "isLocked": False,
            "isWireframe": False,
            "intersectionGroupNr": 1,
            "index": index,
        }

    project = [
        layer("A", "\x14", 1, False),
        layer("G", "03 | Site.Mesh", 5, True),
        layer("W", "01 | Wall.External", 6, False),
    ]
    monkeypatch.setattr(views, "_all_layers", lambda _c: [dict(one) for one in project])
    monkeypatch.setattr(
        views, "combination_states", lambda _c, _n: {"A": False, "G": False, "W": True}
    )

    class Refusing:
        def run_tapir(self, command: str, _body: dict[str, Any]) -> dict[str, Any]:
            raise AssertionError(f"{command} was asked of a combination that was already right")

    name = views.ensure_layer_combination(
        Refusing(),  # type: ignore[arg-type]
        "Shadow | Shadow Plans Terrain",
        show=["03 | Site.Mesh"],
        hide=["\x14", "01 | Wall.External"],
    )
    assert name == "Shadow | Shadow Plans Terrain"


def test_a_document_made_whole_by_the_add_on_is_said_once() -> None:
    """D248: Archicad makes a document from the 3D window as it stands, and
    on Darlinghurst a marquee round the building cut every one of a run to a
    54 x 39 m box. The add-on now sets each to show the whole model, made or
    re-aimed, and the run says it did, once."""
    plans = _plans([9, 12, 15])
    transport = PlanTransport(existing=(plans[0].name(),))
    transport.made_whole = True

    _made, said = make_shadow_plans(
        ArchicadConnection(transport), plans, settings=ShadowPlanSettings("04 | Shadow Diagrams")
    )

    assert said.count(MADE_WHOLE) == 1
    assert len(said) == 1
