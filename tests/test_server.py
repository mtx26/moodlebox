"""The HTTP app: /health, and the MCP server for its clients, each with its own rights."""

import json
import socket
import threading
import time
from collections.abc import Mapping, MutableMapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import anyio
import httpx2
import pytest
import uvicorn
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from pydantic import ValidationError
from test_moodle import FakeMoodle
from test_tools import READS, assignment_answers

from moodlebox.__main__ import Settings, failure
from moodlebox.moodle import Courses, Deadline, MoodleError, MoodleUnavailableError
from moodlebox.server import Health, app, build
from moodlebox.service import ListStatus, State

LIA = "L" * 32
CLAUDE = "A" * 32
TZ = ZoneInfo("Europe/Brussels")


def deadline(
    cmid: int, due: datetime, title: str, course: str, submitted: bool = False
) -> Deadline:
    return Deadline(
        cmid=cmid,
        type="quiz" if cmid >= 200 else "assign",
        title=title,
        course=course,
        url=f"https://moodle.example.org/mod/assign/view.php?id={cmid}",
        due=due,
        submitted=submitted,
    )


def today_at(days: int, hour: int) -> datetime:
    """A time ``days`` after today, Brussels time (the tests run any day)."""
    day = datetime.now(TZ).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour, tzinfo=TZ)


def saved(path: Path) -> State:
    state = State(
        deadlines={
            d.cmid: d
            for d in (
                deadline(101, today_at(-1, 23), "Projet en retard", "Algèbre linéaire"),
                deadline(102, today_at(1, 23), "Rapport de labo", "Physique générale"),
                deadline(103, today_at(2, 12), "Projet 2", "Algèbre linéaire", submitted=True),
                deadline(201, today_at(5, 10), "Test de grammaire", "English for Science"),
            )
        },
        synced=datetime(2026, 12, 19, 11, tzinfo=UTC),
    )
    state.save(path)
    return state


async def call(path: Path, arguments: dict[str, Any]) -> Any:
    async with Client(build(path, TZ, FakeMoodle().client())) as client:
        return await client.call_tool("moodle_deadlines", arguments)


def listed(path: Path, **arguments: Any) -> list[str]:
    result = anyio.run(call, path, arguments)
    return [d["id"] for d in result.structured_content["deadlines"]]


def test_lia_lists_what_is_to_submit_from_today_and_searches_it(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    saved(path)
    result = anyio.run(call, path, {})
    content = result.structured_content
    assert [d["id"] for d in content["deadlines"]] == ["moodle:102", "moodle:201"]
    assert content["deadlines"][0] == {
        "id": "moodle:102",
        "title": "Rapport de labo",
        "course": "Physique générale",
        "type": "devoir",
        "due": today_at(1, 23).isoformat(),
        "submitted": False,
        "url": "https://moodle.example.org/mod/assign/view.php?id=102",
    }
    assert content["deadlines"][1]["type"] == "test"
    assert content["synced_at"] == "2026-12-19T12:00:00+01:00"

    yesterday = (datetime.now(TZ).date() - timedelta(days=1)).isoformat()
    in_two_days = (datetime.now(TZ).date() + timedelta(days=2)).isoformat()
    assert listed(path, start=yesterday, end=in_two_days) == ["moodle:101", "moodle:102"]
    assert listed(path, start=yesterday, course="algebre LINEAIRE") == ["moodle:101"]
    assert listed(path, title="grammaire") == ["moodle:201"]
    assert listed(path, course="algèbre", include_submitted=True) == ["moodle:103"]


def test_nothing_read_yet(tmp_path: Path) -> None:
    content = anyio.run(call, tmp_path / "state.json", {}).structured_content
    assert content == {"deadlines": [], "synced_at": None}


def served(
    path: Path,
    tokens: Mapping[str, str] | None = None,
    health: Health | None = None,
    moodle: FakeMoodle | None = None,
    allow_submit: bool = False,
) -> Any:
    clients = {"lia": LIA, "claude": CLAUDE} if tokens is None else tokens
    server = build(path, TZ, (moodle or FakeMoodle()).client(), allow_submit)
    return app(server, clients, health or Health(), timedelta(minutes=15))


def ask(
    guarded: Any, path: str, authorization: str | None = None, method: str = "GET"
) -> list[MutableMapping[str, Any]]:
    """The messages the app sends back for one request."""
    headers = [(b"authorization", authorization.encode())] if authorization else []
    scope = {"type": "http", "method": method, "path": path, "headers": headers}
    sent: list[MutableMapping[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    anyio.run(guarded, scope, receive, send)
    return sent


def test_only_a_client_s_token_opens_the_mcp_server(tmp_path: Path) -> None:
    guarded = served(tmp_path / "state.json")
    for authorization in (None, "Bearer wrong", LIA, f"Bearer {LIA}{CLAUDE}"):
        assert ask(guarded, "/mcp", authorization, "POST")[0]["status"] == 401
    assert (
        ask(guarded, f"/calendar/{'C' * 32}.ics")[0]["status"] == 401
    )  # any other path: a client's token
    without = served(tmp_path / "state.json", tokens={})
    assert ask(without, "/mcp", "Bearer ", "POST")[0]["status"] == 401


def test_health_without_a_token_says_what_kept_the_last_synchronisation_from_going_through(
    tmp_path: Path,
) -> None:
    health = Health()
    guarded = served(tmp_path / "state.json", health=health)
    sent = ask(guarded, "/health")
    assert sent[0]["status"] == 200
    assert json.loads(sent[1]["body"]) == {"status": "ok", "problem": None, "home_assistant": None}
    health.failure = failure(MoodleError("core_webservice_get_site_info", "invalidtoken"))
    sent = ask(guarded, "/health")
    assert sent[0]["status"] == 503
    assert json.loads(sent[1]["body"])["problem"] == (
        "Moodle refuse le jeton (invalidtoken) : il est invalide ou a expiré."
    )
    health.failure = None
    health.finished = datetime.now(UTC) - timedelta(hours=1)  # the synchronisations stopped
    sent = ask(guarded, "/health")
    assert sent[0]["status"] == 503
    assert json.loads(sent[1]["body"])["problem"] == (
        "Aucune synchronisation terminée depuis plus de 30 minutes."
    )


def test_health_says_when_the_list_last_matched_and_its_last_error(tmp_path: Path) -> None:
    """The Home Assistant list never changes the status: Lia does not depend on it."""
    at = datetime(2026, 12, 19, 11, tzinfo=UTC)
    message = (
        "Écriture dans la liste Home Assistant impossible (HTTP 503) : "
        "nouvel essai au prochain passage."
    )
    listed = ListStatus(synced=at + timedelta(minutes=15))
    listed.failed(message, at)
    health = Health(home_assistant=listed)
    sent = ask(served(tmp_path / "state.json", health=health), "/health")
    assert sent[0]["status"] == 200
    assert json.loads(sent[1]["body"])["home_assistant"] == {
        "synced": "2026-12-19T11:15:00+00:00",
        "error": message,
        "error_at": "2026-12-19T11:00:00+00:00",
    }


def test_failures_in_french() -> None:
    assert failure(MoodleUnavailableError("HTTP 503")) == "Moodle est injoignable (HTTP 503)."
    assert failure(MoodleError("core_course_get_contents", "nopermissions")) == (
        "Moodle a refusé la lecture (core_course_get_contents: nopermissions)."
    )
    assert failure(KeyError("userid")) == "La synchronisation a échoué (KeyError)."


def test_settings_defaults_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOODLEBOX_MOODLE_URL", "https://moodle.example.org")
    monkeypatch.setenv("MOODLEBOX_MOODLE_TOKEN", "m" * 32)
    settings = Settings()
    assert (settings.timezone, settings.sync_interval, settings.lookback_days) == (
        "Europe/Brussels",
        15,
        30,
    )
    assert (settings.allow_submit, settings.list_overdue, settings.mcp_clients) == (
        False,
        False,
        [],
    )
    assert settings.courses() == Courses()
    assert (settings.ha_summary, settings.ha_description) == (None, None)  # the language's
    assert (settings.language, settings.deadline_types) == ("fr", frozenset({"assign", "quiz"}))
    for name, lowest in (("SYNC_INTERVAL", 1), ("LOOKBACK_DAYS", 0)):
        monkeypatch.setenv(f"MOODLEBOX_{name}", str(lowest))
        assert getattr(Settings(), name.lower()) == lowest
        monkeypatch.setenv(f"MOODLEBOX_{name}", str(lowest - 1))
        with pytest.raises(ValidationError, match=name.lower()):
            Settings()
        monkeypatch.delenv(f"MOODLEBOX_{name}")
    monkeypatch.setenv("MOODLEBOX_ALLOW_SUBMIT", "true")
    monkeypatch.setenv("MOODLEBOX_COURSES_INCLUDE", "12, 13")
    monkeypatch.setenv("MOODLEBOX_COURSES_EXCLUDE", "13")
    monkeypatch.setenv("MOODLEBOX_SKIP_ENDED_COURSES", "true")
    monkeypatch.setenv("MOODLEBOX_LANGUAGE", "en")
    monkeypatch.setenv("MOODLEBOX_DEADLINE_TYPES", "lesson, assign")
    settings = Settings()
    assert settings.allow_submit
    assert settings.courses() == Courses(frozenset({12, 13}), frozenset({13}), True)
    assert (settings.language, settings.deadline_types) == ("en", frozenset({"assign", "lesson"}))
    for name, wrong in (("LANGUAGE", "de"), ("DEADLINE_TYPES", "assign,forum")):
        monkeypatch.setenv(f"MOODLEBOX_{name}", wrong)
        with pytest.raises(ValidationError, match=name.lower()):
            Settings()
        monkeypatch.delenv(f"MOODLEBOX_{name}")


def test_named_clients_with_distinct_tokens(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("MOODLEBOX_MOODLE_URL", "https://moodle.example.org")
    monkeypatch.setenv("MOODLEBOX_MOODLE_TOKEN", "m" * 32)
    (tmp_path / "moodlebox_claude_token").write_text(f"{CLAUDE}\n")
    assert Settings().clients(tmp_path) == {}  # no client named
    monkeypatch.setenv("MOODLEBOX_MCP_CLIENTS", "lia,claude")
    assert Settings().clients(tmp_path) == {"claude": CLAUDE}  # lia's secret missing
    (tmp_path / "moodlebox_lia_token").write_text(LIA)
    assert Settings().clients(tmp_path) == {"lia": LIA, "claude": CLAUDE}
    (tmp_path / "moodlebox_claude_token").write_text(f" {LIA}")
    with pytest.raises(ValueError, match="clients' tokens must differ"):
        Settings().clients(tmp_path)
    for wrong in ("../ha", "Lia", "a b"):
        monkeypatch.setenv("MOODLEBOX_MCP_CLIENTS", wrong)
        with pytest.raises(ValidationError, match="client names"):
            Settings()


def test_lia_and_claude_reach_the_server_over_http_with_their_tokens_and_rights(
    tmp_path: Path,
) -> None:
    """As in the stack: uvicorn, Streamable HTTP, each client's bearer token, another host
    name. Every client has the same tools, moodle_submit_assignment included when allowed."""
    path = tmp_path / "state.json"
    saved(path)
    moodle = FakeMoodle()
    assignment_answers(moodle)
    moodle.answers["mod_assign_save_submission"] = lambda _: []
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = served(path, moodle=moodle, allow_submit=True)
    config = uvicorn.Config(app, port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.05)

        async def session(token: str) -> tuple[list[str], list[str], Any]:
            """The tools listed, the deadlines found, then what a submission answers."""
            headers = {"Authorization": f"Bearer {token}", "Host": f"moodlebox:{port}"}
            async with (
                httpx2.AsyncClient(headers=headers) as http,
                Client(
                    streamable_http_client(f"http://127.0.0.1:{port}/mcp", http_client=http)
                ) as client,
            ):
                tools = [tool.name for tool in (await client.list_tools()).tools]
                result = await client.call_tool("moodle_deadlines", {"title": "rapport"})
                found = [d["id"] for d in (result.structured_content or {})["deadlines"]]
                arguments = {"cmid": 408, "text_html": "<p>Mon texte</p>"}
                try:
                    submitted = await client.call_tool("moodle_submit_assignment", arguments)
                except MCPError as exc:
                    return tools, found, exc.message
                return tools, found, submitted.structured_content

        for token in (LIA, CLAUDE):
            tools, found, submitted = anyio.run(session, token)
            assert (tools, found) == ([*READS, "moodle_submit_assignment"], ["moodle:102"])
            assert submitted["warnings"] == []
        functions = [c.get("wsfunction") for c in moodle.calls]
        assert functions.count("mod_assign_save_submission") == 2
        assert "mod_assign_submit_for_grading" not in functions  # only when asked
    finally:
        server.should_exit = True
        thread.join()


def test_a_day_s_deadlines_are_brussels_days(tmp_path: Path) -> None:
    """A deadline at 0:30 in Brussels is on that day, though still the day before in UTC."""
    path = tmp_path / "state.json"
    day = datetime.now(TZ).date() + timedelta(days=3)
    due = datetime(day.year, day.month, day.day, 0, 30, tzinfo=TZ)
    State(deadlines={1: deadline(1, due.astimezone(UTC), "Minuit", "Algèbre")}).save(path)
    assert listed(path, start=day.isoformat(), end=day.isoformat()) == ["moodle:1"]
    before = date.fromordinal(day.toordinal() - 1).isoformat()
    assert listed(path, start=before, end=before) == []
