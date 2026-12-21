"""The to-do list « Remises Moodle » kept by Moodle in a simulated Home Assistant: the exact
items, a submission completed, a manual change rewritten, the person's own items never touched,
duplicates and the items of deadlines gone removed, Home Assistant unavailable retried at the
next pass."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx2
import pytest
from pydantic import ValidationError

from moodlebox.__main__ import Settings
from moodlebox.homeassistant import HomeAssistant, Item, item
from moodlebox.moodle import Deadline
from moodlebox.service import ListStatus, deliver, sync

NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)
TZ = ZoneInfo("Europe/Brussels")
TOKEN = "H" * 32
LIST = "todo.remises_moodle"


def deadline(
    cmid: int,
    due: datetime,
    submitted: bool = False,
    kind: str = "assign",
    title: str | None = None,
) -> Deadline:
    return Deadline(
        cmid=cmid,
        type="quiz" if kind == "quiz" else "assign",
        title=title or f"Projet {cmid}",
        course="Algèbre",
        url=f"https://moodle.example.org/mod/{kind}/view.php?id={cmid}",
        due=due,
        submitted=submitted,
    )


def link(cmid: int) -> str:
    return f"https://moodle.example.org/mod/assign/view.php?id={cmid}"


class Reads:
    """Moodle answering each read in turn."""

    def __init__(self, *reads: list[Deadline]) -> None:
        self.reads = list(reads)

    def deadlines(self, since: datetime) -> list[Deadline]:
        return self.reads.pop(0)


class FakeHomeAssistant:
    """Home Assistant's REST API over one Local To-do list, as Home Assistant 2026.11 does it
    (todo/services.py): an item added open, found by uid or summary, an unknown one refused
    (400); ``get_items`` leaves out the fields not set and writes ``due`` in ISO 8601, here in
    UTC (Home Assistant's time zone, not moodlebox's: the same instant written otherwise).
    ``answer`` can stand in for Home Assistant."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.answer: Callable[[httpx2.Request], httpx2.Response] = self.serve
        self._added = 0
        http = httpx2.Client(
            base_url="http://homeassistant:8123",
            headers={"Authorization": f"Bearer {TOKEN}"},
            transport=httpx2.MockTransport(self._handle),
        )
        self.client = HomeAssistant(http, LIST)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        return self.answer(request)

    def serve(self, request: httpx2.Request) -> httpx2.Response:
        assert request.method == "POST"
        service = request.url.path.removeprefix("/api/services/todo/")
        body = json.loads(request.content)
        assert body.pop("entity_id") == LIST
        self.calls.append((service, body))
        if service == "get_items":
            assert "return_response" in request.url.params
            assert body == {"status": ["needs_action", "completed"]}
            items = [dict(i) for i in self.items]
            response = {"changed_states": [], "service_response": {LIST: {"items": items}}}
            return httpx2.Response(200, json=response)
        if service == "add_item":
            self._added += 1
            added = {"uid": f"uid-{self._added}", "summary": body["item"], "status": "needs_action"}
            self.items.append(added)
            self._set(added, body)
        elif service == "update_item":
            found = self._find(body["item"])
            if found is None:
                return httpx2.Response(400, json={"message": "Unable to find To-do item"})
            found["summary"] = body.get("rename", found["summary"])
            found["status"] = body.get("status", found["status"])
            self._set(found, body)
        elif service == "remove_item":
            removed = [self._find(value) for value in body["item"]]
            if None in removed:
                return httpx2.Response(400, json={"message": "Unable to find To-do item"})
            self.items = [i for i in self.items if i not in removed]
        else:
            raise AssertionError(service)
        return httpx2.Response(200, json=[])

    def _find(self, value: str) -> dict[str, Any] | None:
        return next((i for i in self.items if value in (i["uid"], i["summary"])), None)

    @staticmethod
    def _set(found: dict[str, Any], body: dict[str, Any]) -> None:
        if "due_datetime" in body:
            found["due"] = datetime.fromisoformat(body["due_datetime"]).astimezone(UTC).isoformat()
        if "description" in body:
            found["description"] = body["description"]

    def writes(self) -> list[tuple[str, dict[str, Any]]]:
        """The calls that changed the list since the last call (the reads left out)."""
        writes = [call for call in self.calls if call[0] != "get_items"]
        self.calls.clear()
        return writes


def run(
    ha: FakeHomeAssistant,
    path: Path,
    status: ListStatus,
    at: datetime,
    read: list[Deadline],
    overdue: bool = False,
) -> None:
    """One pass at ``at``: Moodle read (``read``: the deadlines), then the list."""
    sync(Reads(read), path, at)
    deliver(ha.client, path, status, at, TZ, overdue)


def test_a_deadline_is_an_item_due_at_its_exact_time() -> None:
    due = datetime(2026, 12, 22, 22, 59, tzinfo=UTC)
    wanted = item(deadline(101, due), TZ)
    assert wanted == Item(
        summary="Algèbre : Projet 101",
        due=due,
        description=f"Devoir · Algèbre\n{link(101)}",
        status="needs_action",
    )
    assert str(wanted.due) == "2026-12-22 23:59:00+01:00"  # in the configured time zone
    quiz = item(deadline(201, due, submitted=True, kind="quiz"), TZ)
    assert quiz.description == "Test · Algèbre\nhttps://moodle.example.org/mod/quiz/view.php?id=201"
    assert quiz.status == "completed"


def test_a_future_deadline_is_added_with_its_due_time_and_description(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    later = datetime(2026, 12, 22, 22, 59, tzinfo=UTC)
    run(ha, path, status, NOW, [deadline(2, later), deadline(1, NOW + timedelta(days=1))])
    assert ha.writes() == [  # by due time
        (
            "add_item",
            {
                "item": "Algèbre : Projet 1",
                "due_datetime": "2026-12-20T13:00:00+01:00",
                "description": f"Devoir · Algèbre\n{link(1)}",
            },
        ),
        (
            "add_item",
            {
                "item": "Algèbre : Projet 2",
                "due_datetime": "2026-12-22T23:59:00+01:00",
                "description": f"Devoir · Algèbre\n{link(2)}",
            },
        ),
    ]
    assert ha.items[1] == {
        "uid": "uid-2",
        "summary": "Algèbre : Projet 2",
        "status": "needs_action",
        "due": "2026-12-22T22:59:00+00:00",
        "description": f"Devoir · Algèbre\n{link(2)}",
    }
    assert (status.synced, status.error) == (NOW, None)

    deliver(ha.client, path, status, NOW + timedelta(minutes=15), TZ)
    assert ha.calls == [("get_items", {"status": ["needs_action", "completed"]})]
    assert ha.writes() == []  # the list already matches: one read, nothing written


def test_a_submitted_deadline_is_completed_also_when_new(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    soon = NOW + timedelta(days=2)
    run(ha, path, status, NOW, [deadline(1, soon)])
    ha.writes()
    at = NOW + timedelta(minutes=15)
    run(
        ha, path, status, at, [deadline(1, soon, True), deadline(2, soon + timedelta(days=1), True)]
    )
    writes = ha.writes()
    assert [service for service, _ in writes] == ["add_item", "update_item", "update_item"]
    assert writes[1] == (
        "update_item",
        {
            "item": "uid-1",
            "rename": "Algèbre : Projet 1",
            "status": "completed",
            "due_datetime": soon.astimezone(TZ).isoformat(),
            "description": f"Devoir · Algèbre\n{link(1)}",
        },
    )
    assert [(i["uid"], i["status"]) for i in ha.items] == [
        ("uid-1", "completed"),
        ("uid-2", "completed"),  # added open, completed in the same pass
    ]
    reopened = NOW + timedelta(minutes=30)
    run(ha, path, status, reopened, [deadline(1, soon)])
    assert [(i["uid"], i["status"]) for i in ha.items] == [
        ("uid-1", "needs_action"),
        ("uid-2", "completed"),
    ]
    assert (status.synced, status.error) == (reopened, None)


def test_a_moved_or_renamed_deadline_is_updated_in_place(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    soon = NOW + timedelta(days=2)
    run(ha, path, status, NOW, [deadline(1, soon)])
    extended = deadline(1, soon + timedelta(days=3), title="Projet 1 (v2)")
    run(ha, path, status, NOW + timedelta(minutes=15), [extended])
    assert [service for service, _ in ha.writes()] == ["add_item", "update_item"]
    assert ha.items == [
        {
            "uid": "uid-1",
            "summary": "Algèbre : Projet 1 (v2)",
            "status": "needs_action",
            "due": (soon + timedelta(days=3)).isoformat(),
            "description": f"Devoir · Algèbre\n{link(1)}",
        }
    ]


def test_a_manual_change_on_a_moodle_item_is_rewritten(tmp_path: Path) -> None:
    """The list is kept by Moodle: ticked, renamed, given a whole day or another description by
    hand, the item of a deadline comes back as Moodle says."""
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    run(ha, path, status, NOW, [deadline(1, NOW + timedelta(days=2))])
    kept = dict(ha.items[0])
    ha.items[0].update(
        summary="Mon projet",
        status="completed",
        due="2026-12-21",
        description=f"À faire avec Léa\n{link(1)}",
    )
    ha.writes()
    deliver(ha.client, path, status, NOW + timedelta(minutes=15), TZ)
    assert [service for service, _ in ha.writes()] == ["update_item"]
    assert ha.items == [kept]


def test_an_item_added_by_hand_is_never_touched(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    mine = [
        {"uid": "mine-1", "summary": "Algèbre : Projet 1", "status": "needs_action"},
        {
            "uid": "mine-2",
            "summary": "Relire le cours",
            "status": "completed",
            "due": "2026-12-20",
            "description": "https://moodle.example.org/course/view.php?id=7",
        },
    ]
    ha.items = [dict(i) for i in mine]
    run(ha, path, status, NOW, [deadline(1, NOW + timedelta(days=1))])
    assert ha.items[:2] == mine
    assert [i["description"] for i in ha.items[2:]] == [f"Devoir · Algèbre\n{link(1)}"]
    run(ha, path, status, NOW + timedelta(days=32), [])  # the deadline left the state
    assert ha.items == mine
    assert [service for service, _ in ha.writes()] == ["add_item", "remove_item"]


def test_a_past_deadline_the_list_never_had_is_not_added(tmp_path: Path) -> None:
    """One the list has is still kept: submitted late, it is completed."""
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    closing = NOW + timedelta(minutes=10)
    run(ha, path, status, NOW, [deadline(1, NOW - timedelta(days=3)), deadline(2, NOW)])
    assert ha.writes() == []
    assert status.synced == NOW
    run(ha, path, status, NOW, [deadline(3, closing, kind="quiz")])
    assert [service for service, _ in ha.writes()] == ["add_item"]
    late = NOW + timedelta(minutes=15)
    run(
        ha,
        path,
        status,
        late,
        [deadline(1, NOW - timedelta(days=3), True), deadline(3, closing, True, "quiz")],
    )
    assert ha.writes() == [
        (
            "update_item",
            {
                "item": "uid-1",
                "rename": "Algèbre : Projet 3",
                "status": "completed",
                "due_datetime": closing.astimezone(TZ).isoformat(),
                "description": "Test · Algèbre\nhttps://moodle.example.org/mod/quiz/view.php?id=3",
            },
        )
    ]


def test_a_deadline_that_left_the_state_has_its_item_removed(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    run(
        ha,
        path,
        status,
        NOW,
        [deadline(1, NOW + timedelta(days=1)), deadline(2, NOW + timedelta(days=40))],
    )
    ha.writes()
    run(ha, path, status, NOW + timedelta(days=32), [])  # 1 due 31 days ago: out of the state
    assert ha.writes() == [("remove_item", {"item": ["uid-1"]})]
    assert [i["uid"] for i in ha.items] == ["uid-2"]


def test_duplicates_of_a_moodle_item_are_removed(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    run(ha, path, status, NOW, [deadline(1, NOW + timedelta(days=1))])
    first = dict(ha.items[0])
    ha.items += [{**first, "uid": "copy-1"}, {**first, "uid": "copy-2", "summary": "Projet"}]
    ha.writes()
    deliver(ha.client, path, status, NOW + timedelta(minutes=15), TZ)
    assert ha.writes() == [("remove_item", {"item": ["copy-1", "copy-2"]})]
    assert ha.items == [first]


def test_home_assistant_unavailable_is_retried_at_the_next_pass(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    sync(
        Reads([deadline(1, NOW + timedelta(days=1)), deadline(2, NOW + timedelta(days=2))]),
        path,
        NOW,
    )

    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    def second_add_fails(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/add_item") and ha.items:
            return httpx2.Response(503)
        return ha.serve(request)

    for answer, reason in (
        (lambda _: httpx2.Response(500), "HTTP 500"),
        (lambda _: httpx2.Response(401, json={"message": "Unauthorized"}), "HTTP 401"),
        (unreachable, "ConnectError"),
        (lambda _: httpx2.Response(200, text="<html>"), "réponse illisible"),
        (lambda _: httpx2.Response(200, json={"changed_states": []}), "réponse illisible"),
        (second_add_fails, "HTTP 503"),
    ):
        ha.answer = answer
        deliver(ha.client, path, status, NOW, TZ)  # nothing raised
        assert status.synced is None
        assert status.error == (
            f"Écriture dans la liste Home Assistant impossible ({reason}) : "
            "nouvel essai au prochain passage."
        )
    assert [i["uid"] for i in ha.items] == ["uid-1"]  # the rest waits

    ha.answer = ha.serve
    deliver(ha.client, path, status, NOW + timedelta(minutes=15), TZ)
    assert [i["summary"] for i in ha.items] == ["Algèbre : Projet 1", "Algèbre : Projet 2"]
    assert status.synced == NOW + timedelta(minutes=15)
    assert status.error_at == NOW  # the last error stays, with its time


def test_without_home_assistant_s_url_and_token_nothing_is_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("MOODLEBOX_MOODLE_URL", "https://moodle.example.org")
    monkeypatch.setenv("MOODLEBOX_MOODLE_TOKEN", "m" * 32)
    settings = Settings(_secrets_dir=tmp_path)
    assert (settings.ha_url, settings.ha_token, settings.ha_list) == (None, None, LIST)
    assert settings.home_assistant() is None
    monkeypatch.setenv("MOODLEBOX_HA_URL", "http://homeassistant:8123")
    assert Settings(_secrets_dir=tmp_path).home_assistant() is None  # no token
    (tmp_path / "moodlebox_ha_token").write_text(f"{TOKEN}\n")
    found = Settings(_secrets_dir=tmp_path).home_assistant()
    assert found == ("http://homeassistant:8123", TOKEN)
    monkeypatch.delenv("MOODLEBOX_HA_URL")
    assert Settings(_secrets_dir=tmp_path).home_assistant() is None  # no URL


def test_the_item_templates_keep_the_link_on_the_last_line(tmp_path: Path) -> None:
    due = datetime(2026, 12, 22, 22, 59, tzinfo=UTC)
    wanted = item(deadline(101, due), TZ, "[{type}] {title}", "{kind} / {course} / {title}")
    assert (wanted.summary, wanted.description) == (
        "[assign] Projet 101",
        f"Devoir / Algèbre / Projet 101\n{link(101)}",
    )
    assert item(deadline(101, due), TZ, "{title}", "").description == link(101)
    # A new template rewrites the items already listed, still recognised by their link.
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    run(ha, path, status, NOW, [deadline(101, due)])
    ha.writes()
    ha.client.summary = "{title}"
    run(ha, path, status, NOW, [deadline(101, due)])
    assert [(s, body["rename"]) for s, body in ha.writes()] == [("update_item", "Projet 101")]


@pytest.mark.parametrize("template", ["{cours}", "{title", "{0}", "{title.x}"])
def test_an_invalid_item_template_stops_the_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, template: str
) -> None:
    monkeypatch.setenv("MOODLEBOX_MOODLE_URL", "https://moodle.example.org")
    monkeypatch.setenv("MOODLEBOX_MOODLE_TOKEN", "m" * 32)
    monkeypatch.setenv("MOODLEBOX_HA_DESCRIPTION", template)
    with pytest.raises(ValidationError, match="invalid item template"):
        Settings(_secrets_dir=tmp_path)


def test_overdue_deadlines_not_submitted_are_listed_when_asked(tmp_path: Path) -> None:
    path, ha, status = tmp_path / "state.json", FakeHomeAssistant(), ListStatus()
    late, done = deadline(1, NOW - timedelta(days=3)), deadline(2, NOW, submitted=True)
    run(ha, path, status, NOW, [late, done], overdue=True)
    assert [body["item"] for _, body in ha.writes()] == ["Algèbre : Projet 1"]
