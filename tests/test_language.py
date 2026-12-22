"""The texts in French and English: the same texts with the same fields; in English, every text
moodlebox writes is in English, and what it reads in Moodle stays as it is."""

from dataclasses import fields
from datetime import UTC, datetime, timedelta
from pathlib import Path
from string import Formatter

import anyio
import pytest
from test_moodle import TZ, FakeMoodle
from test_tools import FILES, PPTX, _use, office, read, refused, served

from moodlebox import language
from moodlebox.__main__ import failure
from moodlebox.homeassistant import item
from moodlebox.language import EN, FR, Texts
from moodlebox.moodle import DUE, Deadline, MoodleError
from moodlebox.server import Health, build
from moodlebox.service import State


def names(text: str) -> set[str | None]:
    return {name for _, name, _, _ in Formatter().parse(text)}


def test_both_languages_have_the_same_texts_with_the_same_fields() -> None:
    for field in fields(Texts):
        fr, en = getattr(FR, field.name), getattr(EN, field.name)
        if isinstance(fr, dict):
            assert fr.keys() == en.keys(), field.name
            assert all(names(fr[key]) == names(en[key]) for key in fr), field.name
        else:
            assert names(fr) == names(en), field.name
    assert FR.kinds.keys() == DUE.keys()  # a name for each type moodlebox can read


def test_in_english_every_text_moodlebox_writes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(language, "_current", EN)
    fake = FakeMoodle()
    server = build(tmp_path / "state.json", TZ, fake.client(types=frozenset({"lesson", "assign"})))
    assert "their deadlines (types: assignment, lesson): title" in str(server.instructions)
    tools = anyio.run(_use, fake, tmp_path / "state.json", "tools/list", {})
    assert tools[0].description.startswith("The Moodle deadlines (types: assignment, quiz) by")
    assert refused(fake, tmp_path, "moodle_file_text", url="https://elsewhere.example/a.pdf") == (
        "only the Moodle site's files (pluginfile.php) are read."
    )
    slide = '<p:sld xmlns:a="a" xmlns:p="p"><a:p><a:r><a:t>Diapo</a:t></a:r></a:p></p:sld>'
    served(fake, "61/cours.pptx", office({"ppt/slides/slide1.xml": slide}), PPTX)
    pptx = read(fake, tmp_path, "moodle_file_text", url=f"{FILES}/61/cours.pptx")
    assert pptx["text"] == "[slide 1]\nDiapo"

    lesson = Deadline(
        cmid=151,
        type="lesson",
        title="Unité 1",
        course="Anglais",
        url="https://moodle.example.org/mod/lesson/view.php?id=151",
        due=datetime.now(UTC) + timedelta(days=1),
        submitted=False,
    )
    State(deadlines={151: lesson}).save(tmp_path / "state.json")
    assert read(fake, tmp_path, "moodle_deadlines")["deadlines"][0]["type"] == "lesson"
    listed = item(lesson, TZ)
    assert (listed.summary, listed.description) == (
        "Anglais: Unité 1",
        f"Lesson · Anglais\n{lesson.url}",
    )

    health = Health(failure=failure(MoodleError("core_webservice_get_site_info", "invalidtoken")))
    assert health.problem(timedelta(minutes=15)) == (
        "Moodle refuses the token (invalidtoken): it is invalid or has expired."
    )
    health.finished -= timedelta(hours=1)
    assert health.problem(timedelta(minutes=15)) == (
        "No synchronisation finished for more than 30 minutes."
    )
