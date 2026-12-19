# Monitoring

Reference of `/health` and of the log lines.

## `GET /health`

Port 8000, no token. moodlebox answers from memory and calls nothing. It is made for an Uptime
Kuma HTTP probe that expects 200.

| Status | When |
|---|---|
| 200 | The last pass finished less than 30 minutes ago and read Moodle whole. |
| 503 | The last pass failed, or no pass has finished for more than 30 minutes. |

Right after startup, before the first pass ends, `/health` answers 200.

Tempo never changes the HTTP status. It only fills the `tempo` field.

### Body

```json
{
  "status": "ok",
  "problem": null,
  "tempo": {
    "synced": "2027-01-10T08:00:02.123456+00:00",
    "error": null,
    "error_at": null
  }
}
```

| Field | Value |
|---|---|
| `status` | `ok` (200) or `error` (503). |
| `problem` | `null`, or the reason for 503, in French (next table). |
| `tempo` | `null` without the secret `moodlebox_tempo_token`. Otherwise an object (below). |
| `tempo.synced` | Start of the last pass to Tempo that went to the end: Tempo got every changed task, refusals included. `null` before the first. |
| `tempo.error` | The last Tempo error, in French. It stays after a later pass succeeds. |
| `tempo.error_at` | The time of `tempo.error`. |

Compare `tempo.error_at` with `tempo.synced` to know whether the error is still current.

### `problem` messages

| Message | Meaning |
|---|---|
| « Moodle est injoignable (HTTP 503). » | Moodle did not answer. In parentheses: the HTTP status, the network error, or « réponse illisible » (unreadable answer). |
| « Moodle refuse le jeton (invalidtoken) : il est invalide ou a expiré. » | The Moodle token is invalid or expired. |
| « Moodle a refusé la lecture (…). » | Moodle refused a call. In parentheses: the function and the error code. |
| « La synchronisation a échoué (…). » | Unexpected error. In parentheses: the exception name. The traceback is in the log. |
| « Aucune synchronisation terminée depuis plus de 30 minutes. » | No pass has finished for more than 30 minutes (twice the interval). |

### `tempo.error` messages

| Message | Meaning |
|---|---|
| « Envoi à Tempo impossible (HTTP 503) : nouvel essai au prochain passage. » | Sending failed. moodlebox retries at the next pass. In parentheses: the HTTP status, the network error, « réponse illisible », or the name of an unexpected exception. |
| « Tempo a refusé moodle:<cmid> (raison dans le journal). » | Tempo refused this task (422). The reason is only in the log, because `/health` has no token and the reason may quote the deadline's title. |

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
| `Tempo: moodle:<cmid> <outcome>` | Tempo's answer: `created`, `updated`, `unchanged`, `proposed` or `completed`. |
| `Tempo refused moodle:<cmid>: <reason>` | Tempo refused the task (warning). |
| `Tempo unavailable (<reason>): the rest waits for the next pass` | Sending failed (warning). |
| `delivery to Tempo failed` | Unexpected error while sending, with its traceback. |
| `Tool '<tool>' failed: 'Error executing tool <tool>: <message>'` | A tool returned an error, logged by the MCP SDK: the message the model reads ([errors](mcp.md#errors)). |
| `Tool '<tool>' raised an unexpected exception` | Unexpected error in a tool, logged by the MCP SDK (error), followed by its traceback. |
| `no Tempo token (secret moodlebox_tempo_token): nothing is sent to Tempo` | At startup, without the Tempo secret. |
