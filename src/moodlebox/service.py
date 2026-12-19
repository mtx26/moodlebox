"""One synchronisation: Moodle read whole, then the state brought up to date; then, with
Tempo, each deadline sent as a task (``deliver``).

The state (a JSON file in the service's volume) keeps every deadline read, by its ``cmid``, as
Moodle last described it, and when the last synchronisation went through (``synced``). A read
that fails changes nothing. A deadline missing from a read is never removed: it keeps what
Moodle last said (a hidden activity, a course left). A deadline leaves the state only
``LOOKBACK`` after its due time, with the last task Tempo answered for it (``tempo``).

Tempo receives the task of a deadline only when it differs from the last one it answered (a
new deadline, moved, submitted, renamed). Tempo unavailable: the rest waits for the next pass.
A refusal (422) is logged with Tempo's reason and not sent again until the deadline changes. A
deadline already due that Tempo never had is not sent: a task for work whose time is over helps
nobody. One it had is sent when it changes, even read after its time (submitted: Tempo closes
it). Nothing is ever removed from Tempo nor marked done because it is missing from a read.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from pydantic import AwareDatetime, BaseModel

from moodlebox.moodle import Deadline
from moodlebox.tempo import RefusedError, Tempo, TempoUnavailableError, task

logger = logging.getLogger(__name__)
LOOKBACK = timedelta(days=30)
"""Deadlines read and kept: those due during the last 30 days, and to come."""


class State(BaseModel):
    deadlines: dict[int, Deadline] = {}
    synced: AwareDatetime | None = None
    """The end of the last synchronisation that went through."""
    tempo: dict[int, dict[str, Any]] = {}
    """By ``cmid``, the last task Tempo answered (accepted or refused)."""

    @classmethod
    def load(cls, path: Path) -> "State":
        return cls.model_validate_json(path.read_bytes()) if path.exists() else cls()

    def save(self, path: Path) -> None:
        """Written whole then renamed: a stop never leaves half a file."""
        draft = path.with_suffix(".tmp")
        draft.write_text(self.model_dump_json(indent=1), encoding="utf-8")
        draft.replace(path)

    def pending(self) -> list[Deadline]:
        """The deadlines not submitted, by due time."""
        return sorted((d for d in self.deadlines.values() if not d.submitted), key=lambda d: d.due)


class Moodle(Protocol):
    def deadlines(self, since: datetime) -> list[Deadline]: ...


def sync(moodle: Moodle, path: Path, now: datetime) -> None:
    """Read Moodle, then save the state (raises ``MoodleUnavailableError`` or ``MoodleError``
    without changing it)."""
    read = moodle.deadlines(now - LOOKBACK)
    state = State.load(path)
    for deadline in read:
        before = state.deadlines.get(deadline.cmid)
        if before is None:
            logger.info("new deadline: moodle:%d", deadline.cmid)
        elif before.submitted != deadline.submitted:
            change = "submitted" if deadline.submitted else "no longer submitted"
            logger.info("deadline %s: moodle:%d", change, deadline.cmid)
        elif before.due != deadline.due:
            logger.info("deadline moved: moodle:%d", deadline.cmid)
        state.deadlines[deadline.cmid] = deadline
    state.deadlines = {cmid: d for cmid, d in state.deadlines.items() if d.due >= now - LOOKBACK}
    state.tempo = {cmid: t for cmid, t in state.tempo.items() if cmid in state.deadlines}
    state.synced = now
    state.save(path)
    logger.info("synchronised: %d deadline(s), %d to submit", len(read), len(state.pending()))


@dataclass
class TempoStatus:
    """The passes to Tempo, for ``/health``."""

    synced: datetime | None = None
    """When Tempo last got every deadline that changed (a refused one included)."""
    error: str | None = None
    """The last thing that went wrong, in French (kept after a pass that went through)."""
    error_at: datetime | None = None

    def failed(self, message: str, now: datetime) -> None:
        self.error, self.error_at = message, now


def deliver(tempo: Tempo, path: Path, status: TempoStatus, now: datetime) -> None:
    """Send Tempo the task of each deadline in the state that differs from the last one it
    answered, saving after each answer; what happened goes in ``status``."""
    state = State.load(path)
    for deadline in sorted(state.deadlines.values(), key=lambda d: d.due):
        element = task(deadline)
        sent = state.tempo.get(deadline.cmid)
        if element == sent or (sent is None and deadline.due <= now):
            continue
        ref = element["external_id"]
        try:
            logger.info("Tempo: %s %s", ref, tempo.create(element))
        except RefusedError as exc:
            logger.warning("Tempo refused %s: %s", ref, exc)
            # /health is open to anyone: Tempo's reason (it may quote the title) stays in the log.
            status.failed(f"Tempo a refusé {ref} (raison dans le journal).", now)
        except TempoUnavailableError as exc:
            logger.warning("Tempo unavailable (%s): the rest waits for the next pass", exc)
            status.failed(
                f"Envoi à Tempo impossible ({exc}) : nouvel essai au prochain passage.", now
            )
            return
        state.tempo[deadline.cmid] = element
        state.save(path)
    status.synced = now
