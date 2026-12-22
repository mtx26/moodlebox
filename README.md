# moodlebox

[![Version](https://img.shields.io/github/v/tag/mtx26/moodlebox?label=version)](https://github.com/mtx26/moodlebox/tags)
[![CI](https://github.com/mtx26/moodlebox/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mtx26/moodlebox/actions/workflows/ci.yml?query=branch%3Amain)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

moodlebox connects a student's Moodle to Home Assistant. It reads the Moodle deadlines
(assignments and quizzes, and on request workshops, lessons and feedbacks) and whether they are
submitted, and keeps them in a Home Assistant
to-do list, « Remises Moodle »: one item per deadline, due at its exact time, ticked once
submitted.

Its MCP server lets [Lia](https://github.com/mtx26/Lia), a conversational assistant for Home
Assistant, and claude.ai read Moodle: deadlines, courses, course pages, files, assignments,
grades, announcements, forums and notifications. With `MOODLEBOX_ALLOW_SUBMIT`, they can also
save an assignment's text submission, once the user confirms it.

moodlebox writes nothing else to Moodle. Moodle keeps the list: moodlebox rewrites a manual
change on a deadline's item, and never touches the user's own items. It plans no work.

```mermaid
flowchart LR
    Moodle -->|web service| moodlebox
    moodlebox -->|to-do list| HA[Home Assistant]
    moodlebox -->|MCP: read tools, text submission| Lia
    moodlebox -->|MCP through the MCP gate: read tools, text submission| Claude[claude.ai]
```

## Features

- **Deadlines in Home Assistant**: one to-do item per deadline, ticked once submitted, checked
  activity by activity.
- **Read Moodle in conversation** through the MCP server: courses, files, grades, forums and
  more.
- **Text submissions**, when enabled, only when the user asks and confirms.
- **Monitoring**: a `/health` probe.

## Requirements

- A Docker host (Docker Swarm for the secrets shown below).
- A Moodle site with the mobile app web service enabled, and the user's token for it.
- Home Assistant, with the Local To-do integration.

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
3. Optional: name the MCP clients in `MOODLEBOX_MCP_CLIENTS` and add each one's secret
   `moodlebox_<name>_token` ([how](docs/operations.md#share-a-token-with-another-service)).

All settings: [docs/configuration.md](docs/configuration.md).

## Use

- **Home Assistant:** show the list `todo.remises_moodle` on a dashboard. moodlebox updates it
  every `MOODLEBOX_SYNC_INTERVAL` minutes.
- **Lia and claude.ai:** connect them to `http://<host>:8000/mcp`. The tools:
  [docs/mcp.md](docs/mcp.md).
- **Monitoring:** probe `http://<host>:8000/health`. It answers 200 when Moodle was read
  recently.

Step by step: [docs/operations.md](docs/operations.md).

## Documentation

Strings that moodlebox emits (list items, `/health` messages, MCP tool descriptions and errors)
are in French or English (`MOODLEBOX_LANGUAGE`, French by default). The docs quote the French
ones exactly, between « ».

| Document | Kind | Content |
|---|---|---|
| [Synchronisation](docs/synchronisation.md) | Explanation | What one pass reads from Moodle, keeps and writes to the list. |
| [Home Assistant list](docs/list.md) | Reference | The items, the calls to Home Assistant and the rules of a pass. |
| [MCP server](docs/mcp.md) | Reference | Access, rights per client, errors and the tools. |
| [Monitoring](docs/monitoring.md) | Reference | `/health` fields and messages, log lines. |
| [Configuration](docs/configuration.md) | Reference | Variables, secrets, files, ports, image. |
| [Operations](docs/operations.md) | How-to | Connect clients, upgrade, re-read Moodle, roll back. |
| [Development](docs/development.md) | How-to | Run the checks, release a version. |
| [Software model](docs/model/README.md) | Explanation | Architecture, classes, behaviour and stored data, in UML. |

## Support

Report bugs and ask questions in [GitHub issues](https://github.com/mtx26/moodlebox/issues).

## License

moodlebox is released under the [MIT License](LICENSE). See [NOTICE](NOTICE) for third-party
notices.
