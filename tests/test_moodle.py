"""The deadlines read from a simulated Moodle: the user's own due time, submitted checked per
activity, read-only calls, the token never in a URL. ``FakeMoodle`` also serves the MCP tools'
tests."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

import httpx2
import pytest

from moodlebox.moodle import (
    TYPES,
    Courses,
    DeadlineType,
    Moodle,
    MoodleError,
    MoodleUnavailableError,
)

TOKEN = "t" * 32
TZ = ZoneInfo("Europe/Brussels")
SINCE = datetime(2026, 11, 19, 12, tzinfo=UTC)
ALL = Courses()
READ_ONLY = {
    "core_webservice_get_site_info",
    "core_enrol_get_users_courses",
    "core_course_get_contents",
    "mod_assign_get_submission_status",
    "mod_quiz_get_user_attempts",
}


def at(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=UTC).timestamp())


def module(
    cmid: int,
    kind: str,
    name: str,
    due: int | None = None,
    visible: bool = True,
    opens: int | None = at(2026, 9, 1),
) -> dict[str, Any]:
    dataid = {
        "assign": "duedate",
        "quiz": "timeclose",
        "choice": "timeclose",
        "workshop": "submissionend",
        "lesson": "deadline",
        "feedback": "timeclose",
    }[kind]
    opening = {
        "assign": "allowsubmissionsfromdate",
        "quiz": "timeopen",
        "choice": "timeopen",
        "workshop": "submissionstart",
        "lesson": "available",
        "feedback": "timeopen",
    }
    dates = []
    if opens is not None:
        dates.append({"label": "Ouvert le :", "timestamp": opens, "dataid": opening[kind]})
    if due is not None:
        dates.append({"label": "À rendre :", "timestamp": due, "dataid": dataid})
    return {
        "id": cmid,
        "instance": cmid - 100,
        "modname": kind,
        "name": name,
        "url": f"https://moodle.example.org/mod/{kind}/view.php?id={cmid}",
        "uservisible": visible,
        "dates": dates,
    }


def status(state: str, extension: int | None = None, team: str | None = None) -> dict[str, Any]:
    attempt: dict[str, Any] = {"submission": {"status": state}, "extensionduedate": extension}
    if team is not None:
        attempt["teamsubmission"] = {"status": team}
    return {"lastattempt": attempt, "warnings": []}


def plan(submit: str) -> dict[str, Any]:
    """A workshop's user plan whose task « submit » is ``submit`` ("1" done, "" not)."""
    phases = [
        {"code": 10, "tasks": [{"code": "intro", "completed": "1"}]},
        {"code": 20, "tasks": [{"code": "submit", "completed": submit}]},
    ]
    return {"userplan": {"phases": phases, "examples": []}, "warnings": []}


CONTENTS = [
    {
        "section": 1,
        "modules": [
            # An override already in the activity date, not yet submitted.
            module(101, "assign", "Projet 1 &amp; rapport", at(2026, 12, 22, 22, 59)),
            # An individual extension: its date wins; a draft is not submitted. No opening date.
            module(102, "assign", "Projet 2", at(2026, 12, 20, 22), opens=None),
            # A group assignment: the group's submission counts.
            module(103, "assign", "Projet 3", at(2026, 12, 18, 23)),
            # Long past, no extension: not read.
            module(104, "assign", "Projet 0", at(2026, 10, 1)),
            # Long past, but extended until after the window's start.
            module(105, "assign", "Rapport tardif", at(2026, 10, 1)),
            module(106, "assign", "Sans date"),
            module(107, "assign", "Pas encore ouvert", at(2026, 12, 23), visible=False),
            module(121, "quiz", "Test 1", at(2026, 12, 21, 10)),
            module(122, "quiz", "Test 2", at(2026, 12, 21, 11)),
            module(123, "quiz", "Test ancien", at(2026, 9, 2)),
            module(131, "choice", "Inscription", at(2026, 12, 24)),
            module(141, "workshop", "Atelier", at(2026, 12, 23)),
            module(151, "lesson", "Leçon 1", at(2026, 12, 24)),
            module(152, "lesson", "Leçon ancienne", at(2026, 9, 2)),
            module(161, "feedback", "Inscription à l'examen", at(2026, 12, 26)),
        ],
    }
]
STATUSES = {
    1: status("new"),
    2: status("draft", extension=at(2026, 12, 30, 10)),
    3: status("new", team="submitted"),
    4: status("new"),
    5: status("reopened", extension=at(2026, 12, 28, 12)),
}
ATTEMPTS = {21: [{"state": "abandoned"}, {"state": "inprogress"}], 22: [{"state": "finished"}]}


class FakeMoodle:
    """Answers by ``wsfunction``, and a file by its path (``files``); records every call (its
    form fields) and URL."""

    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []
        self.urls: list[str] = []
        self.files: dict[str, httpx2.Response] = {}
        self.answers: dict[str, Callable[[dict[str, str]], Any]] = {
            "core_webservice_get_site_info": lambda _: {"userid": 7, "sitename": "Moodle"},
            "core_enrol_get_users_courses": lambda _: [
                {"id": 10, "fullname": "Algèbre &amp; analyse", "visible": 1},
                {"id": 11, "fullname": "Cours caché", "visible": 0},
            ],
            "core_course_get_contents": lambda f: CONTENTS if f["courseid"] == "10" else [],
            "mod_assign_get_submission_status": lambda f: STATUSES[int(f["assignid"])],
            "mod_quiz_get_user_attempts": lambda f: {"attempts": ATTEMPTS[int(f["quizid"])]},
            "mod_workshop_get_user_plan": lambda _: plan("1"),
            "mod_lesson_get_user_timers": lambda _: {"timers": [], "warnings": []},
            "mod_feedback_get_feedback_access_information": lambda _: {"isalreadysubmitted": False},
        }

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        fields = dict(parse_qsl(request.content.decode()))
        self.calls.append(fields)
        self.urls.append(str(request.url))
        if request.url.path in self.files:
            return self.files[request.url.path]
        return httpx2.Response(200, json=self.answers[fields["wsfunction"]](fields))

    def client(self, courses: Courses = ALL, types: frozenset[DeadlineType] = TYPES) -> Moodle:
        transport = httpx2.MockTransport(self.handler)
        http = httpx2.Client(base_url="https://moodle.example.org", transport=transport)
        return Moodle(http, TOKEN, TZ, courses, types)


def test_each_deadline_at_the_user_s_time_and_whether_it_is_submitted() -> None:
    fake = FakeMoodle()
    found = {d.cmid: d for d in fake.client().deadlines(SINCE)}
    assert {cmid: (d.type, d.due, d.submitted) for cmid, d in found.items()} == {
        101: ("assign", datetime(2026, 12, 22, 22, 59, tzinfo=UTC), False),
        102: ("assign", datetime(2026, 12, 30, 10, tzinfo=UTC), False),
        103: ("assign", datetime(2026, 12, 18, 23, tzinfo=UTC), True),
        105: ("assign", datetime(2026, 12, 28, 12, tzinfo=UTC), False),
        121: ("quiz", datetime(2026, 12, 21, 10, tzinfo=UTC), False),
        122: ("quiz", datetime(2026, 12, 21, 11, tzinfo=UTC), True),
    }
    assert found[101].title == "Projet 1 & rapport"
    assert found[101].course == "Algèbre & analyse"
    assert found[101].url == "https://moodle.example.org/mod/assign/view.php?id=101"


@pytest.mark.parametrize(
    ("kind", "answer", "submitted"),
    [
        ("assign", status("submitted"), True),  # an individual assignment, the most common
        ("assign", {"warnings": []}, False),  # no attempt: Moodle leaves the key out
        ("assign", status("submitted", team="draft"), False),  # the group's submission counts
        ("quiz", {"attempts": [{"state": "submitted"}]}, True),
        ("quiz", {"attempts": [{"state": "abandoned"}, {"state": "finished"}]}, True),
        ("quiz", {"attempts": [{"state": "overdue"}]}, False),  # time up, not yet submitted
        ("quiz", {"attempts": []}, False),
        ("workshop", plan("1"), True),
        ("workshop", plan(""), False),  # another task done does not count
        ("lesson", {"timers": [{"completed": 0}, {"completed": 1}]}, True),
        ("lesson", {"timers": [{"completed": 0}]}, False),  # left before the end
        ("lesson", {"timers": []}, False),
        ("feedback", {"isalreadysubmitted": True}, True),
        ("feedback", {"isalreadysubmitted": False}, False),
    ],
)
def test_submitted_is_read_from_each_activity(
    kind: DeadlineType, answer: dict[str, Any], submitted: bool
) -> None:
    """Decision table of "submitted", one activity due at a time."""
    fake = FakeMoodle()
    fake.answers["core_course_get_contents"] = lambda _: [
        {"modules": [module(140, kind, "Remise", at(2026, 12, 22))]}
    ]
    for function in (
        "mod_assign_get_submission_status",
        "mod_quiz_get_user_attempts",
        "mod_workshop_get_user_plan",
        "mod_lesson_get_user_timers",
        "mod_feedback_get_feedback_access_information",
    ):
        fake.answers[function] = lambda _: answer
    [found] = fake.client(types=frozenset({kind})).deadlines(SINCE)
    assert found.submitted is submitted


def test_only_the_types_asked_are_read_the_closed_ones_not_asked() -> None:
    """By default only assignments and quizzes (the first test); here the other types."""
    fake = FakeMoodle()
    found = fake.client(types=frozenset({"workshop", "lesson", "feedback"})).deadlines(SINCE)
    assert {d.cmid: (d.type, d.due, d.submitted) for d in found} == {
        141: ("workshop", datetime(2026, 12, 23, tzinfo=UTC), True),
        151: ("lesson", datetime(2026, 12, 24, tzinfo=UTC), False),
        161: ("feedback", datetime(2026, 12, 26, tzinfo=UTC), False),
    }
    assert {call["wsfunction"] for call in fake.calls} == {
        "core_webservice_get_site_info",
        "core_enrol_get_users_courses",
        "core_course_get_contents",
        "mod_workshop_get_user_plan",
        "mod_lesson_get_user_timers",
        "mod_feedback_get_feedback_access_information",
    }
    lessons = [c["lessonid"] for c in fake.calls if c["wsfunction"] == "mod_lesson_get_user_timers"]
    assert lessons == ["51"]  # the closed lesson is not asked


def test_only_read_functions_the_token_in_the_body_hidden_courses_and_old_quizzes_skipped() -> None:
    fake = FakeMoodle()
    fake.client().deadlines(SINCE)
    assert {call["wsfunction"] for call in fake.calls} == READ_ONLY
    assert all(call["wstoken"] == TOKEN for call in fake.calls)
    assert not any(TOKEN in url for url in fake.urls)
    contents = [c for c in fake.calls if c["wsfunction"] == "core_course_get_contents"]
    assert [c["courseid"] for c in contents] == ["10"]  # not the hidden course
    assert contents[0]["options[0][name]"] == "excludecontents"
    quizzes = [c["quizid"] for c in fake.calls if c["wsfunction"] == "mod_quiz_get_user_attempts"]
    assert quizzes == ["21", "22"]  # the closed quiz is not asked


def test_moodle_s_refusal_and_absence_raise() -> None:
    fake = FakeMoodle()
    refusal = {"exception": "moodle_exception", "errorcode": "invalidtoken", "message": "Jeton"}
    fake.answers["core_webservice_get_site_info"] = lambda _: refusal
    with pytest.raises(MoodleError) as refused:
        fake.client().deadlines(SINCE)
    assert refused.value.code == "invalidtoken"

    def answer(response: httpx2.Response | Exception) -> Moodle:
        def handler(request: httpx2.Request) -> httpx2.Response:
            if isinstance(response, Exception):
                raise response
            return response

        http = httpx2.Client(base_url="https://m.example", transport=httpx2.MockTransport(handler))
        return Moodle(http, TOKEN, TZ)

    for response, reason in (
        (httpx2.Response(503), "HTTP 503"),
        (httpx2.Response(200, text="<html>Maintenance</html>"), "réponse illisible"),
        (httpx2.ConnectError("refused"), "ConnectError"),
    ):
        with pytest.raises(MoodleUnavailableError, match=reason):
            answer(response).deadlines(SINCE)


def test_a_failure_in_the_middle_returns_nothing() -> None:
    fake = FakeMoodle()
    refusal = {"exception": "required_capability_exception", "errorcode": "nopermissions"}
    fake.answers["mod_quiz_get_user_attempts"] = lambda _: refusal
    with pytest.raises(MoodleError, match="mod_quiz_get_user_attempts: nopermissions"):
        fake.client().deadlines(SINCE)


def test_courses_kept_by_id_and_end_date_every_visible_one_by_default() -> None:
    now = int(time.time())
    fake = FakeMoodle()
    fake.answers["core_enrol_get_users_courses"] = lambda _: [
        {"id": 10, "fullname": "Fini", "shortname": "A", "visible": 1, "enddate": now - 60},
        {"id": 11, "fullname": "Caché", "shortname": "B", "visible": 0},
        {"id": 12, "fullname": "Sans fin", "shortname": "C", "visible": 1, "enddate": 0},
        {"id": 13, "fullname": "En cours", "shortname": "D", "visible": 1, "enddate": now + 3600},
    ]

    def ids(courses: Courses) -> list[int]:
        return [c["id"] for c in fake.client(courses).courses()]

    assert ids(Courses()) == [10, 12, 13]
    assert ids(Courses(skip_ended=True)) == [12, 13]
    assert ids(Courses(include=frozenset({10, 11, 13}))) == [10, 13]  # never a hidden one
    assert ids(Courses(exclude=frozenset({12}))) == [10, 13]
    assert ids(Courses(frozenset({12, 13}), frozenset({13}), skip_ended=True)) == [12]
    fake.calls.clear()
    fake.client(Courses(exclude=frozenset({10}))).deadlines(SINCE)
    contents = [c["courseid"] for c in fake.calls if c["wsfunction"] == "core_course_get_contents"]
    assert contents == ["12", "13"]
