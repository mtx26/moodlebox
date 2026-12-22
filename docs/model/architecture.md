# Architectural model

**Physical view.** moodlebox is one Docker Swarm service between Moodle, Home Assistant and its
MCP clients: the [README](../../README.md#moodlebox) draws this context, and
[Configuration](../configuration.md) lists its volume, secrets, ports and image.

## Modules

The development view: the modules of the package `moodlebox` and their imports (dashed arrows).
Only `moodle` talks to Moodle and only `homeassistant` to Home Assistant.

```mermaid
---
title: Modules of moodlebox and their imports
---
flowchart TB
    %% sync: modules moodlebox
    subgraph package["package moodlebox"]
        main["\_\_main\_\_<br/>Settings, main()"]
        server["server<br/>build(), app(), Health"]
        service["service<br/>sync(), deliver(), State, ListStatus"]
        ha["homeassistant<br/>HomeAssistant, Item"]
        moodle["moodle<br/>Moodle, Deadline, Courses"]
        text["text<br/>html_text(), file_text()"]
        language["language<br/>Texts, use(), texts()"]
    end
    subgraph libraries["third-party libraries"]
        uvicorn
        mcp["mcp<br/>MCPServer"]
        httpx2
        pypdf
    end
    main -.-> server & service & ha & moodle
    main -.-> uvicorn & httpx2
    server -.-> service & moodle
    server -.-> mcp
    service -.-> ha & moodle
    ha -.-> moodle
    ha -.-> httpx2
    moodle -.-> text
    moodle -.-> httpx2
    text -.-> pypdf
```

Not drawn: every module imports `language` (the texts in the configured language), and most
use pydantic.
