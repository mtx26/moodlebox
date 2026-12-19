"""One synchronisation: Moodle read whole, then the state brought up to date.

The state (a JSON file in the service's volume) keeps every deadline read, by its ``cmid``, as
Moodle last described it, and when the last synchronisation went through (``synced``). A read
that fails changes nothing. A deadline missing from a read is never removed: it keeps what
Moodle last said (a hidden activity, a course left). A deadline leaves the state only
``LOOKBACK`` after its due time.
"""

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from pydantic import AwareDatetime, BaseModel

from moodlebox.moodle import Deadline

logger = logging.getLogger(__name__)
LOOKBACK = timedelta(days=30)
"""Deadlines read and kept: those due during the last 30 days, and to come."""


class State(BaseModel):
    deadlines: dict[int, Deadline] = {}
    synced: AwareDatetime | None = None
    """The end of the last synchronisation that went through."""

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
    state.synced = now
    state.save(path)
    logger.info("synchronised: %d deadline(s), %d to submit", len(read), len(state.pending()))
