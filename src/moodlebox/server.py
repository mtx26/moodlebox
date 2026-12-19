"""moodlebox's HTTP app (port 8000), over the state of the last synchronisation:

- ``GET /health``, without a token, for the monitoring: whether the last synchronisation went
  through, recently; with Tempo, its last pass that went through and its last error;
- ``GET /calendar/<calendar token>.ics``: the feed « Remises Moodle » (``moodlebox.ics``), for
  Home Assistant's Remote Calendar; calendar apps cannot send a header, so the URL carries the
  secret, compared in constant time; a wrong one gets 404;
- ``/mcp``, only with a client's bearer token: the MCP server for Lia (the home's assistant)
  and for claude.ai through the home's MCP gate, one tool, ``moodle_deadlines``, that lists and
  searches the deadlines.
"""

import hmac
import json
import unicodedata
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp, Receive, Scope, Send

from moodlebox.ics import KIND, to_ical
from moodlebox.moodle import Deadline
from moodlebox.service import State, TempoStatus

INSTRUCTIONS = (
    "moodlebox lit les remises Moodle de la personne (devoirs et tests) : titre, cours, heure "
    "exacte de remise (délai individuel compris) et si elles sont rendues, vérifié devoir par "
    "devoir. moodle_deadlines les liste et les recherche (dates, cours, titre). moodlebox "
    "affiche des remises ; il ne planifie aucun travail."
)
CALENDAR = "/calendar/"


def _fold(text: str) -> str:
    """Without accents or case: « algebre » finds « Algèbre linéaire »."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _listed(deadline: Deadline, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "id": f"moodle:{deadline.cmid}",
        "title": deadline.title,
        "course": deadline.course,
        "type": KIND[deadline.type].lower(),
        "due": deadline.due.astimezone(tz).isoformat(),
        "submitted": deadline.submitted,
        "url": deadline.url,
    }


def build(state_file: Path, tz: ZoneInfo) -> MCPServer:
    """The MCP server over the state in ``state_file``; days are those of ``tz``."""
    server = MCPServer("moodlebox", instructions=INSTRUCTIONS)

    @server.tool()
    def moodle_deadlines(
        start: date | None = None,
        end: date | None = None,
        course: str | None = None,
        title: str | None = None,
        include_submitted: bool = False,
    ) -> dict[str, Any]:
        """Les remises Moodle (devoirs, tests) par heure de remise, non rendues par défaut.
        start, end : premier et dernier jour de remise (inclus), par défaut à partir
        d'aujourd'hui (une remise en retard a un jour passé) ; course, title : un extrait du nom
        du cours ou du titre (sans tenir compte des accents ni des majuscules) ;
        include_submitted : aussi les remises déjà rendues. synced_at : la dernière lecture de
        Moodle."""
        state = State.load(state_file)
        first = start or datetime.now(tz).date()
        found = [
            d
            for d in sorted(state.deadlines.values(), key=lambda d: d.due)
            if (include_submitted or not d.submitted)
            and d.due.astimezone(tz).date() >= first
            and (end is None or d.due.astimezone(tz).date() <= end)
            and (course is None or _fold(course) in _fold(d.course))
            and (title is None or _fold(title) in _fold(d.title))
        ]
        synced = state.synced.astimezone(tz).isoformat() if state.synced else None
        return {"deadlines": [_listed(d, tz) for d in found], "synced_at": synced}

    return server


@dataclass
class Health:
    """The outcome of the last synchronisation, for ``GET /health``."""

    failure: str | None = None
    """What kept the last synchronisation from going through, in French; None: it went
    through."""
    finished: datetime = field(default_factory=lambda: datetime.now(UTC))
    """When the last synchronisation ended (the start of the process before the first one)."""
    tempo: TempoStatus | None = None
    """The passes to Tempo; None: no Tempo token, nothing is sent."""

    def problem(self, every: timedelta) -> str | None:
        if datetime.now(UTC) - self.finished > 2 * every:
            minutes = int(2 * every.total_seconds() // 60)
            return f"Aucune synchronisation terminée depuis plus de {minutes} minutes."
        return self.failure


def app(
    server: MCPServer,
    state_file: Path,
    calendar_token: str,
    tokens: Mapping[str, str],
    health: Health,
    every: timedelta,
) -> ASGIApp:
    """The HTTP app: ``/health`` for anyone (200, or 503 with the problem), the feed for its
    URL's token, ``/mcp`` only for a client's bearer token (``tokens``: client -> its non-empty
    token; none: nothing)."""
    inner = server.streamable_http_app(host="0.0.0.0")  # noqa: S104 - in the stack's network

    async def respond(send: Send, status: int, body: bytes = b"", kind: bytes = b"") -> None:
        headers = [(b"content-type", kind), (b"cache-control", b"no-store")] if body else []
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def routed(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await inner(scope, receive, send)
            return
        path: str = scope["path"]
        if path == "/health":
            problem = health.problem(every)
            tempo = None if health.tempo is None else asdict(health.tempo)
            body = json.dumps(
                {
                    "status": "ok" if problem is None else "error",
                    "problem": problem,
                    "tempo": tempo,
                },
                default=datetime.isoformat,
            )
            await respond(send, 200 if problem is None else 503, body.encode(), b"application/json")
            return
        if path.startswith(CALENDAR) and path.endswith(".ics"):
            presented = path.removeprefix(CALENDAR).removesuffix(".ics").encode()
            if not hmac.compare_digest(presented, calendar_token.encode()):
                await respond(send, 404)
                return
            feed = to_ical(State.load(state_file).pending(), datetime.now(UTC))
            await respond(send, 200, feed, b"text/calendar; charset=utf-8")
            return
        given = dict(scope["headers"]).get(b"authorization", b"")
        if not any(hmac.compare_digest(given, f"Bearer {t}".encode()) for t in tokens.values()):
            await respond(send, 401)
        else:
            await inner(scope, receive, send)

    return routed
