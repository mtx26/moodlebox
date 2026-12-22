"""Home Assistant's to-do list « Remises Moodle » (a Local To-do list), through its REST API
with the token of a non-admin user: the services ``todo.get_items``, ``add_item``,
``update_item`` and ``remove_item`` on one entity.

Each deadline is one item: its summary and description from templates (by default the
language's), due at its exact time, completed once submitted, the Moodle link on
the last line of its description. That line makes an item moodlebox's
(``Item.link``): an item without one is the person's own.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx2

from moodlebox.language import texts
from moodlebox.moodle import DUE, Deadline

LINK = re.compile(rf"https?://\S+/mod/(?:{'|'.join(DUE)})/view\.php\?id=\d+")
"""A Moodle deadline's link, of any type moodlebox can read: an item stays moodlebox's when its
type is no longer read."""


class HomeAssistantUnavailableError(Exception):
    """Home Assistant did not do what was asked (network, error status, unreadable answer)."""


@dataclass(frozen=True)
class Item:
    summary: str
    due: datetime | None
    """Compared as an instant. A whole day (set by hand) is a naive midnight: never equal."""
    description: str | None
    status: str
    """``needs_action`` or ``completed``."""

    def link(self) -> str | None:
        """The Moodle link in the description; None: the person's own item."""
        lines = (self.description or "").splitlines()
        return next((line for line in lines if LINK.fullmatch(line)), None)


def item(
    deadline: Deadline, tz: ZoneInfo, summary: str | None = None, description: str | None = None
) -> Item:
    """The item of ``deadline``, due in the time zone ``tz``, from the templates ``summary`` and
    ``description`` (None: the language's), ``str.format`` fields ``course``, ``title``,
    ``kind`` (the language's name of the type) and ``type`` (``Deadline.type``). The link always
    ends the description: it makes the item moodlebox's."""
    t = texts()
    values = _values(deadline.course, deadline.title, deadline.type)
    text = (t.description if description is None else description).format(**values)
    return Item(
        summary=(t.summary if summary is None else summary).format(**values),
        due=deadline.due.astimezone(tz),
        description=f"{text}\n{deadline.url}" if text else deadline.url,
        status="completed" if deadline.submitted else "needs_action",
    )


def check(template: str) -> None:
    """``ValueError`` if ``template`` names an unknown field or is malformed: at startup, not at
    the first pass."""
    try:
        template.format(**_values("", "", "assign"))
    except (KeyError, IndexError, AttributeError, ValueError) as exc:
        raise ValueError(f"invalid item template {template!r}: {exc!r}") from None


def _values(course: str, title: str, kind: str) -> dict[str, str]:
    return {"course": course, "title": title, "kind": texts().kinds[kind], "type": kind}


class HomeAssistant:
    def __init__(
        self,
        http: httpx2.Client,
        entity: str,
        summary: str | None = None,
        description: str | None = None,
    ) -> None:
        """``http``: a client with Home Assistant's base URL and the ``Authorization`` header;
        ``entity``: the list, e.g. ``todo.remises_moodle``; ``summary``, ``description``: the
        items' templates (``item``)."""
        self._http = http
        self._entity = entity
        self.summary = summary
        self.description = description

    def item(self, deadline: Deadline, tz: ZoneInfo) -> Item:
        return item(deadline, tz, self.summary, self.description)

    def items(self) -> dict[str, Item]:
        """Every item of the list, open or completed, by uid, in the list's order."""
        answer = self._call("get_items?return_response", status=["needs_action", "completed"])
        try:
            found = answer["service_response"][self._entity]["items"]
            return {
                i["uid"]: Item(
                    summary=i["summary"],
                    due=datetime.fromisoformat(i["due"]) if i.get("due") else None,
                    description=i.get("description"),
                    status=i["status"],
                )
                for i in found
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise HomeAssistantUnavailableError(texts().unreadable) from exc

    def add(self, wanted: Item) -> None:
        """Added open: ``add_item`` sets no status."""
        self._call("add_item", item=wanted.summary, **_fields(wanted))

    def update(self, uid: str, wanted: Item) -> None:
        self._call(
            "update_item", item=uid, rename=wanted.summary, status=wanted.status, **_fields(wanted)
        )

    def remove(self, uids: list[str]) -> None:
        self._call("remove_item", item=uids)

    def _call(self, service: str, **data: Any) -> Any:
        try:
            response = self._http.post(
                f"/api/services/todo/{service}", json={"entity_id": self._entity, **data}
            )
        except httpx2.HTTPError as exc:
            raise HomeAssistantUnavailableError(type(exc).__name__) from exc
        if not response.is_success:
            raise HomeAssistantUnavailableError(f"HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:  # a proxy's page, ...
            raise HomeAssistantUnavailableError(texts().unreadable) from exc


def _fields(wanted: Item) -> dict[str, Any]:
    due = wanted.due.isoformat() if wanted.due else None
    return {"due_datetime": due, "description": wanted.description}
