"""A run asking the window something, and the window answering (D223).

A study runs as a child process of the window (``app.runner``) and until now
could only print. Anything it needed from the person -- close a dialog in
Archicad, click a floor plan tab, say what to do about last week's sheets of
the same name -- went into the one-line note at the foot of the window, and
the run stopped or waited without anyone looking. So a run can now put up a
pop-up in the window, of two kinds:

* a **notice**, that stays up while the run waits on something only the
  person can do in Archicad, and closes by itself once it is done
  (``notice`` and ``settled``);
* a **question**, with choices, that the run waits on until one is chosen
  (``ask``).

The way there is the run's own output: a line starting ``MARK`` carries the
message as JSON on one line, and the window reads every line the run prints
anyway. The way back is a file, like the stop request (``cli.listen_for_stop``):
the window writes ``answer-<id>.json`` into the folder ``ASK_DIR_VAR`` names,
and the run, polling for it, reads it and goes on. A run with no window --
the command line, the agent -- has no folder named, asks nothing, and does
what it always did.

Both halves live here so the format is written in one place.
"""

from __future__ import annotations

import itertools
import json
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Set on a run by the window: the folder its answers are written into. Its
#: presence is how a run knows somebody is there to ask.
ASK_DIR_VAR = "SUN_STUDY_ASK_DIR"

#: What a message line starts with. Nothing a study prints for a person
#: starts this way, and the window shows these as pop-ups, not as lines.
MARK = "@@loriini "

#: How often a waiting run looks for its answer. Short, because a stop is
#: delivered between bytecodes and a run asleep for long does not hear it.
POLL_S = 0.25

#: How long a question is waited on before it is taken as Cancel: an hour, so
#: a run left asking over lunch is still answerable, but not forever.
ASK_WAIT_S = 3600.0

#: The exit code of a run cancelled from one of its questions: not a
#: failure, so the window says it was cancelled rather than what went wrong.
CANCELLED_EXIT = 5

#: The exit code of a study that finished with parts missing (D224): it made
#: what it could, and said what it could not. 3 because ``archicad-run`` has
#: always ended a partial write with it, and docs/archicad.md says so.
PARTIAL_EXIT = 3

#: Replaced by the tests.
_sleep = time.sleep
_clock = time.monotonic
_ids = itertools.count(1)


@dataclass(frozen=True)
class Choice:
    """One answer a question offers.

    ``field`` is the text an entry box beside the choice starts with: a name
    to accept or change. Empty for a choice with nothing to type.
    """

    key: str
    label: str
    field: str = ""


@dataclass(frozen=True)
class Answer:
    """What was chosen, and what was typed beside it."""

    key: str
    field: str = ""


@dataclass(frozen=True)
class Message:
    """One pop-up, or the word that one may close.

    ``kind`` is ``ask``, ``notice``, ``settled`` or ``decided``: the last
    shows nothing, and tells the window a topic was settled without asking
    (``decided``). ``topic`` says what a
    question is about, so the window can answer a second question on the same
    topic, from the next study in the same run, the way the first was answered
    rather than asking twice (``repeat_answer``).
    """

    kind: str
    ident: str
    title: str = ""
    text: str = ""
    detail: tuple[str, ...] = ()
    choices: tuple[Choice, ...] = ()
    topic: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def encode(self) -> str:
        body: dict[str, Any] = {"kind": self.kind, "id": self.ident}
        if self.title:
            body["title"] = self.title
        if self.text:
            body["text"] = self.text
        if self.detail:
            body["detail"] = list(self.detail)
        if self.choices:
            body["choices"] = [
                {"key": one.key, "label": one.label, "field": one.field} for one in self.choices
            ]
        if self.topic:
            body["topic"] = self.topic
        if self.extra:
            body["extra"] = self.extra
        # ASCII, so the line survives any code page the pipe is read in.
        return MARK + json.dumps(body, ensure_ascii=True)

    def readable(self) -> str:
        """The message as a line of the transcript, for the run's log."""
        if self.kind in {"settled", "decided"}:
            return ""
        return f"  [{self.title}] {self.text}" if self.title else f"  {self.text}"


def parse(line: str) -> Message | None:
    """The message a line carries, or ``None`` for an ordinary line."""
    if not line.startswith(MARK):
        return None
    try:
        body = json.loads(line[len(MARK) :])
    except ValueError:
        return None
    if not isinstance(body, dict) or body.get("kind") not in {
        "ask",
        "notice",
        "settled",
        "decided",
    }:
        return None
    choices = tuple(
        Choice(str(one.get("key", "")), str(one.get("label", "")), str(one.get("field", "")))
        for one in body.get("choices") or ()
        if isinstance(one, dict) and one.get("key")
    )
    extra = body.get("extra")
    return Message(
        kind=str(body["kind"]),
        ident=str(body.get("id", "")),
        title=str(body.get("title", "")),
        text=str(body.get("text", "")),
        detail=tuple(str(line) for line in body.get("detail") or ()),
        choices=choices,
        topic=str(body.get("topic", "")),
        extra=extra if isinstance(extra, dict) else {},
    )


# -- the run's half -------------------------------------------------------


def window_listening() -> bool:
    """Whether a window is there to answer: the run was started by one."""
    return bool(os.environ.get(ASK_DIR_VAR))


def _folder() -> Path:
    return Path(os.environ[ASK_DIR_VAR])


def _new_id() -> str:
    return f"{os.getpid()}-{next(_ids)}"


def _say(message: Message) -> None:
    # Straight to stdout and flushed: the window reads the run's output a line
    # at a time, and a question held in a buffer is a run waiting on an
    # answer to something nobody has been asked.
    sys.stdout.write(message.encode() + "\n")
    sys.stdout.flush()


def notice(title: str, text: str, *, detail: Sequence[str] = ()) -> str | None:
    """Put up a pop-up that stays while the run waits. Its id, or ``None``
    when there is no window to put it in.

    Close it with ``settled`` once whatever it asked for has happened; the
    window also closes every notice when the run ends.
    """
    if not window_listening():
        return None
    ident = _new_id()
    _say(Message("notice", ident, title=title, text=text, detail=tuple(detail)))
    return ident


def settled(ident: str | None) -> None:
    """Close a notice ``notice`` put up. Nothing for ``None``."""
    if ident is None or not window_listening():
        return
    _say(Message("settled", ident))


def decided(topic: str, chosen: Answer) -> None:
    """Tell the window a topic is settled for this run without a question.

    A study that finds nothing under its prefix asks nothing, and the next
    study of the same run then found the first one's output and asked about
    it as if it were last week's -- the context sheet, then the site sheet,
    on the promo sample (D247). Told, the window answers the later study's
    question as it would a first answer of ``chosen`` (``repeat_answer``).
    Nothing with no window, or no topic.
    """
    if not topic or not window_listening():
        return
    _say(
        Message(
            "decided",
            _new_id(),
            topic=topic,
            extra={"key": chosen.key, "field": chosen.field},
        )
    )


def ask(
    title: str,
    text: str,
    choices: Sequence[Choice],
    *,
    detail: Sequence[str] = (),
    topic: str = "",
    extra: dict[str, Any] | None = None,
    wait_s: float = ASK_WAIT_S,
) -> Answer | None:
    """Ask the window, and wait for the answer. ``None`` with no window.

    The pop-up's own Cancel, or closing it, answers ``cancel``; so does a
    question nobody answers within ``wait_s``. A stop pressed meanwhile lands
    in the sleep, as it would anywhere else in the run.
    """
    if not window_listening():
        return None
    ident = _new_id()
    reply = _folder() / f"answer-{ident}.json"
    _say(
        Message(
            "ask",
            ident,
            title=title,
            text=text,
            detail=tuple(detail),
            choices=tuple(choices),
            topic=topic,
            extra=dict(extra or {}),
        )
    )
    give_up = _clock() + wait_s
    while _clock() < give_up:
        if reply.is_file():
            try:
                body = json.loads(reply.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                # Caught half-written: ``answer`` replaces it in one step, so
                # the next look finds it whole.
                _sleep(POLL_S)
                continue
            reply.unlink(missing_ok=True)
            if isinstance(body, dict) and body.get("key"):
                return Answer(str(body["key"]), str(body.get("field", "")))
            return Answer("cancel")
        _sleep(POLL_S)
    return Answer("cancel")


# -- the window's half ----------------------------------------------------


def answer(folder: Path, ident: str, chosen: Answer) -> None:
    """Write the answer a run is waiting for, whole or not at all."""
    final = folder / f"answer-{ident}.json"
    partial = folder / f"answer-{ident}.part"
    partial.write_text(json.dumps({"key": chosen.key, "field": chosen.field}), encoding="utf-8")
    partial.replace(final)


def keep_decided(answers: dict[str, Answer], message: Message) -> None:
    """The window's half of ``decided``: keep the answer for the topic, unless
    the run has one for it already -- a question answered comes first."""
    if not message.topic or message.topic in answers:
        return
    key = str(message.extra.get("key") or "overwrite")
    answers[message.topic] = Answer(key, str(message.extra.get("field") or ""))


def repeat_answer(first: Answer) -> Answer:
    """How a later study in the same run is answered on a topic already asked.

    The window runs one study after another, each a process of its own, and
    two of them can share a prefix -- the shadow diagram and its every-hour
    drawing are both ``Shadow |``. Asked about the first, the person has
    decided for the run: a new name means the later studies take the same
    new name; replacing means replacing; and renaming the old set aside
    means the next study finds only what the first one just made, which it
    is right to build on rather than rename again.
    """
    if first.key in {"rename-new", "cancel"}:
        return first
    return Answer("overwrite")
