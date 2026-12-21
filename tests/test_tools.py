"""The MCP tools that read Moodle, over a simulated Moodle: what each returns, times in Brussels
time, the due time from moodlebox's state, Moodle's errors as tool errors with their code, files
read from the site only, the token never in a URL nor an error; and the assignment submission."""

import io
import logging
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio
import httpx2
import pytest
from mcp import Client
from mcp.types import CallToolResult
from pypdf import PdfReader, PdfWriter
from test_moodle import TOKEN, TZ, FakeMoodle, at

from moodlebox.moodle import Deadline
from moodlebox.server import build
from moodlebox.service import State
from moodlebox.text import file_text

SITE = "https://moodle.example.org"
FILES = f"{SITE}/webservice/pluginfile.php"
READS = [
    "moodle_deadlines",
    "moodle_courses",
    "moodle_course_contents",
    "moodle_read",
    "moodle_file_text",
    "moodle_assignment",
    "moodle_grades",
    "moodle_announcements",
    "moodle_discussion",
    "moodle_notifications",
]


async def _use(
    fake: FakeMoodle, path: Path, tool: str, arguments: dict[str, Any], allow_submit: bool = False
) -> Any:
    async with Client(build(path, TZ, fake.client(), allow_submit)) as client:
        if tool == "tools/list":
            return (await client.list_tools()).tools
        return await client.call_tool(tool, arguments)


def use(fake: FakeMoodle, path: Path, tool: str, **arguments: Any) -> CallToolResult:
    """Call ``tool`` as a client in process (none of Lia's or claude.ai's rights)."""
    result: CallToolResult = anyio.run(_use, fake, path / "state.json", tool, arguments)
    return result


def read(fake: FakeMoodle, path: Path, tool: str, **arguments: Any) -> Any:
    result = use(fake, path, tool, **arguments)
    assert not result.is_error, result.content
    return result.structured_content


def refused(fake: FakeMoodle, path: Path, tool: str, **arguments: Any) -> str:
    """The error the model reads, after the SDK's « Error executing tool <tool>: »."""
    result = use(fake, path, tool, **arguments)
    assert result.is_error
    text: str = getattr(result.content[0], "text", "")
    assert text.startswith(f"Error executing tool {tool}: ")
    return text.removeprefix(f"Error executing tool {tool}: ")


def called(fake: FakeMoodle, function: str) -> list[dict[str, str]]:
    return [c for c in fake.calls if c.get("wsfunction") == function]


def test_the_submission_is_listed_only_when_allowed_and_the_read_tools_are_read_only(
    tmp_path: Path,
) -> None:
    path = tmp_path / "state.json"
    assert [t.name for t in anyio.run(_use, FakeMoodle(), path, "tools/list", {})] == READS
    called = anyio.run(_use, FakeMoodle(), path, "moodle_submit_assignment", {"cmid": 408})
    assert called.is_error  # unknown tool: not even callable
    tools = anyio.run(_use, FakeMoodle(), path, "tools/list", {}, True)
    assert [t.name for t in tools] == [*READS, "moodle_submit_assignment"]
    *reads, submit = tools
    assert all(t.annotations and t.annotations.read_only_hint for t in reads)
    assert submit.annotations and not submit.annotations.read_only_hint


def test_courses_are_the_visible_ones_with_their_dates_in_brussels(tmp_path: Path) -> None:
    fake = FakeMoodle()
    fake.answers["core_enrol_get_users_courses"] = lambda _: [
        {
            "id": 10,
            "fullname": "Algèbre &amp; analyse",
            "shortname": "MATH-101",
            "visible": 1,
            "startdate": at(2026, 9, 14, 22),
            "enddate": at(2027, 1, 31, 23),
        },
        {"id": 11, "fullname": "Caché", "shortname": "X", "visible": 0, "startdate": 0},
        {"id": 12, "fullname": "Sans dates", "shortname": "Y", "startdate": 0, "enddate": 0},
    ]
    assert read(fake, tmp_path, "moodle_courses") == {
        "courses": [
            {
                "id": 10,
                "name": "Algèbre & analyse",
                "short_name": "MATH-101",
                "start": "2026-09-15T00:00:00+02:00",
                "end": "2027-02-01T00:00:00+01:00",
            },
            {"id": 12, "name": "Sans dates", "short_name": "Y", "start": None, "end": None},
        ]
    }
    assert called(fake, "core_enrol_get_users_courses")[0]["userid"] == "7"


SECTIONS = [
    {
        "name": "Généralités",
        "summary": "<p>Bienvenue &amp; <b>bon</b> travail</p>",
        "modules": [
            {"id": 301, "modname": "forum", "name": "Annonces", "uservisible": True},
            {
                "id": 302,
                "modname": "page",
                "name": "Plan &amp; règles",
                "uservisible": True,
                "description": "<p>À lire<br>avant la séance</p>",
            },
            {"id": 303, "modname": "quiz", "name": "Test caché", "uservisible": False},
        ],
    },
    {"name": "Semaine 1", "summary": "", "modules": []},
    {"name": "Semaine 2", "summary": "<ul><li>Lire le chapitre 2</li><li>TP 2</li></ul>"},
]


def test_a_course_s_sections_and_activities_with_or_without_descriptions(tmp_path: Path) -> None:
    fake = FakeMoodle()
    fake.answers["core_course_get_contents"] = lambda _: SECTIONS
    activities = [
        {"cmid": 301, "type": "forum", "name": "Annonces"},
        {"cmid": 302, "type": "page", "name": "Plan & règles"},
    ]
    assert read(fake, tmp_path, "moodle_course_contents", course_id=10) == {
        "sections": [{"name": "Généralités", "activities": activities}]
    }
    (call,) = called(fake, "core_course_get_contents")
    assert (call["courseid"], call["options[0][name]"]) == ("10", "excludecontents")

    described = read(fake, tmp_path, "moodle_course_contents", course_id=10, descriptions=True)
    assert described == {
        "sections": [
            {
                "name": "Généralités",
                "summary": "Bienvenue & bon travail",
                "activities": [
                    {**activities[0], "description": ""},
                    {**activities[1], "description": "À lire\navant la séance"},
                ],
            },
            {"name": "Semaine 2", "summary": "- Lire le chapitre 2\n- TP 2", "activities": []},
        ]
    }


MODULES = {
    401: ("page", 1, "Plan du cours"),
    402: ("resource", 2, "Slides"),
    403: ("url", 3, "Article"),
    404: ("folder", 4, "TP"),
    405: ("label", 5, "Info"),
    406: ("forum", 6, "Forum"),
    407: ("quiz", 7, "Test 1"),
    408: ("assign", 8, "Projet 1"),
    409: ("choice", 9, "Sondage"),
}
LISTED: dict[int, dict[str, Any]] = {
    402: {
        "description": "<p>Les slides</p>",
        "contents": [
            {
                "type": "file",
                "filename": "cours1.pdf",
                "filepath": "/",
                "fileurl": f"{FILES}/55/mod_resource/content/1/cours1.pdf?forcedownload=1",
            }
        ],
    },
    403: {"contents": [{"type": "url", "filename": "Lien", "fileurl": "https://example.org/a"}]},
    404: {
        "contents": [
            {"type": "file", "filename": "a.pdf", "filepath": "/", "fileurl": f"{FILES}/56/a.pdf"},
            {"type": "file", "filename": "b.txt", "filepath": "/td/", "fileurl": f"{FILES}/56/b"},
        ]
    },
    405: {"description": "<p>Examen le <strong>15 janvier</strong></p>"},
}


def module_answers(fake: FakeMoodle) -> None:
    def module(fields: dict[str, str]) -> dict[str, Any]:
        cmid = int(fields["cmid"])
        kind, instance, name = MODULES[cmid]
        cm = {"id": cmid, "course": 10, "modname": kind, "instance": instance, "name": name}
        return {"cm": cm, "warnings": []}

    def contents(fields: dict[str, str]) -> list[dict[str, Any]]:
        assert fields["options[0][name]"] == "cmid"
        cmid = int(fields["options[0][value]"])
        return [{"name": "Section", "modules": [{"id": cmid, **LISTED.get(cmid, {})}]}]

    fake.answers |= {
        "core_course_get_course_module": module,
        "core_course_get_contents": contents,
        "mod_page_get_pages_by_courses": lambda _: {
            "pages": [
                {"coursemodule": 499, "content": "<p>Une autre page</p>"},
                {
                    "coursemodule": 401,
                    "content": "<h2>Plan</h2><ul><li>Ch. 1</li><li>Ch. 2</li></ul>",
                },
            ]
        },
        "mod_forum_get_forum_discussions": lambda _: {
            "discussions": [
                {
                    "discussion": 77,
                    "subject": "Examen &amp; révisions",
                    "message": "<p>Questions ici</p>",
                    "userfullname": "Prof",
                    "created": at(2026, 12, 18, 9),
                    "numreplies": 3,
                }
            ]
        },
        "mod_quiz_get_quizzes_by_courses": lambda _: {
            "quizzes": [
                {"coursemodule": 407, "intro": "<p>Sans calculatrice</p>", "timelimit": 1800}
            ]
        },
        "mod_quiz_get_user_attempts": lambda _: {
            "attempts": [{"state": "finished", "timefinish": at(2026, 12, 10, 14)}]
        },
    }


def test_read_opens_each_kind_of_activity(tmp_path: Path) -> None:
    fake = FakeMoodle()
    module_answers(fake)
    base = {"type": "page", "name": "Plan du cours"}
    assert read(fake, tmp_path, "moodle_read", cmid=401) == {
        "cmid": 401,
        **base,
        "text": "Plan\n\n- Ch. 1\n- Ch. 2",
    }
    assert called(fake, "mod_page_get_pages_by_courses")[0]["courseids[0]"] == "10"
    assert read(fake, tmp_path, "moodle_read", cmid=402)["files"] == [
        {
            "name": "cours1.pdf",
            "url": f"{FILES}/55/mod_resource/content/1/cours1.pdf?forcedownload=1",
        }
    ]
    assert read(fake, tmp_path, "moodle_read", cmid=402)["text"] == "Les slides"
    assert read(fake, tmp_path, "moodle_read", cmid=403)["link"] == "https://example.org/a"
    assert read(fake, tmp_path, "moodle_read", cmid=404)["files"] == [
        {"name": "a.pdf", "url": f"{FILES}/56/a.pdf"},
        {"name": "td/b.txt", "url": f"{FILES}/56/b"},
    ]
    assert read(fake, tmp_path, "moodle_read", cmid=405)["text"] == "Examen le 15 janvier"

    forum = read(fake, tmp_path, "moodle_read", cmid=406)
    assert forum["discussions"] == [
        {
            "id": 77,
            "subject": "Examen & révisions",
            "author": "Prof",
            "time": "2026-12-18T10:00:00+01:00",
            "replies": 3,
            "text": "Questions ici",
            "files": [],
        }
    ]
    (listing,) = called(fake, "mod_forum_get_forum_discussions")
    assert (listing["forumid"], listing["page"], listing["perpage"]) == ("6", "0", "5")
    fake.calls.clear()
    read(fake, tmp_path, "moodle_read", cmid=406, limit=12)
    assert called(fake, "mod_forum_get_forum_discussions")[0]["perpage"] == "12"

    quiz = read(fake, tmp_path, "moodle_read", cmid=407)
    assert {k: quiz[k] for k in ("text", "time_limit_minutes", "attempts", "due")} == {
        "text": "Sans calculatrice",
        "time_limit_minutes": 30,
        "attempts": [{"state": "finished", "finished": "2026-12-10T15:00:00+01:00"}],
        "due": None,  # not among the deadlines moodlebox keeps
    }

    assert refused(fake, tmp_path, "moodle_read", cmid=408) == (
        "un devoir se lit avec moodle_assignment."
    )
    assert refused(fake, tmp_path, "moodle_read", cmid=409) == ("type d'activité non lu : choice.")


def pdf(*pages: str) -> bytes:
    """A PDF with one line of text per page."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>"
        % (b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(len(pages))), len(pages)),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        stream = b"BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text.encode()
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * i)
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return out


def office(parts: dict[str, str | bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, xml in parts.items():
            archive.writestr(name, xml)
    return data.getvalue()


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def served(fake: FakeMoodle, path: str, content: bytes, kind: str) -> None:
    fake.files[f"/webservice/pluginfile.php/{path}"] = httpx2.Response(
        200, content=content, headers={"content-type": kind}
    )


def test_file_text_reads_pdf_docx_pptx_and_plain_text_in_chunks(tmp_path: Path) -> None:
    fake = FakeMoodle()
    served(
        fake, "55/mod_resource/content/1/cours1.pdf", pdf("Bonjour", "Au revoir"), "application/pdf"
    )
    whole = "[page 1]\nBonjour\n\n[page 2]\nAu revoir"
    url = f"{FILES}/55/mod_resource/content/1/cours1.pdf?forcedownload=1"
    assert read(fake, tmp_path, "moodle_file_text", url=url) == {
        "text": whole,
        "offset": 0,
        "next_offset": None,
        "length": len(whole),
    }
    assert read(fake, tmp_path, "moodle_file_text", url=url, max_chars=10) == {
        "text": whole[:10],
        "offset": 0,
        "next_offset": 10,
        "length": len(whole),
    }
    end = read(fake, tmp_path, "moodle_file_text", url=url, offset=30, max_chars=10)
    assert (end["text"], end["next_offset"]) == (whole[30:], None)

    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    document = (
        f"<w:document {w}><w:body><w:p><w:r><w:t>Consigne &amp; règles</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Deuxième</w:t><w:br/><w:t>ligne</w:t></w:r></w:p></w:body></w:document>"
    )
    served(fake, "60/consigne.docx", office({"word/document.xml": document}), DOCX)
    docx = read(fake, tmp_path, "moodle_file_text", url=f"{FILES}/60/consigne.docx")
    assert docx["text"] == "Consigne & règles\nDeuxième\nligne"

    slide = '<p:sld xmlns:a="a" xmlns:p="p"><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>'
    slides = {f"ppt/slides/slide{n}.xml": slide.format(f"Diapo {n}") for n in (10, 2, 1)}
    served(fake, "61/cours.pptx", office({**slides, "ppt/presentation.xml": "<x/>"}), PPTX)
    pptx = read(fake, tmp_path, "moodle_file_text", url=f"{FILES}/61/cours.pptx")
    assert pptx["text"] == (
        "[diapositive 1]\nDiapo 1\n\n[diapositive 2]\nDiapo 2\n\n[diapositive 10]\nDiapo 10"
    )

    served(fake, "62/notes.txt", "Énoncé\n".encode(), "text/plain; charset=utf-8")
    text = read(fake, tmp_path, "moodle_file_text", url=f"{FILES}/62/notes.txt")
    assert text["text"] == "Énoncé\n"

    served(fake, "63/photo.png", b"\x89PNG", "image/png")
    assert refused(fake, tmp_path, "moodle_file_text", url=f"{FILES}/63/photo.png") == (
        "type de fichier non lu : image/png."
    )


def encrypted_pdf() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf("Secret"))))
    writer.encrypt(user_password="motdepasse", algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize(
    ("content", "kind", "error"),
    [
        (b"pas un pdf", "application/pdf", "PDF illisible ou chiffré."),
        (encrypted_pdf(), "application/pdf", "PDF illisible ou chiffré."),
        (b"pas une archive", DOCX, "fichier DOCX ou PPTX illisible."),
        (office({"autre.xml": "<x/>"}), DOCX, "fichier DOCX ou PPTX illisible."),
        (b"pas une archive", PPTX, "fichier DOCX ou PPTX illisible."),
        (
            office({"word/document.xml": b"<w:t>\xe9</w:t>"}),
            DOCX,
            "fichier DOCX ou PPTX illisible.",
        ),
        (
            b"<html>maintenance</html>",
            "application/json",
            "Moodle est injoignable (réponse illisible).",
        ),
        (b"[1, 2]", "application/json", "Moodle est injoignable (réponse illisible)."),
    ],
    ids=[
        "pdf-illisible",
        "pdf-chiffre",
        "docx-pas-zip",
        "docx-sans-document",
        "pptx-pas-zip",
        "docx-pas-utf8",
        "json-illisible",
        "json-pas-objet",
    ],
)
def test_an_unreadable_file_is_a_tool_error_in_french(
    tmp_path: Path, content: bytes, kind: str, error: str
) -> None:
    fake = FakeMoodle()
    served(fake, "64/f", content, kind)
    assert refused(fake, tmp_path, "moodle_file_text", url=f"{FILES}/64/f") == error


@pytest.mark.parametrize("xml", ["<" * 50_000, "<w:br" * 10_000])
def test_a_tag_left_open_is_read_in_linear_time(xml: str) -> None:
    start = time.perf_counter()
    file_text(office({"word/document.xml": xml}), DOCX)
    assert time.perf_counter() - start < 1


def test_a_file_is_asked_to_the_site_only_with_the_token_in_the_body(tmp_path: Path) -> None:
    fake = FakeMoodle()
    served(fake, "70/mod_forum/attachment/3/a.txt", b"Annexe", "text/plain")
    # A forum attachment's link (pluginfile.php) is read through the web service.
    url = f"{SITE}/pluginfile.php/70/mod_forum/attachment/3/a.txt?forcedownload=1"
    assert read(fake, tmp_path, "moodle_file_text", url=url)["text"] == "Annexe"
    assert fake.urls == [f"{FILES}/70/mod_forum/attachment/3/a.txt?forcedownload=1"]
    assert fake.calls == [{"token": TOKEN}]

    for elsewhere in (
        "https://evil.example/webservice/pluginfile.php/70/a.txt",
        "https://moodle.example.org.evil.example/pluginfile.php/70/a.txt",
        "http://moodle.example.org/pluginfile.php/70/a.txt",
        f"{SITE}/webservice/rest/server.php",
        f"{SITE}/login/index.php?pluginfile.php/",
        "/webservice/pluginfile.php/70/a.txt",
    ):
        assert refused(fake, tmp_path, "moodle_file_text", url=elsewhere) == (
            "seuls les fichiers du site Moodle (pluginfile.php) sont lus."
        )
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    "path",
    [
        "../../login/token.php",
        "%2e%2e/%2e%2e/login/token.php",
        "%2E%2E%2F%2E%2E%2Flogin/token.php",
        "..\\..\\login/token.php",
        "a%5C..%5C..%5Clogin/token.php",
    ],
)
def test_a_path_that_leaves_pluginfile_is_refused_without_a_request(
    tmp_path: Path, path: str
) -> None:
    fake = FakeMoodle()
    for prefix in (FILES, f"{SITE}/pluginfile.php"):
        assert refused(fake, tmp_path, "moodle_file_text", url=f"{prefix}/{path}") == (
            "seuls les fichiers du site Moodle (pluginfile.php) sont lus."
        )
    assert fake.calls == []


def test_moodle_s_errors_reach_the_model_with_their_code_without_url_nor_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeMoodle()
    refusal = {"exception": "dml_missing_record_exception", "errorcode": "invalidrecord"}
    fake.answers["core_course_get_course_module"] = lambda _: refusal
    fake.files["/webservice/pluginfile.php/80/a.pdf"] = httpx2.Response(
        404, json={"error": "Fichier introuvable", "errorcode": "filenotfound"}
    )
    fake.files["/webservice/pluginfile.php/81/a.pdf"] = httpx2.Response(503, text="<html>")
    with caplog.at_level(logging.INFO):
        errors = [
            refused(fake, tmp_path, "moodle_read", cmid=1),
            refused(fake, tmp_path, "moodle_assignment", cmid=1),
            refused(fake, tmp_path, "moodle_file_text", url=f"{FILES}/80/a.pdf"),
            refused(fake, tmp_path, "moodle_file_text", url=f"{FILES}/81/a.pdf"),
        ]
    assert errors == [
        "Moodle a refusé (core_course_get_course_module: invalidrecord).",
        "Moodle a refusé (core_course_get_course_module: invalidrecord).",
        "Moodle a refusé (pluginfile: filenotfound).",
        "Moodle est injoignable (HTTP 503).",
    ]
    assert TOKEN not in caplog.text
    told = [r for r in caplog.records if r.name.startswith("mcp")]  # the tools' errors
    assert len(told) == 4
    assert not any(SITE in r.getMessage() or r.exc_info for r in told)  # no URL, no traceback

    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"cannot reach {request.url}", request=request)

    fake.handler = unreachable  # type: ignore[method-assign]
    assert refused(fake, tmp_path, "moodle_courses") == "Moodle est injoignable (ConnectError)."
    assert refused(fake, tmp_path, "moodle_file_text", url=f"{FILES}/80/a.pdf") == (
        "Moodle est injoignable (ConnectError)."
    )


ASSIGNMENT = {
    "id": 8,
    "cmid": 408,
    "name": "Projet 1 &amp; rapport",
    "intro": "<p>Rendre un <em>rapport</em></p>",
    "introattachments": [
        {"filename": "consigne.pdf", "filepath": "/", "fileurl": f"{FILES}/60/consigne.pdf"}
    ],
    "duedate": at(2026, 12, 1),
    "submissiondrafts": 1,
    "requiresubmissionstatement": 1,
    "submissionstatement": "<p>Ce travail est le mien.</p>",
    "configs": [
        {"plugin": "onlinetext", "subtype": "assignsubmission", "name": "enabled", "value": "1"},
        {"plugin": "file", "subtype": "assignsubmission", "name": "enabled", "value": "0"},
        {"plugin": "comments", "subtype": "assignsubmission", "name": "enabled", "value": "1"},
        {"plugin": "comments", "subtype": "assignfeedback", "name": "enabled", "value": "1"},
    ],
}
SUBMISSION_STATUS = {
    "lastattempt": {
        "submission": {"status": "new"},
        "teamsubmission": {
            "status": "draft",
            "timemodified": at(2026, 12, 15, 16),
            "plugins": [
                {"type": "onlinetext", "editorfields": [{"text": "<p>Mon brouillon</p>"}]},
                {
                    "type": "file",
                    "fileareas": [
                        {
                            "area": "submission_files",
                            "files": [
                                {"filename": "annexe.pdf", "fileurl": f"{FILES}/90/annexe.pdf"}
                            ],
                        }
                    ],
                },
            ],
        },
        "gradingstatus": "notgraded",
        "extensionduedate": at(2026, 12, 30),
    },
    "warnings": [],
}


def assignment_answers(fake: FakeMoodle) -> None:
    module_answers(fake)
    fake.answers |= {
        "mod_assign_get_assignments": lambda _: {
            "courses": [
                {"id": 10, "assignments": [{**ASSIGNMENT, "id": 9, "cmid": 499}, ASSIGNMENT]}
            ]
        },
        "mod_assign_get_submission_status": lambda _: SUBMISSION_STATUS,
    }


def test_an_assignment_with_its_instructions_its_submission_and_moodlebox_s_due_time(
    tmp_path: Path,
) -> None:
    fake = FakeMoodle()
    assignment_answers(fake)
    due = datetime(2026, 12, 31, 10, tzinfo=UTC)  # what the last synchronisation read
    deadline = Deadline(
        cmid=408,
        type="assign",
        title="Projet 1",
        course="Algèbre",
        url="u",
        due=due,
        submitted=False,
    )
    State(deadlines={408: deadline}).save(tmp_path / "state.json")
    assert read(fake, tmp_path, "moodle_assignment", cmid=408) == {
        "cmid": 408,
        "name": "Projet 1 & rapport",
        "instructions": "Rendre un rapport",
        "files": [{"name": "consigne.pdf", "url": f"{FILES}/60/consigne.pdf"}],
        "due": "2026-12-31T11:00:00+01:00",
        "accepts": ["onlinetext"],
        "requires_submit": True,
        "statement": "Ce travail est le mien.",
        "submission": {  # the group's, before the user's own
            "status": "draft",
            "modified": "2026-12-15T17:00:00+01:00",
            "text": "Mon brouillon",
            "files": [{"name": "annexe.pdf", "url": f"{FILES}/90/annexe.pdf"}],
            "grading": "notgraded",
        },
    }
    assert called(fake, "mod_assign_get_assignments")[0]["courseids[0]"] == "10"
    assert called(fake, "mod_assign_get_submission_status")[0]["assignid"] == "8"

    (tmp_path / "state.json").unlink()
    assert read(fake, tmp_path, "moodle_assignment", cmid=408)["due"] is None
    assert refused(fake, tmp_path, "moodle_assignment", cmid=407) == (
        "l'activité 407 n'est pas un devoir (quiz)."
    )


@pytest.mark.parametrize(
    ("tool", "cmid", "function", "answer"),
    [
        (
            "moodle_assignment",
            408,
            "mod_assign_get_assignments",
            {"courses": [{"id": 10, "assignments": [{**ASSIGNMENT, "id": 9, "cmid": 499}]}]},
        ),
        ("moodle_read", 401, "mod_page_get_pages_by_courses", {"pages": [{"coursemodule": 499}]}),
        ("moodle_read", 407, "mod_quiz_get_quizzes_by_courses", {"quizzes": []}),
        ("moodle_read", 405, "core_course_get_contents", [{"name": "S", "modules": [{"id": 499}]}]),
    ],
    ids=["devoir", "page", "test", "activite"],
)
def test_an_activity_moodle_leaves_out_is_a_tool_error_in_french(
    tmp_path: Path, tool: str, cmid: int, function: str, answer: Any
) -> None:
    fake = FakeMoodle()
    assignment_answers(fake)
    fake.answers[function] = lambda _: answer
    assert refused(fake, tmp_path, tool, cmid=cmid) == (
        f"l'activité {cmid} est absente de la réponse de Moodle."
    )


def test_grades_of_a_course_and_of_every_course(tmp_path: Path) -> None:
    fake = FakeMoodle()
    item = {
        "itemname": "Projet 1 &amp; rapport",
        "itemtype": "mod",
        "itemmodule": "assign",
        "cmid": 408,
        "gradeformatted": "15,00",
        "rangeformatted": "0&ndash;20",
        "percentageformatted": "75,00 %",
        "weightformatted": "50,00 %",
        "feedback": "<p>Bien</p>",
    }
    total = {"itemname": None, "itemtype": "course", "gradeformatted": "15,00", "feedback": ""}
    fake.answers |= {
        "gradereport_user_get_grade_items": lambda _: {
            "usergrades": [{"gradeitems": [item, total]}]
        },
        "gradereport_overview_get_course_grades": lambda _: {
            "grades": [{"courseid": 10, "grade": "15,00"}, {"courseid": 11, "grade": "-"}]
        },
    }
    assert read(fake, tmp_path, "moodle_grades", course_id=10) == {
        "grades": [
            {
                "name": "Projet 1 & rapport",
                "type": "assign",
                "cmid": 408,
                "grade": "15,00",
                "range": "0\N{EN DASH}20",
                "percentage": "75,00 %",
                "weight": "50,00 %",
                "feedback": "Bien",
            },
            {
                "name": None,
                "type": "course",
                "cmid": None,
                "grade": "15,00",
                "range": None,
                "percentage": None,
                "weight": None,
                "feedback": None,
            },
        ]
    }
    (call,) = called(fake, "gradereport_user_get_grade_items")
    assert (call["courseid"], call["userid"]) == ("10", "7")
    assert read(fake, tmp_path, "moodle_grades") == {
        "courses": [
            {"course_id": 10, "course": "Algèbre & analyse", "grade": "15,00"},
            {"course_id": 11, "course": None, "grade": "-"},  # a hidden course
        ]
    }


def discussion(number: int, day: int) -> dict[str, Any]:
    return {
        "discussion": number,
        "subject": f"Annonce {number}",
        "message": f"<p>Texte {number}</p>",
        "userfullname": "Prof",
        "created": at(2026, 12, day, 8),
        "numreplies": 0,
        "attachments": [{"filename": "a.pdf", "fileurl": f"{FILES}/{number}/a.pdf"}],
    }


def test_announcements_are_the_latest_of_each_course_s_news_forum(tmp_path: Path) -> None:
    fake = FakeMoodle()
    fake.answers["core_enrol_get_users_courses"] = lambda _: [
        {"id": 10, "fullname": "Algèbre", "visible": 1},
        {"id": 11, "fullname": "Caché", "visible": 0},
        {"id": 12, "fullname": "Physique", "visible": 1},
    ]
    news = {1: [discussion(101, 3), discussion(102, 1)], 3: [discussion(301, 2)]}
    fake.answers |= {
        "mod_forum_get_forums_by_courses": lambda _: [
            {"id": 1, "course": 10, "type": "news"},
            {"id": 2, "course": 10, "type": "general"},
            {"id": 3, "course": 12, "type": "news"},
        ],
        "mod_forum_get_forum_discussions": lambda f: {"discussions": news[int(f["forumid"])]},
    }
    found = read(fake, tmp_path, "moodle_announcements")["announcements"]
    assert [(a["course"], a["id"]) for a in found] == [
        ("Algèbre", 101),
        ("Physique", 301),
        ("Algèbre", 102),
    ]
    assert found[0] == {
        "course": "Algèbre",
        "id": 101,
        "subject": "Annonce 101",
        "author": "Prof",
        "time": "2026-12-03T09:00:00+01:00",
        "replies": 0,
        "text": "Texte 101",
        "files": [{"name": "a.pdf", "url": f"{FILES}/101/a.pdf"}],
    }
    (forums,) = called(fake, "mod_forum_get_forums_by_courses")
    assert (forums["courseids[0]"], forums["courseids[1]"]) == ("10", "12")
    assert [c["perpage"] for c in called(fake, "mod_forum_get_forum_discussions")] == ["5", "5"]

    fake.calls.clear()
    read(fake, tmp_path, "moodle_announcements", limit=1)
    assert [c["perpage"] for c in called(fake, "mod_forum_get_forum_discussions")] == ["1", "1"]
    assert use(fake, tmp_path, "moodle_announcements", limit=0).is_error

    fake.calls.clear()
    read(fake, tmp_path, "moodle_announcements", course_id=12)
    (forums,) = called(fake, "mod_forum_get_forums_by_courses")
    assert forums["courseids[0]"] == "12" and "courseids[1]" not in forums


def test_a_discussion_s_posts_oldest_first(tmp_path: Path) -> None:
    fake = FakeMoodle()
    attachment = {"filename": "corrigé.pdf", "url": f"{SITE}/pluginfile.php/5/corrig%C3%A9.pdf"}
    fake.answers["mod_forum_get_discussion_posts"] = lambda _: {
        "posts": [
            {
                "subject": "Examen",
                "message": "<p>Quand ?</p>",
                "timecreated": at(2026, 12, 1, 8),
                "author": {"fullname": "Élève"},
                "attachments": [],
            },
            {
                "subject": "Re: Examen",
                "message": "<p>Le 15</p>",
                "timecreated": at(2026, 12, 1, 9),
                "author": {"fullname": "Prof"},
                "attachments": [attachment],
            },
        ]
    }
    assert read(fake, tmp_path, "moodle_discussion", discussion_id=77) == {
        "posts": [
            {
                "author": "Élève",
                "time": "2026-12-01T09:00:00+01:00",
                "subject": "Examen",
                "text": "Quand ?",
                "files": [],
            },
            {
                "author": "Prof",
                "time": "2026-12-01T10:00:00+01:00",
                "subject": "Re: Examen",
                "text": "Le 15",
                "files": [{"name": "corrigé.pdf", "url": attachment["url"]}],
            },
        ]
    }
    (call,) = called(fake, "mod_forum_get_discussion_posts")
    assert (call["discussionid"], call["sortby"], call["sortdirection"]) == ("77", "created", "ASC")


def test_the_latest_notifications(tmp_path: Path) -> None:
    fake = FakeMoodle()
    fake.answers["message_popup_get_popup_notifications"] = lambda _: {
        "notifications": [
            {
                "subject": "Note &amp; feedback",
                "smallmessage": "<p>Projet 1 noté</p>",
                "timecreated": at(2026, 12, 18, 7),
                "read": False,
                "contexturl": f"{SITE}/mod/assign/view.php?id=408",
            }
        ],
        "unreadcount": 1,
    }
    assert read(fake, tmp_path, "moodle_notifications") == {
        "unread": 1,
        "notifications": [
            {
                "subject": "Note & feedback",
                "text": "Projet 1 noté",
                "time": "2026-12-18T08:00:00+01:00",
                "read": False,
                "url": f"{SITE}/mod/assign/view.php?id=408",
            }
        ],
    }
    (call,) = called(fake, "message_popup_get_popup_notifications")
    assert (call["useridto"], call["limit"], call["newestfirst"]) == ("7", "20", "1")
    read(fake, tmp_path, "moodle_notifications", limit=5)
    assert called(fake, "message_popup_get_popup_notifications")[1]["limit"] == "5"


def test_a_submission_saves_the_text_and_submits_only_when_asked() -> None:
    fake = FakeMoodle()
    assignment_answers(fake)
    fake.answers["mod_assign_save_submission"] = lambda _: []
    fake.answers["mod_assign_submit_for_grading"] = lambda _: []
    moodle = fake.client()

    result = moodle.submit(408, "<p>Mon texte</p>", final=False)
    assert result == {"warnings": [], "submission": result["submission"]}
    assert result["submission"]["status"] == "draft"
    (saved,) = called(fake, "mod_assign_save_submission")
    assert {k: v for k, v in saved.items() if k.startswith(("assignmentid", "plugindata"))} == {
        "assignmentid": "8",
        "plugindata[onlinetext_editor][text]": "<p>Mon texte</p>",
        "plugindata[onlinetext_editor][format]": "1",
        "plugindata[onlinetext_editor][itemid]": "0",
    }
    assert called(fake, "mod_assign_submit_for_grading") == []

    moodle.submit(408, "<p>Final</p>", final=True)
    (submitted,) = called(fake, "mod_assign_submit_for_grading")
    assert (submitted["assignmentid"], submitted["acceptsubmissionstatement"]) == ("8", "1")

    fake.calls.clear()
    warning = {"item": "8", "warningcode": "couldnotsavesubmission", "message": "Impossible"}
    fake.answers["mod_assign_save_submission"] = lambda _: [warning]
    assert moodle.submit(408, "<p>x</p>", final=True)["warnings"] == ["Impossible"]
    assert called(fake, "mod_assign_submit_for_grading") == []  # nothing saved, nothing submitted

    fake.calls.clear()
    with pytest.raises(ValueError, match="n'est pas un devoir"):
        moodle.submit(407, "<p>x</p>", final=False)  # a quiz's instance is no assignment's id
    assert called(fake, "mod_assign_save_submission") == []
