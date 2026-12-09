"""The pop-ups a running study puts up in the window (D223).

Two kinds, as ``asking`` sends them. A **Notice** says what the person has
to do in Archicad -- close a dialog, click a floor plan tab -- while the study
waits for it, and closes by itself once it is done; it offers Stop. A
**Question** offers choices, some with a name to accept or change, and the
study waits on the answer.

Both stay on top. A study runs while the person is in Archicad, and a
pop-up behind Archicad's window is one nobody sees -- the same fault as the
note at the foot of the window it replaces. They sit near the top of the
screen, clear of the middle where Archicad puts its own dialogs, so a notice
never covers the dialog it asks to have closed.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from sun_study.app import theme
from sun_study.asking import Answer, Message

PAD = theme.PAD

#: Wide enough for a sentence a line, narrow enough to read at a glance.
TEXT_WIDTH = 520

#: How far below the top of the screen the pop-ups sit.
FROM_TOP = 72


def _style(widget: tk.Misc) -> None:
    """The two styles these need that the theme has no use for elsewhere."""
    style = ttk.Style(widget)
    style.configure("Popup.TRadiobutton", background=theme.SURFACE, foreground=theme.INK)
    style.map("Popup.TRadiobutton", background=[("active", theme.SURFACE)])
    style.configure("PopupDetail.TLabel", background=theme.SURFACE, foreground=theme.HINT)


def _place(window: tk.Toplevel) -> None:
    """Centred across the screen, near the top, and on top of everything."""
    window.update_idletasks()
    width = window.winfo_reqwidth()
    x = max(0, (window.winfo_screenwidth() - width) // 2)
    window.geometry(f"+{x}+{FROM_TOP}")
    try:
        window.attributes("-topmost", True)
    except tk.TclError:  # pragma: no cover - a window manager without it
        pass
    window.lift()


class _Popup(tk.Toplevel):
    """A chrome band with the title, a white card, and a band of buttons."""

    def __init__(self, parent: tk.Misc, message: Message) -> None:
        super().__init__(parent)
        _style(self)
        self.message = message
        self.title(message.title or "Loriini")
        self.configure(background=theme.CHROME)
        self.resizable(False, False)

        head = ttk.Frame(self, style="Chrome.TFrame", padding=(PAD * 2, PAD * 1.5))
        head.pack(side="top", fill="x")
        ttk.Label(head, text=message.title, style="ChromeStrong.TLabel").pack(anchor="w")
        ttk.Frame(self, style="Rule.TFrame", height=1).pack(side="top", fill="x")

        self.buttons = ttk.Frame(self, style="Chrome.TFrame", padding=(PAD * 2, PAD))
        self.buttons.pack(side="bottom", fill="x")
        ttk.Frame(self, style="Rule.TFrame", height=1).pack(side="bottom", fill="x")

        self.body = ttk.Frame(self, style="Box.TFrame", padding=(PAD * 2, PAD * 2))
        self.body.pack(side="top", fill="both", expand=True)
        ttk.Label(self.body, text=message.text, wraplength=TEXT_WIDTH, justify="left").pack(
            anchor="w", fill="x"
        )
        if message.detail:
            ttk.Label(
                self.body,
                text="\n".join(message.detail),
                style="PopupDetail.TLabel",
                wraplength=TEXT_WIDTH,
                justify="left",
            ).pack(anchor="w", fill="x", pady=(PAD, 0))


class Notice(_Popup):
    """What to do in Archicad while the study waits. Closes when it is done."""

    def __init__(self, parent: tk.Misc, message: Message, *, on_stop: Callable[[], None]) -> None:
        super().__init__(parent, message)
        self._on_stop = on_stop
        ttk.Label(
            self.buttons,
            text="This closes by itself once it is done.",
            style="ChromeHint.TLabel",
        ).pack(side="left")
        ttk.Button(
            self.buttons, text="Stop the study", command=self._stop, style="Chrome.TButton"
        ).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        _place(self)

    def _stop(self) -> None:
        self.destroy()
        self._on_stop()


class Question(_Popup):
    """Choices for the study to go on with; it waits until one is chosen.

    Closing the box, Cancel and Escape all answer ``cancel``, and the study
    stops before it has made anything.
    """

    def __init__(
        self,
        parent: tk.Misc,
        message: Message,
        *,
        on_answer: Callable[[Answer], None],
        check: Callable[[str], str] | None = None,
    ) -> None:
        super().__init__(parent, message)
        self._on_answer = on_answer
        self._check = check
        self._answered = False
        self.choice = tk.StringVar(value=message.choices[0].key if message.choices else "")
        self.fields: dict[str, tk.StringVar] = {}

        options = ttk.Frame(self.body, style="Box.TFrame")
        options.pack(anchor="w", fill="x", pady=(PAD * 1.5, 0))
        options.columnconfigure(1, weight=1)
        for row, one in enumerate(message.choices):
            ttk.Radiobutton(
                options,
                text=one.label + (":" if one.field else ""),
                value=one.key,
                variable=self.choice,
                style="Popup.TRadiobutton",
            ).grid(row=row, column=0, sticky="w", pady=2)
            if one.field:
                typed = tk.StringVar(value=one.field)
                self.fields[one.key] = typed
                entry = ttk.Entry(options, textvariable=typed, width=28)
                entry.grid(row=row, column=1, sticky="we", padx=(PAD, 0), pady=2)
                # Typing a name is choosing what it is for.
                entry.bind("<FocusIn>", self._picks(one.key))

        self.problem = ttk.Label(self.body, text="", style="Refused.TLabel")
        self.problem.pack(anchor="w", pady=(PAD, 0))

        ttk.Button(
            self.buttons, text="Go on", command=self._go, style="Run.TButton", width=11
        ).pack(side="right")
        ttk.Button(
            self.buttons, text="Cancel", command=self._cancel, style="Chrome.TButton", width=11
        ).pack(side="right", padx=(0, PAD))
        self.bind("<Return>", lambda _e: self._go())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        _place(self)
        self.focus_force()
        try:
            self.grab_set()
        except tk.TclError:  # pragma: no cover - another grab already held
            pass

    def _picks(self, key: str) -> Callable[[object], None]:
        """A handler that picks the choice ``key``: an entry's, when it is typed in."""

        def pick(_event: object) -> None:
            self.choice.set(key)

        return pick

    def chosen(self) -> Answer:
        """What is picked now, with the name typed beside it."""
        key = self.choice.get()
        typed = self.fields.get(key)
        return Answer(key, " ".join(typed.get().split()) if typed is not None else "")

    def _go(self) -> None:
        answer = self.chosen()
        if not answer.key:
            return
        if answer.key in self.fields:
            problem = "the name is empty" if not answer.field else ""
            if not problem and self._check is not None:
                problem = self._check(answer.field)
            if problem:
                self.problem.config(text=f"That name will not do: {problem}.")
                return
        self._finish(answer)

    def _cancel(self) -> None:
        self._finish(Answer("cancel"))

    def _finish(self, answer: Answer) -> None:
        if self._answered:
            return
        self._answered = True
        try:
            self.grab_release()
        except tk.TclError:  # pragma: no cover
            pass
        self.destroy()
        self._on_answer(answer)
