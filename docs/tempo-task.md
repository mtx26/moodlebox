# Tempo task

Reference of what moodlebox sends to Tempo. [Deadlines in Tempo](tempo.md) explains how Tempo
handles it.

## Request

```http
POST <MOODLEBOX_TEMPO_URL>/v1/operations/create_event
Authorization: Bearer <secret moodlebox_tempo_token>
Content-Type: application/json
```

Tempo reads the same token from its secret `tempo_moodlebox_token`. It accepts this token only
for items of source `moodle`.

Example for an assignment that opens on 4 January:

```json
{
  "source": "moodle",
  "external_id": "moodle:4242",
  "kind": "task",
  "title": "Physics 101 : Lab report 3",
  "window_start": "2027-01-04T07:00:00+00:00",
  "window_end": "2027-01-15T22:59:00+00:00",
  "splittable": true,
  "notes": "Devoir · Physics 101\nhttps://moodle.example.org/mod/assign/view.php?id=4242",
  "completed": false
}
```

## Fields

| Field | Value |
|---|---|
| `source` | `moodle`. |
| `external_id` | `moodle:<cmid>`, the `id` in `mod/<type>/view.php?id=…`. |
| `kind` | `task`. |
| `title` | `<course> : <deadline title>`, cut at 300 characters. |
| `window_start` | The opening date: `allowsubmissionsfromdate` (assignment) or `timeopen` (quiz). Without one: `2026-01-01T00:00:00+00:00`. Never later than one minute before `window_end`. In UTC. |
| `window_end` | The exact due time, individual extension included. In UTC. |
| `splittable` | `true` for an assignment, `false` for a quiz (taken in one sitting). |
| `notes` | « Devoir » or « Test », the course, then the Moodle link on a second line. |
| `completed` | `true` once the deadline is submitted. |

moodlebox sends no `duration_minutes`, no `deadline` (a whole day in Tempo) and no
`suggested_day`.

## Answers

| HTTP status | Body | moodlebox does |
|---|---|---|
| 200 | `{"result": {"outcome": …}}` | Logs the outcome and remembers the task. |
| 422 | `{"detail": "<reason>"}` | Logs the reason, remembers the task, fills `tempo.error`. |
| Other, network error, unreadable body | | Fills `tempo.error` and stops the pass. The rest waits for the next pass. |

`outcome` is one of `created`, `updated`, `unchanged`, `proposed` or `completed`.

## Send rules

moodlebox sends in order of due time, after each pass that read Moodle whole.

| Situation | Sent? |
|---|---|
| The task equals the last one Tempo answered for this deadline | No. |
| New deadline, not yet due | Yes. |
| New deadline, already due | No. |
| Known deadline that changed (moved, renamed, opening date, submitted, reopened) | Yes, even after its due time. |
| Refused deadline, unchanged since | No. |
| Deadline missing from the last Moodle read | Not sent again. Never deleted, never completed. |

"Known" means the state file holds a task Tempo answered for this deadline. moodlebox saves the
state after each answer, so a stop mid-pass loses nothing.

Without the secret `moodlebox_tempo_token`, moodlebox sends nothing and logs one line at
startup.
