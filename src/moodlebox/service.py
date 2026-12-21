"""One synchronisation: Moodle read whole, then the state brought up to date; then, with Home
Assistant, its to-do list « Remises Moodle » brought in line with the state (``deliver``).

The state (a JSON file in the service's volume) keeps every deadline read, by its ``cmid``, as
Moodle last described it, and when the last synchronisation went through (``synced``). A read
that fails changes nothing. A deadline missing from a read is never removed: it keeps what
Moodle last said (a hidden activity, a course left). A deadline leaves the state only
``lookback`` after its due time.

The list is kept by Moodle. Each pass adds the item of a deadline the list lacks, rewrites one
that differs (moved, renamed, submitted, reopened, or changed by hand), and removes the extra
items of a deadline and those of deadlines that left the state. A deadline already due that the
list lacks is added only with ``overdue`` and if it is not submitted. The person's own
items, without a Moodle link, are never touched. Home Assistant unavailable: the rest waits for
the next pass.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel

from moodlebox.homeassistant import HomeAssistant, HomeAssistantUnavailableError
from moodlebox.moodle import Deadline

logger = logging.getLogger(__name__)
LOOKBACK = timedelta(days=30)
"""Deadlines read and kept by default: those due during the last 30 days, and to come."""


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


def sync(moodle: Moodle, path: Path, now: datetime, lookback: timedelta = LOOKBACK) -> None:
    """Read Moodle, then save the state (raises ``MoodleUnavailableError`` or ``MoodleError``
    without changing it); a deadline due over ``lookback`` ago is neither read nor kept."""
    read = moodle.deadlines(now - lookback)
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
    state.deadlines = {cmid: d for cmid, d in state.deadlines.items() if d.due >= now - lookback}
    state.synced = now
    state.save(path)
    logger.info("synchronised: %d deadline(s), %d to submit", len(read), len(state.pending()))


@dataclass
class ListStatus:
    """The passes to the Home Assistant list, for ``/health``."""

    synced: datetime | None = None
    """When the list last matched the state."""
    error: str | None = None
    """The last thing that went wrong, in French (kept after a pass that went through)."""
    error_at: datetime | None = None

    def failed(self, message: str, now: datetime) -> None:
        self.error, self.error_at = message, now


def deliver(
    ha: HomeAssistant,
    path: Path,
    status: ListStatus,
    now: datetime,
    tz: ZoneInfo,
    overdue: bool = False,
) -> None:
    """Bring the list in line with the state, due times in ``tz``; what happened goes in
    ``status``. ``overdue``: also add the deadlines already due and not submitted."""
    deadlines = {d.url: d for d in sorted(State.load(path).deadlines.values(), key=lambda d: d.due)}
    try:
        listed = ha.items()
        links = {found.link() for found in listed.values()}
        new = [
            d
            for url, d in deadlines.items()
            if url not in links and (d.due > now or (overdue and not d.submitted))
        ]
        for deadline in new:
            ha.add(ha.item(deadline, tz))
            logger.info("list: moodle:%d added", deadline.cmid)
        if new:
            listed = ha.items()  # their uids, and a status add_item does not set
        kept: set[str] = set()
        removed: dict[str, str] = {}
        for uid, found in listed.items():
            link = found.link()
            if link is None:  # the person's own
                continue
            if link not in deadlines or link in kept:  # gone from the state, or a duplicate
                removed[uid] = link
                continue
            kept.add(link)
            wanted = ha.item(deadlines[link], tz)
            if found != wanted:
                ha.update(uid, wanted)
                logger.info("list: moodle:%d updated", deadlines[link].cmid)
        if removed:
            ha.remove(list(removed))
            for link in removed.values():
                logger.info("list: moodle:%s removed", link.rsplit("=", 1)[1])
    except HomeAssistantUnavailableError as exc:
        logger.warning("Home Assistant unavailable (%s): the rest waits for the next pass", exc)
        status.failed(
            f"Écriture dans la liste Home Assistant impossible ({exc}) : "
            "nouvel essai au prochain passage.",
            now,
        )
        return
    status.synced = now
