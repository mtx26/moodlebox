"""moodlebox process: one synchronisation every 15 minutes until SIGTERM (``python -m
moodlebox``), each followed, with Home Assistant's URL and token, by a pass to its to-do list
(``service.deliver``); and the HTTP server on port 8000 (``moodlebox.server``): ``/health`` and,
with a client's token, the MCP server. The synchronisations and the MCP tools share one client
to Moodle.

Configuration: environment variables ``MOODLEBOX_*`` and Docker secrets mounted in
``/run/secrets`` (file ``moodlebox_<field>``), docs/configuration.md.
"""

import logging
import signal
import threading
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo

import httpx2
import uvicorn
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from moodlebox.homeassistant import HomeAssistant
from moodlebox.moodle import Moodle, MoodleError, MoodleUnavailableError
from moodlebox.server import Health, app, build
from moodlebox.service import ListStatus, deliver, sync

logger = logging.getLogger("moodlebox")
SECRETS_DIR = Path("/run/secrets")
INTERVAL = timedelta(minutes=15)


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
    mobile app's service). The synchronisations and the MCP tools read Moodle with it; it writes
    only the text of an assignment submission that a client asks for."""
    lia_token: SecretStr | None = None
    """Docker secret ``moodlebox_lia_token``, optional: Lia's token for the MCP server."""
    claude_token: SecretStr | None = None
    """Docker secret ``moodlebox_claude_token``, optional: claude.ai's token for the MCP server,
    through the home's MCP gate (infrastructure#10)."""
    ha_url: str | None = None
    """Home Assistant, e.g. ``http://homeassistant.local:8123``."""
    ha_token: SecretStr | None = None
    """Docker secret ``moodlebox_ha_token``: a long-lived access token of Home Assistant's
    non-admin user « moodlebox ». With ``ha_url``, moodlebox keeps the list ``ha_list``."""
    ha_list: str = "todo.remises_moodle"
    """The to-do list moodlebox keeps: a Local To-do list."""
    timezone: str = "Europe/Brussels"
    """The days and times of the MCP tools (« today », a day's deadlines, the times they
    return) and the due times written to the list."""
    state_file: Path = Path("/state/state.json")

    def clients(self) -> dict[str, str]:
        """The MCP server's clients and their tokens (those set)."""
        tokens = {"lia": secret(self.lia_token), "claude": secret(self.claude_token)}
        return {client: token for client, token in tokens.items() if token}

    def home_assistant(self) -> tuple[str, str] | None:
        """Home Assistant's URL and token; None without both: the list is not written."""
        token = secret(self.ha_token)
        return (self.ha_url, token) if self.ha_url and token else None

    @model_validator(mode="after")
    def _tokens(self) -> Self:
        tokens = list(self.clients().values())
        if len(set(tokens)) < len(tokens):
            # Each client is told apart by its token alone.
            raise ValueError("the MCP clients' tokens must differ")
        return self


def secret(value: SecretStr | None) -> str | None:
    """The secret as clients read it (stripped); empty: not set."""
    return (value.get_secret_value().strip() or None) if value else None


def failure(exc: Exception) -> str:
    """What kept a synchronisation from going through, in French, for ``/health``."""
    if isinstance(exc, MoodleUnavailableError):
        return f"Moodle est injoignable ({exc})."
    if isinstance(exc, MoodleError) and exc.code == "invalidtoken":
        return "Moodle refuse le jeton (invalidtoken) : il est invalide ou a expiré."
    if isinstance(exc, MoodleError):
        return f"Moodle a refusé la lecture ({exc})."
    return f"La synchronisation a échoué ({type(exc).__name__})."


def main() -> None:  # pragma: no cover - process loop, the synchronisation is tested
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)  # a line per call to Moodle otherwise
    settings = Settings()
    tz = ZoneInfo(settings.timezone)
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
        moodle = Moodle(http, settings.moodle_token.get_secret_value().strip(), tz)
        ha = None
        status = ListStatus()
        if found := settings.home_assistant():
            url, token = found
            headers = {"User-Agent": "moodlebox", "Authorization": f"Bearer {token}"}
            ha = HomeAssistant(
                stack.enter_context(httpx2.Client(base_url=url, headers=headers, timeout=60.0)),
                settings.ha_list,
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
                    sync(moodle, settings.state_file, datetime.now(UTC))
                    health.failure = None
                except (MoodleUnavailableError, MoodleError) as exc:  # next one in 15 minutes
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
                            deliver(ha, settings.state_file, status, datetime.now(UTC), tz)
                        except Exception as exc:
                            logger.exception("writing the Home Assistant list failed")
                            status.failed(
                                "Écriture dans la liste Home Assistant impossible "
                                f"({type(exc).__name__}) : nouvel essai au prochain passage.",
                                datetime.now(UTC),
                            )
                health.finished = datetime.now(UTC)
                stop.wait(INTERVAL.total_seconds())

        server = app(build(settings.state_file, tz, moodle), settings.clients(), health, INTERVAL)
        syncs = threading.Thread(target=loop, name="syncs")
        syncs.start()
        try:  # uvicorn stops on SIGTERM, then the loop ends its synchronisation
            uvicorn.run(server, host="0.0.0.0", port=8000, log_level="warning")  # noqa: S104
        finally:
            stop.set()
            syncs.join()


if __name__ == "__main__":
    main()
