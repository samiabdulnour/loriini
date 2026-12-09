"""D228: the renovation filter is chosen, and seen, rather than guessed unseen.

The commands' half; the window's is in test_app.py, which has the window.

Asked 9 December 2026: "there should be option for renovation filter for
proposed (or variation for newer archicads) and overall renovation filter
used in MODEL section overall". Before this, every shadow row but Proposed 2-4
was pinned to the filter most of the project's views carry, the solar studies
read the model under whatever the 3D window showed, and nothing on screen
said which.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sun_study import cli
from sun_study.archicad import read
from sun_study.archicad.connection import ArchicadError, CommandFailedError

PLANNED = "8A1F6C2E-1111-4A4A-9B9B-000000000001"
PROPOSAL = "8A1F6C2E-2222-4A4A-9B9B-000000000002"


# -- the commands ----------------------------------------------------------------


class Archicad:
    """Two renovation filters, and the views mostly under the planned one."""

    def __init__(self, *, knows_the_field: bool = True) -> None:
        self.knows_the_field = knows_the_field
        self.exports: list[dict[str, Any]] = []

    def run_loriini(self, command: str, parameters: dict[str, Any]) -> Any:
        if command == "GetRenovationFilters":
            return {
                "renovationFilters": [
                    {"name": "04 Planned", "guid": PLANNED},
                    {"name": "Proposed only", "guid": PROPOSAL},
                ]
            }
        assert command == "ExportModel"
        if "renovationFilter" in parameters and not self.knows_the_field:
            raise CommandFailedError("unexpected property 'renovationFilter'", 4002)
        self.exports.append(parameters)
        Path(parameters["path"]).write_bytes(b"model")
        return {"success": True}


def test_the_model_is_read_under_the_filter_asked_for(tmp_path: Path) -> None:
    archicad = Archicad()
    read.export_model(archicad, tmp_path / "m.loriini", renovation_filter=PLANNED)  # type: ignore[arg-type]
    (asked,) = archicad.exports
    assert asked["renovationFilter"] == PLANNED


def test_without_one_the_export_asks_for_none(tmp_path: Path) -> None:
    archicad = Archicad()
    read.export_model(archicad, tmp_path / "m.loriini")  # type: ignore[arg-type]
    (asked,) = archicad.exports
    assert "renovationFilter" not in asked


def test_an_add_on_that_cannot_show_one_says_so_rather_than_read_the_wrong_model(
    tmp_path: Path,
) -> None:
    with pytest.raises(ArchicadError, match="Install the current build"):
        read.export_model(
            Archicad(knows_the_field=False),  # type: ignore[arg-type]
            tmp_path / "m.loriini",
            renovation_filter=PLANNED,
        )


def test_a_filter_is_named_as_the_renovation_palette_names_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli._views_filter(Archicad(), "proposed  ONLY") == PROPOSAL  # type: ignore[arg-type]
    assert "'Proposed only', as asked" in capsys.readouterr().out


def test_left_blank_the_guess_is_said_by_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """What was missing: the planned state was a guess nobody could see."""
    monkeypatch.setattr(cli, "planned_renovation_filter", lambda _c: PLANNED)
    assert cli._views_filter(Archicad(), None) == PLANNED  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "'04 Planned', the one most of the project's views carry" in out
    assert "Model section" in out


def test_a_filter_the_project_lacks_is_refused_with_the_ones_it_has() -> None:
    with pytest.raises(ArchicadError, match="04 Planned, Proposed only"):
        cli._model_filter(Archicad(), "Demolition plan")  # type: ignore[arg-type]


def test_the_ifc_route_says_the_filter_does_not_reach_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "export_ifc", lambda _c, out: out)
    cli._export_by_route(Archicad(), tmp_path / "m.ifc", "ifc", "04 Planned")  # type: ignore[arg-type]
    assert "not applied to it" in capsys.readouterr().out


def test_the_native_route_reads_under_it_and_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    archicad = Archicad()
    cli._export_by_route(archicad, tmp_path / "m", "native", "04 Planned")  # type: ignore[arg-type]
    assert archicad.exports[0]["renovationFilter"] == PLANNED
    assert "under the renovation filter '04 Planned'" in capsys.readouterr().out
