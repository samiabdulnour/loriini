"""Entry point. The window, unless the parent asked for the command line.

One executable does both. A packaged build has no Python to invoke, so
``runner`` re-launches *this* program with ``SUN_STUDY_RUN_CLI`` set and the
command's arguments after it, and the check below is what makes that land in
the command line rather than opening a second window.
"""

from __future__ import annotations

import os
import sys


def main() -> None:
    # The term this build runs under, checked at the only door the packaged
    # executable has -- both halves below come through here. It is silent
    # while the build is inside its term; see ``sun_study.licence``.
    from sun_study import licence

    # An MCP client starts the executable with ``mcp`` as its one argument;
    # that is the command line too, without the marker, so that a client's
    # settings need no environment variable to make it so.
    asked_for_cli = os.environ.get("SUN_STUDY_RUN_CLI") == "1" or sys.argv[1:2] == ["mcp"]
    if asked_for_cli and getattr(sys, "frozen", False):
        from sun_study import utf8_for_the_window
        from sun_study.cli import app

        # Before a word is printed: the window reads what follows as UTF-8.
        utf8_for_the_window()

        # The child of a window run. ``cli.main`` is not what starts it, so
        # the check is made here instead, and reported the way a child is
        # heard: on stderr, which the window is already streaming.
        try:
            licence.check(key_needed=licence.needs_key(sys.argv[1:]))
        except licence.LicenceExpiredError as expired:
            print(str(expired), file=sys.stderr)
            raise SystemExit(4) from expired
        except licence.LicenceKeyError as unlicensed:
            print(str(unlicensed), file=sys.stderr)
            raise SystemExit(5) from unlicensed

        app()
        return

    # The build's own term only: a missing licence key is asked for by the
    # window when it opens, rather than refused before there is one.
    try:
        licence.check(key_needed=False)
    except licence.LicenceExpiredError as expired:
        _say_and_stop(str(expired))
        return

    from sun_study.app.window import launch, wanted_study

    # A palette button in Archicad passes `--study <name>`; the menu item and
    # a plain double-click pass nothing. Read here rather than inside the
    # window so that the one place this program decides which half it is has
    # both answers in front of it.
    launch(wanted_study(sys.argv[1:]))


def _say_and_stop(message: str) -> None:
    """Put the message where somebody who double-clicked will see it.

    A gui-script has no console, so a print goes nowhere at all -- the
    executable would appear to do nothing, which is exactly the failure this
    is meant not to be. A message box needs no window behind it: the root is
    made, hidden, used and destroyed.
    """
    import tkinter as tk
    from tkinter import messagebox

    from sun_study import PRODUCT

    root = tk.Tk()
    root.withdraw()
    try:
        messagebox.showerror(PRODUCT, message)
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
