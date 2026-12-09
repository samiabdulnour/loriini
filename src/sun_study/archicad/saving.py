"""Saving the project, and what to do when Archicad will not (D224).

A study saves twice over: a new layout is only readable -- its drawings'
sizes, so their straightening and their tables -- once the project has been
saved, and a finished study is saved so nothing is lost. Archicad refuses
the save while the 3D window is in front (``0x8106038A``, the communal open
space run of 21 October 2026, whose sheets were left without their tables),
and while a dialog is open.

Neither is something a run may fix by itself: moving the window from inside
an API command leaves the floor plan deaf to the mouse (D128). So with a
window to say so in, a refused save puts up what to do -- click a floor plan
tab -- and is tried again every ``SAVE_PAUSE_S`` until it goes through, for
up to ``SAVE_WAIT_S``. With no window, or when the wait runs out, the error
is raised as before, and every caller already carries on past it with what
it has made.
"""

from __future__ import annotations

import time

from sun_study import asking
from sun_study.archicad.connection import ArchicadConnection, ArchicadError

SAVE_WAIT_S = 300.0
SAVE_PAUSE_S = 2.0

#: Replaced by the tests.
_sleep = time.sleep
_clock = time.monotonic


def _in_front(connection: ArchicadConnection) -> str:
    try:
        front = connection.run_tapir("GetCurrentWindowType", {})
    except ArchicadError:
        return ""
    where = front.get("currentWindowType") if isinstance(front, dict) else None
    return str(where or "")


def _what_to_do(where: str) -> str:
    if where == "3DModel":
        return (
            "Archicad will not save while the 3D window is in front. Click a floor plan "
            "tab in Archicad: the study saves and goes on by itself."
        )
    return (
        f"Archicad would not save{f' with a {where} in front' if where else ''}. Click a "
        "floor plan tab, close any dialog, and check the project is not read-only or "
        "waiting on Teamwork: the study tries again every few seconds and goes on by itself."
    )


def save_project(connection: ArchicadConnection, *, wait_s: float = SAVE_WAIT_S) -> None:
    """Save, waiting for the person when Archicad refuses and a window can ask.

    Raises the last refusal if the save never goes through.
    """
    try:
        connection.run_tapir("SaveProject", {})
        return
    except ArchicadError as first:
        if not asking.window_listening() or wait_s <= 0:
            raise
        refusal: ArchicadError = first
    shown = asking.notice(
        "Archicad would not save", _what_to_do(_in_front(connection)), detail=(str(refusal),)
    )
    give_up = _clock() + wait_s
    try:
        while _clock() < give_up:
            _sleep(SAVE_PAUSE_S)
            try:
                connection.run_tapir("SaveProject", {})
                print("  saved, once Archicad would", flush=True)
                return
            except ArchicadError as again:
                refusal = again
        raise refusal
    finally:
        asking.settled(shown)
