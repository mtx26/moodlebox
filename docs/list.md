# Home Assistant list

Reference of the to-do list moodlebox keeps in Home Assistant.
[Synchronisation](synchronisation.md#moodle-keeps-the-list) explains why it works this way.

## The list

A Local To-do list, `todo.remises_moodle` by default (`MOODLEBOX_HA_LIST`). moodlebox calls
Home Assistant's REST API at `MOODLEBOX_HA_URL` with the header
`Authorization: Bearer <secret moodlebox_ha_token>`: a long-lived access token of a non-admin
user.

## Items

One item per deadline in the state:

| Field | Value |
|---|---|
| summary | `MOODLEBOX_HA_SUMMARY`, by default `<course> : <deadline title>` (`<course>: <deadline title>` in English). |
| due | The exact due time, individual extension included, in `MOODLEBOX_TIMEZONE`. |
| description | `MOODLEBOX_HA_DESCRIPTION`, by default the deadline's kind (`{kind}`, e.g. « Devoir ») and the course, then the Moodle link on a last line. |
| status | `completed` once the deadline is submitted, otherwise `needs_action`. |

Example, as `todo.get_items` returns it:

```json
{
  "uid": "8f0c1a52-…",
  "summary": "Physics 101 : Lab report 3",
  "status": "needs_action",
  "due": "2027-01-15T23:59:00+01:00",
  "description": "Devoir · Physics 101\nhttps://moodle.example.org/mod/assign/view.php?id=4242"
}
```

### Templates

`MOODLEBOX_HA_SUMMARY` and `MOODLEBOX_HA_DESCRIPTION` are Python format strings with these
fields:

| Field | Value |
|---|---|
| `{course}` | The course's full name. |
| `{title}` | The deadline's title. |
| `{kind}` | The deadline's kind in `MOODLEBOX_LANGUAGE` (next table). |
| `{type}` | Moodle's activity type: `assign`, `quiz`, `workshop`, `lesson` or `feedback`. |

| `{type}` | `{kind}` in `fr` | `{kind}` in `en` |
|---|---|---|
| `assign` | « Devoir » | « Assignment » |
| `quiz` | « Test » | « Quiz » |
| `workshop` | « Atelier » | « Workshop » |
| `lesson` | « Leçon » | « Lesson » |
| `feedback` | « Feedback » | « Feedback » |

Write `{{` and `}}` for literal braces. moodlebox stops at startup on an unknown field or a
malformed template. Changing a template rewrites every item at the next pass.

### Which items are moodlebox's

An item is a deadline's when one line of its description is the deadline's Moodle link,
`<site>/mod/<type>/view.php?id=<cmid>`, for any type moodlebox can read, even one
`MOODLEBOX_DEADLINE_TYPES` leaves out: a type removed from the setting keeps its items until
their deadlines leave the state. moodlebox removes an item whose link belongs to no deadline in
the state.

An item without such a line is the person's own: moodlebox never changes nor removes it. Do not
put the link of an activity of these types alone on a line of your own item: moodlebox would
take the item for its own.

## Calls

Each call is a `POST` with a JSON body that names the list in `entity_id`.

| Path | Body | When |
|---|---|---|
| `/api/services/todo/get_items?return_response` | `status`: `needs_action` and `completed` | At the start of each pass, and again after an addition. |
| `/api/services/todo/add_item` | `item` (the summary), `due_datetime`, `description` | A deadline the list lacks. The item starts open: `add_item` sets no status. |
| `/api/services/todo/update_item` | `item` (the uid), `rename`, `status`, `due_datetime`, `description` | An item that differs from its deadline. |
| `/api/services/todo/remove_item` | `item`: the uids | The items to remove, in one call per pass. |

A network error, an HTTP status other than 2xx, or an unreadable answer stops the pass. The
rest waits for the next pass ([`home_assistant.error`](monitoring.md#home_assistanterror-messages)).

## Rules of a pass

After each pass that read Moodle whole:

| Situation | moodlebox does |
|---|---|
| Deadline the list lacks, not yet due | Adds it, by due time. Already submitted: completes it in the same pass. |
| Deadline the list lacks, already due | Nothing. With `MOODLEBOX_LIST_OVERDUE=true`, adds it if it is not submitted. |
| Item equal to its deadline: summary, due time (as an instant), description, status | Nothing. |
| Item that differs: moved, renamed, submitted, reopened, or changed by hand | Rewrites every field. |
| Several items for one deadline | Keeps the first in the list's order and removes the others. |
| Item of a deadline no longer in the state, `MOODLEBOX_LOOKBACK_DAYS` after its due time | Removes it. |
| Item without a Moodle link | Nothing. |

Without `MOODLEBOX_HA_URL` or the secret `moodlebox_ha_token`, moodlebox writes nothing and logs
one line at startup.
