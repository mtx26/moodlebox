# moodlebox

moodlebox is my home's Moodle service. It reads my Moodle deadlines (assignments and quizzes)
and whether I have submitted them. It keeps them in a Home Assistant to-do list, « Remises
Moodle »: one item per deadline, due at its exact time, ticked once I submit.

Its MCP server lets Lia, the household assistant, and claude.ai read Moodle: deadlines,
courses, course pages, files, assignments, grades, announcements, forums and notifications.
Both can also save an assignment's text submission, once I confirm it.

moodlebox writes nothing else to Moodle. Moodle keeps the list: moodlebox rewrites what I change
by hand on a deadline's item, and never touches my own items. It plans no work.

```mermaid
flowchart LR
    Moodle -->|web service| moodlebox
    moodlebox -->|to-do list| HA[Home Assistant]
    moodlebox -->|MCP: read tools, text submission| Lia
    moodlebox -->|MCP through the MCP gate: read tools, text submission| Claude[claude.ai]
```

## Install

moodlebox runs as a Docker Swarm service. The CI publishes the image
`ghcr.io/mtx26/moodlebox:<version>`. Pin a version.

```yaml
services:
  moodlebox:
    image: ghcr.io/mtx26/moodlebox:0.5.0
    read_only: true
    environment:
      MOODLEBOX_MOODLE_URL: https://moodle.example.org
      MOODLEBOX_HA_URL: http://homeassistant.local:8123
    secrets:
      - moodlebox_moodle_token
      - moodlebox_ha_token
    volumes:
      - state:/state
      - type: tmpfs
        target: /tmp
    ports:
      - "8000:8000"

volumes:
  state:

secrets:
  moodlebox_moodle_token:
    external: true
  moodlebox_ha_token:
    external: true
```

## Configure

1. Create the Moodle secret with your token for Moodle's mobile app web service:
   `printf %s "$TOKEN" | docker secret create moodlebox_moodle_token -`.
2. In Home Assistant, create the Local To-do list « Remises Moodle » and a token for a non-admin
   user, then store it in the secret `moodlebox_ha_token`
   ([how](docs/operations.md#connect-home-assistant)). Without `MOODLEBOX_HA_URL` and this
   secret, moodlebox writes no list.
3. Optional: add `moodlebox_lia_token` and `moodlebox_claude_token` to serve Lia and claude.ai.

All settings: [docs/configuration.md](docs/configuration.md).

## Use

- **Home Assistant:** show the list `todo.remises_moodle` on a dashboard. moodlebox updates it
  every 15 minutes.
- **Lia and claude.ai:** connect them to `http://<host>:8000/mcp`. The tools:
  [docs/mcp.md](docs/mcp.md).
- **Monitoring:** probe `http://<host>:8000/health`. It answers 200 when Moodle was read
  recently.

Step by step: [docs/operations.md](docs/operations.md).

## Documentation

Strings that moodlebox emits (list items, `/health` messages, MCP tool descriptions and errors)
are in French. The docs quote them exactly, between « ».

| Document | Kind | Content |
|---|---|---|
| [Synchronisation](docs/synchronisation.md) | Explanation | What one pass reads from Moodle, keeps and writes to the list. |
| [Home Assistant list](docs/list.md) | Reference | The items, the calls to Home Assistant and the rules of a pass. |
| [MCP server](docs/mcp.md) | Reference | Access, rights per client, errors and the tools. |
| [Monitoring](docs/monitoring.md) | Reference | `/health` fields and messages, log lines. |
| [Configuration](docs/configuration.md) | Reference | Variables, secrets, files, ports, image. |
| [Operations](docs/operations.md) | How-to | Connect clients, upgrade, re-read Moodle, roll back. |
| [Development](docs/development.md) | How-to | Run the checks, release a version. |
