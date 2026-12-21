# Configuration

Reference of every setting, file and port.

## Environment variables

| Variable | Default | Role |
|---|---|---|
| `MOODLEBOX_MOODLE_URL` | required | The Moodle site as Moodle writes it in its links, e.g. `https://moodle.example.org`. `moodle_file_text` reads only files under this address. |
| `MOODLEBOX_HA_URL` | none | Home Assistant, e.g. `http://homeassistant.local:8123`. With the secret `moodlebox_ha_token`, moodlebox keeps the list. Without either, it writes nothing. |
| `MOODLEBOX_HA_LIST` | `todo.remises_moodle` | The entity of the Local To-do list moodlebox keeps ([Home Assistant list](list.md)). |
| `MOODLEBOX_TIMEZONE` | `Europe/Brussels` | Time zone of the MCP tools (the days of `moodle_deadlines` and every time a tool returns) and of the due times written to the list. |
| `MOODLEBOX_STATE_FILE` | `/state/state.json` | The state file. |

## Docker secrets

moodlebox reads each secret from the file `/run/secrets/<name>`. It strips spaces and line
breaks around the value.

| Secret | Required | Role |
|---|---|---|
| `moodlebox_moodle_token` | yes | The user's Moodle web service token, for the mobile app's service, which allows file downloads. moodlebox reads Moodle with it. It writes only an assignment's text submission, when a client asks ([MCP server](mcp.md#moodle_submit_assignment)). |
| `moodlebox_lia_token` | no | Lia's token for `/mcp`. Lia holds the same value in its secret `lia_moodlebox_token`. |
| `moodlebox_claude_token` | no | claude.ai's token for `/mcp`, presented by the household MCP gate. The gate holds the same value in its secret `claude_moodlebox_token`. |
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
| `/mcp` | `Bearer` client token | Lia and the MCP gate. See [MCP server](mcp.md). |

Any other path needs a client token and gets 401 without one.

## Network

- Outbound HTTPS to the Moodle site.
- Outbound to `MOODLEBOX_HA_URL`.
- Inbound port 8000 from the probe, Lia and the MCP gate.

Calls to Moodle and Home Assistant time out after 60 seconds.

## Image

`ghcr.io/mtx26/moodlebox`, built by the CI:

| Tag | Built from |
|---|---|
| `edge`, `sha-<short>` | Each push to `main`. |
| `X.Y.Z`, `latest` | The tag `vX.Y.Z`. The CI checks it against `pyproject.toml`. `latest` is always the last release. |

The image runs as a non-root user (uid 10004) and writes only to `/state`. It works with a
read-only root file system.
