"""moodlebox process: one synchronisation every ``MOODLEBOX_SYNC_INTERVAL`` minutes until
SIGTERM (``python -m moodlebox``), each followed, with Home Assistant's URL and token, by a pass
to its to-do list (``service.deliver``); and the HTTP server on port 8000 (``moodlebox.server``):
``/health`` and, with a client's token, the MCP server. The synchronisations and the MCP tools
share one client to Moodle.

Configuration: environment variables ``MOODLEBOX_*`` and Docker secrets mounted in
``/run/secrets`` (file ``moodlebox_<field>``), docs/configuration.md.
"""

import pytest  # noqa: F401, I001
import logging
import re
import signal
import threading
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import httpx2
import uvicorn
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from moodlebox.homeassistant import HomeAssistant, check
from moodlebox.language import Language, texts, use
from moodlebox.moodle import (
    TYPES,
    Courses,
    DeadlineType,
    Moodle,
    MoodleError,
    MoodleUnavailableError,
)
from moodlebox.server import Health, app, build
from moodlebox.service import ListStatus, deliver, sync

logger = logging.getLogger("moodlebox")
SECRETS_DIR = Path("/run/secrets")
CLIENT = re.compile(r"[a-z0-9_]+")
"""A client's name: it names its secret file, so nothing that leaves the secrets folder."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MOODLEBOX_",
        hide_input_in_errors=True,
        secrets_dir=SECRETS_DIR if SECRETS_DIR.is_dir() else None,
    )

    moodle_url: str
    """The Moodle site as Moodle writes it in its links, e.g. ``https://moodle.example.org``:
    ``moodle_file_text`` reads only the files under it."""
    moodle_token: SecretStr
    """Docker secret ``moodlebox_moodle_token``: the user's Moodle web service token (the
    mobile app's service). The synchronisations and the MCP tools read Moodle with it; with
    ``allow_submit``, it writes only the text of an assignment submission that a client asks
    for."""
    mcp_clients: Annotated[list[str], NoDecode] = []
    """The MCP server's clients, comma-separated names; each one's token is the Docker secret
    ``moodlebox_<name>_token``."""
    allow_submit: bool = False
    """Offer ``moodle_submit_assignment``, the only tool that writes to Moodle."""
    sync_interval: int = Field(default=15, ge=1)
    """Minutes between two synchronisations."""
    lookback_days: int = Field(default=30, ge=0)
    """Deadlines due during the last ``lookback_days`` are still read and kept."""
    courses_include: Annotated[frozenset[int], NoDecode] = frozenset()
    """Only these course ids; empty: every course."""
    courses_exclude: Annotated[frozenset[int], NoDecode] = frozenset()
    skip_ended_courses: bool = False
    """Leave out the courses whose end date is past."""
    deadline_types: Annotated[frozenset[DeadlineType], NoDecode] = TYPES
    """The activity types read as deadlines."""
    language: Language = "fr"
    """The language of the texts moodlebox writes (``moodlebox.language``)."""
    ha_url: str | None = None
    """Home Assistant, e.g. ``http://homeassistant.local:8123``."""
    ha_token: SecretStr | None = None
    """Docker secret ``moodlebox_ha_token``: a long-lived access token of Home Assistant's
    non-admin user « moodlebox ». With ``ha_url``, moodlebox keeps the list ``ha_list``."""
    ha_list: str = "todo.remises_moodle"
    """The to-do list moodlebox keeps: a Local To-do list."""
    ha_summary: str | None = None
    ha_description: str | None = None
    """The templates of an item's summary and description (``homeassistant.item``); None: the
    language's."""
    list_overdue: bool = False
    """Also add to the list the deadlines already due and not submitted."""
    timezone: str = "Europe/Brussels"
    """The days and times of the MCP tools (« today », a day's deadlines, the times they
    return) and the due times written to the list."""
    state_file: Path = Path("/state/state.json")

    @field_validator(
        "mcp_clients", "courses_include", "courses_exclude", "deadline_types", mode="before"
    )
    @classmethod
    def _split(cls, value: Any) -> Any:
        """Comma-separated in the environment."""
        return (
            [v.strip() for v in value.split(",") if v.strip()] if isinstance(value, str) else value
        )

    @field_validator("mcp_clients")
    @classmethod
    def _names(cls, names: list[str]) -> list[str]:
        if wrong := [name for name in names if not CLIENT.fullmatch(name)]:
            raise ValueError(f"client names are made of a-z, 0-9 and _: {wrong}")
        return names

    @field_validator("ha_summary", "ha_description")
    @classmethod
    def _template(cls, template: str | None) -> str | None:
        if template is not None:
            check(template)
        return template

    def clients(self, secrets: Path = SECRETS_DIR) -> dict[str, str]:
        """The MCP server's clients and their tokens (those set), read in ``secrets``."""
        tokens = {}
        for name in self.mcp_clients:
            file = secrets / f"moodlebox_{name}_token"
            if token := (file.read_text().strip() if file.is_file() else None):
                tokens[name] = token
        if len(set(tokens.values())) < len(tokens):
            # Each client is told apart by its token alone.
            raise ValueError("the MCP clients' tokens must differ")
        return tokens

    def courses(self) -> Courses:
        return Courses(self.courses_include, self.courses_exclude, self.skip_ended_courses)

    def home_assistant(self) -> tuple[str, str] | None:
        """Home Assistant's URL and token; None without both: the list is not written."""
        token = secret(self.ha_token)
        return (self.ha_url, token) if self.ha_url and token else None


def secret(value: SecretStr | None) -> str | None:
    """The secret as clients read it (stripped); empty: not set."""
    return (value.get_secret_value().strip() or None) if value else None


def failure(exc: Exception) -> str:
    """What kept a synchronisation from going through, for ``/health``."""
    t = texts()
    if isinstance(exc, MoodleUnavailableError):
        return t.unavailable.format(reason=exc)
    if isinstance(exc, MoodleError) and exc.code == "invalidtoken":
        return t.expired
    if isinstance(exc, MoodleError):
        return t.read_refused.format(error=exc)
    return t.sync_failed.format(error=type(exc).__name__)


def main() -> None:  # pragma: no cover - process loop, the synchronisation is tested
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)  # a line per call to Moodle otherwise
    settings = Settings()
    use(settings.language)  # before any text is written
    clients = settings.clients()  # before anything starts: two equal tokens stop here
    tz = ZoneInfo(settings.timezone)
    interval = timedelta(minutes=settings.sync_interval)
    lookback = timedelta(days=settings.lookback_days)
    stop = threading.Event()
    # Also with the server: uvicorn calls these handlers back when it stops on a signal.
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    health = Health()
    with ExitStack() as stack:
        http = stack.enter_context(
            httpx2.Client(
                base_url=settings.moodle_url,
                headers={"User-Agent": "moodlebox"},
                timeout=60.0,
                follow_redirects=True,
            )
        )
        moodle = Moodle(
            http,
            settings.moodle_token.get_secret_value().strip(),
            tz,
            settings.courses(),
            settings.deadline_types,
        )
        ha = None
        status = ListStatus()
        if found := settings.home_assistant():
            url, token = found
            headers = {"User-Agent": "moodlebox", "Authorization": f"Bearer {token}"}
            ha = HomeAssistant(
                stack.enter_context(httpx2.Client(base_url=url, headers=headers, timeout=60.0)),
                settings.ha_list,
                settings.ha_summary,
                settings.ha_description,
            )
            health.home_assistant = status
        else:
            logger.info(
                "no Home Assistant URL or token (MOODLEBOX_HA_URL, secret moodlebox_ha_token): "
                "the list is not written"
            )

        def loop() -> None:
            while not stop.is_set():
                try:
                    sync(moodle, settings.state_file, datetime.now(UTC), lookback)
                    health.failure = None
                except (MoodleUnavailableError, MoodleError) as exc:  # next one after the interval
                    logger.warning("synchronisation failed: %s", exc)
                    health.failure = failure(exc)
                except Exception as exc:
                    logger.exception("synchronisation failed")
                    health.failure = failure(exc)
                else:
                    if ha is not None:
                        # The list never changes the HTTP status of /health, only its
                        # "home_assistant" field.
                        try:
                            deliver(
                                ha,
                                settings.state_file,
                                status,
                                datetime.now(UTC),
                                tz,
                                settings.list_overdue,
                            )
                        except Exception as exc:
                            logger.exception("writing the Home Assistant list failed")
                            status.failed(
                                texts().list_failed.format(reason=type(exc).__name__),
                                datetime.now(UTC),
                            )
                health.finished = datetime.now(UTC)
                stop.wait(interval.total_seconds())

        mcp = build(settings.state_file, tz, moodle, settings.allow_submit)
        server = app(mcp, clients, health, interval)
        syncs = threading.Thread(target=loop, name="syncs")
        syncs.start()
        try:  # uvicorn stops on SIGTERM, then the loop ends its synchronisation
            uvicorn.run(server, host="0.0.0.0", port=8000, log_level="warning")  # noqa: S104
        finally:
            stop.set()
            syncs.join()


if __name__ == "__main__":
    main()
