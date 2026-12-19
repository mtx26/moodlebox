# Feed and MCP

Reference of the two ways to read the deadlines. Both read the state file of the last pass.
They never call Moodle.

## ICS feed

```http
GET /calendar/<calendar token>.ics
```

Port 8000. The token is the secret `moodlebox_calendar_token`. A calendar app cannot send a
header, so the secret sits in the URL. moodlebox compares it in constant time. A wrong token
gets 404.

The calendar is named « Remises Moodle ». It holds one event per deadline **not submitted**,
overdue ones included, until 30 days after their due time.

| Property | Value |
|---|---|
| `UID` | `moodle:<cmid>`. Stable, so a moved deadline stays the same event. |
| `DTSTART`, `DTEND` | The due time, both equal, in UTC. Never an all-day event. |
| `TRANSP` | `TRANSPARENT`: a deadline does not block time. |
| `SUMMARY` | The deadline's title. |
| `DESCRIPTION` | « Devoir » (assignment) or « Test » (quiz), the course, then the Moodle link. |
| `URL` | The Moodle link. |

The calendar also sets `REFRESH-INTERVAL` and `X-PUBLISHED-TTL` to 15 minutes.

Example event:

```text
BEGIN:VEVENT
SUMMARY:Lab report 3
DTSTART:20270115T225900Z
DTEND:20270115T225900Z
DTSTAMP:20270110T080000Z
UID:moodle:4242
DESCRIPTION:Devoir · Physics 101\nhttps://moodle.example.org/mod/assign/v
 iew.php?id=4242
TRANSP:TRANSPARENT
URL:https://moodle.example.org/mod/assign/view.php?id=4242
END:VEVENT
```

## MCP server

Endpoint `/mcp` on port 8000, Streamable HTTP transport, with the header
`Authorization: Bearer <client token>`. Each client has its own token:

| Client | Secret in moodlebox |
|---|---|
| Lia | `moodlebox_lia_token` |
| claude.ai, through the household MCP gate | `moodlebox_claude_token` |

Any other token gets 401. Without any client token, `/mcp` refuses every request. The gate
exposes the tool to claude.ai as `moodlebox_moodle_deadlines`.

### Tool `moodle_deadlines`

Lists the deadlines by due time. By default it returns those not submitted, due from today on.

| Parameter | Type | Meaning |
|---|---|---|
| `start` | date | First due day, inclusive. Default: today. Give a past day to see overdue deadlines. |
| `end` | date | Last due day, inclusive. Default: no limit. |
| `course` | string | A fragment of the course name, ignoring accents and case. |
| `title` | string | A fragment of the title, ignoring accents and case. |
| `include_submitted` | boolean | Also return submitted deadlines. Default: `false`. |

Days are those of `MOODLEBOX_TIMEZONE`.

The answer has two keys:

- `deadlines`: the matching deadlines;
- `synced_at`: the end of the last pass that read Moodle whole, or `null` before the first.

Each deadline:

```json
{
  "id": "moodle:4242",
  "title": "Lab report 3",
  "course": "Physics 101",
  "type": "devoir",
  "due": "2027-01-15T23:59:00+01:00",
  "submitted": false,
  "url": "https://moodle.example.org/mod/assign/view.php?id=4242"
}
```

`type` is `devoir` (assignment) or `test` (quiz). `due` is the local time with its offset.
