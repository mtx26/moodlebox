# Dynamic model

## Use cases

Who uses moodlebox, and for what. The student never calls moodlebox directly: they see its work
in Home Assistant and ask an assistant, which calls its MCP server.

```mermaid
---
title: Use cases of moodlebox
---
flowchart LR
    student["«actor»<br/>Student"]
    timer["«actor»<br/>Timer"]
    client["«actor»<br/>MCP client<br/>(Lia, claude.ai through the MCP gate)"]
    probe["«actor»<br/>Monitoring probe"]
    subgraph moodlebox
        follow(["Follow the deadlines in the list"])
        sync(["Synchronise the deadlines"])
        read(["Read the deadlines from Moodle"])
        list(["Bring the list in line"])
        deadlines(["List the deadlines"])
        content(["Read Moodle content"])
        submit(["Submit an assignment's text<br/>(MOODLEBOX_ALLOW_SUBMIT)"])
        health(["Check the health"])
    end
    moodle["«actor»<br/>Moodle"]
    ha["«actor»<br/>Home Assistant"]
    student --- follow
    timer --- sync
    client --- deadlines & content & submit
    probe --- health
    sync -. "«include»" .-> read
    %% Invisible link: it keeps the extension right of its base use case.
    sync ~~~ list
    list -. "«extend» [Home Assistant URL and token set]" .-> sync
    follow --- ha
    list --- ha
    read --- moodle
    content --- moodle
    submit --- moodle
```

### UC-1 Follow the deadlines in the list

| Field | Content |
|---|---|
| ID | UC-1 |
| Name | Follow the deadlines in the list |
| Description | The student follows their deadlines in Home Assistant's to-do list, which moodlebox keeps as Moodle says. |
| Primary actor | Student |
| Preconditions | The Local To-do list exists and a pass brought it in line. |
| Postconditions | The list shows Moodle's deadlines; the student's own items are untouched. |
| Main scenario | 1. The student opens the list in Home Assistant. 2. Home Assistant shows one item per deadline, due at its exact time, ticked once submitted. 3. The student hands in a deadline's work in Moodle. 4. The next pass reads it as submitted and ticks its item. |
| Alternate scenarios | 3a. The student ticks, renames or moves a deadline's item by hand: 3a.1 the next pass rewrites it as Moodle says. 3a.2 Back to step 2. 3b. The student deletes the item of a deadline to come: 3b.1 the next pass adds it again. 3b.2 Back to step 2. 3c. The student adds an item of their own, without a Moodle link: 3c.1 moodlebox never touches it. 3c.2 Back to step 2. |
| Trigger | The student wants to know what to hand in. |

### UC-2 Submit an assignment's text

| Field | Content |
|---|---|
| ID | UC-2 |
| Name | Submit an assignment's text |
| Description | An assistant saves, and on request submits, an assignment's online text: moodlebox's only write to Moodle. |
| Primary actor | MCP client (Lia, or claude.ai through the MCP gate) |
| Preconditions | `MOODLEBOX_ALLOW_SUBMIT=true`, so `moodle_submit_assignment` is listed; the client holds its token. |
| Postconditions | The submission's online text is the given text; with `submit_for_grading`, the assignment is submitted. |
| Main scenario | 1. The student asks the assistant to hand in a text. 2. The assistant reads the assignment with `moodle_assignment` and shows the student the exact text. 3. The student confirms. 4. The client calls `moodle_submit_assignment`. 5. moodlebox saves the text (`mod_assign_save_submission`). 6. It returns Moodle's warnings and the submission as it is then. |
| Alternate scenarios | 3a. The student does not confirm: the assistant calls nothing and the use case ends. 5a. `submit_for_grading` is set and the save gave no warning: 5a.1 moodlebox submits for grading, accepting the submission statement (`mod_assign_submit_for_grading`). 5a.2 Back to step 6. 5b. The activity is not an assignment: moodlebox returns a tool error and the use case ends. |
| Trigger | The student's request. |

Steps 2–3 are the assistant's duty, written in the tool's description: moodlebox cannot see
the confirmation.

## One pass

The process view of "Synchronise the deadlines". The thread `syncs` runs a pass at startup, then
every `MOODLEBOX_SYNC_INTERVAL` minutes (`service.sync`, then `service.deliver`), while uvicorn
serves `/health` and `/mcp`.

```mermaid
---
title: One pass
---
sequenceDiagram
    autonumber
    participant Syncs as syncs thread
    participant Moodle as Moodle site
    participant State as state.json
    participant HA as Home Assistant
    participant Health as health:Health
    participant Status as status:ListStatus
    Syncs->>Moodle: core_webservice_get_site_info
    Syncs->>Moodle: core_enrol_get_users_courses
    loop each course the course settings keep
        Syncs->>Moodle: core_course_get_contents
        loop each visible activity of a type read, with a due date
            opt an assignment, or due within the lookback or later
                Syncs->>Moodle: the function of its type
            end
        end
    end
    alt Moodle failed, or an unexpected error
        Syncs->>Health: failure = the reason
    else Moodle read whole
        Syncs->>State: load, merge the deadlines, drop those due over the lookback ago, save
        Syncs->>Health: failure = None
        opt Home Assistant URL and token set
            Syncs->>State: load
            Syncs->>HA: todo.get_items
            Syncs->>HA: todo.add_item, each deadline to add
            opt a deadline was added
                Syncs->>HA: todo.get_items
            end
            Syncs->>HA: todo.update_item, each item that differs
            Syncs->>HA: todo.remove_item, every item to remove, in one call
            Syncs->>Status: synced = the start of the pass to the list
        end
    end
    Syncs->>Health: finished = now
    Note over Syncs: wait MOODLEBOX_SYNC_INTERVAL, then the next pass
```

A call to Home Assistant that fails ends the pass to the list: `status.failed()` records the
error and the rest waits for the next pass. Which deadline gets added, rewritten or removed:
[rules of a pass](../list.md#rules-of-a-pass). A deadline needs no state diagram: its only
status is `submitted`, which each pass copies from Moodle.
