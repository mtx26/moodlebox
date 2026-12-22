# Configuration

Reference of every setting, file and port.

## Environment variables

| Variable | Default | Role |
|---|---|---|
| `MOODLEBOX_MOODLE_URL` | required | The Moodle site as Moodle writes it in its links, e.g. `https://moodle.example.org`. `moodle_file_text` reads only files under this address. |
| `MOODLEBOX_HA_URL` | none | Home Assistant, e.g. `http://homeassistant.local:8123`. With the secret `moodlebox_ha_token`, moodlebox keeps the list. Without either, it writes nothing. |
| `MOODLEBOX_HA_LIST` | `todo.remises_moodle` | The entity of the Local To-do list moodlebox keeps ([Home Assistant list](list.md)). |
| `MOODLEBOX_HA_SUMMARY` | the language's | Template of an item's summary ([fields](list.md#templates)). By language: `{course} : {title}` (`fr`), `{course}: {title}` (`en`). |
| `MOODLEBOX_HA_DESCRIPTION` | `{kind} · {course}` | Template of an item's description. The Moodle link always follows on a last line. Empty: the link alone. |
| `MOODLEBOX_LIST_OVERDUE` | `false` | `true`: also add to the list the deadlines already due and not submitted. |
| `MOODLEBOX_LANGUAGE` | `fr` | `fr` or `en`: the language of the texts moodlebox writes: the MCP server's instructions, tool descriptions and errors, `/health`'s messages, the list's default summary and the deadline kinds (`{kind}`). What moodlebox reads in Moodle is never translated. The logs are in English. |
| `MOODLEBOX_DEADLINE_TYPES` | `assign,quiz` | Comma-separated activity types read as deadlines, among `assign` (assignment), `quiz`, `workshop`, `lesson` and `feedback` ([what each one reads](synchronisation.md#what-moodlebox-reads)). Empty: no deadline is read. |
| `MOODLEBOX_TIMEZONE` | `Europe/Brussels` | Time zone of the MCP tools (the days of `moodle_deadlines` and every time a tool returns) and of the due times written to the list. |
| `MOODLEBOX_SYNC_INTERVAL` | `15` | Minutes between two passes, at least `1` ([Synchronisation](synchronisation.md)). `/health` reports a problem after twice this interval without a pass. |
| `MOODLEBOX_LOOKBACK_DAYS` | `30` | Days, at least `0`: a pass still reads deadlines due in the last `n` days, and a deadline leaves the state `n` days after its due time. |
| `MOODLEBOX_COURSES_INCLUDE` | empty | Comma-separated course ids (`course_id`, e.g. `12,34`): moodlebox reads only these courses. Empty: every visible course. |
| `MOODLEBOX_COURSES_EXCLUDE` | empty | Comma-separated course ids moodlebox leaves out. |
| `MOODLEBOX_SKIP_ENDED_COURSES` | `false` | `true`: leave out the courses whose end date is past. A course without an end date stays. |
| `MOODLEBOX_MCP_CLIENTS` | empty | Comma-separated names of the MCP clients, made of `a-z`, `0-9` and `_`, e.g. `assistant,gate`. Each one's token is the secret `moodlebox_<name>_token`. Empty: `/mcp` refuses every request. |
| `MOODLEBOX_ALLOW_SUBMIT` | `false` | `true`: offer `moodle_submit_assignment`, the only tool that writes to Moodle. `false`: the tool is not listed and moodlebox only reads Moodle. |
| `MOODLEBOX_STATE_FILE` | `/state/state.json` | The state file. |

The course settings apply to every read: the deadlines, the list and the MCP tools.

## Docker secrets

moodlebox reads each secret from the file `/run/secrets/<name>`. It strips spaces and line
breaks around the value.

| Secret | Required | Role |
|---|---|---|
| `moodlebox_moodle_token` | yes | The user's Moodle web service token, for the mobile app's service, which allows file downloads. moodlebox reads Moodle with it. With `MOODLEBOX_ALLOW_SUBMIT`, it also writes an assignment's text submission, when a client asks ([MCP server](mcp.md#moodle_submit_assignment)). |
| `moodlebox_<name>_token` | no | The token of the MCP client `<name>` of `MOODLEBOX_MCP_CLIENTS` for `/mcp`. The client holds the same value ([share a token](operations.md#share-a-token-with-another-service)). Without it, the client is off. |
| `moodlebox_ha_token` | no | A long-lived access token of Home Assistant's non-admin user « moodlebox ». Without it, moodlebox writes no list. |

## Startup checks

moodlebox stops at startup, with an error that names the setting, when:

- a required setting is missing or invalid;
- two MCP clients share a token, because moodlebox tells clients apart by their token alone.

## Files

| Path | Role |
|---|---|
| `/state` | The only writable path. Mount a named volume. |
| `/state/state.json` | The state, described in [Synchronisation](synchronisation.md#what-moodlebox-keeps). |
| `/state/state.tmp` | The next state, written before it replaces `state.json`. |
| `/tmp` | Working directory. Mount a tmpfs when the root file system is read-only. |

## Ports and paths

Everything listens on port 8000.

| Path | Access | For |
|---|---|---|
| `/health` | open | The monitoring probe. See [Monitoring](monitoring.md). |
| `/mcp` | `Bearer` client token | The MCP clients. See [MCP server](mcp.md). |

Any other path needs a client token and gets 401 without one.

## Network

- Outbound HTTPS to the Moodle site.
- Outbound to `MOODLEBOX_HA_URL`.
- Inbound port 8000 from the probe and the MCP clients.

Calls to Moodle and Home Assistant time out after 60 seconds.

## Image

`ghcr.io/mtx26/moodlebox`, built by the CI:

| Tag | Built from |
|---|---|
| `edge`, `sha-<short>` | Each push to `main`. |
| `X.Y.Z`, `latest` | The tag `vX.Y.Z`. The CI checks it against `pyproject.toml`. `latest` is always the last release. |

The image runs as a non-root user (uid 10004) and writes only to `/state`. It works with a
read-only root file system.
