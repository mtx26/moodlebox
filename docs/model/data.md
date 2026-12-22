# Data model

What outlives the process: the state file in moodlebox's volume, and the items moodlebox keeps
in Home Assistant's list. Nothing else is stored: `Health` and `ListStatus` live in memory, and
the MCP tools other than `moodle_deadlines` read Moodle at each call, with no cache.

```mermaid
---
title: Stored data
---
classDiagram
    direction LR
    %% sync: json-state moodlebox.service.State
    %% sync: ha-item moodlebox.homeassistant.Item
    class State {
        +synced: datetime [0..1]
    }
    class Deadline {
        +cmid: int #123;PK#125;
        +type: str
        +title: str
        +course: str
        +url: str #123;unique#125;
        +due: datetime
        +submitted: bool
    }
    class Item {
        +uid: str #123;PK#125;
        +summary: str
        +status: str
        +due: datetime [0..1]
        +description: str [0..1]
        +/link: str [0..1] #123;FK Deadline.url#125;
    }
    State "1" *-- "0..*" Deadline : deadlines
    Item "0..*" --> "0..1" Deadline : link
```

| Data | Stored in | Written by | Read by |
|---|---|---|---|
| `State`, `Deadline` | `MOODLEBOX_STATE_FILE`, a JSON file ([keys](../synchronisation.md#what-moodlebox-keeps)) | `service.sync` | `service.deliver`, the MCP tools `moodle_deadlines`, `moodle_read` and `moodle_assignment` |
| `Item` | Home Assistant's Local To-do list | `service.deliver`, and the person by hand | `service.deliver` |

`Item.link` is derived: the line of the description that is a deadline's Moodle link. An item
without one is the person's own. Between two passes a deadline may have several items; the next
pass keeps one.
