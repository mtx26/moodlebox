"""moodlebox's HTTP app (port 8000):

- ``GET /health``, without a token, for the monitoring: whether the last synchronisation went
  through, recently; with Home Assistant, its list's last pass that went through and its last
  error;
- ``/mcp``, only with a client's bearer token: the MCP server. ``moodle_deadlines`` lists and
  searches the deadlines of the last synchronisation; the other tools read Moodle when they are
  called. Every client has the same tools; ``moodle_submit_assignment`` only when
  ``MOODLEBOX_ALLOW_SUBMIT`` is set.
"""

import hmac
import json
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.types import ASGIApp, Receive, Scope, Send

from moodlebox.language import texts
from moodlebox.moodle import RECENT, Deadline, Moodle, MoodleError, MoodleUnavailableError
from moodlebox.service import ListStatus, State

READ = ToolAnnotations(read_only_hint=True)
Limit = Annotated[int, Field(ge=1)]


def _fold(text: str) -> str:
    """Without accents or case: « algebre » finds « Algèbre linéaire »."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _listed(deadline: Deadline, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "id": f"moodle:{deadline.cmid}",
        "title": deadline.title,
        "course": deadline.course,
        "type": texts().kinds[deadline.type].lower(),
        "due": deadline.due.astimezone(tz).isoformat(),
        "submitted": deadline.submitted,
        "url": deadline.url,
    }


@contextmanager
def _told() -> Iterator[None]:
    """Moodle's refusal (with its code), its absence, or a request moodlebox refuses
    (``ValueError``): a tool error the model reads, without traceback nor request (no URL, no
    token)."""
    try:
        yield
    except MoodleError as exc:
        raise ToolError(texts().refused.format(error=exc)) from None
    except MoodleUnavailableError as exc:
        raise ToolError(texts().unavailable.format(reason=exc)) from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


def build(state_file: Path, tz: ZoneInfo, moodle: Moodle, allow_submit: bool = False) -> MCPServer:
    """The MCP server over the state in ``state_file`` and ``moodle``; days and times are those
    of ``tz``. ``allow_submit``: also offer ``moodle_submit_assignment``. Its texts are in the
    language set at startup."""
    t = texts()
    kinds = ", ".join(t.kinds[kind].lower() for kind in moodle.types)
    server = MCPServer("moodlebox", instructions=t.instructions.format(kinds=kinds))
    described = {name: text.format(kinds=kinds) for name, text in t.tools.items()}

    def due(cmid: int) -> str | None:
        """The user's due time as the deadlines hold it; None if they do not hold ``cmid``."""
        deadline = State.load(state_file).deadlines.get(cmid)
        return deadline.due.astimezone(tz).isoformat() if deadline else None

    @server.tool(annotations=READ, description=described["moodle_deadlines"])
    def moodle_deadlines(
        start: date | None = None,
        end: date | None = None,
        course: str | None = None,
        title: str | None = None,
        include_submitted: bool = False,
    ) -> dict[str, Any]:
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

    @server.tool(annotations=READ, description=described["moodle_courses"])
    @_told()
    def moodle_courses() -> dict[str, Any]:
        return {"courses": moodle.courses()}

    @server.tool(annotations=READ, description=described["moodle_course_contents"])
    @_told()
    def moodle_course_contents(course_id: int, descriptions: bool = False) -> dict[str, Any]:
        return {"sections": moodle.contents(course_id, descriptions)}

    @server.tool(annotations=READ, description=described["moodle_read"])
    @_told()
    def moodle_read(cmid: int, limit: Limit = RECENT) -> dict[str, Any]:
        found = moodle.read(cmid, limit)
        if found["type"] == "quiz":
            found["due"] = due(cmid)
        return found

    @server.tool(annotations=READ, description=described["moodle_file_text"])
    @_told()
    def moodle_file_text(url: str, offset: int = 0, max_chars: int = 40_000) -> dict[str, Any]:
        text = moodle.file_text(url)
        end = offset + max_chars
        return {
            "text": text[offset:end],
            "offset": offset,
            "next_offset": end if end < len(text) else None,
            "length": len(text),
        }

    @server.tool(annotations=READ, description=described["moodle_assignment"])
    @_told()
    def moodle_assignment(cmid: int) -> dict[str, Any]:
        return {**moodle.assignment(cmid), "due": due(cmid)}

    @server.tool(annotations=READ, description=described["moodle_grades"])
    @_told()
    def moodle_grades(course_id: int | None = None) -> dict[str, Any]:
        if course_id is None:
            return {"courses": moodle.course_grades()}
        return {"grades": moodle.grades(course_id)}

    @server.tool(annotations=READ, description=described["moodle_announcements"])
    @_told()
    def moodle_announcements(course_id: int | None = None, limit: Limit = RECENT) -> dict[str, Any]:
        return {"announcements": moodle.announcements(course_id, limit)}

    @server.tool(annotations=READ, description=described["moodle_discussion"])
    @_told()
    def moodle_discussion(discussion_id: int) -> dict[str, Any]:
        return {"posts": moodle.discussion(discussion_id)}

    @server.tool(annotations=READ, description=described["moodle_notifications"])
    @_told()
    def moodle_notifications(limit: int = 20) -> dict[str, Any]:
        return moodle.notifications(limit)

    if not allow_submit:  # an unlisted tool cannot be called: Moodle stays read-only
        return server

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
        description=described["moodle_submit_assignment"],
    )
    @_told()
    def moodle_submit_assignment(
        cmid: int, text_html: str, submit_for_grading: bool = False
    ) -> dict[str, Any]:
        return moodle.submit(cmid, text_html, submit_for_grading)

    return server


@dataclass
class Health:
    """The outcome of the last synchronisation, for ``GET /health``."""

    failure: str | None = None
    """What kept the last synchronisation from going through; None: it went through."""
    finished: datetime = field(default_factory=lambda: datetime.now(UTC))
    """When the last synchronisation ended (the start of the process before the first one)."""
    home_assistant: ListStatus | None = None
    """The passes to the Home Assistant list; None: no URL or token, nothing is written."""

    def problem(self, every: timedelta) -> str | None:
        if datetime.now(UTC) - self.finished > 2 * every:
            minutes = int(2 * every.total_seconds() // 60)
            return texts().stale.format(minutes=minutes)
        return self.failure


def app(server: MCPServer, tokens: Mapping[str, str], health: Health, every: timedelta) -> ASGIApp:
    """The HTTP app: ``/health`` for anyone (200, or 503 with the problem), ``/mcp`` only for a
    client's bearer token (``tokens``: client -> its non-empty token; none: nothing)."""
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
            listed = None if health.home_assistant is None else asdict(health.home_assistant)
            body = json.dumps(
                {
                    "status": "ok" if problem is None else "error",
                    "problem": problem,
                    "home_assistant": listed,
                },
                default=datetime.isoformat,
            )
            await respond(send, 200 if problem is None else 503, body.encode(), b"application/json")
            return
        given = dict(scope["headers"]).get(b"authorization", b"")
        if not any(hmac.compare_digest(given, f"Bearer {t}".encode()) for t in tokens.values()):
            await respond(send, 401)
        else:
            await inner(scope, receive, send)

    return routed
