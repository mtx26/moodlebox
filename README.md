# Moodlebox

A personal service that reads my Moodle deadlines (assignments and quizzes) and **displays**
them: each deadline at its exact time in Home Assistant (and so on the tablet), and for Lia,
the household assistant, which can answer "What do I have to hand in this week?". A submitted
deadline disappears from what is left to hand in.

Each deadline is also a **Tempo task** (decision of 19/12, mtx26/moodlebox#1): Tempo keeps it
without scheduling it until the user has given an estimate, and completes it once it is
submitted. moodlebox itself schedules no work.

```
Moodle ──▶ moodlebox ──┬─▶ ICS feed « Remises Moodle » ──▶ HA (Remote Calendar) ──▶ tablet
                       ├─▶ MCP ──┬─▶ Lia
                       │         └─▶ household MCP gate ──▶ claude.ai
                       └─▶ Tempo (one task per deadline)
```

French strings that the service itself emits (calendar name, event descriptions, `/health`
messages) are quoted below in French, exactly as emitted, between « ».

## How it works

One synchronisation at startup, then every 15 minutes (`python -m moodlebox`), through Moodle's
web service (`/webservice/rest/server.php`, with the user's token), **read-only**: moodlebox
only calls `core_webservice_get_site_info`, `core_enrol_get_users_courses`,
`core_course_get_contents`, `mod_assign_get_submission_status` and
`mod_quiz_get_user_attempts`. It never submits, saves or marks anything.

1. **Deadlines.** The assignments (`assign`) and quizzes (`quiz`) the user can open, in all
   their visible courses (including those Moodle classes as "past": a course can still hold an
   upcoming deadline). An activity without a due date is not a deadline; other activities
   (surveys, choices, forums…) are not read.
2. **Exact time.** The activity date as the course page gives it to the user
   (`core_course_get_contents`: `duedate` for an assignment, `timeclose` for a quiz): the
   overrides for the user or their group are already applied. An assignment's individual
   extension (`extensionduedate`) replaces it. Moodle always gives a time: each deadline is an
   event at its time (never an all-day event).
3. **Submitted or not, checked for each activity.** An assignment is submitted when its
   submission (the group's, for a group assignment) has the status `submitted`; a draft, a
   reopened submission or no submission at all is not. A quiz is submitted when one of its
   attempts is over (`finished` or `submitted`); an attempt in progress or abandoned does not
   count. Leaving Moodle's to-do list is **never** taken as a submission. A deadline reopened
   by the teacher comes back.
4. **State.** A JSON file (`MOODLEBOX_STATE_FILE`, `/state/state.json`), written whole then
   renamed. Moodle is read whole or not at all: a Moodle error (token refused, site
   unreachable, an activity that refuses the read) stops the synchronisation without changing
   anything. A deadline missing from a read is **never removed**: it keeps what Moodle last
   said about it (hidden activity, course left…). Only deadlines due in the last 30 days or
   still to come are read and kept: a deadline leaves the state 30 days after its time. The
   state also keeps, per deadline, the last task Tempo answered (see [To Tempo](#to-tempo)).

## ICS feed

`GET /calendar/<calendar token>.ics` (port 8000): the calendar « Remises Moodle » ("Moodle
deadlines"), with one event per deadline **not submitted** (overdue ones included, until 30
days after their time). A submitted deadline leaves the feed.

| Event property | Value |
|---|---|
| `UID` | `moodle:<cmid>`, stable (the `id` in `mod/<type>/view.php?id=…`). |
| `DTSTART`, `DTEND` | The due time, both equal (like Moodle's own export). |
| `TRANSP` | `TRANSPARENT`: the time is left free. |
| `SUMMARY` | The deadline's title. |
| `DESCRIPTION` | « Devoir » (assignment) or « Test » (quiz), the course, and the Moodle link. |
| `URL` | The Moodle link. |

A calendar app cannot send a header, so the URL carries the secret `moodlebox_calendar_token`
(compared in constant time; a wrong token gets 404).

**Home Assistant.** The *Remote Calendar* integration with this URL, e.g.
`http://<host>:<published port>/calendar/<token>.ics`. Remote Calendar only re-reads the feed
once a day: for a submitted deadline to disappear quickly, an automation can call
`homeassistant.update_entity` on the calendar (every 15 minutes, for example).

## Lia and claude.ai

With the secret `moodlebox_lia_token`, moodlebox serves an MCP server to Lia
([maison](https://github.com/mtx26/maison)) on port 8000 (`/mcp`, Streamable HTTP, `Bearer`
token). With the secret `moodlebox_claude_token`, the same server serves claude.ai through the
household MCP gate, which exposes the tool as `moodlebox_moodle_deadlines`. Each client has
its own token; any other token gets 401.

One tool, which reads the state of the last synchronisation (no call to Moodle):
`moodle_deadlines`, the deadlines by due time, **not submitted** by default, from today on.
All parameters are optional:

| Parameter | Meaning |
|---|---|
| `start`, `end` | First and last due day, inclusive, as days in `MOODLEBOX_TIMEZONE`. Without `start`: from today (an overdue deadline has a past day). |
| `course`, `title` | A fragment of the course name or of the title, ignoring accents and case. |
| `include_submitted` | Also return the submitted deadlines. |

It returns `deadlines`, each with `id` (`moodle:<cmid>`), `title`, `course`, `type` (`devoir`
or `test`), `due` (local date-time with its offset), `submitted` and `url`; and `synced_at`,
the last read of Moodle (`null` before the first one).

- **Lia's side:** `LIA_SERVERS` gets `"moodlebox": "http://moodlebox:8000/mcp"` (the service
  name in the shared network) and the token goes in Lia's secret `lia_moodlebox_token`, mounted
  in moodlebox as `moodlebox_lia_token`.
- **MCP gate's side:** the secret `moodlebox_claude_token` is mounted there as
  `claude_moodlebox_token`.

Without any of these secrets, `/mcp` refuses everything.

## To Tempo

With the secret `moodlebox_tempo_token`, after each successful synchronisation, moodlebox sends
each deadline to Tempo (0.22.0 or later) as a **task**:
`POST <MOODLEBOX_TEMPO_URL>/v1/operations/create_event`, `Bearer` token (the one Tempo reads
from its secret `tempo_moodlebox_token`: it only opens items of source `moodle`).

| Field | Value |
|---|---|
| `source`, `external_id` | `moodle`, `moodle:<cmid>`: Tempo updates the same task on every send, without duplicates. |
| `kind` | `task`. |
| `title` | `<course> : <deadline title>` (at most 300 characters). |
| `window_start` | The activity's opening date (assignment: submissions accepted from; quiz: opens), else 1 January 2026; at the latest one minute before the due time. Taken from Moodle only, so the task is the same on every send, open or submitted (next paragraph). |
| `window_end` | The exact due time (individual extension included): Tempo schedules nothing after it. Tempo's `deadline` field is only a day. |
| `splittable` | Yes for an assignment, no for a quiz (done in one sitting). |
| `notes` | « Devoir » or « Test », the course, and the Moodle link. |
| `completed` | `true` once submitted: Tempo completes the task, even without an estimate. |

No duration: Tempo keeps the task **unscheduled** (`to_confirm`) until the user gives an
estimate (to Lia). A task the user has estimated, changed or completed is never overwritten:
Tempo turns a version different from the last one it received into a proposal. Hence the fixed
`window_start`: without it, Tempo would start the work at the time of sending, every send would
be a new version, and a submission or a send after the state is lost would leave a proposal.

- **Only what changed.** A deadline is sent again only if its task differs from the last one
  Tempo answered (new, moved, submitted, renamed). After the state is lost, every deadline not
  yet due is sent again and Tempo finds it unchanged, or updates it in place; one already due
  is not (next point).
- **Deadline already due.** A past deadline that moodlebox never sent is not sent: a task for
  work whose time is over helps nobody. One it sent is sent again when it changes, even after
  its time; read as submitted (in the last quarter of an hour, or late, or Moodle or Tempo
  unavailable around that time), Tempo completes it.
- **Never a deletion.** A deadline missing from a read is neither removed from Tempo nor
  marked done (no `delete_event`).
- **Tempo unreachable** (network, error status, token refused, unreadable answer): the rest
  waits for the next pass, after the next synchronisation; the feed and the MCP server do not
  depend on Tempo.
- **Refusal** (422): logged with Tempo's reason, not sent again until the deadline changes.

Without the secret, nothing is sent (one log line at startup) and everything else works the
same.

## Monitoring

`GET /health` (port 8000, no token, no outside call), made for an Uptime Kuma HTTP probe that
expects 200. The body is `{"status": …, "problem": …, "tempo": …}`:

- **200** `{"status": "ok", "problem": null, …}` when the last synchronisation went through.
- **503** `{"status": "error", "problem": "<reason>", …}` otherwise, with the reason in French:

| `problem` (as emitted) | Meaning |
|---|---|
| « Moodle est injoignable (HTTP 503). » | Moodle did not answer: HTTP status, network error or unreadable answer in parentheses. |
| « Moodle refuse le jeton (invalidtoken) : il est invalide ou a expiré. » | The Moodle token is invalid or has expired. |
| « Moodle a refusé la lecture (…). » | Moodle refused a call (function and error code in parentheses). |
| « La synchronisation a échoué (…). » | Unexpected error during the synchronisation (exception name in parentheses, traceback in the log). |
| « Aucune synchronisation terminée depuis plus de 30 minutes. » | No synchronisation has finished for more than 30 minutes (twice the interval). |

`tempo` is `null` without the secret `moodlebox_tempo_token`; otherwise:

- `synced`: the start of the last pass to Tempo that went through to the end (Tempo received
  every deadline that had changed, refusals included).
- `error` and `error_at`: the last error, in French, and its time; kept after a pass that goes
  through.

| `tempo.error` (as emitted) | Meaning |
|---|---|
| « Envoi à Tempo impossible (HTTP 503) : nouvel essai au prochain passage. » | Sending to Tempo failed; retried at the next pass. In parentheses: the HTTP status, the network error, « réponse illisible » (unreadable answer), or the name of an unexpected exception. |
| « Tempo a refusé moodle:<cmid> (raison dans le journal). » | Tempo refused this task (422). Its reason is only in the log: `/health` is open without a token, and the reason may quote the deadline's title. |

**Tempo never changes the HTTP status of `/health`**, only its `tempo` field: neither an
unreachable Tempo, nor a refusal, nor even an unexpected exception during a pass to Tempo
(logged with its traceback, it only fills `tempo.error`).

## Configuration

Environment variables (prefix `MOODLEBOX_`); secrets are Docker secrets mounted in
`/run/secrets/<name>`.

| Variable / secret | Role |
|---|---|
| `MOODLEBOX_MOODLE_URL` | The Moodle site's address, e.g. `https://moodle.example.org`. |
| secret `moodlebox_moodle_token` | The user's web service token (the mobile app's service, like moodle-mcp's). moodlebox only calls the read functions listed above. |
| secret `moodlebox_calendar_token` | The secret segment of the feed's URL, long and random (e.g. `openssl rand -hex 32`). Must differ from the MCP clients' tokens. |
| secret `moodlebox_lia_token` | Optional: Lia's token (Lia's secret `lia_moodlebox_token`); when set, moodlebox serves Lia. |
| secret `moodlebox_claude_token` | Optional: claude.ai's token, presented by the household MCP gate (the gate's secret `claude_moodlebox_token`); when set, moodlebox serves claude.ai. Must differ from Lia's. |
| secret `moodlebox_tempo_token` | Optional: moodlebox's token for Tempo (Tempo's secret `tempo_moodlebox_token`); when set, each deadline is sent to Tempo ([To Tempo](#to-tempo)). |
| `MOODLEBOX_TEMPO_URL` | Tempo's API (`http://api:8000` by default, the service name in the shared network). |
| `MOODLEBOX_TIMEZONE` | Time zone of the days and times of `moodle_deadlines` (`Europe/Brussels` by default). |
| `MOODLEBOX_STATE_FILE` | The state file (`/state/state.json` by default). |

A missing required setting or an invalid one (an empty calendar token or one equal to an MCP
client's token, two MCP clients with the same token) stops the service at startup with an
error naming it.

## Operations

- **Image:** `ghcr.io/mtx26/moodlebox`, built and published by the CI
  (`.github/workflows/ci.yml`) after the checks, on `main` (`latest`, `sha-<short>`) and on a
  `vX.Y.Z` tag (version `X.Y.Z`, checked against `pyproject.toml`). Non-root user (uid 10004),
  made for a read-only root file system: only the `/state` volume is written
  (`read_only: true`, a named volume on `/state`, a tmpfs on `/tmp`).
- **Network:** outbound Internet access to Moodle; with Tempo, a network shared with its `api`
  service. Port 8000: `/health` for the probe, the feed for Home Assistant, `/mcp` for Lia and
  the MCP gate.
- **Deployment:** one service in a Portainer stack, with the image pinned to a version, the
  `MOODLEBOX_*` variables, the Docker secrets above and the `/state` volume.
- **Logs:** one line per synchronisation (number of deadlines, number to submit) and per change
  (`moodle:<cmid>` new, submitted, no longer submitted, moved); one per send to Tempo
  (`moodle:<cmid>` and Tempo's answer: `created`, `updated`, `unchanged`, `proposed`,
  `completed`, or the refusal with its reason); never a token.
- **Re-reading everything:** stop the service and delete the state file. Deadlines missing from
  Moodle are then forgotten; every deadline not yet due is sent to Tempo again, which updates it
  in place.

## Development

Python 3.13 and [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src tests
uv run pytest -q
```

The tests call no real service: Moodle and Tempo are simulated (`httpx2.MockTransport`).
