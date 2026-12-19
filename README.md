# moodlebox

moodlebox is my home's Moodle service. It reads my Moodle deadlines (assignments and quizzes)
and whether I have submitted them. It passes them on:

- to Home Assistant, as an event at the exact due time of each deadline left to submit (ICS
  feed);
- to Tempo, my planner, as one task per deadline. The task waits for my estimate and is
  completed once I submit.

Its MCP server lets Lia, the household assistant, and claude.ai read Moodle: deadlines,
courses, course pages, files, assignments, grades, announcements, forums and notifications.
claude.ai alone can also save an assignment's text submission, once I confirm it.

moodlebox writes nothing else to Moodle. It plans no work and deletes nothing in Tempo.

```mermaid
flowchart LR
    Moodle -->|web service| moodlebox
    moodlebox -->|ICS feed| HA[Home Assistant]
    moodlebox -->|MCP: read tools| Lia
    moodlebox -->|MCP through the MCP gate: read tools, text submission| Claude[claude.ai]
    moodlebox -->|one task per deadline| Tempo
```

## Install

moodlebox runs as a Docker Swarm service. The CI publishes the image
`ghcr.io/mtx26/moodlebox:<version>`. Pin a version.

```yaml
services:
  moodlebox:
    image: ghcr.io/mtx26/moodlebox:0.3.0
    read_only: true
    environment:
      MOODLEBOX_MOODLE_URL: https://moodle.example.org
    secrets:
      - moodlebox_moodle_token
      - moodlebox_calendar_token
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
  moodlebox_calendar_token:
    external: true
```

To send tasks to Tempo, run Tempo 0.22.1 or later
([why](docs/tempo.md#one-task-per-deadline)).

## Configure

1. Create the Moodle secret with your token for Moodle's mobile app web service:
   `printf %s "$TOKEN" | docker secret create moodlebox_moodle_token -`.
2. Create the feed secret:
   `openssl rand -hex 32 | docker secret create moodlebox_calendar_token -`.
3. Optional: add `moodlebox_lia_token`, `moodlebox_claude_token` and `moodlebox_tempo_token`
   to serve Lia and claude.ai and to send tasks to Tempo.

All settings: [docs/configuration.md](docs/configuration.md).

## Use

- **Home Assistant:** add a *Remote Calendar* with
  `http://<host>:8000/calendar/<calendar token>.ics`.
- **Lia and claude.ai:** connect them to `http://<host>:8000/mcp`. The tools:
  [docs/mcp.md](docs/mcp.md).
- **Tempo:** give a task its estimate through Lia. Tempo then plans the work before the due
  time.
- **Monitoring:** probe `http://<host>:8000/health`. It answers 200 when Moodle was read
  recently.

Step by step: [docs/operations.md](docs/operations.md).

## Documentation

Strings that moodlebox emits (calendar name, `/health` messages, MCP tool descriptions and
errors) are in French. The docs quote them exactly, between « ».

| Document | Kind | Content |
|---|---|---|
| [Synchronisation](docs/synchronisation.md) | Explanation | What one pass reads from Moodle, keeps and sends. |
| [Deadlines in Tempo](docs/tempo.md) | Explanation | How a deadline lives as a Tempo task, and what Tempo protects. |
| [Tempo task](docs/tempo-task.md) | Reference | The request sent to Tempo, its fields and its send rules. |
| [Feed](docs/feed.md) | Reference | The ICS feed. |
| [MCP server](docs/mcp.md) | Reference | Access, rights per client, errors and the tools. |
| [Monitoring](docs/monitoring.md) | Reference | `/health` fields and messages, log lines. |
| [Configuration](docs/configuration.md) | Reference | Variables, secrets, files, ports, image. |
| [Operations](docs/operations.md) | How-to | Connect clients, upgrade, re-read Moodle, recover after a Tempo restore, roll back. |
| [Development](docs/development.md) | How-to | Run the checks, release a version. |
