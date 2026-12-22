# Operations

How-to guides for running moodlebox. The commands assume a stack named `home`, so the service
is `home_moodlebox` and the state volume is `home_state`. Replace these names, and the image
tag, with yours. Run volume commands on the node that runs moodlebox.

## Connect Home Assistant

1. In Home Assistant, add the integration *Local To-do* and name the list « Remises Moodle ».
   Its entity is `todo.remises_moodle`; another name needs `MOODLEBOX_HA_LIST`.

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=local_todo)

2. Add a person « moodlebox » who can log in, without administrator rights.
3. Log in as « moodlebox », open the profile's *Security* tab and create a long-lived access
   token.
4. Store it as a Docker secret:

   ```sh
   printf %s "$TOKEN" | docker secret create moodlebox_ha_token -
   ```

5. In the stack file, mount `moodlebox_ha_token` and set `MOODLEBOX_HA_URL` to an address of
   Home Assistant that moodlebox can reach, e.g. `http://homeassistant.local:8123`.
6. Redeploy. After the next pass, `/health` shows a `home_assistant.synced` time. The log shows
   one `list: moodle:<cmid> added` line per deadline not yet due.
7. Show `todo.remises_moodle` on a dashboard, e.g. with a *To-do list* card.

## Share a token with another service

Each MCP client has a name in `MOODLEBOX_MCP_CLIENTS` and a token: one Docker secret, mounted
in moodlebox as `moodlebox_<name>_token`. The client mounts it under its own name. Example for
a client named `lia`:

1. Add the name to the setting, e.g. `MOODLEBOX_MCP_CLIENTS: lia,claude`.
2. Create the secret once:

   ```sh
   openssl rand -hex 32 | docker secret create lia_moodlebox_token -
   ```

3. Mount it in moodlebox under its target name:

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

4. Mount it in the client the same way, then redeploy both stacks.

## Connect Lia

1. Share a token with Lia as above, e.g. as the client `lia`.
2. Add moodlebox to Lia's `LIA_SERVERS`: `"moodlebox": "http://moodlebox:8000/mcp"`. Both
   services must share a network.
3. Ask Lia: "What do I have to hand in this week?"

## Connect claude.ai

1. Share a token with the gate as above, e.g. as the client `claude`.
2. Declare moodlebox in the household MCP gate. The gate exposes each tool with the prefix
   `moodlebox_`, e.g. `moodlebox_moodle_deadlines` ([rights](mcp.md#rights)).

## Size the memory

`moodle_file_text` holds the whole file in memory while it extracts the text. If you set a
memory limit on the service, leave room for the largest file in your courses.

## Upgrade

1. Read the release notes on GitHub.
2. Change the image tag in the stack file, e.g. `ghcr.io/mtx26/moodlebox:0.5.0`.
3. Redeploy the stack.
4. Check that `/health` answers 200 after the first pass.

## Re-read everything from Moodle

Use this when the state looks wrong. moodlebox forgets the deadlines Moodle no longer lists, and
the next pass removes their items from the list.

1. Stop moodlebox:

   ```sh
   docker service scale home_moodlebox=0
   ```

2. Delete the state file:

   ```sh
   docker run --rm -v home_state:/state ghcr.io/mtx26/moodlebox:0.5.0 rm /state/state.json
   ```

3. Start moodlebox:

   ```sh
   docker service scale home_moodlebox=1
   ```

## Roll back

1. Read the release notes of the versions you leave: an earlier version may need other
   settings.
2. Set the previous image tag in the stack file.
3. Redeploy the stack.

The state file stays readable: a version ignores the keys it does not know and drops them on its
next save. One exception: a deadline of a type the earlier version does not read (for example a
`workshop` kept by 0.7.0, going back to 0.6.0) makes every pass fail. Delete `/state/state.json`
then: the next pass rebuilds it from Moodle.
