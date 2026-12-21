# Configuration

Reference of every setting, file and port.

## Environment variables

| Variable | Default | Role |
|---|---|---|
| `MOODLEBOX_MOODLE_URL` | required | The Moodle site as Moodle writes it in its links, e.g. `https://moodle.example.org`. `moodle_file_text` reads only files under this address. |
| `MOODLEBOX_TEMPO_URL` | `http://api:8000` | Tempo's API. The default is Tempo's `api` service on a shared network. |
| `MOODLEBOX_TIMEZONE` | `Europe/Brussels` | Time zone of the MCP tools: the days of `moodle_deadlines` and every time a tool returns. |
| `MOODLEBOX_STATE_FILE` | `/state/state.json` | The state file. |

## Docker secrets

moodlebox reads each secret from the file `/run/secrets/<name>`. It strips spaces and line
breaks around the value.

| Secret | Required | Role |
|---|---|---|
| `moodlebox_moodle_token` | yes | The user's Moodle web service token, for the mobile app's service, which allows file downloads. moodlebox reads Moodle with it. It writes only an assignment's text submission, when claude.ai asks ([MCP server](mcp.md#moodle_submit_assignment)). |
| `moodlebox_calendar_token` | yes | The secret segment of the feed URL. Make it long and random, e.g. `openssl rand -hex 32`. |
| `moodlebox_lia_token` | no | Lia's token for `/mcp`. Lia holds the same value in its secret `lia_moodlebox_token`. |
| `moodlebox_claude_token` | no | claude.ai's token for `/mcp`, presented by the household MCP gate. The gate holds the same value in its secret `claude_moodlebox_token`. |
| `moodlebox_tempo_token` | no | moodlebox's token for Tempo. Tempo holds the same value in its secret `tempo_moodlebox_token`. Without it, nothing is sent to Tempo. |

## Startup checks

moodlebox stops at startup, with an error that names the setting, when:

- a required setting is missing or invalid;
- the calendar token is empty;
- the calendar token equals an MCP client's token, because the feed URL must never open `/mcp`;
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
| `/calendar/<calendar token>.ics` | token in the URL | Home Assistant. See [Feed](feed.md). |
| `/mcp` | `Bearer` client token | Lia and the MCP gate. See [MCP server](mcp.md). |

Any other path needs a client token and gets 401 without one.

## Network

- Outbound HTTPS to the Moodle site.
- With Tempo: a network shared with Tempo's API service.
- Inbound port 8000 from the probe, Home Assistant, Lia and the MCP gate.

Calls to Moodle and Tempo time out after 60 seconds.

## Image

`ghcr.io/mtx26/moodlebox`, built by the CI:

| Tag | Built from |
|---|---|
| `edge`, `sha-<short>` | Each push to `main`. |
| `X.Y.Z`, `latest` | The tag `vX.Y.Z`. The CI checks it against `pyproject.toml`. `latest` is always the last release. |

The image runs as a non-root user (uid 10004) and writes only to `/state`. It works with a
read-only root file system.
