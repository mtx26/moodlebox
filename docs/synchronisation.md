# Synchronisation

This page explains what moodlebox does on each pass: what it reads from Moodle, what it keeps,
and what it writes to Home Assistant's to-do list « Remises Moodle ».

## One pass

moodlebox runs a pass at startup, then every `MOODLEBOX_SYNC_INTERVAL` minutes. Each pass reads Moodle whole, saves
the state file, then, when Home Assistant's URL and token are set, brings the list in line with
the state. `moodle_deadlines` only reads the state file, so it answers even when Moodle or Home
Assistant is down. The other MCP tools call Moodle when they are called ([MCP server](mcp.md)).

```mermaid
sequenceDiagram
    autonumber
    participant MB as moodlebox
    participant Moodle
    participant State as state.json
    participant HA as Home Assistant
    participant Health as /health
    MB->>Moodle: core_webservice_get_site_info
    MB->>Moodle: core_enrol_get_users_courses
    loop each course read
        MB->>Moodle: core_course_get_contents
        loop each activity of a type read, with a due date
            MB->>Moodle: the function of its type (below)
        end
    end
    alt Moodle failed
        MB->>Health: problem = the reason, status 503
    else Moodle read whole
        MB->>State: merge the deadlines, drop those due over the lookback ago, save
        MB->>Health: problem = null, status 200
        opt Home Assistant URL and token set
            MB->>HA: todo.get_items
            MB->>HA: todo.add_item, each deadline the list lacks
            MB->>HA: todo.get_items again, after an addition
            MB->>HA: todo.update_item, each item that differs
            MB->>HA: todo.remove_item, extra items and those of deadlines gone
            MB->>Health: home_assistant.synced or home_assistant.error
        end
    end
    Note over MB: wait MOODLEBOX_SYNC_INTERVAL, then the next pass
```

## What moodlebox reads

A pass calls only read functions, with the user's token: those shown above and, for each
deadline, the function of its type (next table). It never submits, saves or marks anything in
Moodle.

- **Deadlines.** A deadline is an activity of a type of `MOODLEBOX_DEADLINE_TYPES` (by default
  assignments and quizzes) the user can open, in any visible course the user is enrolled in,
  past courses included, as the course settings keep them ([Configuration](configuration.md)).
  An activity without a due date is not a deadline. Other activities are not read.
- **Due time.** moodlebox takes the date of the course page (next table). Moodle has already
  applied the user's and their groups' overrides. An assignment's individual extension
  (`extensionduedate`) replaces it.
- **Submitted.** moodlebox asks each activity, never Moodle's to-do list, because leaving the
  to-do list does not mean the work was handed in.

  | Type | Due time | Submitted when | Function |
  |---|---|---|---|
  | `assign` | `duedate` | Its submission has the status `submitted`. For a group assignment, the group's submission counts. A draft or a reopened submission is not submitted. | `mod_assign_get_submission_status` |
  | `quiz` | `timeclose` | One of its attempts is `finished` or `submitted`. An attempt in progress or abandoned does not count. | `mod_quiz_get_user_attempts` |
  | `workshop` | `submissionend`, the end of the submission phase | The task « submit » of the user's plan is completed: a workshop submission has no draft, it exists once saved. | `mod_workshop_get_user_plan` |
  | `lesson` | `deadline` | One of the user's attempts reached the end of the lesson (a completed timer). | `mod_lesson_get_user_timers` |
  | `feedback` | `timeclose` | The user's answers are submitted (`isalreadysubmitted`). | `mod_feedback_get_feedback_access_information` |

  Two kinds of dates are not deadlines: a forum's due date, because its work is a number of
  posts and Moodle states nothing as submitted, and a choice's closing date, because Moodle no
  longer gives the user's answer once the choice is closed.
- **Window.** A pass reads deadlines due in the last `MOODLEBOX_LOOKBACK_DAYS` days (30 by
  default) and all deadlines to come.

## What moodlebox keeps

The state file (`/state/state.json`) holds two things:

| Key | Content |
|---|---|
| `deadlines` | Every deadline read, by `cmid`, as Moodle last described it. |
| `synced` | The end of the last pass that read Moodle whole. |

The list is not in the state: each pass reads it from Home Assistant.

Three rules keep the state safe:

- **All or nothing.** A Moodle error stops the pass before the state changes. A partial read
  would make deadlines look gone.
- **Nothing disappears.** A deadline missing from a read keeps what Moodle last said about it.
  It may be hidden for a while, or the user may have left the course.
- **Lookback.** A deadline leaves the state `MOODLEBOX_LOOKBACK_DAYS` after its due time. The same pass removes
  its item from the list.

moodlebox writes the state to a temporary file, then renames it. A stop never leaves half a
file.

## Moodle keeps the list

The list shows what Moodle says. [Home Assistant list](list.md) gives the exact items, calls
and rules.

- **Identity.** An item belongs to a deadline through the Moodle link in its description: the
  link carries the `cmid`, which never changes. The summary and the due time can change, so
  they cannot tell items apart. The person's own items carry no such link, and moodlebox never
  touches them. A deadline's item whose link is deleted by hand becomes the person's own, and
  moodlebox adds a new item for the deadline if it is not yet due.
- **Manual changes.** Ticking, renaming or moving a deadline's item by hand lasts until the next
  pass: moodlebox rewrites the item as Moodle says. To tick a deadline,
  submit it in Moodle. Deleting the item of a deadline to come brings it back at the next pass.
- **Past deadlines.** By default, a deadline already due that the list lacks is not added: an
  item for work whose time is over helps nobody. So deleting the item of a past deadline is
  final. With `MOODLEBOX_LIST_OVERDUE=true`, one not yet submitted is added, as late work still
  to do. An item the list has stays after its due time: submitted late, it is ticked. It leaves
  with its deadline, `MOODLEBOX_LOOKBACK_DAYS` after its due time.
- **Already submitted.** Home Assistant adds an item open. A deadline already submitted when
  first added is ticked in the same pass.
- **Due time.** Home Assistant writes the due time in its own time zone. moodlebox compares
  instants, so a different offset is not a change. A due date without a time, set by hand, is
  rewritten with the exact time.

## Why the list comes after Moodle

moodlebox writes only what the state holds. A Home Assistant error never blocks the next
Moodle read. After a Moodle error, the list stays as it was until the next good read.
