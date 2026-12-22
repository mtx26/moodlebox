"""Moodle's web service (``POST /webservice/rest/server.php``) and its files (``POST
/webservice/pluginfile.php/...``), with the user's token in the body of each request.

moodlebox reads, and writes one thing only: the text of an assignment submission (``submit``),
which the MCP server offers every client when ``MOODLEBOX_ALLOW_SUBMIT`` is set.

The deadlines are the activities of the types read (``DUE``; by default assignments and
quizzes) the user can open in the courses ``Courses`` keeps, at the user's own time: the
activity dates of the course page (``core_course_get_contents``) already apply the user's and
their groups' overrides, and an assignment's individual extension
(``mod_assign_get_submission_status``) comes on top. Whether it is submitted is asked to each
activity: an assignment is submitted when its submission (its group's, for a group assignment)
has the status ``submitted``; the other types, ``_submitted``. Leaving Moodle's to-do list is
never taken as a submission.

The other reads, for the MCP tools, return what a model needs: Moodle's HTML as text
(``moodlebox.text``), times in ISO 8601 in the configured time zone.
"""

import html
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

import httpx2
from pydantic import AwareDatetime, BaseModel

from moodlebox.language import texts
from moodlebox.text import file_text, html_text

DeadlineType = Literal["assign", "quiz", "workshop", "lesson", "feedback"]
DUE: dict[DeadlineType, str] = {
    "assign": "duedate",
    "quiz": "timeclose",
    "workshop": "submissionend",
    "lesson": "deadline",
    "feedback": "timeclose",
}
"""The activity date (``dataid``) that is the deadline, by type: the types whose submission an
activity states plainly. Not a forum's due date: its work is a number of posts, which Moodle
does not state as submitted; nor a choice's closing date: the answer is no longer read once it
closes."""
TYPES: frozenset[DeadlineType] = frozenset({"assign", "quiz"})
"""The types read by default."""
DONE_ATTEMPTS = frozenset({"finished", "submitted"})
READS = frozenset({"page", "resource", "url", "folder", "label", "forum", "quiz"})
"""The activity types ``read`` opens."""
RECENT = 5
"""The discussions read per forum by default, the latest first: a forum's (``read``), each
course's announcements (``announcements``)."""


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
    type: DeadlineType
    title: str
    course: str
    url: str
    due: AwareDatetime
    """The user's exact due time (overrides and individual extension included)."""
    submitted: bool


@dataclass(frozen=True)
class Courses:
    """The user's visible courses moodlebox reads; by default all, past ones included."""

    include: frozenset[int] = frozenset()
    """Only these course ids; empty: every course."""
    exclude: frozenset[int] = frozenset()
    skip_ended: bool = False
    """Leave out a course whose end date (``enddate``, 0: none) is past."""

    def keeps(self, course: dict[str, Any], now: datetime) -> bool:
        end = course.get("enddate") or 0
        return (
            bool(course.get("visible", 1))  # a hidden course: its students cannot open it
            and (not self.include or course["id"] in self.include)
            and course["id"] not in self.exclude
            and not (self.skip_ended and end and datetime.fromtimestamp(end, UTC) < now)
        )


class Moodle:
    def __init__(
        self,
        http: httpx2.Client,
        token: str,
        tz: ZoneInfo,
        courses: Courses = Courses(),
        types: frozenset[DeadlineType] = TYPES,
    ) -> None:
        """``http``: a client with the site's base URL, shared by the synchronisations and the
        MCP tools. The token goes in the body of each request, never in a URL. ``tz``: the time
        zone of the times the reads return. ``courses``: the courses every read covers.
        ``types``: the deadline types read."""
        self._http = http
        self._token = token
        self._tz = tz
        self._kept = courses
        self.types = [kind for kind in DUE if kind in types]
        """The deadline types read, in ``DUE``'s order: the MCP server names them in this
        order."""

    def deadlines(self, since: datetime) -> list[Deadline]:
        """The deadlines due from ``since`` on. Any failure raises: a partial read is never
        returned."""
        found: list[Deadline] = []
        for course in self._courses():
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

    def courses(self) -> list[dict[str, Any]]:
        return [
            {
                "id": course["id"],
                "name": _text(course["fullname"]),
                "short_name": _text(course["shortname"]),
                "start": self._time(course.get("startdate")),
                "end": self._time(course.get("enddate")),
            }
            for course in self._courses()
        ]

    def contents(self, course: int, descriptions: bool) -> list[dict[str, Any]]:
        """The sections that hold an activity the user can open (or, with ``descriptions``, a
        text)."""
        found = []
        sections = self._call(
            "core_course_get_contents",
            courseid=course,
            options=[{"name": "excludecontents", "value": 1}],
        )
        for section in sections:
            activities = []
            for module in section.get("modules", []):
                if not module.get("uservisible"):
                    continue
                activity = {
                    "cmid": module["id"],
                    "type": module["modname"],
                    "name": _text(module["name"]),
                }
                if descriptions:
                    activity["description"] = html_text(module.get("description"))
                activities.append(activity)
            summary = html_text(section.get("summary")) if descriptions else ""
            if activities or summary:
                text = {"summary": summary} if descriptions else {}
                found.append({"name": _text(section["name"]), **text, "activities": activities})
        return found

    def read(self, cmid: int, limit: int = RECENT) -> dict[str, Any]:
        """What activity ``cmid`` holds (``READS``), a forum's ``limit`` latest discussions;
        ``ValueError`` for another type."""
        module = self._module(cmid)
        kind = module["modname"]
        if kind == "assign":
            raise ValueError(texts().assignment_read)
        if kind not in READS:
            raise ValueError(texts().activity_unread.format(type=kind))
        found: dict[str, Any] = {"cmid": cmid, "type": kind, "name": _text(module["name"])}
        if kind == "page":
            page = self._instance("mod_page_get_pages_by_courses", "pages", module)
            found["text"] = html_text(page.get("content"))
        elif kind == "forum":
            found["discussions"] = self._discussions(module["instance"], limit)
        elif kind == "quiz":
            quiz = self._instance("mod_quiz_get_quizzes_by_courses", "quizzes", module)
            attempts = self._call(
                "mod_quiz_get_user_attempts", quizid=module["instance"], status="all"
            )["attempts"]
            found |= {
                "text": html_text(quiz.get("intro")),
                "time_limit_minutes": (quiz.get("timelimit") or 0) // 60 or None,
                "attempts_allowed": quiz.get("attempts") or None,  # 0: unlimited
                "attempts": [
                    {"state": a["state"], "finished": self._time(a.get("timefinish"))}
                    for a in attempts
                ],
            }
        else:  # as the course page lists it: its description, files or link
            sections = self._call(
                "core_course_get_contents",
                courseid=module["course"],
                options=[{"name": "cmid", "value": cmid}],
            )
            listed = _find((m for s in sections for m in s.get("modules", [])), "id", cmid)
            contents = listed.get("contents", [])
            found["text"] = html_text(listed.get("description"))
            if kind in ("resource", "folder"):
                found["files"] = _files(c for c in contents if c["type"] == "file")
            if kind == "url":
                found["link"] = next((c["fileurl"] for c in contents if c["type"] == "url"), None)
        return found

    def file_text(self, url: str) -> str:
        """The text of a file of the site, by its URL as Moodle gives it:
        ``<site>/webservice/pluginfile.php/...`` or ``<site>/pluginfile.php/...``. It is asked to
        the site's ``webservice/pluginfile.php``, the token in the body. Any other URL, or one
        whose path has a ``.`` or ``..`` segment or a backslash, percent-encoded or not:
        ``ValueError``, nothing is asked. The file is held whole in memory."""
        site = str(self._http.base_url).rstrip("/")
        # httpx2 or the site would resolve such a path out of pluginfile.php, with the token.
        decoded = unquote(urlsplit(url).path)
        segments = decoded.split("/")
        if (
            not url.startswith((f"{site}/webservice/pluginfile.php/", f"{site}/pluginfile.php/"))
            or "\\" in decoded
            or "." in segments
            or ".." in segments
        ):
            raise ValueError(texts().outside_site)
        path = url.removeprefix(site).removeprefix("/webservice")
        try:
            response = self._http.post(f"/webservice{path}", data={"token": self._token})
        except httpx2.HTTPError as exc:
            raise MoodleUnavailableError(type(exc).__name__) from exc
        kind = response.headers.get("content-type", "").partition(";")[0].strip()
        if kind == "application/json":  # Moodle's refusal: {"errorcode": ..., ...}
            try:
                refusal = response.json()
            except ValueError as exc:
                raise MoodleUnavailableError(texts().unreadable) from exc
            if not isinstance(refusal, dict):
                raise MoodleUnavailableError(texts().unreadable)
            raise MoodleError("pluginfile", str(refusal.get("errorcode")))
        if response.is_error:
            raise MoodleUnavailableError(f"HTTP {response.status_code}")
        return file_text(response.content, kind)

    def assignment(self, cmid: int) -> dict[str, Any]:
        """Assignment ``cmid``: its instructions and the user's submission; ``ValueError`` for
        another activity. Without a due time: the deadlines hold the only one."""
        module = self._assignment(cmid)
        courses = self._call("mod_assign_get_assignments", courseids=[module["course"]])
        found = _find((a for c in courses["courses"] for a in c["assignments"]), "cmid", cmid)
        enabled = ("assignsubmission", "enabled", "1")
        return {
            "cmid": cmid,
            "name": _text(found["name"]),
            "instructions": html_text(found.get("intro")),
            "files": _files(found.get("introattachments", [])),
            "accepts": [
                c["plugin"]
                for c in found.get("configs", [])
                if (c["subtype"], c["name"], c["value"]) == enabled and c["plugin"] != "comments"
            ],
            "requires_submit": bool(found.get("submissiondrafts")),
            "statement": html_text(found.get("submissionstatement")) or None,
            "submission": self._submission(module["instance"]),
        }

    def submit(self, cmid: int, text_html: str, final: bool) -> dict[str, Any]:
        """Save ``text_html`` as the online text of assignment ``cmid``'s submission, replacing
        it; with ``final``, then submit it for grading, accepting the submission statement.
        Returns Moodle's warnings (a save that failed: nothing is submitted) and the submission
        as it is then."""
        assign = self._assignment(cmid)["instance"]
        text = {"text": text_html, "format": 1, "itemid": 0}  # HTML, no embedded file
        warnings = self._call(
            "mod_assign_save_submission",
            assignmentid=assign,
            plugindata={"onlinetext_editor": text},
        )
        if final and not warnings:
            warnings = self._call(
                "mod_assign_submit_for_grading", assignmentid=assign, acceptsubmissionstatement=1
            )
        return {
            "warnings": [w.get("message") for w in warnings],
            "submission": self._submission(assign),
        }

    def grades(self, course: int) -> list[dict[str, Any]]:
        report = self._call(
            "gradereport_user_get_grade_items", courseid=course, userid=self._user()
        )
        return [
            {
                "name": _text(item["itemname"]) if item.get("itemname") else None,
                "type": item.get("itemmodule") or item["itemtype"],
                "cmid": item.get("cmid"),
                "grade": _formatted(item.get("gradeformatted")),
                "range": _formatted(item.get("rangeformatted")),
                "percentage": _formatted(item.get("percentageformatted")),
                "weight": _formatted(item.get("weightformatted")),
                "feedback": html_text(item.get("feedback")) or None,
            }
            for user in report["usergrades"]
            for item in user["gradeitems"]
        ]

    def course_grades(self) -> list[dict[str, Any]]:
        names = {course["id"]: _text(course["fullname"]) for course in self._courses()}
        grades = self._call("gradereport_overview_get_course_grades", userid=self._user())
        return [
            {"course_id": g["courseid"], "course": names.get(g["courseid"]), "grade": g["grade"]}
            for g in grades["grades"]
        ]

    def announcements(self, course: int | None, limit: int = RECENT) -> list[dict[str, Any]]:
        """The ``limit`` latest discussions of each course's announcements forum (``news``), the
        latest first."""
        names = {c["id"]: _text(c["fullname"]) for c in self._courses()}
        forums = self._call(
            "mod_forum_get_forums_by_courses",
            courseids=list(names) if course is None else [course],
        )
        found = [
            {"course": names.get(forum["course"]), **discussion}
            for forum in forums
            if forum["type"] == "news"
            for discussion in self._discussions(forum["id"], limit)
        ]
        return sorted(found, key=lambda d: datetime.fromisoformat(d["time"]), reverse=True)

    def discussion(self, discussion: int) -> list[dict[str, Any]]:
        posts = self._call(
            "mod_forum_get_discussion_posts",
            discussionid=discussion,
            sortby="created",
            sortdirection="ASC",
        )["posts"]
        return [
            {
                "author": (post.get("author") or {}).get("fullname"),
                "time": self._time(post["timecreated"]),
                "subject": _text(post["subject"]),
                "text": html_text(post.get("message")),
                "files": _files(post.get("attachments", [])),
            }
            for post in posts
        ]

    def notifications(self, limit: int) -> dict[str, Any]:
        found = self._call(
            "message_popup_get_popup_notifications",
            useridto=self._user(),
            newestfirst=1,
            limit=limit,
            offset=0,
        )
        return {
            "unread": found.get("unreadcount"),
            "notifications": [
                {
                    "subject": _text(n["subject"]),
                    "text": html_text(n.get("smallmessage")),
                    "time": self._time(n["timecreated"]),
                    "read": bool(n.get("read")),
                    "url": n.get("contexturl"),
                }
                for n in found["notifications"]
            ],
        }

    def _user(self) -> int:
        user: int = self._call("core_webservice_get_site_info")["userid"]
        return user

    def _courses(self) -> list[dict[str, Any]]:
        """The courses the user is enrolled in that ``Courses`` keeps."""
        courses = self._call("core_enrol_get_users_courses", userid=self._user())
        now = datetime.now(UTC)
        return [course for course in courses if self._kept.keeps(course, now)]

    def _module(self, cmid: int) -> dict[str, Any]:
        module: dict[str, Any] = self._call("core_course_get_course_module", cmid=cmid)["cm"]
        return module

    def _assignment(self, cmid: int) -> dict[str, Any]:
        """Course module ``cmid``, an assignment: another type's instance is no assignment's id."""
        module = self._module(cmid)
        if module["modname"] != "assign":
            raise ValueError(texts().not_assignment.format(cmid=cmid, type=module["modname"]))
        return module

    def _instance(self, function: str, key: str, module: dict[str, Any]) -> dict[str, Any]:
        """Activity ``module`` as ``mod_<type>_get_<types>_by_courses`` describes it."""
        listed = self._call(function, courseids=[module["course"]])[key]
        return _find(listed, "coursemodule", module["id"])

    def _discussions(self, forum: int, limit: int) -> list[dict[str, Any]]:
        """The first ``limit`` discussions of ``forum`` in Moodle's order (latest post first)."""
        found = self._call("mod_forum_get_forum_discussions", forumid=forum, page=0, perpage=limit)
        return [
            {
                "id": d["discussion"],
                "subject": _text(d["subject"]),
                "author": d.get("userfullname"),
                "time": self._time(d["created"]),
                "replies": d.get("numreplies"),
                "text": html_text(d.get("message")),
                "files": _files(d.get("attachments", [])),
            }
            for d in found["discussions"]
        ]

    def _submission(self, assign: int) -> dict[str, Any]:
        """The user's submission to assignment instance ``assign`` (``_own``): its status, last
        change, online text and files, and its grading status."""
        status = self._call("mod_assign_get_submission_status", assignid=assign)
        submission = _own(status)
        plugins = submission.get("plugins", [])
        return {
            "status": submission.get("status"),
            "modified": self._time(submission.get("timemodified")),
            "text": "\n\n".join(
                html_text(field["text"])
                for plugin in plugins
                for field in plugin.get("editorfields", [])
                if field.get("text")
            ),
            "files": _files(
                file
                for plugin in plugins
                for area in plugin.get("fileareas", [])
                for file in area.get("files", [])
            ),
            "grading": (status.get("lastattempt") or {}).get("gradingstatus"),
        }

    def _deadline(self, module: dict[str, Any], course: str, since: datetime) -> Deadline | None:
        kind = module.get("modname")
        if kind not in self.types or not module.get("uservisible"):
            return None
        dates = {d["dataid"]: d["timestamp"] for d in module.get("dates", [])}
        due = dates.get(DUE[kind], 0)
        if not due:  # no deadline
            return None
        if kind == "assign":  # asked even when past: an extension can move it
            status = self._call("mod_assign_get_submission_status", assignid=module["instance"])
            submitted = _own(status).get("status") == "submitted"
            due = (status.get("lastattempt") or {}).get("extensionduedate") or due
        elif datetime.fromtimestamp(due, UTC) < since:
            return None
        else:
            submitted = self._submitted(kind, module["instance"])
        if datetime.fromtimestamp(due, UTC) < since:
            return None
        return Deadline(
            cmid=module["id"],
            type=kind,
            title=_text(module["name"]),
            course=course,
            url=module["url"],
            due=datetime.fromtimestamp(due, UTC),
            submitted=submitted,
        )

    def _submitted(self, kind: DeadlineType, instance: int) -> bool:
        """Whether the user handed in activity ``instance`` (not an assignment), as it says."""
        if kind == "quiz":  # an attempt finished; one in progress or abandoned does not count
            attempts = self._call("mod_quiz_get_user_attempts", quizid=instance, status="all")
            return any(a["state"] in DONE_ATTEMPTS for a in attempts["attempts"])
        if kind == "workshop":  # the plan's task « submit »: a workshop's submission has no draft
            plan = self._call("mod_workshop_get_user_plan", workshopid=instance)["userplan"]
            # "completed": "1" done, "" not done or still open (a boolean as text).
            return any(
                t["code"] == "submit" and t["completed"] for p in plan["phases"] for t in p["tasks"]
            )
        if kind == "lesson":  # a timer is completed once the lesson's end is reached
            timers = self._call("mod_lesson_get_user_timers", lessonid=instance)["timers"]
            return any(t["completed"] for t in timers)
        access = self._call("mod_feedback_get_feedback_access_information", feedbackid=instance)
        return bool(access["isalreadysubmitted"])

    def _time(self, timestamp: int | None) -> str | None:
        """A Moodle time (0: none) in ISO 8601, in the configured time zone."""
        return datetime.fromtimestamp(timestamp, self._tz).isoformat() if timestamp else None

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
            raise MoodleUnavailableError(texts().unreadable) from exc
        if isinstance(result, dict) and "exception" in result:
            raise MoodleError(function, str(result.get("errorcode")))
        return result


def _own(status: dict[str, Any]) -> dict[str, Any]:
    """The user's submission in ``mod_assign_get_submission_status``: their group's for a group
    assignment."""
    attempt = status.get("lastattempt") or {}
    submission: dict[str, Any] = attempt.get("teamsubmission") or attempt.get("submission") or {}
    return submission


def _find(listed: Iterable[dict[str, Any]], key: str, cmid: int) -> dict[str, Any]:
    """The activity of a Moodle list whose ``key`` is ``cmid``; ``ValueError`` if the list leaves
    it out."""
    found = next((item for item in listed if item[key] == cmid), None)
    if found is None:
        raise ValueError(texts().missing.format(cmid=cmid))
    return found


def _files(files: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Files as ``moodle_file_text`` reads them: their name (with its folder) and URL."""
    return [
        {
            "name": (f.get("filepath") or "/").lstrip("/") + f["filename"],
            "url": f.get("fileurl") or f.get("url"),
        }
        for f in files
    ]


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


def _formatted(value: str | None) -> str | None:
    """A grade report value (HTML entities, e.g. ``&ndash;``); ``None`` when absent."""
    return _text(value) if value else None
