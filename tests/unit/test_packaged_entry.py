"""The packaged executable's command-line half: ``app.__main__`` started by
the window, or by an MCP client, with ``sys.frozen`` set.

Apart from the window's own tests because those need Tk and these do not, and
this is the half that runs somebody's study: it should be tested on every
machine the tests run on.
"""

from __future__ import annotations

from typing import Any

import pytest

#: The packaged build's child, as near as a test gets without freezing one:
#: the executable's own entry point, told it is frozen and that the window
#: started it, with a command that holds something it must give back. The
#: commands are stood in for; everything before them is the real start-up.
PACKAGED_CHILD_HOLDS_THE_LAYERS = """
import sys, time
import sun_study.cli as cli
from sun_study import licence

def holds_the_layers():
    print("holding the layer state", flush=True)
    try:
        for _ in range(1200):
            time.sleep(0.05)
    except KeyboardInterrupt:
        print("put the layers back", flush=True)

cli.app = holds_the_layers
licence.has_expired = lambda today=None: False
sys.frozen = True
sys.argv = ["Loriini.exe", "rulesets"]
from sun_study.app.__main__ import main
main()
"""


def test_a_packaged_run_hears_the_stop_button_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run the Stop button is for is the packaged one, and it starts at
    ``app.__main__``, not at ``sun-study``. That entry once went straight to
    the commands, past the line that listens for the stop: the test of the listener
    alone passed, and a packaged run ignored Stop for twenty seconds and was then
    killed with the project's layers as the export had left them.
    """
    import sys
    import time

    from sun_study.app import runner

    monkeypatch.setattr(runner, "command_prefix", lambda: [sys.executable, "-u"])
    said: list[str] = []
    ended: list[int] = []
    run = runner.Run(
        ["-c", PACKAGED_CHILD_HOLDS_THE_LAYERS], on_line=said.append, on_done=ended.append
    )
    run.start()

    deadline = time.monotonic() + 60.0
    while "holding the layer state" not in said and run.running and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "holding the layer state" in said, said

    asked_at = time.monotonic()
    run.stop()
    while run.running and time.monotonic() < deadline:
        time.sleep(0.05)
    took = time.monotonic() - asked_at

    assert "put the layers back" in said, said
    assert ended, "the run never reported that it had finished"
    assert took < runner.GRACE_SECONDS / 2, f"took {took:.1f}s to come back"


#: What a run says, in characters a Western European code page has (the degree
#: sign, an accented name) and one it has not (the arrow).
SAYS_WHAT_A_CODE_PAGE_CANNOT = """
import sys
import sun_study.cli as cli
from sun_study import licence

cli.app = lambda: print("azimuth 21\u00b0, Caf\u00e9 \u2192 sheet", flush=True)
licence.has_expired = lambda today=None: False
sys.frozen = True
sys.argv = ["Loriini.exe", "rulesets"]
from sun_study.app.__main__ import main
main()
"""


def _on_a_code_page(*, from_the_window: bool) -> bytes:
    """What the stand-in above writes on a computer whose code page is 1252,
    which is how a packaged build on Windows starts out."""
    import os
    import subprocess
    import sys

    from sun_study.app import runner

    if from_the_window:
        env = runner.child_environment()
        script = SAYS_WHAT_A_CODE_PAGE_CANNOT
    else:
        # ``sun-study`` typed at a terminal: the same start-up, reached without
        # the window's marker and without the packaged entry.
        env = dict(os.environ)
        env.pop(runner.CLI_MARKER, None)
        script = SAYS_WHAT_A_CODE_PAGE_CANNOT.replace("sys.frozen = True\n", "").replace(
            "from sun_study.app.__main__ import main\nmain()", "cli.main()"
        )
        assert "cli.main()" in script and "frozen" not in script
    env["PYTHONIOENCODING"] = "cp1252"
    finished = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, env=env, timeout=120, check=False
    )
    assert finished.returncode == 0, finished.stderr.decode("utf-8", "replace")
    return finished.stdout.strip()


def test_a_run_the_window_started_writes_what_the_window_reads() -> None:
    """The window reads its child as UTF-8. A packaged child wrote its code
    page instead, and strictly: the degree sign arrived as a replacement mark,
    and a character the code page lacks ended the run with a traceback."""
    assert _on_a_code_page(from_the_window=True) == (
        "azimuth 21\u00b0, Caf\u00e9 \u2192 sheet".encode()
    )


def test_a_terminal_keeps_its_code_page_and_survives_what_it_lacks() -> None:
    """Started by somebody at a terminal, the command line keeps the code page
    it was given -- the terminal chose that -- and a character the page has no
    place for becomes a question mark rather than the end of the run."""
    assert _on_a_code_page(from_the_window=False) == (
        "azimuth 21\u00b0, Caf\u00e9 ? sheet".encode("cp1252")
    )


#: ``Loriini.exe licence ...`` typed at a prompt: the packaged entry, no
#: marker, and -- for a windowed program on Windows -- no standard output.
#: The box is stood in for by a file, since a test has nobody to click it.
TYPED_AT_A_PROMPT = """
import os, sys
from sun_study import licence
from sun_study.app import __main__ as entry

def box(message, *, error):
    with open(os.environ["THE_BOX"], "w", encoding="utf-8") as shown:
        shown.write(("error: " if error else "said: ") + message)

entry._say = box
licence.has_expired = lambda today=None: False
sys.frozen = True
sys.argv = ["Loriini.exe", *os.environ["TYPED"].split()]
if os.environ.get("NO_CONSOLE"):
    sys.stdout = sys.stderr = None
entry.main()
"""


def _typed(words: str, tmp_path: Any, *, console: bool) -> tuple[Any, str]:
    """Type ``words`` after the packaged program's name, on a computer with
    no key installed. What the process did, and what the box showed."""
    import os
    import subprocess
    import sys

    from sun_study.app import runner

    box = tmp_path / "box.txt"
    env = dict(os.environ)
    env.pop(runner.CLI_MARKER, None)
    env.update(APPDATA=str(tmp_path / "appdata"), THE_BOX=str(box), TYPED=words)
    if not console:
        env["NO_CONSOLE"] = "1"
    finished = subprocess.run(
        [sys.executable, "-c", TYPED_AT_A_PROMPT],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    return finished, box.read_text(encoding="utf-8") if box.exists() else ""


@pytest.mark.parametrize("spelling", ["licence", "license"])
def test_the_licence_command_typed_at_the_packaged_program_is_a_command(
    spelling: str, tmp_path: Any
) -> None:
    """A seat refusal, the key email and the licensing page all say to run
    ``Loriini.exe licence --remove``. Typed, it opened the window and freed
    nothing, because only a run the window started was the command line. And
    a windowed program at a Windows prompt has nowhere to print, so the
    answer goes in a box."""
    finished, shown = _typed(spelling, tmp_path, console=False)

    assert "No module named" not in finished.stderr, "it went for the window"
    assert "none is installed" in shown, (finished.stderr, shown)


def test_a_typed_command_prints_where_there_is_somewhere_to_print(tmp_path: Any) -> None:
    """Output sent to a file, or a Mac's terminal: no box, the words as text."""
    finished, shown = _typed("licence", tmp_path, console=True)

    assert shown == ""
    assert "none is installed" in finished.stdout + finished.stderr


def test_removing_a_key_that_is_not_there_says_so_in_the_box(tmp_path: Any) -> None:
    finished, shown = _typed("licence --remove", tmp_path, console=False)

    assert shown, finished.stderr
    assert "No module named" not in finished.stderr
