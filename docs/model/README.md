# Software model

moodlebox reads one student's Moodle, keeps their deadlines in a Home Assistant to-do list, and
lets MCP clients (Lia, claude.ai through an MCP gate) read Moodle. This model is a simplified
view of the code for whoever maintains it.

| Model | 4+1 view | Diagrams |
|---|---|---|
| [Architectural](architecture.md) | Development, physical | [Context](../../README.md#moodlebox), [modules](architecture.md#modules) |
| [Structural](structure.md) | Logical | Main classes |
| [Dynamic](behaviour.md) | Scenarios (+1), process | [Use cases](behaviour.md#use-cases), [one pass](behaviour.md#one-pass) |
| [Data](data.md) | Persistent data | Stored data |

The names in the diagrams are those of the code. The test `tests/test_model_sync.py` keeps them
in sync: every name in backticks exists in the code, and the diagrams marked `%% sync:` (modules
and imports, classes, stored data) match it exactly; the CI also renders every diagram.
