# Feed

Reference of the ICS feed of the deadlines. It reads the state file of the last pass and never
calls Moodle.

## Request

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
