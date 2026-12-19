"""Moodle's web service (``POST /webservice/rest/server.php``, the user's token): reads only.

The deadlines are the assignments (``assign``) and quizzes (``quiz``) the user can open in their
visible courses, at the user's own time: the activity dates of the course page
(``core_course_get_contents``) already apply the user's and their groups' overrides, and an
assignment's individual extension (``mod_assign_get_submission_status``) comes on top. Whether
it is submitted is asked to each activity: an assignment is submitted when its submission (its
group's, for a group assignment) has the status ``submitted``; a quiz when one of its attempts
is finished (or submitted). Leaving Moodle's to-do list is never taken as a submission.
"""

import html
from datetime import UTC, datetime
from typing import Any, Literal

import httpx2
from pydantic import AwareDatetime, BaseModel

DUE = {"assign": "duedate", "quiz": "timeclose"}
"""The activity date (``dataid``) that is the deadline, by type."""
OPENS = {"quiz": "timeopen"}
"""The activity date (``dataid``) before which it cannot be done, by type (optional in Moodle).
Not an assignment's ``allowsubmissionsfromdate``: it only opens submissions, and the student can
usually read the assignment and work on it before."""
DONE_ATTEMPTS = frozenset({"finished", "submitted"})


class MoodleUnavailableError(Exception):
    """Moodle did not answer (network, HTTP status, an answer that is not JSON)."""


class MoodleError(Exception):
    """Moodle answered a call with an exception (``errorcode``, e.g. ``invalidtoken``)."""

    def __init__(self, function: str, code: str) -> None:
        super().__init__(f"{function}: {code}")
        self.function = function
        self.code = code


class Deadline(BaseModel):
    cmid: int
    """The course module id (``mod/<type>/view.php?id=<cmid>``): stable."""
    type: Literal["assign", "quiz"]
    title: str
    course: str
    url: str
    due: AwareDatetime
    """The user's exact due time (overrides and individual extension included)."""
    submitted: bool
    opens: AwareDatetime | None = None
    """When a quiz opens, if Moodle sets it (``OPENS``). Always ``None`` for an assignment."""


class Moodle:
    def __init__(self, http: httpx2.Client, token: str) -> None:
        """``http``: a client with the site's base URL. The token goes in the body of each call,
        never in a URL."""
        self._http = http
        self._token = token

    def deadlines(self, since: datetime) -> list[Deadline]:
        """The deadlines due from ``since`` on. Any failure raises: a partial read is never
        returned."""
        user = self._call("core_webservice_get_site_info")["userid"]
        courses = self._call("core_enrol_get_users_courses", userid=user)
        found: list[Deadline] = []
        for course in courses:
            if not course.get("visible", 1):  # a hidden course: its students cannot open it
                continue
            sections = self._call(
                "core_course_get_contents",
                courseid=course["id"],
                options=[{"name": "excludecontents", "value": 1}],
            )
            for section in sections:
                for module in section.get("modules", []):
                    deadline = self._deadline(module, _text(course["fullname"]), since)
                    if deadline is not None:
                        found.append(deadline)
        return found

    def _deadline(self, module: dict[str, Any], course: str, since: datetime) -> Deadline | None:
        kind = module.get("modname")
        if kind not in DUE or not module.get("uservisible"):
            return None
        dates = {d["dataid"]: d["timestamp"] for d in module.get("dates", [])}
        due = dates.get(DUE[kind], 0)
        if not due:  # no deadline
            return None
        if kind == "assign":  # asked even when past: an extension can move it
            status = self._call("mod_assign_get_submission_status", assignid=module["instance"])
            attempt = status.get("lastattempt") or {}
            submission = attempt.get("teamsubmission") or attempt.get("submission") or {}
            submitted = submission.get("status") == "submitted"
            due = attempt.get("extensionduedate") or due
        elif datetime.fromtimestamp(due, UTC) < since:
            return None
        else:
            attempts = self._call(
                "mod_quiz_get_user_attempts", quizid=module["instance"], status="all"
            )["attempts"]
            submitted = any(a["state"] in DONE_ATTEMPTS for a in attempts)
        if datetime.fromtimestamp(due, UTC) < since:
            return None
        opens = dates.get(OPENS[kind]) if kind in OPENS else None
        return Deadline(
            cmid=module["id"],
            type=kind,
            title=_text(module["name"]),
            course=course,
            url=module["url"],
            due=datetime.fromtimestamp(due, UTC),
            submitted=submitted,
            opens=datetime.fromtimestamp(opens, UTC) if opens else None,
        )

    def _call(self, function: str, **params: Any) -> Any:
        data: dict[str, Any] = {}
        _flatten("", params, data)
        data |= {"wstoken": self._token, "wsfunction": function, "moodlewsrestformat": "json"}
        try:
            response = self._http.post("/webservice/rest/server.php", data=data)
            response.raise_for_status()
            result = response.json()
        except httpx2.HTTPStatusError as exc:
            raise MoodleUnavailableError(f"HTTP {exc.response.status_code}") from exc
        except httpx2.HTTPError as exc:
            raise MoodleUnavailableError(type(exc).__name__) from exc
        except ValueError as exc:  # maintenance page, ...
            raise MoodleUnavailableError("réponse illisible") from exc
        if isinstance(result, dict) and "exception" in result:
            raise MoodleError(function, str(result.get("errorcode")))
        return result


def _flatten(prefix: str, value: Any, out: dict[str, Any]) -> None:
    """Moodle's REST form: ``courseids[0]=1``, ``options[0][name]=x``."""
    if isinstance(value, dict):
        for key, item in value.items():
            _flatten(f"{prefix}[{key}]" if prefix else key, item, out)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _flatten(f"{prefix}[{index}]", item, out)
    else:
        out[prefix] = value


def _text(value: str) -> str:
    """Moodle's formatted names carry HTML entities (``&amp;``)."""
    return html.unescape(value).strip()
