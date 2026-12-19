"""The deadlines sent to a simulated Tempo as tasks: the exact fields, only what changed, never
a removal, Tempo unavailable retried at the next pass, a refusal not sent again in a loop, a
task the user estimated completed and sent again without a proposal."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest

from moodlebox.__main__ import Settings
from moodlebox.moodle import Deadline
from moodlebox.service import State, TempoStatus, deliver, sync
from moodlebox.tempo import OPEN_SINCE, RefusedError, Tempo, task

NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)
TOKEN = "T" * 32


def deadline(
    cmid: int,
    due: datetime,
    submitted: bool = False,
    kind: str = "assign",
    opens: datetime | None = None,
) -> Deadline:
    return Deadline(
        cmid=cmid,
        type="quiz" if kind == "quiz" else "assign",
        title=f"Projet {cmid}",
        course="Algèbre",
        url=f"https://moodle.example.org/mod/{kind}/view.php?id={cmid}",
        due=due,
        submitted=submitted,
        opens=opens,
    )


class Reads:
    """Moodle answering each read in turn."""

    def __init__(self, *reads: list[Deadline]) -> None:
        self.reads = list(reads)

    def deadlines(self, since: datetime) -> list[Deadline]:
        return self.reads.pop(0)


class FakeTempo:
    """Tempo's API: each request recorded, answered by ``answer`` (default: ``accept``), the
    tasks it took kept by external id, with the outcomes it answered and its proposals."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.now = NOW
        self.tasks: dict[str, dict[str, Any]] = {}
        self.outcomes: list[str] = []
        self.proposals: list[dict[str, Any]] = []
        self.answer: Callable[[httpx2.Request], httpx2.Response] = self.accept
        http = httpx2.Client(
            base_url="http://api:8000",
            headers={"Authorization": f"Bearer {TOKEN}"},
            transport=httpx2.MockTransport(self._handle),
        )
        self.client = Tempo(http)

    def accept(self, request: httpx2.Request) -> httpx2.Response:
        """Tempo 0.22.0 (catalog.py ``_create_work`` and ``_put``, ops.py
        ``upsert_from_source``): a task's work starts at its ``window_start`` (default: now) and
        must end after it, else 422. The version received (its start included) is kept; a task
        the user protected (estimated, or done) is never overwritten: a version different from
        the last one received becomes a proposal. A submitted one is completed."""
        body = json.loads(request.content)
        begin = body.get("window_start", self.now.isoformat())
        if datetime.fromisoformat(body["window_end"]) <= datetime.fromisoformat(begin):
            return httpx2.Response(422, json={"detail": "échéance avant le début du travail"})
        version = {**{k: v for k, v in body.items() if k != "completed"}, "window_start": begin}
        row = self.tasks.get(body["external_id"])
        if row is None:
            row = self.tasks[body["external_id"]] = {"estimated": False, "done": False}
            outcome = "created"
        elif version == row["version"]:
            outcome = "unchanged"
        elif row["estimated"] or row["done"]:
            self.proposals.append(version)
            outcome = "proposed"
        else:
            outcome = "updated"
        row["version"] = version
        if body["completed"] and not row["done"]:
            row["done"], outcome = True, "completed"
        self.outcomes.append(outcome)
        return httpx2.Response(
            200, json={"ok": True, "result": {"activity": {}, "outcome": outcome}}
        )

    def estimate(self, ref: str) -> None:
        """The user gives the task's duration to Lia (``confirm_activity``): Tempo protects it."""
        self.tasks[ref]["estimated"] = True

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.answer(request)

    def sent(self) -> list[dict[str, Any]]:
        """The tasks sent since the last call."""
        bodies = [json.loads(r.content) for r in self.requests]
        assert {(r.method, r.url.path) for r in self.requests} <= {
            ("POST", "/v1/operations/create_event")
        }
        assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in self.requests)
        self.requests.clear()
        return bodies


def test_a_deadline_is_a_task_due_at_its_exact_time_without_an_estimate() -> None:
    due = datetime(2026, 12, 22, 22, 59, tzinfo=UTC)
    opens = datetime(2026, 12, 1, 8, tzinfo=UTC)
    assert task(deadline(101, due, opens=opens)) == {
        "source": "moodle",
        "external_id": "moodle:101",
        "kind": "task",
        "title": "Algèbre : Projet 101",
        "window_start": "2026-12-01T08:00:00+00:00",  # its opening date
        "window_end": "2026-12-22T22:59:00+00:00",
        "splittable": True,
        "notes": "Devoir · Algèbre\nhttps://moodle.example.org/mod/assign/view.php?id=101",
        "completed": False,
    }
    quiz = task(deadline(201, due, submitted=True, kind="quiz"))
    assert (quiz["splittable"], quiz["completed"]) == (False, True)
    assert quiz["window_start"] == OPEN_SINCE.isoformat()  # no opening date
    # From Moodle only: the same open or submitted, whenever it is sent.
    submitted = task(deadline(101, due, submitted=True, opens=opens))
    assert submitted == {**task(deadline(101, due, opens=opens)), "completed": True}
    # Always before its due time.
    for odd in (deadline(1, due, opens=due), deadline(1, OPEN_SINCE - timedelta(days=1))):
        assert task(odd)["window_start"] == (odd.due - timedelta(minutes=1)).isoformat()
    assert quiz["notes"].startswith("Test · Algèbre\n")
    assert "duration_minutes" not in quiz
    long = deadline(1, due).model_copy(update={"title": "x" * 400})
    assert len(task(long)["title"]) == 300


def test_only_what_changed_is_sent_and_a_missing_deadline_is_left_alone(tmp_path: Path) -> None:
    path, tempo, status = tmp_path / "state.json", FakeTempo(), TempoStatus()
    soon, later = NOW + timedelta(days=2), NOW + timedelta(days=9)
    moodle = Reads(
        [deadline(1, soon), deadline(2, later)],
        [deadline(1, soon, submitted=True)],  # 2 missing from this read
        [deadline(1, soon, submitted=True)],
    )
    sync(moodle, path, NOW)
    deliver(tempo.client, path, status, NOW)
    sent = tempo.sent()
    assert [(t["external_id"], t["completed"]) for t in sent] == [
        ("moodle:1", False),
        ("moodle:2", False),
    ]
    assert (status.synced, status.error) == (NOW, None)

    deliver(tempo.client, path, status, NOW + timedelta(minutes=1))
    assert tempo.sent() == []  # unchanged: nothing sent again

    later_pass = NOW + timedelta(minutes=15)
    sync(moodle, path, later_pass)
    deliver(tempo.client, path, status, later_pass)
    # Submitted: sent again, completed. Missing: neither removed nor marked done.
    assert tempo.sent() == [task(deadline(1, soon, submitted=True))]
    sync(moodle, path, later_pass + timedelta(minutes=15))
    deliver(tempo.client, path, status, later_pass + timedelta(minutes=15))
    assert tempo.sent() == []
    assert State.load(path).tempo[2] == task(deadline(2, later))


def test_tempo_unavailable_is_retried_at_the_next_pass(tmp_path: Path) -> None:
    path, tempo, status = tmp_path / "state.json", FakeTempo(), TempoStatus()
    sync(
        Reads([deadline(1, NOW + timedelta(days=1)), deadline(2, NOW + timedelta(days=2))]),
        path,
        NOW,
    )
    accepted = tempo.answer

    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    for answer, reason in (
        (lambda _: httpx2.Response(500), "HTTP 500"),
        (unreachable, "ConnectError"),
        (lambda _: httpx2.Response(200, text="<html>"), "réponse illisible"),
    ):
        tempo.answer = answer
        deliver(tempo.client, path, status, NOW)
        assert len(tempo.sent()) == 1  # the rest waits
        assert status.synced is None
        assert status.error == (
            f"Envoi à Tempo impossible ({reason}) : nouvel essai au prochain passage."
        )
        assert State.load(path).tempo == {}

    tempo.answer = accepted
    deliver(tempo.client, path, status, NOW + timedelta(minutes=15))
    assert [t["external_id"] for t in tempo.sent()] == ["moodle:1", "moodle:2"]
    assert status.synced == NOW + timedelta(minutes=15)
    assert status.error_at == NOW  # the last error stays, with its time


def test_a_refusal_is_not_sent_again_until_the_deadline_changes(tmp_path: Path) -> None:
    path, tempo, status = tmp_path / "state.json", FakeTempo(), TempoStatus()
    due = NOW + timedelta(days=1)
    extended = deadline(1, due + timedelta(days=2))
    moodle = Reads([deadline(1, due), deadline(2, due + timedelta(days=1))], [extended])
    sync(moodle, path, NOW)
    accepted = tempo.answer

    def refuse_1(request: httpx2.Request) -> httpx2.Response:
        if json.loads(request.content)["external_id"] == "moodle:1":
            return httpx2.Response(422, json={"detail": "titre trop long"})
        return accepted(request)

    tempo.answer = refuse_1
    deliver(tempo.client, path, status, NOW)
    assert len(tempo.sent()) == 2  # a refusal does not stop the others
    assert status.error == "Tempo a refusé moodle:1 (raison dans le journal)."
    assert status.synced == NOW
    for minutes in (15, 30):
        deliver(tempo.client, path, status, NOW + timedelta(minutes=minutes))
    assert tempo.sent() == []  # no loop
    sync(moodle, path, NOW + timedelta(minutes=45))  # an extension: a new version
    deliver(tempo.client, path, status, NOW + timedelta(minutes=45))
    assert tempo.sent() == [task(extended)]


def test_a_past_deadline_is_sent_only_if_tempo_had_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A deadline already due that Tempo never had is not sent. One it had, read submitted after
    its time (submitted in its last quarter of an hour, or late), is completed; one still open
    that changes is updated."""
    path, tempo, status = tmp_path / "state.json", FakeTempo(), TempoStatus()
    due = NOW + timedelta(minutes=10)  # a quiz closing at 12:10, submitted at 12:05
    other = deadline(3, due, kind="quiz")  # closing at 12:10 too, never submitted
    past = deadline(1, NOW - timedelta(days=3))
    sync(Reads([past, deadline(2, due, kind="quiz"), other]), path, NOW)
    deliver(tempo.client, path, status, NOW)
    assert [t["external_id"] for t in tempo.sent()] == ["moodle:2", "moodle:3"]
    after = tempo.now = NOW + timedelta(minutes=15)  # the next read, after its time
    submitted = deadline(2, due, submitted=True, kind="quiz")
    renamed = other.model_copy(update={"title": "Test 3 (corrigé)"})
    sync(Reads([deadline(1, NOW - timedelta(days=3), True), submitted, renamed]), path, after)
    with caplog.at_level(logging.INFO):
        deliver(tempo.client, path, status, after)
    assert tempo.sent() == [task(submitted), task(renamed)]
    assert "Tempo: moodle:2 completed" in caplog.messages
    assert "Tempo: moodle:3 updated" in caplog.messages  # open and past due: still taken
    assert (status.synced, status.error) == (after, None)
    without_start = {k: v for k, v in task(submitted).items() if k != "window_start"}
    with pytest.raises(RefusedError, match="échéance avant le début du travail"):
        tempo.client.create(without_start)  # what window_start avoids


def test_an_estimated_task_is_completed_and_sent_again_without_a_proposal(
    tmp_path: Path,
) -> None:
    """The user gave the tasks an estimate: Tempo protects them and turns any other version into
    a proposal. A submission completes them, and the same tasks sent again (the state lost)
    change nothing, whenever they are sent."""
    path, tempo, status = tmp_path / "state.json", FakeTempo(), TempoStatus()
    due, opens = NOW + timedelta(days=3), NOW - timedelta(days=7)

    def run(at: datetime, submitted: bool, lost: bool = False) -> list[str]:
        """One pass at ``at`` (``lost``: the state lost first, every deadline sent again)."""
        if lost:
            path.unlink()
        tempo.now = at
        read = [deadline(1, due, submitted), deadline(2, due, submitted, opens=opens)]
        sync(Reads(read), path, at)
        deliver(tempo.client, path, status, at)
        outcomes, tempo.outcomes = tempo.outcomes, []
        return outcomes

    assert run(NOW, submitted=False) == ["created", "created"]
    tempo.estimate("moodle:1")
    tempo.estimate("moodle:2")
    assert run(NOW + timedelta(hours=5), submitted=False, lost=True) == ["unchanged"] * 2
    assert run(NOW + timedelta(days=1), submitted=True) == ["completed"] * 2
    assert run(NOW + timedelta(days=2), submitted=True, lost=True) == ["unchanged"] * 2
    assert tempo.proposals == []
    assert status.error is None


def test_a_sent_task_leaves_the_state_with_its_deadline(tmp_path: Path) -> None:
    path, tempo, status = tmp_path / "state.json", FakeTempo(), TempoStatus()
    sync(Reads([deadline(1, NOW + timedelta(days=1))]), path, NOW)
    deliver(tempo.client, path, status, NOW)
    assert sorted(State.load(path).tempo) == [1]
    sync(Reads([]), path, NOW + timedelta(days=32))
    assert State.load(path).tempo == {}
    assert State.model_validate_json('{"deadlines": {}, "synced": null}').tempo == {}


def test_without_tempo_s_token_nothing_is_sent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("MOODLEBOX_MOODLE_URL", "https://moodle.example.org")
    monkeypatch.setenv("MOODLEBOX_MOODLE_TOKEN", "m" * 32)
    monkeypatch.setenv("MOODLEBOX_CALENDAR_TOKEN", "C" * 32)
    settings = Settings(_secrets_dir=tmp_path)
    assert (settings.tempo_token, settings.tempo_url) == (None, "http://api:8000")
    (tmp_path / "moodlebox_tempo_token").write_text(f"{TOKEN}\n")
    token = Settings(_secrets_dir=tmp_path).tempo_token
    assert token is not None
    assert token.get_secret_value().strip() == TOKEN
