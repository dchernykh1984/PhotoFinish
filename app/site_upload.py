"""Sending the output to the site, and the sidecar beside it (specs/015-site-upload).

The referee's crossings go to the site as the stream of a device of PhotoFinish's own,
in the timing programs' exchange (cycling-site specs/447-online-judge/contracts/
timing-streams.md): the whole list with a revision that only grows, so the site keeps
the newest once and a repeat or a late arrival changes nothing. Beside the output, the
sidecar every timing program writes names the device, its priority and its point
(FinishProtocolGeneratorPython specs/002-source-priorities/contracts/local-sources.md),
so a meeting run from files has priorities too.

Nothing here reads or writes the output file: the window hands over the bytes it wrote.
The uploader's thread only sends and hands each answer back; the window keeps the
settings, the upload's state and the questions. Qt-free (constitution VII).
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

import certifi

from app import files, paths
from app.lines import decoded_lines

PRIORITY_DEFAULT = 50  # as in every timing program
PRIORITY_RANGE = range(1, 100)  # a smaller number the more trusted
POINT_RANGE = range(10_001)  # 0 the finish line, n a control point: the site's range
DEBOUNCE_MS = 400  # a burst of changes is one upload
CONNECT_S = 10.0
ANSWER_S = 20.0
PAUSES_S = (2.0, 5.0, 10.0, 20.0)  # after a failure, one after another; then EVERY_S
EVERY_S = 30.0
NOT_ALLOWED_S = 60.0  # 401, 403, 404: a token, an event not open to it yet
SECOND_CONFLICT_S = 600.0  # a second 409 this soon: another computer writes as us
CLEAR_FOR_S = 86_400.0  # an old stream's removal is tried for a day at most
CLOSE_WAIT_S = 3.0  # what closing waits for a send in flight
SIDECAR_AGAIN_MS = 2000  # a sidecar that cannot be written, tried again
STATE_AGAIN_MS = 30_000  # an upload's state that cannot be saved, tried again
_DEVICE = re.compile(r"photofinish-[0-9a-f]{12}")


# -- the settings -------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """The site section as the session holds it, read for use (research R1)."""

    url: str = ""
    token: str = ""
    point: int | None = 0  # None: stored outside 0-10000 -- nothing sent, no sidecar
    priority: int = PRIORITY_DEFAULT
    notes: tuple[str, ...] = ()  # why a stored value was read otherwise, for the log

    @property
    def sends(self) -> bool:
        """The address, the token and the point all set: the site can be sent to."""
        return url_ok(self.url) and bool(self.token) and self.point is not None


def section(session: dict[str, Any]) -> dict[str, Any]:
    """The session's ``site`` object, made empty when it has none."""
    site = session.get("site")
    if not isinstance(site, dict):
        site = {}
        session["site"] = site
    return site


def read(session: dict[str, Any]) -> Settings:
    """The section's values; a stored point outside 0-10000 reads as not set, a stored
    priority outside 1-99 as 50, each with a note (the chronometers' rule)."""
    site = section(session)
    notes = []
    point = _whole(site.get("point", 0))
    if point not in POINT_RANGE:
        notes.append(f"the stored point {site.get('point')!r} is not 0-10000: not set")
        point = None
    stored = _whole(site.get("priority", PRIORITY_DEFAULT))
    priority = stored if stored in PRIORITY_RANGE and stored is not None else 0
    if not priority:
        said = site.get("priority")
        notes.append(f"the stored priority {said!r} is not 1-99: read as 50")
        priority = PRIORITY_DEFAULT
    url = str(site.get("url") or "").strip()
    token = str(site.get("token") or "").strip()
    return Settings(url, token, point, priority, tuple(notes))


def url_ok(url: str) -> bool:
    """``http://`` or ``https://`` with a host, in Latin letters -- as the request is
    written: nothing else is ever sent to."""
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises on a port that is no number
    except ValueError:
        return False
    return url.isascii() and parts.scheme in ("http", "https") and bool(parts.hostname)


def _whole(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


# -- the device and the computer ----------------------------------------------


def device_path() -> Path:
    return paths.app_path("data", "site_device.txt")


def device_id() -> str:
    """This PhotoFinish's device id (FR-008), kept in ``data/site_device.txt``: made at
    random the first time -- never typed, never the chronometer's -- and written then.
    It moves with the folder, and a session set aside as broken keeps it. Raises
    OSError when the file cannot be read or written."""
    try:
        kept = files.read_bytes(device_path()).decode("ascii", "replace").strip()
    except FileNotFoundError:
        kept = ""
    return kept if _DEVICE.fullmatch(kept) else new_device_id()


def new_device_id() -> str:
    """A new id, written at once: a second PhotoFinish copied from this one, or the
    referee's word after another computer wrote as this device."""
    made = f"photofinish-{secrets.token_hex(6)}"
    files.write_in_one_step(device_path(), f"{made}\n".encode("ascii"))
    return made


def here() -> dict[str, str | None]:
    """Where this copy runs: the computer's own id and the folder's path."""
    return {
        "device_host": computer_id(),
        "device_path": str(paths.base_dir().resolve()),
    }


def moved(site: dict[str, Any], now: dict[str, str | None]) -> bool:
    """The folder runs on another computer, or in another place, than it last did."""
    return any(site.get(key) != value for key, value in now.items())


def computer_id() -> str | None:
    """The computer's own id -- Windows' MachineGuid, the Mac's IOPlatformUUID, Linux's
    machine-id -- not its network name, which a Mac changes with the network; None
    when it cannot be read."""
    try:
        if sys.platform == "win32":
            import winreg

            name = r"SOFTWARE\Microsoft\Cryptography"
            access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, name, 0, access) as key:
                return str(winreg.QueryValueEx(key, "MachineGuid")[0]) or None
        if sys.platform == "darwin":
            found = subprocess.run(
                ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            ).stdout
            match = re.search(r'"IOPlatformUUID" = "([^"]+)"', found)
            return match.group(1) if match else None
        for name in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            with contextlib.suppress(OSError):
                return Path(name).read_text(encoding="ascii").strip() or None
    except OSError, ValueError, subprocess.SubprocessError:
        return None
    return None


# -- targets and snapshots ----------------------------------------------------


def token_key(token: str) -> str:
    """The token read as the UUID it is: case, hyphens and braces aside."""
    return token.strip().strip("{}").replace("-", "").lower()


def token_digest(token: str) -> str:
    """What the session and the upload's state keep of a token: never the token."""
    return hashlib.sha256(token_key(token).encode()).hexdigest()


def address_key(url: str) -> str:
    """The site as one stream is told from another: its scheme, ``www.`` and a
    trailing ``/`` aside."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    return f"{host}{port}{parts.path.rstrip('/')}"


@dataclass(frozen=True)
class Target:
    """Where a snapshot goes: the address, the token, the point, the device id and the
    output's path together, as the chronometer's target names its file (research R2)."""

    url: str
    token: str
    point: int
    device: str
    output: str

    def record(self) -> dict[str, Any]:
        """As ``site.released`` and the upload's state keep it: the token's digest."""
        return {
            "address": self.url,
            "token": token_digest(self.token),
            "point": self.point,
            "device": self.device,
            "output": self.output,
        }

    def stream(self) -> tuple[str, str, int, str]:
        """The site's stream it writes; the output's path does not count."""
        return stream_of(self.record())

    def clear_record(self) -> dict[str, Any]:
        """An old stream to empty, as the upload's state keeps it until it is: its
        token itself, which the clear is sent with (data-model.md)."""
        return {
            "address": self.url,
            "token": self.token,
            "point": self.point,
            "device": self.device,
            "since": time.time(),
        }


def clear_target(kept: dict[str, Any]) -> Target:
    """The old stream a clear empties."""
    return Target(
        str(kept.get("address") or ""),
        str(kept.get("token") or ""),
        int(kept.get("point") or 0),
        str(kept.get("device") or ""),
        "",
    )


def stream_of(record: dict[str, Any]) -> tuple[str, str, int, str]:
    """A kept target's stream: its address normalized, its token's digest, its point
    and its device."""
    return (
        address_key(str(record.get("address") or "")),
        str(record.get("token") or ""),
        int(record.get("point") or 0),
        str(record.get("device") or ""),
    )


def items_of(written: bytes) -> tuple[str, ...]:
    """The lines of the output as PhotoFinish wrote them, decoded line by line as the
    program reads files: what the site gets, never another program's version."""
    return tuple(text for text, _ in decoded_lines(written))


def digest(items: Iterable[str]) -> str:
    return hashlib.sha256(
        json.dumps(list(items), ensure_ascii=False).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Snapshot:
    """The whole output for a target, with its revision and the priority it carries;
    ``clear`` an old stream emptied on the referee's word."""

    target: Target
    items: tuple[str, ...]
    revision: int
    priority: int
    clear: bool = False

    @property
    def digest(self) -> str:
        return digest(self.items)


def endpoint(target: Target) -> str:
    path = "finish-times" if target.point == 0 else "remote-points"
    return f"{target.url.rstrip('/')}/api/v1/{path}/"


def body(snapshot: Snapshot) -> dict[str, Any]:
    """The timing programs' exchange: the whole list, the device, the revision and the
    priority; a control point's number besides."""
    target = snapshot.target
    sent: dict[str, Any] = {
        "competition_token": target.token,
        "device_id": target.device,
        "items": list(snapshot.items),
        "client_revision": snapshot.revision,
        "priority": snapshot.priority,
    }
    if target.point:
        sent["point_number"] = target.point
    return sent


# -- the sidecar --------------------------------------------------------------


def side_file(output: Path, kind: str) -> Path:
    """``finish.txt`` -> ``finish.<kind>.txt``, as the chronometers name theirs: only a
    ``.txt`` ending dropped -- ``finish.day1`` keeps its name -- and a name with no
    ending keeping an empty one, so ``finish`` and ``finish.txt`` stay apart."""
    name = output.name
    if name.lower().endswith(".txt"):
        name = name[:-4]
    elif not output.suffix:
        name += "."
    return output.with_name(f"{name}.{kind}.txt")


def sidecar_text(device: str, priority: int, point: int) -> str:
    """The protocol generator's format; the device id holds no ``#`` nor line break."""
    return f"device_id={device}\npriority={priority}\nstream=crossings\npoint={point}\n"


def write_sidecar(output: Path, device: str, priority: int, point: int) -> bool:
    """The sidecar beside ``output`` in one step, when it is missing or names other
    values; True when it was written. Raises OSError when it cannot be."""
    path = side_file(output, "source")
    text = sidecar_text(device, priority, point).encode("ascii")
    with contextlib.suppress(OSError):
        if files.read_bytes(path) == text:
            return False
    files.write_in_one_step(path, text)
    return True


# -- the upload's state -------------------------------------------------------


@dataclass
class State:
    """The upload's state, ``data/site_state.json`` (data-model.md): written in one step
    on the window's thread, apart from the session the recorders read."""

    revision: int = 0
    sent: dict[str, Any] | None = None  # the last snapshot the site took
    refused: dict[str, Any] | None = None  # the last it refused with 400 or 422
    clear: list[dict[str, Any]] = field(default_factory=list)  # old streams to empty
    emptied: dict[str, Any] | None = None  # a change left the output with no line
    stopped: bool = False  # another computer writes as this device: kept over a start


def state_path() -> Path:
    return paths.app_path("data", "site_state.json")


def load_state() -> tuple[State, str | None]:
    """The state kept, and a note when it could not be read: then it is moved aside as
    a broken session is, and the upload starts from nothing -- the revision comes back
    by a 409's read-back. Raises OSError when the file cannot be read or moved."""
    path = state_path()
    try:
        kept = json.loads(files.read_bytes(path).decode("utf-8"))
        return _state(kept), None
    except FileNotFoundError:
        return State(), None
    except ValueError, KeyError, TypeError:
        aside = path.with_name(f"{path.name}.broken-{int(time.time() * 1000)}")
        files.replace(path, aside)
        note = f"the upload's state could not be read: kept as {aside.name}, begun anew"
        return State(), note


def _state(kept: Any) -> State:
    revision = kept["revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("no revision")
    found = State(revision)
    for name in ("sent", "refused", "emptied"):
        value = kept.get(name)
        if value is not None and not isinstance(value, dict):
            raise TypeError(name)
        if value and value.get("output"):  # an older version kept its path whole
            value["output"] = paths.portable_path(str(value["output"]))
        setattr(found, name, value)
    clear = kept.get("clear") or []
    if not isinstance(clear, list) or not all(isinstance(c, dict) for c in clear):
        raise TypeError("clear")
    found.clear = clear
    found.stopped = kept.get("stopped") is True
    return found


def save_state(state: State) -> None:
    """In one step; raises OSError when it cannot be written."""
    text = json.dumps(asdict(state), indent=2, ensure_ascii=False) + "\n"
    files.write_in_one_step(state_path(), text.encode("utf-8"))


# -- the exchange -------------------------------------------------------------


class Outcome(Enum):
    SENT = "sent"
    CONFLICT = "conflict"  # 409: the site's revision read back
    REFUSED = "refused"  # 400, 422: not sent again until a change
    NOT_ALLOWED = "not allowed"  # 401, 403, 404: again every minute
    FAILED = "failed"  # anything else: again after a pause


@dataclass(frozen=True)
class Answer:
    """What the site said to a snapshot; ``revision`` the site's ``client_revision``
    when it took it, or what it holds for this device after a 409."""

    snapshot: Snapshot
    outcome: Outcome
    reason: str = ""  # never the token, nor the address that carries it
    revision: int | None = None
    reading: bool = False  # a 409 whose revision is still to be read back


class Transport(Protocol):
    def request(
        self, method: str, url: str, sent: dict[str, Any] | None = None
    ) -> tuple[int, bytes]: ...


class Http:
    """The site over HTTP or HTTPS: no redirect followed, certifi's certificates -- a
    frozen build may not find the system's -- 10 s to connect, 20 s for each read of
    the answer."""

    def __init__(self) -> None:
        self._context = ssl.create_default_context(cafile=certifi.where())

    def request(
        self, method: str, url: str, sent: dict[str, Any] | None = None
    ) -> tuple[int, bytes]:
        parts = urlsplit(url)
        connection: http.client.HTTPConnection
        if parts.scheme == "https":
            connection = http.client.HTTPSConnection(
                parts.hostname or "",
                parts.port,
                timeout=CONNECT_S,
                context=self._context,
            )
        else:
            connection = http.client.HTTPConnection(
                parts.hostname or "", parts.port, timeout=CONNECT_S
            )
        try:
            # shortcut: the name lookup inside connect has no time limit of its own in
            # the standard library; a lookup that hangs is waited out.
            connection.connect()
            if connection.sock is not None:
                connection.sock.settimeout(ANSWER_S)
            where = parts.path + (f"?{parts.query}" if parts.query else "")
            data = None if sent is None else json.dumps(sent).encode("utf-8")
            headers = {"Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            connection.request(method, where or "/", body=data, headers=headers)
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()


def post(transport: Transport, snapshot: Snapshot) -> Answer:
    """The snapshot sent and the answer read: what each code means (research R2). A
    409 to the current target says its revision is to be read back."""
    try:
        status, raw = transport.request(
            "POST", endpoint(snapshot.target), body(snapshot)
        )
    except (OSError, http.client.HTTPException, ValueError) as error:
        return Answer(snapshot, Outcome.FAILED, _plain(error, snapshot))
    if 200 <= status < 300:
        took = _json(raw)
        revision = took.get("client_revision") if isinstance(took, dict) else None
        if isinstance(revision, int) and {"device_id", "count"} <= took.keys():
            return Answer(snapshot, Outcome.SENT, revision=revision)
        return Answer(
            snapshot, Outcome.FAILED, "the address answers with something else"
        )
    if status == 409:
        held = "the site holds a newer revision or another list at this one"
        return Answer(snapshot, Outcome.CONFLICT, held, reading=not snapshot.clear)
    said = _detail(raw)
    if status in (400, 422):
        return Answer(snapshot, Outcome.REFUSED, said or f"HTTP {status}")
    if status in (401, 403, 404):
        return Answer(snapshot, Outcome.NOT_ALLOWED, said or f"HTTP {status}")
    if 300 <= status < 400:
        return Answer(snapshot, Outcome.FAILED, f"HTTP {status}: the address redirects")
    return Answer(snapshot, Outcome.FAILED, f"HTTP {status}")


def read_back(transport: Transport, snapshot: Snapshot) -> Answer:
    """After a 409: the revision the site holds for this device, from its stream, as
    the site's exchange offers for a lost counter. One that cannot be read is a failure
    like any other, and nothing is sent at the old revision meanwhile."""
    target = snapshot.target
    url = f"{endpoint(target)}?competition_token={quote(target.token, safe='')}"
    try:
        status, raw = transport.request("GET", url)
    except (OSError, http.client.HTTPException, ValueError) as error:
        reason = f"the site's revision cannot be read: {_plain(error, snapshot)}"
        return Answer(snapshot, Outcome.FAILED, reason, reading=True)
    held = _held(_json(raw), target) if status == 200 else None
    if held is None:
        reason = f"the site's revision cannot be read: HTTP {status}"
        return Answer(snapshot, Outcome.FAILED, reason, reading=True)
    return Answer(snapshot, Outcome.CONFLICT, "the site held a newer revision", held)


def _held(stream: Any, target: Target) -> int | None:
    """The revision the stream holds for the target's device, 0 for none; None when the
    answer is not the site's."""
    if not isinstance(stream, dict):
        return None
    devices: Any = stream.get("devices")
    if target.point:
        points = stream.get("points")
        if not isinstance(points, list):
            return None
        at = [
            p
            for p in points
            if isinstance(p, dict) and p.get("point_number") == target.point
        ]
        devices = at[0].get("devices") if at else []
    if not isinstance(devices, list):
        return None
    for device in devices:
        if isinstance(device, dict) and device.get("device_id") == target.device:
            revision = device.get("client_revision")
            return revision if isinstance(revision, int) else None
    return 0


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return None


def _detail(raw: bytes) -> str:
    """The site's own words for a refusal, when it gave any."""
    said = _json(raw)
    detail = said.get("detail") if isinstance(said, dict) else None
    if isinstance(detail, str):
        return detail[:300]
    return json.dumps(detail)[:300] if detail else ""


def _plain(error: BaseException, snapshot: Snapshot) -> str:
    """An error said without the token, whatever the error carries."""
    said = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
    token = snapshot.target.token
    return said.replace(token, "<token>") if token else said


# -- the uploader -------------------------------------------------------------


@dataclass
class _Job:
    snapshot: Snapshot
    due: float
    tries: int = 0
    reading: bool = False  # after a 409: the revision is read back, nothing re-sent


def pause_after(tries: int) -> float:
    """The pause before the next try, after ``tries`` failures in a row."""
    return PAUSES_S[tries - 1] if tries <= len(PAUSES_S) else EVERY_S


class Uploader:
    """Sends on a thread of its own, one snapshot at a time: the newest of each stream,
    tried at once, and again after a pause while it fails. Each answer is handed to
    ``on_answer`` from that thread; the window passes it on to its own by a signal.
    The thread is a daemon: closing waits for a send in flight up to CLOSE_WAIT_S."""

    def __init__(
        self,
        on_answer: Callable[[Answer], None],
        transport: Transport | None = None,
    ) -> None:
        self._on_answer = on_answer
        self._transport = transport if transport is not None else Http()
        self._lock = threading.Condition()
        self._jobs: dict[tuple[Any, ...], _Job] = {}
        self._busy: _Job | None = None
        self._closing = False
        self._thread = threading.Thread(
            target=self._run, name="site-upload", daemon=True
        )
        self._thread.start()

    def send(self, snapshot: Snapshot) -> None:
        """The newest snapshot of its stream, tried at once: one waiting for that
        stream goes, its pauses with it."""
        with self._lock:
            self._jobs[_key(snapshot)] = _Job(snapshot, time.monotonic())
            self._lock.notify_all()

    def drop(self, keep: Callable[[Snapshot], bool]) -> None:
        """The waiting snapshots ``keep`` refuses go: a target no longer released, a
        clear dropped."""
        with self._lock:
            for key in [k for k, job in self._jobs.items() if not keep(job.snapshot)]:
                del self._jobs[key]

    def again(self) -> None:
        """Every waiting snapshot tried at once: the section's OK, the network back."""
        with self._lock:
            now = time.monotonic()
            for job in self._jobs.values():
                job.due = now
            self._lock.notify_all()

    def waiting(self) -> bool:
        """A snapshot not through yet: waiting, or in flight."""
        with self._lock:
            return bool(self._jobs) or self._busy is not None

    def close(self, wait_s: float = CLOSE_WAIT_S) -> bool:
        """No try more; a send in flight waited for up to ``wait_s``. True when none is
        left in flight: what was not sent goes at the next start."""
        deadline = time.monotonic() + wait_s
        with self._lock:
            self._closing = True
            self._lock.notify_all()
            while self._busy is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._lock.wait(left)
        return True

    def _run(self) -> None:
        while True:
            with self._lock:
                job = self._next()
                if job is None:
                    return
                self._busy = job
            answer = self._try(job)
            with self._lock:
                self._busy = None
                self._after(job, answer)
                self._lock.notify_all()
            self._on_answer(answer)

    def _try(self, job: _Job) -> Answer:
        """One try: the snapshot sent, a 409 read back in the same try; whatever goes
        wrong is a failure tried again after its pause, never the thread's end."""
        try:
            if job.reading:
                return read_back(self._transport, job.snapshot)
            answer = post(self._transport, job.snapshot)
            if answer.reading:
                answer = read_back(self._transport, job.snapshot)
        except Exception as error:  # the thread outlives any try
            return Answer(job.snapshot, Outcome.FAILED, _plain(error, job.snapshot))
        return answer

    def _next(self) -> _Job | None:
        """The job due first, waited for; None once closing."""
        while not self._closing:
            job = min(self._jobs.values(), key=lambda j: j.due, default=None)
            if job is None:
                self._lock.wait()
                continue
            left = job.due - time.monotonic()
            if left <= 0:
                return job
            self._lock.wait(left)
        return None

    def _after(self, job: _Job, answer: Answer) -> None:
        """The job kept for its next try, or gone; a newer snapshot of its stream sent
        meanwhile is left as it is."""
        key = _key(job.snapshot)
        if self._jobs.get(key) is not job:
            return
        now = time.monotonic()
        if answer.outcome is Outcome.FAILED:
            job.tries += 1
            job.due, job.reading = now + pause_after(job.tries), answer.reading
        elif answer.outcome is Outcome.NOT_ALLOWED:
            job.tries, job.due = 0, now + NOT_ALLOWED_S
        else:  # sent, refused, or a 409 the window recovers from: it sends anew
            del self._jobs[key]


def _key(snapshot: Snapshot) -> tuple[Any, ...]:
    return (*snapshot.target.stream(), snapshot.clear)


# -- what each answer changes in the upload's state ---------------------------


def took(state: State, answer: Answer) -> None:
    """A snapshot the site took: kept as ``sent``; the revision never below the site's;
    an emptied list of that target sent; a refusal of that target past."""
    snapshot = answer.snapshot
    if answer.revision is not None:
        state.revision = max(state.revision, answer.revision)
    if snapshot.clear:
        state.clear = [c for c in state.clear if not _clears(c, snapshot)]
        return
    record = snapshot.target.record()
    state.sent = {
        "digest": snapshot.digest,
        "count": len(snapshot.items),
        "priority": snapshot.priority,
        "at": time.strftime("%H:%M:%S"),  # what the line says of it, over a restart too
        **record,
    }
    if state.emptied is not None and _same_target(state.emptied, record):
        state.emptied = None
    if state.refused is not None and _same_target(state.refused, record):
        state.refused = None


def refused(state: State, answer: Answer) -> None:
    """A snapshot the site refused with 400 or 422: not sent again until a change."""
    snapshot = answer.snapshot
    if snapshot.clear:
        state.clear = [c for c in state.clear if not _clears(c, snapshot)]
        return
    state.refused = {
        "digest": snapshot.digest,
        "reason": answer.reason,  # said again over a restart, while it holds
        **snapshot.target.record(),
    }


def refusal(state: State, target: Target, items: tuple[str, ...]) -> str | None:
    """Why the site refused ``items`` for ``target``, when it did; None when not."""
    held = state.refused
    if (
        held is not None
        and _same_target(held, target.record())
        and held.get("digest") == digest(items)
    ):
        return str(held.get("reason") or "")
    return None


def caught_up(state: State, answer: Answer) -> None:
    """After a 409 read back: the counter at the larger of its own and the site's, so
    the next snapshot, raised as every one is, goes past both."""
    state.revision = max(state.revision, answer.revision or 0)


@dataclass
class Conflicts:
    """A second 409 within ten minutes, for a snapshot sent at or above the revision
    the first recovered to, means another computer writes as this device."""

    revision: int | None = None
    at: float = 0.0

    def recovering(self, revision: int) -> None:
        self.revision, self.at = revision, time.monotonic()

    def another_writes(self, answer: Answer) -> bool:
        return (
            self.revision is not None
            and answer.snapshot.revision >= self.revision
            and time.monotonic() - self.at <= SECOND_CONFLICT_S
        )


def clears_due(state: State, current: Target | None) -> list[dict[str, Any]]:
    """The old streams to empty now that the current target took a snapshot: those
    past a day, or whose stream is the current one again, dropped first -- a clear
    never empties the stream being sent to. With no current target, the day alone."""
    now = time.time()
    stream = None if current is None else current.stream()
    state.clear = [
        c
        for c in state.clear
        if now - float(c.get("since") or 0) <= CLEAR_FOR_S
        and clear_target(c).stream() != stream
    ]
    return list(state.clear)


def has_taken(state: State, target: Target) -> bool:
    """The site took a list for ``target``: the old streams the referee chose to
    empty may go."""
    return state.sent is not None and _same_target(state.sent, target.record())


def taken(state: State, target: Target, items: tuple[str, ...], priority: int) -> bool:
    """The site took ``items`` for ``target`` at this priority: it holds them."""
    sent = state.sent
    return (
        sent is not None
        and _same_target(sent, target.record())
        and sent.get("digest") == digest(items)
        and sent.get("priority") == priority
    )


def due(state: State, target: Target, items: tuple[str, ...], priority: int) -> bool:
    """A snapshot of ``items`` is to be made for ``target``: the site did not take
    this list at this priority, and did not refuse it."""
    if taken(state, target, items, priority):
        return False
    return refusal(state, target, items) is None


def empties(state: State, target: Target, items: tuple[str, ...]) -> bool:
    """An empty list goes only after a change that left the output with no line --
    kept as ``emptied`` until the site takes it -- never for one opened empty."""
    if items:
        return True
    held = state.emptied
    return held is not None and _same_target(held, target.record())


def _same_target(kept: dict[str, Any], record: dict[str, Any]) -> bool:
    return all(kept.get(key) == value for key, value in record.items())


def _clears(kept: dict[str, Any], snapshot: Snapshot) -> bool:
    return clear_target(kept).stream() == snapshot.target.stream()
