# Operations

How-to guides for running moodlebox. The commands assume a stack named `home`, so the service
is `home_moodlebox` and the state volume is `home_state`. Replace these names, and the image
tag, with yours. Run volume commands on the node that runs moodlebox.

## Connect Home Assistant

1. In Home Assistant, add the integration *Remote Calendar*.
2. Give it the URL `http://<host>:8000/calendar/<calendar token>.ics`.
3. Remote Calendar re-reads the feed once a day. To see a submission within 15 minutes, add an
   automation that refreshes the calendar. Use your calendar's entity id:

   ```yaml
   alias: Refresh Moodle deadlines
   triggers:
     - trigger: time_pattern
       minutes: /15
   actions:
     - action: homeassistant.update_entity
       target:
         entity_id: calendar.remises_moodle
   ```

## Share a token with another service

Each client token is one Docker secret. The other service mounts it under its own name.

| Client | Docker secret | Mounted in moodlebox as | Mounted in the client as |
|---|---|---|---|
| Lia | `lia_moodlebox_token` | `moodlebox_lia_token` | `lia_moodlebox_token` |
| MCP gate | `moodlebox_claude_token` | `moodlebox_claude_token` | `claude_moodlebox_token` |
| Tempo | `tempo_moodlebox_token` | `moodlebox_tempo_token` | `tempo_moodlebox_token` |

1. Create the secret once:

   ```sh
   openssl rand -hex 32 | docker secret create lia_moodlebox_token -
   ```

2. Mount it in moodlebox under its target name:

   ```yaml
   services:
     moodlebox:
       secrets:
         - source: lia_moodlebox_token
           target: moodlebox_lia_token
   secrets:
     lia_moodlebox_token:
       external: true
   ```

3. Mount it in the client the same way, then redeploy both stacks.

## Connect Lia

1. Share the Lia token as above.
2. Add moodlebox to Lia's `LIA_SERVERS`: `"moodlebox": "http://moodlebox:8000/mcp"`. Both
   services must share a network.
3. Ask Lia: "What do I have to hand in this week?"

## Connect claude.ai

1. Share the gate token as above.
2. Declare moodlebox in the household MCP gate. The gate exposes each tool with the prefix
   `moodlebox_`, e.g. `moodlebox_moodle_deadlines`. Only claude.ai gets
   `moodlebox_moodle_submit_assignment` ([rights](mcp.md#rights)).

## Send tasks to Tempo

1. Check that Tempo runs 0.22.1 or later ([why](tempo.md#one-task-per-deadline)).
2. Share the Tempo token as above.
3. Attach moodlebox to a network shared with Tempo's API. If that service is not reachable as
   `api`, set `MOODLEBOX_TEMPO_URL`.
4. Redeploy. After the next pass, `/health` shows a `tempo.synced` time. The log shows one
   `Tempo: moodle:<cmid> created` line per deadline not yet due (`completed` for one already
   submitted).

## Size the memory

`moodle_file_text` holds the whole file in memory while it extracts the text. If you set a
memory limit on the service, leave room for the largest file in your courses.

## Upgrade

1. Read the release notes on GitHub.
2. Change the image tag in the stack file, e.g. `ghcr.io/mtx26/moodlebox:0.3.0`.
3. Redeploy the stack.
4. Check that `/health` answers 200 after the first pass.

## Re-read everything from Moodle

Use this when the state looks wrong. moodlebox forgets the deadlines Moodle no longer lists,
and re-sends Tempo every deadline not yet due ([why that is safe](tempo.md#when-moodlebox-loses-track)).

1. Stop moodlebox:

   ```sh
   docker service scale home_moodlebox=0
   ```

2. Delete the state file:

   ```sh
   docker run --rm -v home_state:/state ghcr.io/mtx26/moodlebox:0.3.0 rm /state/state.json
   ```

3. Start moodlebox:

   ```sh
   docker service scale home_moodlebox=1
   ```

## Recover after restoring Tempo's database

After Tempo's database comes back from a dump, Tempo misses what moodlebox sent since the dump.
moodlebox does not know that and sends only what changes. Make it re-send everything.

1. Stop moodlebox:

   ```sh
   docker service scale home_moodlebox=0
   ```

2. Remove the `tempo` key from the state file. The deadlines stay:

   ```sh
   docker run --rm -v home_state:/state ghcr.io/mtx26/moodlebox:0.3.0 python -c 'import json, pathlib; p = pathlib.Path("/state/state.json"); s = json.loads(p.read_text()); s.pop("tempo", None); p.write_text(json.dumps(s))'
   ```

3. Start moodlebox:

   ```sh
   docker service scale home_moodlebox=1
   ```

4. Check the log. Each deadline not yet due gives a `Tempo: moodle:<cmid> …` line.

moodlebox does not re-send deadlines already due. In Tempo, check those created or submitted
since the dump: a missing one stays missing, and an open one stays open. Complete it through
Lia if needed.

## Roll back

1. Set the previous image tag in the stack file.
2. Redeploy the stack.

The state file stays readable. An earlier version ignores the keys it does not know and drops
them on its next save. Versions before 0.2.0 send nothing to Tempo and drop the `tempo` key.
When you upgrade again, moodlebox re-sends every deadline not yet due, as after
[re-reading everything](#re-read-everything-from-moodle). The tasks already in Tempo stay as
they are.
