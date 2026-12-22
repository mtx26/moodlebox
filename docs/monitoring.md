# Monitoring

Reference of `/health` and of the log lines.

## `GET /health`

Port 8000, no token. moodlebox answers from memory and calls nothing. It is made for an Uptime
Kuma HTTP probe that expects 200.

| Status | When |
|---|---|
| 200 | The last pass finished less than twice `MOODLEBOX_SYNC_INTERVAL` ago (30 minutes by default) and read Moodle whole. |
| 503 | The last pass failed, or no pass has finished for more than twice the interval. |

Right after startup, before the first pass ends, `/health` answers 200.

The Home Assistant list never changes the HTTP status. It only fills the `home_assistant`
field.

### Body

```json
{
  "status": "ok",
  "problem": null,
  "home_assistant": {
    "synced": "2027-01-10T08:00:02.123456+00:00",
    "error": null,
    "error_at": null
  }
}
```

| Field | Value |
|---|---|
| `status` | `ok` (200) or `error` (503). |
| `problem` | `null`, or the reason for 503, in `MOODLEBOX_LANGUAGE` (next table). |
| `home_assistant` | `null` without `MOODLEBOX_HA_URL` or the secret `moodlebox_ha_token`. Otherwise an object (below). |
| `home_assistant.synced` | Start of the last pass to the list that went to the end: the list then matched the state. `null` before the first. |
| `home_assistant.error` | The last error of a pass to the list, in `MOODLEBOX_LANGUAGE`. It stays after a later pass succeeds. |
| `home_assistant.error_at` | The time of `home_assistant.error`. |

Compare `home_assistant.error_at` with `home_assistant.synced` to know whether the error is
still current.

### `problem` messages

The tables quote the French messages; `src/moodlebox/language.py` holds the English ones.

| Message | Meaning |
|---|---|
| « Moodle est injoignable (HTTP 503). » | Moodle did not answer. In parentheses: the HTTP status, the network error, or « réponse illisible » (unreadable answer). |
| « Moodle refuse le jeton (invalidtoken) : il est invalide ou a expiré. » | The Moodle token is invalid or expired. |
| « Moodle a refusé la lecture (…). » | Moodle refused a call. In parentheses: the function and the error code. |
| « La synchronisation a échoué (…). » | Unexpected error. In parentheses: the exception name. The traceback is in the log. |
| « Aucune synchronisation terminée depuis plus de <n> minutes. » | No pass has finished for more than twice `MOODLEBOX_SYNC_INTERVAL`. |

### `home_assistant.error` messages

| Message | Meaning |
|---|---|
| « Écriture dans la liste Home Assistant impossible (HTTP 503) : nouvel essai au prochain passage. » | Home Assistant did not do what moodlebox asked. moodlebox retries at the next pass. In parentheses: the HTTP status (401: the token is wrong or revoked; 500: e.g. Home Assistant has no list `MOODLEBOX_HA_LIST`), the network error, « réponse illisible » (unreadable answer), or the name of an unexpected exception. |

## Logs

One line per event in the container log, after the time, the level and the logger name. No
token ever appears.

| Line | When |
|---|---|
| `new deadline: moodle:<cmid>` | A deadline appears for the first time. |
| `deadline submitted: moodle:<cmid>` | It is now submitted. |
| `deadline no longer submitted: moodle:<cmid>` | Its submission was reopened. |
| `deadline moved: moodle:<cmid>` | Its due time changed. |
| `synchronised: <n> deadline(s), <m> to submit` | A pass read Moodle whole: `n` deadlines read, `m` not submitted in the state. |
| `synchronisation failed: <reason>` | Moodle failed (warning). |
| `synchronisation failed` | Unexpected error during a pass (error), followed by its traceback. |
| `list: moodle:<cmid> added` | The deadline's item was added to the list. |
| `list: moodle:<cmid> updated` | The deadline's item differed from Moodle and was rewritten. |
| `list: moodle:<cmid> removed` | An extra item of the deadline, or the item of a deadline no longer in the state, was removed. |
| `Home Assistant unavailable (<reason>): the rest waits for the next pass` | A call to Home Assistant failed (warning). |
| `writing the Home Assistant list failed` | Unexpected error during a pass to the list (error), followed by its traceback. |
| `Tool '<tool>' failed: 'Error executing tool <tool>: <message>'` | A tool returned an error, logged by the MCP SDK: the message the model reads ([errors](mcp.md#errors)). |
| `Tool '<tool>' raised an unexpected exception` | Unexpected error in a tool, logged by the MCP SDK (error), followed by its traceback. |
| `no Home Assistant URL or token (MOODLEBOX_HA_URL, secret moodlebox_ha_token): the list is not written` | At startup, without Home Assistant's URL or token. |
