"""Command line interface. No GUI, per brief section 3.

Every run prints the disclaimer, the resolved site and the ruleset before any
number, so the human can catch a wrong location, a wrong north or a wrong
threshold before reading a result rather than after quoting one.
"""

from __future__ import annotations

import _thread
import collections
import contextlib
import dataclasses
import datetime as dt
import json
import math
import os
import re
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any, NoReturn

import numpy as np
import numpy.typing as npt
import typer
from typer._click.core import ParameterSource
from typer._click.globals import get_current_context

from sun_study import (
    AUTHOR,
    PRODUCT,
    STOP_FILE_VAR,
    __version__,
    asking,
    licence,
    utf8_for_the_window,
)
from sun_study.archicad import (
    context_model,
    existing,
    future_context,
    naming,
    plan_sheet,
    shadow_flat,
    teamwork,
)
from sun_study.archicad import layout as sheet_layout
from sun_study.archicad import site_analysis as site_drawing
from sun_study.archicad.area_sheet import draw_area_sheet
from sun_study.archicad.clock import describe_clock, read_archicad_clock
from sun_study.archicad.connection import (
    DEFAULT_PORT,
    DEFAULT_TIMEOUT_SECONDS,
    PORT_RANGE,
    ArchicadConnection,
    ArchicadError,
    ArchicadNotRunningError,
    HttpTransport,
    activate,
    find_instances,
    is_project,
    project_identity,
    where_archicad_actually_is,
)
from sun_study.archicad.cos_schedule import (
    KEEP_CLEAR_MM,
    HourFills,
    ScheduleView,
    clock_words,
    find_schedule,
    place_schedule,
    tag_hours,
)
from sun_study.archicad.design_options import (
    combination_guids,
    combination_named,
    combinations,
    left_out_by,
    renovation_filter_guid,
    renovation_filters,
    require_design_options,
    show_renovation_filter,
)
from sun_study.archicad.draw import (
    DEFAULT_BANDS,
    SUN_RGB,
    BandStyle,
    Pen,
    _active_pen_table,
    band_for,
    closest_pen,
    default_layer_name,
    draw_assessment,
    hidden_layers,
    indistinguishable_bands,
    match_pens,
    pen_table,
)
from sun_study.archicad.layers import combination_states, export_state, read_layers
from sun_study.archicad.layout import (
    AT_END,
    DEFAULT_LAYOUT_SCALE,
    DEFAULT_SHEET,
    TITLE_DROP_MM,
    NavigatorItem,
    _create_layout,
    _layout_named,
    choose_master,
    file_under_subset,
    ink_titles,
    layout_from_views,
    layout_results,
    layout_sheet,
    master_layouts,
    project_map,
    tile_positions,
)
from sun_study.archicad.model_bands import draw_model_bands, fit_to_project
from sun_study.archicad.paper import PaperSink
from sun_study.archicad.penetration import (
    MAX_FIT_RESIDUAL_M,
    PATCH_STYLE,
    CellGroup,
    PenetrationReport,
    PlanInstant,
    draw_cell_groups,
    draw_penetration,
)
from sun_study.archicad.plan_sheet import (
    BOUNDARY_RGB,
    PlanWindow,
    boundary_rings,
    cell_size_mm,
    fitted_scale,
    legend_pen_set,
    middle_of_the_building,
    nearest_pen,
    overlap,
    pen_table_index,
    plan_window,
    reach_window,
    ring_window,
)
from sun_study.archicad.read import (
    ArchicadZone,
    GeoLocation,
    classification_item_names,
    classification_items_of,
    clear_selection,
    cross_check_georeferencing,
    describe_connection,
    elements_by_ifc_ids,
    export_ifc,
    export_model,
    gdl_parameters,
    layer_names,
    library_objects,
    oversized_export_note,
    read_geo_location,
    storey_level,
)
from sun_study.archicad.read import zones as read_zones
from sun_study.archicad.rooms import (
    DEFAULT_TOLERANCE_M,
    LIVING_ROOM_CODES,
    RoomMatch,
    is_living_room,
    match_rooms,
    room_labels,
    unknown_codes,
)
from sun_study.archicad.saving import save_project
from sun_study.archicad.series import (
    FLOOR_STYLE,
    SUNLIT_STYLE,
    PatchRow,
    database_of,
    draw_patch_series,
    ensure_model_database,
    find_worksheet,
    restore_after,
)
from sun_study.archicad.shadow_plans import (
    COMBINED_LABEL,
    EXISTING_LABEL,
    LEFT_OUT,
    PLAN_SCALE,
    SET_WORD,
    STACK_SHADOW_FILLS,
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
    make_shadow_plan_sheets,
    make_shadow_plan_stack,
    make_shadow_plans,
    make_stack_sheets,
    shadow_plans,
    site_context_layers,
    stack_labels,
    stack_order,
)
from sun_study.archicad.shadow_plans import (
    SET_WORD as PLANS_WORD,
)
from sun_study.archicad.shadows import (
    BASELINE_RAMP,
    FIRST_SHADOW_PEN,
    build_shadow_sheets,
    designed_source,
    draw_shadow_series,
    legend_colour,
    project_frame,
    scenario_colour,
)
from sun_study.archicad.shadows import (
    DEFAULT_SHEETS as SHADOW_SHEETS,
)
from sun_study.archicad.shadows import (
    LEGEND as SHADOW_LEGEND,
)
from sun_study.archicad.shadows import (
    OLDER_LEGEND as OLDER_SHADOW_LEGEND,
)
from sun_study.archicad.sheeting import (
    SHEETS_HELP,
    cells_for,
    parse_sheet_mode,
    sheet_chunks,
    sheet_title,
)
from sun_study.archicad.sheets import (
    LEGEND_COLUMN_MM,
    TableRow,
    draw_statistics,
    draw_table,
    lay_study_on_sheet,
    legend_beside,
    legend_place,
    measure_drawings,
    straighten_and_tile,
)
from sun_study.archicad.site_analysis import attribute_index
from sun_study.archicad.slabs import SlabReading, floors_from, read_slabs
from sun_study.archicad.sun_eyes import (
    DEFAULT_SHEETS as SUN_VIEW_SHEETS,
)
from sun_study.archicad.sun_eyes import (
    DOCUMENT_SCALE,
    TITLE_BLOCK_MM,
    SunEyeSettings,
    make_sun_eye_documents,
    make_sun_eye_sheets,
    make_sun_eye_views,
    mend_document_filters,
    planned_renovation_filter,
    show_every_storey,
    sun_eye_layer_combination,
    sun_eyes,
)
from sun_study.archicad.views import (
    ModelSource,
    StoreyView,
    ensure_layer_combination,
    ensure_view_folder,
    next_view_folder,
    remove_previous,
    three_d_sources,
    tool_layers,
    views_for_sources,
    views_for_storeys,
)
from sun_study.archicad.write import (
    APARTMENT_PROPERTIES,
    NOT_ASSESSED_HOURS,
    ApartmentMatch,
    WriteReport,
    all_properties,
    default_property_value,
    delete_properties,
    diagnose_write_access,
    ensure_property_group,
    enum_values,
    init_properties,
    match_apartments,
    property_group_name,
    store_assessment,
    write_assessment,
)
from sun_study.core.analysis import (
    ZERO_TOLERANCE_MINUTES,
    BandedResult,
    band_by_area,
    candidate_rays,
    cumulative_minutes,
    instant_weights,
    sunlit_matrix,
)
from sun_study.core.facade import face_panels
from sun_study.core.geometry import TriangleMesh
from sun_study.core.occlusion import Occluder
from sun_study.core.orientation import sun_vectors_in_model_frame
from sun_study.core.resources import (
    Stopwatch,
    duration_text,
    peak_memory_bytes,
    physical_memory_bytes,
    size_text,
)
from sun_study.core.sampling import SamplePoints
from sun_study.core.shadow import (
    BASELINE,
    SCENARIO,
    cast_shadows,
    drape_onto_terrain,
    ground_plane_grid,
    receiving_samples,
)
from sun_study.core.shadow import (
    DEFAULT_MARGIN_M as SHADOW_MARGIN_M,
)
from sun_study.core.solar import assessment_times, resolve_timezone, solar_position
from sun_study.disclaimer import DISCLAIMER, STATUS
from sun_study.ingest.ifc import GeoreferencingError, read_model
from sun_study.ingest.scene import (
    DEFAULT_MASSING_SPACING_M,
    MINIMUM_GROUND_CLEARANCE_M,
    MassingConfig,
    SceneConfig,
    SceneConfigError,
    ShadowSourceRule,
    build_shadow_scene,
    build_shadow_scene_from_files,
    massing_subject,
    open_ground_grid,
)
from sun_study.licence import LicenceExpiredError, LicenceKeyError
from sun_study.licence_key import KeyRefusedError
from sun_study.pipeline import (
    WEIGHTING_BY_RULESET,
    InstantSeries,
    MassingResult,
    PipelineResult,
    run_assessment,
    run_massing,
)
from sun_study.report.area_table import notes as area_notes
from sun_study.report.area_table import text_lines as area_text_lines
from sun_study.report.area_table import write_workbook as write_area_workbook
from sun_study.report.bands_out import (
    build_massing_header,
    write_bands_csv,
    write_bands_json,
)
from sun_study.report.cos_table import write_workbook, zone_tables
from sun_study.report.csv_out import write_csv
from sun_study.report.header import build_header
from sun_study.report.json_out import write_json
from sun_study.rules.area_yield import (
    AFFORDABLE_MIX,
    DEFAULT_MIX,
    Efficiencies,
    Feasibility,
    Mix,
    ParkingRates,
    Permissible,
    checked_mix,
    feasibility,
    parse_level,
    parse_rates,
    parse_unit,
)
from sun_study.rules.assessment import BuildingAssessment
from sun_study.rules.days import DAY_HELP, day_tag, day_title, parse_day, with_day
from sun_study.rules.ruleset import BUILTIN_RULESETS, Ruleset, RulesetError, load_ruleset
from sun_study.site import pipeline as site_pipeline
from sun_study.site import theme as site_theme
from sun_study.site.arcgis import rings_of
from sun_study.site.geocode import geocode
from sun_study.site.http import FetchError
from sun_study.site.nsw import lot_id

#: --min-sun-angle's help, shared by the commands that assess (D199).
MIN_SUN_ANGLE_HELP = (
    "Degrees the sun must stand off a wall, in plan, for the wall to count as in "
    "sun: the ruleset's own unless given (5 for nsw_adg). 0 counts the sun until "
    "it is parallel to the wall. The ADG names no angle; 5 is the convention."
)

#: Where in its subset a command's sheets go, the same on every command that
#: files them (D202).
LAYOUT_AFTER_HELP = (
    "Where in the Layout Book subset the sheets go: 'end', the default, after "
    "every sheet the subset holds; 'start'; or after one of its sheets, by its "
    "ID (SSDA 402) or its name. A sheet's number is its place in a numbered "
    "subset, so the end renumbers nothing already issued. A run's sheets go in "
    "together and in order, and the run says the numbers they took."
)

#: ``--layout-after``, typed once for every command that takes it.
LayoutAfter = Annotated[str, typer.Option("--layout-after", help=LAYOUT_AFTER_HELP)]

#: How long a command that needs a floor plan in front waits for one (D222).
WaitForPlan = Annotated[
    float,
    typer.Option(
        "--wait-for-plan",
        help=(
            "Seconds to wait for a floor plan tab in front, when Archicad has a layout, "
            "the 3D window or a dialog in front as the run starts: it starts as soon as "
            "one is clicked. 0, the default, stops at once and says so. The window "
            "waits five minutes."
        ),
    ),
]

#: How often the wait asks Archicad what is in front.
PLAN_POLL_S = 2.0


def _await_floor_plan(connection: ArchicadConnection, wait_s: float, why: str) -> None:
    """Go on once a floor plan is in front; stop the run if none comes.

    The commands that make 3D Documents or aim the 3D window need a floor
    plan tab in front and must not move the window themselves: Tapir's
    ``ChangeWindow`` leaves the plan deaf to the mouse until another tab is
    clicked, and moving the database alone breaks the projection reads
    (``ensure_model_database``). So they asked, and stopped -- and on 4
    November 2026 a person pressed Run four times in twenty seconds with a
    layout in front, and on 9 December a run was refused the same way. Given
    ``wait_s`` (D222), the run says what to click and waits for it, asking
    every ``PLAN_POLL_S``; a dialog open in the meantime, which Archicad
    answers by refusing the question, is waited out the same way.
    """
    deadline = time.monotonic() + max(0.0, wait_s)
    said = ""
    shown: str | None = None
    try:
        while True:
            try:
                front = connection.run_tapir("GetCurrentWindowType", {})
                where = front.get("currentWindowType") if isinstance(front, dict) else None
            except ArchicadError as error:
                if time.monotonic() >= deadline:
                    raise
                where = None
                if not said:
                    said = f"  Archicad is not answering yet ({error}); waiting for it."
                    typer.echo(said)
            if where == "FloorPlan":
                if said:
                    typer.echo("  a floor plan is in front; going on")
                return
            if time.monotonic() >= deadline:
                typer.secho(
                    f"  Archicad has a {where or 'non-plan window'} in front. Click a "
                    f"floor plan tab first: {why}",
                    fg=typer.colors.RED,
                    err=True,
                )
                raise typer.Exit(code=2)
            if where is not None and not said.startswith("  Archicad has"):
                minutes = max(1, round(wait_s / 60.0))
                said = (
                    f"  Archicad has a {where} in front. Click a floor plan tab: the run "
                    f"starts as soon as one is in front (waiting up to {minutes} min)."
                )
                typer.secho(said, fg=typer.colors.YELLOW)
                # And in the window, where it is seen (D223): the note at the
                # foot is where a run reports, not where a person looks.
                shown = shown or asking.notice(
                    "Click a floor plan tab in Archicad",
                    f"Archicad has a {where} in front, and this study needs a floor plan. "
                    "Click any floor plan tab in Archicad: the study starts by itself as "
                    f"soon as one is in front. It waits up to {minutes} min.",
                )
            time.sleep(PLAN_POLL_S)
    finally:
        asking.settled(shown)


#: Every subset option says the same about how a subset is named.
SUBSET_PATH_HELP = (
    " Written out in full -- 'STATE SIGNIFICANT DEVELOPMENT APPLICATION > SHADOW "
    "DIAGRAMS' -- or by its own name when no other subset has it."
)

#: A sheet label that is a time of day. Those are shadow diagrams; the
#: banded and two-hour plans are not, and the two go to different subsets.
_CLOCK = re.compile(r"\d{1,2}:\d{2}")

#: What a run leaves behind, named so it files itself inside the office's
#: own numbering. One prefix, chosen per run with --layer-prefix and held in
#: sun_study.archicad.naming.
#:
#: Read through a call at the moment of use, never as a module constant: a
#: name built at import is the *default* prefix, fixed before any command line
#: has been read, and a run told to use another would then draw on one layer
#: and clean up another.

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Direct sunlight hours from an Archicad IFC export. " + STATUS,
)


def banner() -> None:
    typer.secho(f"sun-study {__version__}  --  {STATUS}", fg=typer.colors.YELLOW, bold=True)
    typer.secho(DISCLAIMER, fg=typer.colors.YELLOW)
    typer.echo("")


@app.command()
def info(
    ifc: Annotated[Path, typer.Argument(help="IFC file exported from Archicad.")],
    timezone: Annotated[
        str | None,
        typer.Option("--timezone", "-z", help="IANA timezone, e.g. Australia/Sydney."),
    ] = None,
) -> None:
    """Echo what the tool reads out of a model, without assessing anything.

    The fastest way to find out that a project has no north direction set.
    """
    banner()
    try:
        model = read_model(ifc)
    except GeoreferencingError as error:
        typer.secho(f"Georeferencing error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    typer.echo(model.describe(timezone))


@app.command("rulesets")
def list_rulesets() -> None:
    """List the built-in rulesets and the thresholds they carry."""
    banner()
    for name in BUILTIN_RULESETS:
        rules = load_ruleset(name)
        typer.secho(f"{rules.identifier}  {rules.title}", bold=True)
        typer.echo(f"  source: {rules.source.document} ({rules.source.publisher})")
        if rules.source.url:
            typer.echo(f"  url:    {rules.source.url}")
        for key, area in rules.areas.items():
            typer.echo(f"  area {key}: {area.minimum_sunlight_minutes:g} min -- {area.label}")
        typer.echo("")


@app.command("self-check", hidden=True)
def self_check() -> None:
    """Do, offline, what the packaged program can only fail at when it is done.

    PyInstaller's scan sees what the code imports by name, not what a library
    imports for itself when it is asked something: ifcopenshell looks up a
    derived attribute in `ifcopenshell.express.rules.IFC4` only once an
    entity is asked for one it does not have, and the build trimmed that
    corner out, so Loriini's own IFC died on the sample's first space (D244)
    while every test passed against the whole package. This writes and opens
    a one-space IFC the way the IFC export does, and the build's check runs
    it on the folder it is about to hand over (archicad-addon.yml).
    """
    from sun_study.archicad.qa_export import QaZone, Storeys
    from sun_study.archicad.qa_ifc import check_ifc, write_qa_ifc

    zone = QaZone(
        guid="self-check",
        name="Self check",
        number="01",
        storey_index=0,
        storey="Ground",
        layer="Zones",
        area_m2=16.0,
        outline=((0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)),
    )
    with tempfile.TemporaryDirectory(prefix="loriini-self-check-") as folder:
        path = write_qa_ifc(
            Path(folder) / "self-check.ifc",
            project="self-check",
            storeys=Storeys(names={0: "Ground"}, levels={0: 0.0}),
            spaces=[(zone, "QA_UNIT", {"Unit No": "01"})],
        )
        report = check_ifc(path, ["QA_UNIT"], "QA_UNIT", ["Unit No"])
    if report.spaces != 1 or report.with_groups.get("QA_UNIT") != 1:
        typer.secho(f"IFC: wrote one space, read back {report.lines()}", fg=typer.colors.RED)
        raise typer.Exit(code=1)
    typer.echo("IFC: wrote and read back a space in its storey, with its group")


@app.command()
def run(
    ifc: Annotated[Path, typer.Argument(help="IFC file exported from Archicad.")],
    timezone: Annotated[
        str, typer.Option("--timezone", "-z", help="IANA timezone, e.g. Australia/Sydney.")
    ],
    area: Annotated[
        str,
        typer.Option(
            "--area",
            help=(
                "Which geographic criterion applies. 'sydney_metro' is 2 hours; 'other' is 3 hours."
            ),
        ),
    ] = "sydney_metro",
    ruleset: Annotated[
        str, typer.Option("--ruleset", help="Built-in ruleset name, or a path to a YAML file.")
    ] = "nsw_adg",
    year: Annotated[
        int,
        typer.Option("--year", help="Which year's assessment day to use. Fixed for repeatability."),
    ] = 2024,
    date: Annotated[
        str | None,
        typer.Option("--date", "--day", help=DAY_HELP),
    ] = None,
    min_sun_angle: Annotated[
        float | None,
        typer.Option("--min-sun-angle", help=MIN_SUN_ANGLE_HELP),
    ] = None,
    living_room: Annotated[
        list[str] | None,
        typer.Option(
            "--living-room",
            help=(
                "Zone name or category identifying a living room. Repeatable. "
                "Wrong values change the headline percentage, so this is always "
                "echoed in the output. Default: 'Living Room'."
            ),
        ),
    ] = None,
    livable_suffix: Annotated[
        str | None,
        typer.Option(
            "--livable-suffix",
            help=(
                "Openings whose ID ends with this are the living-room glazing, "
                "e.g. '_L'. Matches windows and doors. Use instead of "
                "--living-room where zones are placed per unit, not per room."
            ),
        ),
    ] = None,
    balcony: Annotated[
        list[str] | None,
        typer.Option("--balcony", help="Name prefix identifying private open space. Repeatable."),
    ] = None,
    apartment_zone_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--apartment-zone-layer",
            help="Archicad layer whose zones are the apartments. Repeatable.",
        ),
    ] = None,
    apartment_zone_name: Annotated[
        list[str] | None,
        typer.Option(
            "--apartment-zone-name",
            help=(
                "Only zones with this name are apartments. Repeatable. Needed "
                "where a layer mixes dwellings and balconies -- one project has "
                "15 units named G08 and 20 balconies named BY together on "
                "'06 | Zone.Units', and a balcony counted as an apartment just "
                "looks like a flat with no living room."
            ),
        ),
    ] = None,
    open_space_zone_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--open-space-zone-layer",
            help=(
                "Archicad layer whose zones are private open space. Repeatable. "
                "Takes precedence over --balcony."
            ),
        ),
    ] = None,
    open_space_zone_name: Annotated[
        list[str] | None,
        typer.Option(
            "--open-space-zone-name",
            help=(
                "Only zones with this name are private open space. Repeatable. "
                "Needed where one layer carries both, as '06 | Zone.Units' does "
                "with 15 units named G08 and 20 balconies named BY."
            ),
        ),
    ] = None,
    grid: Annotated[float, typer.Option("--grid", help="Sample grid spacing in metres.")] = 0.2,
    offset: Annotated[
        float,
        typer.Option("--offset", help="Outward sample offset from glazing, in metres."),
    ] = 0.05,
    context_radius: Annotated[
        float | None,
        typer.Option("--context-radius", help="Drop occluders beyond this many metres."),
    ] = None,
    exclude_above: Annotated[
        float | None,
        typer.Option(
            "--exclude-above",
            help=(
                "Drop geometry lying entirely above this height, in project "
                "metres. Hotlinked unit-type masters are parked overhead and "
                "export on the same layers as the real building, so nothing "
                "else separates them. The overhead warning reports the height "
                "to use."
            ),
        ),
    ] = None,
    see_through_glass: Annotated[
        int | None, typer.Option("--see-through-glass", help=SEE_THROUGH_GLASS_HELP)
    ] = None,
    csv_out: Annotated[
        Path | None, typer.Option("--csv", help="Write per-apartment results as CSV.")
    ] = None,
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Write per-apartment results as JSON.")
    ] = None,
) -> None:
    """Assess an IFC model's solar access and write the results."""
    banner()

    config = scene_config(
        timezone=timezone,
        living_room=living_room,
        livable_suffix=livable_suffix,
        balcony=balcony,
        apartment_zone_layer=apartment_zone_layer,
        apartment_zone_name=apartment_zone_name,
        open_space_zone_layer=open_space_zone_layer,
        open_space_zone_name=open_space_zone_name,
        grid=grid,
        offset=offset,
        context_radius=context_radius,
        exclude_above=exclude_above,
        see_through_glass=see_through_glass,
    )

    rules = _ruleset_for(ruleset, date=date, min_sun_angle=min_sun_angle)
    try:
        result = run_assessment(
            ifc, timezone=timezone, ruleset=rules, area=area, year=year, scene_config=config
        )
    except GeoreferencingError as error:
        typer.secho(f"Georeferencing error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    except SceneConfigError as error:
        typer.secho(f"Scene setting error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    except RulesetError as error:
        typer.secho(f"Ruleset error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    report_assessment(result, timezone=timezone, area=area, csv_out=csv_out, json_out=json_out)
    typer.echo("")
    typer.secho(DISCLAIMER, fg=typer.colors.YELLOW)


def resolve_bands(
    connection: ArchicadConnection, overrides: list[str] | None
) -> tuple[BandStyle, ...]:
    """Band styles pointed at real pens from the project's own pen table.

    A pen index means nothing outside the table it came from, so a hard-coded
    default is guaranteed wrong in somebody's project. The band *colours* are
    the part everyone already agrees on -- they come from the reference
    study's legend -- so the colour is the input and the pen is looked up.

    Explicit ``--pen`` overrides win, and are applied after matching so a
    person can correct one band without losing the rest.
    """
    # Validate first, so a typo fails before the pen table is read and its
    # mapping printed -- an error under a wall of output reads as noise.
    overridden = band_styles(overrides)
    try:
        pens = pen_table(connection)
    except ArchicadError as error:
        typer.secho(
            f"  could not read the pen table ({error}); using default pen indices, "
            f"which are a guess",
            fg=typer.colors.YELLOW,
        )
        return overridden

    styles, distances = match_pens(DEFAULT_BANDS, pens)
    typer.echo(
        "  the fills are drawn in the bands' own colours; the nearest of the project's "
        f"{len(pens)} pens, for an add-on that cannot give a fill a colour:"
    )
    for band in styles:
        gap = distances.get(band.label, 0.0)
        quality = "exact" if gap < 8 else ("close" if gap < 30 else "POOR MATCH")
        typer.echo(
            f"    {band.label:<8} rgb{band.rgb} -> pen {band.fill_pen:<4} {quality}"
            + (f" (off by {gap:.0f})" if gap >= 12 else "")
        )
    if any(value >= 30 for value in distances.values()):
        typer.secho(
            "  A poor match means the pen table has no pen near that colour. It shows only "
            "where the add-on is too old to colour a fill; --pen 'label=index' chooses a pen.",
            fg=typer.colors.YELLOW,
        )

    if not overrides:
        return _warn_if_alike(styles, pens)
    # A band whose pen somebody chose keeps that pen, and is drawn in it.
    chosen = {band.label: band.fill_pen for band in overridden if not band.exact}
    corrected = tuple(
        replace(band, fill_pen=chosen[band.label], exact=False) if band.label in chosen else band
        for band in styles
    )
    return _warn_if_alike(corrected, pens)


def layer_of(zone: Any, names: dict[int, str]) -> str:
    """A zone's layer name, or a placeholder.

    Written out rather than inlined as ``names.get(zone.layer_index or -1)``,
    which was the original and is wrong: layer index 0 is a real Archicad
    layer, and ``0 or -1`` is -1, so every zone on it silently became
    "unknown".
    """
    if zone.layer_index is None:
        return "(no layer reported)"
    return names.get(zone.layer_index, "(unknown layer)")


def layer_matches(name: str, wanted: Sequence[str]) -> bool:
    """Whether a layer name is one the user asked for.

    Compared stripped as well as case-folded. Archicad layer names carry
    trailing spaces more often than anyone expects, and a padded listing hides
    them completely -- so a name copied character-perfect off the screen
    matched nothing, and the run reported a project with no apartments.
    """
    return name.strip().casefold() in {entry.strip().casefold() for entry in wanted}


def _apartment_key(
    assessment: BuildingAssessment, styles: Sequence[BandStyle]
) -> tuple[TableRow, ...]:
    """Each colour of the apartment plans, and how many apartments are in it."""
    held = collections.Counter(
        band_for(a.governing_minutes, styles).label for a in assessment.apartments
    )
    total = sum(held.values())
    if not total:
        return ()
    rows = [
        TableRow(
            band.label,
            0.0,
            held[band.label] / total,
            fill_pen=band.fill_pen,
            background_pen=band.background_pen,
            rgb=band.colour,
            count=held[band.label],
        )
        for band in reversed(styles)
    ]
    return (*rows, TableRow("all apartments", 0.0, 1.0, count=total))


#: Round the building on the sheet of storeys, in metres on the ground.
STOREY_MARGIN_M = 3.0


def _frames_on(
    connection: ArchicadConnection, layout_database_id: str, leave: Collection[str] = ()
) -> list[tuple[float, float, float, float]]:
    """The drawings' frames on a sheet, in layout metres."""
    return [
        (one.x_min, one.y_min, one.x_max, one.y_max)
        for one in measure_drawings(connection, layout_database_id)
        if one.name not in leave
    ]


def report_layout(
    connection: ArchicadConnection,
    storeys: Sequence[int],
    *,
    name: str,
    master: str | None = None,
    zoom: tuple[float, float, float, float] | None = None,
    subset: str = "",
    layout_after: str = AT_END,
    key: Sequence[TableRow] = (),
    key_title: str = "",
) -> None:
    """Put the drawn storeys on a sheet, and say what happened.

    ``key`` is the colours and how many apartments are in each, written on the
    sheet itself. The one drawn in the model stands clear of the building, so
    no plan's frame reached it and the sheet had none (D253).

    Never fatal. The fills are already in the project by this point, and a
    sheet that could not be made is a worse reason to fail the run than to
    finish it with a note -- the numbers and the diagram are the deliverable,
    the layout is a convenience on top.

    Filed under ``subset`` like the run's other sheets. It was the one sheet
    of a solar analysis left at the book root, numbered 0, with its own
    statistics sheet filed and numbered beside the rest (D242).
    """
    # Asked for at a scale they fit at, not shrunk to fit afterwards: a shrunk
    # drawing is at no scale, and Archicad keeps its frame at full size (210 x
    # 220 mm at 81%, measured), over its neighbour and the title block.
    scale = DEFAULT_LAYOUT_SCALE
    if zoom is not None:
        _, scale = _plan_frame([zoom], len(storeys), STOREY_SCALES)
    try:
        placed = layout_results(
            connection, storeys, layout_name=name, scale=scale, master_layout=master, zoom=zoom
        )
    except ArchicadError as error:
        typer.secho(
            f"  the fills are drawn, but the layout could not be made ({error})",
            fg=typer.colors.YELLOW,
        )
        return
    typer.secho(
        placed.describe(),
        fg=typer.colors.GREEN if placed.complete else typer.colors.YELLOW,
        bold=True,
    )

    # The same second pass the other sheets get. A Drawing's angle comes from
    # the Drawing tool's default -- the project's own north -- and its size is
    # only knowable once it exists; saving is what makes the layout readable.
    try:
        _save_or_read(connection, [placed.database_id])
        sheet, _ = layout_sheet(connection, placed.database_id)
        room = replace(
            sheet,
            right_mm=sheet.right_mm + (KEEP_CLEAR_MM if key else 0.0),
            bottom_mm=sheet.foot_mm,
        )
        typer.echo("  " + straighten_and_tile(connection, placed.database_id, room).describe())
        if key:
            draw_table(
                connection,
                placed.database_id,
                title=key_title,
                rows=key,
                height_mm=2.5,
                at=legend_beside(
                    sheet,
                    _frames_on(connection, placed.database_id),
                    inset_m=STOREY_MARGIN_M / scale,
                ),
                width_m=LEGEND_COLUMN_MM / 1000.0,
            )
    except ArchicadError as error:
        typer.secho(
            f"  the sheet is made; its drawings or its key are not finished: {error}",
            fg=typer.colors.YELLOW,
        )
    finally:
        if subset:
            try:
                typer.echo(
                    file_under_subset(connection, [name], subset, after=layout_after).describe()
                )
            except ArchicadError as error:
                typer.secho(f"  {error}", fg=typer.colors.YELLOW, err=True)
        # Finishing a sheet means standing in it, and a Layout has no Zones.
        # Whatever runs next reads the database that is current, so leaving
        # one in front makes the project look empty of apartments: the first
        # run to do this paired 0 of 10 flats and refused every plan drawing
        # after the sheet, several steps away from the cause.
        ensure_model_database(connection)


#: Coarser than the 200 mm assessment grid on purpose: the patch is drawn, not
#: quoted, and four times the rectangles buys nothing anybody can see on a sheet.
DEFAULT_PATCH_GRID_M = 0.25


def report_series(
    connection: ArchicadConnection,
    result: PipelineResult,
    *,
    worksheet_name: str,
    every: int,
    layer_name: str,
) -> bool:
    """Draw the per-instant series into a worksheet. True if anything is wrong.

    The worksheet is left *not* current whatever happens. A worksheet current
    at export time produces an IFC with no building in it, and that failure
    surfaces three steps later as a scene with no apartments -- the same trap
    a stray selection sets.
    """
    series = result.instants
    if series is None or series.floor_sunlit is None or series.floor_positions is None:
        typer.secho(
            "  no floor patch was computed, so there is no series to draw. Pass --patch-grid.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    home = None
    storeys = {i.storey_index: i for i in project_map(connection) if i.storey_index is not None}
    if storeys:
        home = database_of(connection, storeys[min(storeys)].identifier)

    try:
        target = find_worksheet(connection, worksheet_name)
        chosen = list(range(0, len(series.times), max(1, every)))
        captions = [f"{series.times[i]:%d %b %H:%M}" for i in chosen]

        floor, sunlit = series_styles(connection)
        rows = storey_rows(result)
        activate(connection, target.database_id, "Worksheet")
        drawn = draw_patch_series(
            connection,
            worksheet=target,
            positions=series.floor_positions,
            sunlit=series.floor_sunlit[:, chosen],
            # So the patch edges can be traced rather than followed along the
            # 0.2 m grid: a sun patch's edge is a window reveal projected
            # across the floor, which is a straight line at whatever angle the
            # glazing and the sun make between them and never one the grid is
            # aligned to. Needs the geometry, which is why the series carries
            # it.
            lit_at=_floor_lit_at(series, chosen),
            times=captions,
            spacing_m=series.floor_spacing_m,
            layer_name=layer_name,
            rows=rows,
            floor_style=floor,
            sunlit_style=sunlit,
        )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        return True
    finally:
        back = restore_after(connection, home) if home is not None else False

    typer.echo(drawn.describe())
    if not back:
        typer.secho(
            "  Archicad is left showing the worksheet, and on this version it "
            "cannot be switched back from here: every form of the command "
            "reports success and does nothing.\n"
            "  OPEN A FLOOR PLAN BEFORE THE NEXT RUN. The IFC export follows "
            "the window, not the database, so an export taken with a worksheet "
            "in front is 5.8 kB of empty project, and the run then fails much "
            "later as a scene with no apartments in it.",
            fg=typer.colors.YELLOW,
        )
    return False


def report_model_bands(
    connection: ArchicadConnection,
    result: MassingResult,
    *,
    config: MassingConfig,
    spacing_m: float,
    layer_name: str,
    pens: list[str] | None,
    flat_faces: bool,
    favorite: str | None = None,
) -> bool:
    """Colour the model itself: the facade banded by hours of sun.

    Page 2 of the reference study, made of Archicad elements rather than an
    image. The real walls cannot be recoloured -- no command in the add-on
    attaches a Surface to an existing wall -- so what is built is a skin of
    thin elements standing 30 mm proud of the facade, each in its band's
    colour, on a layer of its own. From outside it reads as the building
    painted; switch the layer off and the model is exactly as it was.

    The geometry is gridded a second time here, per planar face rather than
    per triangle, because a picture needs rectangles and a triangle soup has
    no rows to merge along. The areas it reports are therefore its own and
    will differ a little from the measured facade figure above -- the drawing
    grid drops faces narrower than one cell, which the measurement counts.
    """
    # The same reduction the measurement used, height cut included: without
    # it the picture colours geometry that is not in the denominator.
    reduced = massing_subject(result.model, config)
    panels = [
        panel
        for element in reduced.subject
        if element.mesh.triangle_count
        for panel in face_panels(
            element.mesh,
            element.global_id,
            spacing_m=spacing_m,
            surface_offset_m=config.surface_offset_m,
            vertical_tolerance_deg=config.vertical_tolerance_deg,
            horizontal=flat_faces,
        )
    ]
    if not panels:
        typer.secho(
            "  no upright faces to colour. Check --subject-layer: the skin is "
            "drawn on the scheme, not on the context.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    samples = SamplePoints.concatenate([panel.samples for panel in panels])
    flat = sum(1 for panel in panels if abs(float(panel.normal[2])) >= 0.5)
    typer.secho(
        f"  {len(panels)} faces ({len(panels) - flat} upright, {flat} flat), "
        f"{len(samples)} cells at {spacing_m:g} m "
        f"({samples.total_area_m2:.1f} m2 of surface)",
        bold=True,
    )

    times = assessment_times(
        result.ruleset.assessment.date_in(result.assessment_date.year),
        config.timezone,
        result.ruleset.assessment.start_time,
        result.ruleset.assessment.end_time,
        result.ruleset.assessment.timestep_minutes,
    )
    vectors = result.scene.orientation.sun_vectors(
        solar_position(times, result.model.latitude_deg, result.model.longitude_deg)
    )
    lit = sunlit_matrix(
        samples,
        Occluder(result.scene.occluders),
        vectors,
        min_sun_angle_deg=result.ruleset.assessment.min_sun_angle_deg,
    )
    minutes = cumulative_minutes(
        lit,
        instant_weights(
            lit.shape[1],
            float(result.ruleset.assessment.timestep_minutes),
            WEIGHTING_BY_RULESET[result.ruleset.assessment.weighting],
        ),
    )

    styles = resolve_bands(connection, pens)
    # Slice the durations back out per panel, in the order they were joined.
    per_panel: list[Any] = []
    start = 0
    for panel in panels:
        per_panel.append(minutes[start : start + len(panel)])
        start += len(panel)

    grouped: list[list[Any]] = []
    for index, style in enumerate(styles):
        lower = styles[index - 1].upper_minutes if index else 0.0
        chosen = [
            rectangle
            for panel, durations in zip(panels, per_panel, strict=True)
            for rectangle in panel.rectangles(_band_mask(durations, lower, style.upper_minutes))
        ]
        grouped.append(chosen)

    try:
        # The export's frame is not the project's, and geometry created from
        # one and placed in the other lands beside the building and turned.
        transform = fit_to_project(connection, result.model)
        typer.echo(f"  fitted the export onto the project: {transform.rmse_m:.3f} m residual")
        drawn = draw_model_bands(
            connection,
            bands=styles,
            rectangles=grouped,
            layer_name=layer_name,
            transform=transform,
            favorite=favorite,
        )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        return True

    typer.echo(drawn.describe())
    if drawn.layer.invisible:
        typer.secho(
            f"  Layer {layer_name!r} is switched off in the combination you are "
            f"working in, so the skin is there but invisible.",
            fg=typer.colors.YELLOW,
        )
    return False


def report_model_views(
    connection: ArchicadConnection,
    *,
    layer_prefix: str,
    skin_layer: str,
    document_name: str | None,
    scale: float,
    also_hide: tuple[str, ...] = (),
    master_layout: str | None = None,
) -> bool:
    """Views of the coloured model -- the 3D window and a 3D Document -- on a sheet.

    Two of them because they are different things and an office wants both.
    The 3D window is live: it shows the model as it is now, turns freely, and
    is what somebody checks the study in. A 3D Document is a *drawing* made
    from a 3D view, with its own overrides and dimensions, and is what goes in
    the report.

    A 3D Document cannot be created through this add-on -- there is no command
    for it -- so this uses one the project already has. If there is none, the
    3D view is still made and the run says what is missing rather than failing.
    """
    sources = three_d_sources(connection)
    if not sources:
        typer.secho(
            "  the Project Map has no 3D window at all, which should not be "
            "possible; no views were made.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    live = next(
        (item for item in sources if item.kind == "AxonometryItem"),
        next((item for item in sources if item.kind == "PerspectiveItem"), None),
    )
    documents = [item for item in sources if item.kind == "DocumentFrom3DItem"]
    document = None
    if document_name:
        document = next(
            (item for item in documents if item.name.casefold() == document_name.casefold()),
            None,
        )
        if document is None:
            typer.secho(
                f"  no 3D Document named {document_name!r}. The project has "
                f"{len(documents)}: {', '.join(sorted({d.name for d in documents}))}",
                fg=typer.colors.YELLOW,
            )

    wanted: list[tuple[ModelSource, str]] = []
    if live is not None:
        wanted.append((live, naming.named("Solar Model 3D")))
    if document is not None:
        wanted.append((document, naming.named("Solar Model Document")))
    if not wanted:
        return True

    # Everything the project normally shows, plus the skin, minus this tool's
    # own 2D layers -- those are floor plan fills and would only clutter a
    # model view if they were ever drawn in 3D.
    combination = ensure_layer_combination(
        connection,
        naming.named("Solar Model"),
        show=[skin_layer],
        hide=[
            *(name for name in tool_layers(connection, layer_prefix) if name != skin_layer),
            *also_hide,
        ],
    )

    folder = ensure_view_folder(connection, naming.named("Solar Model"))
    typer.echo(f"  views go in the {naming.named('Solar Model')} folder ({folder[:8]})")
    try:
        views = views_for_sources(
            connection,
            wanted,
            combination=combination,
            folder=naming.named("Solar Model"),
            drawing_scale=scale,
        )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        return True

    for view, (source, _) in zip(views, wanted, strict=True):
        typer.echo(f"    {view.name}  <- {source.kind} {source.name!r}")

    try:
        placed = layout_from_views(
            connection,
            [(view.navigator_id, view.name) for view in views],
            layout_name=naming.named("Solar Model"),
            scale=scale,
            master_layout=master_layout,
        )
    except ArchicadError as error:
        typer.secho(
            f"  the views are made; the sheet is not: {error}",
            fg=typer.colors.YELLOW,
            err=True,
        )
        return False

    typer.echo(placed.describe())

    # Same second pass the plan sheets need, and for the same reason: a
    # Drawing's angle comes from the Drawing tool's default -- here the
    # project's own north, 279.9 degrees -- and its size is only knowable
    # once it exists. Saving is what makes the new layout readable at all.
    try:
        _save_or_read(connection, [placed.database_id])
        sheet, _ = layout_sheet(connection, placed.database_id)
        typer.echo("    " + straighten_and_tile(connection, placed.database_id, sheet).describe())
    except ArchicadError as error:
        typer.secho(
            f"  the sheet is made; its drawings are still crooked: {error}",
            fg=typer.colors.YELLOW,
            err=True,
        )
    finally:
        # A Layout is left current by finishing one, and a Layout has no
        # model in it. Put the floor plan back for whatever reads next.
        ensure_model_database(connection)
    return False


def report_ground(
    connection: ArchicadConnection,
    result: PipelineResult,
    *,
    level_m: float,
    match: ApartmentMatch,
    layer_prefix: str,
    spacing_m: float,
    margin_m: float = 15.0,
) -> bool:
    """Solar access to the open ground, banded, drawn and tabulated.

    The other half of the reference study's summary sheets: the apartments
    answer the ADG, and this answers what the public domain and the communal
    open space get. Gridded around the assessed building at a stated height,
    with anything standing on it removed by firing a ray upward -- ground
    under a slab is not open ground.

    The height has to be given. Taken from the geometry it would be the lowest
    thing in the model, which on a developed project is a basement slab: a
    ground plane under the building, in shadow all day by construction, which
    is exactly what a first run reported.
    """
    subject = [
        element
        for apartment in match.by_apartment
        if (element := result.model.by_id(apartment)) is not None
    ]
    if not subject:
        typer.secho("  no apartments to grid the ground around", fg=typer.colors.RED, err=True)
        return True

    ground = open_ground_grid(
        subject,
        result.scene.occluders,
        MassingConfig(
            timezone=result.scene.config.timezone,
            ground_level_m=level_m,
            ground_spacing_m=spacing_m,
            ground_margin_m=margin_m,
        ),
    )
    if not len(ground):
        typer.secho(
            f"  no open ground at {level_m:g} m: every sample had something "
            f"directly above it. Check the height against the site.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    times = assessment_times(
        result.ruleset.assessment.date_in(result.assessment_date.year),
        result.scene.config.timezone,
        result.ruleset.assessment.start_time,
        result.ruleset.assessment.end_time,
        result.ruleset.assessment.timestep_minutes,
    )
    vectors = result.scene.orientation.sun_vectors(
        solar_position(times, result.model.latitude_deg, result.model.longitude_deg)
    )
    lit = sunlit_matrix(
        ground,
        Occluder(result.scene.occluders),
        vectors,
        min_sun_angle_deg=result.ruleset.assessment.min_sun_angle_deg,
    )
    minutes = cumulative_minutes(
        lit,
        instant_weights(
            lit.shape[1],
            float(result.ruleset.assessment.timestep_minutes),
            WEIGHTING_BY_RULESET[result.ruleset.assessment.weighting],
        ),
    )

    table = band_by_area(ground, minutes)
    typer.secho(
        f"  open ground at {level_m:g} m: {table.total_area_m2:.1f} m2 in {len(ground)} samples",
        bold=True,
    )
    for band in table.bands:
        typer.echo(f"    {band.label:<9} {band.area_m2:9.2f} m2   {band.share:6.2%}")
    typer.echo(f"    {table.summary()}")

    styles = resolve_bands(connection, None)
    groups = [
        CellGroup(
            label=band.label,
            mask=_band_mask(minutes, band.lower_minutes, band.upper_minutes),
            style=style,
            area_m2=band.area_m2,
            share=band.share,
        )
        for band, style in zip(table.bands, styles, strict=False)
    ]

    storey = _storey_at(connection, level_m)
    try:
        drawn = draw_cell_groups(
            connection,
            groups=groups,
            positions=ground.positions,
            parent_ids=ground.parent_ids,
            spacing_m=spacing_m,
            zone_by_apartment=match.by_apartment,
            zones=read_zones(connection),
            export_extents={
                apartment: element.mesh.vertices
                for apartment in match.by_apartment
                if (element := result.model.by_id(apartment)) is not None
            },
            layer_name=f"{layer_prefix} Ground",
            title=f"Solar access to open ground at {level_m:g} m",
            on_storey=storey,
        )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        return True

    typer.echo(drawn.describe())
    return not drawn.complete


FloatArray = npt.NDArray[np.float64]


def _zone_storeys(levels: Sequence[int | None]) -> tuple[int | None, list[int]]:
    """Where to draw the fills, and which plans to make sheets from.

    Two questions off the same set of storeys, and they are not the same
    question, which is how they came apart.

    The first is whether the fills may be forced onto *one* storey. Only when
    the Zones genuinely share one. Otherwise ``None``, which is not a failure
    to decide: it selects the per-Zone path in ``draw_cell_groups``, where
    each Zone's cells go on that Zone's own storey. Naming a single storey
    instead puts every fill on one plan, and on a project whose communal
    spaces are sky terraces up a tower -- 98 m, 108 m and 127 m on the one
    this was found on -- that is two thirds of the drawing on a floor the
    space is not on.

    The second is which storeys the sheets are made from, and the answer is
    all of them. Tying it to the first meant that the moment the Zones stopped
    sharing a storey -- the case the first answer exists to handle -- the
    sheet block was skipped in silence: the fills were drawn correctly on
    three levels and nothing was ever put on paper. ``_sheet_per_instant``
    takes a list and makes a view per storey, so there was never a choice to
    make here.

    A Zone whose storey Archicad would not report is dropped from the second
    answer rather than guessed at. It still gets fills -- on whatever storey
    is current, which is the best that can be done without a home for it --
    but it cannot contribute a plan that does not exist.
    """
    known = sorted({level for level in levels if level is not None})
    shared = known[0] if len(set(levels)) == 1 and known else None
    return shared, known


def report_zone_bands(
    connection: ArchicadConnection,
    result: MassingResult,
    *,
    layer_prefix: str,
    spacing_m: float,
    hours: float | None = None,
    hourly: bool = False,
    bands: bool = True,
    sheet: bool = False,
    stats: bool = False,
    csv_out: Path | None = None,
    view_combination: str = "",
    master_layout: str | None = None,
    subset: str = "",
    layout_after: str = AT_END,
    also_hide: Sequence[str] = (),
    max_residual_m: float = MAX_FIT_RESIDUAL_M,
    sheets_mode: str = "one",
    fill_name: str = "",
    outline: bool = True,
    schedule_name: str = "",
) -> bool:
    """Draw the measured Zones on the plan, banded by hours of sun.

    ``schedule_name`` is a schedule of the project's -- the office's ``Areas
    COS solar`` -- to put on the hourly sheets in place of the drawn table,
    with each hour's time and share written onto its sunlit fills for it to
    list. See ``cos_schedule``.

    The apartment diagrams fit the export's frame onto the project's from
    matched apartments. There are none here, so the pairing is done on Zones:
    any Zone the export carries that the project still has, joined on IFC
    GlobalId. The study Zone is one of them, which is why one Zone alone is
    not enough -- a single pair gives a point, and a plan transform needs two
    to know which way round the building goes.
    """
    banded, minutes = result.zone, result.zone_minutes
    samples = result.scene.zone_samples
    if banded is None or minutes is None or not len(samples):
        typer.secho("  no zone surface to draw", fg=typer.colors.RED, err=True)
        return True

    # Last run's views and layouts, before this one makes any.
    #
    # Re-running after the model changed is the ordinary case, not an odd one:
    # geometry moves, the study is asked again, and what it made before is now
    # a drawing of a building that no longer exists. The fills were already
    # replaced -- `clear_layer` empties each layer before drawing -- but the
    # views and layouts were only ever reused by name, so a run that produced a
    # different set of them left the old ones standing beside the new. Somebody
    # then has to know which sheet is which, which is exactly the thing a
    # re-run should not leave behind.
    #
    # Scoped to this tool's own prefix, which is what makes the other half of
    # the rule work: run again under the same `--layer-prefix` and the previous
    # results are replaced; run under a different one and nothing of the first
    # is touched, so two options can stand side by side in one project (D93).
    #
    # Once per run rather than per sheet: two sets of sheets are made below,
    # and each calling this would delete what the other had just finished.
    gone, left = remove_previous(connection, layer_prefix)
    if gone:
        typer.echo(
            f"  removed {gone} view(s) and layout(s) from the last run under {layer_prefix!r}"
        )
    if left:
        typer.secho(
            f"  {left} view(s) or layout(s) under {layer_prefix!r} could not be removed; "
            f"they are from an earlier run and will sit beside this one",
            fg=typer.colors.YELLOW,
        )

    exported = {space.global_id: space for space in result.model.of_class("IfcSpace")}
    found = elements_by_ifc_ids(connection, list(exported))
    paired = {ifc_id: guids[0] for ifc_id, guids in found.items() if len(guids) == 1}
    if len(paired) < 2:
        typer.secho(
            f"  the export carries {len(exported)} Zone(s) and {len(paired)} of them "
            f"could be paired with the project, where a plan transform needs two. "
            f"Add another zone layer to the export -- --require-layer "
            f"'06 | Zone.Units' or whichever layer this project zones its flats "
            f"on -- so there is something to fit against. Those Zones are not "
            f"measured; they are only there to place the drawing.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    styles = resolve_bands(connection, None)
    zones = read_zones(connection)
    measured = {str(parent) for parent in samples.unique_parents}
    by_guid = {zone.guid: zone for zone in zones}
    mine = {guid for ifc_id, guid in paired.items() if ifc_id in measured}
    levels = [by_guid[guid].storey_index for guid in mine if guid in by_guid]
    on_storey, storeys = _zone_storeys(levels)
    if on_storey is None and len(set(levels)) > 1:
        typer.echo(
            f"  the measured Zones sit on {len(set(levels))} different storeys; "
            f"each is drawn on its own"
        )

    # The angle between the export's frame and the project's, which this path
    # did not pass and so took as zero. The apartment diagrams have always
    # passed it (`draw_penetration`), and that is the whole reason they place
    # correctly on a rotated project while this refused to: a bounding box is
    # axis-aligned in whichever frame it is measured, so with the turn missing
    # every Zone's centre is boxed in the wrong frame and the error grows with
    # distance from the centre.
    #
    # Measured on Silverwater, 16 September 2026: the project stands at
    # bearing 293.548 and its export is written north-aligned at 0.000, so the
    # frames are 66.45 degrees apart. Fitting all 1,359 Zones with the turn
    # left out gave a median residual of 39.55 m and a worst pair 400.67 m out
    # -- growing with radius, correlation +0.997 -- and the drawing was
    # refused every time. With the turn stated it is 0.687 m.
    #
    # Nothing about Silverwater is unusual. Any project not aligned to true
    # north hit this, and only a project at north 0 ever escaped it.
    turn_deg = _frame_turn(connection, result)

    # The fill attribute, found by name. An index means nothing outside the
    # project it came from -- Silverwater carries '20 %' at 484 and '20%' at
    # 486, and another office's file will agree with neither -- so the name is
    # what travels and the lookup is tolerant of how it was typed.
    fill_index = (
        site_drawing.attribute_index(connection, "Fill", (fill_name, fill_name.replace(" ", "")))
        if fill_name
        else None
    )
    if fill_name and fill_index is None:
        typer.secho(
            f"  no fill attribute named {fill_name!r}; the patches are drawn in the solid fill.",
            fg=typer.colors.YELLOW,
        )
    elif fill_index is not None:
        typer.echo(
            f"  patches drawn with the {fill_name!r} fill" + ("" if outline else ", no contour")
        )

    shared: dict[str, Any] = {
        "fill_index": fill_index,
        "outline": outline,
        "positions": samples.positions,
        "parent_ids": samples.parent_ids,
        "areas": samples.areas,
        "spacing_m": spacing_m,
        "edge": True,
        "zone_by_apartment": paired,
        "zones": zones,
        "turn_deg": turn_deg,
        "export_extents": {
            ifc_id: exported[ifc_id].mesh.vertices for ifc_id in paired if ifc_id in exported
        },
    }
    if abs(turn_deg) > 0.01:
        typer.echo(
            f"  the export is written {turn_deg:+.3f} deg from the project's frame; "
            f"the drawing is turned by that before it is placed"
        )
    when = f"{result.assessment_date:%d %B}, {_window_of(result)}"

    # Before any drawing. Everything below this line can fail in Archicad --
    # a layer, a sheet, a save -- and the numbers are the part of a run worth
    # keeping. Written first, they survive whatever the project does next.
    if csv_out is not None:
        csv_out = _day_tagged(csv_out)
        _write_zone_csv(csv_out, result, banded=banded, hours=hours, samples=samples)
        typer.echo(f"  wrote {csv_out}")

    made: list[tuple[str, str]] = []
    #: One row per hour, for the single table a per-storey sheet carries.
    #: The office's COS drawing has exactly this beside the plans -- time,
    #: area, share -- and reading it off seven separate sheets is the thing
    #: grouping them was meant to stop.
    by_hour: list[TableRow] = []
    #: Each hour's sunlit fills, for the schedule to list them by.
    hour_fills: list[HourFills] = []
    tables: dict[str, Sequence[TableRow]] = {}
    titles: dict[str, str] = {}
    problem = False

    # 1. The whole day, banded -- unless the run asked for the hours alone,
    #    in which case neither whole-day plan is drawn and the hourly set
    #    below is the study. The figures are computed either way, because
    #    the areas sheet and the CSV quote them.
    label = "Communal"
    layer = f"{layer_prefix} {label}"
    drawn = (
        _draw_zone_groups(
            connection,
            [
                CellGroup(
                    label=band.label,
                    mask=_band_mask(minutes, band.lower_minutes, band.upper_minutes),
                    style=style,
                    area_m2=band.area_m2,
                    share=band.share,
                )
                for band, style in zip(banded.bands, styles, strict=False)
            ],
            shared,
            layer_name=layer,
            title=f"Solar access to communal open space, {when}",
            on_storey=on_storey,
            max_residual_m=max_residual_m,
        )
        if bands
        else None
    )
    # A sheet is offered only for a layer that has something on it. See
    # ``_draw_zone_groups``: a refusal still counts as a problem, but it must
    # not put a label into ``made``, or the run builds a layout, a view and a
    # layer combination around an empty layer and reports it as done.
    problem |= bands and (drawn is None or not drawn.complete)
    if drawn is not None:
        made.append((label, layer))
        whole, *bands_of_it = _table_rows("communal open space", banded, styles)
        tables[label] = [
            replace(whole, label="communal open space", hollow=True),
            *bands_of_it,
        ]
        titles[label] = f"Communal open space, hours of direct sun by area, {when}"

    # 2. The threshold, as two areas. What a DCP asks is not how the hours
    #    spread but how much of the space clears the minimum, and a
    #    seven-band plan makes a reader do that sum by eye. A whole-day
    #    plan like the first, so it goes with it.
    if hours and bands:
        achieved = minutes >= hours * 60.0
        total = float(samples.areas.sum())
        area = float(samples.areas[achieved].sum())
        share = area / total if total else 0.0
        typer.secho(
            f"  {area:.1f} m2 of {total:.1f} receives at least {hours:g} hours ({share:.1%})",
            bold=True,
        )
        label = f"Communal {hours:g}h"
        layer = f"{layer_prefix} {label}"
        drawn = _draw_zone_groups(
            connection,
            [
                CellGroup(
                    label=f"{hours:g} hrs or more",
                    mask=achieved,
                    style=styles[-1],
                    area_m2=area,
                    share=share,
                ),
                CellGroup(
                    label=f"under {hours:g} hrs",
                    mask=~achieved,
                    style=styles[0],
                    area_m2=total - area,
                    share=1.0 - share,
                ),
            ],
            shared,
            layer_name=layer,
            title=f"Communal open space receiving {hours:g} hours or more, {when}",
            on_storey=on_storey,
            max_residual_m=max_residual_m,
        )
        problem |= drawn is None or not drawn.complete
        if drawn is not None:
            made.append((label, layer))
            tables[label] = [
                TableRow(
                    f"{hours:g} hrs or more",
                    area,
                    share,
                    fill_pen=styles[-1].fill_pen,
                    rgb=styles[-1].colour,
                ),
                TableRow(
                    f"under {hours:g} hrs",
                    total - area,
                    1.0 - share,
                    fill_pen=styles[0].fill_pen,
                    rgb=styles[0].colour,
                ),
                TableRow("all communal open space", total, 1.0, hollow=True),
            ]
            titles[label] = f"Communal open space receiving {hours:g} hours or more, {when}"

    # 3. One plan per whole hour: where the sun actually was at that moment.
    #    The banded plan says how much sun a piece of ground got and never
    #    says when, and "when" is the question somebody standing in a
    #    courtyard at nine in the morning is asking.
    for when_at, lit in _hourly(result) if hourly else ():
        clock = f"{when_at:%H:%M}"
        total = float(samples.areas.sum())
        area = float(samples.areas[lit].sum())
        share = area / total if total else 0.0
        typer.secho(f"  {clock}  {area:9.1f} m2 in sun   {share:6.1%}", bold=True)
        label = f"Communal {clock}"
        layer = f"{layer_prefix} {label}"
        sun = _sun_style(styles)
        drawn = _draw_zone_groups(
            connection,
            [
                CellGroup(
                    label=f"in sun at {clock}",
                    mask=lit,
                    style=sun,
                    area_m2=area,
                    share=share,
                ),
                CellGroup(
                    label=f"in shade at {clock}",
                    mask=~lit,
                    style=styles[0],
                    area_m2=total - area,
                    share=1.0 - share,
                ),
            ],
            shared,
            layer_name=layer,
            title=f"Communal open space at {clock}, {result.assessment_date:%d %b}",
            on_storey=on_storey,
            max_residual_m=max_residual_m,
        )
        problem |= drawn is None or not drawn.complete
        if drawn is not None:
            made.append((label, layer))
            tables[label] = [
                TableRow(f"in sun at {clock}", area, share, fill_pen=sun.fill_pen, rgb=sun.colour),
                TableRow(
                    f"in shade at {clock}",
                    total - area,
                    1.0 - share,
                    fill_pen=styles[0].fill_pen,
                    rgb=styles[0].colour,
                ),
                TableRow("all communal open space", total, 1.0, hollow=True),
            ]
            titles[label] = f"Communal open space in sun at {clock}, {result.assessment_date:%d %B}"
            by_hour.append(TableRow(f"sun at {clock}", area, share))
            hour_fills.append(
                HourFills(clock_words(when_at), share, drawn.fills_of(f"in sun at {clock}"))
            )

    schedule = _cos_schedule(connection, schedule_name, hour_fills, hourly=hourly, sheet=sheet)

    if sheet and not storeys:
        typer.secho(
            "  the measured Zones carry no storey, so there is no plan to make a "
            "sheet from. The fills are drawn on whichever storey is current; "
            "check the Zones have a home storey in the project.",
            fg=typer.colors.YELLOW,
            err=True,
        )
    if sheet and storeys:
        # The clock times and the whole-day plans go on different sheets, and
        # are grouped differently. A time is one of a series and is read
        # against the others -- the office's own COS drawing tiles all seven
        # hours on one A1 -- while the banded plan and the threshold plan each
        # answer a question on their own and carry a legend of their own.
        times = [(name, layer) for name, layer in made if _CLOCK.search(name)]
        whole_day = [(name, layer) for name, layer in made if not _CLOCK.search(name)]
        common = {
            "storeys": storeys,
            "layer_prefix": layer_prefix,
            "master_layout": master_layout,
            # Beside the plan, at the one size every sheet's legend has.
            "table_beside": True,
            "table_height_mm": 2.5,
            "base_combination": view_combination,
            "also_hide": tuple(also_hide),
            "analysis_subset": subset,
            "layout_after": layout_after,
        }
        # Framed on the Zones measured, or on the whole plan round them where
        # that still fits at a readable scale.
        around = {zone.guid for zone in zones if zone.storey_index in storeys} | mine
        blank = {
            _extent_of(zones, which, margin_m=margin): margin
            for which, margin in (
                (around, 5.0),
                (around, 3.0),
                (around, 1.5),
                (mine, 10.0),
                (mine, 8.0),
                (mine, 6.0),
            )
        }
        extents = tuple(blank)
        if whole_day:
            typer.echo("")
            zoom, scale = _plan_frame(extents, len(storeys), alike=3)
            _sheet_per_instant(
                connection,
                zoom=zoom,
                scale=scale,
                table_inset_m=blank[zoom] / scale,
                labels=[name for name, _ in whole_day],
                layers=[layer for _, layer in whole_day],
                tables=tables,
                titles=titles,
                **common,  # type: ignore[arg-type]
            )
        if times:
            typer.echo("")
            # One sheet per storey carrying every hour, and one table on it
            # covering the day. Keyed on the sheet's own name, which is the
            # storey's, so every storey sheet gets the same day.
            zoom, scale = _plan_frame(
                extents,
                cells_for(sheet_chunks(len(times), parse_sheet_mode(sheets_mode))),
                alike=3,
            )
            _sheet_per_instant(
                connection,
                zoom=zoom,
                scale=scale,
                table_inset_m=blank[zoom] / scale,
                labels=[name for name, _ in times],
                layers=[layer for _, layer in times],
                per_storey=True,
                sheets=sheets_mode,
                every_sheet_table=(
                    TableRow("communal open space", float(samples.areas.sum()), 1.0, hollow=True),
                    TableRow(
                        "in the sun",
                        0.0,
                        0.0,
                        fill_pen=_sun_style(styles).fill_pen,
                        rgb=_sun_style(styles).colour,
                        colour_only=True,
                    ),
                    TableRow(
                        "in the shade",
                        0.0,
                        0.0,
                        fill_pen=styles[0].fill_pen,
                        rgb=styles[0].colour,
                        colour_only=True,
                    ),
                    *by_hour,
                ),
                every_sheet_title=(
                    f"Communal open space in the sun, {result.assessment_date:%d %B}"
                ),
                schedule=schedule,
                **common,  # type: ignore[arg-type]
            )

    if stats:
        typer.echo("")
        problem |= _zone_statistics_sheet(
            connection,
            result,
            banded=banded,
            hours=hours,
            minutes=minutes,
            samples=samples,
            master_layout=master_layout,
            subset=subset,
            layout_after=layout_after,
        )
    return problem


#: What a patch of sun at one moment should look like. The banded scale runs
#: cold to hot and its top colour means "the most hours of anything here",
#: which on a single instant means nothing at all -- a place is in the sun or
#: it is not. Red also reads as a warning on a drawing that is reporting good
#: news. Sunlight is yellow.
SUN_YELLOW = SUN_RGB


def _sun_style(styles: Sequence[BandStyle]) -> BandStyle:
    """The band style closest to sunlight yellow.

    Chosen by colour rather than by position, because the position of yellow
    in the scale is an accident of where the band edges fall and would move
    the day somebody changes them.
    """
    return min(
        styles,
        key=lambda style: sum((a - b) ** 2 for a, b in zip(style.rgb, SUN_YELLOW, strict=True)),
    )


def _hourly(result: MassingResult) -> list[tuple[dt.datetime, Any]]:
    """Every whole hour in the assessed window, with what was lit at it.

    Taken from the instants the study already cast rather than from a fresh
    pass, so an hourly plan cannot disagree with the banded one beside it.
    The window decides which hours exist: a run from 08:00 gives eight plans,
    one from 09:00 gives seven, and neither invents an hour it did not
    measure.
    """
    if result.zone_sunlit is None or not result.times:
        return []
    return [
        (when_at, result.zone_sunlit[:, index])
        for index, when_at in enumerate(result.times)
        if when_at.minute == 0 and when_at.second == 0
    ]


def _zone_plane_m(result: MassingResult) -> float:
    """The height actually assessed at, which is not always the one asked for.

    A request to measure on the ground is honoured as a small clearance above
    it, and a header that repeated the request would be describing a run that
    did not happen.
    """
    return max(result.scene.config.zone_height_m, MINIMUM_GROUND_CLEARANCE_M)


def _zone_grid_m(result: MassingResult) -> float:
    """The Zone's own grid, which need not be the ground's."""
    config = result.scene.config
    return config.zone_spacing_m or config.ground_spacing_m


def _day_tagged(path: Path) -> Path:
    """``path`` with the run's day in its name, unless it already says it.

    The window runs one job per ticked day into one tables folder, and
    everything else a run makes -- layers, sheets -- already carries the day,
    so the equinox figures stand beside the midwinter ones instead of
    replacing them.
    """
    tag = naming.day()
    if not tag or tag in path.stem:
        return path
    return path.with_name(f"{path.stem} {tag}{path.suffix}")


def _write_zone_csv(
    destination: Path,
    result: MassingResult,
    *,
    banded: BandedResult,
    hours: float | None,
    samples: SamplePoints,
) -> None:
    """Every figure the study produced, as one table.

    A row per band, per threshold and per hour, each with the area and the
    share, under a header of the settings that produced them. Written because
    an Archicad Text is a poor place to keep a number somebody has to add up,
    and because a figure that can be opened in a spreadsheet can be checked.
    """
    import csv as _csv

    window = result.ruleset.assessment
    total = float(samples.areas.sum())
    rows: list[tuple[str, str, float, float]] = [
        ("band", band.label, band.area_m2, band.share) for band in banded.bands
    ]
    if hours and result.zone_minutes is not None:
        lit = float(samples.areas[result.zone_minutes >= hours * 60.0].sum())
        rows.append(("threshold", f"{hours:g} hrs or more", lit, lit / total if total else 0.0))
        rows.append(
            (
                "threshold",
                f"under {hours:g} hrs",
                total - lit,
                (total - lit) / total if total else 0.0,
            )
        )
    for when_at, is_lit in _hourly(result):
        area = float(samples.areas[is_lit].sum())
        rows.append(("hour", f"{when_at:%H:%M}", area, area / total if total else 0.0))
    rows.append(("total", "communal open space", total, 1.0))

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = _csv.writer(handle)
        for line in (
            f"# {PRODUCT} {__version__} -- communal open space",
            f"# assessed {result.assessment_date:%Y-%m-%d}, "
            f"{window.window_start} to {window.window_end}, "
            f"{window.timestep_minutes} min step, {len(result.times)} instants",
            f"# plane {_zone_plane_m(result):g} m above the Zone floor, "
            f"grid {_zone_grid_m(result):g} m",
            f"# zones {list(result.scene.config.zone_layers)} "
            f"{list(result.scene.config.zone_names) or '(all on the layer)'}",
            f"# {STATUS}",
            "# No compliance verdict: the ruleset is ADG 4A-1, which is about apartments.",
        ):
            handle.write(f"{line}\n")
        writer.writerow(["kind", "label", "area_m2", "share"])
        for kind, label, area, share in rows:
            writer.writerow([kind, label, f"{area:.3f}", f"{share:.5f}"])


def _write_zone_table(destination: Path, result: MassingResult, *, hours: float | None) -> int:
    """The COS schedules, one per measured Zone, as an .xlsx. Returns how many.

    Split by the Zone each sample was cut from, which is the thing every other
    output of a zone run throws away: five levels measured together are one
    figure on the console, in the CSV and on each storey's sheet, and the
    schedule a drawing needs is per terrace.
    """
    samples = result.scene.zone_samples
    if result.zone_sunlit is None:
        raise typer.BadParameter("the study kept no per-instant results to tabulate")

    def storey_of(zone: str) -> str | None:
        element = result.model.by_id(zone)
        return element.storey if element is not None else None

    def name_of(zone: str) -> str:
        element = result.model.by_id(zone)
        return (element.name or element.long_name) if element is not None else zone

    tables = zone_tables(
        samples.parent_ids,
        samples.areas,
        samples.positions[:, 2],
        result.zone_sunlit,
        result.times,
        storey_of=storey_of,
        name_of=name_of,
        minutes=result.zone_minutes,
        threshold_hours=hours,
    )
    write_workbook(
        destination,
        tables,
        heading=f"COS solar analysis, {result.assessment_date:%d %B %Y}, {_window_of(result)}",
        notes=(
            "Sunlit area of each communal open space Zone at each hour; "
            "percentage = sunlit area / the Zone's area.",
            f"{PRODUCT} {__version__}, grid {_zone_grid_m(result):g} m, "
            f"{_zone_plane_m(result):g} m above the Zone floor. {STATUS}.",
            DISCLAIMER,
        ),
    )
    return len(tables)


def _draw_zone_groups(
    connection: ArchicadConnection,
    groups: Sequence[CellGroup],
    shared: dict[str, Any],
    *,
    layer_name: str,
    title: str,
    on_storey: int | None,
    max_residual_m: float = MAX_FIT_RESIDUAL_M,
) -> PenetrationReport | None:
    """One banded plan of the communal Zones, on its own layer.

    ``None`` when the drawing was refused outright and the layer is empty --
    a hidden layer, or an export the project disagrees with. That is not the
    same as a report that comes back incomplete, and the caller needs the
    difference: an incomplete plan is still a plan and belongs on a sheet,
    while a refused one would give a sheet whose only content is the title.
    Ten such sheets went out of here once, named for layers holding nothing.
    """
    try:
        drawn = draw_cell_groups(
            connection,
            groups=groups,
            layer_name=layer_name,
            title=title,
            on_storey=on_storey,
            max_residual_m=max_residual_m,
            **shared,
        )
    except ArchicadError as error:
        _say_once(str(error))
        return None
    typer.echo(drawn.describe())
    return drawn


def _cos_schedule(
    connection: ArchicadConnection,
    name: str,
    hours: Sequence[HourFills],
    *,
    hourly: bool,
    sheet: bool,
) -> ScheduleView | None:
    """Write each hour's time and share onto its fills; find the schedule that lists them.

    ``None`` -- and the drawn table on the sheet, as before -- when no schedule
    was named, when the project has none by that name, or when the values did
    not all land. A schedule whose time and share columns are half empty is a
    worse table than the one it would replace, so it is not swapped in.
    """
    if not name:
        return None
    typer.echo("")
    if not hourly:
        typer.secho(
            f"  {name!r} lists the hourly plans' fills, and this run draws none: "
            f"--zone-schedule needs --zone-hourly",
            fg=typer.colors.YELLOW,
            err=True,
        )
        return None
    tagged = tag_hours(connection, hours)
    if not tagged.complete:
        typer.secho(tagged.describe(), fg=typer.colors.YELLOW, err=True)
        typer.secho("  the sheets carry the drawn table instead", fg=typer.colors.YELLOW, err=True)
        return None
    typer.echo(tagged.describe())
    if not sheet:
        return None
    try:
        found = find_schedule(connection, name)
    except ArchicadError as error:
        typer.secho(
            f"  {error}; the sheets carry the drawn table", fg=typer.colors.YELLOW, err=True
        )
        return None
    if found is None:
        typer.secho(
            f"  the project has no schedule called {name!r}, so the sheets carry the drawn "
            f"table. Import the office's scheme (Scheme Settings > Import) and run again.",
            fg=typer.colors.YELLOW,
            err=True,
        )
        return None
    typer.echo(f"  the hourly sheets carry the schedule {found.name!r} in place of the drawn table")
    return found


#: Refusals `_say_once` has already printed, so a run states each one once.
_ALREADY_SAID: set[str] = set()


def _say_once(message: str) -> None:
    """Print a refusal the first time, and acknowledge repeats in one line.

    Every drawing in a run goes through the same fit, so a fit that is out
    refuses all of them with the identical paragraph: the bands, the
    threshold, then one per hour. On Silverwater that was eleven copies of a
    seven-line message -- seventy-odd lines saying one thing, with the numbers
    the run did produce buried between them.

    Kept per message, not per run, so two genuinely different refusals are
    both heard. Repeats are acknowledged rather than dropped, because how many
    drawings were refused is how much of the sheet is missing.
    """
    if message in _ALREADY_SAID:
        typer.secho(
            "  the same disagreement refused this drawing too", fg=typer.colors.RED, err=True
        )
        return
    _ALREADY_SAID.add(message)
    typer.secho(message, fg=typer.colors.RED, err=True)


def _window_of(result: MassingResult) -> str:
    """The assessment window, in words, for a title or a sheet.

    On every drawing this makes, because the window is the one setting a
    reader cannot recover from the picture and the one most likely to have
    been changed: 9 to 3 is the ADG's, and anything else is somebody's DCP.
    """
    window = result.ruleset.assessment
    return f"{window.window_start} to {window.window_end}"


def _zone_statistics_sheet(
    connection: ArchicadConnection,
    result: MassingResult,
    *,
    banded: BandedResult,
    hours: float | None,
    minutes: FloatArray,
    samples: SamplePoints,
    master_layout: str | None,
    subset: str = "",
    layout_after: str = AT_END,
) -> bool:
    """The areas, typed out on a sheet of their own.

    Separate from the plans on purpose. The figures are what somebody quotes,
    and a number read off a coloured patch at 1:300 is a number nobody can
    check. Here each band is a line, with the settings that produced it above.
    """
    total = float(samples.areas.sum())
    found = result.scene.provenance.get("zones_measured")
    named = tuple(str(zone) for zone in found) if isinstance(found, tuple) else ()
    rows: list[tuple[str, str]] = [
        ("Assessed on", f"{result.assessment_date:%d %B %Y}"),
        ("Window", _window_of(result)),
        ("Timestep", f"{result.ruleset.assessment.timestep_minutes} min"),
        (
            "Zones measured",
            ", ".join(named) if named else "all on the layer",
        ),
        ("Assessment plane", f"{_zone_plane_m(result):g} m above the Zone floor"),
        ("Grid", f"{_zone_grid_m(result):g} m"),
        ("Total area", f"{total:.1f} m2"),
        ("", ""),
    ]
    rows += [(band.label, f"{band.area_m2:.1f} m2    {band.share:.1%}") for band in banded.bands]
    rows.append(("", ""))
    if hours:
        area = float(samples.areas[minutes >= hours * 60.0].sum())
        rows.append(
            (
                f"{hours:g} hours or more",
                f"{area:.1f} m2    {area / total if total else 0.0:.1%}",
            )
        )
    rows += [
        ("Receiving no sun at all", f"{banded.zero_m2:.1f} m2    {banded.zero_share:.1%}"),
        ("", ""),
        # No verdict, and said so here: a page of areas with no pass or fail
        # on it invites a reader to supply one.
        ("No compliance verdict is offered.", ""),
        ("The ruleset carries ADG 4A-1, which is about apartments.", ""),
        ("", ""),
        (STATUS, ""),
        (f"{PRODUCT} {__version__} by {AUTHOR}", ""),
    ]

    name = naming.named("Communal Areas")
    try:
        master = choose_master(master_layouts(connection), master_layout)
        database = _layout_named(connection, name)
        if database is None:
            database = _create_layout(connection, name, master)
            _save_or_read(connection, [database], drawings=False)
        written = draw_statistics(
            connection, database, title="Communal open space -- areas", rows=rows
        )
    except ArchicadError as error:
        typer.secho(f"  areas sheet: {error}", fg=typer.colors.YELLOW, err=True)
        return True
    typer.echo(f"  areas sheet {name!r}: {written} lines on master {master.name!r}")
    if subset:
        try:
            typer.echo(file_under_subset(connection, [name], subset, after=layout_after).describe())
        except ArchicadError as error:
            typer.secho(f"  {error}", fg=typer.colors.YELLOW, err=True)
    return False


def _ruleset_for(
    ruleset: str,
    *,
    date: str | None,
    window_start: str = "",
    window_end: str = "",
    min_sun_angle: float | None = None,
) -> Ruleset:
    """The rules a run assesses against, with the day and window it asked for.

    Loads the ruleset, applies ``--date`` and the window overrides, and
    stamps the day on every name this run makes when the day is not the
    ruleset's own. Either override is said loudly, because each is the one
    setting that silently makes a figure answer a different question from the
    one it appears to answer: a summer figure against a midwinter criterion
    is not that criterion's.
    """
    try:
        loaded = load_ruleset(ruleset)
    except RulesetError as error:
        typer.secho(f"Ruleset error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    rules = loaded
    naming.set_day("")
    if date:
        try:
            mmdd = parse_day(date)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--date") from error
        if mmdd != loaded.assessment.date:
            rules = with_day(rules, mmdd)
            naming.set_day(day_tag(mmdd))
            typer.secho(
                f"  assessed on {day_title(mmdd)}; {loaded.name} itself says "
                f"{day_title(loaded.assessment.date)}. These figures are not that "
                f"ruleset's criterion, and every name this run makes says "
                f"{day_tag(mmdd)!r}.",
                fg=typer.colors.YELLOW,
                bold=True,
            )

    if window_start or window_end:
        window = loaded.assessment
        rules = rules.model_copy(
            update={
                "assessment": rules.assessment.model_copy(
                    update={
                        "window_start": window_start or window.window_start,
                        "window_end": window_end or window.window_end,
                    }
                )
            }
        )
        try:
            _check_window(rules)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--window-start") from error
        typer.secho(
            f"  assessment window overridden to "
            f"{rules.assessment.window_start}-{rules.assessment.window_end}; "
            f"{loaded.name} itself says "
            f"{window.window_start}-{window.window_end}. These figures are not "
            f"that ruleset's criterion.",
            fg=typer.colors.YELLOW,
            bold=True,
        )

    if min_sun_angle is not None and min_sun_angle != loaded.assessment.min_sun_angle_deg:
        if not 0.0 <= min_sun_angle < 90.0:
            raise typer.BadParameter(
                f"{min_sun_angle:g} is not an angle off a wall: 0 up to 90.",
                param_hint="--min-sun-angle",
            )
        rules = rules.model_copy(
            update={
                "assessment": rules.assessment.model_copy(
                    update={"min_sun_angle_deg": float(min_sun_angle)}
                )
            }
        )
        typer.secho(
            f"  a wall counted in sun from {min_sun_angle:g} deg off its plane; "
            f"{loaded.name} itself says {loaded.assessment.min_sun_angle_deg:g}. "
            "The ADG names no angle (D199), so this is a reading, not a breach.",
            fg=typer.colors.YELLOW,
            bold=True,
        )
    return rules


def _check_window(rules: Ruleset) -> None:
    """Refuse a window that runs backwards or has no length.

    A start after the end gives zero sun positions, and every area then reads
    as receiving nothing -- a full set of plausible zeroes rather than an
    error.
    """
    window = rules.assessment
    if window.window_minutes <= 0:
        raise ValueError(
            f"the window {window.window_start} to {window.window_end} is "
            f"{window.window_minutes:g} minutes long. Every area would report "
            f"no sun at all."
        )


def _extent_of(
    zones: Sequence[ArchicadZone], wanted: set[str], margin_m: float = 8.0
) -> tuple[float, float, float, float] | None:
    """The plan extent of some Zones, with a margin, for pinning a view.

    A view otherwise inherits whatever the storey was last zoomed to, so the
    drawing crops the plan wherever somebody happened to leave the screen.
    """
    points = [
        point for zone in zones if zone.guid in wanted and zone.outline for point in zone.outline
    ]
    if not points:
        return None
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return (min(xs) - margin_m, min(ys) - margin_m, max(xs) + margin_m, max(ys) + margin_m)


#: The scales a communal plan is drawn at, largest first. 1:300 is where it
#: always was.
COMMUNAL_SCALES = (100.0, 150.0, 200.0, 250.0, 300.0)

#: Where a sheet that fits none of its scales goes next. Left at the last one it
#: was shrunk on the page, and on a large site, far from the project's origin,
#: the plans slid out of their frames.
SMALLER_SCALES = (400.0, 500.0, 600.0, 750.0, 1000.0)


#: The same for the sheet of a building's storeys, which on a large building
#: has to go smaller: three buildings round one site fit an A1 only at 1:600.
STOREY_SCALES = (*COMMUNAL_SCALES, *SMALLER_SCALES)


def _plan_frame(
    extents: Sequence[tuple[float, float, float, float] | None],
    cells: int,
    scales: Sequence[float] = COMMUNAL_SCALES,
    *,
    alike: int = 1,
) -> tuple[tuple[float, float, float, float] | None, float]:
    """What a sheet's plans show, and the largest scale they fit an A1 at.

    ``extents`` are tried in order, widest first. At a fixed 1:300 the one
    whole-day plan was a tenth of its sheet, with the building cut off beside
    it. Asked before there is a layout, so the page is taken as an A1; on a
    smaller master the drawings are shrunk to fit, as ever.

    The first ``alike`` extents are one view at less and less margin, so of
    those it is the one that fits at the largest scale, and not the first that
    fits at any.
    """
    page = replace(
        DEFAULT_SHEET,
        left_mm=15.0,
        top_mm=15.0,
        right_mm=15.0 + KEEP_CLEAR_MM,
        bottom_mm=sheet_layout.clear_of_the_foot(15.0) + TITLE_DROP_MM,
    )

    def fits(extent: tuple[float, float, float, float], scale: float) -> bool:
        x_min, y_min, x_max, y_max = extent
        size = ((x_max - x_min) / scale, (y_max - y_min) / scale)
        return tile_positions(page, max(cells, 1), size).fits

    for scale in scales:
        for extent in extents[:alike]:
            if extent is not None and fits(extent, scale):
                return extent, scale
    for extent in extents[alike:]:
        for scale in scales:
            if extent is not None and fits(extent, scale):
                return extent, scale
    closest = extents[-1]
    for scale in SMALLER_SCALES:
        if closest is not None and scale > scales[-1] and fits(closest, scale):
            return closest, scale
    return closest, scales[-1]


def _storey_at(connection: ArchicadConnection, level_m: float) -> int | None:
    """The storey whose level is nearest a height, for a fill to live on.

    Ground is not on a storey in any real sense, but a 2D fill has to be: an
    Archicad Fill belongs to one, and a plan of any other shows nothing.
    """
    try:
        stories = connection.run_tapir("GetStories", {})
    except ArchicadError:
        return None
    rows = stories.get("stories") if isinstance(stories, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    best = min(
        (row for row in rows if isinstance(row, dict) and "level" in row),
        key=lambda row: abs(float(row["level"]) - level_m),
        default=None,
    )
    return int(best["index"]) if best is not None and "index" in best else None


def report_area_bands(
    connection: ArchicadConnection,
    result: PipelineResult,
    *,
    match: ApartmentMatch,
    layer_prefix: str,
    bands: bool,
    hours: float | None,
    csv_out: Path | None = None,
    sheets: bool = False,
    master_layout: str | None = None,
    also_hide: Sequence[str] = (),
    storeys: Sequence[int] = (),
    zoom: tuple[float, float, float, float] | None = None,
    folder: str = "",
    instant_subset: str = "",
    analysis_subset: str = "",
    layout_after: str = AT_END,
    paper: PaperSink | None = None,
    base_combination: str = "",
) -> bool:
    """The whole-day area figures: printed, drawn, and written out.

    Two tables, inside and outside, because the ADG asks separately about the
    living room and the private open space and a single figure over both
    answers neither. The bands are the ones the reference study uses.
    """
    series = result.instants
    if series is None or series.floor_minutes is None or series.floor_positions is None:
        typer.secho(
            "  no floor patch was computed, so there are no areas to band. Pass --patch-grid.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    samples = result.scene.floor_samples
    if samples is None:
        return True
    outside = (
        series.floor_is_open_space
        if series.floor_is_open_space is not None
        else np.zeros(len(series.floor_minutes), dtype=bool)
    )

    # Totalled at the minimum the run was assessed against, not at the 2 hours
    # the banding defaults to: on a site held to 3, a table headed ">2hrs"
    # beside apartments failing at 3 is two answers to one question.
    minimum = result.assessment.minimum_minutes
    tables = {
        "inside (rooms)": band_by_area(
            samples, series.floor_minutes, threshold_minutes=minimum, mask=~outside
        ),
        "outside (open space)": band_by_area(
            samples, series.floor_minutes, threshold_minutes=minimum, mask=outside
        ),
    }
    for where, table in tables.items():
        typer.secho(f"  {where}: {table.total_area_m2:.1f} m2 of floor", bold=True)
        for band in table.bands:
            typer.echo(f"    {band.label:<9} {band.area_m2:9.2f} m2   {band.share:6.2%}")
        typer.echo(f"    {table.summary()}")

    if csv_out:
        destination = csv_out.with_name(f"{csv_out.stem}-areas.csv")
        _write_area_csv(destination, tables)
        typer.echo(f"  wrote {destination}")

    styles = resolve_bands(connection, None)
    extents = {
        apartment: element.mesh.vertices
        for apartment in match.by_apartment
        if (element := result.model.by_id(apartment)) is not None
    }
    shared: dict[str, Any] = {
        "positions": series.floor_positions,
        "parent_ids": series.floor_parent_ids,
        "spacing_m": series.floor_spacing_m,
        "zone_by_apartment": match.by_apartment,
        "zones": read_zones(connection),
        "export_extents": extents,
        "paper": paper,
    }

    problem = False
    made: list[tuple[str, str]] = []
    sheet_tables: dict[str, Sequence[TableRow]] = {}
    sheet_titles: dict[str, str] = {}
    if bands:
        whole = band_by_area(samples, series.floor_minutes, threshold_minutes=minimum)
        # The same figures the console prints, on the sheet where a reader
        # looks for them rather than in a terminal nobody keeps.
        sheet_tables["Bands"] = (
            _table_rows("all floor", whole, styles)
            if paper is not None
            else [
                row for where, table in tables.items() for row in _table_rows(where, table, styles)
            ]
        )
        sheet_titles["Bands"] = (
            f"Direct sun on the floor, {result.assessment_date:%d %B}, hours by area"
        )
        groups = [
            CellGroup(
                label=band.label,
                mask=_band_mask(series.floor_minutes, band.lower_minutes, band.upper_minutes),
                style=style,
                area_m2=band.area_m2,
                share=band.share,
            )
            for band, style in zip(whole.bands, styles, strict=False)
        ]
        drawn = _draw_groups(
            connection,
            groups,
            shared,
            layer_name=f"{layer_prefix} Bands",
            title=f"Direct sun on the floor, {result.assessment_date:%d %b}",
        )
        problem |= drawn is None or not drawn.complete
        if drawn is not None:
            made.append(("Bands", f"{layer_prefix} Bands"))

    if hours:
        minimum = hours * 60.0
        achieved = series.floor_minutes >= minimum
        area = float(samples.areas[achieved].sum())
        total = float(samples.areas.sum())
        typer.secho(
            f"  {area:.1f} m2 of {total:.1f} receives at least {hours:g} hours "
            f"({area / total if total else 0:.1%})",
            bold=True,
        )
        groups = [
            CellGroup(
                label=f"{hours:g} hrs or more",
                mask=achieved,
                style=styles[-1],
                area_m2=area,
                share=area / total if total else 0.0,
            ),
            CellGroup(
                label=f"under {hours:g} hrs",
                mask=~achieved,
                style=styles[0],
                area_m2=total - area,
                share=(total - area) / total if total else 0.0,
            ),
        ]
        sheet_tables[f"{hours:g}h"] = [
            TableRow(
                f"{hours:g} hrs or more",
                area,
                area / total if total else 0.0,
                fill_pen=styles[-1].fill_pen,
                rgb=styles[-1].colour,
            ),
            TableRow(
                f"under {hours:g} hrs",
                total - area,
                (total - area) / total if total else 0.0,
                fill_pen=styles[0].fill_pen,
                rgb=styles[0].colour,
            ),
            TableRow("all floor", total, 1.0),
        ]
        sheet_titles[f"{hours:g}h"] = (
            f"Floor receiving {hours:g} hours or more, {result.assessment_date:%d %B}"
        )
        drawn = _draw_groups(
            connection,
            groups,
            shared,
            layer_name=f"{layer_prefix} {hours:g}h",
            title=f"Floor receiving {hours:g} hours or more, {result.assessment_date:%d %b}",
        )
        problem |= drawn is None or not drawn.complete
        if drawn is not None:
            made.append((f"{hours:g}h", f"{layer_prefix} {hours:g}h"))

    if sheets and made:
        _sheet_per_instant(
            connection,
            labels=[label for label, _ in made],
            layers=[layer for _, layer in made],
            storeys=storeys,
            layer_prefix=layer_prefix,
            master_layout=master_layout,
            zoom=zoom,
            tables=sheet_tables,
            titles=sheet_titles,
            # Coarser than the instant sheets: these carry a legend beside the
            # plan, so the tile is wider and six of them will not fit an A1 at
            # 1:200.
            scale=300.0,
            folder=folder,
            also_hide=also_hide,
            instant_subset=instant_subset,
            analysis_subset=analysis_subset,
            layout_after=layout_after,
            paper=paper,
            base_combination=base_combination,
        )
    return problem


def _table_rows(where: str, table: Any, styles: Sequence[BandStyle]) -> list[TableRow]:
    """One surface's figures as table lines: a heading, the bands, the roll-up."""
    rows = [TableRow(where.upper(), table.total_area_m2, 1.0)]
    for band, style in zip(table.bands, styles, strict=False):
        rows.append(
            TableRow(
                band.label, band.area_m2, band.share, fill_pen=style.fill_pen, rgb=style.colour
            )
        )
    hours = table.threshold_minutes / 60.0
    rows.append(
        TableRow(
            f">{hours:g}hrs",
            table.at_or_above_threshold_m2,
            table.at_or_above_threshold_share,
        )
    )
    return rows


def _band_mask(minutes: Any, lower: float, upper: float | None) -> Any:
    """Cells whose duration falls in one band, half-open above an exact zero.

    upper is None on the open-ended top band, which is the one that has to
    catch everything above its floor rather than nothing.

    The no-sun band is recognised by an upper bound at or below the zero
    tolerance, not by an exact zero. ``band_by_area`` describes that band with
    an upper bound of 0 and ``BandStyle`` describes it with 1e-9, and reading
    only the first spelling silently produces an empty band: on the reference
    facade that hid 5,885 m2 of wall that never sees the sun -- the majority
    of the elevation -- while every other band looked right.
    """
    if upper is not None and upper <= ZERO_TOLERANCE_MINUTES:
        return minutes <= ZERO_TOLERANCE_MINUTES
    above = (minutes > ZERO_TOLERANCE_MINUTES) & (minutes >= lower)
    return above if upper is None else above & (minutes < upper)


def _draw_groups(
    connection: ArchicadConnection,
    groups: Sequence[CellGroup],
    shared: dict[str, Any],
    *,
    layer_name: str,
    title: str,
) -> PenetrationReport | None:
    """One banded plan of the floor. ``None`` if nothing reached the layer."""
    try:
        drawn = draw_cell_groups(
            connection, groups=groups, layer_name=layer_name, title=title, **shared
        )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        return None
    typer.echo(drawn.describe())
    return drawn


def _write_area_csv(destination: Path, tables: dict[str, Any]) -> None:
    """One row per band per surface, so the figures can be checked outside."""
    import csv as _csv

    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = _csv.writer(handle)
        writer.writerow(["surface", "band", "area_m2", "share"])
        for where, table in tables.items():
            for band in table.bands:
                writer.writerow([where, band.label, f"{band.area_m2:.3f}", f"{band.share:.5f}"])
            writer.writerow([where, "total", f"{table.total_area_m2:.3f}", "1.0"])


def instant_key(result: PipelineResult, instant: int, label: str) -> list[TableRow]:
    """The key for one moment's sheet: what the colour means, and how much.

    A band table would be meaningless here -- a single instant has no bands --
    but a sheet with a coloured patch and nothing saying what it is, or how
    much floor it covers, leaves the reader to guess at both.
    """
    series = result.instants
    samples = result.scene.floor_samples
    if series is None or samples is None or series.floor_sunlit is None:
        return []

    outside = (
        series.floor_is_open_space
        if series.floor_is_open_space is not None
        else np.zeros(len(samples.areas), dtype=bool)
    )
    lit = series.floor_sunlit[:, instant]
    rows: list[TableRow] = []
    for where, mask in (("rooms", ~outside), ("open space", outside)):
        total = float(samples.areas[mask].sum())
        area = float(samples.areas[mask & lit].sum())
        rows.append(
            TableRow(
                where,
                area,
                area / total if total else 0.0,
                fill_pen=PATCH_STYLE.fill_pen,
                rgb=PATCH_STYLE.colour,
            )
        )
    whole = float(samples.areas.sum())
    everything = float(samples.areas[lit].sum())
    rows.append(TableRow("all floor", everything, everything / whole if whole else 0.0))
    return rows


def annotation_for(result: PipelineResult, instant: int) -> dict[str, list[str]]:
    """The text block against each apartment, in the reference drawing's form.

    Three lines: how much of the dwelling floor is in sun at this instant, how
    much of its private open space is, and the day's verdict.

    The first line is deliberately *not* called "Living". The office's own
    drawing says Living because its model has a living-room zone to measure;
    this one has a Zone per dwelling and rooms that are only label objects, so
    the honest figure is the whole floor of the flat. Printing that under the
    other name would overstate the room the ADG actually asks about.
    """
    series = result.instants
    if series is None:
        return {}
    verdicts = {a.apartment_id: a.meets_minimum for a in result.assessment.apartments}
    areas = series.lit_areas_at(instant)

    blocks: dict[str, list[str]] = {}
    for apartment, verdict in verdicts.items():
        room, open_space = areas.get(apartment, (0.0, 0.0))
        blocks[apartment] = [
            f"Sunlit floor {room:.2f} m\u00b2",
            f"P.O.S. {open_space:.2f} m\u00b2",
            "Achieved" if verdict else "Not Achieved",
        ]
    return blocks


def report_penetration(
    connection: ArchicadConnection,
    result: PipelineResult,
    *,
    wanted: Sequence[str],
    match: ApartmentMatch,
    layer_prefix: str,
    sheets: bool,
    master_layout: str | None,
    folder: str = "",
    also_hide: Sequence[str] = (),
    instant_subset: str = "",
    analysis_subset: str = "",
    layout_after: str = AT_END,
    sheets_mode: str = "each",
    paper: PaperSink | None = None,
    base_combination: str = "",
) -> bool:
    """Draw the study diagram -- on the sheets with ``paper``, else on the
    floor plan. True if anything is wrong."""
    series = result.instants
    if series is None or series.floor_sunlit is None or series.floor_positions is None:
        typer.secho(
            "  no floor patch was computed, so there is nothing to draw. Pass --patch-grid.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    clock = [f"{stamp:%H:%M}" for stamp in series.times]
    chosen: list[PlanInstant] = []
    missing: list[str] = []
    for asked in wanted:
        tidy = asked.strip()
        if tidy in clock:
            index = clock.index(tidy)
            # One instant, so the predicate is bound to its own column and
            # handed over as a question about points alone.
            ask = _floor_lit_at(series, [index])
            here: Callable[[np.ndarray], np.ndarray] | None = None
            if ask is not None:
                bound = ask

                def here(points: np.ndarray, _ask: Any = bound) -> np.ndarray:
                    return np.asarray(_ask(points, 0), dtype=bool)

            chosen.append(PlanInstant(label=tidy, lit=series.floor_sunlit[:, index], lit_at=here))
        else:
            missing.append(tidy)

    if missing:
        typer.secho(
            f"  no instant at {', '.join(missing)}. The run holds "
            f"{clock[0]} to {clock[-1]} every "
            f"{result.ruleset.assessment.timestep_minutes} minutes.",
            fg=typer.colors.RED,
            err=True,
        )
        return True

    try:
        drawn = draw_penetration(
            connection,
            instants=chosen,
            positions=series.floor_positions,
            parent_ids=series.floor_parent_ids,
            spacing_m=series.floor_spacing_m,
            zone_by_apartment=match.by_apartment,
            zones=read_zones(connection),
            # The dwelling's own extent, not its floor cells: those include
            # the balcony and pull the centre off by a different amount for
            # every flat. See penetration.fit_to_plan.
            export_extents={
                apartment: element.mesh.vertices
                for apartment in match.by_apartment
                if (element := result.model.by_id(apartment)) is not None
            },
            annotations=annotation_for(result, clock.index(chosen[0].label)),
            layer_prefix=layer_prefix,
            # Stated by both sides rather than fitted from the pairs: the
            # export says where north is through IfcSite and the project
            # through its georeferencing, and the angle between those two
            # answers is the angle between the frames. Fitting it from the
            # apartments would be fitting to points that carry the very error
            # it exists to remove.
            turn_deg=_frame_turn(connection, result),
            paper=paper,
        )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        return True

    typer.echo(drawn.describe())
    if sheets:
        clock = [f"{stamp:%H:%M}" for stamp in series.times]
        _sheet_per_instant(
            connection,
            labels=[instant.label for instant in chosen],
            storeys=drawn.storeys,
            layer_prefix=layer_prefix,
            master_layout=master_layout,
            zoom=assessed_extent(read_zones(connection), match, margin_m=10.0),
            tables={
                instant.label: instant_key(result, clock.index(instant.label), instant.label)
                for instant in chosen
            },
            also_hide=also_hide,
            titles={
                instant.label: (
                    f"Direct sun on the floor at {instant.label}, {result.assessment_date:%d %B}"
                )
                for instant in chosen
            },
            folder=folder,
            instant_subset=instant_subset,
            analysis_subset=analysis_subset,
            layout_after=layout_after,
            sheets=sheets_mode,
            paper=paper,
            base_combination=base_combination,
        )
    return not drawn.complete


def assessed_extent(
    zones: Sequence[ArchicadZone], match: ApartmentMatch, margin_m: float = 8.0
) -> tuple[float, float, float, float] | None:
    """The plan extent of the apartments being assessed, with a margin.

    Pinned onto every view this makes, because a view inherits whatever the
    storey was last zoomed to -- so a drawing taken from it crops the building
    wherever somebody happened to leave the screen, and the sheet quietly
    shows half a plan.
    """
    wanted = set(match.by_apartment.values())
    outlines = [zone.outline for zone in zones if zone.guid in wanted and zone.outline]
    if not outlines:
        return None
    points = [point for outline in outlines for point in outline]
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return (
        min(xs) - margin_m,
        min(ys) - margin_m,
        max(xs) + margin_m,
        max(ys) + margin_m,
    )


def _save_or_read(
    connection: ArchicadConnection, layouts: Sequence[str], *, drawings: bool = True
) -> None:
    """Save, or carry on where Archicad reads the new layouts without one.

    Older Archicads describe a layout only once it has been saved (D39), and
    a copy in demo mode never saves. Archicad 30 was seen to read one that was
    not (Campsie, 1 January 2027), so a refused save is raised only if the
    layouts cannot be read either. ``drawings`` off is for a sheet of text,
    which has none to measure.
    """
    try:
        save_project(connection)
        return
    except ArchicadError as refused:
        for layout in layouts:
            try:
                readable = bool(measure_drawings(connection, layout)) or not drawings
            except ArchicadError:
                readable = False
            if not readable:
                raise refused from None
        typer.secho(
            f"  Archicad would not save ({refused}), and reads the new sheets without it, "
            "so they are finished here. They are only in the open project until it is saved.",
            fg=typer.colors.YELLOW,
            err=True,
        )


def _sheet_table(
    labels: Sequence[str],
    tables: dict[str, Sequence[TableRow]] | None,
    titles: dict[str, str] | None,
    every_sheet_table: Sequence[TableRow] | None,
    every_sheet_title: str,
    name: str,
) -> tuple[Sequence[TableRow] | None, str]:
    """The figures table for one sheet, and its title.

    One instant on the sheet: its own table and title. Several: their tables
    stacked, each under a heading that names its instant, titled for the
    sheet. ``every_sheet_table`` overrides both, being the whole day.
    """
    if every_sheet_table:
        return every_sheet_table, every_sheet_title or name
    by_label = tables or {}
    named = titles or {}
    if len(labels) == 1:
        return by_label.get(labels[0]), every_sheet_title or named.get(labels[0], labels[0])
    stacked: list[TableRow] = []
    for label in labels:
        rows = by_label.get(label)
        if rows:
            stacked.append(TableRow(named.get(label, label), 0.0, 0.0, heading=True))
            stacked.extend(rows)
    return (stacked or None), every_sheet_title or name


def _storey_label(item: NavigatorItem | None, storey: int) -> str:
    """What a per-storey sheet is called.

    The storey's own name where the Project Map has one, because that is what
    the practice calls that level and what a reader looking for it will look
    for. The index is the fallback, and it is a poor one -- an index is an
    Archicad implementation detail that matches no label on any other drawing
    -- so it is used only when the storey cannot say.
    """
    name = (item.name if item is not None else "").strip()
    return name or f"Level {storey}"


def _sheet_per_instant(
    connection: ArchicadConnection,
    *,
    labels: Sequence[str],
    storeys: Sequence[int],
    layer_prefix: str,
    master_layout: str | None,
    zoom: tuple[float, float, float, float] | None = None,
    scale: float = DEFAULT_LAYOUT_SCALE,
    layers: Sequence[str] | None = None,
    tables: dict[str, Sequence[TableRow]] | None = None,
    titles: dict[str, str] | None = None,
    table_beside: bool = False,
    table_height_mm: float = 2.2,
    table_inset_m: float = 0.0,
    base_combination: str = "",
    folder: str = "",
    also_hide: Sequence[str] = (),
    instant_subset: str = "",
    analysis_subset: str = "",
    layout_after: str = AT_END,
    per_storey: bool = False,
    every_sheet_table: Sequence[TableRow] | None = None,
    every_sheet_title: str = "",
    sheets: str = "each",
    paper: PaperSink | None = None,
    schedule: ScheduleView | None = None,
) -> None:
    """A layer combination, a set of views and the Layouts ``sheets`` says.

    ``paper`` holds the study when it was kept off the floor plan. The views
    are then of the plan alone -- one combination for all of them, with every
    layer of this tool's switched off -- and each sheet has its drawings
    pinned by their origin and the study drawn over them on the layout. No
    save is asked for on that route, because nothing on it reads a drawing
    back. See ``sheets.lay_study_on_sheet``.

    ``sheets`` deals the instants onto layouts -- all on one, split in two on
    one grid, or one each (the default here, which is what the study sheets
    were before there was a choice). With ``per_storey`` it deals each
    storey's hours the same way.

    ``schedule`` goes on every sheet in place of the drawn table: by its top
    left corner, in the column beside the title block, which the plans are
    then dealt clear of. Placed with the plans, before the save, so a
    Teamwork project that will not save still gets it. Not on paper, where
    the study is drawn on the sheet and there are no fills for it to list.

    ``folder`` and the clearing out of the last run both belong to the *run*,
    not to this call: a study makes two sets of sheets and each of them
    calling ``remove_previous`` would delete what the other had just made,
    while each choosing its own folder scattered one run's views across two.


    Without the combination the sheet shows the plan and none of the study: a
    Drawing inherits its View's layer combination, and the layer this tool
    just made is hidden in every combination the project already had. That is
    the whole reason this exists rather than reusing the storey views.
    """
    # One layer per label by default -- the instants -- or an explicit list,
    # which is how the whole-day sheets get theirs.
    every = list(layers) if layers else [f"{layer_prefix} {label}" for label in labels]
    # And every *other* layer this tool owns, whether or not this call knows
    # about it: a combination that names only its own group leaves the rest
    # showing, which put the 2-hour and banded plans on top of the 09:00 sheet.
    mine_all = set(tool_layers(connection, layer_prefix)) | set(every)
    # Plus whatever the run asked to be switched off -- the project's own
    # annotation layers, which are not this tool's to own but do clutter a
    # study drawing. Named per run rather than guessed at: what counts as
    # noise on a sun study is a decision about the drawing, not about the
    # layer's name.
    extra_hidden = sorted(set(also_hide))
    # A fresh, numbered folder each run: neither a view nor a folder can be
    # deleted through the API, so reusing one would mix this run's views with
    # the last run's inside it.
    # Cleaning is once per *run*, not once per call: a second call clearing up
    # again would delete the sheets the first one had just made, which is
    # exactly what happened when the whole-day sheets were added beside the
    # instants.
    finished: list[tuple[str, str, list[str], int]] = []
    sheet_views: dict[str, list[StoreyView]] = {}
    if not labels:
        typer.secho(
            "  nothing was drawn, so there are no sheets to make",
            fg=typer.colors.YELLOW,
            err=True,
        )
        return
    items = {item.storey_index: item for item in project_map(connection)}
    wanted = [items[storey] for storey in storeys if storey in items]
    if not wanted:
        typer.secho("  no Project Map storey to make a view of", fg=typer.colors.YELLOW)
        return

    # The views first, all of them, before any layout is made. Which sheet a
    # view belongs on is a separate question from which combination it needs,
    # and keeping them apart is what lets the same views be grouped either by
    # instant or by storey.
    made_views: dict[str, list[StoreyView]] = {}
    for label, mine in zip(labels, every, strict=True):
        try:
            combination = ensure_layer_combination(
                connection,
                naming.named("Sun Study Plan" if paper is not None else f"Sun Study {label}"),
                show=[] if paper is not None else [mine],
                hide=[*sorted(mine_all - ({mine} if paper is None else set())), *extra_hidden],
                base=base_combination,
            )
            made_views[label] = views_for_storeys(
                connection,
                wanted,
                combination=combination,
                suffix=label,
                drawing_scale=scale,
                zoom=zoom,
                folder=folder,
            )
            typer.echo(f"  {label}: views pinned to layer combination {combination!r}")
        except ArchicadError as error:
            typer.secho(f"  {label}: {error}", fg=typer.colors.RED, err=True)
            continue

    # A sheet per storey carrying every instant, or a sheet per instant
    # carrying every storey. The office's own COS drawing is the first: seven
    # hours tiled three across on one A1, so a reader compares nine in the
    # morning with three in the afternoon by moving their eyes rather than by
    # finding another sheet. Seven sheets of one drawing each is the same
    # information and nobody reads it.
    # Then dealt onto sheets: a set per storey or one set for the run, each
    # set's instants chunked as ``sheets`` says, every sheet of a set laid
    # out on the fullest sheet's grid.
    mode = parse_sheet_mode(sheets)
    sets: list[tuple[str, list[tuple[str, list[StoreyView]]]]]
    if per_storey:
        by_storey: dict[int, list[tuple[str, list[StoreyView]]]] = {}
        for label, views in made_views.items():
            for view in views:
                by_storey.setdefault(view.storey_index, []).append((label, [view]))
        sets = [
            (_storey_label(items.get(storey), storey), units)
            for storey, units in sorted(by_storey.items())
        ]
    else:
        sets = [("", list(made_views.items()))]

    grouped: list[tuple[str, list[str], list[StoreyView], int]] = []
    for prefix, units in sets:
        chunks = sheet_chunks(len(units), mode)
        per_unit = max((len(views) for _, views in units), default=1)
        cells = cells_for(chunks) * per_unit
        for start, stop in chunks:
            chunk_labels = [label for label, _ in units[start:stop]]
            chunk_views = [view for _, views in units[start:stop] for view in views]
            if prefix and len(chunks) == 1:
                name = prefix
            else:
                name = f"{prefix} {sheet_title(chunk_labels)}".strip()
            grouped.append((name, chunk_labels, chunk_views, cells))

    if paper is not None:
        schedule = None
    #: The sheets the schedule went onto, which take no drawn table.
    scheduled: set[str] = set()
    for name, chunk_labels, views, cells in grouped:
        try:
            if table_beside:
                # The communal sheets, which ``remove_previous`` misses: it was
                # given the layers' group, and a sheet is named without it. A
                # sheet kept from a run at another scale showed the new plan
                # through the old plan's frame, under the old table.
                site_drawing._remove_layout(connection, naming.named(f"Sun Study {name}"))
            placed = layout_from_views(
                connection,
                [(view.navigator_id, view.name) for view in views],
                layout_name=naming.named(f"Sun Study {name}"),
                scale=scale,
                master_layout=master_layout,
                cells=cells,
                keep_clear_mm=KEEP_CLEAR_MM if schedule is not None else 0.0,
            )
        except ArchicadError as error:
            typer.secho(f"  {name}: {error}", fg=typer.colors.RED, err=True)
            continue
        typer.echo(f"  {name}: {placed.describe().splitlines()[0]}")
        finished.append((name, placed.database_id, chunk_labels, cells))
        sheet_views[name] = list(views)
        if schedule is not None and placed.sheet is not None:
            try:
                place_schedule(connection, placed.database_id, schedule, legend_place(placed.sheet))
            except ArchicadError as error:
                typer.secho(
                    f"    {name}: {error}; the drawn table goes on instead",
                    fg=typer.colors.YELLOW,
                    err=True,
                )
            else:
                scheduled.add(name)
                typer.echo(f"    {name}: schedule {schedule.name!r} placed beside the plans")

    if not finished:
        return

    if paper is not None:
        layer_of = dict(zip(labels, every, strict=True))
        label_of = {view.name: label for label, views in made_views.items() for view in views}
        for name, database_id, chunk_labels, cells in finished:
            try:
                if zoom is None:
                    raise ArchicadError(
                        "the study cannot be laid over the plan without the extent the "
                        "plans show: there is nothing to size the drawings to"
                    )
                sheet, _ = layout_sheet(connection, database_id)
                laid, placements = lay_study_on_sheet(
                    connection,
                    database_id,
                    sheet,
                    drawings=[
                        (view.name, paper.take(layer_of[label_of[view.name]], view.storey_index))
                        for view in sheet_views.get(name, [])
                    ],
                    zoom=zoom,
                    scale=scale,
                    cells=cells,
                )
                rows, title = _sheet_table(
                    chunk_labels, tables, titles, every_sheet_table, every_sheet_title, name
                )
                drawn = (
                    draw_table(
                        connection,
                        database_id,
                        title=title,
                        rows=rows,
                        beside=table_beside,
                        # Read from across a desk rather than from the screen
                        # it was checked on: 2.2 mm is the smallest line on the
                        # practice's own sheets, and a key is not small print.
                        height_mm=max(table_height_mm, 2.5),
                        placements=placements,
                        at=legend_beside(
                            sheet,
                            [(p.x_min, p.y_min, p.x_max, p.y_max) for p in placements],
                            inset_m=table_inset_m,
                        ),
                        width_m=LEGEND_COLUMN_MM / 1000.0,
                    )
                    if rows
                    else 0
                )
            except ArchicadError as error:
                typer.secho(f"  {name}: {error}", fg=typer.colors.RED, err=True)
                continue
            typer.echo(
                f"    {name}: {laid.describe()}"
                + (f", table of {drawn} rows on the sheet" if drawn else "")
            )
    else:
        # Saving is what makes a layout readable, and everything below reads it:
        # a drawing's angle and size are only knowable once it exists. See D39.
        #
        # Archicad 30 reads one unsaved, so a demo copy, which never saves, is
        # finished there all the same: ``_save_or_read`` tries before giving up.
        #
        # A project that refuses both therefore has no readable sheets -- but
        # it does have the fills, which are already in the model, and it has
        # whatever was written to disk before this. So this says what is missing
        # and returns, rather than throwing the run away at its last step.
        try:
            _save_or_read(connection, [database_id for _, database_id, _, _ in finished])
        except ArchicadError as error:
            typer.secho(
                "  the layouts are made and the fills are drawn, but Archicad "
                f"would not save: {error}",
                fg=typer.colors.RED,
                err=True,
            )
            typer.secho(
                "  Their drawings cannot be straightened or given their tables "
                "until it does, because a Drawing's size is only readable once "
                "the layout has been saved. Save in Archicad and re-run.",
                fg=typer.colors.YELLOW,
                err=True,
            )
            # Back to a floor plan before leaving, as the ordinary way out does.
            # Placing the drawings left a layout in front, and every read after
            # this is scoped to the current database: on Kogarah, 21 September
            # 2026, a refused save returned from here and the banded plan that
            # followed read no Zones at all -- "0 apartments could be paired" --
            # so one refusal by Archicad cost a drawing that never needed the save.
            with contextlib.suppress(ArchicadError):
                ensure_model_database(connection)
            return
        for label, database_id, chunk_labels, cells in finished:
            try:
                sheet, _ = layout_sheet(connection, database_id)
                page = sheet
                leave: tuple[str, ...] = ()
                if table_beside or label in scheduled:
                    # Dealt clear of the column the figures go in. A table put
                    # wherever the plans happened to end ran off the paper.
                    sheet = replace(
                        sheet,
                        right_mm=sheet.right_mm + KEEP_CLEAR_MM,
                        bottom_mm=sheet.foot_mm,
                    )
                if label in scheduled and schedule is not None:
                    # And the schedule left where it was put, at its own size.
                    leave = (schedule.name,)
                pass_over = straighten_and_tile(
                    connection, database_id, sheet, cells=cells, leave=leave
                )
                # ``every_sheet_table`` wins where it is given: a per-storey sheet
                # is not one instant, so there is no per-label table to look up --
                # what belongs on it is the whole day, the same on each storey.
                # A sheet carrying several instants stacks their tables, each
                # under its own heading.
                rows, title = _sheet_table(
                    chunk_labels, tables, titles, every_sheet_table, every_sheet_title, label
                )
                drawn = (
                    draw_table(
                        connection,
                        database_id,
                        title=title,
                        rows=rows,
                        beside=table_beside,
                        height_mm=table_height_mm,
                        at=legend_beside(
                            page,
                            _frames_on(connection, database_id, leave),
                            inset_m=table_inset_m,
                        )
                        if table_beside
                        else None,
                        width_m=LEGEND_COLUMN_MM / 1000.0 if table_beside else None,
                    )
                    if rows and label not in scheduled
                    else 0
                )
            except ArchicadError as error:
                typer.secho(f"  {label}: {error}", fg=typer.colors.YELLOW, err=True)
                continue
            typer.echo(
                "    "
                + pass_over.describe()
                + (f", table of {drawn} rows on the sheet" if drawn else "")
            )

    # File the sheets where the practice keeps this kind of drawing, rather
    # than at the root of a book of 299 layouts. Split by what the sheet is:
    # a clock time is a shadow diagram, everything else -- the banded plan,
    # the two-hour plan, the facade -- is an ADG diagram.
    def is_instant(labels: Sequence[str]) -> bool:
        return any(_CLOCK.fullmatch(label) for label in labels)

    for subset, chosen in (
        (instant_subset, [name for name, _, labels, _ in finished if is_instant(labels)]),
        (
            analysis_subset,
            [name for name, _, labels, _ in finished if not is_instant(labels)],
        ),
    ):
        if not subset or not chosen:
            continue
        try:
            filed = file_under_subset(
                connection,
                [naming.named(f"Sun Study {label}") for label in chosen],
                subset,
                after=layout_after,
            )
        except ArchicadError as error:
            typer.secho(f"  {error}", fg=typer.colors.YELLOW, err=True)
            continue
        typer.secho(
            filed.describe(),
            fg=typer.colors.YELLOW if filed.refused else None,
        )

    ensure_model_database(connection)
    # Guarded like the save above it, and for a stronger reason: by here the
    # work is finished -- the fills are in the model, the sheets are made,
    # straightened, tabled and filed -- and nothing further depends on the
    # file reaching disk. A project that refuses at this point (a dialog open
    # in Archicad, a locked or networked .pln) once took the whole study down
    # with it at its last statement, losing the steps that came after this
    # one. It is worth saying loudly and worth continuing past.
    try:
        save_project(connection)
    except ArchicadError as error:
        typer.secho(
            f"  the sheets are finished, but Archicad would not save: {error}",
            fg=typer.colors.RED,
            err=True,
        )
        typer.secho(
            "  Nothing is lost: the fills, the layouts and their drawings are "
            "all in the open project. Save it in Archicad to keep them.",
            fg=typer.colors.YELLOW,
            err=True,
        )


def statistics_rows(result: PipelineResult) -> list[tuple[str, str]]:
    """The numbers a statistics sheet carries, as label-and-value lines.

    Separated from the drawing so the interesting part -- deciding what is
    worth quoting -- is testable without an Archicad.

    The settings sit beside the results on purpose. A share of apartments
    means nothing without the threshold it was measured against, the date it
    was measured on and which zones were counted, and a sheet that gives the
    answer without them invites somebody to quote it as though it were the
    consultant's.
    """
    found = result.assessment
    counted = [flat for flat in found.apartments if flat.counted]
    living = sorted(flat.living_room_minutes for flat in counted)
    outside = sorted(
        flat.open_space_minutes for flat in counted if flat.open_space_minutes is not None
    )

    def span(minutes: Sequence[float]) -> str:
        if not minutes:
            return "none"
        middle = minutes[len(minutes) // 2]
        return f"{minutes[0]:.0f} - {minutes[-1]:.0f} min   (median {middle:.0f})"

    verdict = "COMPLIES" if found.complies else "DOES NOT COMPLY"
    return [
        ("Assessed on", f"{result.assessment_date:%d %B %Y}"),
        ("Ruleset", found.ruleset_identifier),
        ("Area", f"{found.area_label}"),
        ("Minimum per apartment", f"{found.minimum_minutes:.0f} min"),
        ("Target share", f"{found.required_share:.0%} of apartments"),
        ("No-sunlight cap", f"{found.maximum_no_sunlight_share:.0%} of apartments"),
        ("", ""),
        ("Apartments assessed", f"{found.counted_total}"),
        ("Meeting the minimum", f"{found.meeting_minimum}  ({found.compliant_share:.1%})"),
        ("Receiving no sunlight", f"{found.with_no_sunlight}  ({found.no_sunlight_share:.1%})"),
        ("", ""),
        ("Living room, range", span(living)),
        ("Private open space, range", span(outside)),
        ("Apartments without open space", f"{len(counted) - len(outside)}"),
        ("", ""),
        ("Result", f"{verdict}"),
        ("", ""),
        (STATUS, ""),
        (f"{PRODUCT} {__version__} by {AUTHOR}", ""),
    ]


def report_statistics(
    connection: ArchicadConnection,
    result: PipelineResult,
    *,
    master_layout: str | None,
    sheet_name: str,
    subset: str = "",
    layout_after: str = AT_END,
) -> None:
    """Put the study's numbers on a sheet of their own.

    Reused by name like every other layout this tool makes, so a rerun
    rewrites the sheet somebody has already placed in a set rather than
    leaving a second one beside it.
    """
    # No drawings on this sheet, so no scale to honour: a summary is text.
    master = choose_master(master_layouts(connection), master_layout)
    database = _layout_named(connection, sheet_name)
    if database is None:
        database = _create_layout(connection, sheet_name, master)
        _save_or_read(connection, [database], drawings=False)

    rows = statistics_rows(result)
    written = draw_statistics(connection, database, title="Solar access -- summary", rows=rows)
    typer.echo(f"  statistics sheet {sheet_name!r}: {written} lines on master {master.name!r}")

    if subset:
        try:
            typer.echo(
                file_under_subset(connection, [sheet_name], subset, after=layout_after).describe()
            )
        except ArchicadError as error:
            typer.secho(f"  {error}", fg=typer.colors.YELLOW, err=True)
    ensure_model_database(connection)
    # As in ``_sheet_per_instant``: the sheet is written by now, so a refused
    # save is worth reporting and not worth raising over.
    try:
        save_project(connection)
    except ArchicadError as error:
        typer.secho(
            f"  the statistics sheet is written, but Archicad would not save: {error}",
            fg=typer.colors.RED,
            err=True,
        )


def storey_rows(result: PipelineResult) -> list[PatchRow]:
    """Split the floor cells by storey, lowest first.

    A worksheet has no storeys of its own, so without this every level of the
    building is drawn at its own coordinates and lands on top of the others --
    one tile showing a composite of the whole tower, which is a plan of
    nothing. The storey comes off the ``IfcSpace`` each cell belongs to, which
    is the export's own answer rather than one inferred from height.
    """
    series = result.instants
    if series is None or series.floor_positions is None:
        return []

    parents = np.array(series.floor_parent_ids)
    # Grouped by the floor's own elevation, not by the storey the export
    # names: on the reference project every IfcSpace comes through with no
    # storey at all, and the whole tower then draws as one composite tile. The
    # geometry always knows what level it is on.
    level_of: dict[str, float] = {}
    named: dict[float, str] = {}
    for apartment in dict.fromkeys(series.floor_parent_ids):
        cells = series.floor_positions[parents == apartment]
        if not len(cells):
            continue
        level = round(float(cells[:, 2].min()), 1)
        level_of[apartment] = level
        element = result.model.by_id(apartment)
        storey = element.storey if element is not None else None
        if storey:
            named.setdefault(level, storey)

    rows: list[PatchRow] = []
    for level in sorted(set(level_of.values()), reverse=True):
        mask = np.array([level_of.get(parent) == level for parent in series.floor_parent_ids])
        if mask.any():
            rows.append(PatchRow(label=named.get(level, f"RL {level:.1f}"), mask=mask))
    return rows


def series_styles(connection: ArchicadConnection) -> tuple[BandStyle, ...]:
    """The two fills of a patch tile, pointed at the project's own pens.

    Same rule as the band diagram, D27: the colour is the input and the pen is
    looked up, because a pen index means nothing outside the table it came
    from. Falls back to the built-in indices, loudly, when the table cannot be
    read -- a series drawn in the wrong two colours is still a readable
    drawing, which is not true of a banded one.
    """
    wanted = (FLOOR_STYLE, SUNLIT_STYLE)
    try:
        pens = pen_table(connection)
    except ArchicadError as error:
        typer.secho(
            f"  could not read the pen table ({error}); using default pen indices",
            fg=typer.colors.YELLOW,
        )
        return wanted

    styles, distances = match_pens(wanted, pens)
    for style in styles:
        gap = distances.get(style.label, 0.0)
        quality = "exact" if gap < 8 else ("close" if gap < 30 else "POOR MATCH")
        typer.echo(f"  {style.label:<7} rgb{style.rgb} -> pen {style.fill_pen:<4} {quality}")
    return styles


def report_write(connection: ArchicadConnection, written: WriteReport) -> None:
    """Print a write report, and chase down the cause of any refusals.

    ``APIERR_NOACCESSRIGHT`` names three possible causes and leaves the reader
    to work out which. The project can answer that, so it is asked rather than
    left as an exercise -- but only after a failure, because it costs calls.
    """
    # Yellow for a write that is whole but could not look at the Zones an
    # earlier run wrote to: nothing failed, and the schedule may still hold
    # figures that are not this run's.
    colour = (
        typer.colors.RED
        if not written.complete
        else typer.colors.YELLOW
        if written.earlier_unchecked
        else typer.colors.GREEN
    )
    typer.secho(written.describe(), fg=colour, bold=True)
    if not written.zones_refused:
        return
    diagnosis = diagnose_write_access(connection, written.zones_refused)
    detail = diagnosis.describe() if diagnosis is not None else ""
    if detail:
        typer.secho(detail, fg=typer.colors.YELLOW)


def _warn_if_alike(styles: tuple[BandStyle, ...], pens: Sequence[Pen]) -> tuple[BandStyle, ...]:
    """Say so when two bands will look the same on the plan.

    Distinct pen indices are not distinct colours. Matching guarantees the
    first; only this checks the second, and a boundary a reader cannot see is
    a diagram that answers the wrong question while looking finished.
    """
    for left, right in indistinguishable_bands(styles, pens):
        typer.secho(
            f"  '{left}' and '{right}' are on pens of near-identical colour and will "
            f"not be tellable apart on the plan. Override one with --pen 'label=index'.",
            fg=typer.colors.YELLOW,
        )
    return styles


def band_styles(overrides: list[str] | None) -> tuple[BandStyle, ...]:
    """The drawing bands, with any ``--pen label=index`` overrides applied.

    An override naming a band that does not exist is an error rather than a
    no-op. A silently ignored ``--pen '2-3 hours=42'`` -- note "hours", not
    "hrs" -- produces a diagram in the default colours that looks exactly like
    one in the requested colours, and the person who typed it has no reason to
    look twice.
    """
    if not overrides:
        return DEFAULT_BANDS

    known = {band.label: band for band in DEFAULT_BANDS}
    wanted: dict[str, int] = {}
    for entry in overrides:
        label, separator, value = entry.partition("=")
        label = label.strip()
        if not separator or label not in known:
            raise typer.BadParameter(
                f"--pen {entry!r} does not name a band. Expected 'label=index' with "
                f"one of: " + ", ".join(repr(name) for name in known)
            )
        try:
            wanted[label] = int(value)
        except ValueError as error:
            raise typer.BadParameter(f"--pen {entry!r} needs a whole-number pen index") from error

    return tuple(
        # A pen somebody chose is the answer: the fill takes it, not the band's colour.
        replace(band, fill_pen=wanted[band.label], exact=False) if band.label in wanted else band
        for band in DEFAULT_BANDS
    )


#: ``--see-through-glass``, said once for the three commands that measure sun,
#: so they cannot come to mean different things by it.
SEE_THROUGH_GLASS_HELP = (
    "Let sun through glass: every surface at least this transparent, in percent. "
    "30 takes all the glass in an office's surfaces, tinted and frosted too; 80 "
    "clear glass only. Glass balustrades, screens and canopies stop casting "
    "shade; windows, doors, skylights and curtain walls stay solid. Needs the "
    "add-on's own export, which says how transparent each surface is. Left "
    "out, all glass is solid."
)


def glass_percent(value: int | None) -> int | None:
    """``--see-through-glass`` checked: a percentage, or nothing."""
    if value is not None and not 1 <= value <= 100:
        raise typer.BadParameter("takes a percentage, 1 to 100", param_hint="--see-through-glass")
    return value


def scene_config(
    *,
    timezone: str,
    living_room: list[str] | None = None,
    livable_suffix: str | None = None,
    balcony: list[str] | None = None,
    apartment_zone_layer: list[str] | None = None,
    apartment_zone_name: list[str] | None = None,
    apartment_storey: list[str] | None = None,
    open_space_zone_layer: list[str] | None = None,
    open_space_zone_name: list[str] | None = None,
    grid: float = 0.2,
    offset: float = 0.05,
    context_radius: float | None = None,
    exclude_above: float | None = None,
    exclude_below: float | None = None,
    patch_grid: float | None = None,
    see_through_glass: int | None = None,
) -> SceneConfig:
    """Turn the shared scene options into a config.

    One place, so ``run`` and ``archicad-run`` cannot drift apart on the
    assumptions that decide the headline percentage. A flag that exists on one
    and not the other is a silently different answer from the same model.
    """
    return SceneConfig(
        timezone=timezone,
        living_room_space_names=tuple(living_room) if living_room else ("Living Room",),
        livable_opening_suffix=livable_suffix,
        balcony_name_prefixes=tuple(balcony) if balcony else ("Balcony",),
        apartment_zone_layers=tuple(apartment_zone_layer or ()),
        apartment_zone_names=tuple(apartment_zone_name or ()),
        apartment_storeys=tuple(apartment_storey or ()),
        open_space_zone_layers=tuple(open_space_zone_layer or ()),
        open_space_zone_names=tuple(open_space_zone_name or ()),
        grid_spacing_m=grid,
        surface_offset_m=offset,
        context_radius_m=context_radius,
        exclude_above_m=exclude_above,
        exclude_below_m=exclude_below,
        floor_patch_spacing_m=patch_grid,
        see_through_glass_pct=glass_percent(see_through_glass),
    )


def report_assessment(
    result: PipelineResult,
    *,
    timezone: str,
    area: str,
    csv_out: Path | None = None,
    json_out: Path | None = None,
) -> None:
    """Print one assessment, and write it out if asked.

    Shared by ``run`` and ``archicad-run`` so a result computed from a live
    project is reported in exactly the same words, in the same order, as one
    computed from a file on disk. Two renderings of the same numbers is two
    places for the assumptions to drift out of the output.
    """
    typer.echo(result.model.describe(timezone))
    typer.echo("")
    typer.echo(result.scene.describe())
    typer.echo("")
    typer.echo(result.ruleset.describe(area))
    typer.echo("")
    typer.echo(
        f"  {result.sun_position_count} sun positions on {result.assessment_date.isoformat()}"
    )
    typer.echo("")

    for apartment in result.assessment.apartments:
        open_space = (
            "     --"
            if apartment.open_space_minutes is None
            else f"{apartment.open_space_minutes:7.1f}"
        )
        mark = "PASS" if apartment.meets_minimum else "fail"
        typer.echo(
            f"  {apartment.apartment_name:24} living {apartment.living_room_minutes:7.1f} min"
            f" | open space {open_space} min | {mark}"
        )

    typer.echo("")
    complies = result.assessment.complies
    typer.secho(
        result.assessment.summary(),
        fg=typer.colors.GREEN if complies else typer.colors.RED,
        bold=True,
    )

    if csv_out or json_out:
        header = build_header(
            assessment=result.assessment,
            ruleset=result.ruleset,
            site_description=result.scene.orientation.describe(),
            scene_provenance=result.scene.provenance,
            scene_config_description=result.scene.config.describe(),
            generated_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            licensee=licence.licensee(),
        )
        typer.echo("")
        if csv_out:
            csv_out = _day_tagged(csv_out)
            typer.echo(f"  wrote {write_csv(csv_out, result.assessment, header)}")
        if json_out:
            json_out = _day_tagged(json_out)
            typer.echo(f"  wrote {write_json(json_out, result.assessment, header)}")


def _export_by_route(
    connection: ArchicadConnection, out: Path, route: str, renovation: str | None = None
) -> Path:
    """Write the geometry by the route asked for, and return the file.

    Shared by the two commands that export, so they cannot drift on which
    route they take or on what a missing add-on means. Called from inside the
    caller's own ``export_state``: which layers are visible is the caller's
    business, and the add-on rebuilds the 3D model, so the rebuild has to
    happen after they are set.

    ``auto`` prefers the add-on and falls back with a line saying so; ``ifc``
    always exports an IFC, which is what a deliverable on the proven path
    should use; ``native`` refuses rather than fall back, which is what a
    comparison between the two needs.

    ``renovation``, a renovation filter's name or guid, is what the native
    export reads the model under (D228). An IFC is written by the translator's
    own rules, so it is said not to apply there.
    """
    guid = _model_filter(connection, renovation)
    if guid is not None:
        typer.echo(
            f"  reading the model under the renovation filter {_filter_name(connection, guid)!r}"
        )
    not_in_ifc = (
        "  the IFC is written by the translator's own rules: the renovation filter "
        "asked for is not applied to it"
    )
    if route == "ifc":
        if guid is not None:
            typer.secho(not_in_ifc, fg=typer.colors.YELLOW)
        return export_ifc(connection, out)

    made = export_model(connection, out.with_suffix(".loriini"), renovation_filter=guid)
    if made is not None:
        return made
    if route == "native":
        raise ArchicadError(
            "The installed Loriini add-on has no ExportModel, and --export native was "
            "asked for. Install the current add-on build, or use --export ifc."
        )
    typer.secho(
        "  the installed Loriini add-on has no ExportModel, so this falls back to an "
        "IFC export; install the current build to skip it.",
        fg=typer.colors.YELLOW,
    )
    if guid is not None:
        typer.secho(not_in_ifc, fg=typer.colors.YELLOW)
    return export_ifc(connection, out)


def _refuse_stale_export(written: Path, switched_off: Sequence[str]) -> None:
    """Stop if the export still shows what this run had just switched off.

    The add-on rebuilds the 3D model before reading it, and on Kogarah, 21
    September 2026, that rebuild twice did not happen: with a layout in front
    in Archicad the export came back as the model stood *before* the run set
    its layers -- `09 | Adaptable PRE` in it, which the run had hidden, and the
    `06 | Zone.SEPP 65` Zones it had forced on missing. That one announced
    itself, because the apartments were the missing part. Had they not been,
    the study would have measured the wrong building and said nothing.

    So the export is asked the one question it can answer about itself: does
    it carry elements on a layer this run switched off. If so it is not this
    run's model, whatever the cause, and nothing is measured from it.
    """
    if written.suffix.lower() == ".ifc" or not switched_off:
        return
    carried = {element.layer for element in read_model(written).elements}
    stale = sorted(carried & set(switched_off))
    if not stale:
        return
    raise ArchicadError(
        f"The export is not of the model as this run set it: it carries elements on "
        f"{', '.join(repr(name) for name in stale[:4])}"
        f"{' and more' if len(stale) > 4 else ''}, which had just been switched off. "
        f"Archicad kept an older 3D model instead of rebuilding it, which it does when a "
        f"layout is the window in front. Click the floor plan's tab, or the 3D window's, "
        f"in Archicad and run again."
    )


def _export_for_massing(
    *,
    port: int,
    timeout: float,
    combination: str | None,
    require: Sequence[str],
    hide: Sequence[str],
    only: Sequence[str] = (),
    route: str = "auto",
    renovation: str | None = None,
) -> Path:
    """Export the open project, and return where it landed.

    So the facade study is one command. Doing it by hand is two, and the
    second one silently measures the wrong thing when the first is forgotten:
    the layers a massing counts are usually switched off on a working plan, so
    a plain export contains no slabs and the study reports the least-lit half
    of a building without saying anything is missing.

    Which is why ``require`` matters more here than anywhere else. The subject
    layers are forced on because they *are* the thing being measured, and the
    zone layers have to be named too -- without an ``IfcSpace`` there is
    nothing to fit the coloured skin onto the building against, and neither of
    a project's own IFC combinations shows them (D52).

    The file is left behind rather than cleaned up. It is the evidence for
    every number that follows, it takes a minute to make, and a second run
    against the same export is how a change of grid or threshold is compared
    honestly.
    """
    # Without moving the current database, which the native route cannot
    # survive. `ensure_model_database` exists because most reads here are
    # scoped to the current database, and it moves to a floor plan; but the
    # add-on's export reads the *3D window's* sight, and with the database
    # moved off it the rebuild no longer reaches the geometry being walked.
    #
    # Measured on Silverwater, 17 September 2026: standalone the export carried
    # 19,354 elements and 1,359 Zones, and the identical export through this
    # function carried 17,994 and none -- the same stale 22 layers as before
    # the rebuild was forced at all.
    #
    # Nothing here needs the move. This function reads the project's name and
    # its layers, and both are project-wide rather than per database; the IFC
    # route keeps its own guard against exporting from a sheet.
    connection = _connect(port, timeout, switch_database=False)
    destination = Path(tempfile.gettempdir()) / "sun-study"
    destination.mkdir(parents=True, exist_ok=True)
    name = str((connection.run_tapir("GetProjectInfo", {}) or {}).get("projectName") or "archicad")
    out = destination / f"{name}.ifc"

    cleared = clear_selection(connection)
    if cleared:
        typer.secho(
            f"  cleared a selection of {cleared} element(s) first: with one in "
            f"place the translator exports the selection alone",
            fg=typer.colors.YELLOW,
        )
    # The add-on's own writer where it exists, and the IFC where it does not.
    #
    # Not a preference about formats. An IFC carries whatever properties the
    # translator is set to write -- 692 MB on the reference project, roughly
    # nine tenths of it property values nothing here reads -- and the setting
    # that trims it cannot be reached from an add-on at all. So the IFC route
    # can only be made small by somebody configuring each machine by hand,
    # which is not a thing an office can be handed. The add-on writes the
    # triangles and the four facts about each element that the analysis
    # actually uses.
    #
    # The IFC route stays, and not only as a fallback: it is how a file on
    # disk is analysed at all, and --ifc-in snapshots are how a run is
    # repeated without paying for the export again.
    typer.echo(f"  exporting the open project to {out} ...")
    with export_state(
        connection,
        combination=combination,
        only=tuple(only),
        require=tuple(require),
        hide=tuple(hide),
    ) as plan:
        typer.echo(plan.describe())
        try:
            written = _export_by_route(connection, out, route, renovation)
        except ArchicadError as error:
            # A filter the project lacks, or an add-on that cannot show one:
            # said plainly, not as a traceback.
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        try:
            _refuse_stale_export(written, plan.hidden)
        except ArchicadError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
    typer.echo(f"  exported {written.stat().st_size / 1e6:.1f} MB")
    # Only an IFC can be bloated by the properties a translator writes; the
    # native file carries none, so the note would be nonsense about it.
    if written.suffix.lower() == ".ifc":
        note = oversized_export_note(written)
        if note:
            typer.secho(note, fg=typer.colors.YELLOW)
    return written


def _storey_band(
    port: int,
    timeout: float,
    *,
    above: str | None,
    below: str | None,
    metres: float | None = None,
) -> tuple[float | None, float | None]:
    """The height band as two levels, from storeys named at the command line.

    Resolved once, here, so everything downstream sees numbers and only this
    function knows a storey was ever named. Returns ``(ceiling, floor)``, both
    in project metres and either of them ``None`` for an end left open.

    The point of naming storeys is that "from the datum to the lift overrun"
    is a sentence about the building and survives being carried to the next
    project, while 80 is a figure somebody looks up per project and gets wrong
    invisibly. Two measurements say why. On Kogarah a cut at 195 m read as
    generous and removed nothing at all, because the storey it meant sits at
    49.8 with a quarter kilometre of parked masters above it. On Silverwater
    the masters are parked *below* the datum -- UNIT TYPES at -12.35 m, SKETCH
    - LG at -37.95 m, against AHD at -9.15 -- so a ceiling alone could not
    reach them however it was set.

    ``metres`` is whatever ``--exclude-above`` carried, and a named storey
    wins over it: the name is the more specific instruction and the one that
    can be checked against the project.
    """
    if not above and not below:
        return metres, None

    ceiling, floor = metres, None
    try:
        connection = _connect(port, timeout, switch_database=False)
        if above:
            ceiling = storey_level(connection, above)
        if below:
            floor = storey_level(connection, below)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    named = " to ".join(
        f"{name!r} ({level:g} m)"
        for name, level in ((below, floor), (above, ceiling))
        if name is not None and level is not None
    )
    typer.echo(f"  keeping the band {named}; everything outside it is dropped")
    return ceiling, floor


def _frame_turn(connection: ArchicadConnection, result: PipelineResult | MassingResult) -> float:
    """The angle from the export's frame to the project's, in degrees.

    Takes either study's result, because both need the same answer and for the
    same reason: the apartment diagrams and the communal-open-space plans are
    both drawn from an export whose frame may be turned from the project's.
    Only the scene's orientation is read, which both carry.

    Both sides say where north is. Archicad reports it as a bearing for its
    own +Y; the export reports its own, which is zero whenever the model was
    written north-aligned. The difference is the turn, exactly, with no
    regression in the middle -- see D46 and the shadow drawings, where fitting
    this from geometry gave three different answers while the stated one never
    moved.
    """
    north = read_geo_location(connection).north_radians
    project_bearing = (270.0 + math.degrees(north)) % 360.0
    export_bearing = float(result.scene.orientation.normalised_bearing_deg)
    return float(((project_bearing - export_bearing + 180.0) % 360.0) - 180.0)


def _floor_lit_at(
    series: InstantSeries, chosen: Sequence[int]
) -> Callable[[np.ndarray, int], np.ndarray] | None:
    """Ask whether a point on the floor is in sun at one of the drawn instants.

    ``None`` when the run cannot answer -- an older result, or one that never
    kept the occluder -- and the patches are then drawn on cell edges as they
    always were.

    The column is the position in what was drawn, not in the whole day, so it
    is mapped back through the instants that were chosen.
    """
    if series.floor_occluder is None or series.sun_vectors is None:
        return None
    occluder, vectors = series.floor_occluder, series.sun_vectors

    def lit_at(points: np.ndarray, column: int = 0) -> np.ndarray:
        towards = vectors[chosen[column]]
        if towards[2] <= 0.0:
            # The sun is down. Nothing is lit, and a ray cast at it would say
            # so only by accident.
            return np.zeros(len(points), dtype=bool)
        flat = np.ascontiguousarray(points, dtype=np.float64)
        blocked = occluder.any_hit(flat, np.ascontiguousarray(np.broadcast_to(towards, flat.shape)))
        return np.asarray(~blocked, dtype=bool)

    return lit_at


@app.command()
def massing(
    ifc: Annotated[
        Path | None,
        typer.Argument(
            help=(
                "IFC file of the massing. Leave it out to export the open "
                "Archicad project first, which is what a colleague wants: the "
                "study then takes one command instead of an export by hand."
            ),
        ),
    ] = None,
    timezone: Annotated[
        str, typer.Option("--timezone", "-z", help="IANA timezone, e.g. Australia/Sydney.")
    ] = "",
    area: Annotated[
        str,
        typer.Option("--area", help="Which threshold applies: sydney_metro (2h) or other (3h)."),
    ] = "sydney_metro",
    ruleset: Annotated[
        str, typer.Option("--ruleset", help="Built-in ruleset name, or a path to a YAML file.")
    ] = "nsw_adg",
    year: Annotated[int, typer.Option("--year", help="Which year's assessment day to use.")] = 2024,
    date: Annotated[
        str | None,
        typer.Option("--date", "--day", help=DAY_HELP),
    ] = None,
    min_sun_angle: Annotated[
        float | None,
        typer.Option("--min-sun-angle", help=MIN_SUN_ANGLE_HELP),
    ] = None,
    facade_grid: Annotated[
        float, typer.Option("--facade-grid", help="Facade sample spacing in metres.")
    ] = DEFAULT_MASSING_SPACING_M,
    ground_grid: Annotated[
        float, typer.Option("--ground-grid", help="Ground sample spacing in metres.")
    ] = DEFAULT_MASSING_SPACING_M,
    context: Annotated[
        list[str] | None,
        typer.Option(
            "--context",
            help=(
                "Name prefix marking an element as context: it shades the subject but "
                "is excluded from the area denominator. Repeatable."
            ),
        ),
    ] = None,
    ground_margin: Annotated[
        float, typer.Option("--ground-margin", help="Metres of ground to grid beyond the subject.")
    ] = 10.0,
    exclude_above: Annotated[
        float | None,
        typer.Option(
            "--exclude-above",
            help=(
                "Drop geometry lying entirely above this height, in project "
                "metres. A massing study measures area, so parked hotlink "
                "masters join the denominator rather than merely shading it. "
                "Prefer --exclude-above-storey: a storey is a sentence about "
                "the building, a metre figure is a number to get wrong."
            ),
        ),
    ] = None,
    exclude_above_storey: Annotated[
        str | None,
        typer.Option(
            "--exclude-above-storey",
            help=(
                "Top of the band to keep -- name the storey the building ends at, "
                "e.g. 'LIFT OVERRUN'. Takes precedence over --exclude-above."
            ),
        ),
    ] = None,
    exclude_below_storey: Annotated[
        str | None,
        typer.Option(
            "--exclude-below-storey",
            help=(
                "Bottom of the band to keep -- name the storey the building starts "
                "at, e.g. '0.AHD'. With --exclude-above-storey this states the study "
                "as two storey names instead of a height: everything outside the two "
                "is dropped, which is what parks hotlink masters out of the result."
            ),
        ),
    ] = None,
    ground_level: Annotated[
        float | None,
        typer.Option(
            "--ground-level",
            help=(
                "Height of the ground plane to assess, in project metres. "
                "Defaults to the lowest point of the subject, which on a "
                "developed model is a basement slab -- a ground plane under "
                "the building, in shadow all day by construction."
            ),
        ),
    ] = None,
    zone_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--zone-layer",
            help=(
                "Measure the Zones on this layer as a surface in their own "
                "right -- a playground, a communal terrace, a courtyard under "
                "a roof. No apartment, no glazing and no verdict: the answer "
                "is hours of sun over the area somebody drew. Repeatable."
            ),
        ),
    ] = None,
    zone_name: Annotated[
        list[str] | None,
        typer.Option(
            "--zone-name",
            help=(
                "Narrow --zone-layer to Zones with these names. Repeatable. "
                "Without it every Zone on the layer is measured."
            ),
        ),
    ] = None,
    export_route: Annotated[
        str,
        typer.Option(
            "--export",
            help=(
                "Where the geometry comes from: 'auto' uses the add-on's own model "
                "and falls back to an IFC export, 'ifc' always exports an IFC, "
                "'native' refuses rather than fall back. Say it explicitly for a "
                "run whose result has to be attributable to one route -- a "
                "deliverable on the proven path, or a comparison between the two."
            ),
        ),
    ] = "auto",
    zone_fill: Annotated[
        str,
        typer.Option(
            "--zone-fill",
            help=(
                "Name of the fill attribute the communal patches are drawn with, "
                "instead of the solid fill. A percentage fill such as '20 %' lets "
                "the plan be read through the patch and makes its colour as pale. "
                "Named, not indexed: a fill index means nothing outside the "
                "project it came from."
            ),
        ),
    ] = "",
    zone_outline: Annotated[
        bool,
        typer.Option(
            "--zone-outline/--no-zone-outline",
            help=(
                "Draw a contour round each patch. Off by default: against a "
                "percentage fill a contour reads as a hard edge round every cell "
                "of the grid. Turning it off needs the Loriini add-on -- Tapir's "
                "CreateHatches has a contour pen and no switch."
            ),
        ),
    ] = False,
    zone_schedule: Annotated[
        str,
        typer.Option(
            "--zone-schedule",
            help=(
                "A schedule of the project's -- 'Areas COS solar' in the office "
                "template -- to put on the hourly sheets in place of the drawn "
                "table. Each hour's sunlit fills get its time ('9 AM') and share "
                "('68.8%') as the IFC properties Time and Percentage, in the set "
                "'Solar Analysis', for the schedule to list; Archicad sums the area "
                "itself. Archicad cannot make a schedule through its API, so the "
                "scheme has to be in the project. Needs --zone-hourly, and Archicad "
                "26 to 28: 29 and 30 cannot store an IFC property from an add-on."
            ),
        ),
    ] = "",
    zone_storey: Annotated[
        list[str] | None,
        typer.Option(
            "--zone-storey",
            help=(
                "Narrow --zone-layer/--zone-name to these storeys -- name them, e.g. "
                "'LEVEL 02'. Repeatable. Layer and name do not always separate the "
                "Zones: a project can carry one communal open space per level, all on "
                "one layer and all with the same name, and a sheet for one level can "
                "only be asked for by storey. Occluders are unaffected, so the towers "
                "above still shade what is measured."
            ),
        ),
    ] = None,
    zone_height: Annotated[
        float,
        typer.Option(
            "--zone-height",
            help=(
                "Height above the Zone floor to assess, in metres. 0 means at "
                "ground level, which is taken as 50 mm clear of it: the site "
                "mesh is an occluder and the Zone was cut against it, so a "
                "sample exactly on the ground starts every ray inside the "
                "ground and reads as permanent shade."
            ),
        ),
    ] = 1.0,
    zone_grid: Annotated[
        float | None,
        typer.Option(
            "--zone-grid",
            help=(
                "Grid spacing for the Zone surface, in metres. Defaults to "
                "--ground-grid. Its own setting because a courtyard wants a "
                "finer grid than a whole site can afford."
            ),
        ),
    ] = None,
    see_through_glass: Annotated[
        int | None, typer.Option("--see-through-glass", help=SEE_THROUGH_GLASS_HELP)
    ] = None,
    zone_subset: Annotated[
        str,
        typer.Option(
            "--zone-subset",
            help="File the communal layouts under this Layout Book subset." + SUBSET_PATH_HELP,
        ),
    ] = "",
    layout_after: LayoutAfter = AT_END,
    zone_hours: Annotated[
        float | None,
        typer.Option(
            "--zone-hours",
            help=(
                "Also draw the Zones as two areas: what receives this many "
                "hours or more, and what does not. The question a DCP asks."
            ),
        ),
    ] = None,
    sheets: Annotated[str, typer.Option("--sheets", help=SHEETS_HELP)] = "one",
    zone_hourly: Annotated[
        bool,
        typer.Option(
            "--zone-hourly/--no-zone-hourly",
            help=(
                "Also draw one plan per whole hour in the window -- 08:00, "
                "09:00 and so on -- showing what is in sun at that moment. "
                "The banded plan says how much sun a place gets and never "
                "says when."
            ),
        ),
    ] = False,
    zone_bands: Annotated[
        bool,
        typer.Option(
            "--zone-bands/--no-zone-bands",
            help=(
                "Draw the whole-day plans: the Zones banded by hours of sun, "
                "and the threshold split when --zone-hours is given. Off, with "
                "--zone-hourly, leaves only the plans at each hour; the areas "
                "sheet and the CSV are written either way."
            ),
        ),
    ] = True,
    zone_view_combination: Annotated[
        str,
        typer.Option(
            "--zone-view-combination",
            help=(
                "The layer combination the communal sheets are drawn on top "
                "of -- the plan the reader expects to see under the colours. "
                "Defaults to --layer-combination. Without either, each run "
                "inherits whatever the last one left on screen."
            ),
        ),
    ] = "",
    zone_csv: Annotated[
        Path | None,
        typer.Option(
            "--zone-csv",
            help=(
                "Write every figure -- band, threshold and hour, with area "
                "and share -- to this CSV. A spreadsheet is a better place "
                "for a number than an Archicad Text."
            ),
        ),
    ] = None,
    zone_table: Annotated[
        Path | None,
        typer.Option(
            "--zone-table",
            help=(
                "Write the COS schedules to this .xlsx: one table per Zone -- "
                "'L2 COS SOLAR ANALYSIS' -- with the sunlit area and its share "
                "at every hour. A run over several levels sums them everywhere "
                "else; this splits them back out."
            ),
        ),
    ] = None,
    zone_max_residual: Annotated[
        float,
        typer.Option(
            "--zone-max-residual",
            help=(
                "How far the fitted frame may be out before the Zone plans are "
                "refused, in metres. Raise it only with the residual in front of you."
            ),
        ),
    ] = MAX_FIT_RESIDUAL_M,
    zone_stats: Annotated[
        bool,
        typer.Option(
            "--zone-stats/--no-zone-stats",
            help=(
                "Write the areas onto a sheet of their own, one line per "
                "band, with the settings that produced them."
            ),
        ),
    ] = False,
    window_start: Annotated[
        str,
        typer.Option(
            "--window-start",
            help=(
                "Override the ruleset's assessment window start, e.g. '08:00'. "
                "The ADG's own window is 09:00 to 15:00; anything else is a "
                "DCP's, and the figures are then not ADG 4A-1's."
            ),
        ),
    ] = "",
    window_end: Annotated[
        str,
        typer.Option("--window-end", help="Override the ruleset's window end, e.g. '15:00'."),
    ] = "",
    zone_sheet: Annotated[
        bool,
        typer.Option(
            "--zone-sheet/--no-zone-sheet",
            help=(
                "Put the drawn Zones on a layout, one linked Drawing per "
                "storey, framed on the measured area. Implies --zone-draw."
            ),
        ),
    ] = False,
    zone_draw: Annotated[
        bool,
        typer.Option(
            "--zone-draw/--no-zone-draw",
            help=(
                "Draw the measured Zones on the plan, banded by hours of sun, "
                "with a legend carrying each band's area and share. Needs two "
                "Zones in the export to fit the drawing onto the project, so "
                "name a second zone layer with --require-layer."
            ),
        ),
    ] = False,
    context_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--context-layer",
            help=(
                "Archicad layer whose elements shade the study without being "
                "measured by it. Repeatable. The layer and not a name prefix, "
                "because survey context arrives unnamed: on one project all "
                "232 neighbouring buildings are nameless slabs, and nothing "
                "but the layer says what they are."
            ),
        ),
    ] = None,
    subject_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--subject-layer",
            help=(
                "Archicad layer whose elements are the scheme being measured. "
                "Repeatable. Everything else still shades but is not counted. "
                "Without it, facade area on a developed model is every "
                "internal partition and balustrade as well as the envelope."
            ),
        ),
    ] = None,
    model_bands: Annotated[
        bool,
        typer.Option(
            "--model-bands",
            help=(
                "Colour the model in Archicad: a thin skin of real 3D "
                "elements over the facade, one colour per band. Needs "
                "Archicad open on the same project the IFC came from."
            ),
        ),
    ] = False,
    model_grid: Annotated[
        float,
        typer.Option(
            "--model-grid",
            help=(
                "Cell size of the facade skin in metres. Finer looks better "
                "and makes more elements; a face narrower than one cell is "
                "not drawn."
            ),
        ),
    ] = 0.5,
    title_foot_mm: Annotated[
        float,
        typer.Option(
            "--title-foot-mm",
            help="Height kept clear along the bottom, for a master with its title block there.",
        ),
    ] = 0.0,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix",
            help=(
                "Leads the name of every layer, layer combination, surface, "
                "view and layout this run creates, so the output files itself "
                "where a reader expects it: 'Solar |' gives "
                "'Solar | Solar Analysis.Results'. Defaults to the solar "
                "analysis's own, 'Solar |' -- the shadow diagram, the sun "
                "views and the site analysis each file under their own; an "
                "office that numbers its groups gives its number. It is "
                "also how a rerun finds its own sheets to replace, so changing "
                "it leaves the last run's behind for you to delete by hand, "
                "and an empty one is refused."
            ),
        ),
    ] = None,
    model_layer: Annotated[
        str | None,
        typer.Option(
            "--model-layer",
            help=(
                "Layer the facade skin is drawn on. Defaults to this tool's "
                "own, under --layer-prefix."
            ),
        ),
    ] = None,
    model_flat: Annotated[
        bool,
        typer.Option(
            "--model-flat/--no-model-flat",
            help=(
                "Colour horizontal faces too -- balcony decks, terraces and "
                "soffits. They take more sun than any wall, so leaving them "
                "out shows the least-lit half of the building. Needs the slab "
                "layers naming with --subject-layer."
            ),
        ),
    ] = True,
    model_views: Annotated[
        bool,
        typer.Option(
            "--model-views",
            help=(
                "Make views of the coloured model -- the 3D window and a 3D "
                "Document -- and put them on a layout. A 3D Document cannot be "
                "created through the API, so one the project already has is "
                "used; name it with --model-document."
            ),
        ),
    ] = False,
    model_document: Annotated[
        str | None,
        typer.Option(
            "--model-document",
            help="Which existing 3D Document to make a view of, by name.",
        ),
    ] = None,
    model_scale: Annotated[
        float, typer.Option("--model-scale", help="Scale of the model views on the sheet.")
    ] = DEFAULT_LAYOUT_SCALE,
    master_layout: Annotated[
        str | None,
        typer.Option(
            "--master-layout",
            help=(
                "Master layout to build the sheet on, by name. Partial names "
                "work as long as they fit only one master. Without this you "
                "are asked which, from the project's masters."
            ),
        ),
    ] = None,
    model_favorite: Annotated[
        str | None,
        typer.Option(
            "--model-favorite",
            help=(
                "Wall favourite to take the skin's settings from. Needed for "
                "one setting no command can reach: a wall shows its building "
                "material's colour only when its surface override is off, and "
                "the Wall tool's default may have it on -- in which case every "
                "band renders the same colour. Make one wall with the override "
                "off, save it as a favourite, and name it here."
            ),
        ),
    ] = None,
    hide_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--hide-layer",
            help=(
                "Layer to switch off in this tool's layer combinations. "
                "Repeatable. For the annotation layers that clutter a study "
                "drawing without adding to it."
            ),
        ),
    ] = None,
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    layer_combination: Annotated[
        str | None,
        typer.Option(
            "--layer-combination",
            help=(
                "The project's own layer combination to base the export on, "
                "usually its IFC export one. Only read when the IFC is exported "
                "from Archicad rather than given."
            ),
        ),
    ] = None,
    renovation_filter: Annotated[
        str | None,
        typer.Option(
            "--renovation-filter",
            help=(
                "The renovation filter the model is read under, by its name in the "
                "Renovation palette or its GUID: shown in the 3D window for the export "
                "and put back after. Left out, the 3D window's own. The native export only."
            ),
        ),
    ] = None,
    require_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--require-layer",
            help=(
                "Layer forced visible for the export whatever the combination "
                "says. Repeatable. The zone layers belong here: without an "
                "IfcSpace there is nothing to fit the skin onto the building "
                "against, and neither of a project's IFC combinations shows "
                "them."
            ),
        ),
    ] = None,
    pen: Annotated[
        list[str] | None,
        typer.Option("--pen", help="Override one band's pen, as 'label=index'. Repeatable."),
    ] = None,
    csv_out: Annotated[
        Path | None, typer.Option("--csv", help="Write the band tables as CSV.")
    ] = None,
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Write the band tables as JSON.")
    ] = None,
) -> None:
    """Area-weighted sunlight bands for a massing, with no Zones or windows.

    Reports the share of facade area and of open ground reaching the threshold
    duration -- the metric a massing optimisation loop maximises. This is not
    the ADG per-apartment criterion and must not be quoted as one; use `run`
    once the model has Zones and windows.
    """
    banner()

    # Before anything is named. Every layer, combination, surface, view and
    # layout below is built from this prefix at the moment it is made, so it
    # has to be settled before the first of them -- and a bad one is a usage
    # error, not a traceback four minutes into a run.
    try:
        naming.set_prefix(layer_prefix, default=naming.SOLAR_PREFIX)
        sheet_layout.keep_foot_clear(title_foot_mm)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--layer-prefix") from error

    # Likewise the day: on any but the ruleset's own it goes into every name.
    rules = _ruleset_for(
        ruleset,
        date=date,
        min_sun_angle=min_sun_angle,
        window_start=window_start,
        window_end=window_end,
    )

    # The facade layer's default is read off the prefix where it is used,
    # after the connection: a run told to name its output afresh (D223) has
    # its prefix changed as it connects.

    if not timezone:
        typer.secho(
            "--timezone is required, e.g. --timezone Australia/Sydney.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)

    if ifc is None:
        ifc = _export_for_massing(
            route=export_route,
            port=port,
            timeout=timeout,
            combination=layer_combination,
            renovation=renovation_filter,
            # The zone layer with them: neither of a project's IFC
            # combinations shows Zone layers, so a study of a Zone would
            # export a model that does not contain the thing being measured.
            require=[*(subject_layer or []), *(require_layer or []), *(zone_layer or [])],
            # Only when the run has named *both* sides. Named subject layers
            # alone are not enough: context is also matched on an element's
            # name, so 'Context Tower' sitting on a layer nobody listed is
            # real context that restricting the export would drop -- and a
            # dropped occluder is a study that reports more sunlight than the
            # site gets. With both named there is nothing left to lose, and
            # the export stops carrying the furniture.
            only=(
                [
                    *(subject_layer or []),
                    *(context_layer or []),
                    *(zone_layer or []),
                    *(require_layer or []),
                ]
                if subject_layer and context_layer
                else []
            ),
            hide=tuple(hide_layer or ()),
        )

    exclude_above, exclude_below = _storey_band(
        port, timeout, above=exclude_above_storey, below=exclude_below_storey, metres=exclude_above
    )

    config = MassingConfig(
        timezone=timezone,
        context_name_prefixes=tuple(context) if context else ("Context",),
        facade_spacing_m=facade_grid,
        ground_spacing_m=ground_grid,
        ground_margin_m=ground_margin,
        exclude_above_m=exclude_above,
        exclude_below_m=exclude_below,
        subject_layers=tuple(subject_layer or ()),
        context_layers=tuple(context_layer or ()),
        ground_level_m=ground_level,
        zone_layers=tuple(zone_layer or ()),
        zone_names=tuple(zone_name or ()),
        zone_storeys=tuple(zone_storey or ()),
        zone_height_m=zone_height,
        zone_spacing_m=zone_grid,
        see_through_glass_pct=glass_percent(see_through_glass),
    )

    try:
        result = run_massing(
            ifc, timezone=timezone, ruleset=rules, area=area, year=year, massing_config=config
        )
    except GeoreferencingError as error:
        typer.secho(f"Georeferencing error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    except SceneConfigError as error:
        typer.secho(f"Scene setting error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    except RulesetError as error:
        typer.secho(f"Ruleset error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    typer.echo(result.scene.describe())
    typer.echo("")
    typer.echo(
        f"  {result.sun_position_count} sun positions on "
        f"{result.assessment_date.isoformat()}, threshold "
        f"{result.threshold_minutes:g} min from {result.ruleset.identifier}"
    )

    surfaces = {
        name: table
        for name, table in (
            ("facade", result.facade),
            ("ground", result.ground),
            ("zone", result.zone),
        )
        if table is not None
    }
    if not config.measures_facade:
        typer.echo("")
        typer.secho(
            "  facade and open ground not computed: this run names Zones, so it "
            "measures those. Drop --zone-layer/--zone-name for the site figures.",
            fg=typer.colors.YELLOW,
        )
    for name, banded in surfaces.items():
        typer.echo("")
        typer.secho(f"  {name.upper()}  ({banded.total_area_m2:.1f} m2)", bold=True)
        for band in banded.bands:
            typer.echo(f"    {band.label:>8} {band.area_m2:11.2f} m2 {band.share:8.2%}")
        typer.echo(f"    {banded.summary()}")

    typer.echo("")
    typer.secho(result.summary(), fg=typer.colors.GREEN, bold=True)

    if zone_table is not None:
        # Before anything reaches Archicad, like the CSV: the numbers are the
        # part of a run worth keeping, and this path needs no connection.
        if result.zone is None:
            typer.secho(
                "  --zone-table needs --zone-layer or --zone-name: there is no "
                "zone surface to tabulate.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)
        # The window runs one job per ticked day with the same path; the day
        # goes in the name, as it does on every layer and sheet, so the
        # equinox table does not land on top of the midwinter one.
        zone_table = _day_tagged(zone_table)
        written = _write_zone_table(zone_table, result, hours=zone_hours)
        typer.echo(f"  wrote {written} COS schedule(s) to {zone_table}")

    # Each drawing step stands on its own: one that fails is said and
    # listed, and the steps after it still run (D224). The facade colours
    # failing used to take the plans and the sheets down with them.
    missing: list[str] = []
    if model_bands:
        typer.echo("")
        connection = _connect(port, timeout)
        if _step_failed(
            lambda: report_model_bands(
                connection,
                result,
                config=config,
                spacing_m=model_grid,
                layer_name=model_layer or naming.layer("Facade"),
                pens=pen,
                flat_faces=model_flat,
                favorite=model_favorite,
            )
        ):
            missing.append("the colours on the model (see above)")

    if zone_draw or zone_sheet or zone_stats or zone_csv is not None:
        typer.echo("")
        if result.zone is None:
            typer.secho(
                "  --zone-draw needs --zone-layer or --zone-name: there is no "
                "zone surface to draw.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)
        connection = _connect(port, timeout)
        if _step_failed(
            lambda: report_zone_bands(
                connection,
                result,
                layer_prefix=naming.group(),
                spacing_m=zone_grid or ground_grid,
                hours=zone_hours,
                hourly=zone_hourly,
                bands=zone_bands,
                sheet=zone_sheet,
                stats=zone_stats,
                csv_out=_day_tagged(zone_csv) if zone_csv is not None else None,
                sheets_mode=sheets,
                # The plan the diagrams sit on. Without it each run snapshots
                # whatever the last one left applied, and the sheets lose the
                # building a storey at a time.
                view_combination=zone_view_combination or layer_combination or "",
                master_layout=master_layout,
                subset=zone_subset,
                layout_after=layout_after,
                also_hide=tuple(hide_layer or ()),
                max_residual_m=zone_max_residual,
                fill_name=zone_fill,
                outline=zone_outline,
                schedule_name=zone_schedule,
            )
        ):
            missing.append("part of the plans and sheets of the zones (see above)")

    if model_views:
        typer.echo("")
        connection = _connect(port, timeout)
        if _step_failed(
            lambda: report_model_views(
                connection,
                layer_prefix=naming.group(),
                skin_layer=model_layer or naming.layer("Facade"),
                document_name=model_document,
                scale=model_scale,
                also_hide=tuple(hide_layer or ()),
                master_layout=master_layout,
            )
        ):
            missing.append("the views of the model (see above)")

    if csv_out or json_out:
        header = build_massing_header(
            ruleset=result.ruleset,
            area_key=result.area_key,
            threshold_minutes=result.threshold_minutes,
            site_description=result.scene.orientation.describe(),
            scene_config_description=result.scene.config.describe(),
            scene_provenance=result.scene.provenance,
            generated_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            licensee=licence.licensee(),
        )
        typer.echo("")
        if csv_out:
            typer.echo(f"  wrote {write_bands_csv(csv_out, surfaces, header)}")
        if json_out:
            typer.echo(f"  wrote {write_bands_json(json_out, surfaces, header)}")

    typer.echo("")
    typer.secho(DISCLAIMER, fg=typer.colors.YELLOW)
    _finish_partial(missing)


# -- talking to a live Archicad -------------------------------------------
#
# None of the three commands below are covered by CI, because there is no
# Archicad to run against. ``docs/archicad.md`` has the checklist for a human
# at a workstation, and ``tests/unit/test_archicad_adapter.py`` machine-checks
# everything short of Archicad actually answering.


#: The project a run is for, on every command that takes a port. Nothing reads
#: it from the command's own arguments: ``_connect`` asks the command being
#: run, so each of them is held to it without having to remember to pass it.
ExpectProject = Annotated[
    str | None,
    typer.Option(
        "--expect-project",
        help=(
            "The project this run is for, by its path or its name ('Untitled' for one "
            "never saved). The run stops before changing anything if the Archicad it "
            "reaches has another project open. The window sends it; left out, nothing "
            "is checked."
        ),
    ),
]


def _asked_for() -> tuple[bool, str]:
    """Whether this run named its port, and the project it said it is for.

    Asked of the command being run rather than handed down by each of the
    sixteen that connect, because a run reaches ``_connect`` by several roads
    -- an export, a storey lookup, the drawing -- and one that forgot to pass
    either on would be the one that drew in the wrong project. Called outside
    a command, as a test calls it, nothing was named and nothing is expected.

    The command being run is Click's to say, and Typer carries its own copy
    of Click with no door of its own onto this: hence the two imports from
    ``typer._click``. ``test_right_project`` runs the real commands through
    it, so a Typer that moves it fails there and not in somebody's project.
    """
    context = get_current_context(silent=True)
    if context is None:
        return False, ""
    named = context.get_parameter_source("port") not in (None, ParameterSource.DEFAULT)
    return named, str(context.params.get("expect_project") or "").strip()


#: What a shadow-plans run left out -- an hour, a row -- gathered from the
#: notes its documents were made with, to be listed at its end (D224).
_left_out: list[str] = []


def _note_made(said: Sequence[str]) -> None:
    """Print a set's notes, keeping those that say something was left out."""
    for line in said:
        typer.secho(f"  {line}", fg=typer.colors.YELLOW)
        if line.startswith(LEFT_OUT):
            _left_out.append(line[len(LEFT_OUT) :])


def _step_failed(step: Callable[[], object]) -> bool:
    """Run one drawing step of a study; whether it failed.

    The step's own truthy answer is its failure, as the ``report_*`` steps
    have always said it, having printed why; an Archicad error that escapes
    one is a failure too, said here, rather than the end of the study (D224).
    """
    try:
        return bool(step())
    except ArchicadError as error:
        typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
        return True


def _finish_partial(missing: Sequence[str]) -> None:
    """End a study that made what it could, saying what it could not (D224).

    Exit code ``asking.PARTIAL_EXIT``, not 0: the window lists the study at
    the end of the run among those to look at, with these lines, rather than
    reporting it done.
    """
    if not missing:
        return
    typer.secho(
        f"  finished, with {len(missing)} part{'s' if len(missing) != 1 else ''} missing:",
        fg=typer.colors.YELLOW,
    )
    for one in missing:
        typer.secho(f"    - {one}", fg=typer.colors.YELLOW)
    raise typer.Exit(code=asking.PARTIAL_EXIT)


#: What a run does about output already under its prefix (D223), when there
#: is no window to ask: ``overwrite`` -- build over it, as every run always
#: has -- or ``rename-old`` / ``rename-new``, the window's two other choices
#: taken without asking. A run from the window asks unless this says
#: otherwise.
IF_EXISTS_VAR = "SUN_STUDY_IF_EXISTS"
IF_EXISTS_MODES = ("ask", "overwrite", "rename-old", "rename-new")

#: The prefixes this process has already settled: a command connects more
#: than once, and asking at every connection would ask the same thing twice.
_settled_prefixes: set[str] = set()


def _connect(
    port: int,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    *,
    switch_database: bool = True,
    before_settling: Callable[[ArchicadConnection], None] | None = None,
) -> ArchicadConnection:
    """A connection to Archicad, with the run's earlier output settled (D223).

    ``before_settling`` is asked of the connection first: a run that this
    Archicad cannot make stops there, before it asks about -- or renames --
    what an earlier run left (D244).
    """
    connection = _open_connection(port, timeout, switch_database=switch_database)
    if before_settling is not None:
        before_settling(connection)
    _settle_existing(connection)
    return connection


def _pen_set_refused(why: str) -> str:
    """Why the stack's pen set was not made, in the run's words (D247)."""
    if str(teamwork.NOTMINE) in why or "not reserved" in why.casefold():
        return (
            "the pen set could not be written: Pen Sets are not reserved by you in Teamwork "
            "(reserve them, or let the run: SUN_STUDY_TEAMWORK=reserve)"
        )
    if not why or "not supported" in why.casefold() or "not registered" in why.casefold():
        return "this Archicad cannot make a pen set"
    return f"Archicad refused the pen set ({why})"


def _every_hour_is_drawable(connection: ArchicadConnection) -> None:
    """Stop an every-hour-only run that this Archicad cannot make, having made
    nothing (D244).

    The drawing is read out of the 3D Documents, which before Archicad 27
    draw nothing until their layout is opened (D240). The run used to find
    that out halfway: after it had asked about the earlier output and made
    its ground's layer combination, which it then left in the project.
    """
    version = connection.archicad_version
    if shadow_flat.documents_readable(version):
        return
    typer.secho(
        f"  the every-hour drawing is read out of the documents, which Archicad {version} "
        f"does not draw until their layout is opened: it needs Archicad "
        f"{shadow_flat.DOCUMENTS_READ_FROM} or later, or the `shadows` command, which casts "
        "the shadow itself. Nothing was made.",
        fg=typer.colors.RED,
        err=True,
    )
    raise typer.Exit(code=2)


def _settle_existing(connection: ArchicadConnection) -> None:
    """Say what happens to what the project already holds under the prefix.

    Built over, as always; renamed aside under a prefix of its own, so this
    run starts clean and the earlier set is kept as it was; or left alone,
    with this run's output named afresh. From the window the person is asked,
    with the names proposed and changeable; otherwise ``IF_EXISTS_VAR`` says,
    and unset it builds over, as every run did before this existed.
    """
    prefix = naming.prefix()
    if prefix in _settled_prefixes:
        return
    _settled_prefixes.add(prefix)
    mode = (os.environ.get(IF_EXISTS_VAR) or "").strip().casefold()
    if mode not in IF_EXISTS_MODES:
        mode = "ask" if asking.window_listening() else "overwrite"
    if mode == "overwrite":
        # Nothing to look up: what the run finds by name it reuses, as ever.
        return
    try:
        found = existing.find(connection, prefix)
    except ArchicadError as error:
        typer.secho(
            f"  could not look for earlier output named {prefix!r} ({error}); "
            "this run builds over anything of the same name, as before",
            fg=typer.colors.YELLOW,
        )
        return
    if not found:
        return
    total = len(found.found)
    counts = ", ".join(found.counts())
    old = existing.old_prefix(prefix, found.names)
    new = existing.new_prefix(prefix, found.names)
    typed = ""
    if mode == "ask":
        reply = asking.ask(
            f"Already in the project: {prefix} ...",
            f"The project already has {counts} named '{prefix} ...', from an earlier "
            "run. What should this run do with them?",
            [
                asking.Choice(
                    "overwrite", "Build over them: what this run makes again is replaced"
                ),
                asking.Choice("rename-old", "Keep them, renamed to", old),
                asking.Choice("rename-new", "Leave them, and name this run's output", new),
            ],
            detail=found.examples(),
            topic=prefix,
        )
        mode, typed = (reply.key, reply.field) if reply is not None else ("overwrite", "")
    if mode == "cancel":
        typer.secho("  Cancelled before anything was made.", fg=typer.colors.YELLOW)
        raise typer.Exit(code=asking.CANCELLED_EXIT)
    if mode == "rename-old":
        target = _other_prefix(prefix, typed, old)
        if target != old and any(existing.carries(name, target) for name in found.names):
            # Renamed onto names already in use, the earlier set would be
            # mixed into another one (D238): the proposed name is free.
            typer.secho(
                f"  '{target} ...' is in the project already, and the earlier output "
                f"would be mixed into it; using {old!r}",
                fg=typer.colors.YELLOW,
            )
            target = old
        done = existing.rename_aside(connection, found, target)
        typer.echo(f"  set the earlier output aside: {done.done} of {total} renamed '{target} ...'")
        if done.failed:
            shown = "; ".join(done.failed[:8]) + (" ..." if len(done.failed) > 8 else "")
            typer.secho(
                f"  {len(done.failed)} could not be renamed and this run builds over them "
                f"-- in Teamwork, reserve them first: {shown}",
                fg=typer.colors.YELLOW,
            )
        return
    if mode == "rename-new":
        target = _other_prefix(prefix, typed, new)
        naming.set_prefix(target, default=prefix)
        _settled_prefixes.add(target)
        typer.echo(
            f"  this run's output is named '{target} ...'; the {total} already named "
            f"'{prefix} ...' are left as they are"
        )
        if any(existing.carries(name, target) for name in found.names):
            typer.secho(
                f"  '{target} ...' is in the project already too: this run builds over it",
                fg=typer.colors.YELLOW,
            )
        return
    typer.echo(f"  {total} already named '{prefix} ...' ({counts}): this run builds over them")


def _other_prefix(prefix: str, typed: str, proposed: str) -> str:
    """The second prefix: what was typed, unless it will not do."""
    if not typed.strip():
        return proposed
    problem = existing.other_prefix_problem(prefix, typed)
    if problem:
        typer.secho(
            f"  {typed.strip()!r} will not do as a name ({problem}); using {proposed!r}",
            fg=typer.colors.YELLOW,
        )
        return proposed
    return " ".join(typed.split())


def _open_connection(
    port: int,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    *,
    switch_database: bool = True,
    guard: bool = True,
) -> ArchicadConnection:
    """The Archicad this run is for, or no run.

    A port somebody named is that Archicad and no other: the window names the
    one it read at Refresh, and if that Archicad has since closed, the one
    still running is a different project -- the run used to go on into it,
    change its layers and sheets, and save it. Only a run given no port at all
    falls through to the one Archicad that is running. Either way, a run told
    which project it is for goes no further than reading that project's name.
    """
    named, expected = _asked_for()
    connection = ArchicadConnection(HttpTransport(port=port, timeout_seconds=timeout))
    try:
        connection.require_tapir()
    except ArchicadNotRunningError as error:
        if named:
            typer.secho(
                f"Nothing is answering on port {port}: the Archicad this run was started "
                "for is no longer there. The run has stopped, and no other Archicad was "
                "touched. Press Refresh to find the Archicad that is open now, then run "
                "again.",
                fg=typer.colors.RED,
                err=True,
            )
            # Which are running, but not "re-run with --port": the one still
            # open is another project, and pointing this run at it is the
            # mistake being stopped. With none running, the transport's own
            # advice stands -- at a terminal the port may simply be mistyped,
            # or the JSON interface switched off.
            others = "; ".join(one.describe() for one in find_instances() if one.port != port)
            typer.secho(
                f"Still running, and not touched: {others}." if others else str(error),
                fg=typer.colors.YELLOW,
                err=True,
            )
            raise typer.Exit(code=2) from error
        # Only here, and only once. The port scan is real network I/O, so it
        # belongs on the path that has already decided to tell a human --
        # not inside the transport, where every failed call would pay for it.
        found = _the_only_archicad(port, timeout)
        if found is None:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            elsewhere = where_archicad_actually_is(port)
            if elsewhere:
                typer.secho(elsewhere, fg=typer.colors.YELLOW, err=True)
            raise typer.Exit(code=2) from error
        port, connection = found
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    if expected:
        _stop_unless_it_is(expected, connection, port)

    # Every read below is scoped to the current database, so a worksheet left
    # in front by the last run makes the project look empty of Zones.
    #
    # Not for every command, though. The switch moves the database and leaves
    # the window where it is, and with the two apart Archicad refuses to read
    # its 3D projection at all (APIERR_BADDATABASE) -- so a command that needs
    # the projection asks for a floor plan in front instead of moving under it.
    if guard:
        _guard_teamwork(connection)
    if not switch_database:
        return connection
    try:
        was = ensure_model_database(connection)
    except ArchicadError:
        was = None
    if was:
        typer.secho(
            f"  Archicad was showing a {was}, where the project has no Zones "
            f"and no walls. Switched the current database back to a floor plan.",
            fg=typer.colors.YELLOW,
        )
    return connection


def _stop_unless_it_is(expected: str, connection: ArchicadConnection, port: int) -> None:
    """Stop the run unless the project open on this port is the one it is for.

    Before the first thing that changes anything: this is one read, and the
    next step of every command moves the current database or switches layers.
    A project that cannot be named is not known to be the right one, so that
    stops the run too.
    """
    try:
        info = connection.run_tapir("GetProjectInfo", {}) or {}
    except ArchicadError as error:
        typer.secho(
            f"Could not read which project is open on port {port}, so this run, started "
            f"for {expected}, has stopped without changing anything there. ({error})",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2) from error
    if not isinstance(info, dict):
        info = {}
    if is_project(expected, info):
        return
    now = project_identity(info)
    typer.secho(
        f"This run was started for {expected}, but the Archicad on port {port} "
        + (f"now has {now} open" if now else "has no project open")
        + ". The run has stopped without changing anything there. Press Refresh, "
        "check the project is the one you mean, then run again.",
        fg=typer.colors.RED,
        err=True,
    )
    raise typer.Exit(code=2)


#: The run's Teamwork guard, once a connection has one: what it reserved and
#: could not is said at the end of the run (D247).
_teamwork_guards: list[teamwork.Guard] = []


def _say_teamwork(text: str, warning: bool) -> None:
    if warning:
        typer.secho(text, fg=typer.colors.YELLOW)
    else:
        typer.echo(text)


def _guard_teamwork(connection: ArchicadConnection) -> None:
    """Have what the run writes reserved in Teamwork before it is written
    (D247), and say first what somebody else holds that a run usually needs.

    ``teamwork.MODE_VAR`` says how: ``reserve`` by default, ``check``, or
    ``off``. A solo project costs one question, asked once.
    """
    mode = teamwork.mode_from_environment()
    if mode == "off":
        return
    guard = teamwork.Guard(mode=mode, report=_say_teamwork).install(connection)
    _teamwork_guards.append(guard)
    try:
        found = teamwork.status(connection, list(teamwork.RUN_SETS))
    except teamwork.AddOnTooOldError:
        guard.state = "unavailable"
        return
    except ArchicadError:
        return
    if not found.teamwork:
        guard.state = "solo"
        return
    guard.state = "teamwork"
    if not found.online:
        _say_teamwork(
            "  Teamwork: the server is not answering, so nothing can be reserved; what this run "
            "writes lands only on what you have reserved already",
            True,
        )
    for lock in found.sets:
        if lock.status == "others":
            _say_teamwork(
                f"  Teamwork: {lock.describe()}; what this run writes there will be refused "
                "until they release it",
                True,
            )
        elif lock.status == "free" and not lock.can_modify:
            _say_teamwork(f"  Teamwork: {lock.describe()}", True)


def _teamwork_line(connection: ArchicadConnection) -> str:
    """One line on the project's Teamwork state, for ``archicad-info``."""
    try:
        found = teamwork.status(connection, list(teamwork.RUN_SETS))
    except teamwork.AddOnTooOldError:
        return "unknown (the installed add-on predates the Teamwork commands)"
    except ArchicadError as error:
        return f"unknown ({error})"
    if not found.teamwork:
        return "not a Teamwork project"
    online = "online" if found.online else "the server is NOT answering"
    return "; ".join([f"yes, {online}", *(lock.describe() for lock in found.sets)])


def _teamwork_summary() -> None:
    for guard in _teamwork_guards:
        for line in guard.summary():
            typer.secho(line, fg=typer.colors.YELLOW if "refused" in line else None)


def _the_only_archicad(
    tried: int, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> tuple[int, ArchicadConnection] | None:
    """Fall through to the one running Archicad, when there is exactly one.

    For a run that named no port. One that named its port is never brought
    here: see ``_connect``.

    Archicad hands each instance its own port, so the default is right only
    for whichever started first. Making a person look the number up and pass
    ``--port`` every time is a papercut with no upside: when the scan finds a
    single instance there is nothing to choose between, and the alternative is
    an error telling them to type what the tool already knows.

    Two or more instances still stop the run. Picking one would be guessing
    which project the results belong in, and writing an assessment into the
    wrong file is worse than any amount of typing.
    """
    running = [instance for instance in find_instances() if instance.port != tried]
    if len(running) != 1:
        return None

    only = running[0]
    typer.secho(
        f"  nothing on port {tried}; using the one Archicad that is running -- {only.describe()}",
        fg=typer.colors.YELLOW,
    )
    connection = ArchicadConnection(HttpTransport(port=only.port, timeout_seconds=timeout))
    try:
        connection.require_tapir()
    except ArchicadError:
        return None
    return only.port, connection


def _warn_if_zone_layers_hidden(
    connection: ArchicadConnection, wanted: Sequence[str], *, role: str = "zone layers"
) -> None:
    """Stop before the export when a layer the study needs is switched off.

    The translator exports what the current layer combination shows. Zones on
    a hidden layer are therefore not in the file, and the run fails several
    minutes and one large export later saying that the apartment zone layers
    matched nothing -- true, but it names the export's layers rather than the
    project's, so the cause is not in the message. On the reference project
    all four ``06 | Zone.*`` layers were hidden by a site-plan combination and
    the export carried 386 walls, 92 windows and no ``IfcSpace`` at all.

    Nothing here can fix it: no Tapir build through 1.5.8 has a command that
    *activates* a layer combination, so this asks for a hand in Archicad
    rather than reaching for one. Writing a layer's visibility is a different
    question and is reachable -- ``CreateLayers`` with ``overwriteExisting``
    (D59) -- but it is the wrong reach here. The combination a person chose is
    a statement about what they want to see, and a run that quietly unhid four
    zone layers to get its export would hand back a project looking like
    something they did not ask for.
    """
    # One layer commonly carries both the dwellings and the balconies, so the
    # two options name it twice and it would be reported twice.
    unique = list(dict.fromkeys(wanted))
    if not unique:
        return
    try:
        hidden = hidden_layers(connection, unique)
    except ArchicadError:
        return  # a diagnosis is not worth failing a run over
    if not hidden:
        return

    listed = ", ".join(repr(name) for name in hidden)
    typer.secho(
        f"  {len(hidden)} of the {role} this run needs are hidden in Archicad right now: {listed}",
        fg=typer.colors.RED,
        err=True,
    )
    typer.secho(
        "  The IFC translator exports what the current layer combination "
        "shows, so those zones would not be in the export and the run would "
        "report no apartments. Switch to a layer combination that shows them "
        "-- or unhide them in Layer Settings -- and run again. Nothing in the "
        "add-on can do it from here.",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=2)


@app.command("locate")
def locate(
    address: Annotated[
        str,
        typer.Argument(help='The site, e.g. "59 Great Buckingham St, Redfern NSW 2016". NSW only.'),
    ],
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    altitude: Annotated[
        float | None,
        typer.Option(
            "--altitude",
            help=(
                "Metres AHD that project zero stands for. Left alone by default, "
                "because it is a decision about the model and not about the address."
            ),
        ),
    ] = None,
) -> None:
    """Tell the project where it is, from an address.

    A project on Archicad's city preset does not know where it stands: the sun
    is computed for the middle of Sydney, the georeference points nowhere in
    particular, and every tool that reads a location reads that one. The site
    command sets it as a side effect of drawing sheets; this does only the one
    thing, for a project that needs locating and nothing else yet.

    What is written is the longitude and latitude of the address, the survey
    point on the MGA2020 grid with the zone read off the longitude, and the
    matching CRS. North is left as the project has it -- turning it would move
    everything already modelled, and which way a project faces is a decision
    somebody made, not something an address can answer.
    """
    banner()
    connection = _connect(port, timeout, switch_database=False)

    before = read_geo_location(connection)
    typer.echo(f"  now: {before.describe()}")
    if not before.looks_like_a_city_preset:
        typer.secho(
            "  the project already carries a location of its own; it is about to be "
            "replaced. Anything already modelled against it keeps its coordinates, "
            "so the model and the georeference will disagree unless that was the point.",
            fg=typer.colors.YELLOW,
        )

    typer.echo(f'geocoding "{address}"...')
    try:
        found = geocode(address)
    except (OSError, ValueError, RuntimeError) as error:
        typer.secho(f"  could not geocode that address: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    for name in found.matched:
        typer.echo(f"  matched: {name}")

    try:
        after = context_model.set_project_location(
            connection, before, found.lonlat_points[0], ground_m=altitude
        )
    except ArchicadError as error:
        typer.secho(f"  the project location was not set: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from error

    typer.echo(f"  set: {after.describe()}")
    typer.secho("  Save the project, or Archicad forgets it.", fg=typer.colors.YELLOW)


@app.command("archicad-ports")
def archicad_ports() -> None:
    """List every running Archicad and the project each has open.

    Archicad gives each running instance its own port in order, so a second
    project opened alongside the first lands on 19724. A tool pointed at the
    default then reaches the wrong project, or -- once the first instance is
    closed -- nothing at all, which reads as "Archicad is not running" and
    sends people to check a setting that was never off.
    """
    banner()
    typer.echo(f"scanning ports {PORT_RANGE.start}-{PORT_RANGE.stop - 1} on this machine...")
    instances = find_instances()
    if not instances:
        typer.secho(
            "No Archicad is answering on any port. Check that it is running with a "
            "project open, and that the JSON interface is enabled in Options > Work "
            "Environment > Model Compare and JSON Interface.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)

    for instance in instances:
        default = "  (the default)" if instance.port == DEFAULT_PORT else ""
        typer.secho(f"  {instance.describe()}{default}", bold=True)
    if len(instances) > 1 or instances[0].port != DEFAULT_PORT:
        typer.echo("")
        typer.echo("Point a command at one of these with --port, e.g.:")
        typer.echo(f"  sun-study archicad-info --port {instances[-1].port}")


@app.command("archicad-info")
def archicad_info(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    zone_names: Annotated[
        int,
        typer.Option(
            "--zone-names",
            help="How many distinct zone names to list, most common first. 0 for all.",
        ),
    ] = 20,
    properties: Annotated[
        bool,
        typer.Option(
            "--properties",
            help="Also list the project's property groups and names.",
        ),
    ] = False,
) -> None:
    """Check the connection to a running Archicad and echo what it reports.

    Run this first. It fails on a missing add-on, an unset project location or
    an unclassified model -- the three things that otherwise surface much later
    as a confusing error in the middle of a real run. It also lists the zone
    names, which is how you find out what to pass to ``--living-room``.
    """
    banner()
    connection = _connect(port, timeout)
    typer.echo(describe_connection(connection))
    typer.echo(f"  teamwork: {_teamwork_line(connection)}")

    try:
        found = read_zones(connection)
    except ArchicadError as error:
        typer.secho(f"  zones: unavailable ({error})", fg=typer.colors.RED)
        raise typer.Exit(code=2) from error

    typer.echo(f"  zones: {len(found)}")
    if not found:
        typer.secho(
            "  No Zones in the project. Sunlight results are written onto Zones, "
            "so there is nothing to write to yet.",
            fg=typer.colors.YELLOW,
        )
        return

    classified = classification_items_of(connection, [zone.guid for zone in found])
    unclassified = [zone for zone in found if zone.guid not in classified]
    if unclassified:
        typer.secho(
            f"  {len(unclassified)} of {len(found)} zones carry no classification, so "
            f"no custom property can be attached to them: "
            + ", ".join(zone.label for zone in unclassified[:8])
            + (" ..." if len(unclassified) > 8 else ""),
            fg=typer.colors.YELLOW,
        )
    else:
        typer.echo(f"  all {len(found)} zones are classified")

    _report_zone_layers(connection, found)
    _report_zone_names(found, limit=zone_names)

    if properties:
        _report_properties(connection)


def _report_zone_layers(connection: ArchicadConnection, found: Sequence[ArchicadZone]) -> None:
    """How many zones sit on each layer, most populated first.

    This is what tells a person what to pass to ``--apartment-zone-layer``,
    and it is the only cheap way to catch the duplication trap. An office-manual
    project carries the apartments on ``06 | Zone.SEPP 65`` and a *duplicate*
    set on ``06 | Zone.Units``; it also carries GFA, NLA and storage zones on
    ``10 | Calc.*``. Counting them side by side shows at a glance which layers
    hold the same apartments twice -- two layers with the same count almost
    certainly do -- and which hold area take-off that must not be assessed.
    """
    try:
        names = layer_names(connection)
    except ArchicadError as error:
        typer.secho(f"  could not read the layer list ({error})", fg=typer.colors.YELLOW)
        return

    counted = collections.Counter(layer_of(zone, names) for zone in found)

    # The names *within* a layer, not just across the project. A project-wide
    # name tally cannot say what the apartments are called, because the biggest
    # counts belong to annotation and area take-off; per layer, the answer is
    # one line.
    by_layer: dict[str, collections.Counter[str]] = {}
    for zone in found:
        key = layer_of(zone, names)
        by_layer.setdefault(key, collections.Counter())[zone.name or "(unnamed)"] += 1

    width = max(len(name) for name in counted)
    typer.echo(f"  zones per layer ({len(counted)} layers carry zones):")
    for name, how_many in counted.most_common():
        top = by_layer[name].most_common(3)
        summary = ", ".join(f"{label} x{count}" for label, count in top)
        if len(by_layer[name]) > len(top):
            summary += ", ..."
        # Quoted, because a trailing space in a layer name is invisible in a
        # padded column and is exactly what makes a copied --zone-layer miss.
        quoted = f"{name!r}"
        typer.echo(f"    {how_many:>5}  {quoted:<{width + 2}}  {summary}")

    # Equal counts across two zone layers is the signature of the duplication
    # the manual warns about, and assessing both would count every apartment
    # twice.
    zone_layers = {
        name: how_many
        for name, how_many in counted.items()
        if name.casefold().replace(" ", "").startswith("06|zone.")
    }
    twins = collections.Counter(zone_layers.values())
    repeated = sorted(name for name, how_many in zone_layers.items() if twins[how_many] > 1)
    if len(repeated) > 1:
        typer.secho(
            f"  {' and '.join(repeated)} hold the same number of zones, which is what "
            f"duplicated zone sets look like. Pass only one to "
            f"--apartment-zone-layer, or every apartment is counted twice.",
            fg=typer.colors.YELLOW,
        )


def _report_properties(connection: ArchicadConnection) -> None:
    """Every property group in the project, with its property names.

    A practice that already runs a solar-access workflow by hand has a
    property the diagram is coloured from -- a Daylight flag ticked Y or N per
    apartment. Writing results into *that* is what makes the tool fit an
    existing standard instead of adding a parallel one beside it, and this is
    how its exact group and name get found. Guessing them would produce a
    second column that looks right and drives nothing.
    """
    entries = all_properties(connection)
    groups: dict[str, list[Any]] = {}
    for entry in entries:
        groups.setdefault(entry.group, []).append(entry)

    # An enumeration only accepts one of its defined display strings, and
    # GetAllProperties says a property is one without saying what it holds.
    # Only the custom ones are asked about: the built-in enumerations are
    # Archicad's own and are never write targets.
    enumerated = [
        entry.identifier
        for entry in entries
        if "Enumeration" in entry.collection_type and entry.kind == "Custom"
    ]
    try:
        values = enum_values(connection, enumerated)
    except ArchicadError as error:  # pragma: no cover - needs a live Archicad
        typer.secho(f"  (could not read enumeration values: {error})", fg=typer.colors.YELLOW)
        values = {}

    writable = sum(1 for entry in entries if entry.writable)
    typer.echo(f"  {len(entries)} properties in {len(groups)} groups, {writable} writable")
    for group, found in sorted(groups.items()):
        typer.secho(f"    {group}", bold=True)
        for entry in sorted(found, key=lambda e: e.name):
            allowed = values.get(entry.identifier, ())
            suffix = f"  accepts: {' / '.join(allowed)}" if allowed else ""
            typer.echo(f"      {entry.describe()}{suffix}")


def _report_zone_names(found: Sequence[ArchicadZone], *, limit: int) -> None:
    """The distinct Zone names, most common first.

    This is what tells a person what to pass to ``--living-room``. The default
    is ``Living Room``, and a real office file is at least as likely to say
    ``LIVING`` or ``Living/Dining``. Getting that wrong produces zero assessed
    apartments, which reads as a building with no living rooms rather than as
    a mistake -- so the names are printed before anyone has to guess.
    """
    counts = collections.Counter(zone.name.strip() or "(unnamed)" for zone in found)
    typer.echo(f"  {len(counts)} distinct zone names")

    shown = counts.most_common() if limit <= 0 else counts.most_common(limit)
    width = max((len(name) for name, _ in shown), default=0)
    for name, count in shown:
        typer.echo(f"    {name:<{width}}  {count:>5}")
    if 0 < limit < len(counts):
        typer.echo(f"    ... and {len(counts) - limit} more (--zone-names 0 for all)")

    # The number carries the identity when zones are placed per unit rather
    # than per room, and the name may then be a type rather than a room. A few
    # whole labels show which convention this project uses.
    typer.echo("  example zones (number | name):")
    for zone in found[:5]:
        typer.echo(f"    {zone.number or '(no number)'} | {zone.name or '(unnamed)'}")


@app.command("init-properties")
def init_properties_command(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    recreate: Annotated[
        bool,
        typer.Option(
            "--recreate",
            help=(
                "Delete this tool's properties and make them again. The only "
                "way to correct a default already in the project -- an hours "
                "column created with a default of 0 reads as 'no sunlight' on "
                "every Zone that never took a write. Discards the values "
                "written so far, so follow it with a fresh archicad-run --write."
            ),
        ),
    ] = False,
) -> None:
    """Create the 'Solar Analysis' property group and its properties in the project.

    A separate, explicit step rather than something a results run does behind
    your back: property definitions are part of the project file, so on a
    Teamwork job this changes what everybody sees. Safe to run again -- it
    creates only what is missing.
    """
    banner()
    connection = _connect(port, timeout)

    try:
        found = read_zones(connection)
        if not found:
            typer.secho(
                "No Zones in the project, so there is nothing to make the "
                "properties available for. Place the apartment Zones first.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)

        if recreate:
            removed = delete_properties(connection)
            typer.secho(
                f"  deleted {len(removed)} existing properties and every value "
                f"written to them: {', '.join(removed) or 'none were there'}",
                fg=typer.colors.YELLOW,
            )

        classified = classification_items_of(connection, [zone.guid for zone in found])
        properties = init_properties(connection, classified)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    typer.secho(f"{property_group_name()}: {len(properties)} properties ready", bold=True)
    for spec in APARTMENT_PROPERTIES:
        typer.echo(f"  {spec.name:34} {spec.data_type}")

    skipped = len(found) - len(classified)
    if skipped:
        typer.secho(
            f"  {skipped} unclassified zones will not accept these properties. "
            f"Classify them and run this again.",
            fg=typer.colors.YELLOW,
        )
    typer.echo(
        f"  an hours column reads {NOT_ASSESSED_HOURS:g} where nothing was ever "
        f"written to it, which no measurement can be. Schedule on 'Sun Study "
        f"Run' being non-empty to show only assessed apartments."
    )


@app.command("archicad-rooms")
def archicad_rooms(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    zone_layer: Annotated[
        list[str] | None,
        typer.Option("--zone-layer", help="Archicad layer whose zones are the apartments."),
    ] = None,
    zone_name: Annotated[
        list[str] | None,
        typer.Option(
            "--zone-name",
            help=(
                "Only zones with this name. Repeatable. A layer can mix "
                "dwellings and balconies -- one project has 15 units and 20 "
                "balconies together on '06 | Zone.Units', told apart only by "
                "name -- and assessing a balcony as an apartment is silent."
            ),
        ),
    ] = None,
    living: Annotated[
        list[str] | None,
        typer.Option(
            "--living",
            help=(
                "Extra room codes that are living rooms, on top of the built-in "
                "vocabulary. Repeatable. Only needed where a project uses a code "
                "the office library has not used before."
            ),
        ),
    ] = None,
    tolerance: Annotated[
        float,
        typer.Option(
            "--tolerance",
            help=(
                "How far outside an apartment a room label may sit and still "
                "belong to it, in metres. A label is annotation and gets dragged "
                "to wherever it reads well. 0 requires strict containment; every "
                "use of the tolerance is reported with its distance."
            ),
        ),
    ] = DEFAULT_TOLERANCE_M,
) -> None:
    """Match room labels to apartments, and say whether that join works.

    Where a Zone is a whole unit, the rooms inside it are label objects
    carrying a code -- ``L/D`` for living/dining, ``B1`` for a bedroom. ADG
    4A-1 is about living rooms, so that code is the only thing separating the
    room the standard cares about from the rooms it does not.

    Run this before trusting any per-room result. It says how many apartments
    actually contain a labelled living room, which is the ceiling on what the
    assessment can measure.
    """
    banner()
    connection = _connect(port, timeout)
    try:
        names = layer_names(connection)
        found = read_zones(connection)
        if zone_layer:
            found = tuple(
                zone for zone in found if layer_matches(layer_of(zone, names), zone_layer)
            )
        if zone_name:
            wanted = {entry.strip().casefold() for entry in zone_name}
            found = tuple(zone for zone in found if zone.name.strip().casefold() in wanted)
        if not found:
            typer.secho(
                "No apartment zones. Pass --zone-layer, and run 'archicad-info' "
                "to see which layers carry zones and what the zones on them are called.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)

        labels = room_labels(gdl_parameters(connection, library_objects(connection)))
        typer.echo(f"  {len(found)} apartments, {len(labels)} named room labels")

        match = match_rooms(found, labels, tolerance_m=tolerance)
        typer.secho(
            match.describe(),
            fg=typer.colors.GREEN if match.matched else typer.colors.RED,
            bold=True,
        )
        _report_living_rooms(match, living or [], labels)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


def _report_living_rooms(match: RoomMatch, living: Sequence[str], labels: Sequence[Any]) -> None:
    """How many apartments have a living room the assessment could measure."""
    typer.echo("")
    if not match.matched:
        typer.secho(
            "  Nothing matched, so no per-room assessment is possible from these "
            "labels. Either the apartments are on a different layer, or every "
            "label belongs to a hotlink master rather than a placed unit.",
            fg=typer.colors.RED,
        )
        return

    # A code nobody has classified is silent: an unrecognised living room is
    # simply not assessed, and no other line of output would say so.
    unknown = unknown_codes(labels)
    if unknown:
        typer.secho(
            f"  room codes not in the built-in vocabulary: {', '.join(unknown[:12])}. "
            f"If any of those is a living room, pass it with --living.",
            fg=typer.colors.YELLOW,
        )

    with_living = [
        guid
        for guid, rooms in match.by_zone.items()
        if any(is_living_room(room.code, extra=living) for room in rooms)
    ]
    total = len(match.by_zone) + len(match.zones_without_rooms)
    known = ", ".join(sorted(LIVING_ROOM_CODES) + sorted(code.upper() for code in living))

    typer.secho(
        f"  {len(with_living)} of {total} apartments contain a living room ({known})",
        fg=typer.colors.GREEN if len(with_living) == total else typer.colors.RED,
        bold=True,
    )
    if len(with_living) < total:
        typer.secho(
            "  The rest cannot be assessed against ADG 4A-1, which is about living "
            "rooms. If a living room here is coded something the list above does not "
            "name, pass it with --living.",
            fg=typer.colors.YELLOW,
        )


@app.command("archicad-objects")
def archicad_objects(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    match: Annotated[
        str | None,
        typer.Option(
            "--match",
            help=(
                "Only library parts whose name contains this, case-insensitively. "
                "Without it, every library part is counted but none are opened."
            ),
        ),
    ] = None,
    sample: Annotated[
        int,
        typer.Option("--sample", help="How many matching objects to dump parameters for."),
    ] = 3,
    parameter: Annotated[
        str | None,
        typer.Option(
            "--parameter",
            help=(
                "Read this one GDL parameter across every matching object and "
                "report its values and the storeys they sit on. This is what "
                "says whether the objects are placed rooms or hotlink masters."
            ),
        ),
    ] = None,
) -> None:
    """List the project's library objects, and open a few to see what they carry.

    For a project where Zones are placed per *unit*, the rooms inside a unit
    exist only as library objects -- a "Room Name and Size Label" holding the
    room's name and size. That object is the only thing in the model that says
    which part of an apartment is the living room, and ADG 4A-1 turns on
    exactly that distinction.

    This finds the parameter the room name lives in. Nothing can be guessed
    here: parameter names are the library part author's business, and every
    office library names them differently.
    """
    banner()
    connection = _connect(port, timeout)
    try:
        found = library_objects(connection)
        if not found:
            typer.secho("No library objects in the project.", fg=typer.colors.YELLOW)
            return

        names = layer_names(connection)
        typer.echo(f"  {len(found)} library objects, by library part:")
        counted = collections.Counter(item.library_part or "(unnamed part)" for item in found)
        for part, how_many in counted.most_common(15):
            typer.echo(f"    {how_many:>5}  {part}")
        if len(counted) > 15:
            typer.echo(f"    ... and {len(counted) - 15} more library parts")

        if not match:
            typer.echo("")
            typer.echo('Re-run with --match to open one, e.g. --match "Room Name"')
            return

        wanted = match.casefold()
        hits = [item for item in found if wanted in item.library_part.casefold()]
        if not hits:
            typer.secho(f"Nothing matches {match!r}.", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2)

        _report_objects(connection, hits, names, sample=sample, parameter=parameter)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


def _report_parameter(
    connection: ArchicadConnection, hits: Sequence[Any], name: str, *, cap: int = 2000
) -> None:
    """Every value of one named parameter, and where those objects sit.

    The decisive question about room labels: whether the placed instances are
    reachable at all, or whether only the hotlink *masters* carry them. If
    every label sits on a storey the apartments are not on, matching a room to
    an apartment by position cannot work and the join has to go through the
    module instead.
    """
    if len(hits) > cap:
        typer.secho(
            f"  reading {name!r} for the first {cap} of {len(hits)} objects",
            fg=typer.colors.YELLOW,
        )
    opened = gdl_parameters(connection, hits[:cap])

    values = collections.Counter(
        (item.parameter(name) or "").strip() or "(empty)" for item in opened
    )
    named = [item for item in opened if (item.parameter(name) or "").strip()]

    typer.echo("")
    typer.secho(f"{name!r}: {len(named)} of {len(opened)} carry a value", bold=True)
    for value, how_many in values.most_common(25):
        typer.echo(f"    {how_many:>5}  {value}")
    if len(values) > 25:
        typer.echo(f"    ... and {len(values) - 25} more distinct values")

    if not named:
        typer.secho(
            f"  Nothing carries {name!r}. Either the parameter is named "
            f"differently on this library part, or these are placeholders.",
            fg=typer.colors.YELLOW,
        )
        return

    storeys = collections.Counter(item.storey_index for item in named)
    typer.echo(f"  those {len(named)} sit on {len(storeys)} storeys:")
    for storey, how_many in sorted(storeys.items(), key=lambda pair: (pair[0] is None, pair[0])):
        typer.echo(f"    {how_many:>5}  storey {storey}")


def _report_objects(
    connection: ArchicadConnection,
    hits: Sequence[Any],
    names: dict[int, str],
    *,
    sample: int,
    parameter: str | None = None,
) -> None:
    """Where the matching objects sit, and what one of them holds."""
    typer.echo("")
    typer.secho(f"{len(hits)} matching objects", bold=True)

    on_layers = collections.Counter(
        names.get(item.layer_index, "(unknown)") if item.layer_index is not None else "(none)"
        for item in hits
    )
    for layer, how_many in on_layers.most_common(6):
        typer.echo(f"    {how_many:>5}  on layer {layer!r}")

    # Hotlink masters are parked far above the building -- one project has them
    # around 67 m -- so a height histogram separates the placed instances from
    # the masters before anything tries to match a room to an apartment.
    heights = sorted(item.origin[2] for item in hits)
    typer.echo(
        f"    placement height: min {heights[0]:.2f} m, median "
        f"{heights[len(heights) // 2]:.2f} m, max {heights[-1]:.2f} m"
    )
    if heights[-1] - heights[0] > 30.0:
        typer.secho(
            "    that spread is wide enough to include hotlink masters parked "
            "above the building. Those are not placed rooms.",
            fg=typer.colors.YELLOW,
        )

    # Storeys, not just heights. A label on a storey no apartment sits on
    # cannot be matched to an apartment by position, and that is the whole
    # question about whether these are placed rooms or hotlink masters.
    storeys = collections.Counter(item.storey_index for item in hits)
    shown = sorted(storeys.items(), key=lambda pair: -pair[1])[:8]
    listed = ", ".join(f"{storey} x{how_many}" for storey, how_many in shown)
    typer.echo(f"    on {len(storeys)} storeys: {listed}" + (" ..." if len(storeys) > 8 else ""))

    if parameter:
        _report_parameter(connection, hits, parameter)

    for item in gdl_parameters(connection, hits[:sample]):
        typer.echo("")
        typer.secho(f"  {item.library_part}  at {item.origin}", bold=True)
        typer.echo(f"    storey {item.storey_index}, layer {layer_of(item, names)!r}")
        if not item.parameters:
            typer.secho("    no GDL parameters reported", fg=typer.colors.YELLOW)
            continue
        # Text parameters first: a room name is a string, and a library part
        # carries far more numbers than strings.
        text = [(k, v) for k, v in item.parameters if v and not _looks_numeric(v)]
        for key, value in text[:25]:
            typer.echo(f"    {key:<24} {value}")
        typer.echo(f"    ({len(item.parameters)} parameters, {len(text)} of them text)")


def _looks_numeric(value: str) -> bool:
    try:
        float(value)
    except ValueError:
        return value.startswith("<array")
    return True


@app.command("archicad-report")
def archicad_report(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    out: Annotated[
        Path,
        typer.Option("--out", help="Where to write the report."),
    ] = Path("sun-study-report.txt"),
) -> None:
    """Everything the tool can learn about a project, in one file.

    Written for the case where whoever is reading the output is not sitting at
    the workstation. Every question this tool has needed answering so far --
    which layer holds the apartments, what the zones are called, which
    parameter carries the room name, whether the room labels reach the
    apartments, whether the properties exist -- took its own command, its own
    run and its own round trip. This asks all of them once.

    Read-only throughout. It creates nothing, writes no property and draws
    nothing, so it is safe on a live project someone else has open.
    """
    banner()
    connection = _connect(port, timeout)
    with _also_writing_to(out):
        _report_everything(connection)
    typer.echo("")
    typer.secho(f"wrote {out}", bold=True)
    typer.echo("  Read-only: nothing in the project was created or changed.")


@contextlib.contextmanager
def _also_writing_to(path: Path) -> Iterator[None]:
    """Send everything printed inside the block to a file as well as the screen.

    A tee rather than a redirect, because a long silent command looks hung and
    the point of the file is that it can be sent on afterwards.
    """

    class Tee:
        def __init__(self, *streams: Any) -> None:
            self.streams = streams

        def write(self, text: str) -> int:
            for stream in self.streams:
                stream.write(text)
            return len(text)

        def flush(self) -> None:
            for stream in self.streams:
                stream.flush()

    handle = path.open("w", encoding="utf-8", errors="replace")
    original = sys.stdout
    sys.stdout = Tee(original, handle)
    try:
        yield
    finally:
        sys.stdout = original
        handle.close()


def _report_everything(connection: ArchicadConnection) -> None:
    """Each section guarded, because one unanswerable question must not cost
    the answers to the others -- the whole value here is getting them together."""
    sections: list[tuple[str, Any]] = [
        ("CONNECTION AND SITE", lambda: typer.echo(describe_connection(connection))),
        ("ZONES", lambda: _report_zones_section(connection)),
        ("LIBRARY OBJECTS", lambda: _report_objects_section(connection)),
        ("ROOMS PER CANDIDATE LAYER", lambda: _report_rooms_section(connection)),
        ("PROPERTIES", lambda: _report_properties(connection)),
    ]
    for title, run in sections:
        typer.echo("")
        typer.secho(f"--- {title} " + "-" * max(0, 60 - len(title)), bold=True)
        try:
            run()
        except ArchicadError as error:
            typer.secho(f"  unavailable: {error}", fg=typer.colors.YELLOW)


def _report_zones_section(connection: ArchicadConnection) -> None:
    found = read_zones(connection)
    typer.echo(f"  {len(found)} zones")
    if found:
        _report_zone_layers(connection, found)
        _report_zone_names(found, limit=20)


def _report_objects_section(connection: ArchicadConnection) -> None:
    found = library_objects(connection)
    counted = collections.Counter(item.library_part or "(unnamed part)" for item in found)
    typer.echo(f"  {len(found)} library objects across {len(counted)} library parts:")
    for part, how_many in counted.most_common(10):
        typer.echo(f"    {how_many:>5}  {part}")


def _report_rooms_section(connection: ArchicadConnection) -> None:
    """The room match against every zone layer that could hold apartments.

    Trying each candidate rather than asking which to try is the point: on one
    project the answer was a layer whose name nobody would have guessed, and
    finding it cost several exchanges.
    """
    names = layer_names(connection)
    zones = read_zones(connection)
    labels = room_labels(gdl_parameters(connection, library_objects(connection)))
    typer.echo(f"  {len(labels)} named room labels in the project")
    if not labels:
        return

    candidates = sorted(
        {
            layer_of(zone, names)
            for zone in zones
            if layer_of(zone, names).replace(" ", "").casefold().startswith("06|zone.")
        }
    )
    if not candidates:
        typer.echo("  no '06 | Zone.*' layers, so no obvious apartment layer to try")
        return

    for layer in candidates:
        on_layer = [zone for zone in zones if layer_of(zone, names) == layer]
        typer.echo("")
        typer.secho(f"  {layer!r} -- {len(on_layer)} zones", bold=True)
        for line in match_rooms(on_layer, labels).describe().splitlines():
            typer.echo(f"  {line}")


@app.command("archicad-probe")
def archicad_probe(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
) -> None:
    """Find out why Archicad is refusing to create a property, one variable at a time.

    ``CreatePropertyDefinitions`` answers a rejection with a fixed message and
    a raw error code, so a failure says which properties were refused but not
    which *part* of the request it objected to. Nine identical codes narrow
    nothing.

    This sends several deliberately minimal definitions that differ in exactly
    one thing each -- the name, the type, the availability -- and prints the
    code for every one. Whichever variations succeed bracket the cause. It
    also names the classification items the zones actually carry, because
    "available for Unclassified" looks identical to a real classification
    until you resolve the identifiers.

    Anything it manages to create is left behind; delete it from the Property
    Manager afterwards.
    """
    banner()
    connection = _connect(port, timeout)

    try:
        found = read_zones(connection)
        if not found:
            typer.secho("No Zones to probe against.", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2)

        sample = found[:8]
        classified = classification_items_of(connection, [zone.guid for zone in sample])
        items = sorted({item for values in classified.values() for item in values})
        names = classification_item_names(connection)

        typer.secho(
            f"{len(sample)} zones carry {len(items)} distinct classification items:", bold=True
        )
        for item in items:
            typer.echo(f"    {names.get(item, '(not found in any system)')}   {item}")
        if not items:
            typer.secho(
                "  None. A custom property attaches to an element through its "
                "classification, so there is nothing to make one available for.",
                fg=typer.colors.RED,
            )
        typer.echo("")

        group_id = ensure_property_group(connection)
        typer.echo(f"  group {property_group_name()!r} is {group_id}")
        typer.echo("")
        _run_probe(connection, group_id, items)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


def _run_probe(connection: ArchicadConnection, group_id: str, items: list[str]) -> None:
    """Create several one-variable-apart definitions and report each outcome."""
    available = [{"classificationItemId": {"guid": item}} for item in items]
    attempts: list[tuple[str, dict[str, Any]]] = [
        ("plain name, string, no availability", {"name": "SunStudyProbeA", "type": "string"}),
        (
            "plain name, string, with availability",
            {"name": "SunStudyProbeB", "type": "string", "availability": available},
        ),
        (
            "plain name, number, with availability",
            {"name": "SunStudyProbeC", "type": "number", "availability": available},
        ),
        (
            "name with parentheses, number, with availability",
            {"name": "SunStudyProbeD (h)", "type": "number", "availability": available},
        ),
        (
            "no isEditable",
            {"name": "SunStudyProbeE", "type": "string", "availability": available, "skip": True},
        ),
        (
            "WITH a default value (the suspected fix)",
            {
                "name": "SunStudyProbeF",
                "type": "string",
                "availability": available,
                "default": True,
            },
        ),
    ]

    definitions = []
    for _, attempt in attempts:
        definition: dict[str, Any] = {
            "name": attempt["name"],
            "description": "sun-study probe, safe to delete",
            "type": attempt["type"],
            "availability": attempt.get("availability", []),
            "group": {"propertyGroupId": {"guid": group_id}},
        }
        if not attempt.get("skip"):
            definition["isEditable"] = True
        if attempt.get("default"):
            definition["defaultValue"] = default_property_value(str(attempt["type"]))
        definitions.append({"propertyDefinition": definition})

    response = connection.run_tapir(
        "CreatePropertyDefinitions", {"propertyDefinitions": definitions}
    )
    results = response.get("propertyIds") if isinstance(response, dict) else []
    if not isinstance(results, list) or len(results) != len(attempts):
        typer.secho(f"unexpected probe response: {response!r}", fg=typer.colors.RED)
        return

    for (label, _), result in zip(attempts, results, strict=True):
        if isinstance(result, dict) and "error" in result:
            error = result["error"] or {}
            typer.secho(f"  FAILED  {label}: code {error.get('code', 'none')}", fg=typer.colors.RED)
        else:
            typer.secho(f"  worked  {label}", fg=typer.colors.GREEN)

    typer.echo("")
    typer.secho(
        "Whichever lines worked bracket the cause. Delete any created "
        "'SunStudyProbe*' properties from the Property Manager.",
        fg=typer.colors.YELLOW,
    )


@app.command("archicad-selftest")
def archicad_selftest(
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    count: Annotated[
        int, typer.Option("--zones", help="How many zones to write to. 0 for all.")
    ] = 8,
    zone_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--zone-layer",
            help=(
                "Only test against zones on this Archicad layer. Repeatable. "
                "Without it the first zones in the project are used, which in a "
                "project with GFA or fire-compartment zones is usually not the "
                "apartments."
            ),
        ),
    ] = None,
    layer: Annotated[
        str | None,
        typer.Option(
            "--layer",
            help="Archicad layer to draw on. Defaults to this tool's own.",
        ),
    ] = None,
    pen: Annotated[
        list[str] | None,
        typer.Option("--pen", help="Override a band's fill pen as 'label=index'. Repeatable."),
    ] = None,
    properties: Annotated[
        bool,
        typer.Option(
            "--properties/--no-properties",
            help=(
                "Also create and write the Sun Study properties. Turn off to "
                "test the drawing on its own -- fills need no properties."
            ),
        ),
    ] = True,
    draw: Annotated[
        bool,
        typer.Option("--draw/--no-draw", help="Also draw the fills and legend."),
    ] = True,
) -> None:
    """Exercise the whole Archicad round trip with invented numbers.

    Everything the tool does to a project -- create properties, write values,
    create a layer, draw fills, draw a legend -- against real Zones, in
    seconds, with no geometry analysis in the way.

    That separation is the point. A real run spends most of its time casting
    rays, and finding out only at the end that a property was not available or
    a pen index was wrong is a slow way to learn it. This isolates the part
    that cannot be tested without an Archicad from the part that is tested
    exhaustively without one.

    **It writes invented values to your project.** They are spread across
    every band so the legend and the pen mapping are all visible at once, and
    every one is stamped SELFTEST. Re-run a real assessment, or delete the
    layer and clear the properties, before anybody looks at the result.
    """
    banner()
    typer.secho(
        "SELF TEST: this writes invented numbers onto real Zones and draws them. "
        "Nothing it produces is a measurement.",
        fg=typer.colors.YELLOW,
        bold=True,
    )
    typer.echo("")

    connection = _connect(port, timeout)
    try:
        found = read_zones(connection)
        if not found:
            typer.secho("No Zones in the project to test against.", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2)

        names = layer_names(connection)
        in_project = len(found)
        if zone_layer:
            found = tuple(
                zone for zone in found if layer_matches(layer_of(zone, names), zone_layer)
            )
            if not found:
                typer.secho(
                    f"No zones on {', '.join(zone_layer)}. Run 'archicad-info "
                    f"--zone-names 0' to see what the project actually has.",
                    fg=typer.colors.RED,
                    err=True,
                )
                raise typer.Exit(code=2)

        chosen = found if count <= 0 else found[:count]
        assessment, match = _synthetic_assessment(chosen, band_styles(pen))

        # Which layer the sample came from is the fastest way to notice that
        # the tool is looking at GFA-calculation zones rather than apartments.
        # The project total stays visible either way, so a filter that matched
        # 40 of 1341 zones cannot be mistaken for the whole project.
        if zone_layer:
            typer.echo(
                f"  testing against {len(chosen)} of {len(found)} zones on "
                f"{', '.join(zone_layer)} ({in_project} zones in the project)"
            )
        else:
            typer.echo(f"  testing against {len(chosen)} of {in_project} zones")
            sampled = collections.Counter(layer_of(zone, names) for zone in chosen)
            for name, how_many in sampled.most_common():
                typer.echo(f"    {how_many} on layer {name!r}")
            typer.echo("    narrow this with --zone-layer if those are not the apartments")

        if properties:
            classified = classification_items_of(connection, [zone.guid for zone in chosen])
            init_properties(connection, classified)
            typer.echo(f"  properties ready in group {property_group_name()!r}")

            # Not the whole study, so nothing else is reset: these are a few
            # Zones given invented figures, and the Zones beside them may hold
            # a real run's results.
            written = write_assessment(
                connection,
                assessment,
                match=match,
                run_stamp="SELFTEST -- not a measurement",
                reset_earlier=False,
            )
            report_write(connection, written)

        # Independent of the properties on purpose. A fill is geometry on a
        # layer; it needs no property, no classification and no schedule, so a
        # problem with the property system must not stand between a person and
        # the drawing.
        if draw:
            drawn = draw_assessment(
                connection,
                assessment,
                chosen,
                zone_by_apartment=match.by_apartment,
                bands=resolve_bands(connection, pen),
                layer_name=layer,
                title="SELF TEST -- invented values",
            )
            typer.secho(
                drawn.describe(),
                fg=typer.colors.GREEN if drawn.complete else typer.colors.RED,
                bold=True,
            )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    typer.echo("")
    typer.secho(
        "Now look in Archicad: the zones should carry Sun Study values, and the "
        f"layer {layer!r} should hold one fill per zone plus a legend, in as many "
        "colours as there are bands. Wrong colours mean the pen mapping needs "
        "--pen; missing values mean the zone's classification does not carry the "
        "property.",
        fg=typer.colors.YELLOW,
    )


def _synthetic_assessment(
    zones: Sequence[ArchicadZone], bands: Sequence[BandStyle]
) -> tuple[Any, Any]:
    """Invented results for real zones, one per band, cycling.

    Every band gets used so a single glance at the plan checks the whole pen
    mapping. Values sit in the middle of each band rather than on its edge, so
    a rounding disagreement cannot make the test look like a banding bug.
    """
    from sun_study.archicad.write import ApartmentMatch
    from sun_study.rules.assessment import ApartmentResult
    from sun_study.rules.ruleset import Continuity

    lower = 0.0
    midpoints: list[float] = []
    for band in bands:
        upper = band.upper_minutes if band.upper_minutes != float("inf") else lower + 60.0
        midpoints.append(lower if upper <= lower else (lower + upper) / 2.0)
        lower = upper

    apartments = []
    for index, zone in enumerate(zones):
        minutes = midpoints[index % len(midpoints)]
        apartments.append(
            ApartmentResult(
                apartment_id=zone.guid,
                apartment_name=zone.label,
                living_room_minutes=minutes,
                open_space_minutes=None,
                governing_minutes=minutes,
                meets_minimum=minutes >= 120.0,
                receives_no_sunlight=minutes <= 0.0,
                counted=True,
                note="SELFTEST",
            )
        )

    counted = len(apartments)
    meeting = sum(1 for a in apartments if a.meets_minimum)
    assessment = BuildingAssessment(
        ruleset_name="SELFTEST",
        ruleset_version="0",
        area_key="sydney_metro",
        area_label="Self test",
        minimum_minutes=120.0,
        continuity=Continuity.CUMULATIVE,
        apartments=tuple(apartments),
        counted_total=counted,
        meeting_minimum=meeting,
        with_no_sunlight=sum(1 for a in apartments if a.receives_no_sunlight),
        compliant_share=meeting / counted if counted else 0.0,
        no_sunlight_share=0.0,
        required_share=0.7,
        maximum_no_sunlight_share=0.15,
    )
    match = ApartmentMatch({zone.guid: zone.guid for zone in zones}, (), ())
    return assessment, match


@app.command("archicad-run")
def archicad_run(
    timezone: Annotated[
        str, typer.Option("--timezone", "-z", help="IANA timezone, e.g. Australia/Sydney.")
    ],
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            help=(
                "Seconds to wait for any one Archicad command before giving "
                "up. Only the IFC export comes near it; raise it if a big "
                "project stops partway with 'Archicad did not answer'."
            ),
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    area: Annotated[
        str,
        typer.Option("--area", help="Which criterion applies: sydney_metro (2h) or other (3h)."),
    ] = "sydney_metro",
    ruleset: Annotated[
        str, typer.Option("--ruleset", help="Built-in ruleset name, or a path to a YAML file.")
    ] = "nsw_adg",
    year: Annotated[int, typer.Option("--year", help="Which year's assessment day to use.")] = 2024,
    date: Annotated[
        str | None,
        typer.Option("--date", "--day", help=DAY_HELP),
    ] = None,
    min_sun_angle: Annotated[
        float | None,
        typer.Option("--min-sun-angle", help=MIN_SUN_ANGLE_HELP),
    ] = None,
    living_room: Annotated[
        list[str] | None,
        typer.Option("--living-room", help="Zone name identifying a living room. Repeatable."),
    ] = None,
    livable_suffix: Annotated[
        str | None,
        typer.Option(
            "--livable-suffix",
            help="Openings whose ID ends with this are the living-room glazing, e.g. '_L'.",
        ),
    ] = None,
    balcony: Annotated[
        list[str] | None,
        typer.Option("--balcony", help="Name prefix identifying private open space. Repeatable."),
    ] = None,
    apartment_zone_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--apartment-zone-layer",
            help="Archicad layer whose zones are the apartments. Repeatable.",
        ),
    ] = None,
    apartment_zone_name: Annotated[
        list[str] | None,
        typer.Option(
            "--apartment-zone-name",
            help=(
                "Only zones with this name are apartments. Repeatable. Needed "
                "where a layer mixes dwellings and balconies -- one project has "
                "15 units named G08 and 20 balconies named BY together on "
                "'06 | Zone.Units', and a balcony counted as an apartment just "
                "looks like a flat with no living room."
            ),
        ),
    ] = None,
    apartment_storey: Annotated[
        list[str] | None,
        typer.Option(
            "--apartment-storey",
            help=(
                "Assess only the apartments on this storey -- name it, e.g. "
                "'LEVEL 04'. Repeatable. The rest of the building still shades "
                "what is measured; this only narrows what is measured."
            ),
        ),
    ] = None,
    open_space_zone_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--open-space-zone-layer",
            help="Archicad layer whose zones are private open space. Repeatable.",
        ),
    ] = None,
    open_space_zone_name: Annotated[
        list[str] | None,
        typer.Option(
            "--open-space-zone-name",
            help=(
                "Only zones with this name are private open space. Repeatable. "
                "Needed where one layer carries both, as '06 | Zone.Units' does "
                "with 15 units named G08 and 20 balconies named BY."
            ),
        ),
    ] = None,
    grid: Annotated[float, typer.Option("--grid", help="Sample grid spacing in metres.")] = 0.2,
    offset: Annotated[
        float, typer.Option("--offset", help="Outward sample offset from glazing, in metres.")
    ] = 0.05,
    exclude_above: Annotated[
        float | None,
        typer.Option(
            "--exclude-above",
            help=(
                "Drop geometry lying entirely above this height, in project "
                "metres. Hotlinked unit-type masters are parked overhead and "
                "export on the same layers as the real building, so nothing "
                "else separates them. The overhead warning reports the height "
                "to use."
            ),
        ),
    ] = None,
    write: Annotated[
        bool,
        typer.Option("--write/--no-write", help="Write the results back onto the project's Zones."),
    ] = False,
    reset_earlier: Annotated[
        bool,
        typer.Option(
            "--reset-earlier/--keep-earlier",
            help=(
                "With --write: a Zone that holds an earlier run's results and is not in "
                "this run is set back to not assessed, so a schedule never shows two "
                "runs as one. Say --keep-earlier when this run is deliberately of part "
                "of the project -- one building of two -- and the rest should keep "
                "what it has."
            ),
        ),
    ] = True,
    draw: Annotated[
        bool,
        typer.Option(
            "--draw/--no-draw",
            help=(
                "Draw the result on the floor plan: one coloured fill per apartment "
                "plus a legend, on a dedicated layer. Replaces the previous run's."
            ),
        ),
    ] = False,
    title_foot_mm: Annotated[
        float,
        typer.Option(
            "--title-foot-mm",
            help="Height kept clear along the bottom, for a master with its title block there.",
        ),
    ] = 0.0,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix",
            help=(
                "Leads the name of every layer, layer combination, surface, "
                "view and layout this run creates, so the output files itself "
                "where a reader expects it: 'Solar |' gives "
                "'Solar | Solar Analysis.Results'. Defaults to the solar "
                "analysis's own, 'Solar |' -- the shadow diagram, the sun "
                "views and the site analysis each file under their own; an "
                "office that numbers its groups gives its number. It is "
                "also how a rerun finds its own sheets to replace, so changing "
                "it leaves the last run's behind for you to delete by hand, "
                "and an empty one is refused."
            ),
        ),
    ] = None,
    layer: Annotated[
        str | None,
        typer.Option(
            "--layer",
            help=(
                "Archicad layer to draw the result on. Defaults to this tool's "
                "own, under --layer-prefix."
            ),
        ),
    ] = None,
    sheet: Annotated[
        bool,
        typer.Option(
            "--sheet/--no-sheet",
            help=(
                "Also make a Layout carrying one linked Drawing per storey that "
                "has fills. The Drawings stay linked, so re-running the study "
                "updates the sheet. Needs --draw."
            ),
        ),
    ] = False,
    sheet_name: Annotated[
        str | None,
        typer.Option(
            "--sheet-name",
            help=(
                "Name for the Layout that --sheet creates. Defaults to the "
                "tool's own name under --layer-prefix."
            ),
        ),
    ] = None,
    stats: Annotated[
        bool,
        typer.Option(
            "--stats/--no-stats",
            help=(
                "Write the study's numbers onto a sheet of their own: the "
                "settings that produced them beside the results, so the "
                "figures somebody quotes can be checked without opening the "
                "model. Reused by name, like every other layout."
            ),
        ),
    ] = True,
    layout_subset: Annotated[
        str,
        typer.Option(
            "--layout-subset",
            help=(
                "Layout Book subset the clock-time sheets are filed under, so "
                "they sit with the practice's own drawings of that kind rather "
                "than at the root of the book. Named, never created: the book "
                "is the office's structure. Empty, the default, leaves them at "
                "the root." + SUBSET_PATH_HELP
            ),
        ),
    ] = "",
    layout_after: LayoutAfter = AT_END,
    plan_combination: Annotated[
        str,
        typer.Option(
            "--plan-combination",
            help=(
                "The layer combination the plan sheets are drawn over -- the "
                "plan a reader expects to see under the sunlight. Defaults to "
                "--layer-combination. Without either, each run starts from "
                "whatever the last one left on screen, and over a few runs the "
                "sheets drift to showing the study and nothing under it."
            ),
        ),
    ] = "",
    adg_subset: Annotated[
        str,
        typer.Option(
            "--adg-subset",
            help=(
                "Layout Book subset for the sheets that are not a time of day "
                "-- the banded plan, the two-hour plan. Empty, the default, "
                "leaves them at the root." + SUBSET_PATH_HELP
            ),
        ),
    ] = "",
    series_worksheet: Annotated[
        str | None,
        typer.Option(
            "--series-worksheet",
            help=(
                "Draw the nine-to-three series into this Worksheet: one small "
                "plan per instant, the sun patch on the floor of each "
                "apartment. The worksheet must already exist -- one created "
                "through the API cannot be opened in the same session -- and "
                "it is regenerated in full on every run."
            ),
        ),
    ] = None,
    patch_grid: Annotated[
        float | None,
        typer.Option(
            "--patch-grid",
            help=(
                "Grid spacing in metres for the floor patch. Enables the "
                "patch, which is a second ray-cast pass and roughly doubles "
                "the run. Implied by --series-worksheet."
            ),
        ),
    ] = None,
    see_through_glass: Annotated[
        int | None, typer.Option("--see-through-glass", help=SEE_THROUGH_GLASS_HELP)
    ] = None,
    plan_instant: Annotated[
        list[str] | None,
        typer.Option(
            "--plan-instant",
            help=(
                "Draw the sun patch on the floor plan at this time, e.g. "
                "'12:00'. Repeatable, one layer per instant, with the assessed "
                "area outlined and the lit areas annotated. This is the study "
                "drawing; --draw is the whole-day summary."
            ),
        ),
    ] = None,
    sheets: Annotated[str, typer.Option("--sheets", help=SHEETS_HELP)] = "each",
    plan_ground: Annotated[
        float | None,
        typer.Option(
            "--plan-ground",
            help=(
                "Assess and draw the open ground at this height, in project "
                "metres -- solar access to the public domain and communal "
                "open space. Building footprints are removed, so what is "
                "banded is ground somebody can stand on."
            ),
        ),
    ] = None,
    plan_bands: Annotated[
        bool,
        typer.Option(
            "--plan-bands/--no-plan-bands",
            help=(
                "Draw the whole day banded by hours of sun on the floor, with "
                "a legend carrying each band's area and share -- the reference "
                "study's own summary sheet. Implies --patch-grid."
            ),
        ),
    ] = False,
    on_sheet: Annotated[
        bool,
        typer.Option(
            "--on-sheet/--on-plan",
            help=(
                "Where the floor diagrams are drawn. On the sheet: the plan is "
                "placed on the layout as it stands and the study is drawn over "
                "it there, so the project gains no layers and no fills, and "
                "nothing waits on Archicad agreeing to save. On the plan is the "
                "older route, kept for a drawing that has to live in the model: "
                "fills on a floor-plan layer per diagram, with Element IDs a "
                "Schedule can total, which a layout element cannot carry. Needs "
                "--sheet, since on the sheet is the only place it is drawn."
            ),
        ),
    ] = True,
    plan_hours: Annotated[
        float | None,
        typer.Option(
            "--plan-hours",
            help=(
                "Draw the floor area receiving at least this many hours, as "
                "its own diagram. 2 is the ADG figure. Implies --patch-grid."
            ),
        ),
    ] = None,
    series_every: Annotated[
        int,
        typer.Option(
            "--series-every",
            help="Draw every Nth instant. 3 turns a 10 minute step into half-hourly.",
        ),
    ] = 3,
    master_layout: Annotated[
        str | None,
        typer.Option(
            "--master-layout",
            help=(
                "Master layout to build the sheet on. Archicad refuses to make "
                "a Layout without one. Without this you are asked which, from "
                "the project's masters."
            ),
        ),
    ] = None,
    layer_combination: Annotated[
        str | None,
        typer.Option(
            "--layer-combination",
            help=(
                "Export with this layer combination of the project's own, by "
                "name -- an office IFC export combination is usually the right "
                "one. It is copied onto the layers rather than activated, "
                "which nothing in the add-on can do, and the layers are put "
                "back afterwards. Without this the tool uses its own: every "
                "layer on except those named with --hide-layer."
            ),
        ),
    ] = None,
    renovation_filter: Annotated[
        str | None,
        typer.Option(
            "--renovation-filter",
            help=(
                "The renovation filter the model is read under, by its name in the "
                "Renovation palette or its GUID: shown in the 3D window for the export "
                "and put back after. Left out, the 3D window's own. The native export only."
            ),
        ),
    ] = None,
    require_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--require-layer",
            help=(
                "Stop unless this layer is visible when the export runs. "
                "Repeatable. Now a backstop rather than the first line of "
                "defence -- the run sets the layer state itself -- so this "
                "catches a combination that hides something the study needs."
            ),
        ),
    ] = None,
    hide_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--hide-layer",
            help=(
                "Layer to switch off in this tool's layer combinations, and so "
                "on the sheets it makes. Repeatable. For the project's own "
                "annotation layers, which clutter a study drawing without "
                "adding to it."
            ),
        ),
    ] = None,
    allow_georeference_mismatch: Annotated[
        bool,
        typer.Option(
            "--allow-georeference-mismatch",
            help=(
                "Continue when the live project and its export disagree about "
                "the site. For testing the Archicad round trip only -- the "
                "numbers it produces are not usable."
            ),
        ),
    ] = False,
    pen: Annotated[
        list[str] | None,
        typer.Option(
            "--pen",
            help=(
                "Override a band's fill pen as 'label=index', e.g. '2-3 hrs=42'. "
                "Repeatable. Pen indices mean whatever the project's pen table "
                "says, so the defaults are a guess and the run echoes what it used."
            ),
        ),
    ] = None,
    exclude_above_storey: Annotated[
        str | None,
        typer.Option(
            "--exclude-above-storey",
            help=(
                "Ignore everything standing above this storey -- name it, e.g. "
                "'LIFT OVERRUN'. What a building ends at is a storey, not a number: "
                "the number has to be looked up per project and a wrong one is "
                "invisible afterwards. Takes precedence over --exclude-above."
            ),
        ),
    ] = None,
    exclude_below_storey: Annotated[
        str | None,
        typer.Option(
            "--exclude-below-storey",
            help=(
                "Bottom of the band to keep -- name the storey the building starts "
                "at, e.g. '0.AHD'. The other end of --exclude-above-storey: a project "
                "can park its hotlink masters below the datum as well as above it, "
                "and a ceiling alone cannot reach those."
            ),
        ),
    ] = None,
    export_route: Annotated[
        str,
        typer.Option(
            "--export",
            help=(
                "Where the geometry comes from: 'auto' uses the add-on's own model "
                "and falls back to an IFC export, 'ifc' always exports an IFC, "
                "'native' refuses rather than fall back."
            ),
        ),
    ] = "auto",
    layers_as_shown: Annotated[
        bool,
        typer.Option(
            "--layers-as-shown",
            help=(
                "Export exactly what Archicad is showing and change nothing. For a "
                "project whose export set lives in a saved view rather than a named "
                "layer combination: open that view, then run this. The add-on cannot "
                "open a view itself before Archicad 27."
            ),
        ),
    ] = False,
    ifc_out: Annotated[
        Path | None,
        typer.Option("--ifc-out", help="Keep the exported IFC here instead of discarding it."),
    ] = None,
    csv_out: Annotated[
        Path | None, typer.Option("--csv", help="Write per-apartment results as CSV.")
    ] = None,
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Write per-apartment results as JSON.")
    ] = None,
) -> None:
    """Export the open project, assess it, and optionally write results back.

    The geometry travels by IFC rather than over the JSON API: that path is
    the one covered by tests and a golden file, and the export is the same
    file the office would produce by hand. Archicad's own answer about where
    the site is gets cross-checked against the export before any number is
    printed, so a lost or re-interpreted georeference stops the run.
    """
    banner()

    # Before anything is named. Every layer, combination, surface, view and
    # layout below is built from this prefix at the moment it is made, so it
    # has to be settled before the first of them -- and a bad one is a usage
    # error, not a traceback four minutes into a run.
    try:
        naming.set_prefix(layer_prefix, default=naming.SOLAR_PREFIX)
        sheet_layout.keep_foot_clear(title_foot_mm)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--layer-prefix") from error

    # Likewise the day: on any but the ruleset's own it goes into every name,
    # the property group included, so a summer run stands beside the
    # midwinter one instead of over it.
    rules = _ruleset_for(ruleset, date=date, min_sun_angle=min_sun_angle)

    connection = _connect(port, timeout)
    typer.echo(describe_connection(connection))
    # After the connection, because the names follow the prefix and a run
    # told to name its output afresh (D223) has it changed as it connects.
    layer = layer or default_layer_name()
    sheet_name = sheet_name or naming.named(naming.GROUP_WORD)
    exclude_above, exclude_below = _storey_band(
        port, timeout, above=exclude_above_storey, below=exclude_below_storey, metres=exclude_above
    )

    typer.echo("")

    config = scene_config(
        timezone=timezone,
        living_room=living_room,
        livable_suffix=livable_suffix,
        balcony=balcony,
        apartment_zone_layer=apartment_zone_layer,
        apartment_zone_name=apartment_zone_name,
        apartment_storey=apartment_storey,
        open_space_zone_layer=open_space_zone_layer,
        open_space_zone_name=open_space_zone_name,
        grid=grid,
        offset=offset,
        exclude_above=exclude_above,
        exclude_below=exclude_below,
        # A series needs the patch, so asking for one is asking for both.
        patch_grid=patch_grid
        or (
            DEFAULT_PATCH_GRID_M
            if (series_worksheet or plan_instant or plan_bands or plan_hours)
            else None
        ),
        see_through_glass=see_through_glass,
    )

    with tempfile.TemporaryDirectory(prefix="sun-study-") as scratch:
        destination = ifc_out or Path(scratch) / "archicad-export.ifc"
        try:
            location = read_geo_location(connection)
            typer.echo(f"  exporting IFC to {destination} ...")
            cleared = clear_selection(connection)
            if cleared:
                typer.secho(
                    f"  cleared a selection of {cleared} element(s) first: with one "
                    f"in place the translator exports the selection alone, and the "
                    f"run would analyse an empty model",
                    fg=typer.colors.YELLOW,
                )
            # The translator exports what is *shown*, so the layer state is an
            # input to every number below. It is set here and put back after,
            # rather than checked and complained about: what somebody left on
            # screen is not a decision about the study.
            # What is on screen, untouched, when asked for. A project may keep
            # its export set in a saved view rather than a named layer
            # combination -- Kogarah keeps it in one called Lumion -- and a
            # view's layer state cannot be read or applied through the add-on
            # before Archicad 27. So the run borrows the state a person has
            # already chosen rather than composing one of its own.
            with export_state(
                connection,
                combination=layer_combination,
                as_shown=layers_as_shown,
                # What the study needs on regardless of what the base shows:
                # neither of the reference project's own export combinations
                # shows its zone layers, and an export with no IfcSpace in it
                # reports no apartments at all.
                require=(
                    *(apartment_zone_layer or []),
                    *(open_space_zone_layer or []),
                    *(require_layer or []),
                ),
                hide=tuple(hide_layer or ()),
            ) as plan:
                typer.echo(plan.describe())
                # Still worth asking, and now about the state actually in force:
                # a layer the combination itself hides is a real problem, and one
                # Archicad has never heard of is a typo.
                _warn_if_zone_layers_hidden(
                    connection, [*(apartment_zone_layer or []), *(open_space_zone_layer or [])]
                )
                # Separately, because a missing context layer is not a missing
                # apartment: the run would succeed and simply overstate the sun.
                _warn_if_zone_layers_hidden(
                    connection, require_layer or [], role="layers named by --require-layer"
                )
                exported = _export_by_route(
                    connection, destination, export_route, renovation_filter
                )
                _refuse_stale_export(exported, plan.hidden)
        except ArchicadError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error

        try:
            result = run_assessment(
                exported,
                timezone=timezone,
                ruleset=rules,
                area=area,
                year=year,
                scene_config=config,
            )
        except GeoreferencingError as error:
            typer.secho(f"Georeferencing error: {error}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        except SceneConfigError as error:
            # A sentence, as `massing` gives. A storey named 'LEVEL 04' on a
            # project that calls it 'LEVEL 04 (5)' is a typo, and the message
            # already lists the storeys the apartments are on; under a
            # traceback nobody reads that far.
            typer.secho(f"Scene setting error: {error}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        except RulesetError as error:
            typer.secho(f"Ruleset error: {error}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error

        # Before any number reaches the screen. A mismatch here means the two
        # halves of this run describe different sites, and every figure below
        # would be plausible and wrong.
        try:
            cross_check_georeferencing(location, result.model)
            typer.secho(
                "  georeferencing cross-check passed: the live project and its "
                "export place the site alike",
                fg=typer.colors.GREEN,
            )
        except ArchicadError as error:
            if not allow_georeference_mismatch:
                typer.secho(str(error), fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error
            typer.secho(str(error), fg=typer.colors.YELLOW, err=True)
            typer.secho(
                "  CONTINUING ANYWAY because --allow-georeference-mismatch was "
                "given. Every figure below is computed from a site the two "
                "sources disagree about. Do not quote any of it.",
                fg=typer.colors.RED,
                bold=True,
            )
        typer.echo("")
        report_assessment(result, timezone=timezone, area=area, csv_out=csv_out, json_out=json_out)

        partial = False
        if write or draw or plan_instant or plan_bands or plan_hours or plan_ground is not None:
            # One join, shared. Two independent ones would agree almost always,
            # and the time they did not would be a diagram whose colours
            # belonged to the neighbouring apartments.
            try:
                match = match_apartments(connection, result.assessment)
            except ArchicadError as error:
                typer.secho(str(error), fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error

        if write:
            typer.echo("")
            who = licence.licensee()
            try:
                written = write_assessment(
                    connection,
                    result.assessment,
                    match=match,
                    licensee=who,
                    reset_earlier=reset_earlier,
                )
            except ArchicadError as error:
                # Not fatal when a drawing was also asked for. A fill is
                # geometry on a layer: it needs no property, no classification
                # and no schedule. An earlier version exited here, so a run
                # asking for --write --draw against a project that had never
                # had init-properties produced neither the values nor the
                # picture, and the picture was the part that needed nothing.
                typer.secho(str(error), fg=typer.colors.RED, err=True)
                drawings = (
                    draw
                    or plan_instant
                    or plan_bands
                    or plan_hours
                    or plan_ground is not None
                    or series_worksheet
                    or stats
                )
                if not drawings:
                    raise typer.Exit(code=2) from error
                # The plans and sheets need no properties either (D224).
                typer.secho(
                    "  Continuing to the drawings, which need no properties.",
                    fg=typer.colors.YELLOW,
                )
                partial = True
            else:
                report_write(connection, written)
                if not written.complete:
                    partial = True
                    typer.secho(
                        "  The project now holds a partial set of results. Schedules "
                        "built on them will be missing rows.",
                        fg=typer.colors.RED,
                    )
            # Every verdict kept inside the project too, the hotlinked
            # apartments' with the rest, for an IFC export run later (D185).
            try:
                kept = store_assessment(connection, result.assessment, match=match, licensee=who)
            except ArchicadError as error:
                typer.secho(
                    "  the results were not kept in the project for a later IFC export "
                    f"({error}); install the current add-on",
                    fg=typer.colors.YELLOW,
                )
            else:
                typer.echo(f"  kept {kept} apartments' results in the project for the IFC export")

        # One clearing out and one folder for the whole run, before any sheet
        # is made: the sheet-building steps would otherwise delete each
        # other's work and file their views separately.
        #
        # Before the first of them, which is --draw's. It stood after it until
        # 21 September 2026, and the clearing goes by the tool's own prefix:
        # so the per-flat sheet was made, and removed seconds later as "the
        # previous run", on every run that asked for it beside any other plan
        # -- which is what the window asks for by default. The console said
        # "removed 1 views and layouts" on a project that had none.
        view_folder = ""
        if sheet:
            gone, left = remove_previous(connection)
            view_folder = next_view_folder(connection)
            typer.echo("")
            typer.echo(f"  views go in {view_folder!r}")
            if gone:
                typer.echo(f"  removed {gone} views and layouts from the previous run")
            if left:
                typer.secho(
                    f"  {left} could not be removed and are still there. A View "
                    f"a placed Drawing points at cannot be deleted, and Archicad "
                    f"reports success either way.",
                    fg=typer.colors.YELLOW,
                )

        if draw:
            typer.echo("")
            try:
                styles = resolve_bands(connection, pen)
                # The balcony Zones, joined the same way the apartments are.
                owners = dict(result.scene.open_space_owners)
                found = elements_by_ifc_ids(connection, list(owners))
                balconies = {
                    guids[0]: owners[element_id]
                    for element_id, guids in found.items()
                    if len(guids) == 1
                }
                drawn = draw_assessment(
                    connection,
                    result.assessment,
                    read_zones(connection),
                    zone_by_apartment=match.by_apartment,
                    bands=styles,
                    layer_name=layer,
                    title=f"Solar access {result.assessment.ruleset_identifier}",
                    open_space_by_zone=balconies,
                )
            except ArchicadError as error:
                # The plans and sheets after it are still made (D224).
                typer.secho(f"  the per-flat fills were not drawn: {error}", fg=typer.colors.RED)
                partial = True
            else:
                partial = partial or not drawn.complete
                typer.secho(
                    drawn.describe(),
                    fg=typer.colors.GREEN if drawn.complete else typer.colors.RED,
                    bold=True,
                )
                typer.echo("  band to pen: " + ", ".join(f"{b.label}={b.fill_pen}" for b in styles))
                typer.secho(
                    "  Check the colours against the project's pen table. A wrong pen "
                    "index draws a plausible diagram in the wrong colours.",
                    fg=typer.colors.YELLOW,
                )
                if sheet:
                    report_layout(
                        connection,
                        drawn.storeys,
                        name=sheet_name,
                        master=master_layout,
                        # Inside the 5 m the model's own key stands off at,
                        # so the sheet does not carry a cut piece of it.
                        zoom=assessed_extent(
                            read_zones(connection), match, margin_m=STOREY_MARGIN_M
                        ),
                        subset=adg_subset or "",
                        layout_after=layout_after,
                        key=_apartment_key(result.assessment, styles),
                        key_title="Hours of sun to each apartment",
                    )

        # Only with sheets: on the sheet is the only place that route draws,
        # and a run that asked for no sheets still wants its diagram somewhere.
        paper = PaperSink() if on_sheet and sheet else None

        if plan_instant:
            typer.echo("")
            partial = (
                report_penetration(
                    connection,
                    result,
                    wanted=plan_instant,
                    match=match,
                    layer_prefix=layer,
                    paper=paper,
                    sheets=sheet,
                    master_layout=master_layout,
                    folder=view_folder,
                    also_hide=tuple(hide_layer or ()),
                    instant_subset=layout_subset,
                    analysis_subset=adg_subset,
                    layout_after=layout_after,
                    sheets_mode=sheets,
                    base_combination=plan_combination or layer_combination or "",
                )
                or partial
            )

        if plan_ground is not None:
            typer.echo("")
            partial = (
                report_ground(
                    connection,
                    result,
                    level_m=plan_ground,
                    match=match,
                    layer_prefix=layer,
                    spacing_m=patch_grid or DEFAULT_PATCH_GRID_M,
                )
                or partial
            )

        if plan_bands or plan_hours:
            typer.echo("")
            partial = (
                report_area_bands(
                    connection,
                    result,
                    match=match,
                    layer_prefix=layer,
                    paper=paper,
                    bands=plan_bands,
                    hours=plan_hours,
                    csv_out=csv_out,
                    sheets=sheet,
                    master_layout=master_layout,
                    folder=view_folder,
                    also_hide=tuple(hide_layer or ()),
                    storeys=sorted(
                        {
                            zone.storey_index
                            for zone in read_zones(connection)
                            if zone.guid in set(match.by_apartment.values())
                            and zone.storey_index is not None
                        }
                    ),
                    zoom=assessed_extent(read_zones(connection), match, margin_m=10.0),
                    instant_subset=layout_subset,
                    analysis_subset=adg_subset,
                    layout_after=layout_after,
                    base_combination=plan_combination or layer_combination or "",
                )
                or partial
            )

        if series_worksheet:
            typer.echo("")
            partial = (
                report_series(
                    connection,
                    result,
                    worksheet_name=series_worksheet,
                    every=series_every,
                    layer_name=layer,
                )
                or partial
            )

        # Last, so the sheet carries the run that actually happened rather
        # than the one that was asked for.
        if stats:
            typer.echo("")
            try:
                report_statistics(
                    connection,
                    result,
                    master_layout=master_layout,
                    sheet_name=naming.named("Sun Study Summary"),
                    subset=adg_subset,
                    layout_after=layout_after,
                )
            except ArchicadError as error:
                typer.secho(f"  statistics sheet: {error}", fg=typer.colors.YELLOW, err=True)
                partial = True

    typer.echo("")
    typer.secho(DISCLAIMER, fg=typer.colors.YELLOW)
    if partial:
        # A non-zero exit so a partial write cannot pass unnoticed in a script.
        raise typer.Exit(code=asking.PARTIAL_EXIT)


#: How often a run looks to see whether it has been asked to stop. Idle cost
#: is one ``stat`` a quarter second against a study measured in minutes, and
#: the delay a person feels after pressing Stop is this plus whatever Archicad
#: call is in flight.
STOP_POLL_SECONDS = 0.25


def listen_for_stop() -> None:
    """Turn a stop request into an exception, so the ``finally`` blocks run.

    The window's Stop button exists to get somebody out of a six-minute run,
    and a run holds the project's layer state open: ``export_state`` forces on
    what the export needs and puts every layer back in a ``finally``. A
    process that is simply killed never reaches it, and the project is left
    showing the export's layers with nothing to say so -- the tool's one
    guarantee about somebody else's file, lost in exactly the situation it was
    written for.

    No default does the right thing, and neither does the obvious fix. On
    Windows ``terminate()`` is ``TerminateProcess``, which runs nothing at
    all; on POSIX the default ``SIGTERM`` disposition ends the process without
    unwinding. The Windows way to *ask* is a console control event -- and the
    packaged app is windowed, has no console, and so cannot send one. Measured:
    the run was killed at the twenty-second deadline, layers as the export had
    left them.

    So the window writes a file and the run watches for it, on a thread whose
    only job is to call ``interrupt_main`` when it appears. That raises
    ``KeyboardInterrupt`` in the main thread -- the one exception every ``with``
    in this package is already correct about, because Ctrl-C at a terminal has
    always been able to interrupt a run this way -- and works the same
    packaged or not, console or none.

    The signal handlers are kept for the terminal case, where a stop can also
    arrive as ``SIGTERM`` from something that is not this window.

    What it costs is a delay, and where the delay comes from is worth knowing.
    A pending interrupt is delivered between bytecodes, so it lands at the end
    of whatever call is in flight -- immediately during the ray-casting,
    within an Archicad round trip during the drawing, and not until the
    translator returns during the IFC export, which is the minutes-long one.
    Measured on Windows: a main thread inside a single ``time.sleep(10)`` does
    not see it until all ten seconds are up, while one doing work takes it in
    1.01. Hence the deadline in ``runner``, and the escalation behind it.
    """

    def interrupted(number: int, frame: object) -> None:
        raise KeyboardInterrupt(f"stopped by signal {number}")

    for name in ("SIGTERM", "SIGBREAK", "SIGINT"):
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            signal.signal(number, interrupted)
        except (OSError, ValueError):  # pragma: no cover - not on the main thread
            pass

    asked = os.environ.get(STOP_FILE_VAR)
    if not asked:
        return
    stop_file = Path(asked)

    def watch() -> None:
        while not stop_file.exists():
            time.sleep(STOP_POLL_SECONDS)
        _thread.interrupt_main()

    threading.Thread(target=watch, daemon=True, name="sun-study-stop").start()


#: The three days a NSW shadow diagram set is drawn for, and the hours across
#: each. Midwinter is what the controls turn on; the equinox and midsummer are
#: what a council asks for alongside it. Defaults rather than constants: a DCP
#: that wants another day says so on the command line.
DEFAULT_SHADOW_DATES = "06-21,09-21,12-21"
DEFAULT_SHADOW_HOURS = "9,10,11,12,13,14,15"


def _shadow_moments(
    dates: str, hours: str, year: int, timezone: str
) -> tuple[list[dt.datetime], list[str]]:
    """The instants to draw, and what each is called on its sheet.

    Labels are the reference sheets' own -- ``9AM``, ``12PM``, ``3PM`` -- and
    are built here rather than formatted at the drawing end, so the caption on
    a sheet, the layer a colleague switches on and the Element ID a schedule
    totals cannot disagree about which hour is which.
    """
    zone = resolve_timezone(timezone)
    moments: list[dt.datetime] = []
    labels: list[str] = []
    for day in (part.strip() for part in dates.split(",") if part.strip()):
        try:
            month, number = (int(piece) for piece in parse_day(day).split("-"))
        except ValueError as bad:
            raise typer.BadParameter(
                f"--shadow-date takes winter, equinox, summer or MM-DD, comma separated. "
                f"{day!r} is none of those."
            ) from bad
        for text in (part.strip() for part in hours.split(",") if part.strip()):
            try:
                hour, minute = _hour_and_minute(text)
            except ValueError as bad:
                raise typer.BadParameter(
                    f"--shadow-hour takes hours or times such as 9:30, comma separated. "
                    f"{text!r} is not one."
                ) from bad
            moments.append(dt.datetime(year, month, number, hour, minute, tzinfo=zone))
            twelve = hour if hour <= 12 else hour - 12
            past = f":{minute:02d}" if minute else ""
            labels.append(f"{twelve}{past}{'AM' if hour < 12 else 'PM'}")
    return moments, labels


def _hour_and_minute(text: str) -> tuple[int, int]:
    """``9`` or ``09:30`` as an hour and a minute of the day (D186)."""
    hour_text, _colon, minute_text = text.strip().partition(":")
    hour, minute = int(hour_text), int(minute_text or 0)
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError(text)
    return hour, minute


def _shadow_source_rules(
    baselines: Sequence[str], scenarios: Sequence[str]
) -> tuple[ShadowSourceRule, ...]:
    """Parse ``--shadow-source`` and ``--shadow-scenario`` into legend rows.

    ``"Future Context=Site Context.Future buildings"`` -- the legend row's
    own words on the left, and on the right whatever finds its geometry: a
    layer name, or a prefix of an Element ID. Either is tried, because which
    of the two a practice has filled in is not something to assume. On the
    Crows Nest model the massings are separated by layer and carry no Element
    ID at all.

    Two flags rather than one with a role in it, because the role is not a
    detail of a source: it decides whether that source's shadow is charged
    against the ones before it or against all of them, and a sheet whose SEARs
    massing was silently treated as a baseline is wrong in a way nobody
    reading it could catch. Baselines are drawn first whatever order the two
    flags were interleaved in; within a role, the order given is the order
    drawn, back to front.
    """
    rules: list[ShadowSourceRule] = []
    for role, given in ((BASELINE, baselines), (SCENARIO, scenarios)):
        for text in given:
            label, separator, prefixes = text.partition("=")
            if not separator:
                # A bare name is the legend row *and* what finds it. With
                # --shadow-from-views that is the ordinary case -- the view is
                # already called "EXISTING NEIGHBOURING BUILDINGS", and making
                # somebody type it twice invites the two to drift apart.
                label, prefixes = text, text
            if not label.strip() or not prefixes.strip():
                raise typer.BadParameter(
                    f"{text!r} is not LABEL=SELECTOR. Write it as "
                    f'"Future Context=Site Context.Future buildings" -- the '
                    f"legend row on the left, and on the right the layer name or "
                    f"Element ID prefix that finds its geometry."
                )
            wanted = tuple(part.strip() for part in prefixes.split(",") if part.strip())
            rules.append(
                ShadowSourceRule(
                    key=label.strip(),
                    label=label.strip(),
                    selectors=wanted,
                    role=role,
                )
            )
    keys = [rule.key.casefold() for rule in rules]
    duplicated = sorted({key for key in keys if keys.count(key) > 1})
    if duplicated:
        raise typer.BadParameter(
            f"Two shadow sources are called {duplicated}. The name is the layer "
            f"fragment and the Element ID segment, so it has to be unique."
        )
    return tuple(rules)


def _published(folder: Path, wanted: str) -> Path:
    """The file a Publisher Set wrote for one view.

    Matched loosely on the stem, because Publisher decorates a name with
    whatever the set's naming rule says -- an index, the project ID, the
    view's own prefix -- and a run that failed because the office numbers its
    output would be this tool having an opinion about somebody else's naming.
    An ambiguous match is refused rather than guessed: picking the wrong file
    puts the wrong massing on a legend row, and the sheet still looks right.
    """

    def tidy(text: str) -> str:
        return " ".join(text.split()).casefold()

    if not folder.is_dir():
        raise typer.BadParameter(
            f"{folder} is not a folder. --shadow-from-views wants the directory a "
            f"Publisher Set wrote its IFCs into."
        )
    files = sorted(folder.glob("*.ifc"))
    if not files:
        raise typer.BadParameter(
            f"No .ifc in {folder}. Check the Publisher Set actually published, and "
            f"that its format is IFC rather than PDF."
        )
    target = tidy(wanted)
    found = [f for f in files if tidy(f.stem) == target] or [
        f for f in files if target in tidy(f.stem)
    ]
    if not found:
        raise typer.BadParameter(
            f"No published file matches the view {wanted!r} in {folder}. Found: "
            + ", ".join(f.stem for f in files[:12])
        )
    if len(found) > 1:
        raise typer.BadParameter(
            f"{len(found)} published files match the view {wanted!r}: "
            + ", ".join(f.stem for f in found[:6])
            + ". Name it exactly -- the wrong file here is the wrong massing on a "
            "legend row, and the sheet would still look right."
        )
    return found[0]


@app.command("shadows")
def shadows(
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    timezone: Annotated[str, typer.Option("--timezone")] = "Australia/Sydney",
    year: Annotated[int, typer.Option("--year")] = 2024,
    shadow_date: Annotated[
        str, typer.Option("--shadow-date", help="Days to draw, MM-DD, comma separated.")
    ] = DEFAULT_SHADOW_DATES,
    shadow_hour: Annotated[
        str,
        typer.Option("--shadow-hour", help="Hours, or times such as 9:30, comma separated."),
    ] = DEFAULT_SHADOW_HOURS,
    subject_layer: Annotated[
        list[str] | None, typer.Option("--subject-layer", help="Layers that are the proposal.")
    ] = None,
    context_layer: Annotated[
        list[str] | None, typer.Option("--context-layer", help="Layers that already stand.")
    ] = None,
    shadow_edge: Annotated[
        float,
        typer.Option(
            "--shadow-edge",
            help=(
                "How close a drawn outline is brought to the true shadow edge, in "
                "metres. The boundary is found by bisecting against the geometry "
                "rather than followed along cell edges, so it runs at whatever angle "
                "the sun makes instead of as a staircase. 0 draws on cell edges."
            ),
        ),
    ] = 0.001,
    shadow_favourite: Annotated[
        str | None,
        typer.Option(
            "--shadow-favourite",
            help=(
                "Name of a Fill Favorite to draw the shadows with. The way to get a "
                "fill with no contour and the project's own fill type: CreateHatches "
                "has a contour pen and no switch to turn the contour off, so a "
                "contour-less fill has to come from a Favorite made by hand."
            ),
        ),
    ] = None,
    shadow_terrain_floor: Annotated[
        float | None,
        typer.Option(
            "--shadow-terrain-floor",
            help=(
                "Ignore terrain below this level. A survey often runs past the "
                "neighbourhood into ground tens of metres lower, and a shadow reaching "
                "it falls that far and runs on for hundreds of metres -- right "
                "arithmetically, and not what the sheet is asking."
            ),
        ),
    ] = None,
    shadow_from_views: Annotated[
        Path | None,
        typer.Option(
            "--shadow-from-views",
            help=(
                "Folder of per-view IFCs written by a Publisher Set. Sources then name "
                "views rather than layers, and Archicad decides what is in each -- "
                "layers, renovation filter and all. The only route that can reproduce "
                "views which differ by renovation filter."
            ),
        ),
    ] = None,
    shadow_terrain: Annotated[
        list[str] | None,
        typer.Option(
            "--shadow-terrain",
            help=(
                "Layer or ID prefix of the ground the shadows land ON. Repeatable. "
                "Terrain is the receiver, never an occluder -- as an occluder it makes "
                "the whole sheet solid grey."
            ),
        ),
    ] = None,
    shadow_source: Annotated[
        list[str] | None,
        typer.Option(
            "--shadow-source",
            help=(
                'A legend row that will be there, as "LABEL=layer or ID prefix,...". '
                "Repeatable. These accumulate: each is charged only for ground the "
                "earlier ones had not already darkened."
            ),
        ),
    ] = None,
    shadow_scenario: Annotated[
        list[str] | None,
        typer.Option(
            "--shadow-scenario",
            help=(
                'A legend row that might be there, as "LABEL=layer or ID prefix,...". '
                "Repeatable. Each is cast against every --shadow-source and against "
                "no other scenario, so two scenarios overlap -- which is the comparison."
            ),
        ),
    ] = None,
    require_layer: Annotated[list[str] | None, typer.Option("--require-layer")] = None,
    hide_layer: Annotated[list[str] | None, typer.Option("--hide-layer")] = None,
    layer_combination: Annotated[str | None, typer.Option("--layer-combination")] = None,
    renovation_filter: Annotated[
        str | None,
        typer.Option(
            "--renovation-filter",
            help=(
                "The renovation filter the model is read under, by its name in the "
                "Renovation palette or its GUID: shown in the 3D window for the export "
                "and put back after. Left out, the 3D window's own. The native export only."
            ),
        ),
    ] = None,
    exclude_above: Annotated[
        float | None,
        typer.Option(
            "--exclude-above",
            help=(
                "Drop geometry lying entirely above this height, in project metres. "
                "Prefer --exclude-above-storey: a storey is a sentence about the "
                "building, a metre figure is a number to look up and get wrong."
            ),
        ),
    ] = None,
    exclude_above_storey: Annotated[
        str | None,
        typer.Option(
            "--exclude-above-storey",
            help=(
                "Top of the band to keep -- name the storey the building ends at, "
                "e.g. 'LIFT OVERRUN'. Takes precedence over --exclude-above."
            ),
        ),
    ] = None,
    exclude_below_storey: Annotated[
        str | None,
        typer.Option(
            "--exclude-below-storey",
            help=(
                "Bottom of the band to keep -- name the storey the building starts "
                "at, e.g. '0.AHD'. Hotlink masters parked below the datum are not "
                "reachable by a ceiling however it is set."
            ),
        ),
    ] = None,
    shadow_datum: Annotated[
        float | None,
        typer.Option("--shadow-datum", help="Level the shadows land on. Default: project zero."),
    ] = None,
    shadow_grid: Annotated[
        float, typer.Option("--shadow-grid", help="Sample spacing on the shadow plane, metres.")
    ] = 1.0,
    shadow_margin: Annotated[
        float, typer.Option("--shadow-margin", help="How far past the site to grid, metres.")
    ] = SHADOW_MARGIN_M,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix",
            help=(
                "What every layer, view and sheet the shadow diagram makes is "
                "named under. Defaults to 'Shadow |', the shadow diagram's own, "
                "so it stands apart from the apartment results under 'Solar |'."
            ),
        ),
    ] = None,
    draw: Annotated[
        bool,
        typer.Option("--draw/--no-draw", help="Draw the fills into the project."),
    ] = False,
    sheet: Annotated[
        bool, typer.Option("--sheet/--no-sheet", help="Build views and layouts from the fills.")
    ] = False,
    shadow_storey: Annotated[int, typer.Option("--shadow-storey")] = 0,
    shadow_all_hours: Annotated[
        bool,
        typer.Option(
            "--shadow-all-hours/--no-shadow-all-hours",
            help=(
                "Also draw the designed building's own shadow at every hour on one "
                "plan, as outlines labelled by hour, with a view and a sheet per "
                "day. The designed building is the PROPOSED row, or the last "
                "--shadow-scenario."
            ),
        ),
    ] = False,
    shadow_all_hours_colour: Annotated[
        str,
        typer.Option(
            "--shadow-all-hours-colour",
            help=(
                "The colour of the every-hour drawing, red or blue: each hour a 25 % "
                "drafting fill in the pen nearest it, no outline."
            ),
        ),
    ] = "red",
    shadow_all_hours_only: Annotated[
        bool,
        typer.Option(
            "--shadow-all-hours-only/--no-shadow-all-hours-only",
            help=(
                "Draw the designed building's every-hour drawing and nothing else: no "
                "fill, view or sheet per hour. What the fills are for beside the stacked "
                "3D Documents of shadow-plans, which draw the comparison with the "
                "neighbours. Implies --shadow-all-hours."
            ),
        ),
    ] = False,
    see_through_glass: Annotated[
        int | None, typer.Option("--see-through-glass", help=SEE_THROUGH_GLASS_HELP)
    ] = None,
    drawing_scale: Annotated[
        float | None,
        typer.Option(
            "--drawing-scale",
            help=(
                "The scale the shadow views are drawn at. Left out, each hour's sheet is "
                "1:1000 and the every-hour sheet the largest standard scale its shadows "
                "fit the sheet at."
            ),
        ),
    ] = None,
    master_layout: Annotated[str | None, typer.Option("--master-layout")] = None,
    pen_set: Annotated[
        str | None,
        typer.Option(
            "--pen-set",
            help="The pen set the sheets' views pin and their drawings print in, by name. "
            "Left out, the model's active one.",
        ),
    ] = None,
    shadow_subset: Annotated[
        str | None,
        typer.Option(
            "--shadow-subset",
            help="File the sheets under this Layout Book subset." + SUBSET_PATH_HELP,
        ),
    ] = None,
    layout_after: LayoutAfter = AT_END,
    sheets: Annotated[str, typer.Option("--sheets", help=SHEETS_HELP)] = SHADOW_SHEETS,
    export_route: Annotated[
        str,
        typer.Option(
            "--export",
            help=(
                "Where the geometry comes from: 'native' uses the add-on's own model "
                "and refuses rather than fall back, 'auto' falls back to an IFC "
                "export, 'ifc' always exports an IFC."
            ),
        ),
    ] = "native",
    ifc_out: Annotated[
        Path | None,
        typer.Option("--ifc-out", help="Keep the exported model here instead of discarding it."),
    ] = None,
    ifc_in: Annotated[
        Path | None,
        typer.Option(
            "--ifc-in", help="Analyse this model file (IFC or native) instead of exporting."
        ),
    ] = None,
) -> None:
    """Shadow diagrams: what already stands, and what the proposal adds.

    Draws nothing without being asked. ``--draw`` puts the fills in and
    ``--sheet`` builds the views and layouts from them; with neither, this
    exports, measures and prints the areas -- which is the cheap way to find
    out whether the layers are named right before anything at all is created
    in somebody's project.

    The split is the point. Two ray casts per instant, one with the proposal
    in the scene and one without, and the difference is what the proposal is
    answerable for. See ``core.shadow``.

    ``--ifc-in`` analyses a file already on disk and never touches Archicad's
    layers. The export is minutes and everything after it is seconds, so
    settling a datum, a grid or a set of hours by re-exporting each time is
    most of an afternoon. Pair it with ``--ifc-out`` on the first run and
    every run after that is quick. It is the same geometry either way -- what
    is skipped is producing it, not reading it -- but the file is a snapshot:
    a model edited since it was written is not the model being drawn, and
    nothing here can tell.

    The geometry comes from the add-on's own model by default (``--export
    native``), not an IFC: the same file the other studies read, a fraction
    of the size, and already in the project's frame. ``--shadow-from-views``
    is the exception, since what it reads is what Publisher wrote.
    """
    naming.set_prefix(layer_prefix, default=naming.SHADOW_PREFIX)
    if export_route not in ("auto", "ifc", "native"):
        raise typer.BadParameter("takes auto, ifc or native", param_hint="--export")
    moments, labels = _shadow_moments(shadow_date, shadow_hour, year, timezone)
    if not moments:
        typer.secho("No instants to draw.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)

    # Without moving the database on the native route, which it cannot
    # survive: the add-on reads the 3D window's sight, and with the database
    # moved off it the rebuild misses geometry (see _export_for_massing). The
    # IFC route keeps its move, because a layout left current exports empty.
    connection = _connect(port, timeout, switch_database=export_route == "ifc")
    exclude_above, exclude_below = _storey_band(
        port, timeout, above=exclude_above_storey, below=exclude_below_storey, metres=exclude_above
    )
    config = MassingConfig(
        see_through_glass_pct=glass_percent(see_through_glass),
        timezone=timezone,
        exclude_above_m=exclude_above,
        exclude_below_m=exclude_below,
        subject_layers=tuple(subject_layer or ()),
        context_layers=tuple(context_layer or ()),
        shadow_sources=_shadow_source_rules(shadow_source or [], shadow_scenario or []),
        shadow_terrain=tuple(shadow_terrain or ()),
    )

    if shadow_from_views is not None:
        # Publisher already wrote every source out. Exporting again here would
        # produce a file nothing reads, which on this project is ten minutes
        # and a quarter of a gigabyte.
        typer.secho(
            f"  reading the views published into {shadow_from_views} -- Archicad is "
            f"not exported again, and each legend row is exactly what its view shows",
            fg=typer.colors.YELLOW,
        )
        _shadow_report(
            connection,
            shadow_from_views,
            config=config,
            moments=moments,
            labels=labels,
            shadow_datum=shadow_datum,
            shadow_grid=shadow_grid,
            shadow_margin=shadow_margin,
            draw=draw,
            sheet=sheet,
            shadow_storey=shadow_storey,
            shadow_all_hours=shadow_all_hours or shadow_all_hours_only,
            only_all_hours=shadow_all_hours_only,
            all_hours_colour=shadow_all_hours_colour,
            shadow_favourite=shadow_favourite,
            terrain_floor=shadow_terrain_floor,
            edge_tolerance=shadow_edge,
            sheets=sheets,
            drawing_scale=drawing_scale,
            master_layout=master_layout,
            pen_set=pen_set,
            shadow_subset=shadow_subset,
            layout_after=layout_after,
            check_georeferencing=False,
            from_views=shadow_from_views,
        )
        return

    if ifc_in is not None:
        if not ifc_in.is_file():
            typer.secho(f"No IFC at {ifc_in}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2)
        typer.secho(
            f"  reading {ifc_in} instead of exporting -- Archicad is not touched, and "
            f"this is the model as it was when that file was written",
            fg=typer.colors.YELLOW,
        )
        _shadow_report(
            connection,
            ifc_in,
            config=config,
            moments=moments,
            labels=labels,
            shadow_datum=shadow_datum,
            shadow_grid=shadow_grid,
            shadow_margin=shadow_margin,
            draw=draw,
            sheet=sheet,
            shadow_storey=shadow_storey,
            shadow_all_hours=shadow_all_hours or shadow_all_hours_only,
            only_all_hours=shadow_all_hours_only,
            all_hours_colour=shadow_all_hours_colour,
            shadow_favourite=shadow_favourite,
            terrain_floor=shadow_terrain_floor,
            edge_tolerance=shadow_edge,
            sheets=sheets,
            drawing_scale=drawing_scale,
            master_layout=master_layout,
            pen_set=pen_set,
            shadow_subset=shadow_subset,
            layout_after=layout_after,
            check_georeferencing=False,
            from_views=shadow_from_views,
        )
        return

    with tempfile.TemporaryDirectory(prefix="sun-study-shadow-") as scratch:
        destination = ifc_out or Path(scratch) / "shadow.ifc"
        clock = Stopwatch()
        try:
            # Before the layer state is touched. A previous run that filed a
            # sheet leaves the *database* on a layout, and every layer read and
            # write then goes there instead of to the model -- while the window
            # on screen still shows a floor plan and the export still reports
            # success. Measured on a real project: 396 Zones and 40% of the
            # walls missing from a file that looked fine. The IFC route only;
            # the native one must not move the database (see above).
            if export_route == "ifc":
                ensure_model_database(connection)
            cleared = clear_selection(connection)
            if cleared:
                typer.secho(
                    f"  cleared a selection of {cleared} element(s) first: with one in "
                    f"place the translator exports the selection alone",
                    fg=typer.colors.YELLOW,
                )
            with export_state(
                connection,
                combination=layer_combination,
                # A declared legend knows exactly what it needs, so the
                # export carries that and nothing else. Left to the default
                # this project switches on 167 of its 195 layers -- 2D site
                # context, dimensions and notes, '00 | Temp Delete', '00 |
                # Work No Print' -- and hands over 22,513 solids to cast
                # shadows off about eight thousand. The rest is export time,
                # file size and ray casts, and one hazard: it is how a site
                # mesh reaches the occluders and prints a sheet of solid grey.
                #
                # A selector that is an Element ID rather than a layer name
                # matches no layer, which is why --require-layer stays: it is
                # how that run says which layers to carry.
                only=(
                    tuple(selector for rule in config.shadow_sources for selector in rule.selectors)
                    # The ground as well: it is not a legend row, and left out
                    # of the export the run stops on "nothing matches the
                    # terrain selector" with the layer sitting right there.
                    + tuple(shadow_terrain or ())
                    + tuple(subject_layer or ())
                    + tuple(context_layer or ())
                    + tuple(require_layer or ())
                    if config.shadow_sources
                    else ()
                ),
                require=(*(subject_layer or []), *(context_layer or []), *(require_layer or [])),
                hide=tuple(hide_layer or ()),
            ) as plan:
                typer.echo(plan.describe())
                exported = _export_by_route(
                    connection, destination, export_route, renovation_filter
                )
            typer.echo(f"  model written to {exported} ({size_text(exported.stat().st_size)})")
            typer.echo(clock.said("exported the model"))
            note = oversized_export_note(exported) if exported.suffix.lower() == ".ifc" else ""
            if note:
                typer.secho(note, fg=typer.colors.YELLOW)
        except ArchicadError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error

        _shadow_report(
            connection,
            exported,
            config=config,
            moments=moments,
            labels=labels,
            shadow_datum=shadow_datum,
            shadow_grid=shadow_grid,
            shadow_margin=shadow_margin,
            draw=draw,
            sheet=sheet,
            shadow_storey=shadow_storey,
            shadow_all_hours=shadow_all_hours or shadow_all_hours_only,
            only_all_hours=shadow_all_hours_only,
            all_hours_colour=shadow_all_hours_colour,
            shadow_favourite=shadow_favourite,
            terrain_floor=shadow_terrain_floor,
            edge_tolerance=shadow_edge,
            sheets=sheets,
            drawing_scale=drawing_scale,
            master_layout=master_layout,
            pen_set=pen_set,
            shadow_subset=shadow_subset,
            layout_after=layout_after,
            check_georeferencing=True,
            from_views=shadow_from_views,
            clock=clock,
        )


def _shadow_report(
    connection: ArchicadConnection,
    exported: Path,
    *,
    config: MassingConfig,
    moments: list[dt.datetime],
    labels: list[str],
    shadow_datum: float | None,
    shadow_grid: float,
    shadow_margin: float,
    draw: bool,
    sheet: bool,
    shadow_storey: int,
    shadow_favourite: str | None,
    shadow_all_hours: bool = False,
    only_all_hours: bool = False,
    all_hours_colour: str = "red",
    terrain_floor: float | None,
    edge_tolerance: float,
    drawing_scale: float | None,
    master_layout: str | None,
    pen_set: str | None = None,
    shadow_subset: str | None,
    layout_after: str = AT_END,
    check_georeferencing: bool,
    from_views: Path | None = None,
    sheets: str = SHADOW_SHEETS,
    clock: Stopwatch | None = None,
) -> None:
    """Measure one exported model and say what it shows. Draws only if asked.

    Shared by the two ways in, so a run off ``--ifc-in`` and a run off a fresh
    export cannot drift into measuring differently. The cross-check is the one
    thing they do not share: it compares the live project against the file,
    which is a question only worth asking of a file this run just produced.

    Every stage says how long it took and how much memory the run had reached
    by then (``timing:`` lines), and the size of the cast is said before it
    starts: on a larger model the log is how a failure is read, and the last
    stage it names is the one that was running (roadmap R1).
    """
    clock = clock or Stopwatch()
    try:
        if from_views is not None:
            # Archicad already decided what belongs in each of these, so
            # nothing here filters them again. No georeferencing cross-check
            # either: that compares the live project against a file this run
            # just wrote, and these were written by Publisher earlier.
            scene = build_shadow_scene_from_files(
                [
                    dataclasses.replace(
                        rule,
                        selectors=tuple(str(_published(from_views, v)) for v in rule.selectors),
                    )
                    for rule in config.shadow_sources
                ],
                [_published(from_views, view) for view in config.shadow_terrain],
                config,
            )
        else:
            model = read_model(exported)
            # Glass that lets the sun through casts no shadow here either: a
            # glass balustrade drawn as a dark band along every balcony was
            # this drawing ignoring the option the other studies take.
            wanted_glass = config.see_through_glass_pct
            if wanted_glass is not None:
                model, let_through = model.without_glass(wanted_glass)
                typer.echo(f"  {let_through.describe()}")
            # Before any number reaches the screen. A mismatch means the live
            # project and its export place the site differently, and every
            # figure below would be plausible and wrong. Archicad rotating the
            # geometry north-aligned and writing TrueNorth as (0,1) is normal
            # and passes; a lost or rounded-away georeference does not.
            cross_check_georeferencing(read_geo_location(connection), model)
            scene = build_shadow_scene(model, config)
    except GeoreferencingError as error:
        typer.secho(f"Georeferencing error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    except SceneConfigError as error:
        typer.secho(f"Scene setting error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    typer.echo("")
    typer.echo(f"  {scene.describe()}")
    typer.echo(clock.said("read the model and sorted it into the legend"))

    # Project zero, not the lowest point of the geometry. Archicad's zero
    # is conventionally the ground floor level, while the lowest geometry
    # is the bottom of the basement excavation -- on this project 10.8 m
    # under the street. A plane down there is below the whole site, so
    # every sample on it is shaded by the ground above and the sheets come
    # out solid grey: measured, 24% of the plane permanently dark and
    # 87 hectares of "existing shadow".
    datum = shadow_datum if shadow_datum is not None else 0.0
    # Said before the grid is laid, so a grid too big to hold is on the log
    # with its size before it is attempted.
    samples = _say_grid(scene, grid_m=shadow_grid, margin_m=shadow_margin)
    try:
        grid = ground_plane_grid(
            scene.bounds, datum_m=datum, spacing_m=shadow_grid, margin_m=shadow_margin
        )
    except MemoryError as error:
        _out_of_memory(f"laying a grid of about {samples:,} samples", error)
    # What the shadow lands on is the ground *and* what stands on it. A
    # shadow reaching a thirty-metre neighbour stops on its roof; carried on
    # to the ground under it, the fill would run tens of metres too far and
    # the drawing would overstate every shadow that crosses a building.
    #
    # One receiving surface for the whole run rather than one per source,
    # built from the terrain and every baseline. Per-source would be closer to
    # the truth -- a scenario's own roof catches its own shadow -- but each
    # source's fill is differenced against the ones before it, and two masks
    # measured on surfaces at different heights cannot be subtracted from one
    # another. A common surface keeps the arithmetic sound, and the baselines
    # are what will be standing in every scenario anyway.
    receiver = TriangleMesh.concatenate(
        [scene.terrain, *(s.mesh for s in scene.sources if s.role == BASELINE)]
    )
    receiving = None
    if receiver.triangle_count:
        try:
            draped = drape_onto_terrain(grid, receiver, floor_m=terrain_floor)
        except MemoryError as error:
            _out_of_memory(f"draping {len(grid):,} samples onto the ground", error)
        grid = draped.grid
        receiving = receiving_samples(draped, bool(scene.terrain.triangle_count))
        buildings = receiver.triangle_count - scene.terrain.triangle_count
        if receiving is None:
            # No ground named: the datum plane is the ground, and the roofs
            # stand on it. Said, because a flat ground under a sloping site
            # is the thing to know about the drawing (D72).
            typer.echo(
                f"  no terrain layer named: the shadows land on the flat datum at "
                f"{datum:g} m across the whole grid, and on the roofs of "
                f"{buildings:,} building triangles"
            )
        else:
            typer.echo(
                f"  draped onto {scene.terrain.triangle_count:,} terrain and "
                f"{buildings:,} building triangles; "
                f"{draped.off_terrain_share:.0%} of the grid reaches past the survey "
                f"and is left undrawn"
            )
        if receiving is not None and not receiving.any():
            typer.secho(
                "  no sample found any ground, so nothing would be drawn. Check the "
                "terrain view covers the site.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)
        typer.echo(clock.said("draped the grid onto the ground"))
    sun = sun_vectors_in_model_frame(
        solar_position(moments, scene.orientation.latitude_deg, scene.orientation.longitude_deg),
        scene.orientation.normalised_bearing_deg,
    )
    designed = designed_source([source.spec for source in scene.sources])
    if only_all_hours and designed is None:
        # Drawing the hours without it would be a fill per hour, which is
        # the diagram the 3D Documents draw now, not what was asked (D160).
        typer.secho(
            "  --shadow-all-hours-only needs a design to outline: name a PROPOSED row "
            "or a --shadow-scenario. Nothing drawn.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    if shadow_all_hours and designed is None:
        typer.secho(
            "  --shadow-all-hours needs a design to outline: name a PROPOSED row or a "
            "--shadow-scenario. Drawing the hours without it.",
            fg=typer.colors.YELLOW,
        )
    outlined = designed if shadow_all_hours else None
    typer.echo(
        f"  {candidate_rays(grid, sun, 0.0):,} rays a cast, {len(scene.sources)} casts"
        + (" and one more for the every-hour drawing" if outlined else "")
    )
    try:
        series = cast_shadows(
            grid,
            sources=scene.sources,
            sun_vectors=sun,
            moments=moments,
            labels=labels,
            spacing_m=shadow_grid,
            receiving=receiving,
            edge_tolerance_m=edge_tolerance if edge_tolerance > 0 else None,
            outline=outlined,
            say=typer.echo,
        )
    except MemoryError as error:
        _out_of_memory(f"casting {len(grid):,} samples x {len(moments)} instants", error)
    typer.echo(clock.said("cast and traced the shadows"))

    lower, upper = scene.bounds
    typer.echo(
        f"  model spans {upper[0] - lower[0]:,.0f} x {upper[1] - lower[1]:,.0f} m, "
        f"z {lower[2]:,.1f} to {upper[2]:,.1f} m"
    )
    typer.echo(f"  {series.describe()}")
    if series.permanently_dark_share > 0.5:
        typer.secho(
            f"  WARNING: {series.permanently_dark_share * 100:.0f}% of the plane is "
            f"shaded at every hour -- that is what the site mesh among the context "
            f"looks like. Take the terrain layer out, or move --shadow-datum.",
            fg=typer.colors.YELLOW,
        )

    # Unmatched solids before the numbers, because they are the reason a
    # number below could be wrong in a direction nobody would question.
    if scene.unmatched:
        total = sum(count for _, count in scene.unmatched)
        typer.secho(
            f"  {total} solid(s) match no --shadow-source or --shadow-scenario and "
            f"cast nothing. On a developed model most of that is interior and should "
            f"cast nothing; a *context* layer in this list is a missing legend row, "
            f"and its shadow will be absent from the sheet rather than attributed "
            f"elsewhere.",
            fg=typer.colors.YELLOW,
        )
        for layer, count in scene.unmatched[:8]:
            typer.echo(f"      {count:6}  {layer}")

    typer.echo("")
    heading = "".join(f"{source.key[:12]:>14}" for source in series.sources)
    typer.secho(f"  {'instant':<18}{heading}", bold=True)
    for instant in series.instants:
        note = "  (sun below the horizon)" if instant.below_horizon else ""
        cells = "".join(
            f"{instant.areas_m2.get(source.key, 0.0):14,.0f}" for source in series.sources
        )
        typer.echo(f"  {instant.caption:<18}{cells}{note}")
    typer.secho("  areas in m2. Baselines add up; scenarios overlap by design.", dim=True)

    if not draw and not sheet:
        typer.echo("")
        typer.secho(
            "  Nothing was drawn. Add --draw to put the fills in, and --sheet to "
            "build the views and layouts from them.",
            fg=typer.colors.GREEN,
        )
        typer.echo(f"  timing: the whole run took {duration_text(clock.total)}")
        return

    try:
        # Before a single hatch is created. CreateHatches puts elements in
        # whatever database is *current*, so with a Layout in front the whole
        # series lands on a sheet and the plan stays empty -- which is not an
        # error anybody sees, just a drawing that is not where it was asked
        # for. The export path has always done this; the --ifc-in path
        # returned before reaching it, which is how 3,040 fills went missing.
        # Here, so both routes are covered by one call rather than two that
        # can drift apart.
        ensure_model_database(connection)
        # The shadow was computed where the exporter put the geometry and is
        # about to be drawn where Archicad keeps it. With a Survey Point
        # export those frames differ by the site's north angle -- 31.5 degrees
        # on Crows Nest -- and an uncorrected fill is the right shape in the
        # wrong place at the wrong angle, which nobody reading the sheet can
        # catch. Fitted from the geometry itself and cross-checked against the
        # project's own north.
        frame, note = project_frame(
            connection,
            scene.frame_samples,
            north_radians=read_geo_location(connection).north_radians,
            export_bearing_deg=scene.orientation.normalised_bearing_deg,
            archicad_guids=scene.provenance.get("schema") == "LORIINI",
        )
        typer.echo(note)
        drawn = draw_shadow_series(
            connection,
            series,
            storey_index=shadow_storey,
            transform=frame,
            all_hours=outlined,
            only_all_hours=only_all_hours and outlined is not None,
            all_hours_colour=all_hours_colour,
            pen_set=pen_set,
        )
        typer.echo("")
        typer.echo(drawn.describe())
        typer.echo(clock.said("drew the fills"))
        if sheet:
            built = build_shadow_sheets(
                connection,
                series,
                storey_index=shadow_storey,
                drawing_scale=drawing_scale or HOUR_SHEET_SCALE,
                master_layout=master_layout,
                subset=shadow_subset,
                layout_after=layout_after,
                sheets=sheets,
                all_hours=outlined is not None,
                only_all_hours=only_all_hours and outlined is not None,
                all_hours_extents=dict(drawn.all_hours_extents),
                all_hours_scale=drawing_scale,
                pen_set=pen_set,
            )
            typer.echo("")
            typer.echo(built.describe())
            typer.echo(clock.said("made the views and sheets"))
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"  timing: the whole run took {duration_text(clock.total)}")


#: The scale each hour's shadow sheet is drawn at when none is given. The
#: every-hour sheet is fitted to its shadows instead (D149).
HOUR_SHEET_SCALE = 1000.0


#: A grid past this many samples is said to be large before it is cast. About
#: the size where the caster's hour starts, on the machines measured.
LARGE_GRID_SAMPLES = 5_000_000


def _say_grid(scene: Any, *, grid_m: float, margin_m: float) -> int:
    """How big the grid will be, and what stretched it, before it is laid.

    Said up front because the cast is where a larger model spends its time
    and its memory, and both go with the grid's area: a log that ends in the
    caster should already have said how much it was asked to do. Returns the
    samples, near enough -- the grid rounds its edges to the spacing.
    """
    lower, upper = scene.bounds
    width = float(upper[0] - lower[0]) + 2.0 * margin_m
    depth = float(upper[1] - lower[1]) + 2.0 * margin_m
    samples = max(round(width / grid_m), 1) * max(round(depth / grid_m), 1)
    typer.echo(
        f"  grid {width:,.0f} x {depth:,.0f} m at {grid_m:g} m, {margin_m:g} m past "
        f"everything: about {samples:,} samples"
    )
    for layer, distance in scene.far[:6]:
        typer.secho(
            f"    stretched by {layer!r}, which has a solid {distance:,.0f} m clear of every "
            f"legend row; if it is not meant to be in the drawing, take it out of the "
            f"export",
            fg=typer.colors.YELLOW,
        )
    if samples > LARGE_GRID_SAMPLES:
        typer.secho(
            "    that is a large grid, and the cast takes time and memory with it. A 2 m "
            "--shadow-grid is a quarter of the samples.",
            fg=typer.colors.YELLOW,
        )
    return samples


def _out_of_memory(doing: str, error: MemoryError) -> NoReturn:
    """Stop, saying what ran out of memory, how close the machine came, and
    the ways to a smaller job -- rather than a numpy traceback."""
    typer.secho(
        f"  Out of memory {doing}: the run had reached {size_text(peak_memory_bytes())} "
        f"of the machine's {size_text(physical_memory_bytes())}. A 2 m --shadow-grid is a "
        f"quarter of the samples; a smaller --shadow-margin, fewer days at once, or a "
        f"stretching layer named above taken out of the export shrink the grid; and "
        f"'sun-study shadow-plans' has Archicad draw the hours as 3D Documents, at any "
        f"size it can display. ({str(error) or 'no detail'})",
        fg=typer.colors.RED,
        err=True,
    )
    raise typer.Exit(code=2) from error


@app.command("sun-views")
@app.command("sun-eyes", hidden=True)
def sun_eye_views(
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    timezone: Annotated[str, typer.Option("--timezone")] = "Australia/Sydney",
    year: Annotated[
        int | None,
        typer.Option("--year", help="Year of the assessment day. This year by default."),
    ] = None,
    date: Annotated[
        str | None,
        typer.Option("--date", "--day", help=DAY_HELP),
    ] = None,
    ruleset: Annotated[
        str,
        typer.Option(
            "--ruleset",
            help="Where the day and the hours come from: the ruleset's own assessment window.",
        ),
    ] = "nsw_adg",
    hour: Annotated[
        str | None,
        typer.Option(
            "--hour",
            help="Hours, or times such as 9:30, comma separated, instead of the ruleset's window.",
        ),
    ] = None,
    base_combination: Annotated[
        str,
        typer.Option(
            "--base-combination",
            help=(
                "The layer combination the sun eye set starts from; zones are then "
                "hidden. Empty, the default, starts from the plan as it stands."
            ),
        ),
    ] = "",
    override: Annotated[
        str,
        typer.Option(
            "--override",
            help=(
                "Graphic override combination that paints the glazing. None by default. The "
                "drawings then show every surface's own colour, so for a white building the "
                "combination needs a last rule that paints everything else white."
            ),
        ),
    ] = "",
    renovation_filter: Annotated[
        str | None,
        typer.Option(
            "--renovation-filter",
            help=(
                "The renovation filter to pin, by its name in the Renovation palette "
                "or its GUID. By default the one most of the project's views carry, "
                "which is taken to be its planned state; the run says which."
            ),
        ),
    ] = None,
    model_view_options: Annotated[str | None, typer.Option("--model-view-options")] = None,
    pen_set: Annotated[str | None, typer.Option("--pen-set")] = None,
    d3_style: Annotated[
        str | None, typer.Option("--3d-style", help="3D style for the views of the window.")
    ] = "OpenGL Shading with Contours with Shadows",
    documents: Annotated[
        bool,
        typer.Option(
            "--documents/--no-documents",
            help="Also make one 3D Document per hour, with its own projection, and a sheet.",
        ),
    ] = True,
    scale: Annotated[
        float,
        typer.Option("--scale", help="Scale of the 3D Documents' views, and so of the drawings."),
    ] = DOCUMENT_SCALE,
    layout: Annotated[
        bool, typer.Option("--layout/--no-layout", help="Place the documents on layouts.")
    ] = True,
    sheets: Annotated[str, typer.Option("--sheets", help=SHEETS_HELP)] = SUN_VIEW_SHEETS,
    master_layout: Annotated[str | None, typer.Option("--master-layout")] = None,
    subset: Annotated[
        str | None,
        typer.Option("--subset", help="Layout Book subset the sheets go into." + SUBSET_PATH_HELP),
    ] = None,
    layout_after: LayoutAfter = AT_END,
    title_block_mm: Annotated[
        float,
        typer.Option(
            "--title-block-mm",
            help="Width of the master's title block strip on the right, kept clear of drawings.",
        ),
    ] = TITLE_BLOCK_MM,
    title_foot_mm: Annotated[
        float,
        typer.Option(
            "--title-foot-mm",
            help="Height kept clear along the bottom, for a master with its title block there.",
        ),
    ] = 0.0,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix",
            help=(
                "What every view, document and sheet is named under. Defaults "
                "to 'Sun View |', the sun views' own."
            ),
        ),
    ] = None,
    wait_for_plan: WaitForPlan = 0.0,
) -> None:
    """Aim the 3D window along the sun for every hour of the assessment window.

    One saved view per hour, aimed exactly rather than by hand, each carrying
    Archicad's own sun for that instant and the settings a sun eye view wants:
    the glazing override, the planned renovation filter, and the base layer
    combination with every zone layer hidden. With ``--documents``, one 3D
    Document per hour as well, and a sheet of them.

    Needs the Loriini add-on: the projection is the one thing Tapir has no
    command for.
    """
    banner()
    naming.set_prefix(layer_prefix, default=naming.SUN_VIEW_PREFIX)
    sheet_layout.keep_foot_clear(title_foot_mm)
    rules = _ruleset_for(ruleset, date=date)
    connection = _connect(port, timeout, switch_database=False)

    # A floor plan in front, and nothing moved under it. The zone read needs
    # a model database current, and the projection read needs the current
    # database and the front window to agree; a floor plan tab gives both.
    # Switching the database ourselves, as the other commands do, gives the
    # first and breaks the second: measured with a 3D Document in front, every
    # projection call then answered APIERR_BADDATABASE.
    _await_floor_plan(
        connection,
        wait_for_plan,
        "the 3D projection can only be read and written with the window and the "
        "current database agreeing, and this command must not move one without the other.",
    )

    when_year = year or dt.date.today().year
    when = rules.assessment.date_in(when_year)
    if hour:
        try:
            hours: list[int | dt.time] = [
                dt.time(*_hour_and_minute(part)) for part in hour.split(",") if part.strip()
            ]
        except ValueError as error:
            typer.secho(
                f"--hour takes hours or times such as 9:30, comma separated; not {hour!r}.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2) from error
    else:
        hours = list(range(rules.assessment.start_time.hour, rules.assessment.end_time.hour + 1))

    # What the sheets centre each cell on: the site, read now, while the
    # plan the person left in front still is -- Tapir's lists of polylines
    # and fills answer only for the window in front, and the views below
    # bring the 3D window forward. Without it a cell is centred on the
    # project origin, which on a georeferenced site is somewhere else (D241).
    centre: tuple[float, float, float] | None = None
    if layout:
        try:
            boundary = context_model.boundary_layer(connection, "auto")
            site = ring_window(boundary_rings(connection, boundary) if boundary else [])
        except ArchicadError as error:
            typer.secho(f"  the site outline was not read: {error}", fg=typer.colors.YELLOW)
            site = None
        if site is not None:
            centre = ((site.x_min + site.x_max) / 2.0, (site.y_min + site.y_max) / 2.0, 0.0)
            on = "site"
            # The building itself where it can be told: on a lot it stands at
            # one end of, the lot's middle put it against the cell's edge.
            try:
                standing = middle_of_the_building(connection, site)
            except ArchicadError as error:
                typer.secho(f"  the building was not measured: {error}", fg=typer.colors.YELLOW)
                standing = None
            if standing is not None:
                centre, on = standing, "building"
            typer.echo(
                f"  each cell centred on the {on}, at ({centre[0]:.0f}, {centre[1]:.0f}), "
                f"the site read from {boundary!r}"
            )
        else:
            typer.secho(
                "  no site outline found, so each cell is centred on the project origin; "
                "a site modelled far from it may fall outside its cell",
                fg=typer.colors.YELLOW,
            )

    # Before any view is made, because a saved 3D view keeps the storey
    # filter it was made under (D98).
    trouble = show_every_storey(connection)
    if trouble:
        typer.secho(f"  {trouble}", fg=typer.colors.YELLOW)

    # And the documents already in the project, which keep a filter of their
    # own and can be neither re-aimed nor deleted through the API (D98).
    mended, looked, said = mend_document_filters(connection)
    if mended:
        typer.echo(f"  took the storey filter off {mended} of {looked} documents already there")
    if said:
        typer.secho(f"  {said}", fg=typer.colors.YELLOW)

    # The views themselves, which is the one copy of the filter nothing can
    # edit: API_NavigatorView carries the layer combination, the pen set, the
    # 3D style and the renovation filter, and no storey range. A saved view
    # re-applies the filter it was saved with, so the only way to change it
    # is the one a person does by hand -- redefine from the current window --
    # and from outside that means deleting the view and making it again while
    # the window is unfiltered (D98).
    #
    # Layouts first and then views, which is what remove_previous already
    # does and why: a view a placed Drawing still points at cannot be
    # deleted, and Archicad reports success either way. Scoped to this tool's
    # own number, so it reaches the sun views and nothing else (D93).
    # What cannot be made is said, listed, and gone past: better the set
    # with an hour or a sheet missing than no set (D224).
    missing: list[str] = []
    try:
        gone, left = remove_previous(connection)
    except ArchicadError as error:
        typer.secho(
            f"  the last run's views were not cleared ({error}); the new ones go beside them",
            fg=typer.colors.YELLOW,
        )
        gone, left = 0, 0
    if gone:
        typer.echo(f"  removed {gone} views and layouts, so the new ones take the window as it is")
    if left:
        typer.secho(
            f"  {left} could not be removed and will keep the filter they were saved with",
            fg=typer.colors.YELLOW,
        )

    geo = read_geo_location(connection)
    archicad_clock = read_archicad_clock(connection)
    eyes = sun_eyes(geo, date=when, hours=hours, timezone=timezone, clock_minutes=archicad_clock)
    if eyes:
        typer.echo(describe_clock(timezone, archicad_clock, eyes[0].when))
    turn = (eyes[0].project_bearing_deg - eyes[0].true_bearing_deg) % 360.0 if eyes else 0.0
    typer.echo(
        f"  {when:%d %B %Y}, {len(eyes)} instants; project +Y at true bearing "
        f"{(270.0 + math.degrees(geo.north_radians)) % 360.0:.3f}, so bearings turn by {turn:.3f}"
    )
    typer.echo("    hour   altitude   true bearing   project frame")
    for eye in eyes:
        typer.echo(
            f"    {eye.when:%H:%M}   {eye.altitude_deg:7.2f}    {eye.true_bearing_deg:9.2f}"
            f"      {eye.project_bearing_deg:9.2f}"
        )
    if not eyes:
        typer.secho(
            "  the sun is down at every hour asked for; nothing to draw.", fg=typer.colors.RED
        )
        raise typer.Exit(code=2)

    try:
        combination, hidden = sun_eye_layer_combination(connection, base=base_combination)
    except ArchicadError as error:
        if not base_combination:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        # The combination asked for is in the project; only the copy with the
        # zone layers hidden could not be made. The views are pinned to it.
        typer.secho(
            f"  the sun views' own layer combination was not made ({error}); "
            f"pinning {base_combination!r} as it is, zone layers and all",
            fg=typer.colors.YELLOW,
        )
        missing.append(f"the layer combination with the zone layers hidden: {error}")
        combination, hidden = base_combination, []
    started = repr(base_combination) if base_combination else "the plan as it stands"
    typer.echo(
        f"  layer combination {combination!r}: {started} with {len(hidden)} zone layers hidden"
    )

    try:
        guid = _views_filter(connection, renovation_filter)
    except ArchicadError as error:
        typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    if guid is None:
        typer.secho(
            "  no view in the project carries a renovation filter; none pinned.",
            fg=typer.colors.YELLOW,
        )
    settings = SunEyeSettings(
        layer_combination=combination,
        graphic_override=override,
        renovation_filter_guid=guid,
        model_view_options=model_view_options,
        pen_set=pen_set,
        d3_style=d3_style,
        document_scale=scale,
    )

    left_out: list[tuple[str, str]] = []
    try:
        views = make_sun_eye_views(connection, eyes, settings=settings, skipped=left_out)
    except ArchicadError as error:
        typer.secho(f"  the views of the 3D window were not made: {error}", fg=typer.colors.RED)
        missing.append(f"the views of the 3D window: {error}")
        views = []
    if views:
        typer.echo(f"  views of the 3D window, in {naming.named('Sun Views')!r}:")
    for _eye, view, reused in views:
        typer.echo(f"    {view.name}" + ("  (already there, left as aimed)" if reused else ""))
    missing += [f"the view at {label}: {why}" for label, why in left_out]

    if not documents:
        _finish_partial(missing)
        return

    left_out = []
    try:
        made = make_sun_eye_documents(connection, eyes, settings=settings, skipped=left_out)
    except ArchicadError as error:
        typer.secho(f"  the 3D Documents were not made: {error}", fg=typer.colors.RED)
        missing.append(f"the 3D Documents: {error}")
        _finish_partial(missing)
        return
    missing += [f"the 3D Document at {label}: {why}" for label, why in left_out]
    # Again, and this time over the documents this run has just made. The mend
    # above ran before any existed, and a document carries its own copy of the
    # storey filter from the moment it is created (D98): whatever
    # `CreateDocumentFrom3D` hands it is what it converts for ever, because a
    # document can be neither re-aimed nor deleted through the API. These are
    # the databases the sheets place, so a filter left on one is a sun view
    # drawn with half the model in it -- reported 16 September 2026 as views
    # that come out filtered to the 0.AHD storey however the window is set.
    #
    # Cheap and unconditional rather than conditional on the window having
    # been set: one verified call per document, against a sheet that is wrong
    # and does not say so.
    mended, looked, said = mend_document_filters(connection)
    if mended:
        typer.echo(f"  took the storey filter off {mended} of {looked} documents just made")
    if said:
        typer.secho(f"  {said}", fg=typer.colors.YELLOW)

    typer.echo(f"  3D Documents, with views in {naming.named('Sun View Documents')!r}:")
    for _eye, view, reused in made:
        typer.echo(f"    {view.name}" + ("  (document already there, kept)" if reused else ""))

    if not layout or not made:
        _finish_partial(missing)
        return
    try:
        placed, removed = make_sun_eye_sheets(
            connection,
            made,
            scale=scale,
            sheets=sheets,
            master_layout=master_layout,
            title_block_mm=title_block_mm,
            centre=centre,
        )
    except ArchicadError as error:
        typer.secho(
            f"  the documents are made; the sheets are not: {error}",
            fg=typer.colors.YELLOW,
            err=True,
        )
        missing.append(f"the sheets: {error}")
        _finish_partial(missing)
        return
    for name in removed:
        typer.echo(f"  removed the earlier sheet {name!r}")
    for report in placed:
        typer.echo(report.describe())
    if subset:
        try:
            filing = file_under_subset(
                connection,
                [report.layout_name for report in placed],
                subset,
                flag="--subset",
                after=layout_after,
            )
        except ArchicadError as error:
            typer.secho(f"  {error}", fg=typer.colors.YELLOW, err=True)
            missing.append(f"filing the sheets under {subset!r}: {error}")
        else:
            typer.secho(filing.describe(), fg=typer.colors.YELLOW if filing.refused else None)
    typer.echo(
        "  each drawing's origin is at the centre of its cell and its frame clips to "
        "the cell; the content fills the frame when the layout is next opened."
    )
    _finish_partial(missing)


@app.command("shadow-plans")
def shadow_plan_documents(
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    timezone: Annotated[str, typer.Option("--timezone")] = "Australia/Sydney",
    year: Annotated[int, typer.Option("--year")] = 2024,
    shadow_date: Annotated[
        str, typer.Option("--shadow-date", help="Days to draw, MM-DD, comma separated.")
    ] = DEFAULT_SHADOW_DATES,
    shadow_hour: Annotated[
        str,
        typer.Option("--shadow-hour", help="Hours, or times such as 9:30, comma separated."),
    ] = DEFAULT_SHADOW_HOURS,
    terrain: Annotated[
        list[str] | None,
        typer.Option(
            "--terrain",
            help=(
                "A layer of the ground the shadows land on: the terrain mesh, a site "
                "slab, the roads. Repeatable. The documents show these and the legend "
                "rows' layers and nothing else, so nothing casts a shadow that is not "
                "in a row. Needs legend rows. Instead of --layer-combination (D218)."
            ),
        ),
    ] = None,
    layer_combination: Annotated[
        str,
        typer.Option(
            "--layer-combination",
            help=(
                "Instead of --terrain: what the plans show, and so what casts and "
                "catches the shadows -- the ground has to be in it, and everything "
                "else it shows casts a shadow too. The only way to the plain set, "
                "with no legend rows."
            ),
        ),
    ] = "",
    require_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--require-layer",
            help=(
                "A layer to show on top of the combination, whatever it says. Repeatable. "
                "The plans then pin a combination of their own, the named one with these on."
            ),
        ),
    ] = None,
    site_context: Annotated[
        bool,
        typer.Option(
            "--site-context/--no-site-context",
            help=(
                "Show the context the site tools drew -- terrain, roads, neighbours, future "
                "neighbours -- when the project has those layers and the combination hides "
                "them. On by default: a plan with no ground has nothing to catch a shadow."
            ),
        ),
    ] = True,
    set_label: Annotated[
        str,
        typer.Option(
            "--label",
            help=(
                "A name for this set, in its documents' and sheets' names -- "
                "'Existing' and 'Proposed' under two layer combinations sit side by "
                "side and are compared sheet against sheet. Not with --proposed, "
                "which names its sets itself."
            ),
        ),
    ] = "",
    shadow_source: Annotated[
        list[str] | None,
        typer.Option(
            "--shadow-source",
            help=(
                'A legend row that stands, as "LABEL=layer,layer". Repeatable; '
                "these accumulate, as in the shadow diagram: each is drawn only where "
                "the ones named before it cast nothing. With --shadow-scenario, turns "
                "on the stacked mode: a document per row and hour, every row of an "
                "hour stacked in one drawing, each row's shadow in its legend colour."
            ),
        ),
    ] = None,
    shadow_scenario: Annotated[
        list[str] | None,
        typer.Option(
            "--shadow-scenario",
            help=(
                'A legend row that might be built, as "LABEL=layer,layer". Repeatable; '
                "each is cast against every --shadow-source and no other scenario, so "
                "two scenarios overlap, the last named on top."
            ),
        ),
    ] = None,
    existing: Annotated[
        list[str] | None,
        typer.Option(
            "--existing",
            help=(
                "A layer that holds what already stands -- the neighbours. Repeatable. "
                "Shown in every set of the stack; the ground and whatever else the "
                "layer combination shows is there anyway."
            ),
        ),
    ] = None,
    proposed: Annotated[
        list[str] | None,
        typer.Option(
            "--proposed",
            help=(
                "The layers of one proposal, comma separated. Repeatable, one per "
                "proposal: named Proposed 1, Proposed 2 and on in the order given, "
                "or Proposed alone. The short way to a stack with --existing: every "
                "row of an hour in one drawing on a combined sheet, the existing "
                "shadow in one pen and what each proposal adds in another, all cast "
                "by Archicad. Not with --shadow-source or --shadow-scenario."
            ),
        ),
    ] = None,
    existing_pen: Annotated[
        int | None,
        typer.Option(
            "--existing-pen",
            help=(
                "The pen the existing set's shadows are filled in. Left out, the pen "
                "nearest the legend's EXISTING grey in the project's pen table."
            ),
        ),
    ] = None,
    proposed_pen: Annotated[
        list[int] | None,
        typer.Option(
            "--proposed-pen",
            help=(
                "The pen a proposal's shadows are filled in, one per --proposed in "
                "order. Left out, the pens nearest the legend's blues."
            ),
        ),
    ] = None,
    renovation_filter: Annotated[
        str | None,
        typer.Option(
            "--renovation-filter",
            help=(
                "The renovation filter to pin, by its name in the Renovation palette "
                "or its GUID. By default the one most of the project's views carry, "
                "which is taken to be its planned state; the run says which."
            ),
        ),
    ] = None,
    model_view_options: Annotated[str | None, typer.Option("--model-view-options")] = None,
    pen_set: Annotated[str | None, typer.Option("--pen-set")] = None,
    override: Annotated[
        str | None, typer.Option("--override", help="Graphic override combination to pin.")
    ] = None,
    shadow_fill: Annotated[
        str | None,
        typer.Option(
            "--shadow-fill",
            help=(
                "Fill type the shadows are drawn in, by name. Left out, or 'none', the "
                "shadows keep the project's own 3D Document fill."
            ),
        ),
    ] = None,
    shadow_pen: Annotated[
        int | None, typer.Option("--shadow-pen", help="Pen the shadow fill is drawn in.")
    ] = None,
    shadow_colour: Annotated[
        str | None,
        typer.Option(
            "--shadow-colour",
            help=(
                "The colour the shadows are filled in, as #rrggbb or R,G,B, instead of "
                "--shadow-pen. A 3D Document fills its shadows with a pen, so it is "
                "drawn in the pen of the documents' pen set nearest that colour."
            ),
        ),
    ] = None,
    shadow_background_pen: Annotated[
        int | None,
        typer.Option("--shadow-background-pen", help="The fill's background pen; 0 is none."),
    ] = None,
    shadow_contours: Annotated[
        bool,
        typer.Option("--shadow-contours/--no-shadow-contours", help="Outline each shadow."),
    ] = False,
    scenario_filter: Annotated[
        list[str] | None,
        typer.Option(
            "--scenario-filter",
            help=(
                "LABEL=GUID: the renovation filter one legend row's documents are seen "
                "under, for a row an office keeps as a renovation filter -- an envelope "
                "modelled on the floor layer and shown under its own filter only. The "
                "label is a --shadow-scenario or --shadow-source row's; the GUID is the "
                "filter's, as a view that pins it reports it. Repeat per row. A row "
                "without one is seen under --renovation-filter."
            ),
        ),
    ] = None,
    scenario_option: Annotated[
        list[str] | None,
        typer.Option(
            "--scenario-option",
            help=(
                "LABEL=COMBINATION: the Design Option Combination one legend row's "
                "documents are seen under, by its name or guid -- Archicad 27's way of "
                "keeping an option, as --scenario-filter is 26's. Repeat per row."
            ),
        ),
    ] = None,
    scenario_fill: Annotated[
        list[str] | None,
        typer.Option(
            "--scenario-fill",
            help=(
                "LABEL=FILL: the fill type one legend row is drawn in "
                "instead of the solid one, by the fill's name in the project -- a "
                "hatch, so that envelopes whose legend colours are near one another "
                "are told apart. Its lines are the colour of the row's dashed outline, "
                "over the row's legend colour; the legend's swatch is hatched alike. "
                "A scale-independent fill reads the same on the plans and in the "
                "legend. A compared row none is named for is drawn in the project's "
                "Dashed fill, where it has one; name Solid Fill for a row with no "
                "hatch. The designed row, the last, is solid unless one is named. "
                "Repeat per row."
            ),
        ),
    ] = None,
    row_colour: Annotated[
        list[str] | None,
        typer.Option(
            "--row-colour",
            help=(
                "LABEL=COLOUR: the colour one legend row is drawn in, as #rrggbb or "
                "R,G,B, instead of the legend's -- an existing row in dark grey, a "
                "compared one in orange. The row's shadow pen is the pen nearest it in "
                "the documents' pen set, and its swatch on the legend is that colour. "
                "The label is a --shadow-source or --shadow-scenario row's, or "
                "EXISTING and Proposed 1, 2... with --existing and --proposed; a pen "
                "given with --existing-pen or --proposed-pen wins. Repeat per row "
                "(D246)."
            ),
        ),
    ] = None,
    every_hour: Annotated[
        bool,
        typer.Option(
            "--every-hour",
            help=(
                "Also draw the designed row's own shadow at every hour on one plan: "
                "Archicad's shadow, read out of documents that show the row alone, each "
                "hour a dotted fill labelled with its hour at its tip, on the floor plan, "
                "with its view and a sheet a day. The designed row is the last "
                "--shadow-scenario."
            ),
        ),
    ] = False,
    every_hour_only: Annotated[
        bool,
        typer.Option(
            "--every-hour-only",
            help="Draw the every-hour drawing and no diagram: no sheet of hours.",
        ),
    ] = False,
    every_hour_colour: Annotated[
        str,
        typer.Option("--every-hour-colour", help="The every-hour drawing's colour: red or blue."),
    ] = "red",
    every_hour_storey: Annotated[
        int,
        typer.Option(
            "--every-hour-storey", help="The storey whose plan the every-hour drawing is on."
        ),
    ] = 0,
    every_hour_scale: Annotated[
        float | None,
        typer.Option(
            "--every-hour-scale",
            help=(
                "The every-hour drawing's scale, e.g. 500 for 1:500. Left out, the largest "
                "standard scale its shadows fit the sheet at."
            ),
        ),
    ] = None,
    flat: Annotated[
        bool,
        typer.Option(
            "--flat/--stacked",
            help=(
                "With legend rows: read the shadows out of the documents and draw them as "
                "plain fills in a worksheet, so a sheet holds one drawing of that and one "
                "document with no shadows in each cell, where --stacked lays every row's "
                "document of an hour over the others. A row that might be built is outlined, "
                "dashed, by its own whole shadow."
            ),
        ),
    ] = False,
    live: Annotated[
        list[str] | None,
        typer.Option(
            "--live",
            help=(
                "With --flat: a legend row kept live, by its label -- its 3D Documents "
                "stacked in the cell in its place in the stack, as --stacked lays them, "
                "where the other rows are fills. Repeatable: the context drawn as fills "
                "and the proposals live, say (D219). The rows drawn as fills under, "
                "between and over the live ones are each a worksheet of their own, so "
                "the options can be fills under a live design and the context fills "
                "over it (D220)."
            ),
        ),
    ] = None,
    outline_falls: Annotated[
        bool,
        typer.Option(
            "--outline-falls/--outline-ground",
            help=(
                "With --flat: what a row that might be built is outlined by. --outline-ground "
                "is its whole shadow as it would lie on bare ground, which runs on across "
                "roofs the sun is still on; --outline-falls is the shadow where it falls -- "
                "stepped back to the shadow's edge on a neighbour's roof, the ground's edge "
                "in the streets. Makes one more document, of what stands with no ground "
                "under it, to tell a roof from a street."
            ),
        ),
    ] = False,
    onto_design: Annotated[
        bool,
        typer.Option(
            "--onto-design/--under-design",
            help=(
                "With --flat and the design kept live (--live): where what stands throws "
                "its shadow across the design's site. --onto-design, the default, draws "
                "it on the design's roofs, where it falls with the design built, and keeps "
                "every row drawn as fills off the rest of the design, which shows its own "
                "shadow live; --under-design draws each row as its documents saw it, on "
                "the ground under the design, over its roofs. Reads the design's documents "
                "and one more of the design with no ground, for its footprint (D246)."
            ),
        ),
    ] = True,
    scale: Annotated[
        float | None,
        typer.Option(
            "--scale",
            help=(
                "Scale of the plans' views, and so of the drawings. Left out, the largest "
                "standard scale at which everything the plans show fits a cell of the sheet."
            ),
        ),
    ] = None,
    layout: Annotated[
        bool, typer.Option("--layout/--no-layout", help="Place the plans on layouts.")
    ] = True,
    sheets: Annotated[str, typer.Option("--sheets", help=SHEETS_HELP)] = SHADOW_SHEETS,
    master_layout: Annotated[str | None, typer.Option("--master-layout")] = None,
    subset: Annotated[
        str | None,
        typer.Option("--subset", help="Layout Book subset the sheets go into." + SUBSET_PATH_HELP),
    ] = None,
    layout_after: LayoutAfter = AT_END,
    title_block_mm: Annotated[
        float,
        typer.Option(
            "--title-block-mm",
            help="Width of the master's title block strip on the right, kept clear of drawings.",
        ),
    ] = TITLE_BLOCK_MM,
    title_foot_mm: Annotated[
        float,
        typer.Option(
            "--title-foot-mm",
            help="Height kept clear along the bottom, for a master with its title block there.",
        ),
    ] = 0.0,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix",
            help=(
                "What every document, view and sheet is named under. Defaults to "
                "'Shadow |', the shadow diagram's own."
            ),
        ),
    ] = None,
    wait_for_plan: WaitForPlan = 0.0,
) -> None:
    """Shadow plans as 3D Documents: Archicad draws each hour's shadows.

    One 3D Document per day and hour, looking straight down with north up,
    carrying the sun at that hour and Archicad's own vectorial sun shadows,
    each with a view pinned to the layer combination and dealt onto sheets by
    day. Archicad casts the shadows, at any size of model it can display --
    the route for a model too large for the shadow diagram's own caster, and
    the record beside its fills. One document cannot give the split between
    existing and additional shadow; a stack of them can: with the shadow
    diagram's legend -- --shadow-source rows that accumulate and
    --shadow-scenario rows that are compared, or --existing and --proposed --
    a document is made per row and every row of an hour is laid in one
    drawing on a combined sheet, each row's shadow in its legend colour where
    it adds. The ground under them is --terrain: the documents show it and
    the rows and nothing else (D218). Without a legend, one set under
    --layer-combination; run it once per combination, with --label, and read
    the sheets against each other.

    Needs the Loriini add-on, current build: the document's sun shadows are
    switched on as it is made, which older builds cannot do.
    """
    banner()
    _left_out.clear()
    naming.set_prefix(layer_prefix, default=naming.SHADOW_PREFIX)
    sheet_layout.keep_foot_clear(title_foot_mm)
    ground = list(dict.fromkeys(name.strip() for name in terrain or [] if name.strip()))
    if ground and layer_combination.strip():
        raise typer.BadParameter(
            "Give --terrain or --layer-combination, not both: with --terrain the "
            "documents show the ground and the legend rows and nothing else.",
            param_hint="--terrain",
        )
    if not ground and not layer_combination.strip():
        # No office default to fall back on (D156): which layers are the
        # ground under the buildings is the project's to say.
        raise typer.BadParameter(
            "Name the ground the shadows land on -- the terrain layers, with "
            "--terrain -- or the layer combination the plans show, with "
            "--layer-combination.",
            param_hint="--terrain",
        )
    clock = Stopwatch()
    proposals = _proposal_layers(proposed or [])
    legend = _legend_rows(shadow_source or [], shadow_scenario or [], existing or [], proposals)
    if ground and not legend:
        # With the ground alone on, nothing casts: the casters are the rows.
        raise typer.BadParameter(
            "--terrain shows the ground and the legend rows and nothing else, so "
            "with no row named nothing casts a shadow. Name the rows with "
            "--shadow-source and --shadow-scenario, or --existing and --proposed.",
            param_hint="--terrain",
        )
    in_rows = {layer.casefold(): row.label for row in legend for layer in row.layers}
    both = [
        f"{name!r} ({in_rows[name.casefold()]})" for name in ground if name.casefold() in in_rows
    ]
    if both:
        # A layer in a row casts that row's shadow, and is hidden from the
        # rows it is not in; the ground is in every document and is no row's.
        raise typer.BadParameter(
            f"{', '.join(both)} {'is' if len(both) == 1 else 'are'} in --terrain and in a "
            f"legend row. The ground is in every document and belongs to no row: take it "
            f"out of one.",
            param_hint="--terrain",
        )
    kept = list(dict.fromkeys(label.strip() for label in live or [] if label.strip()))
    row_of = {row.label.casefold(): row.label for row in legend}
    unknown = [label for label in kept if label.casefold() not in row_of]
    if unknown:
        raise typer.BadParameter(
            f"{', '.join(repr(label) for label in unknown)}: no legend row of that label. "
            f"The rows are {', '.join(repr(row.label) for row in legend) or 'none'}.",
            param_hint="--live",
        )
    kept = [row_of[label.casefold()] for label in kept]
    if kept and not flat:
        typer.secho(
            "  --live is set aside: without --flat every row is live already.",
            fg=typer.colors.YELLOW,
        )
        kept = []
    if legend and set_label:
        typer.secho(
            f"  --label {set_label!r} is set aside: the stacked mode names its sets "
            f"for the legend, {', '.join(row.label for row in legend)}.",
            fg=typer.colors.YELLOW,
        )
        set_label = ""
    if existing and not proposals and not legend:
        typer.secho(
            "  --existing names what stands, but no --proposed names what is added; "
            "the plans are made as one set under the layer combination.",
            fg=typer.colors.YELLOW,
        )
    moments, labels = _shadow_moments(shadow_date, shadow_hour, year, timezone)
    if not moments:
        typer.secho("No instants to draw.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    connection = _connect(
        port,
        timeout,
        switch_database=False,
        before_settling=_every_hour_is_drawable if every_hour_only and legend else None,
    )

    # A floor plan in front, as for the sun views: documents are made from
    # the 3D window's state, and the database must not be moved under it.
    _await_floor_plan(
        connection,
        wait_for_plan,
        "a 3D Document is made from the 3D window's state, and this command must "
        "not move the database from under it.",
    )

    geo = read_geo_location(connection)
    archicad_clock = read_archicad_clock(connection)
    plans, down = shadow_plans(geo, moments, labels, clock_minutes=archicad_clock)
    if moments:
        typer.echo(describe_clock(timezone, archicad_clock, moments[0]))
    for plan in down:
        typer.secho(
            f"  {plan.caption}: the sun is below the horizon, so there is no plan to draw",
            fg=typer.colors.YELLOW,
        )
    if not plans:
        typer.secho("  the sun is down at every hour asked for.", fg=typer.colors.RED)
        raise typer.Exit(code=2)

    # Before any document is made: a document keeps the storey filter the
    # window had when it was made (D98).
    trouble = show_every_storey(connection)
    if trouble:
        typer.secho(f"  {trouble}", fg=typer.colors.YELLOW)

    fill: dict[str, int] = {}
    if shadow_fill is None and legend:
        # A stack needs the upper document's shadow to cover the lower's, so
        # the shadows are solid; the office's hatch would let the pen beneath
        # show between its lines, and the page would be neither colour.
        index = site_drawing.attribute_index(connection, "Fill", STACK_SHADOW_FILLS)
        if index is not None:
            fill["fillIndex"] = index
            typer.echo(f"  shadows drawn solid, in the {STACK_SHADOW_FILLS[0]!r} fill")
        else:
            typer.secho(
                f"  the project has no fill called {STACK_SHADOW_FILLS[0]!r}; the shadows "
                f"keep the project's own fill, and a hatch there lets the pen beneath show "
                f"through the existing shadow -- name a solid with --shadow-fill",
                fg=typer.colors.YELLOW,
            )
    elif shadow_fill is not None and shadow_fill.strip().casefold() != "none":
        index = site_drawing.attribute_index(connection, "Fill", (shadow_fill,))
        if index is None:
            typer.secho(
                f"  the project has no fill called {shadow_fill!r}; the shadows keep the "
                f"project's own fill",
                fg=typer.colors.YELLOW,
            )
        else:
            fill["fillIndex"] = index
    if shadow_colour is not None:
        if shadow_pen is not None:
            typer.secho(
                "Give --shadow-colour or --shadow-pen, not both.", fg=typer.colors.RED, err=True
            )
            raise typer.Exit(code=2)
        shadow_pen = _pen_for_colour(connection, shadow_colour, pen_set)
    if shadow_pen is not None:
        fill["fillPen"] = shadow_pen
    if shadow_background_pen is not None:
        fill["backgroundPen"] = shadow_background_pen

    if ground:
        # The base every row's combination is made from: the ground on and
        # every other layer off, so the documents show the ground and the
        # rows and nothing an office's combination happens to leave on --
        # no tree, no temporary or no-print geometry casting a shadow no row
        # owns (D218).
        try:
            layer_combination = ground_combination(connection, ground)
        except ArchicadError as error:
            typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        typer.echo(
            f"  the ground: {', '.join(repr(name) for name in ground)}, in every document; "
            f"nothing else is on but the legend rows ({layer_combination!r})"
        )
    try:
        guid = _views_filter(connection, renovation_filter)
    except ArchicadError as error:
        typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    settings = ShadowPlanSettings(
        layer_combination=layer_combination,
        renovation_filter_guid=guid,
        model_view_options=model_view_options,
        pen_set=pen_set,
        graphic_override=override,
        scale=scale or PLAN_SCALE,
        shadow_fill=fill,
        shadow_contours=shadow_contours,
    )
    # What the combination hides that the plans need: the context the site
    # tools drew, and whatever --require-layer names. Shown through a
    # combination of the plans' own, the named one with those on, since a
    # view pins a combination and nothing else.
    wanted = list(require_layer or [])
    # With --terrain the ground is named and nothing else is wanted: the site
    # tools' neighbours switched on here would cast a shadow no row owns.
    if site_context and not ground:
        states = combination_states(connection, layer_combination)
        if states is None:
            typer.secho(
                f"  no layer combination named {layer_combination!r} in this project.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)
        names = {state.identifier: state.name for state in read_layers(connection)}
        wanted += [n for n in hidden_among(site_context_layers(), names, states) if n not in wanted]
    if legend:
        given_pens: dict[str, int] = {}
        if existing_pen is not None and existing and proposals:
            given_pens[EXISTING_LABEL] = existing_pen
        if proposed_pen:
            labels_given = stack_labels(len(proposals))
            if len(proposed_pen) > len(labels_given):
                typer.secho(
                    f"  {len(proposed_pen)} --proposed-pen for {len(labels_given)} --proposed; "
                    f"the last {len(proposed_pen) - len(labels_given)} are set aside",
                    fg=typer.colors.YELLOW,
                )
            given_pens.update(zip(labels_given, proposed_pen, strict=False))
        _stacked_shadow_plans(
            connection,
            plans,
            settings=settings,
            base=layer_combination,
            also_show=wanted,
            legend=legend,
            given_pens=given_pens,
            layout=layout,
            sheets=sheets,
            master_layout=master_layout,
            subset=subset,
            layout_after=layout_after,
            title_block_mm=title_block_mm,
            scale=scale,
            clock=clock,
            flat=flat,
            live=kept,
            outline_falls=outline_falls,
            onto_design=onto_design,
            filters=_row_filters(scenario_filter or [], legend),
            options=_row_filters(
                scenario_option or [], legend, flag="--scenario-option", what="COMBINATION"
            ),
            hatches=_row_filters(scenario_fill or [], legend, flag="--scenario-fill", what="FILL"),
            colours=_row_colours(row_colour or [], legend),
            every_hour=shadow_flat.EveryHour(
                only=every_hour_only,
                colour=every_hour_colour,
                storey=every_hour_storey,
                scale=every_hour_scale,
            )
            if every_hour or every_hour_only
            else None,
        )
        _finish_partial(_left_out)
        return
    if every_hour or every_hour_only:
        typer.secho(
            "  --every-hour draws the designed row's shadow, and no legend row is named: "
            "name the design with --shadow-scenario. Not drawn.",
            fg=typer.colors.YELLOW,
        )
    if wanted:
        pinned = ensure_layer_combination(
            connection,
            f"{naming.prefix()} Shadow Plans",
            show=wanted,
            hide=(),
            base=layer_combination,
        )
        settings = replace(settings, layer_combination=pinned)
        typer.echo(
            f"  {layer_combination!r} hides what the plans need; views on {pinned!r} "
            f"instead, which is that combination with {', '.join(repr(n) for n in wanted)} on"
        )
    fitted, window, master_layout = _plan_fit(
        connection,
        plans,
        combinations=[settings.layer_combination],
        sheets=sheets,
        master_layout=master_layout,
        title_block_mm=title_block_mm,
        scale=scale,
        layout=layout,
    )
    settings = replace(settings, scale=fitted)
    typer.echo(
        f"  {len(plans)} plans, overhead with north up, each with Archicad's sun and "
        f"shadows; views on {settings.layer_combination!r} at 1:{fitted:g}"
        + ("" if guid else ", no renovation filter pinned (no view carries one)")
    )

    try:
        made, said = make_shadow_plans(connection, plans, settings=settings, set_label=set_label)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    _note_made(said)
    # Over the documents just made as well: each keeps its own copy of the
    # storey filter from the moment it exists (D98).
    mended, looked, note = mend_document_filters(connection)
    if mended:
        typer.echo(f"  took the storey filter off {mended} of {looked} documents")
    if note:
        typer.secho(f"  {note}", fg=typer.colors.YELLOW)
    typer.echo("    document                               sun altitude")
    for one in made:
        typer.echo(
            f"    {one.view.name:<38} {one.plan.altitude_deg:6.1f}"
            + ("  (already there, re-set)" if one.reused else "")
        )
    typer.echo(clock.said("made the documents"))

    if layout:
        try:
            placed, removed = make_shadow_plan_sheets(
                connection,
                made,
                sheets=sheets,
                set_label=set_label,
                scale=fitted,
                master_layout=master_layout,
                title_block_mm=title_block_mm,
                window=window,
            )
        except ArchicadError as error:
            typer.secho(
                f"  the documents are made; the sheets are not: {error}",
                fg=typer.colors.YELLOW,
                err=True,
            )
        else:
            for name in removed:
                typer.echo(f"  removed the earlier sheet {name!r}")
            for report in placed:
                typer.echo(report.describe())
            inked = [ink_titles(connection, r.database_id) for r in placed if r.database_id]
            for note in dict.fromkeys(note for note in inked if note):
                typer.secho(f"  {note}", fg=typer.colors.YELLOW)
            if subset:
                filing = file_under_subset(
                    connection,
                    [r.layout_name for r in placed],
                    subset,
                    flag="--subset",
                    after=layout_after,
                )
                typer.echo(filing.describe())
            typer.echo(clock.said("placed them on sheets"))
    typer.echo(
        "  Archicad draws the shadows when a document is opened or its drawing updated; "
        "open one to check the shadows are on and fall where the fills say."
    )
    typer.echo(f"  timing: the whole run took {duration_text(clock.total)}")
    _finish_partial(_left_out)


def _proposal_layers(given: Sequence[str]) -> list[list[str]]:
    """Each ``--proposed`` value as one proposal's layers.

    Comma separated inside a value, one value per proposal, so the count of
    proposals is the count of flags and the numbering follows it.
    """
    proposals: list[list[str]] = []
    for text in given:
        layers = [part.strip() for part in text.split(",") if part.strip()]
        if not layers:
            raise typer.BadParameter(
                f"{text!r} names no layer. Write one proposal's layers comma separated, "
                f'e.g. "20 | Massing.SEARs,20 | Massing.Podium", and repeat --proposed '
                f"for the next proposal."
            )
        proposals.append(layers)
    return proposals


def _legend_rows(
    sources: Sequence[str],
    scenarios: Sequence[str],
    existing: Sequence[str],
    proposals: Sequence[Sequence[str]],
) -> list[LegendRow]:
    """The stack's legend, from either way of naming it.

    ``--shadow-source`` and ``--shadow-scenario`` are the shadow diagram's own
    rows, ``"LABEL=layer,layer"``, parsed by the same rules so one project's
    two routes are named alike. ``--existing`` and ``--proposed`` are the
    short way for the common case, one row that stands and the proposals; the
    two ways do not mix, since which rows accumulate and which are compared
    would then depend on how they happened to be typed. Neither given, there
    is no legend and the plans are one plain set.
    """
    if (sources or scenarios) and (existing or proposals):
        raise typer.BadParameter(
            "Name the legend one way: --shadow-source and --shadow-scenario, or "
            "--existing and --proposed, not both."
        )
    if sources or scenarios:
        return [
            LegendRow(label=rule.label, layers=rule.selectors, role=rule.role)
            for rule in _shadow_source_rules(sources, scenarios)
        ]
    if proposals:
        return legend_from_existing_and_proposed(existing, proposals)
    return []


def _legend_pens(
    legend: Sequence[LegendRow],
    given: Mapping[str, int],
    pens: Sequence[Pen],
    colours: Mapping[str, tuple[int, int, int]] | None = None,
) -> dict[str, tuple[int, tuple[int, int, int], tuple[int, int, int] | None]]:
    """A solid pen per legend row, by label: ``(pen, legend colour, the pen's
    own colour in the table, or None when unknown)``.

    The ones given win; the rest are the nearest pens in ``pens`` to the
    row's colour, one to a row, as the shadow diagram's rows are matched: a
    row given a colour (``--row-colour``, D246) takes that one, a
    row the legend knows by name -- EXISTING, FUTURE, PROPOSED, PROPOSED 2,
    PROPOSED 3 or an older name such as TOD, in its short words or its sheet
    words -- takes the legend's colour, and
    any other row takes the next grey for a source or the next blue for a
    scenario -- past the three blues, the last scenario keeps the strongest
    and the others take the legend's lilac and in-between blue (D220).
    """
    given_colours = colours or {}
    seen = {BASELINE: 0, SCENARIO: 0}
    scenarios = sum(1 for row in legend if row.role == SCENARIO)
    wanted: list[BandStyle] = []
    for index, row in enumerate(legend):
        position = seen[row.role]
        seen[row.role] += 1
        by_place = (
            BASELINE_RAMP[min(position, len(BASELINE_RAMP) - 1)]
            if row.role == BASELINE
            else scenario_colour(position, scenarios)
        )
        wanted.append(
            BandStyle(
                row.label.upper(),
                float("inf"),
                fill_pen=FIRST_SHADOW_PEN + index,
                rgb=given_colours.get(row.label) or legend_colour(row.label) or by_place,
            )
        )
    matched, _ = match_pens(wanted, pens)
    colour_of = {pen.index: pen.rgb for pen in pens}
    chosen: dict[str, tuple[int, tuple[int, int, int], tuple[int, int, int] | None]] = {}
    for row, band, asked in zip(legend, matched, wanted, strict=True):
        pen = given.get(row.label, band.fill_pen)
        chosen[row.label] = (pen, asked.rgb, colour_of.get(pen))
    return chosen


def _live_hatches(
    connection: ArchicadConnection,
    labels: Sequence[str],
    named: Mapping[str, str],
    outlines: Mapping[str, tuple[int, int, int]],
    pens: Sequence[Pen],
    *,
    taken: Collection[int],
) -> dict[str, tuple[int, int]]:
    """The fill type and the pen of its lines for each compared row whose own
    documents stand on the sheet, by label.

    The fill is the one ``--scenario-fill`` names for the row, else the
    project's dashed fill; *Solid Fill* leaves the row solid. The pen is the
    nearest to the row's outline colour that no legend row is drawn in, since
    the stack's pen set then sets it to that colour. A row is left solid in a
    project with no such fill, or whose pens could not be read.
    """
    solid = site_drawing.attribute_index(connection, "Fill", shadow_flat.SOLID_FILLS)
    used = set(taken)
    found: dict[str, tuple[int, int]] = {}
    for label in labels:
        words = (named[label],) if label in named else shadow_flat.DEFAULT_HATCH
        fill = site_drawing.attribute_index(connection, "Fill", words)
        # Never a near-black pen: the linework is drawn in those, and the pen
        # set would turn it the row's colour with the hatch.
        free = [one for one in pens if one.index not in used and max(one.rgb) > 80]
        pen = nearest_pen(free, outlines[label])
        if fill is None or fill == solid or pen is None:
            continue
        used.add(pen)
        found[label] = (fill, pen)
        typer.echo(f"  {label}: its documents hatched in {words[0]!r}, lines in pen {pen}")
    return found


def _legend_words(label: str) -> str:
    """The legend's own words for a row named either way, or the row's name."""
    tidy = " ".join(label.split()).casefold()
    for short, words, _role, _rgb in SHADOW_LEGEND + OLDER_SHADOW_LEGEND:
        if tidy in (short.casefold(), words.casefold()):
            return words
    return label.upper()


def parse_colour(text: str) -> tuple[int, int, int]:
    """``#rrggbb``, ``#rgb`` or ``R,G,B`` as three 0-255 channels."""
    given = text.strip()
    if given.startswith("#"):
        digits = given[1:]
        if len(digits) == 3:
            digits = "".join(c * 2 for c in digits)
        if len(digits) == 6:
            try:
                return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))
            except ValueError:
                pass
    else:
        parts = [part.strip() for part in given.split(",")]
        if len(parts) == 3 and all(part.isdigit() and int(part) <= 255 for part in parts):
            return (int(parts[0]), int(parts[1]), int(parts[2]))
    raise typer.BadParameter(f"a colour is #rrggbb or R,G,B, not {text!r}")


def _pen_for_colour(connection: ArchicadConnection, colour: str, pen_set: str | None) -> int:
    """The pen of the documents' pen set nearest ``colour``, said in the log."""
    rgb = parse_colour(colour)
    source_guid, source_name = _pen_source(connection, pen_set)
    try:
        table = pen_table(connection, table=source_guid)
    except ArchicadError as error:
        typer.secho(
            f"  could not read the pen set to match {colour} ({error})",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2) from error
    # By look, not by straight RGB distance, which once put a navy on a green.
    pen = closest_pen(table, rgb)
    if pen is None:
        typer.secho(
            f"  {source_name!r} has no pens to match {colour}", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(code=2)
    typer.echo(
        f"  shadows in pen {pen.index} of {source_name!r}, rgb{pen.rgb}: the nearest it has "
        f"to rgb{rgb}"
    )
    return pen.index


def _pen_source(connection: ArchicadConnection, pen_set: str | None) -> tuple[str, str]:
    """The pen table the stack's pen set is copied from: the one named, or the
    model's active one, which is what a document's drawing prints in. Its
    guid and name."""
    response = connection.run_tapir("GetAttributesByType", {"attributeType": "PenTable"})
    tables = [
        (str((a.get("attributeId") or {}).get("guid", "")), str(a.get("name", "")))
        for a in (response or {}).get("attributes") or []
        if isinstance(a, dict)
    ]
    if pen_set:
        for guid, name in tables:
            if name.casefold() == pen_set.casefold():
                return guid, name
    active = _active_pen_table(connection, [guid for guid, _ in tables])
    return active, next((name for guid, name in tables if guid == active), active)


def _plan_fit(
    connection: ArchicadConnection,
    plans: Sequence[ShadowPlan],
    *,
    combinations: Sequence[str],
    sheets: str,
    master_layout: str | None,
    title_block_mm: float,
    scale: float | None,
    layout: bool,
    reach_layers: Sequence[str] = (),
    site: PlanWindow | None = None,
) -> tuple[float, PlanWindow | None, str | None]:
    """The scale the plans are drawn at, the window of the plan each drawing
    centres in its cell, and the master the sheets go on (D143).

    The master is settled here, before anything is made, since its page is
    what a cell is cut from; the window is everything the combinations show,
    or with ``reach_layers`` -- the proposal's -- the part of it the
    proposal's shadow reaches, with the ``site`` taken in (D240); and with no
    ``--scale`` the scale is the largest standard one the window fits a cell
    at. A window or a page that cannot be read leaves the scale at 1:1000 and
    the drawings around the model's origin, as before, and the run says so.
    """
    master = None
    if layout:
        try:
            master = choose_master(master_layouts(connection), master_layout)
        except ArchicadError as error:
            typer.secho(f"  {error}", fg=typer.colors.YELLOW)
    window = plan_window(connection, combinations)
    if window is None:
        typer.secho(
            "  could not measure what the plans show; the drawings are placed around the "
            "model's origin",
            fg=typer.colors.YELLOW,
        )
    else:
        cx, cy = window.centre
        typer.echo(
            f"  the plans show {window.width:.0f} x {window.height:.0f} m, centred at "
            f"({cx:.0f}, {cy:.0f}) in the project"
        )
    if window is not None and reach_layers:
        altitudes = [plan.altitude_deg for plan in plans]
        reached = reach_window(connection, reach_layers, altitudes, also=site)
        focus = overlap(window, reached.window) if reached is not None else None
        if reached is None or focus is None:
            typer.secho(
                "  the proposal's layers hold nothing in the plans, so the drawings hold "
                "everything the plans show",
                fg=typer.colors.YELLOW,
            )
        else:
            window = focus
            cx, cy = window.centre
            typer.echo(
                f"  drawn: the proposal, {reached.held.width:.0f} x {reached.held.height:.0f} m "
                f"and {reached.height_m:.0f} m tall, and its longest shadow, "
                f"{reached.reach_m:.0f} m at {min(altitudes):.1f} degrees, round it"
                + (" with the site" if site is not None else "")
                + f": {window.width:.0f} x {window.height:.0f} m, centred at "
                f"({cx:.0f}, {cy:.0f})"
            )
    name = master.name if master is not None else master_layout
    if scale is not None:
        return scale, window, name
    per_day = collections.Counter(plan.when.date() for plan in plans)
    cells = max((cells_for(sheet_chunks(n, sheets)) for n in per_day.values()), default=1)
    cell = (
        cell_size_mm(
            connection,
            master.identifier,
            cells,
            title_block_mm=title_block_mm,
            aspect=window.aspect if window is not None else None,
        )
        if master is not None
        else None
    )
    if window is None or cell is None:
        typer.secho(
            f"  the plans are drawn at 1:{PLAN_SCALE:g}; give --scale to choose another",
            fg=typer.colors.YELLOW,
        )
        return PLAN_SCALE, window, name
    fitted = float(fitted_scale(window, cell))
    typer.echo(
        f"  drawn at 1:{fitted:g}, the largest standard scale at which that fits a "
        f"{cell[0]:.0f} x {cell[1]:.0f} mm cell of {name!r}, {cells} to a sheet"
    )
    return fitted, window, name


def _stacked_shadow_plans(
    connection: ArchicadConnection,
    plans: Sequence[ShadowPlan],
    *,
    settings: ShadowPlanSettings,
    base: str,
    also_show: Sequence[str],
    legend: Sequence[LegendRow],
    given_pens: Mapping[str, int],
    layout: bool,
    sheets: str,
    master_layout: str | None,
    subset: str | None,
    layout_after: str = AT_END,
    title_block_mm: float,
    scale: float | None,
    clock: Stopwatch,
    flat: bool = False,
    filters: Mapping[str, str] | None = None,
    hatches: Mapping[str, str] | None = None,
    every_hour: shadow_flat.EveryHour | None = None,
    options: Mapping[str, str] | None = None,
    outline_falls: bool = False,
    live: Sequence[str] = (),
    colours: Mapping[str, tuple[int, int, int]] | None = None,
    onto_design: bool = True,
) -> None:
    """The stacked mode of ``shadow-plans``: every legend row in one drawing.

    With ``flat``, the rows are read out and drawn as fills, but for the
    ``live`` ones, whose documents stay on the sheet (D219).

    A layer combination per row is made from the base -- a source shows its
    own layers and every earlier source's, a scenario every source's and its
    own, and each hides the other rows' -- then a set of documents per row,
    then the sheets, every row's drawing of an hour stacked in one cell:
    scenarios at the bottom in the order named, sources above them from the
    last to the first. Each document draws its whole shadow in its row's
    pen; every one above the lowest draws its surfaces in the transparent
    pen, so what is seen of each row is what it adds (D142).
    """
    kept_live = {label.casefold() for label in live}
    if flat and legend and all(row.label.casefold() in kept_live for row in legend):
        typer.echo("  every row is kept live, so the documents are stacked and nothing is filled")
        flat = False
    # Before Archicad 27 a Drawing of a 3D Document can be drawn only when
    # its layout is opened, and nothing a run can ask redraws it (UpdateDrawings
    # is 27's): on the promo sample every EXISTING hour read 0 pieces and the
    # sheet had no neighbours' shadow at all (D240). On Darlinghurst, the
    # same Archicad 26 read thousands of pieces an hour (9 Dec 2026), so the
    # version alone does not say. The run reads, and keeps every row live
    # only if nothing at all was read (D246).
    version = connection.archicad_version
    unreadable = not shadow_flat.documents_readable(version)
    if flat and unreadable:
        typer.echo(
            f"  Archicad {version} draws a document's drawing only when its layout is opened "
            "on some projects: the shadows are read, and if nothing reads, every row is kept "
            "live, the documents stacked"
        )
    if every_hour is not None and unreadable:
        typer.secho(
            f"  the every-hour drawing is read out of the documents, which Archicad {version} "
            "does not draw until their layout is opened. Not drawn.",
            fg=typer.colors.YELLOW,
        )
        if every_hour.only:
            raise typer.Exit(code=2)
        every_hour = None
    typer.echo("  shadow pens for the legend:")
    source_guid, source_name = _pen_source(connection, settings.pen_set)
    try:
        table = pen_table(connection, table=source_guid)
    except ArchicadError as error:
        typer.secho(
            f"  could not read the pen table ({error}); the shadow pens not given are a guess",
            fg=typer.colors.YELLOW,
        )
        table = ()
    chosen = _legend_pens(legend, given_pens, table, colours)
    pens = {label: pen for label, (pen, _, _) in chosen.items()}
    # The stack's own pen set: the source's pens with each matched row's pen
    # set to the legend's colour, so the drawings print in the legend's
    # colours and not the nearest the office's table happens to have (D143).
    exact = {pen: asked for label, (pen, asked, _) in chosen.items() if label not in given_pens}
    # A compared row's documents are hatched as its worksheet fills are: the
    # project's dashed fill, lines in Lorikeet's colour for the row, over the
    # row's own blue. The designed row, the last, stays solid, and so does a
    # row whose documents are read: they are read by one pen (D253).
    compared = [row.label for row in legend if row.role == SCENARIO]
    outlines_of = shadow_flat.scenario_outlines([(name, chosen[name][1]) for name in compared])
    live_hatch = _live_hatches(
        connection,
        [name for name in compared[:-1] if not flat or name.casefold() in kept_live],
        hatches or {},
        outlines_of,
        table,
        taken={*pens.values()},
    )
    exact.update({pen: outlines_of[label] for label, (_, pen) in live_hatch.items()})
    pen_set_name = naming.named(SET_WORD)
    pen_index = legend_pen_set(connection, pen_set_name, source_guid, exact) if exact else None
    # Where no pen set could be made (before Archicad 27), the pens are the
    # source table's own, and a drawing on a layout prints in the layout's
    # pen set unless it is given one (D244): '01 Black and White' on the
    # sample, where the master's pen set is not the model's. So the drawings
    # are pinned to the table the pens were matched in (D246).
    print_index = pen_index
    if print_index is None and source_guid:
        try:
            print_index = pen_table_index(connection, source_guid)
        except ArchicadError:
            print_index = None
    swatches: dict[str, tuple[int, int, int]] = {}
    for label, (pen, asked, own) in chosen.items():
        # Drawn flat, a row is a fill in the legend's own colour, whatever
        # the pens are: only the stacked documents print through a pen.
        exact_colour = pen_index is not None or (flat and label.casefold() not in kept_live)
        printed = asked if (exact_colour and label not in given_pens) else (own or asked)
        swatches[label] = printed
        how = "given" if label in given_pens else "matched"
        off = "" if own is None else f", the table's own {own}"
        typer.echo(f"    {label:<24} pen {pen:<4} {how}, printed in rgb{printed}{off}")
    if pen_index is not None:
        typer.echo(
            f"  the drawings print in {pen_set_name!r}: {source_name!r} with those pens set to "
            f"the legend's colours"
        )
    elif exact:
        typer.secho(
            f"  {_pen_set_refused(plan_sheet.last_pen_set_refusal)}, so the drawings print in "
            f"{source_name!r}'s own colours, the nearest it has",
            fg=typer.colors.YELLOW,
        )
    combos: dict[str, str] = {}
    for label, show, hide in legend_combinations(legend, also_show=also_show):
        name = ensure_layer_combination(
            connection, naming.named(f"{SET_WORD} {label}"), show=show, hide=hide, base=base
        )
        combos[label] = name
        on = ", ".join(repr(layer) for layer in show) or "nothing more"
        off = ", ".join(repr(layer) for layer in hide) or "nothing"
        typer.echo(f"  {label}: views on {name!r}, which is {base!r} with {on} on and {off} off")
    members = [
        PlanSet(
            label=row.label,
            layer_combination=combos[row.label],
            shadow_pen=pens[row.label],
            renovation_filter_guid=(filters or {}).get(row.label),
            hatch=live_hatch[row.label][0] if row.label in live_hatch else None,
            hatch_pen=live_hatch[row.label][1] if row.label in live_hatch else None,
        )
        for row in stack_order(legend)
    ]
    try:
        filters = _filter_guids(connection, filters or {})
    except ArchicadError as error:
        typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    members = [
        replace(member, renovation_filter_guid=filters.get(member.label)) for member in members
    ]
    for label, guid in filters.items():
        typer.echo(f"  {label}: seen under the renovation filter {guid}")
    try:
        options = combination_guids(connection, options or {})
    except ArchicadError as error:
        typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    members = [replace(member, design_option_guid=options.get(member.label)) for member in members]
    for label, guid in options.items():
        typer.echo(f"  {label}: seen under the Design Option Combination {guid}")
    designed = next((row.label for row in reversed(legend) if row.role == SCENARIO), None)
    if every_hour is not None and designed is None:
        typer.secho(
            "  --every-hour draws the designed row's own shadow, and no row here might be "
            "built: name it with --shadow-scenario. Not drawn.",
            fg=typer.colors.YELLOW,
        )
        if every_hour.only:
            raise typer.Exit(code=2)
        every_hour = None
    only_hours = every_hour is not None and every_hour.only
    if only_hours:
        # The drawing is the designed row's alone: its set with what stands
        # is still made, for the window and the documents' settings, and no
        # other row's.
        members = [member for member in members if member.label == designed]
    # The site outline first, while the plan the person left in front still
    # is: Tapir's lists of polylines and fills answer for the window in front,
    # and the outline is part of what the drawings frame (D240).
    boundary = context_model.boundary_layer(connection, "auto") if layout else None
    rings: list[list[tuple[float, float]]] = (
        boundary_rings(connection, boundary) if boundary else []
    )
    fitted, window, master_layout = _plan_fit(
        connection,
        plans,
        combinations=list(combos.values()),
        sheets=sheets,
        master_layout=master_layout,
        title_block_mm=title_block_mm + LEGEND_COLUMN_MM,
        scale=scale,
        layout=layout,
        reach_layers=[layer for row in legend if row.role == SCENARIO for layer in row.layers],
        site=ring_window(rings),
    )
    settings = replace(settings, scale=fitted)
    typer.echo(
        f"  {len(plans)} hours in {len(members)} sets, overhead with north up, each with "
        f"Archicad's sun and shadows; stacked bottom to top as "
        + " < ".join(member.label for member in members)
    )

    try:
        stack, said = make_shadow_plan_stack(connection, plans, settings=settings, members=members)
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    _note_made(said)
    mended, looked, note = mend_document_filters(connection)
    if mended:
        typer.echo(f"  took the storey filter off {mended} of {looked} documents")
    if note:
        typer.secho(f"  {note}", fg=typer.colors.YELLOW)
    typer.echo("    document                               sun altitude")
    for _, made in stack.piles:
        for one in made:
            typer.echo(
                f"    {one.view.name:<38} {one.plan.altitude_deg:6.1f}"
                + ("  (already there, re-set)" if one.reused else "")
            )
    typer.echo(clock.said("made the documents"))

    outline_pen: int | None = None
    if layout:
        if rings:
            try:
                outline_pen = nearest_pen(pen_table(connection, layout=True), BOUNDARY_RGB)
            except ArchicadError:
                outline_pen = None
            typer.echo(
                f"  the site: {len(rings)} outline(s) on {boundary!r}, drawn over every plan"
            )
        else:
            typer.secho(
                "  no site outline: no layer named for a boundary holds a slab, a fill or a "
                "polyline",
                fg=typer.colors.YELLOW,
            )
    if only_hours and window is None:
        typer.secho(
            "  the every-hour drawing needs the window of the plan, which could not be "
            "measured. Not drawn.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    if layout and flat and window is None and not only_hours:
        typer.secho(
            "  --flat needs the window of the plan, which could not be measured; the "
            "documents are stacked on the sheets instead",
            fg=typer.colors.YELLOW,
        )
    if (only_hours or (layout and flat)) and window is not None:
        try:
            _flat_shadow_plans(
                connection,
                plans,
                stack=stack,
                legend=legend,
                pens=pens,
                swatches=swatches,
                settings=settings,
                base=base,
                also_show=also_show,
                window=window,
                scale=fitted,
                sheets=sheets,
                master_layout=master_layout,
                subset=subset,
                layout_after=layout_after,
                title_block_mm=title_block_mm,
                rings=rings,
                outline_pen=outline_pen,
                clock=clock,
                filters=filters or {},
                hatches=hatches or {},
                every_hour=every_hour,
                options=options,
                outline_falls=outline_falls,
                live=() if only_hours else live,
                pen_table_index=print_index,
                stack_if_unread=unreadable,
                onto_design=onto_design,
                outlines_of=outlines_of,
                live_hatch={label: fill for label, (fill, _) in live_hatch.items()},
            )
        except _NothingReadError:
            typer.secho(
                f"  every document read as empty: Archicad {version} has not drawn them, "
                "which it does only when their layout is opened. Every row is kept live, "
                "the documents stacked on the sheets",
                fg=typer.colors.YELLOW,
            )
        else:
            typer.echo(f"  timing: the whole run took {duration_text(clock.total)}")
            return
    if every_hour is not None and window is not None:
        # The documents stay stacked on their sheets, and the every-hour
        # drawing is read out of the designed row's own beside them.
        _flat_shadow_plans(
            connection,
            plans,
            stack=stack,
            legend=legend,
            pens=pens,
            swatches=swatches,
            settings=settings,
            base=base,
            also_show=also_show,
            window=window,
            scale=fitted,
            sheets=sheets,
            master_layout=master_layout,
            subset=subset,
            layout_after=layout_after,
            title_block_mm=title_block_mm,
            rings=rings,
            outline_pen=outline_pen,
            clock=clock,
            filters=filters or {},
            hatches={},
            every_hour=replace(every_hour, only=True),
            options=options,
        )
    if layout:
        try:
            placed, removed, notes = make_stack_sheets(
                connection,
                stack,
                sheets=sheets,
                scale=fitted,
                master_layout=master_layout,
                title_block_mm=title_block_mm,
                window=window,
                pen_table_index=print_index,
                legend=[(_legend_words(row.label), swatches[row.label]) for row in legend],
                rings=rings,
                outline_pen=outline_pen,
                legend_hatches=[
                    (live_hatch[row.label][0], outlines_of[row.label])
                    if row.label in live_hatch
                    else None
                    for row in legend
                ],
            )
        except ArchicadError as error:
            typer.secho(
                f"  the documents are made; the sheets are not: {error}",
                fg=typer.colors.YELLOW,
                err=True,
            )
        else:
            for name in removed:
                typer.echo(f"  removed the earlier sheet {name!r}")
            for report in placed:
                typer.echo(report.describe())
            for note in notes:
                typer.secho(f"  {note}", fg=typer.colors.YELLOW)
            if subset:
                filing = file_under_subset(
                    connection,
                    [r.layout_name for r in placed],
                    subset,
                    flag="--subset",
                    after=layout_after,
                )
                typer.echo(filing.describe())
            typer.echo(clock.said("placed them on sheets"))
    typer.echo(
        f"  Archicad draws the shadows when a sheet is opened or its drawings updated; open "
        f"a {COMBINED_LABEL.lower()} sheet to check each row's colour shows only where the "
        f"rows above it cast nothing."
    )
    typer.echo(f"  timing: the whole run took {duration_text(clock.total)}")


_GUID = re.compile(r"^[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}$")


def _filter_name(connection: ArchicadConnection, guid: str) -> str:
    """A renovation filter's name in the Renovation palette, or its guid when
    the add-on will not say."""
    try:
        answer = connection.run_loriini("GetRenovationFilters", {})
    except ArchicadError:
        return guid
    for one in (answer or {}).get("renovationFilters") or []:
        if isinstance(one, dict) and str(one.get("guid", "")).casefold() == guid.casefold():
            return str(one.get("name") or guid)
    return guid


def _model_filter(connection: ArchicadConnection, given: str | None) -> str | None:
    """The renovation filter asked for, by its name or its guid, as its guid;
    ``None`` when none was. A name the project lacks is an ``ArchicadError``."""
    if not (given and given.strip()):
        return None
    return _filter_guids(connection, {"The model": given.strip()})["The model"]


def _views_filter(connection: ArchicadConnection, given: str | None) -> str | None:
    """The renovation filter a study's views are pinned to (D228): the one
    asked for, else the one most of the project's views carry, which is taken
    to be its planned state. Said either way, so the guess is never unseen."""
    guid = _model_filter(connection, given)
    if guid is not None:
        typer.echo(f"  renovation filter: {_filter_name(connection, guid)!r}, as asked")
        return guid
    guid = planned_renovation_filter(connection)
    if guid is not None:
        typer.echo(
            f"  renovation filter: {_filter_name(connection, guid)!r}, the one most of the "
            "project's views carry; choose another in the Model section, or with "
            "--renovation-filter"
        )
    return guid


def _filter_guids(connection: ArchicadConnection, filters: Mapping[str, str]) -> dict[str, str]:
    """Each row's renovation filter as its GUID, whether it was given as one
    or by the name the Renovation palette shows.

    A name is looked up in the project (the add-on's ``GetRenovationFilters``),
    so a preset can hold *LEP + 30%* and not a GUID that is another project's.
    """
    if all(_GUID.match(value) for value in filters.values()):
        return dict(filters)
    try:
        answer = connection.run_loriini("GetRenovationFilters", {})
    except ArchicadError as error:
        raise ArchicadError(
            "A renovation filter is named, and this add-on cannot list the project's "
            f"filters to find it ({error}). Install the current add-on, or give the "
            "filter's GUID."
        ) from error
    listed = [
        (str(one.get("name", "")), str(one.get("guid", "")))
        for one in (answer or {}).get("renovationFilters") or []
        if isinstance(one, dict)
    ]
    by_name = {" ".join(name.split()).casefold(): guid for name, guid in listed}
    found: dict[str, str] = {}
    for label, value in filters.items():
        if _GUID.match(value):
            found[label] = value
            continue
        guid = by_name.get(" ".join(value.split()).casefold())
        if not guid:
            raise ArchicadError(
                f"{label} is to be seen under the renovation filter {value!r}, and the "
                f"project has none of that name. It has: "
                f"{', '.join(name for name, _ in listed) or 'none'}."
            )
        found[label] = guid
    return found


def _row_filters(
    given: Sequence[str],
    legend: Sequence[LegendRow],
    *,
    flag: str = "--scenario-filter",
    what: str = "GUID",
) -> dict[str, str]:
    """``--scenario-filter`` as the filter each legend row is seen under, by
    the row's own spelling of its label; ``--scenario-fill`` likewise."""
    rows = {" ".join(row.label.split()).casefold(): row.label for row in legend}
    found: dict[str, str] = {}
    for entry in given:
        label, sep, guid = entry.rpartition("=")
        key = " ".join(label.split()).casefold()
        if not sep or not guid.strip() or key not in rows:
            raise typer.BadParameter(
                f"{flag} takes LABEL={what}, the label one of "
                f"{', '.join(row.label for row in legend) or 'the legend rows'}. "
                f"{entry!r} is not that."
            )
        found[rows[key]] = guid.strip()
    return found


class _NothingReadError(Exception):
    """Every document of the flat route read as empty: before Archicad 27 a
    document's drawing is drawn only once its layout is opened, on some
    projects, and the run keeps the rows live instead (D246)."""


def _row_colours(
    given: Sequence[str], legend: Sequence[LegendRow]
) -> dict[str, tuple[int, int, int]]:
    """``--row-colour`` as the colour each legend row is drawn in, by the
    row's own spelling of its label (D246)."""
    named = _row_filters(given, legend, flag="--row-colour", what="COLOUR")
    return {label: parse_colour(text) for label, text in named.items()}


def _every_hour_from_documents(
    connection: ArchicadConnection,
    plans: Sequence[ShadowPlan],
    designed: str,
    own: Mapping[tuple[str, dt.datetime], Any],
    *,
    every_hour: shadow_flat.EveryHour,
    master_layout: str | None,
    subset: str | None,
    layout_after: str = AT_END,
    sheets: str,
    clock: Stopwatch,
    pen_set: str | None = None,
) -> None:
    """The every-hour drawing from the documents: the designed row's own
    shadow at every hour, Archicad's, as dotted fills on the floor plan with
    the hour at each tip, its view and a sheet a day.

    The drawing the ``shadows`` command makes from Loriini's own cast, made
    here from the shadows read out of the documents that show the row alone
    -- so it agrees with the diagram's dashed outline, which is the same
    shadow.
    """
    series = shadow_flat.every_hour_series(designed, plans, own)
    ensure_model_database(connection)
    drawn = draw_shadow_series(
        connection,
        series,
        storey_index=every_hour.storey,
        all_hours=designed,
        only_all_hours=True,
        all_hours_colour=every_hour.colour,
        pen_set=pen_set,
    )
    # The report's table is by source, and this series has none: the
    # design's own area an hour is said instead.
    for line in drawn.describe().splitlines():
        if not line.rstrip().endswith(":  m2"):
            typer.echo(line)
    for instant in series.instants:
        typer.echo(f"  {instant.label:>5}: {instant.areas_m2.get(designed, 0.0):,.0f} m2")
    built = build_shadow_sheets(
        connection,
        series,
        storey_index=every_hour.storey,
        master_layout=master_layout,
        subset=subset,
        layout_after=layout_after,
        sheets=sheets,
        all_hours=True,
        only_all_hours=True,
        all_hours_extents=dict(drawn.all_hours_extents),
        all_hours_scale=every_hour.scale,
        pen_set=pen_set,
    )
    typer.echo(built.describe())
    typer.echo(clock.said(f"drew every hour of {designed} on the floor plan"))


def _flat_shadow_plans(
    connection: ArchicadConnection,
    plans: Sequence[ShadowPlan],
    *,
    stack: Stack,
    legend: Sequence[LegendRow],
    pens: Mapping[str, int],
    swatches: Mapping[str, tuple[int, int, int]],
    settings: ShadowPlanSettings,
    base: str,
    also_show: Sequence[str],
    window: PlanWindow,
    scale: float,
    sheets: str,
    master_layout: str | None,
    subset: str | None,
    layout_after: str = AT_END,
    title_block_mm: float,
    rings: Sequence[Sequence[tuple[float, float]]],
    outline_pen: int | None,
    clock: Stopwatch,
    filters: Mapping[str, str],
    hatches: Mapping[str, str],
    every_hour: shadow_flat.EveryHour | None = None,
    options: Mapping[str, str] | None = None,
    outline_falls: bool = False,
    live: Sequence[str] = (),
    pen_table_index: int | None = None,
    stack_if_unread: bool = False,
    onto_design: bool = False,
    outlines_of: Mapping[str, tuple[int, int, int]] | None = None,
    live_hatch: Mapping[str, int] | None = None,
) -> None:
    """The flat mode of the stacked shadow plans (``archicad.shadow_flat``).

    The stack's documents are made already. Here each row that might be built
    is given a second set that shows it without the buildings around it, for
    its outline; one document is made with no shadows, for the linework; the
    shadows are read out of every document on a working layout, an hour at a
    time; and they are drawn as fills in a worksheet a day, which the sheets
    then place under the linework.

    The ``live`` rows are not read: their documents go on the sheet as they
    are, in their place in the stack, printed in ``pen_table_index`` (D219).
    The rows drawn as fills between two live rows, or under or over them,
    are a band with a worksheet of its own (D220).
    """
    every = [layer for row in legend for layer in row.layers]
    standing = [layer for row in legend if row.role == BASELINE for layer in row.layers]
    scenarios = [row for row in legend if row.role == SCENARIO]
    only_hours = every_hour is not None and every_hour.only
    designed = scenarios[-1].label if scenarios else ""
    order, bands = shadow_flat.fill_bands([label for label, _ in stack.piles], live)
    on_sheet = {level.casefold() for level in order if isinstance(level, str)}
    if on_sheet:
        typer.echo(
            "  a cell, bottom to top: "
            + ", then ".join(
                f"{level} live" if isinstance(level, str) else "fills of " + ", ".join(bands[level])
                for level in order
            )
            + ", then the linework"
        )
    filled = [row for row in scenarios if row.label.casefold() not in on_sheet]
    alone: dict[str, tuple[MadePlan, ...]] = {}
    # Only what a cell of the sheet shows is read and drawn. The window is
    # everything the combinations show, which on a project with half a
    # kilometre of context each way is several times a cell at any scale
    # worth drawing at; the rest would be clipped off by the cell's frame.
    aspect = window.aspect
    per_day = collections.Counter(plan.when.date() for plan in plans)
    cells = max((cells_for(sheet_chunks(n, sheets)) for n in per_day.values()), default=1)
    try:
        master = choose_master(master_layouts(connection), master_layout)
        cell = cell_size_mm(
            connection,
            master.identifier,
            cells,
            title_block_mm=title_block_mm + LEGEND_COLUMN_MM,
            aspect=aspect,
        )
    except ArchicadError:
        cell = None
    if cell is not None:
        window = shadow_flat.window_a_cell_shows(window, cell, scale)
        typer.echo(
            f"  a cell is {cell[0]:.0f} x {cell[1]:.0f} mm, so {window.width:.0f} x "
            f"{window.height:.0f} m of the plan is read and drawn"
        )
    fresh = next(
        (
            one.effects
            for _, made in stack.piles
            for one in made
            if not one.reused and one.effects is not None
        ),
        None,
    )
    # A row drawn as fills is outlined by its shadow alone; a live row is
    # not, but the every-hour drawing is still read out of the design alone.
    # What stands is cast onto a live design's roofs, not the ground under
    # it, which needs the design's own shadow alone and its footprint (D246).
    dead_sources = [
        row.label for row in legend if row.role == BASELINE and row.label.casefold() not in on_sheet
    ]
    receiving = bool(
        onto_design
        and not only_hours
        and designed
        and designed.casefold() in on_sheet
        and dead_sources
    )
    outlined = [
        row
        for row in scenarios
        if row in filled
        or (every_hour is not None and row.label == designed)
        or (receiving and row.label == designed)
    ]
    try:
        for row in scenarios[-1:] if only_hours else outlined:
            word = f"{row.label} {shadow_flat.ALONE_WORD}"
            on = [*also_show, *row.layers]
            shown = {layer.casefold() for layer in on}
            combination = ensure_layer_combination(
                connection,
                naming.named(f"{PLANS_WORD} {word}"),
                show=on,
                hide=[layer for layer in every if layer.casefold() not in shown],
                base=base,
            )
            fill = dict(settings.shadow_fill)
            fill["fillPen"] = pens[row.label]
            fill["backgroundPen"] = pens[row.label]
            made, notes = make_shadow_plans(
                connection,
                plans,
                settings=replace(
                    settings,
                    layer_combination=combination,
                    shadow_fill=fill,
                    fill_uncut_surfaces=None,
                    uncut_surfaces=dict(STACK_SURFACES),
                    renovation_filter_guid=filters.get(row.label)
                    or settings.renovation_filter_guid,
                    design_option_guid=(options or {}).get(row.label)
                    or settings.design_option_guid,
                ),
                set_label=word,
                fresh=fresh,
            )
            fresh = next(
                (one.effects for one in made if not one.reused and one.effects is not None), fresh
            )
            _note_made(notes)
            alone[row.label] = tuple(made)
            why = "its dashed outline" if row in filled else "its shadow on its own roofs"
            typer.echo(
                f"  {row.label}: {len(made)} documents of it alone, on {combination!r}, for {why}"
            )
        if only_hours and every_hour is not None:
            mended, looked, _note = mend_document_filters(connection)
            if mended:
                typer.echo(f"  took the storey filter off {mended} of {looked} documents")
            alone_rows = [
                shadow_flat.FlatRow(
                    label=designed,
                    rgb=swatches[designed],
                    shadow_pen=pens[designed],
                    documents=(),
                    alone=alone[designed],
                )
            ]
            typer.echo("  reading the design's own shadow out of its documents:")
            _whole, own_alone = shadow_flat.read_shadows(
                connection,
                alone_rows,
                scale=scale,
                window=window,
                master_layout=master_layout,
                say=typer.echo,
            )
            typer.echo(clock.said("read the shadows"))
            _every_hour_from_documents(
                connection,
                plans,
                designed,
                own_alone,
                every_hour=every_hour,
                master_layout=master_layout,
                subset=subset,
                layout_after=layout_after,
                sheets=sheets,
                clock=clock,
                pen_set=settings.pen_set,
            )
            return
        # The linework: what stands and the last row that might be built,
        # which is the designed one, with no shadows.
        last = scenarios[-1].layers if scenarios else ()
        on = [*also_show, *standing, *last]
        shown = {layer.casefold() for layer in on}
        base_combination = ensure_layer_combination(
            connection,
            naming.named(f"{PLANS_WORD} {shadow_flat.BASE_LABEL}"),
            show=on,
            hide=[layer for layer in every if layer.casefold() not in shown],
            base=base,
        )
        base_view = shadow_flat.make_base_document(
            connection,
            settings=replace(
                settings, layer_combination=base_combination, shadow_fill={}, uncut_surfaces=None
            ),
        )
        roofs_document: MadePlan | None = None
        if outline_falls and filled and standing:
            roofs_document = shadow_flat.make_roofs_document(
                connection, plans[0], settings=settings, standing=standing, base=base
            )
            typer.echo(
                "  a document of what stands with no ground under it, to tell a roof from a "
                "street: the outlines follow the shadow where it falls"
            )
        design_ground: MadePlan | None = None
        footprint_label = f"{designed} {shadow_flat.ROOFS_LABEL}"
        if receiving:
            design_row = next(row for row in scenarios if row.label == designed)
            design_ground = shadow_flat.make_roofs_document(
                connection,
                plans[0],
                settings=replace(
                    settings,
                    renovation_filter_guid=filters.get(designed) or settings.renovation_filter_guid,
                    design_option_guid=(options or {}).get(designed) or settings.design_option_guid,
                ),
                standing=design_row.layers,
                base=base,
                label=footprint_label,
            )
            typer.echo(
                f"  a document of {designed} with no ground under it, for its footprint: "
                f"{', '.join(dead_sources)} cast onto its roofs, not the ground under it"
            )
        mended, looked, _note = mend_document_filters(connection)
        if mended:
            typer.echo(f"  took the storey filter off {mended} of {looked} documents")
        typer.echo(clock.said("made the outline documents and the base document"))

        hatch_of: dict[str, int] = {}
        solid_fill = attribute_index(connection, "Fill", shadow_flat.SOLID_FILLS)
        for label, fill_name in hatches.items():
            found = attribute_index(connection, "Fill", (fill_name,))
            if found is None:
                raise ArchicadError(
                    f"--scenario-fill names the fill {fill_name!r} for {label}, and the "
                    "project has no fill of that name."
                )
            if found == solid_fill:
                # Named so the row has no hatch: left out, and not defaulted.
                typer.echo(f"  {label}: drawn solid, as asked")
                continue
            hatch_of[label] = found
            typer.echo(f"  {label}: drawn in the fill {fill_name!r}")
        # A compared row no fill is named for is hatched all the same, in
        # dashed lines the colour of its outline over its own blue: several
        # envelopes in several pale blues are not told apart on paper. The
        # designed row, the last, stays solid.
        dashed_fill = attribute_index(connection, "Fill", shadow_flat.DEFAULT_HATCH)
        for row in scenarios[:-1]:
            if row.label in hatches or dashed_fill is None or dashed_fill == solid_fill:
                continue
            if row not in filled:
                continue
            hatch_of[row.label] = dashed_fill
            typer.echo(f"  {row.label}: drawn in the project's dashed fill, none being named")
        rows = [
            shadow_flat.FlatRow(
                label=label,
                rgb=swatches[label],
                shadow_pen=pens[label],
                documents=tuple(made),
                alone=alone.get(label, ()),
                hatch=hatch_of.get(label),
                outline=(outlines_of or {}).get(label),
            )
            for label, made in stack.piles
            if label.casefold() not in on_sheet
        ]
        # A live design is not read, but the every-hour drawing is read out
        # of its documents alone.
        read_too: list[shadow_flat.FlatRow] = []
        if (
            (every_hour is not None or receiving)
            and designed.casefold() in on_sheet
            and designed in alone
        ):
            read_too.append(
                shadow_flat.FlatRow(
                    label=designed,
                    rgb=swatches[designed],
                    shadow_pen=pens[designed],
                    # With what stands cast onto it, the design's own
                    # documents are read as well: the shadow on its roofs.
                    documents=tuple(dict(stack.piles)[designed]) if receiving else (),
                    alone=alone[designed],
                )
            )
        typer.echo("  reading the shadows out of the documents, an hour at a time:")
        whole, own = shadow_flat.read_shadows(
            connection,
            [*rows, *read_too],
            scale=scale,
            window=window,
            master_layout=master_layout,
            say=typer.echo,
        )
        if stack_if_unread and whole and all(shape.is_empty for shape in whole.values()):
            raise _NothingReadError
        if receiving and design_ground is not None:
            footprint = shadow_flat.read_roofs(
                connection,
                design_ground,
                scale=scale,
                window=window,
                master_layout=master_layout,
                say=typer.echo,
                label=footprint_label,
            )
            whole, on_roofs = shadow_flat.onto_design(
                whole,
                own,
                design=designed,
                footprint=footprint,
                receives=dead_sources[0],
                cut=[row.label for row in rows],
                hours=[plan.when for plan in plans],
            )
            if footprint.is_empty or footprint.area < shadow_flat.LEAST_M2:
                typer.secho(
                    f"  {designed}'s document with no ground drew nothing, so its footprint is "
                    "not known: the rows are drawn as their documents saw them",
                    fg=typer.colors.YELLOW,
                )
            else:
                typer.echo(
                    f"  {designed} stands on {footprint.area:,.0f} m2: the fills are kept off "
                    f"it, and {dead_sources[0]} given what falls on its roofs, "
                    + ", ".join(
                        f"{when:%H:%M} {area:,.0f} m2" for when, area in sorted(on_roofs.items())
                    )
                )
        roofs = (
            shadow_flat.read_roofs(
                connection,
                roofs_document,
                scale=scale,
                window=window,
                master_layout=master_layout,
                say=typer.echo,
            )
            if outline_falls and filled
            else None
        )
        typer.echo(clock.said("read the shadows"))

        days: dict[str, list[dt.datetime]] = {}
        for plan in plans:
            days.setdefault(plan.when.strftime("%B %d").upper(), []).append(plan.when)
        worksheets: dict[str, list[tuple[str, str]]] = {}
        fills = outlines = 0
        lost = 0.0
        for day, hours in days.items():
            for index, band in enumerate(bands):
                # The outlines go in the top band's worksheet, over every
                # band, as they lay over every fill in the one worksheet.
                name = shadow_flat.worksheet_name(day) + shadow_flat.band_word(order, index)
                item, drawn, lines, refused = shadow_flat.draw_flat_worksheet(
                    connection,
                    rows,
                    hours,
                    whole,
                    own,
                    name=name,
                    window=window,
                    say=typer.echo,
                    roofs=roofs,
                    fill=set(band),
                    outline=index == len(bands) - 1,
                )
                worksheets.setdefault(day, []).append((item, name))
                fills += drawn
                outlines += lines
                lost += refused
        typer.echo(clock.said("drew them as fills"))
        if every_hour is not None:
            _every_hour_from_documents(
                connection,
                plans,
                designed,
                own,
                every_hour=every_hour,
                master_layout=master_layout,
                subset=subset,
                layout_after=layout_after,
                sheets=sheets,
                clock=clock,
                pen_set=settings.pen_set,
            )
        placed, removed, notes = shadow_flat.make_flat_sheets(
            connection,
            stack.piles[0][1],
            worksheets,
            base_view,
            sheets=sheets,
            scale=scale,
            window=window,
            master_layout=master_layout,
            title_block_mm=title_block_mm,
            legend=[(_legend_words(row.label), swatches[row.label]) for row in legend],
            rings=rings,
            outline_pen=outline_pen,
            aspect=aspect,
            legend_outlines=[
                shadow_flat.outline_colours(rows).get(row.label)
                or ((outlines_of or {}).get(row.label) if row.label in (live_hatch or {}) else None)
                for row in legend
            ],
            legend_hatches=[
                hatch_of.get(row.label) or (live_hatch or {}).get(row.label) for row in legend
            ],
            live=[(label, made) for label, made in stack.piles if label.casefold() in on_sheet],
            order=order,
            pen_table_index=pen_table_index,
        )
    except ArchicadError as error:
        typer.secho(f"  the flat diagram stopped: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    report = shadow_flat.FlatReport(
        worksheet=", ".join(
            name for bands_of_day in worksheets.values() for _, name in bands_of_day
        ),
        fills=fills,
        outlines=outlines,
        refused_m2=lost,
        sheets=tuple(placed),
        removed=tuple(removed),
        notes=tuple(notes),
    )
    for name in removed:
        typer.echo(f"  removed the earlier sheet {name!r}")
    typer.echo(report.describe())
    for note in notes:
        typer.secho(f"  {note}", fg=typer.colors.YELLOW)
    if subset:
        filing = file_under_subset(
            connection, [r.layout_name for r in placed], subset, flag="--subset", after=layout_after
        )
        typer.echo(filing.describe())
    typer.echo(clock.said("placed them on sheets"))


def _site_rings_of(
    bundle: site_pipeline.ContextBundle | site_pipeline.SiteBundle,
) -> tuple[tuple[tuple[float, float], ...], ...]:
    """The site's rings, in longitude and latitude, from whichever bundle is
    the run's reference: the site bundle carries them; the context bundle,
    which stands in with --no-site, carries the site's lots."""
    rings = getattr(bundle, "site_rings", None)
    if rings:
        return tuple(tuple(ring) for ring in rings)
    return tuple(
        tuple(ring)
        for feature in bundle.site_lots["features"]
        for ring in rings_of(feature.get("geometry"))
    )


def _documents_root() -> Path:
    """The person's Documents, or their home folder where there is none."""
    documents = Path.home() / "Documents"
    return documents if documents.is_dir() else Path.home()


def _site_out_dir(address: str, out: Path | None) -> Path:
    """Where a run keeps what it fetched: under Documents, by address, unless told."""
    if out is not None:
        return out
    return _documents_root() / "Loriini" / "site-analysis" / site_pipeline.slug(address)


def _qa_out_dir(project: str, out: Path | None) -> Path:
    """Where the QA files go: under Documents, by project, unless told (D244).

    Not the working directory, which it was. A run the window starts from
    Archicad's menu works in Archicad's own folder under Program Files, where
    nobody may write, and the sample's export died making its folder there,
    after it had written its values into the model.
    """
    if out is not None:
        return out.expanduser().resolve()
    return _documents_root() / "Loriini" / "QA" / (site_pipeline.slug(project) or "project")


def _writable_folder(folder: Path, *, what: str, already: str = "") -> None:
    """Make the folder, or stop the run saying where it could not write and
    what to do -- rather than a traceback, at the end of a run that may have
    done half its work. ``already`` says what that half was."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        typer.secho(
            f"could not write {what} to {folder}: {error.strerror or error}. "
            + (f"{already} " if already else "")
            + "Name a folder that can be written to -- --out, or the tables folder "
            "in General -- and run again.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1) from error


def _say_which_worksheets_are_missing(
    connection: ArchicadConnection, *, context: bool, site: bool
) -> None:
    """Warn at the start about a sheet that will stop for a person at the end.

    A worksheet already in the project is entered by the run without help; one
    the run has to create is refused by Archicad until a person double-clicks
    it, and no save, reopen or API call substitutes (D95, D96). That refusal
    arrives after the fetching and the drawing -- four minutes in on a real
    site -- which is the worst moment to learn of it and the reason this looks
    first.

    It does not refuse to run. The sheet still draws once the worksheet is
    opened, and a person who is at the machine may not care; what they should
    not have to do is find out late.
    """
    wanted = [
        naming.named(word)
        for word, asked in ((site_drawing.CONTEXT_WORD, context), (site_drawing.SITE_WORD, site))
        if asked
    ]
    if not wanted:
        return
    try:
        missing = [name for name in wanted if not site_drawing._worksheet_by_name(connection, name)]
    except ArchicadError:
        # A project that will not answer about its navigator is a problem the
        # drawing step reports properly; this is a courtesy, not a gate.
        return
    if not missing:
        return
    typer.secho(
        "  not in the project yet: " + ", ".join(repr(name) for name in missing),
        fg=typer.colors.YELLOW,
    )
    typer.secho(
        "  The run will create each one and then stop until it is double-clicked in the "
        "Project Map -- Archicad refuses to enter a worksheet the API just made, and a "
        "save or a reopen does not lift it. Put these worksheets in the office template, "
        "or make them once by hand, and no run asks again.",
        fg=typer.colors.YELLOW,
    )


@app.command("site")
@app.command("site-analysis", hidden=True)
def site_analysis(
    address: Annotated[
        str | None,
        typer.Argument(help='The site, e.g. "26-30 Campsie St, Campsie NSW 2194". NSW only.'),
    ] = None,
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    context: Annotated[
        bool, typer.Option("--context/--no-context", help="The context analysis worksheet.")
    ] = True,
    site: Annotated[
        bool, typer.Option("--site/--no-site", help="The site analysis worksheet.")
    ] = True,
    summary: Annotated[
        bool,
        typer.Option(
            "--summary/--no-summary", help="The summary of controls, drawn on a layout of its own."
        ),
    ] = True,
    scale: Annotated[
        float, typer.Option("--scale", help="Denominator of the context sheet's scale.")
    ] = 3000.0,
    site_scale: Annotated[
        float | None,
        typer.Option(
            "--site-scale", help="The site sheet's scale. Chosen to fit the site by default."
        ),
    ] = None,
    lot: Annotated[
        list[str] | None,
        typer.Option(
            "--lot",
            help=(
                "The site's lot, as on the title: 34//DP1206876. Once per lot, or several "
                "separated by commas. For an address the register puts on more than one "
                "lot; the address then only titles the sheets."
            ),
        ),
    ] = None,
    anchor: Annotated[
        str | None,
        typer.Option(
            "--anchor",
            help=(
                "Where the site lands: 'location' puts it where the project's own "
                "georeferencing says it is; 'site' puts a point of the site at the project "
                "origin. By default 'site' for a project whose location was never set, "
                "'location' for one that was."
            ),
        ),
    ] = None,
    origin_at: Annotated[
        str | None,
        typer.Option(
            "--origin-at",
            help=(
                "With --anchor site: which point of the site is the project origin -- "
                "'centre', or 'bottom-left', 'bottom-right', 'top-left', 'top-right' as the "
                "plan reads them. 'bottom-left' by default: a model is set out from a "
                "corner of the lot."
            ),
        ),
    ] = None,
    square_to_site: Annotated[
        bool,
        typer.Option(
            "--square-to-site/--no-square-to-site",
            help=(
                "With --anchor site: turn the site so its longest boundary runs level across "
                "the plan, and write the project's north to match, so the sun is right."
            ),
        ),
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out", help="Folder for what was fetched. Documents/Loriini/site-analysis by default."
        ),
    ] = None,
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from", help="Draw the bundles saved in this folder's data/ instead of fetching."
        ),
    ] = None,
    with_aerial: Annotated[
        bool,
        typer.Option(
            "--aerial/--no-aerial",
            help=(
                "Fetch the aerial photo and place it under both sheets; on by default. "
                "--aerial-as chooses how it is placed. The tiles are also saved as "
                "georeferenced JPEGs."
            ),
        ),
    ] = True,
    fetch_only: Annotated[
        bool,
        typer.Option("--fetch-only", help="Fetch and save the bundles; do not touch Archicad."),
    ] = False,
    view: Annotated[
        bool,
        typer.Option("--view/--no-view", help="Make a view of each worksheet in the View Map."),
    ] = True,
    layout: Annotated[
        bool,
        typer.Option(
            "--layout/--no-layout", help="Also put each sheet's view on a layout of its own."
        ),
    ] = True,
    master_layout: Annotated[
        str | None,
        typer.Option(
            "--master-layout",
            help="The sheets' master. Without it you are asked which, from the project's masters.",
        ),
    ] = None,
    subset: Annotated[
        str | None,
        typer.Option("--subset", help="Layout Book subset the sheets go into." + SUBSET_PATH_HELP),
    ] = None,
    layout_after: LayoutAfter = AT_END,
    title_block_mm: Annotated[
        float,
        typer.Option(
            "--title-block-mm",
            help="Width kept clear beside the map, for the legend and the title block under it. "
            "For a title block the height of the page, its width and 115 more.",
        ),
    ] = TITLE_BLOCK_MM,
    title_foot_mm: Annotated[
        float,
        typer.Option(
            "--title-foot-mm",
            help="Height kept clear along the bottom, for a master with its title block there.",
        ),
    ] = 0.0,
    model: Annotated[
        bool,
        typer.Option(
            "--model/--no-model",
            help="Also model the terrain and the neighbouring buildings, on the LORIINI layer.",
        ),
    ] = False,
    fit_layer: Annotated[
        str,
        typer.Option(
            "--fit-layer",
            help=(
                "Layer the site boundary is drawn on in the file; the fetched lot is turned "
                "and moved to sit on it. 'auto' finds a layer named for a boundary; 'none' "
                "skips the fit."
            ),
        ),
    ] = "auto",
    north: Annotated[
        str,
        typer.Option(
            "--north",
            help=(
                "What the project's north angle is: 'true' (Archicad's meaning) or 'grid', "
                "an MGA bearing typed from the survey plan."
            ),
        ),
    ] = "true",
    model_radius: Annotated[
        float,
        typer.Option(
            "--model-radius",
            help="Metres each way around the site the model covers. 0: the site sheet's extent.",
        ),
    ] = 500.0,
    trees: Annotated[
        bool,
        typer.Option(
            "--trees/--no-trees",
            help=(
                "With --model: the trees the registers record, each an object as wide as its "
                "canopy, on a layer of their own. Needs the Conceptual Tree Model object in "
                "the project's library."
            ),
        ),
    ] = False,
    future: Annotated[
        bool,
        typer.Option(
            "--future/--no-future",
            help=(
                "The future context: each existing building near the site, on its own "
                "footprint, raised to the storeys the LEP's height control allows there. "
                "Drawn on the site sheet and stood as slabs on the 'Site Context.Future "
                "buildings' layer."
            ),
        ),
    ] = False,
    future_reach: Annotated[
        float,
        typer.Option(
            "--future-reach",
            help="Metres from the site's boundary a building is still its future context.",
        ),
    ] = future_context.DEFAULT_REACH_M,
    future_slabs: Annotated[
        bool,
        typer.Option(
            "--future-slabs/--no-future-slabs",
            help=(
                "With --future: stand the raised neighbours as slabs in the model. "
                "--no-future-slabs draws them on the site sheet only, for a run "
                "beside another that stands them in its own place."
            ),
        ),
    ] = True,
    datum: Annotated[str, typer.Option("--datum", help=context_model.DATUM_HELP)] = "project",
    theme: Annotated[
        str,
        typer.Option(
            "--theme",
            help=(
                "The context sheet's house style: flamingo (paper and four tints), kingfisher (the "
                "masterplan palette in colour), heron (the office sheet over a grey aerial) or "
                "canary (heron in the ePlanning zone colours): site-analyst.com's four."
            ),
        ),
    ] = site_theme.DEFAULT_THEME,
    site_theme_id: Annotated[
        str,
        typer.Option(
            "--site-theme",
            help=(
                "The site sheet's house style: heron (black and one colour over a grey aerial, "
                "crown suns), kingfisher (paper, sun paths in dots), flamingo (paper, the office's "
                "drawn marks), or canary (the classic sheet, one climate circle): "
                "site-analyst.com's four."
            ),
        ),
    ] = site_theme.DEFAULT_SITE_THEME,
    aerial_as: Annotated[
        str,
        typer.Option(
            "--aerial-as",
            help=(
                "What the orthophoto is placed as: 'figure', a picture on the sheet, or "
                "'drawing', which has a frame, a ratio and a row in the Drawing Manager. "
                "Neither links to the file; the API has no way to."
            ),
        ),
    ] = "figure",
    future_zones: Annotated[
        str,
        typer.Option(
            "--future-zones",
            help=(
                "LEP zones a flat building may stand in, comma separated. A building on "
                "land zoned otherwise keeps its height: its future is what stands."
            ),
        ),
    ] = ",".join(future_context.DEFAULT_ZONES),
    set_location: Annotated[
        bool | None,
        typer.Option(
            "--set-location/--keep-location",
            help=(
                "Set the project location to the site. By default when the project is still "
                "on a city preset, when the site was fitted to the boundary drawn in the file, "
                "and with --anchor site, where the origin is now a point on the site."
            ),
        ),
    ] = None,
    wait_minutes: Annotated[
        float,
        typer.Option(
            "--wait-minutes",
            help=(
                "How long to wait for a worksheet to be opened by hand when Archicad refuses "
                "to make it current, which it does for one made in this session."
            ),
        ),
    ] = 5.0,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix",
            help=(
                "What every layer, worksheet and view is named under. Defaults "
                "to 'Site |', the site analysis's own."
            ),
        ),
    ] = None,
    context_prefix: Annotated[
        str | None,
        typer.Option(
            "--context-prefix",
            help=(
                "The office's own site group, the number in front of "
                "'Site Context.Terrain', '.Roads' and '.Buildings', if it has "
                "one. The "
                "neighbours and the ground under them go there, one layer per "
                "kind, rather than on a layer of this tool's own, so a "
                "colleague finds them where neighbours live. A layer the "
                "template already has is used, not duplicated; point this at a "
                "group the project does not have and the layers are made. "
                "None by default: 'Site Context.Buildings' on its own."
            ),
        ),
    ] = None,
) -> None:
    """Draw the context analysis, site analysis and development summary for
    an address into worksheets of the open project.

    Fetched from open data -- the NSW cadastre, ePlanning, topography,
    the City of Sydney's contours and trees inside its area, Transport for
    NSW, OpenStreetMap and Valhalla -- and drawn as native fills, lines
    and texts at true ground scale in the project's own frame, with a view of
    each sheet at its scale. Needs the Loriini add-on: a
    worksheet can only be drawn into in the session that made it through the
    add-on's own command.
    """
    banner()
    naming.set_prefix(layer_prefix, default=naming.SITE_PREFIX)
    sheet_layout.keep_foot_clear(title_foot_mm)
    site_drawing.fit_the_map(title_block_mm)
    # The context is filed under the office's site group rather than the
    # tool's own number: it is the neighbourhood, not the study.
    try:
        naming.set_context_prefix(context_prefix)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--context-prefix") from error
    if north not in ("true", "grid"):
        typer.secho("  --north takes 'true' or 'grid'.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    if not site_theme.is_theme(theme):
        typer.secho(
            f"  no context theme named {theme!r}; drawing in {site_theme.theme(theme).label}.",
            fg=typer.colors.YELLOW,
        )
    if not site_theme.is_site_theme(site_theme_id):
        typer.secho(
            f"  no site theme named {site_theme_id!r}; drawing in "
            f"{site_theme.site_theme(site_theme_id).label}.",
            fg=typer.colors.YELLOW,
        )
    theme = site_theme.theme(theme).id
    site_theme_id = site_theme.site_theme(site_theme_id).id
    if anchor is not None and anchor not in ("location", "site"):
        typer.secho("  --anchor takes 'location' or 'site'.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    if origin_at is not None and origin_at not in site_drawing.ORIGIN_CHOICES:
        typer.secho(
            f"  --origin-at takes one of {', '.join(site_drawing.ORIGIN_CHOICES)}.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    if (square_to_site or origin_at is not None) and anchor == "location":
        typer.secho(
            "  --square-to-site and --origin-at place the site in a frame of Loriini's own, "
            "which is --anchor site; with --anchor location the project says where the site is.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    if from_dir is None and not (address or "").strip():
        typer.secho(
            "  Give an address, or --from a folder of saved bundles.", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(code=2)
    if not (context or site or summary or model or future):
        typer.secho(
            "  Nothing to do: every sheet, the model and the future context are switched off.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)

    where = from_dir if from_dir is not None else _site_out_dir(address or "", out)
    typer.echo(f"  run folder: {where}")

    connection: ArchicadConnection | None = None
    geo: GeoLocation | None = None
    if not fetch_only:
        # Without the switch to a floor plan every other command makes: this
        # one draws into whatever worksheet a person has put in front, and
        # moving the database off it first is the one way to lose that.
        connection = _connect(port, timeout, switch_database=False)
        _say_which_worksheets_are_missing(connection, context=context, site=site)
        try:
            geo = read_geo_location(connection)
            typer.echo(f"  project location: {geo.describe()}")
            if geo.looks_like_a_city_preset and anchor == "location":
                typer.secho(
                    "  the project location is a city preset, not a surveyed site. With "
                    "--anchor location the site lands where the preset says, which may be "
                    "kilometres from the model; --anchor site puts it at the project origin.",
                    fg=typer.colors.YELLOW,
                )
        except ArchicadError as error:
            if anchor == "location":
                typer.secho(
                    f"  {error}\n  Set the project location, or use --anchor site.",
                    fg=typer.colors.RED,
                    err=True,
                )
                raise typer.Exit(code=2) from error
            typer.secho(
                f"  {error}; drawing north-up at the project origin.", fg=typer.colors.YELLOW
            )

    # Where the site lands, when nobody said. A project that was never
    # located -- no location at all, or still Archicad's city preset -- has
    # nothing in it for the site to line up with, so the site is put on its
    # origin, at a corner of the lot as a model is set out (asked 17 October
    # 2026). One that was located keeps its georeferencing, which in an
    # office file already puts the origin on the boundary.
    if anchor is None:
        unlocated = connection is not None and (geo is None or geo.looks_like_a_city_preset)
        anchor = "site" if unlocated else "location"
        if unlocated:
            typer.echo("  the project was never located, so the site goes on its origin")
    if origin_at is None:
        origin_at = "bottom-left" if anchor == "site" else "centre"
    placing = square_to_site or origin_at != "centre"

    def fetch_or_load(
        kind: str, wanted: bool, loader: Callable[[Path], Any], runner: Callable[[], Any]
    ) -> Any:
        if not wanted:
            return None
        if from_dir is not None:
            path = from_dir / "data" / f"{kind}.json"
            if not path.is_file():
                typer.secho(f"  no saved {kind} bundle at {path}; skipped.", fg=typer.colors.YELLOW)
                return None
            typer.echo(f"  loaded {path}")
            return loader(path)
        try:
            return runner()
        except (ValueError, OSError) as error:
            typer.secho(f"  {kind}: {error}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error

    try:
        lots = [lot_id(part) for entry in lot or [] for part in entry.split(",") if part.strip()]
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--lot") from error

    say: Callable[[str], None] = typer.echo
    # A page that is not north-up needs more ground than the north-up field:
    # its corners lie outside it. The turn itself is not known until the lot
    # is, so the fetch allows for any.
    north_deg = geo.project_north_bearing_deg if geo is not None else 0.0
    any_turn = square_to_site or abs((north_deg + 180.0) % 360.0 - 180.0) > 0.5
    context_bundle = fetch_or_load(
        "context",
        context,
        site_pipeline.load_context,
        lambda: site_pipeline.run_context(
            address or "",
            scale=scale,
            out_dir=where,
            with_aerial=with_aerial,
            any_turn=any_turn,
            lots=lots,
            log=say,
        ),
    )
    site_bundle = fetch_or_load(
        "site",
        site,
        site_pipeline.load_site,
        lambda: site_pipeline.run_site(
            address or "",
            scale=site_scale,
            out_dir=where,
            with_aerial=with_aerial,
            any_turn=any_turn,
            lots=lots,
            log=say,
        ),
    )
    summary_bundle = fetch_or_load(
        "summary",
        summary,
        site_pipeline.load_summary,
        lambda: site_pipeline.run_summary(address or "", out_dir=where, lots=lots, log=say),
    )
    for bundle in (context_bundle, site_bundle):
        for warning in getattr(bundle, "warnings", ()):
            typer.secho(f"  WARN {warning}", fg=typer.colors.YELLOW)

    model_bundle = site_bundle
    if (model or future) and model_radius > 0:
        model_bundle = fetch_or_load(
            "model",
            True,
            site_pipeline.load_site,
            lambda: site_pipeline.run_model(
                address or "", radius_m=model_radius, out_dir=where, lots=lots, log=say
            ),
        )
    if connection is None:
        typer.echo("  fetched only; nothing drawn.")
        return

    # The boundary drawn in the file, when there is one, says where the site
    # really sits: the fetched lot is turned and moved onto it, and that fit
    # is the frame for everything. It reads the floor plan, so it is saved
    # for the runs that stand in a worksheet.
    reference = site_bundle if site_bundle is not None else context_bundle
    if reference is None:
        reference = model_bundle
    fit: site_drawing.Fit | None = None
    fit_path = where / "data" / "fit.json"
    if reference is not None and fit_layer.casefold() != "none":
        base = site_drawing.frame_for(
            geo, site_centre=reference.centre_lonlat, anchor=anchor, north=north
        )
        _, here_kind, here_name = site_drawing._standing_in(connection)
        # A 3D window or a section in front costs nothing to leave; only a
        # worksheet or a layout does (D84), and those are left alone.
        if here_kind not in ("FloorPlan", "Worksheet", "Layout", "Detail", ""):
            context_model._on_the_floor_plan(connection)
            _, here_kind, here_name = site_drawing._standing_in(connection)
        layer_name = context_model.boundary_layer(connection, fit_layer)
        if layer_name is None:
            if fit_layer.casefold() != "auto":
                typer.secho(f"  no layer named {fit_layer!r}; no fit.", fg=typer.colors.YELLOW)
        elif here_kind == "FloorPlan":
            points = context_model.boundary_points(connection, layer_name)
            if len(points) >= 3:
                try:
                    fit = site_drawing.fit_frame(base, _site_rings_of(reference), points)
                except ValueError as error:
                    typer.secho(f"  no fit: {error}", fg=typer.colors.YELLOW)
            else:
                typer.secho(
                    f"  layer {layer_name!r} holds no points to fit to.", fg=typer.colors.YELLOW
                )
            if fit is not None and fit.residual_m > 5.0:
                typer.secho(
                    f"  the fit to {layer_name!r} is poor ({fit.describe()}); not used.",
                    fg=typer.colors.YELLOW,
                )
                fit = None
            if fit is not None:
                fit_path.parent.mkdir(parents=True, exist_ok=True)
                fit_path.write_text(json.dumps(fit.as_dict(), indent=2), encoding="utf-8")
                typer.echo(f"  fitted to {layer_name!r}: {fit.describe()}")
                grid_like = abs(fit.turn_deg + base.convergence_deg) < 0.25
                if north == "true" and grid_like:
                    typer.echo(
                        "  the turn is the grid convergence: this file's north is an MGA grid "
                        "bearing (--north grid would land it without the fit)."
                    )
                elif note := fit.turned_from_north(f"on {layer_name!r}"):
                    typer.secho(f"  {note}", fg=typer.colors.YELLOW)
        elif fit_path.is_file():
            fit = site_drawing.Fit.from_dict(json.loads(fit_path.read_text(encoding="utf-8")))
            typer.echo(f"  using the fit saved at {fit_path}: {fit.describe()}")
            if note := fit.turned_from_north("saved from an earlier run"):
                typer.secho(f"  {note}", fg=typer.colors.YELLOW)
        else:
            typer.secho(
                f"  the boundary fit reads the floor plan, and {here_name or here_kind!r} is "
                "in front; no saved fit, so the frame is unfitted.",
                fg=typer.colors.YELLOW,
            )

    if fit is not None and placing:
        typer.echo(
            "  the boundary drawn in the file places the site; --square-to-site and "
            "--origin-at are not applied over it."
        )

    def frame_and_offset(bundle: Any, *, quiet: bool = False) -> site_drawing.Frame:
        if fit is not None:
            return fit.frame
        frame = site_drawing.frame_for(
            geo, site_centre=bundle.centre_lonlat, anchor=anchor, north=north
        )
        if anchor == "site" and placing and reference is not None:
            frame = site_drawing.placed_frame(
                frame, _site_rings_of(reference), square=square_to_site, origin_at=origin_at
            )
        if quiet:
            return frame
        x, y = frame.project(*bundle.centre_lonlat)
        distance = math.hypot(x, y)
        typer.echo(
            f"  site centre lands at ({x:,.1f}, {y:,.1f}) m in the project frame, "
            f"{distance / 1000:.2f} km from the origin; MGA zone {frame.zone}, "
            f"project +Y at bearing {frame.plus_y_bearing_deg:.2f}"
        )
        if anchor == "site" and square_to_site:
            typer.echo("    turned so the site's longest boundary runs level across the plan")
        if anchor == "site" and origin_at != "centre":
            typer.echo(f"    the site's {origin_at} corner is the project origin")
        if distance > 5000.0:
            typer.secho(
                "  that is a long way from the model. If the project location is not this "
                "site's, rerun with --anchor site.",
                fg=typer.colors.YELLOW,
            )
        return frame

    # The future context is worked out once, in the frame the sheets and the
    # model share, so the outline on the sheet and the slab in the model are
    # the same envelope.
    if aerial_as not in ("figure", "drawing"):
        raise typer.BadParameter(
            "--aerial-as takes 'figure' or 'drawing'.", param_hint="--aerial-as"
        )
    try:
        datum_m = context_model.parse_datum(datum)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--datum") from error
    future_options = future_context.FutureOptions(
        reach_m=future_reach,
        zones=tuple(z.strip().upper() for z in future_zones.split(",") if z.strip()),
        datum_m=datum_m,
    )
    future_report: future_context.FutureReport | None = None
    if future:
        source = model_bundle if model_bundle is not None else site_bundle
        if source is None:
            typer.secho(
                "  nothing to work the future context from; no bundle.", fg=typer.colors.YELLOW
            )
        else:
            typer.echo("working out the future context from the controls...")
            future_report = future_context.future_envelopes(
                source, frame_and_offset(source), future_options
            )
            typer.echo(future_report.describe())
            if not source.furniture.buildings:
                typer.secho(
                    "  no building footprints in the bundle, so there is nothing to raise; "
                    "the future context is empty.",
                    fg=typer.colors.YELLOW,
                )

    # The photo is placed by the add-on; only an add-on without the command
    # leaves the tiles for a person, and only then is the hint worth printing.
    unplaced = False
    # The location first, so the sheets and the model that follow land on a
    # project that says where it is.
    #
    # Asking for it outright is enough. It used to need the site anchored at
    # the origin as well, which meant --set-location quietly did nothing on a
    # project left on a city preset -- the one case it is most wanted, and the
    # case where the flag reads as "yes, do that". Without being asked it
    # still waits for the anchor, because with --anchor location the origin is
    # wherever the project already says it is, and moving that under a run
    # that was told to trust it would be the wrong way round.
    if reference is not None and (anchor == "site" or fit is not None or set_location):
        preset = geo is not None and geo.looks_like_a_city_preset
        # With --anchor site the origin is the site's centre or corner and,
        # squared, the frame's +Y is the project's north: a project that kept
        # its old location would then georeference the model to the wrong
        # place and light it from the wrong side. So the anchor sets it unless
        # --keep-location says otherwise.
        at_origin = anchor == "site"
        if set_location or (set_location is None and (preset or fit is not None or at_origin)):
            # The altitude is what project zero stands for, and the model is
            # placed against the same number: the site's ground unless a datum
            # was asked for. Under --datum sea the ground written here would
            # say project zero stood metres up while the model sat at AHD.
            if datum_m is not None:
                ground: float | None = datum_m
            elif site_bundle is not None:
                ground = context_model.ground_at_site(site_bundle, frame_and_offset(site_bundle))
            else:
                ground = None
            # The origin is wherever the frame put it: the drawn boundary with
            # a fit, the corner asked for with --origin-at, and the site's
            # centre otherwise. The north is written only when the site was
            # squared: the frame's +Y is then the project's new north, and
            # the sun would be wrong by the turn without it.
            placed = frame_and_offset(reference, quiet=True)
            origin = placed.unproject(0.0, 0.0)
            turned = placed.plus_y_bearing_deg if fit is None and square_to_site else None
            try:
                geo = context_model.set_project_location(
                    connection, geo, origin, ground_m=ground, north_bearing_deg=turned
                )
                typer.echo(f"  project location set to the site: {geo.describe()}")
            except ArchicadError as error:
                typer.secho(f"  the project location was not set: {error}", fg=typer.colors.YELLOW)

    # The sheets made, in the order made, to be filed together at the end.
    # Each sheet stands on its own: one that fails -- a worksheet nobody
    # opened, a refusal halfway -- is said and listed, and the others are
    # still drawn (D224). Better the run with a sheet missing than no run.
    sheets_made: list[str] = []
    missing: list[str] = []
    if context_bundle is not None:
        typer.echo(f"drawing the context analysis in {site_theme.theme(theme).label}...")
        try:
            report = site_drawing.draw_context(
                connection,
                context_bundle,
                frame_and_offset(context_bundle),
                view=view,
                wait_s=wait_minutes * 60.0,
                say=say,
                layout=layout,
                master_layout=master_layout,
                title_block_mm=title_block_mm,
                pictures_as=aerial_as,
                theme=theme,
            )
            typer.echo(report.describe())
            unplaced |= any("PlaceFigures" in note for note in report.notes)
            if subset and report.layout:
                sheets_made.append(report.layout)
        except ArchicadError as error:
            typer.secho(f"  the context analysis was not drawn: {error}", fg=typer.colors.RED)
            missing.append(f"the context analysis sheet: {error}")
    if site_bundle is not None:
        typer.echo(f"drawing the site analysis in {site_theme.site_theme(site_theme_id).label}...")
        try:
            report = site_drawing.draw_site(
                connection,
                site_bundle,
                frame_and_offset(site_bundle),
                view=view,
                wait_s=wait_minutes * 60.0,
                say=say,
                layout=layout,
                master_layout=master_layout,
                title_block_mm=title_block_mm,
                future=future_report.envelopes if future_report is not None else (),
                pictures_as=aerial_as,
                theme=site_theme_id,
            )
            typer.echo(report.describe())
            unplaced |= any("PlaceFigures" in note for note in report.notes)
            if subset and report.layout:
                sheets_made.append(report.layout)
        except ArchicadError as error:
            typer.secho(f"  the site analysis was not drawn: {error}", fg=typer.colors.RED)
            missing.append(f"the site analysis sheet: {error}")
    if summary_bundle is not None:
        typer.echo("drawing the summary of controls on its layout...")
        try:
            summary_report = site_drawing.draw_summary(
                connection, summary_bundle, master_layout=master_layout, say=say
            )
            typer.echo(summary_report.describe())
            if subset:
                sheets_made.append(summary_report.name)
        except ArchicadError as error:
            typer.secho(f"  the summary of controls was not drawn: {error}", fg=typer.colors.RED)
            missing.append(f"the summary of controls: {error}")
    if subset and sheets_made:
        try:
            filing = file_under_subset(
                connection, sheets_made, subset, flag="--subset", after=layout_after
            )
            typer.secho(filing.describe(), fg=typer.colors.YELLOW if filing.refused else None)
        except ArchicadError as error:
            typer.secho(
                f"  the sheets were not filed under {subset!r}: {error}", fg=typer.colors.RED
            )
            missing.append(f"filing the sheets under {subset!r}: {error}")

    if model:
        if model_bundle is None:
            typer.secho("  nothing to model from; no bundle.", fg=typer.colors.YELLOW)
        else:
            typer.echo("modelling the terrain and the neighbours...")
            try:
                built = context_model.model_context(
                    connection,
                    model_bundle,
                    frame_and_offset(model_bundle),
                    trees=trees,
                    datum_m=datum_m,
                    say=say,
                )
                typer.echo(built.describe())
            except ArchicadError as error:
                typer.secho(f"  the model was not made: {error}", fg=typer.colors.RED, err=True)
                missing.append(f"the 3D model of the terrain and neighbours: {error}")

    if future and future_slabs and future_report is not None and model_bundle is not None:
        typer.echo("standing the future context in the model...")
        try:
            stood = future_context.model_future(
                connection,
                model_bundle,
                frame_and_offset(model_bundle),
                options=future_options,
                found=future_report,
                say=say,
            )
            typer.echo(stood.describe())
        except ArchicadError as error:
            typer.secho(
                f"  the future context was not made: {error}", fg=typer.colors.RED, err=True
            )
            missing.append(f"the future context: {error}")

    if context or site or summary:
        typer.echo(
            "  Archicad is left standing in the last worksheet drawn. Click a storey in the "
            "Project Map before the next export, and save: a worksheet made through the API "
            "does not survive an unsaved close."
        )
    if unplaced:
        for bundle in (context_bundle, site_bundle):
            if bundle is not None and bundle.aerial is not None:
                typer.echo(
                    f"  aerial tiles with world files in {bundle.aerial.folder}; place them with "
                    f"File > External Content > Place External Drawing."
                )
    _finish_partial(missing)


def _slabs(count: int) -> str:
    return "1 slab" if count == 1 else f"{count} slabs"


@app.command("yield")
@app.command("area-yield", hidden=True)
def area_yield(
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    option: Annotated[
        str,
        typer.Option(
            "--option",
            help=(
                "What this massing option is called: its sheet in the workbook and its "
                "layout. A run with the same name replaces that option's sheet."
            ),
        ),
    ] = "Option 01",
    residential_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--residential-layer",
            help="A layer whose slabs are residential floor. Repeat for more.",
        ),
    ] = None,
    commercial_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--commercial-layer",
            "--non-residential-layer",
            help=(
                "A layer whose slabs are commercial floor: shops, offices, a podium -- every "
                "floor that is not homes. Repeat for more."
            ),
        ),
    ] = None,
    massing_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--massing-layer",
            help=(
                "A layer whose slabs are the whole massing, the use of each told by its level: "
                "the levels named --commercial-level are commercial, the rest residential. "
                "Repeat for more."
            ),
        ),
    ] = None,
    option_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--option-layer",
            help=(
                "A layer that is one whole massing option, for several options in one run: "
                "each becomes a sheet in the workbook and a layout, named after its OPT "
                "number ('...3D OPT1' is Option 01) or as 'Option 02=<layer>'. Its use is "
                "told by level, as --massing-layer's is. Repeat for each option."
            ),
        ),
    ] = None,
    commercial_level: Annotated[
        list[str] | None,
        typer.Option(
            "--commercial-level",
            help=(
                "A level whose massing-layer slabs are commercial, shops or offices: 'Ground', "
                "'Level 01', 'B 01'. Repeat for more."
            ),
        ),
    ] = None,
    renovation_filter: Annotated[
        bool,
        typer.Option(
            "--renovation-filter/--any-renovation-status",
            help=(
                "Count only the slabs the floor plan's renovation filter shows, so that a "
                "massing modelled as New over an existing building counts the new."
            ),
        ),
    ] = False,
    renovation_status: Annotated[
        str,
        typer.Option(
            "--renovation-status",
            help=(
                "Which slabs count by their own renovation status: 'any', 'new' (the "
                "proposal alone) or 'existing-and-new' (all but what is to be demolished). "
                "Read off each slab, so the floor plan's filter need not be set."
            ),
        ),
    ] = "any",
    renovation_filter_name: Annotated[
        list[str] | None,
        typer.Option(
            "--renovation-filter-name",
            help=(
                "Archicad 26's way of keeping a massing option: the slabs this renovation "
                "filter shows, by its name or guid, are one option, named after the "
                "filter -- a sheet and a workbook page. Repeat for each option. The floor "
                "plan is shown each filter while its slabs are read, and put back after."
            ),
        ),
    ] = None,
    design_option: Annotated[
        list[str] | None,
        typer.Option(
            "--design-option",
            help=(
                "Archicad 27's way: the slabs this Design Option Combination shows -- the "
                "main model and the options it has on -- are one option, named after the "
                "combination. Repeat for each. Needs Archicad 29, the first that says "
                "which slabs belong to which option."
            ),
        ),
    ] = None,
    gfa_residential: Annotated[
        float, typer.Option("--gfa-residential", help="BEA to GFA, residential.")
    ] = 0.725,
    gfa_commercial: Annotated[
        float, typer.Option("--gfa-commercial", help="BEA to GFA, commercial: shops and offices.")
    ] = 0.85,
    nla_residential: Annotated[
        float, typer.Option("--nla-residential", help="GFA to NLA, residential.")
    ] = 0.85,
    nla_commercial: Annotated[
        float, typer.Option("--nla-commercial", help="GFA to NLA, commercial: shops and offices.")
    ] = 0.90,
    unit: Annotated[
        list[str] | None,
        typer.Option(
            "--unit",
            help=(
                "One type in the market mix: its name, its share in per cent and its size in m² "
                "NLA, as '2-bed=70,75'. Repeat for each; the shares come to 100. The sheet's "
                "five types -- Studio, 1-bed, 2-bed, 3-bed, 4-bed at 0/20/70/10/0 per cent of "
                "35/50/75/100/120 m² -- by default."
            ),
        ),
    ] = None,
    affordable_unit: Annotated[
        list[str] | None,
        typer.Option(
            "--affordable-unit",
            help="One type in the affordable mix, as --unit. The sheet's five by default.",
        ),
    ] = None,
    affordable_share: Annotated[
        float,
        typer.Option(
            "--affordable-share",
            help="The share of the residential GFA that is affordable housing, in per cent.",
        ),
    ] = 0.0,
    common_area: Annotated[
        float,
        typer.Option("--common-area", help="Common areas per unit, m² NLA, added to the average."),
    ] = 0.0,
    size_tolerance: Annotated[
        float,
        typer.Option("--size-tolerance", help="Unit size tolerance, m² NLA, added to the average."),
    ] = 0.0,
    parking_rate: Annotated[
        list[str] | None,
        typer.Option(
            "--parking-rate",
            help=(
                "A market type's spaces per unit under the SEPP and the DCP, as '2-bed=1,1'. "
                "The sheet's rates for the rest."
            ),
        ),
    ] = None,
    affordable_parking_rate: Annotated[
        list[str] | None,
        typer.Option(
            "--affordable-parking-rate",
            help="An affordable type's spaces per unit, SEPP and DCP, as '2-bed=0.5,1'.",
        ),
    ] = None,
    sqm_per_space: Annotated[
        float,
        typer.Option("--sqm-per-space", help="Square metres of basement a parking space takes."),
    ] = 40.0,
    basement_site_ratio: Annotated[
        float,
        typer.Option(
            "--basement-site-ratio",
            help="The share of the site a basement level may take, 0.4 for forty per cent.",
        ),
    ] = 0.4,
    site_area: Annotated[
        float | None, typer.Option("--site-area", help="The site's area in m², for the FSR.")
    ] = None,
    fsr_residential: Annotated[
        float | None,
        typer.Option("--fsr-residential", help="The permissible FSR for residential floor."),
    ] = None,
    fsr_commercial: Annotated[
        float | None,
        typer.Option(
            "--fsr-commercial",
            help="The permissible FSR for commercial floor, the shops and the offices together.",
        ),
    ] = None,
    target_fsr: Annotated[
        float | None,
        typer.Option(
            "--target-fsr",
            help=(
                "The LEP's one FSR, when it is not split by use: written on the residential "
                "row, to be split in the workbook."
            ),
        ),
    ] = None,
    address: Annotated[
        str | None,
        typer.Option(
            "--address",
            help=(
                "The site's address: the site area and the LEP's FSR are read at it, for "
                "whichever of --site-area and the permissible FSR is not given. NSW only."
            ),
        ),
    ] = None,
    lot: Annotated[
        list[str] | None,
        typer.Option(
            "--lot",
            help=(
                "The site's lot, as on the title: 34//DP1206876. For an address the register "
                "puts on more than one lot: the area and the FSR are read on these lots."
            ),
        ),
    ] = None,
    xlsx_out: Annotated[
        Path | None,
        typer.Option(
            "--xlsx",
            help=(
                "Write the analysis as a live workbook in the office's template, here: one "
                "sheet per option, this option added beside the ones the workbook has."
            ),
        ),
    ] = None,
    sheet: Annotated[
        bool,
        typer.Option("--sheet/--no-sheet", help="Draw the Yield Analysis sheet on a layout."),
    ] = True,
    view: Annotated[
        str | None,
        typer.Option(
            "--view",
            help=(
                "A view in the View Map, such as the massing in axonometric, placed "
                "beside the table."
            ),
        ),
    ] = None,
    master_layout: Annotated[
        str | None, typer.Option("--master-layout", help="The master the sheet is made on.")
    ] = None,
    subset: Annotated[
        str | None,
        typer.Option("--subset", help="Layout Book subset the sheets go into." + SUBSET_PATH_HELP),
    ] = None,
    layout_after: LayoutAfter = AT_END,
    layer_prefix: Annotated[
        str | None,
        typer.Option(
            "--layer-prefix", help="Files the sheet in the Layout Book. 'Yield |' by default."
        ),
    ] = None,
) -> None:
    """The preliminary yield analysis from the massing slabs, as the office's
    feasibility sheet works it.

    The slabs on the layers named are measured to their edges, arcs and
    holes and all, and gathered into levels by their height; each use's BEA
    goes to GFA and NLA by the sheet's efficiencies, over the site to an FSR
    against the permissible, and the residential GFA over the mix's average
    unit to the units, the parking and the basements. Two uses, residential
    and commercial: shops are commercial floor, at the commercial rates
    (D159). With no layer named, every slab on a layer that is showing
    counts, as residential. Printed, drawn on a sheet of its own, and written
    as a live workbook, one sheet per option.
    """
    banner()
    naming.set_prefix(layer_prefix, default=naming.YIELD_PREFIX)
    residential = [name for name in residential_layer or [] if name.strip()]
    commercial = [name for name in commercial_layer or [] if name.strip()]
    massing = [name for name in massing_layer or [] if name.strip()]
    options = [option_from_layer(text) for text in option_layer or [] if text.strip()]
    try:
        market = Mix(
            tuple(parse_unit(text) for text in unit) if unit else DEFAULT_MIX,
            common_area,
            size_tolerance,
        )
        affordable = Mix(
            tuple(parse_unit(text) for text in affordable_unit)
            if affordable_unit
            else AFFORDABLE_MIX
        )
        checked_mix(market.types)
        checked_mix(affordable.types)
        efficiencies = Efficiencies(
            gfa_residential, gfa_commercial, nla_residential, nla_commercial
        )
        rates = ParkingRates(
            sqm_per_space=sqm_per_space, basement_site_ratio=basement_site_ratio
        ).for_mixes(
            market.types,
            affordable.types,
            dict(parse_rates(text) for text in parking_rate or []),
            dict(parse_rates(text) for text in affordable_parking_rate or []),
        )
        commercial_levels = [parse_level(text) for text in commercial_level or []]
        names = [name.casefold() for name, _layer in options]
        if len(set(names)) != len(names):
            raise ValueError(
                "Two --option-layer entries come to the same option name; name one of them "
                "as 'Option 02=<layer>'."
            )
    except ValueError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    def say(line: str) -> None:
        typer.echo(line)

    permissible_given = any(v is not None for v in (fsr_residential, fsr_commercial))
    if address and (site_area is None or not (permissible_given or target_fsr is not None)):
        typer.echo(f"reading the site and its controls at {address}...")
        try:
            lots = [
                lot_id(part) for entry in lot or [] for part in entry.split(",") if part.strip()
            ]
            found = site_pipeline.run_summary(address, lots=lots, log=say)
        except (FetchError, OSError, ValueError, RuntimeError) as error:
            typer.secho(
                f"  the site could not be read ({error}); the FSR is left out.",
                fg=typer.colors.YELLOW,
            )
        else:
            if site_area is None and found.site_area_m2:
                site_area = found.site_area_m2
                typer.echo(f"  site area {site_area:.2f} m² (the cadastral lots)")
            if not permissible_given and target_fsr is None and found.controls.fsr:
                target_fsr = found.controls.fsr
                typer.echo(f"  FSR control {target_fsr:g}:1")
    notes_: list[str] = []
    if permissible_given:
        permissible = Permissible(fsr_residential, fsr_commercial)
    elif target_fsr is not None:
        permissible = Permissible(residential=target_fsr)
        notes_.append(
            f"Permissible FSR : the LEP's {target_fsr:g}:1 is one figure, written on the "
            "residential row; split it by use in the workbook."
        )
    else:
        permissible = Permissible()

    wanted_statuses = {
        "any": None,
        "new": ("new",),
        "existing-and-new": ("existing", "new"),
    }
    if renovation_status not in wanted_statuses:
        typer.secho(
            f"--renovation-status takes any, new or existing-and-new, not {renovation_status!r}.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    if renovation_filter_name and design_option:
        typer.secho(
            "Give --renovation-filter-name or --design-option, not both: Archicad 26 keeps "
            "options as renovation filters and 27 as Design Options.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    scenarios = list(renovation_filter_name or []) or list(design_option or [])
    if scenarios and options:
        typer.secho(
            "The options are layers (--option-layer) or renovation filters and design "
            "options, not both.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    connection = _connect(port, timeout)
    # The slabs each option is counted from: the option's name (None for the
    # one --option names), what Archicad showed, what the log says of it, and
    # how many a combination left out. Under renovation filters the floor plan
    # shows each filter in turn and is read again; under combinations the
    # slabs are read once and each combination keeps its own.
    readings: list[tuple[str | None, SlabReading, str, int]] = []
    put_back: str | None = None
    statuses = wanted_statuses[renovation_status]
    shown_only = not (residential or commercial or massing or options)
    try:
        if renovation_filter_name:
            filters = renovation_filters(connection)
            guids = [(given, renovation_filter_guid(given, filters)) for given in scenarios]
            if filters.actual and any(
                guid.casefold() != filters.actual.casefold() for _given, guid in guids
            ):
                put_back = filters.actual
            for given, guid in guids:
                named = show_renovation_filter(connection, guid) or given
                got = read_slabs(
                    connection, renovation=True, shown_layers_only=shown_only, statuses=statuses
                )
                readings.append(
                    (named, got, f", only those the renovation filter {named!r} shows", 0)
                )
        elif design_option:
            require_design_options(connection, "The Yield")
            listed = combinations(connection)
            chosen = [combination_named(given, listed) for given in scenarios]
            whole = read_slabs(
                connection,
                renovation=renovation_filter,
                shown_layers_only=shown_only,
                statuses=statuses,
            )
            for one in chosen:
                left = left_out_by(connection, one)
                kept = tuple(slab for slab in whole.slabs if slab.guid.upper() not in left)
                readings.append(
                    (
                        one.name,
                        replace(whole, slabs=kept),
                        f", only those the Design Option Combination {one.name!r} shows",
                        len(whole.slabs) - len(kept),
                    )
                )
        else:
            got = read_slabs(
                connection,
                renovation=renovation_filter,
                shown_layers_only=shown_only,
                statuses=statuses,
            )
            readings.append(
                (
                    None,
                    got,
                    ", only those the renovation filter shows" if renovation_filter else "",
                    0,
                )
            )
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    finally:
        # The floor plan as it was got: the filter was the run's to borrow.
        if put_back is not None:
            try:
                show_renovation_filter(connection, put_back)
            except ArchicadError as error:
                typer.secho(
                    f"  the floor plan's renovation filter could not be put back: {error}",
                    fg=typer.colors.YELLOW,
                )
    named_options = [name.casefold() for name, *_rest in readings if name is not None]
    if len(set(named_options)) != len(named_options):
        typer.secho(
            "Two of the options are the same filter or combination; name each once.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    reading = readings[0][1]

    # The options this run makes: one per --option-layer, each a massing
    # layer of its own with the use told by level; one per renovation filter
    # or combination, each counted from its own slabs on the layers named; or
    # the one option the other flags describe.
    runs: list[tuple[str, list[str], list[str], list[str], SlabReading]] = (
        [(name, [], [], [layer], reading) for name, layer in options]
        if options
        else [
            (str(name), residential, commercial, massing, got)
            for name, got, _said, _dropped in readings
        ]
        if scenarios
        else [(option, residential, commercial, massing, reading)]
    )
    everything = shown_only
    status_words = {"new": "new", "existing-and-new": "existing or new"}
    for name, got, shown_under, dropped in readings:
        typer.echo(
            ("" if name is None else f"{name}: ")
            + f"read {_slabs(len(got.slabs))}"
            + shown_under
            + (
                f", only the {status_words[renovation_status]} ones"
                if renovation_status in status_words
                else ""
            )
            + (", on the layers showing" if everything else "")
        )
        for status, count in sorted(got.by_status.items()):
            typer.echo(f"  {_slabs(count)} left out as {status}")
        if dropped:
            typer.echo(f"  {_slabs(dropped)} left out, in design options the combination has off")
        for said, count in sorted(got.unknown_status.items()):
            typer.secho(
                f"  {_slabs(count)} with a renovation status of {said!r}, which is none of "
                "Existing, New or To Be Demolished, left out",
                fg=typer.colors.YELLOW,
            )
        if got.own:
            typer.echo(f"  {got.own} of Loriini's own context slabs left out")
        if got.unreadable:
            typer.secho(
                f"  {len(got.unreadable)} slabs Archicad would not describe were left out",
                fg=typer.colors.YELLOW,
            )
    if everything:
        typer.secho(
            "  No layer named: every slab showing is counted as massing, residential unless "
            "its level is named commercial.",
            fg=typer.colors.YELLOW,
        )
    if reading.ground_m is None:
        typer.echo("  no storey is named as the ground; the lowest level is the ground floor")

    # Every option stands in one grid of levels: a tower option with no ground
    # floor of its own still starts above the podium option's ground.
    def tidy(layer: str) -> str:
        return " ".join(layer.split()).casefold()

    gridded = (
        {tidy(layer) for _name, layer in options}
        if options
        else {tidy(layer) for layer in (*residential, *commercial, *massing)}
        if len(runs) > 1
        else set()
    )
    grid = sorted(
        {
            slab.bottom_m
            for *_layers, got in runs
            for slab in got.slabs
            if tidy(slab.layer) in gridded or (len(runs) > 1 and not gridded)
        }
    )
    results: list[tuple[Feasibility, list[str]]] = []
    for name, res_layers, com_layers, mass_layers, run_reading in runs:
        try:
            assignment = floors_from(
                run_reading.slabs,
                res_layers,
                com_layers,
                mass_layers,
                commercial_levels=commercial_levels,
                ground_m=run_reading.ground_m,
                others_m=grid,
            )
        except ValueError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        typer.echo(f"\n{name}")
        for layer, (use, count, area) in sorted(assignment.by_layer.items()):
            typer.echo(f"  {layer.strip()}: {_slabs(count)}, {area:.2f} m², {use}")
        for level_named, use in assignment.levels_used.items():
            typer.echo(f"    {level_named}: {use}")
        if len(runs) == 1:
            for layer, count in sorted(assignment.passed_over.items()):
                typer.echo(f"  {layer.strip()}: {_slabs(count)}, not counted -- named for nothing")
        for layer in assignment.missing:
            typer.secho(
                f"  {layer.strip()}: named, and no slab stands on it", fg=typer.colors.YELLOW
            )
        if not assignment.floors:
            typer.secho(
                f"No slab was counted for {name}. Name the layers the massing slabs are on, "
                "or show them.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=1)

        counted = sum(count for _use, count, _area in assignment.by_layer.values())
        source = [
            f"BEA : {_slabs(counted)}, measured to their edges"
            + (
                f", as {'the renovation filter' if renovation_filter_name else 'the combination'}"
                f" {name!r} shows them"
                if scenarios
                else (", as the renovation filter shows them" if renovation_filter else "")
            )
            + (
                f", the {status_words[renovation_status]} ones only"
                if renovation_status in status_words
                else ""
            ),
            *notes_,
        ]
        try:
            result = feasibility(
                assignment.floors,
                option=name,
                site_area_m2=site_area,
                permissible=permissible,
                efficiencies=efficiencies,
                market=market,
                affordable=affordable,
                affordable_share=affordable_share / 100.0,
                parking=rates,
                ground_m=run_reading.ground_m,
                source=source,
                others_m=grid,
            )
        except ValueError as error:
            typer.secho(str(error), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
        results.append((result, source))

        typer.echo("")
        typer.echo(f"  {result.option}")
        typer.echo("  Level             F to F     Resi BEA     Comm BEA")
        for level in reversed(result.levels):
            typer.echo(
                f"  {level.name:<16}{level.floor_to_floor_m:>8.2f}"
                f"{level.residential_m2:>13.2f}{level.commercial_m2:>13.2f}"
            )
        typer.echo("")
        for line in area_text_lines(result):
            typer.echo(line)
        typer.echo("")
        for line in area_notes(result):
            typer.echo(f"  {line}")

    if len(results) > 1:
        typer.echo("")
        typer.echo(f"  {'Option':<16}{'Total GFA':>14}{'FSR':>8}{'Units':>9}{'Parking':>10}")
        for result, _source in results:
            fsr = result.total_fsr
            typer.echo(
                f"  {result.option:<16}{result.total_gfa_m2:>11,.0f} m²"
                f"{(f'{fsr:.2f}' if fsr is not None else '-'):>8}"
                f"{result.total_units:>9.1f}{result.parking_spaces('sepp')['total']:>10.1f}"
            )

    if xlsx_out is not None:
        for result, _source in results:
            try:
                written = write_area_workbook(xlsx_out, result)
            except (OSError, FileExistsError) as error:
                typer.secho(
                    f"  the workbook was not written: {error}", fg=typer.colors.RED, err=True
                )
                break
        else:
            typer.echo(f"\nwrote {written}")

    if sheet:
        sheets_made: list[str] = []
        yield_missing: list[str] = []
        for result, source in results:
            typer.echo(f"\ndrawing the yield analysis sheet for {result.option}...")
            try:
                report = draw_area_sheet(
                    connection,
                    result,
                    source=source,
                    master_layout=master_layout,
                    view=view,
                    say=say,
                )
            except ArchicadError as error:
                # One option's sheet refused; the other options still get
                # theirs (D224).
                typer.secho(f"  {error}", fg=typer.colors.RED, err=True)
                yield_missing.append(f"the sheet for {result.option}: {error}")
                continue
            typer.echo(report.describe())
            sheets_made.append(report.name)
        if subset and sheets_made:
            try:
                filing = file_under_subset(
                    connection, sheets_made, subset, flag="--subset", after=layout_after
                )
            except ArchicadError as error:
                typer.secho(f"  {error}", fg=typer.colors.YELLOW, err=True)
                yield_missing.append(f"filing the sheets under {subset!r}: {error}")
            else:
                typer.secho(filing.describe(), fg=typer.colors.YELLOW if filing.refused else None)
        _finish_partial(yield_missing)


@app.command("ifc-export")
def ifc_export(
    port: Annotated[int, typer.Option("--port", help="Which Archicad to talk to.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for one Archicad command.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    prefix: Annotated[
        str,
        typer.Option(
            "--prefix",
            help="What the three property groups are named from: QA_ makes QA_UNIT, "
            "QA_AREA and QA_PARKING.",
        ),
    ] = "QA_",
    apartment_layer: Annotated[
        list[str] | None,
        typer.Option("--apartment-layer", help="A layer whose zones are apartments. Repeat."),
    ] = None,
    balcony_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--balcony-layer",
            help="A layer whose zones are balconies and terraces: each is the private open "
            "space of the apartment it touches. Repeat.",
        ),
    ] = None,
    area_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--area-layer",
            help="LAYER=AREA TYPE: the zones on a layer are communal open space, deep soil, "
            "GFA, non-GFA, retail, plant or circulation. Repeat.",
        ),
    ] = None,
    parking_layer: Annotated[
        list[str] | None,
        typer.Option(
            "--parking-layer",
            help="LAYER=SPACE TYPE: each zone on a layer is one parking space of that type "
            "(resident, visitor, accessible, ...). Repeat.",
        ),
    ] = None,
    from_storey: Annotated[
        str | None,
        typer.Option("--from-storey", help="The lowest storey counted, by name: GROUND."),
    ] = None,
    to_storey: Annotated[
        str | None,
        typer.Option(
            "--to-storey",
            help="The highest storey counted, by name. Zones on storeys outside the two -- "
            "unit-type plans kept above the roof -- are left out.",
        ),
    ] = None,
    copy: Annotated[
        list[str] | None,
        typer.Option(
            "--copy",
            help="FIELD=GROUP/PROPERTY: fill a unit field from a property the project "
            "already has, as 'Bedrooms=Apartments/Beds'. Y and N are read as Yes and No, "
            "'2 BED' as 2B. Repeat.",
        ),
    ] = None,
    unit_no: Annotated[
        str,
        typer.Option("--unit-no", help="Where Unit No comes from when not copied: name or number."),
    ] = "name",
    solar: Annotated[
        bool,
        typer.Option(
            "--solar/--no-solar",
            help="Take Solar 2h and No sun from Loriini's own solar study written on the "
            "zones, over any copy.",
        ),
    ] = True,
    setup: Annotated[
        bool, typer.Option("--setup/--no-setup", help="Make the three groups where missing.")
    ] = True,
    fill: Annotated[bool, typer.Option("--fill/--no-fill", help="Write the values.")] = True,
    xlsx: Annotated[
        bool, typer.Option("--xlsx/--no-xlsx", help="Write QA_Units, QA_Areas, QA_Parking.")
    ] = True,
    own_ifc: Annotated[
        bool,
        typer.Option(
            "--own-ifc/--no-own-ifc",
            help="Write Loriini's own IFC of the zones as spaces with the QA property sets.",
        ),
    ] = True,
    translator: Annotated[
        str | None,
        typer.Option(
            "--translator",
            help="Also export the whole model through Archicad's IFC export translator of "
            "this name, set up once by hand.",
        ),
    ] = None,
    out: Annotated[
        Path | None, typer.Option("--out", help="The folder the files are written to.")
    ] = None,
    name: Annotated[
        str | None,
        typer.Option("--name", help="What the IFC is named from: 1234 gives 1234_QA_<yymmdd>.ifc."),
    ] = None,
) -> None:
    """The IFC export (D184): the per-apartment data a QA council schedules from.

    Makes the three property groups, fills them from the zones, the project's
    own properties and Loriini's solar study, writes the QA spreadsheets, and
    exports the IFC two ways -- Loriini's own, of the zones as spaces, and
    Archicad's through a named translator -- checking each.
    """
    from sun_study.archicad import qa_export as qa
    from sun_study.archicad import qa_workbook
    from sun_study.archicad.connection import project_name
    from sun_study.archicad.qa_ifc import check_ifc, write_qa_ifc
    from sun_study.archicad.read import classification_items_of
    from sun_study.archicad.read import zones as read_zones
    from sun_study.archicad.write import existing_properties

    try:
        groups = qa.group_names(prefix)
        areas_by_layer = dict(
            _layer_kind(text, qa.AREA_TYPES, "--area-layer") for text in area_layer or []
        )
        parking_by_layer = dict(
            _layer_kind(text, qa.SPACE_TYPES, "--parking-layer") for text in parking_layer or []
        )
        copies = dict(_copy_of(text) for text in copy or [])
    except ValueError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    if not apartment_layer:
        typer.secho(
            "Name the apartments' layer with --apartment-layer.", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(code=2)
    if unit_no not in ("name", "number"):
        typer.secho("--unit-no is name or number.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)

    # Not ``_connect``: the export makes nothing under the layer prefix -- its
    # groups are QA_ and its output is files -- so it has no business asking
    # what to do with a solar study's sheets. From the window it asked, and
    # its "Keep them, renamed" would have renamed the whole study (D244).
    connection = _open_connection(port, timeout)
    try:
        ensure_model_database(connection)
        project = project_name(connection.run_tapir("GetProjectInfo", {}) or {}) or "Project"
        stem = (name or project.replace(" ", "_").split("_")[0] or "Project").strip()
        folder = _qa_out_dir(project, out)
        storeys = qa.read_storeys(connection)
        within = storeys.between(from_storey, to_storey)
        every = read_zones(connection)

        def on(layers: list[str]) -> list[qa.QaZone]:
            return qa.zones_on(connection, layers, storeys=storeys, within=within, every=every)

        apartments, doubled = qa.drop_doubles(on(apartment_layer))
        balconies, twice = qa.drop_doubles(on(balcony_layer or []))
        doubled += twice
        area_zones = []
        for layer, kind in areas_by_layer.items():
            kept_zones, twice = qa.drop_doubles(on([layer]))
            doubled += twice
            area_zones += [(zone, kind) for zone in kept_zones]
        spaces = []
        for layer, kind in parking_by_layer.items():
            kept_zones, twice = qa.drop_doubles(on([layer]))
            doubled += twice
            spaces += [(zone, kind) for zone in kept_zones]
        typer.echo(
            f"{project}: {len(apartments)} apartments, {len(balconies)} balconies, "
            f"{len(area_zones)} area zones, {len(spaces)} parking spaces"
            + (f", storeys {from_storey or 'lowest'} to {to_storey or 'highest'}" if within else "")
        )
        if doubled:
            typer.secho(
                f"  {len(doubled)} zones lie over another on their layer and storey and are "
                "counted once: "
                + ", ".join(f"{zone.name or zone.number} ({zone.storey})" for zone in doubled[:6]),
                fg=typer.colors.YELLOW,
            )
        if not apartments:
            typer.secho(
                "  No zone on the apartment layers"
                + (" on those storeys" if within else "")
                + ". Check the layer's name.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)

        paths = qa.property_paths(connection)
        unknown = [
            path for path in copies.values() if path not in paths and path not in qa.ZONE_SOURCES
        ]
        if unknown:
            typer.secho(
                "  The project has no property "
                + ", ".join(repr(path) for path in unknown)
                + ". Name it as Group/Property, as Property Manager shows it.",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)
        guids = [zone.guid for zone in apartments]
        copied = qa.read_values(
            connection, guids, [paths[path] for path in copies.values() if path in paths]
        )
        measured: dict[str, dict[str, str | None]] = {}
        if solar:
            own = existing_properties(connection)
            wanted = [
                own[key]
                for key in ("Meets Minimum", "No Direct Sunlight", "Solar Analysis Run")
                if key in own
            ]
            if wanted:
                read = qa.read_values(connection, guids, wanted)
                names_of = {ident: key for key, ident in own.items()}
                measured = {
                    guid: {names_of[ident]: text for ident, text in row.items()}
                    for guid, row in read.items()
                    if any(text for text in row.values())
                }
            # What the zones could not hold -- a hotlinked apartment's -- from
            # the verdicts the solar study kept inside the project (D185).
            from sun_study.archicad.write import stored_assessment

            kept_run, kept = stored_assessment(connection)
            lacking = [zone for zone in apartments if zone.guid not in measured]
            if kept and lacking:
                recovered = qa.from_store(lacking, kept)
                for guid, verdict in recovered.items():
                    measured[guid] = {**verdict, "Solar Analysis Run": kept_run or "kept"}
                typer.echo(
                    f"  solar study kept in the project ({kept_run}): "
                    f"{len(recovered)} more apartments from it"
                )
            runs = collections.Counter(
                str(row.get("Solar Analysis Run") or "undated") for row in measured.values()
            )
            if measured:
                typer.echo(
                    "  solar study written "
                    + ", ".join(f"{when} ({count})" for when, count in runs.most_common(3))
                    + f"; {len(apartments) - len(measured)} apartments have none and are copied"
                )
            typer.echo(
                f"  solar study: {len(measured)} apartments measured"
                if measured
                else "  solar study: none written on these zones; Solar 2h and No sun are copied"
            )
        open_space, alone = qa.pair_balconies(apartments, balconies)
        if balconies:
            typer.echo(
                f"  private open space: {len(balconies) - alone} balconies given to "
                f"{len(open_space)} apartments" + (f", {alone} touching none" if alone else "")
            )
        rows = qa.unit_rows(
            apartments,
            copied=copied,
            copies=copies,
            paths=paths,
            open_space=open_space,
            solar=measured,
            unit_no=unit_no,
        )
        filled = collections.Counter(key for row in rows for key in row.values)
        for spec in qa.UNIT_FIELDS:
            count = filled.get(spec.name, 0)
            typer.echo(f"    {spec.name:<22} {count} of {len(rows)}")
        unread = [line for row in rows for line in row.unread]
        if unread:
            typer.secho(
                f"  {len(unread)} values could not be read as the field's, left blank, e.g. "
                + "; ".join(unread[:4]),
                fg=typer.colors.YELLOW,
            )

        identifiers: dict[tuple[str, str], str] = {}
        if setup:
            items = classification_items_of(
                connection,
                [
                    zone.guid
                    for zone in (
                        *apartments,
                        *(z for z, _k in area_zones),
                        *(z for z, _k in spaces),
                    )
                ],
            )

            def classes(members: list[qa.QaZone]) -> list[str]:
                return sorted({item for zone in members for item in items.get(zone.guid, set())})

            identifiers, said = qa.ensure_groups(
                connection,
                prefix,
                {
                    "UNIT": classes(apartments),
                    "AREA": classes([zone for zone, _kind in area_zones]),
                    "PARKING": classes([zone for zone, _kind in spaces]),
                },
            )
            for line in said:
                typer.echo(f"  {line}")
        else:
            identifiers = {
                (suffix, spec.name): ident
                for suffix, fields in qa.GROUPS.items()
                for spec in fields
                if (ident := qa.find_field(paths, groups[suffix], spec.name)) is not None
            }
        if fill:
            values: dict[str, dict[str, object]] = {}
            for row in rows:
                for key, value in row.values.items():
                    ident = identifiers.get(("UNIT", key))
                    if ident is not None:
                        values.setdefault(row.zone.guid, {})[ident] = value
            for zone, kind in area_zones:
                ident = identifiers.get(("AREA", "Area Type"))
                if ident is not None:
                    values.setdefault(zone.guid, {})[ident] = kind
            for zone, kind in spaces:
                ident = identifiers.get(("PARKING", "Space Type"))
                if ident is not None:
                    values.setdefault(zone.guid, {})[ident] = kind
            # An option set the office made itself may say Y and N, not Yes
            # and No: each value is written as one of its own options.
            from sun_study.archicad.write import enum_values

            enums = {
                ident: options
                for ident, options in enum_values(
                    connection,
                    sorted({ident for cells in values.values() for ident in cells}),
                ).items()
                if options
            }
            unfitted = 0
            for cells in values.values():
                for ident in list(cells):
                    if ident in enums:
                        fitted = qa.fit_option(cells[ident], enums[ident])
                        if fitted is None:
                            unfitted += 1
                            del cells[ident]
                        else:
                            cells[ident] = fitted
            if unfitted:
                typer.secho(
                    f"  {unfitted} values fit none of their option set's options; left out",
                    fg=typer.colors.YELLOW,
                )
            landed, refused = qa.write_values(connection, values)
            typer.echo(f"  wrote {landed} values on {len(values)} zones")
            if refused:
                _say_refusals(connection, refused)

        # ADG 4B's first nine storeys are the building's, whether or not each
        # holds an apartment: nine storeys up from the lowest counted, which
        # is --from-storey when one is given.
        ladder = sorted(storeys.levels, key=lambda index: storeys.levels[index])
        if from_storey:
            foot = min(
                storeys.between(from_storey, from_storey) or {ladder[0]},
                key=lambda index: storeys.levels[index],
            )
        else:
            foot = min(
                (zone.storey_index for zone in apartments if zone.storey_index is not None),
                key=lambda index: storeys.levels.get(index, 0.0),
            )
        order = ladder[ladder.index(foot) :] if foot in ladder else ladder
        typer.echo(
            "  first nine storeys, for cross ventilation: "
            f"{storeys.names.get(order[0]) or order[0]} to "
            f"{storeys.names.get(order[:9][-1]) or order[:9][-1]}"
            + ("" if from_storey else "; name the ground with --from-storey if that is not it")
        )
        totals = qa.summary(rows, area_zones, spaces, first_nine=set(order[:9]))
        today = dt.date.today()
        source = f"{project}, read from the model on {today:%d %B %Y} by Loriini"
        _writable_folder(
            folder,
            what="the QA tables and the IFC",
            already="The values are in the model." if fill else "",
        )
        if xlsx:
            for path in (
                qa_workbook.write_units(folder, rows),
                qa_workbook.write_areas(
                    folder, area_zones, _one_field(connection, area_zones, identifiers, "AREA")
                ),
                qa_workbook.write_parking(
                    folder, spaces, _one_field(connection, spaces, identifiers, "PARKING")
                ),
                qa_workbook.write_summary(folder, totals, source=source),
            ):
                typer.echo(f"  wrote {path}")
        for what, figure, against in totals.lines:
            typer.echo(f"    {what:<34} {figure:<22} {against}")

        unit_fields = [spec.name for spec in qa.UNIT_FIELDS]
        checked = []
        if own_ifc:
            ifc_path = folder / f"{stem}_QA_{today:%y%m%d}_spaces.ifc"
            write_qa_ifc(
                ifc_path,
                project=project,
                storeys=storeys,
                spaces=[
                    *((row.zone, groups["UNIT"], row.values) for row in rows),
                    *((zone, groups["AREA"], {"Area Type": kind}) for zone, kind in area_zones),
                    *((zone, groups["PARKING"], {"Space Type": kind}) for zone, kind in spaces),
                ],
            )
            typer.echo(f"  wrote {ifc_path}")
            checked.append(ifc_path)
        if translator:
            ifc_path = folder / f"{stem}_QA_{today:%y%m%d}.ifc"
            try:
                connection.run_loriini(
                    "ExportIfc", {"path": str(ifc_path), "translator": translator}
                )
            except ArchicadError as error:
                typer.secho(
                    f"  the Archicad export through {translator!r} failed: {error}. Import the "
                    "QA translator (File > Interoperability > IFC > IFC Translators > Import) "
                    "or check its name.",
                    fg=typer.colors.YELLOW,
                )
            else:
                typer.echo(f"  wrote {ifc_path} through {translator!r}")
                checked.append(ifc_path)
        for path in checked:
            report = check_ifc(path, list(groups.values()), groups["UNIT"], unit_fields)
            for line in report.lines():
                typer.echo(f"  {line}")
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


def _one_field(
    connection: ArchicadConnection,
    members: Sequence[tuple[Any, str]],
    identifiers: Mapping[tuple[str, str], str],
    suffix: str,
) -> dict[str, str | None]:
    """The second field of the area or parking group -- the one a person
    fills -- as it stands on each zone, for the spreadsheet."""
    from sun_study.archicad import qa_export as qa

    ident = identifiers.get((suffix, qa.GROUPS[suffix][1].name))
    if ident is None or not members:
        return {}
    read = qa.read_values(connection, [zone.guid for zone, _kind in members], [ident])
    return {guid: row.get(ident) for guid, row in read.items()}


def _say_refusals(connection: ArchicadConnection, refused: Sequence[str]) -> None:
    """Why zones refused their values, in a line or two: most often they are
    in a hotlinked module, whose own file is where they are written."""
    from urllib.parse import unquote

    from sun_study.archicad.write import diagnose_write_access

    zones_refused = sorted({line.partition(":")[0] for line in refused})
    typer.secho(
        f"  {len(refused)} values refused on {len(zones_refused)} zones", fg=typer.colors.YELLOW
    )
    try:
        diagnosis = diagnose_write_access(connection, zones_refused)
    except ArchicadError:
        diagnosis = None
    if diagnosis is None:
        return
    if diagnosis.hotlink_sources:
        modules = sorted(
            {
                unquote(unquote(source)).rstrip("/").split("/")[-1]
                for source in diagnosis.hotlink_sources
            }
        )
        typer.secho(
            "  they are in hotlinked modules, which the host file cannot change: write "
            "them in the module's own file -- "
            + ", ".join(modules[:3])
            + ". The spreadsheets and Loriini's own IFC include them all the same.",
            fg=typer.colors.YELLOW,
        )
    if diagnosis.locked_layers:
        typer.secho(
            "  on locked layers: " + ", ".join(diagnosis.locked_layers), fg=typer.colors.YELLOW
        )


def _layer_kind(text: str, kinds: Sequence[str], flag: str) -> tuple[str, str]:
    """``LAYER=KIND`` as the layer and the kind as the brief spells it."""
    layer, sep, kind = text.rpartition("=")
    match = next((one for one in kinds if one.casefold() == kind.strip().casefold()), None)
    if not sep or not layer.strip() or match is None:
        raise ValueError(
            f"{flag} takes LAYER=KIND, the kind one of {', '.join(kinds)}; not {text!r}."
        )
    return layer.strip(), match


def _copy_of(text: str) -> tuple[str, str]:
    """``FIELD=GROUP/PROPERTY`` as the unit field and the property's path."""
    from sun_study.archicad.qa_export import UNIT_FIELDS

    field_name, sep, path = text.partition("=")
    match = next(
        (
            spec.name
            for spec in UNIT_FIELDS
            if spec.name.casefold() == field_name.strip().casefold()
        ),
        None,
    )
    if not sep or match is None or "/" not in path:
        raise ValueError(
            f"--copy takes FIELD=GROUP/PROPERTY, the field one of "
            f"{', '.join(spec.name for spec in UNIT_FIELDS)}; not {text!r}."
        )
    group, _slash, prop = path.partition("/")
    return match, f"{group.strip()}/{prop.strip()}"


def option_from_layer(text: str) -> tuple[str, str]:
    """An ``--option-layer`` as its option's name and its layer.

    ``Option 02=01 | Massing.3D OPT2`` names it; a bare layer is named after
    its OPT number -- ``01 | Massing - Main Building.3D OPT1`` is *Option
    01* -- or, with none, after the layer's last part.
    """
    name, _, layer = text.partition("=")
    if layer.strip():
        return " ".join(name.split()), layer.strip()
    layer = text.strip()
    found = re.search(r"opt(?:ion)?\s*0*(\d+)", layer, re.IGNORECASE)
    if found:
        return f"Option {int(found.group(1)):02d}", layer
    tail = re.split(r"[.|]", layer)[-1].strip()
    return tail or layer, layer


TEAMWORK_ACTIONS = ("status", "reserve", "release", "send", "receive")


@app.command("teamwork")
def teamwork_command(
    action: Annotated[
        str,
        typer.Argument(
            help=(
                "status: who holds what. reserve: take what is named (Layer Settings and Pen "
                "Sets when nothing is). release: give it back, which sends its changes. send, "
                "receive: Archicad's Send and Receive."
            )
        ),
    ] = "status",
    object_sets: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            help=(
                "An object set, again for more: layers, pens, fills, lines, surfaces, "
                "materials, composites, profiles, zones, properties, project-info, location, "
                "preferences, favorites, overrides, mep, mvo, markup -- or Archicad's own "
                "identifier, such as LayerSettingsDialog. 'all' for every one."
            ),
        ),
    ] = None,
    ids: Annotated[
        list[str] | None,
        typer.Option(
            "--id",
            help=(
                "Any other lockable by its guid, again for more -- a view's or layout's "
                "navigator item, say: what Archicad answers for it is reported."
            ),
        ),
    ] = None,
    elements: Annotated[
        list[str] | None,
        typer.Option("--element", help="An element by its guid, again for more."),
    ] = None,
    hotlinks: Annotated[
        bool, typer.Option("--hotlinks", help="Hotlink management too (reserve, release).")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Answer as JSON.")] = False,
    port: Annotated[int, typer.Option("--port", help="Archicad's JSON API port.")] = DEFAULT_PORT,
    expect_project: ExpectProject = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for Archicad.")
    ] = DEFAULT_TIMEOUT_SECONDS,
) -> None:
    """Teamwork reservations, as Loriini sees them and takes them (D247).

    Every study reserves what it writes on its own, as it writes it -- Layer
    Settings for its layer combinations, Pen Sets for its pen set, the
    elements it rebuilds -- and never takes what somebody else holds, never
    releases and never sends. This is the same by hand: to see who holds
    what before a run, to reserve ahead of one, and to give it all back
    after. SUN_STUDY_TEAMWORK=check makes a run only say what is not
    reserved; =off leaves Teamwork alone.
    """
    action = action.strip().casefold()
    if action not in TEAMWORK_ACTIONS:
        typer.secho(
            f"No Teamwork action {action!r}: one of {', '.join(TEAMWORK_ACTIONS)}.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    try:
        names = _teamwork_sets(object_sets or [])
    except ValueError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    connection = _open_connection(port, timeout, switch_database=False, guard=False)
    try:
        if action == "status":
            found = teamwork.status(
                connection, names or None, ids=ids or [], elements=elements or []
            )
            _show_teamwork_status(found, as_json=as_json)
            return
        if action in ("send", "receive"):
            connection.run_tapir("TeamworkSend" if action == "send" else "TeamworkReceive")
            typer.echo(
                "  sent your changes" if action == "send" else "  received the others' changes"
            )
            return
        if action == "reserve" and not (names or ids or elements or hotlinks):
            names = list(teamwork.RUN_SETS)
        act = teamwork.reserve if action == "reserve" else teamwork.release
        done = act(connection, names, ids=ids or [], elements=elements or [], hotlinks=hotlinks)
    except teamwork.AddOnTooOldError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    except ArchicadError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
    _show_teamwork_done(done, as_json=as_json)
    if any(not one.ok for one in done.outcomes()) or (done.elements and done.elements.conflicts):
        raise typer.Exit(code=1)


def _teamwork_sets(given: Sequence[str]) -> list[str]:
    """Archicad's identifiers for the sets named; every one for ``all``."""
    names: list[str] = []
    for text in given:
        for one in text.split(","):
            if not one.strip():
                continue
            if one.strip().casefold() == "all":
                names.extend(teamwork.OBJECT_SETS)
                continue
            names.append(teamwork.object_set(one))
    return list(dict.fromkeys(names))


def _show_teamwork_status(found: teamwork.Status, *, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(dataclasses.asdict(found), indent=2))
        return
    if not found.teamwork:
        typer.echo("  not a Teamwork project: nothing to reserve")
        return
    typer.echo(f"  Teamwork project, server {'online' if found.online else 'NOT answering'}")
    for lock in found.sets:
        if lock.status in ("unknown", "none"):
            continue
        colour = typer.colors.YELLOW if lock.status == "others" else None
        typer.secho(f"    {lock.describe()}", fg=colour)
    for lock in found.ids:
        held = f" by {', '.join(str(h) for h in lock.holders)}" if lock.holders else ""
        typer.echo(f"    {lock.name}: {lock.status}{held}")
    for element in found.elements:
        if not element.exists:
            typer.echo(f"    {element.guid}: no such element")
            continue
        who = element.owner or (element.holders[0] if element.holders else None)
        typer.echo(f"    {element.guid}: {element.status}" + (f", {who}" if who else ""))
    if found.hotlink_owner is not None:
        typer.echo(f"    Hotlink management: reserved by {found.hotlink_owner}")


def _show_teamwork_done(done: teamwork.Done, *, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(dataclasses.asdict(done), indent=2))
        return
    if not done.teamwork:
        typer.echo("  not a Teamwork project: nothing to reserve")
        return
    for outcome in done.outcomes():
        typer.secho(f"    {outcome.describe()}", fg=None if outcome.ok else typer.colors.YELLOW)
    if done.elements is not None:
        line = f"    elements: {done.elements.done} of {done.elements.asked}"
        if done.elements.conflicts:
            who = ", ".join(str(h) for h in done.elements.holders())
            line += f"; {len(done.elements.conflicts)} reserved by {who}"
        typer.echo(line)


@app.command("licence", hidden=True)
@app.command("license", hidden=True)
def licence_command(
    key: Annotated[
        list[str] | None,
        typer.Argument(help="The key from the licence email, pasted whole. Spaces are fine."),
    ] = None,
    remove: Annotated[
        bool,
        typer.Option(
            "--remove",
            help="Remove the licence key this machine holds, freeing its seat.",
        ),
    ] = False,
    renew: Annotated[
        bool,
        typer.Option("--renew", help="Ask the licence service now, for an online key."),
    ] = False,
) -> None:
    """Show the licence this machine holds, or install one from its key.

    Hidden from the list of commands, as the licence is everywhere a
    colleague looks (``licence`` module); a start that needs a key says this
    command's name in the sentence that refuses it. Runs with no key, which is
    the point of it. An online key is checked with the licence service as it
    is installed, and ``--renew`` asks again (D125).
    """
    if remove:
        typer.echo(licence.remove() or "There was no licence key to remove.")
        return
    if key:
        try:
            installed = licence.install(" ".join(key))
        except KeyRefusedError as refused:
            typer.secho(str(refused), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from refused
        if installed.online:
            found = licence.renew()
            if not found.usable:
                typer.secho(
                    f"Installed {installed.describe()}, but it cannot be used yet. {found.problem}",
                    fg=typer.colors.RED,
                    err=True,
                )
                typer.echo(f"Kept in {licence.key_path()}; Loriini.exe licence --renew asks again.")
                raise typer.Exit(code=2)
            typer.secho(found.describe(), fg=typer.colors.GREEN)
        else:
            typer.secho(f"Installed: {installed.describe()}.", fg=typer.colors.GREEN)
        typer.echo(f"Kept in {licence.key_path()}.")
        return
    found = licence.renew() if renew else licence.standing()
    typer.echo(found.describe())
    if found.required and found.usable:
        typer.echo(f"Kept in {licence.key_path()}.")
    elif found.online:
        typer.echo("Loriini.exe licence --renew asks the licence service again.")
    elif found.required:
        typer.echo(licence.HOW_TO_INSTALL)


@app.command("mcp")
def agent_server() -> None:
    """Serve the studies to an AI agent, over MCP on stdin and stdout.

    For Claude Desktop, Claude Code or any other client of the Model Context
    Protocol: pointed at ``Loriini.exe mcp`` (``sun-study mcp`` from a
    checkout), it can list the running Archicads, read the open project's
    layers and names, and run the site analysis, the shadow diagrams and the
    sun views into the project, or any command this program has. docs/agent.md
    has the client settings. Prints nothing itself: stdout is the protocol.
    """
    from sun_study.agent import serve

    serve()


def _ask_master_at_terminal(masters: Sequence[str]) -> str | None:
    """Which master layout the sheets go on, asked of the person at the
    terminal, once a run: every sheet after the first goes on the same one.

    Asked rather than looked up. A name chosen here is the one the run uses;
    ``--master-layout`` answers it in advance.
    """
    chosen = getattr(_ask_master_at_terminal, "chosen", None)
    if chosen in masters:
        return chosen
    typer.echo("\n  Which master layout should the sheets go on?")
    for number, name in enumerate(masters, start=1):
        typer.echo(f"    {number:>3}  {name}")
    while True:
        answer = typer.prompt("  Number", default="", show_default=False).strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(masters):
            picked = masters[int(answer) - 1]
            _ask_master_at_terminal.chosen = picked  # type: ignore[attr-defined]
            typer.echo(f"  sheets go on '{picked}'. Next time: --master-layout \"{picked}\"")
            return picked
        typer.echo(f"  A number from 1 to {len(masters)}, or nothing to stop.")


def main() -> None:
    """Entry point. Makes output degrade rather than abort.

    Windows consoles default to a legacy code page, and Python then raises
    ``UnicodeEncodeError`` on any character it cannot represent -- killing the
    command mid-listing and losing everything the human was after.

    That is not hypothetical. A real Archicad project carried a property name
    containing a subscript digit, and listing the project's properties died on
    it. Nobody chose that character and nobody can predict the next one: an
    Archicad file is full of names from libraries, add-ons and other people's
    templates. Windows is the primary deployment platform here, so an
    unrepresentable character has to become a question mark, not an exception.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:  # pragma: no branch - always present on 3.11+
            reconfigure(errors="replace")
    # And in the window's encoding when the window started it.
    utf8_for_the_window()

    # A master layout nobody named is asked for, where there is somebody to
    # ask. The window runs this with no terminal and asks before it starts;
    # an agent is told the list.
    if sys.stdin is not None and sys.stdin.isatty():
        sheet_layout.ask_master = _ask_master_at_terminal

    # Before the banner, and before anything is read or written. A build past
    # its term should not get as far as opening somebody's project; nor should
    # a build that takes licence keys and has none it can use -- except for
    # the commands that only say something, and the one that installs a key.
    try:
        licence.check(key_needed=licence.needs_key(sys.argv[1:]))
    except LicenceExpiredError as expired:
        typer.secho(str(expired), fg=typer.colors.RED, err=True)
        raise SystemExit(4) from expired
    except LicenceKeyError as unlicensed:
        typer.secho(str(unlicensed), fg=typer.colors.RED, err=True)
        raise SystemExit(5) from unlicensed

    listen_for_stop()
    try:
        app()
    finally:
        _teamwork_summary()


if __name__ == "__main__":
    main()
