# Structural model

The logical view: the main classes and what uses what. The synchronisation is two functions,
so the module `service` appears as a «utility» class. `__main__.main` builds these objects from
`Settings` at startup.

```mermaid
---
title: Main classes
---
classDiagram
    direction LR
    %% sync: classes moodlebox
    class service {
        <<utility>>
        +sync(moodle, path, now, lookback)$
        +deliver(ha, path, status, now, tz, overdue)$
    }
    class Moodle {
        +deadlines(since) list~Deadline~
        +submit(cmid, text_html, final) dict
    }
    class State {
        +load(path)$ State
        +save(path)
    }
    class HomeAssistant {
        +items() dict~str, Item~
        +add(wanted)
        +update(uid, wanted)
        +remove(uids)
    }
    class Item {
        +link() str [0..1]
    }
    class Health {
        +problem(every) str [0..1]
    }
    class ListStatus {
        +failed(message, now)
    }
    class MCPServer {
        <<mcp SDK>>
    }
    class Deadline
    State "1" *-- "0..*" Deadline : deadlines
    Moodle ..> Deadline : «create»
    HomeAssistant ..> Item : «create»
    service ..> Moodle
    service ..> State
    service ..> HomeAssistant
    service ..> ListStatus
    Health "1" --> "0..1" ListStatus : home_assistant
    MCPServer ..> Moodle : tools
    MCPServer ..> State : moodle_deadlines
```

`Moodle` also has one read per MCP tool ([MCP server](../mcp.md#tools)). The attributes of
`State`, `Deadline` and `Item` are in the [data model](data.md).
