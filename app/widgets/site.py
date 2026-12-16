"""The window's side of the site's upload (specs/015-site-upload): the section, the
referee's word, the uploader's answers, the sidecar and the state the referee sees.

The output file, its journal and its copies stay the record: nothing here touches
them, and nothing the window does waits for the site (constitution II, III). The
session and the upload's state are written on the window's thread only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app import site_upload as su
from app.output_list import OutputList

SAME = "The same PhotoFinish, moved"
SECOND = "A second PhotoFinish, copied"
YES, NO = "Send now", "Not now"
HINT = (
    "A smaller priority is trusted more; equal ones change nothing. The protocol "
    "generator keeps the more trusted time of a crossing when its Minimal lap time is "
    "set. Where PhotoFinish corrects a chronometer's crossings, leave that "
    "chronometer's site section empty: PhotoFinish's stream is the line's."
)
MOVED = (
    "This folder last ran on another computer, or in another place. Is this the same "
    "PhotoFinish moved -- a new disk, a drive's new letter, a laptop swapped -- or a "
    "second one copied from it, which gets a device id of its own? Nothing goes to the "
    "site until you say."
)
NOT_RELEASED = "not sent: the output waits for your word (Site..., Send)"
STOPPED = (
    "stopped: another computer sends as this PhotoFinish's device -- give this one a "
    "new device id in Site..."
)

type Ask = Callable[[str, str, list[str], str | None], tuple[str, bool]]


def ask(parent: QWidget | None) -> Ask:
    """A question with its buttons, and a check box when ``box`` names one: the button
    pressed -- "" when the box went with none pressed -- and the box's state."""

    def asked(
        title: str, text: str, buttons: list[str], box: str | None
    ) -> tuple[str, bool]:
        message = QMessageBox(parent)
        message.setWindowTitle(title)
        message.setText(text)
        pressed = {
            message.addButton(name, QMessageBox.ButtonRole.AcceptRole): name
            for name in buttons
        }
        tick = QCheckBox(box) if box else None
        if tick is not None:
            message.setCheckBox(tick)
        message.exec()
        clicked = message.clickedButton()
        chosen = next((n for b, n in pressed.items() if b is clicked), "")
        return chosen, bool(tick and tick.isChecked())

    return asked


class SiteDialog(QDialog):
    """The site section: its values taken on OK -- a half-typed address, token or point
    is never used --, the device id shown, the last answer's state."""

    def __init__(
        self,
        parent: QWidget | None,
        settings: su.Settings,
        device: str | None,
        said: str,
        waiting: bool,
        stopped: bool,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Site")
        self.release = False  # Send pressed: the output released on the referee's word
        self.new_device = False  # New device id pressed
        self.url = QLineEdit(settings.url)
        self.url.setPlaceholderText("https://universalbicycle.team")
        self.token = QLineEdit(settings.token)
        self.token.setEchoMode(QLineEdit.EchoMode.Password)  # kept as a secret
        self.point = QSpinBox()
        self.point.setRange(su.POINT_RANGE.start, su.POINT_RANGE.stop - 1)
        self.point.setSpecialValueText("0, the finish line")
        self.point.setValue(settings.point or 0)
        self.priority = QSpinBox()
        self.priority.setRange(su.PRIORITY_RANGE.start, su.PRIORITY_RANGE.stop - 1)
        self.priority.setValue(settings.priority)
        self.priority.setToolTip(HINT)
        form = QFormLayout()
        form.addRow("Address", self.url)
        form.addRow("Event's token", self.token)
        form.addRow("Point", self.point)
        form.addRow("Priority (1-99)", self.priority)
        form.addRow(
            "Device", _wrapped(device or "none: data/site_device.txt cannot be written")
        )
        form.addRow("Sent", _wrapped(said or "nothing yet"))
        self.refusal = _wrapped("")
        self.refusal.hide()
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        for note in settings.notes:
            layout.addWidget(_wrapped(f"Stored: {note}"))
        layout.addWidget(_wrapped(HINT))
        layout.addWidget(self.refusal)
        self.send_button = QPushButton("Send")
        self.send_button.setToolTip(
            "Let the output go to this address, token and point"
        )
        self.send_button.clicked.connect(self._send)
        self.send_button.setVisible(waiting)
        layout.addWidget(self.send_button)
        self.device_button = QPushButton("New device id")
        self.device_button.clicked.connect(self._new_device)
        self.device_button.setVisible(stopped)
        layout.addWidget(self.device_button)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict[str, Any]:
        return {
            "url": self.url.text().strip(),
            "token": self.token.text().strip(),
            "point": self.point.value(),
            "priority": self.priority.value(),
        }

    def accept(self) -> None:
        """Taken only with an address the site can be reached at, or none."""
        url = self.url.text().strip()
        if url and not su.url_ok(url):
            self.refusal.setText(
                "The address begins with http:// or https://, in Latin letters"
            )
            self.refusal.show()
            return
        super().accept()

    def _send(self) -> None:
        self.release = True
        self.accept()

    def _new_device(self) -> None:
        self.new_device = True
        self.accept()


def _wrapped(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


class SiteLink(QObject):
    """The window's dealings with the site: what is sent, on whose word, what came
    back, and the sidecar beside the output."""

    answered = Signal(object)  # an Answer, from the uploader's thread

    def __init__(
        self,
        parent: QWidget,
        session: dict[str, Any],
        save_session: Callable[[], None],
        say: Callable[[str], None],
        log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.parent_widget = parent
        self.session = session
        self._save_session = save_session
        self._say = say
        self._log = log
        self.ask: Ask = ask(parent)  # a test answers in its place
        self.output: OutputList | None = None
        # The status bar's, while the last answer is no "sent": the window's child from
        # the first, so shown at start -- a stop kept -- it is never a window itself.
        self.label = QLabel(parent)
        self.label.hide()
        self.said = ""
        self.held = False  # the folder moved or copied: nothing sent until answered
        self.stopped = False  # another computer writes as this device
        self.conflicts = su.Conflicts()
        self._clearing: set[tuple[Any, ...]] = set()  # old streams in flight
        # The snapshot handed to the uploader and not answered for good yet: the
        # uploader tries it again itself, so it is not made twice.
        self._handed: tuple[Any, ...] | None = None
        self._sidecar_failed = False
        self.device: str | None = None
        try:
            self.device = su.device_id()
        except OSError as error:
            self._tell(f"no device id: data/site_device.txt cannot be written: {error}")
        self.state = su.State()
        try:
            self.state, note = su.load_state()
            if note:
                self._tell(note)
        except OSError as error:
            self._tell(f"the upload's state cannot be read: {error}")
        for note in su.read(session).notes:
            self._tell(note)
        if self.state.stopped:  # a restart never writes past the other computer again
            self.stopped = True
            self._show(STOPPED)
        self.uploader = su.Uploader(self.answered.emit)
        self.answered.connect(self._answer)
        self._debounce = _single(self, su.DEBOUNCE_MS, self.send)
        self._sidecar_again = _single(self, su.SIDECAR_AGAIN_MS, self.write_sidecar)
        self._state_again = _single(self, su.STATE_AGAIN_MS, self.send)
        self._place()

    # -- what the window calls --------------------------------------------------

    def start(self) -> None:
        """Once the window is shown and the recorders started: a folder moved or
        copied asked about; they never wait for it."""
        if self.held:
            self._ask_moved()

    def opened(self, output: OutputList | None, chosen: bool = False) -> None:
        """An output opened -- at start too -- or none: its sidecar, and its list sent
        when the site has not taken it. ``chosen``: the referee chose it just now, and
        a new target asks for the referee's word."""
        self.output = output
        if output is None:
            return
        output.on_written = self.written
        self.write_sidecar()
        self._leave_others()  # before any question: the output left is tried no more
        if chosen:
            self._ask_release()
            self._leave_others()
        self._settle_status()
        self._clears_owed()
        self._debounce.start()

    def written(self, data: bytes) -> None:
        """A change of the output written: an emptied list kept at once, the snapshot
        made 400 ms after the last change of a burst."""
        target = self._target()
        if target is not None and not su.items_of(data):
            self.state.emptied = target.record()
            self._save_state()
        self._debounce.start()

    def edit(self) -> None:
        """The section: its values taken on OK."""
        before, was = su.read(self.session), self._target()
        dialog = SiteDialog(
            self.parent_widget,
            before,
            self.device,
            self.said,
            waiting=was is not None and not self._released(was),
            stopped=self.stopped,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        su.section(self.session).update(dialog.values())
        self._save_session()
        if self.state.refused is not None:  # the OK tries a refused list once more
            self.state.refused = None
            self._save_state()
        self._leave_others()  # before any question: the target left is tried no more
        after = su.read(self.session)
        asked = False  # the new stream's word asked already: "Not now" is an answer
        if dialog.new_device:
            asked = self._new_device()
        elif (
            after.sends
            and not self.held
            and su.moved(su.section(self.session), su.here())
        ):
            self.held = True  # at the OK that sets the site: asked before anything goes
            asked = self._ask_moved()
        if (after.priority, after.point) != (before.priority, before.point):
            self.write_sidecar()
        target = self._target()
        if target is not None and not self._released(target) and not asked:
            if dialog.release:
                self._release(target)
            else:
                self._ask_release(was)
        self._leave_others()
        self._drop_clears_of_current()  # before again(): never tried at it once more
        self._settle_status()
        self.uploader.again()  # a token refused is tried again at once on the OK
        self.send()

    def close(self) -> bool:
        """A send in flight waited for up to three seconds: what was not sent goes at
        the next start."""
        self._debounce.stop()
        return self.uploader.close(su.CLOSE_WAIT_S)

    # -- sending ----------------------------------------------------------------

    def send(self) -> None:
        """A snapshot of the output for the released target, when the site has not
        taken this list at this priority; the revision raised and saved first."""
        target = self._target()
        if target is None or self.held or self.stopped or self.output is None:
            return
        if not self._released(target):
            self._show(NOT_RELEASED)
            return
        priority = su.read(self.session).priority
        items = su.items_of(self.output.written)
        due = su.due(self.state, target, items, priority)
        if not due or not su.empties(self.state, target, items):
            return
        handed = (target.record(), su.digest(items), priority)
        if handed == self._handed:
            return
        self.state.revision += 1
        if not self._save_state():
            self._state_again.start()  # nothing sent while the revision is not kept
            return
        self.uploader.send(su.Snapshot(target, items, self.state.revision, priority))
        self._handed = handed

    def _answer(self, answer: su.Answer) -> None:
        """What the site said, on the window's thread: the upload's state and what the
        referee sees."""
        if answer.snapshot.clear:
            self._cleared(answer)
            return
        outcome = answer.outcome
        current = self._current()
        if current is None or answer.snapshot.target.record() != current.record():
            # A target the referee left, answered late: only the counter learns.
            if outcome is su.Outcome.SENT and answer.revision is not None:
                self.state.revision = max(self.state.revision, answer.revision)
                self._save_state()
            return
        if outcome in (su.Outcome.SENT, su.Outcome.REFUSED, su.Outcome.CONFLICT):
            self._handed = None  # answered for good: the next send is a new one
        if outcome is su.Outcome.SENT:
            su.took(self.state, answer)
            self._save_state()
            self._show(f"sent at {(self.state.sent or {}).get('at')}")
            self._send_clears(answer.snapshot.target)
        elif outcome is su.Outcome.REFUSED:
            su.refused(self.state, answer)
            self._save_state()
            self._show(f"refused: {answer.reason}")
        elif outcome is su.Outcome.CONFLICT:
            self._conflict(answer)
        elif outcome is su.Outcome.NOT_ALLOWED:
            self._show(f"waiting: {answer.reason} -- tried again every minute")
        else:
            self._show(f"waiting: {answer.reason}")

    def _conflict(self, answer: su.Answer) -> None:
        """A 409 read back: the counter caught up and the newest list sent past it; a
        second within ten minutes stops sending -- another computer writes as us."""
        if self.conflicts.another_writes(answer):
            self.stopped = self.state.stopped = True
            self._save_state()
            self.uploader.drop(lambda snapshot: snapshot.clear)
            self._show(STOPPED)
            return
        su.caught_up(self.state, answer)
        self.state.sent = None  # the site holds another list: this one goes again
        self.send()
        self.conflicts.recovering(self.state.revision)

    def _send_clears(self, current: su.Target) -> None:
        """The old streams the referee chose to empty, once the current one took its
        first snapshot: their revisions raised and saved before any goes, as every
        snapshot's; with the state not saved, none goes -- tried at the next list."""
        due = [
            old
            for old in map(su.clear_target, su.clears_due(self.state, current))
            if old.stream() not in self._clearing
        ]
        self._forget_gone_clears()
        if not due:
            return
        first = self.state.revision + 1
        self.state.revision += len(due)
        if not self._save_state():
            return
        priority = su.read(self.session).priority
        for revision, old in enumerate(due, first):
            self._clearing.add(old.stream())
            self.uploader.send(su.Snapshot(old, (), revision, priority, True))

    def _drop_clears_of_current(self) -> None:
        """A clear never empties the stream being sent to: one whose stream is the
        current one again -- the old point set back -- is dropped at once, said."""
        current = self._current()
        if current is None:
            return
        stream = current.stream()
        kept = [c for c in self.state.clear if su.clear_target(c).stream() != stream]
        if len(kept) == len(self.state.clear):
            return
        self.state.clear = kept
        self._forget_gone_clears()
        self._save_state()
        self._tell("an old stream's removal is dropped: it is the stream sent to again")

    def _clears_owed(self) -> None:
        """Old streams still to empty from before a restart go at once when the current
        target took its list already: no change of the output is waited for."""
        current = self._current()
        if current is not None and not (self.held or self.stopped):
            if su.has_taken(self.state, current):
                self._send_clears(current)

    def _cleared(self, answer: su.Answer) -> None:
        """An old stream's clear: done, or dropped -- said -- when the site will not
        take it (401, 403, 404, 409, 400, 422)."""
        snapshot, outcome = answer.snapshot, answer.outcome
        if outcome is su.Outcome.FAILED:  # tried again after its pause, a day at most
            su.clears_due(self.state, self._current())
            if self._forget_gone_clears():
                self._tell("an old stream's removal was given up after a day")
                self._save_state()
            return
        self._clearing.discard(snapshot.target.stream())
        if outcome is su.Outcome.SENT:
            su.took(self.state, answer)
            self._tell("the old stream was emptied on the site")
        else:
            su.refused(self.state, answer)  # leaves the list as a refusal would
            stream = snapshot.target.stream()
            self.uploader.drop(
                lambda kept: not kept.clear or kept.target.stream() != stream
            )
            self._tell(f"the old stream was not emptied, and is left: {answer.reason}")
        self._save_state()

    def _forget_gone_clears(self) -> bool:
        """Clears the state no longer keeps -- past a day, or the current stream
        again -- leave the uploader too; True when one did."""
        kept = {su.clear_target(c).stream() for c in self.state.clear}
        gone = self._clearing - kept
        self.uploader.drop(lambda s: not s.clear or s.target.stream() in kept)
        self._clearing &= kept
        return bool(gone)

    # -- the referee's word -----------------------------------------------------

    def _ask_release(self, old: su.Target | None = None) -> None:
        """A new target asks before anything goes to it: the site's exchange names no
        event, so the token's first characters say which. An old stream of this device
        holding its lines is offered for removal."""
        target = self._target()
        if target is None or self.held or self._released(target):
            if target is not None and not self.held:
                self.send()
            return
        # No removal of the stream asked about goes while the box waits -- the old
        # point set back; kept, it goes after Not now with the next list taken.
        asked = target.stream()
        self.uploader.drop(lambda kept: not kept.clear or kept.target.stream() != asked)
        self._clearing.discard(asked)
        lines = len(su.items_of(self.output.written)) if self.output else 0
        where = (
            "the finish line" if target.point == 0 else f"control point {target.point}"
        )
        text = (
            f"Send {target.output} ({lines} lines) to {target.url}, token "
            f"{target.token[:8]}..., {where} now?"
        )
        box = None
        if old is not None and self._holds_lines(old, target):
            sent = self.state.sent or {}
            box = (
                f"Also remove the {sent.get('count')} lines this PhotoFinish sent to "
                f"{old.url}, token {old.token[:8]}..., point {old.point}"
            )
        chosen, remove = self.ask("Send to the site", text, [YES, NO], box)
        if remove and old is not None:
            # The referee's word on the old stream stands whatever the answer: it waits
            # until the new target takes its first list, a day at most (research R2).
            self.state.clear.append(old.clear_record())
            self._save_state()
        if chosen != YES:
            self._show(NOT_RELEASED)
            return
        self._release(target)

    def _holds_lines(self, old: su.Target, new: su.Target) -> bool:
        """``old`` is another stream of this device's on the site, holding its lines."""
        sent = self.state.sent
        return (
            old.device == new.device
            and old.stream() != new.stream()
            and sent is not None
            and su.stream_of(sent) == old.stream()
            and bool(sent.get("count"))
        )

    def _release(self, target: su.Target) -> None:
        su.section(self.session)["released"] = target.record()
        self._save_session()
        self.send()

    def _released(self, target: su.Target) -> bool:
        return su.section(self.session).get("released") == target.record()

    def _current(self) -> su.Target | None:
        """The target being sent to: set, and let go by the referee."""
        target = self._target()
        return target if target is not None and self._released(target) else None

    def _leave_others(self) -> None:
        """Only the released target is sent to: what waits for one the referee left
        -- a token corrected, another point, another output -- is dropped."""
        current = self._current()
        record = None if current is None else current.record()
        self.uploader.drop(lambda kept: kept.clear or kept.target.record() == record)
        if self._handed is not None and self._handed[0] != record:
            self._handed = None

    def _place(self) -> None:
        """The computer and the folder stored at the first start without a question;
        afterwards a change of either, with the site set, is asked about."""
        site, now = su.section(self.session), su.here()
        if "device_path" not in site and "device_host" not in site:
            site.update(now)
            self._save_session()
        elif su.read(self.session).sends and su.moved(site, now):
            self.held = True

    def _ask_moved(self) -> bool:
        """The same PhotoFinish moved, or a second one copied; True when it went on to
        ask for the new stream's word."""
        chosen, _ = self.ask("Moved or copied?", MOVED, [SAME, SECOND], None)
        if chosen not in (SAME, SECOND):
            return False  # no answer: still held, asked again at the next start or OK
        if chosen == SECOND and not self._renew_device():
            return False  # still held: a copy never sends as the device it came from
        su.section(self.session).update(su.here())
        self._save_session()
        self.held = False
        self.write_sidecar()
        if chosen == SECOND:
            self._ask_release()
            self._leave_others()
            return True
        self._settle_status()  # held at the open: said now what the site holds
        self._clears_owed()
        self.send()
        return False

    def _renew_device(self) -> bool:
        """A device id of its own, written; False, said, when it cannot be."""
        try:
            self.device = su.new_device_id()
        except OSError as error:
            self._tell(
                f"no new device id: data/site_device.txt cannot be written: {error}"
            )
            return False
        self.stopped = self.state.stopped = False
        # The removals owed are the old device's streams: never sent as it from here.
        owed = len(self.state.clear)
        self.state.clear = []
        self._forget_gone_clears()
        self._save_state()
        if owed:
            self._tell("the old device's owed removals are dropped with its id")
        self.conflicts = su.Conflicts()
        return True

    def _new_device(self) -> bool:
        """Another computer writes as this one: a device id of its own, whose stream
        waits for the referee's word; True when it asked for it."""
        if not self._renew_device():
            return False
        self.write_sidecar()
        self._ask_release()
        self._leave_others()
        return True

    # -- the sidecar and the state ----------------------------------------------

    def write_sidecar(self) -> None:
        """Beside the output, with or without the site: when it is missing or names
        other values. One that cannot be written is said once and tried again two
        seconds on; the output works whatever happens to it."""
        settings = su.read(self.session)
        if (
            self.output is None
            or self.device is None
            or settings.point is None
            or self.held
        ):
            return
        try:
            su.write_sidecar(
                self.output.path, self.device, settings.priority, settings.point
            )
        except OSError as error:
            if not self._sidecar_failed:
                self._tell(f"the sidecar beside the output cannot be written: {error}")
            self._sidecar_failed = True
            self._sidecar_again.start()
            return
        self._sidecar_failed = False

    def _save_state(self) -> bool:
        try:
            su.save_state(self.state)
        except OSError as error:
            self._show(f"waiting: the upload's state cannot be saved: {error}")
            return False
        return True

    def _target(self) -> su.Target | None:
        settings = su.read(self.session)
        if not settings.sends or self.device is None or settings.point is None:
            return None
        output = str(self.session.get("output") or "")
        if not output:
            return None
        return su.Target(
            settings.url, settings.token, settings.point, self.device, output
        )

    def _settle_status(self) -> None:
        """What the line says once the target changed and nothing went yet: nothing
        with no site, the word waited for, or the list the site holds already; a
        stop, a held folder and an answer awaited keep theirs."""
        if self.stopped or self.held:
            return
        target = self._target()
        if target is None:
            self.said = ""
            self.label.hide()
        elif not self._released(target):
            self._show(NOT_RELEASED)
        elif self.output is not None:
            items = su.items_of(self.output.written)
            priority = su.read(self.session).priority
            if su.taken(self.state, target, items, priority):
                self._show(f"sent at {(self.state.sent or {}).get('at')}")
            elif (reason := su.refusal(self.state, target, items)) is not None:
                self._show(f"refused: {reason}")  # kept over a restart

    def _show(self, text: str) -> None:
        """The last answer's state: in the section, in the status bar while it is no
        "sent", said once when it changes, and in the window's log."""
        if text == self.said:
            return
        self.said = text
        self.label.setText(f"Site: {text}")
        self.label.setVisible(not text.startswith("sent"))
        self._tell(text)

    def _tell(self, text: str) -> None:
        self._say(f"Site: {text}")
        if self._log is not None:
            self._log(f"site: {text}")


def _single(parent: QObject, ms: int, then: Callable[[], None]) -> QTimer:
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.setInterval(ms)
    timer.timeout.connect(then)
    return timer
