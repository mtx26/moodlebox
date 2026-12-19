"""Tempo's API (``POST /v1/operations/create_event``, moodlebox's bearer token): each deadline is
a task of source ``moodle`` (Tempo 0.22.0, its ARCHITECTURE.md §2), written in place by its
external id ``moodle:<cmid>``. Without an estimate, Tempo keeps it without planning it; sent
``completed`` once submitted, it is done, even read after its time. Nothing is ever deleted (no
``delete_event``)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2

from moodlebox.ics import KIND
from moodlebox.moodle import Deadline

SOURCE = "moodle"
TITLE_LENGTH = 300
"""Tempo's longest title."""
OPEN_SINCE = datetime(2026, 1, 1, tzinfo=UTC)
"""The start of the work of an assignment, or of a quiz Moodle gives no opening date: a fixed
time in the past, since Tempo plans nothing before now anyway. Not left to Tempo (it would take
the time of sending): a task the user estimated or completed is protected, and Tempo turns any
version different from the last one it received, its start included, into a proposal."""


class TempoUnavailableError(Exception):
    """Tempo did not take the task (network, error status, unreadable answer): sent again at
    the next pass."""


class RefusedError(Exception):
    """Tempo refused the task (422) with its reason: sending it again would not help."""


def task(deadline: Deadline) -> dict[str, Any]:
    """The task Tempo receives for ``deadline``: due at its exact time (``window_end``; Tempo's
    ``deadline`` is a whole day), without an estimate, ``completed`` once submitted. Its start
    (``window_start``) comes from Moodle only, the same on every send, open or submitted: the
    quiz's opening date (else ``OPEN_SINCE``), at the latest a minute before the due time (Tempo
    refuses a work that ends before it starts)."""
    start = min(deadline.opens or OPEN_SINCE, deadline.due - timedelta(minutes=1))
    return {
        "source": SOURCE,
        "external_id": f"moodle:{deadline.cmid}",
        "kind": "task",
        "title": f"{deadline.course} : {deadline.title}"[:TITLE_LENGTH],
        "window_start": start.astimezone(UTC).isoformat(),
        "window_end": deadline.due.astimezone(UTC).isoformat(),
        "splittable": deadline.type == "assign",  # a quiz is taken in one sitting
        "notes": f"{KIND[deadline.type]} · {deadline.course}\n{deadline.url}",
        "completed": deadline.submitted,
    }


class Tempo:
    def __init__(self, http: httpx2.Client) -> None:
        """``http``: a client with Tempo's base URL and the ``Authorization`` header."""
        self._http = http

    def create(self, task: dict[str, Any]) -> str:
        """Write the task; returns Tempo's ``outcome`` (created, updated, unchanged, proposed,
        completed)."""
        try:
            response = self._http.post("/v1/operations/create_event", json=task)
        except httpx2.HTTPError as exc:
            raise TempoUnavailableError(type(exc).__name__) from exc
        if response.status_code not in (200, 422):
            raise TempoUnavailableError(f"HTTP {response.status_code}")
        try:
            answer = response.json()
            if response.status_code == 422:  # refused: {"detail": "<the reason, in French>"}
                raise RefusedError(str(answer["detail"]))
            return str(answer["result"]["outcome"])
        except (ValueError, KeyError, TypeError) as exc:  # a proxy's page, ...
            raise TempoUnavailableError("réponse illisible") from exc
