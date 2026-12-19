# Synchronisation

This page explains what moodlebox does on each pass: what it reads from Moodle, what it keeps,
and what it sends to Tempo.

## One pass

moodlebox runs a pass at startup, then every 15 minutes. Each pass reads Moodle whole, saves
the state file, then, when the Tempo token is set, sends Tempo the tasks that changed. The feed
and `moodle_deadlines` only read the state file, so they answer even when Moodle or Tempo is
down. The other MCP tools call Moodle when they are called ([MCP server](mcp.md)).

```mermaid
sequenceDiagram
    autonumber
    participant MB as moodlebox
    participant Moodle
    participant State as state.json
    participant Tempo
    participant Health as /health
    MB->>Moodle: core_webservice_get_site_info
    MB->>Moodle: core_enrol_get_users_courses
    loop each visible course
        MB->>Moodle: core_course_get_contents
        loop each assignment or quiz with a due date
            MB->>Moodle: mod_assign_get_submission_status or mod_quiz_get_user_attempts
        end
    end
    alt Moodle failed
        MB->>Health: problem = the reason, status 503
    else Moodle read whole
        MB->>State: merge the deadlines, drop those due over 30 days ago, save
        MB->>Health: problem = null, status 200
        opt Tempo token set
            loop each deadline whose task changed
                MB->>Tempo: POST /v1/operations/create_event
                Tempo-->>MB: outcome, or refusal (422)
                MB->>State: remember the task Tempo answered, save
            end
            MB->>Health: tempo.synced or tempo.error
        end
    end
    Note over MB: wait 15 minutes, then the next pass
```

## What moodlebox reads

A pass calls only the five read functions shown above, with the user's token. It never submits,
saves or marks anything in Moodle.

- **Deadlines.** A deadline is an assignment (`assign`) or a quiz (`quiz`) the user can open,
  in any visible course the user is enrolled in, past courses included. An activity without a
  due date is not a deadline. Other activities are not read.
- **Due time.** moodlebox takes the date of the course page: `duedate` for an assignment,
  `timeclose` for a quiz. Moodle has already applied the user's and their groups' overrides. An
  assignment's individual extension (`extensionduedate`) replaces it.
- **Opening date.** For a quiz, moodlebox also keeps `timeopen` when Moodle sets one. Tempo
  uses it as the start of the work: the quiz cannot be taken before. moodlebox ignores an
  assignment's `allowsubmissionsfromdate`: it only opens submissions, and the student can
  usually read the assignment and work on it before.
- **Submitted.** moodlebox asks each activity, never Moodle's to-do list, because leaving the
  to-do list does not mean the work was handed in.
  - An assignment is submitted when its submission has the status `submitted`. For a group
    assignment, the group's submission counts. A draft or a reopened submission is not
    submitted.
  - A quiz is submitted when one of its attempts is `finished` or `submitted`. An attempt in
    progress or abandoned does not count.
- **Window.** A pass reads deadlines due in the last 30 days and all deadlines to come.

## What moodlebox keeps

The state file (`/state/state.json`) holds three things:

| Key | Content |
|---|---|
| `deadlines` | Every deadline read, by `cmid`, as Moodle last described it. |
| `synced` | The end of the last pass that read Moodle whole. |
| `tempo` | By `cmid`, the last task Tempo answered for that deadline, accepted or refused. |

Three rules keep the state safe:

- **All or nothing.** A Moodle error stops the pass before the state changes. A partial read
  would make deadlines look gone.
- **Nothing disappears.** A deadline missing from a read keeps what Moodle last said about it.
  It may be hidden for a while, or the user may have left the course.
- **30 days.** A deadline leaves the state 30 days after its due time, with its `tempo` entry.

moodlebox writes the state to a temporary file, then renames it. A stop never leaves half a
file.

## Why Tempo comes after Moodle

moodlebox sends Tempo only what the state holds. A Tempo error never blocks the next Moodle
read. After a Moodle error, Tempo receives nothing until the next good read.
[Deadlines in Tempo](tempo.md) explains what Tempo does with each task.
