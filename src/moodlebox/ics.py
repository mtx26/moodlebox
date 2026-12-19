"""The iCalendar feed « Remises Moodle »: one event per deadline not submitted, at its due time.

UID ``moodle:<cmid>`` (stable: Home Assistant follows a deadline that moves). Moodle always
gives a due time, so every event is at its time; like Moodle's own export, it lasts no time
(``DTEND`` = ``DTSTART``) and keeps the time free (``TRANSP:TRANSPARENT``): a deadline is not
work planned.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from icalendar import Calendar, Event

from moodlebox.moodle import Deadline

KIND = {"assign": "Devoir", "quiz": "Test"}
REFRESH = "PT15M"


def to_ical(deadlines: Iterable[Deadline], now: datetime) -> bytes:
    calendar = Calendar()
    calendar.add("prodid", "-//moodlebox//Remises Moodle//FR")
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("x-wr-calname", "Remises Moodle")
    calendar.add("refresh-interval;value=duration", REFRESH)
    calendar.add("x-published-ttl", REFRESH)
    stamp = now.astimezone(UTC)
    for deadline in deadlines:
        due = deadline.due.astimezone(UTC)
        event = Event()
        event.add("uid", f"moodle:{deadline.cmid}")
        event.add("dtstamp", stamp)
        event.add("dtstart", due)
        event.add("dtend", due)
        event.add("summary", deadline.title)
        event.add("description", f"{KIND[deadline.type]} · {deadline.course}\n{deadline.url}")
        event.add("url", deadline.url)
        event.add("transp", "TRANSPARENT")
        calendar.add_component(event)
    payload: bytes = calendar.to_ical()
    return payload
