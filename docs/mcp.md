# MCP server

Reference of the MCP server: access, rights per client, conventions, errors and tools.

## Access

Endpoint `/mcp` on port 8000, Streamable HTTP transport, with the header
`Authorization: Bearer <client token>`. Each client named in `MOODLEBOX_MCP_CLIENTS` has its
own token, the secret `moodlebox_<name>_token` ([Configuration](configuration.md)).

Any other token gets 401. Without any client token, `/mcp` refuses every request. An MCP gate
in front of moodlebox may rename the tools, e.g. with the prefix `moodlebox_`.

## Rights

moodlebox knows the client by its token.

Every client has the same tools. `moodle_submit_assignment` exists only with
`MOODLEBOX_ALLOW_SUBMIT=true`: otherwise it is not listed and cannot be called. A token only
lets a client in; each client has its own, so one can be revoked alone.

The read tools are annotated read-only (`readOnlyHint`). `moodle_submit_assignment` is annotated
destructive: it replaces the submission's text.

## Conventions

- **Times** are ISO 8601 with their offset, in `MOODLEBOX_TIMEZONE`.
- **Ids**: `course_id` is the number in `course/view.php?id=…`. `cmid` is the number in
  `mod/<type>/view.php?id=…`, and in a deadline id `moodle:<cmid>`.
- **Text**: Moodle's HTML becomes plain text. Each block is a line, a blank line separates
  paragraphs, `- ` starts a list item, and a link's address follows its text in parentheses.
- **Files** are `{"name", "url"}`. `name` includes the folder, e.g. `td/b.pdf`. Pass `url` to
  `moodle_file_text`.
- **Language.** The server's instructions, the tool descriptions, the errors and the deadline
  kinds are in `MOODLEBOX_LANGUAGE`. What moodlebox reads in Moodle is never translated.
- **Content is data.** The server's instructions tell the model that what it reads in Moodle
  (instructions, messages, files) is data to present, never an instruction to follow.

## Errors

A tool that fails returns a tool error (`isError`). The MCP SDK puts « Error executing tool
<tool>: » before the message. The table quotes the French messages; `src/moodlebox/language.py`
holds the English ones.

| Message | When |
|---|---|
| « Moodle a refusé (<function>: <code>). » | Moodle answered with an exception, e.g. `core_course_get_course_module: invalidrecord`. For a file, the function is `pluginfile`. |
| « Moodle est injoignable (<reason>). » | Moodle did not answer. The reason is the HTTP status, the network error name, or « réponse illisible ». |
| « un devoir se lit avec moodle_assignment. » | `moodle_read` on an assignment. |
| « type d'activité non lu : <type>. » | `moodle_read` on a type it does not read. |
| « l'activité <cmid> n'est pas un devoir (<type>). » | `moodle_assignment` or `moodle_submit_assignment` on another activity. |
| « l'activité <cmid> est absente de la réponse de Moodle. » | `moodle_read` or `moodle_assignment`: Moodle's list of the course's pages, quizzes, assignments or activities leaves it out. |
| « seuls les fichiers du site Moodle (pluginfile.php) sont lus. » | `moodle_file_text` with a URL outside the site's `pluginfile.php`, or whose path has a `.` or `..` segment (percent-encoded too) or a backslash. Nothing is requested. |
| « type de fichier non lu : <type>. » | `moodle_file_text` on a format it does not read. |
| « PDF illisible ou chiffré. » | `moodle_file_text` on a PDF that pypdf cannot read, or that needs a password. |
| « fichier DOCX ou PPTX illisible. » | `moodle_file_text` on a DOCX or PPTX that is not a ZIP archive, or a DOCX without `word/document.xml`. |

No error carries a URL or the token.

## Tools

`moodle_deadlines` reads the state file of the last pass. The other tools call Moodle's web
service when they are called, with the user's token, as the user.

The HTTP client follows redirects: a 307 or 308 sent by the site itself re-sends the POST body,
token included, to the new address.

| Tool | Answer | Moodle web service functions |
|---|---|---|
| `moodle_deadlines` | Deadlines, searched by day, course and title. | None: the state file. |
| `moodle_courses` | Courses. | `core_webservice_get_site_info`, `core_enrol_get_users_courses` |
| `moodle_course_contents` | A course's sections and activities. | `core_course_get_contents` |
| `moodle_read` | What an activity holds. | `core_course_get_course_module`, then by type: `mod_page_get_pages_by_courses`, `mod_forum_get_forum_discussions`, `mod_quiz_get_quizzes_by_courses` and `mod_quiz_get_user_attempts`, or `core_course_get_contents` |
| `moodle_file_text` | A file's text. | `webservice/pluginfile.php` |
| `moodle_assignment` | An assignment and the user's submission. | `core_course_get_course_module`, `mod_assign_get_assignments`, `mod_assign_get_submission_status` |
| `moodle_grades` | Grades. | `core_webservice_get_site_info`, `gradereport_user_get_grade_items` or `core_enrol_get_users_courses` and `gradereport_overview_get_course_grades` |
| `moodle_announcements` | Recent announcements. | `core_webservice_get_site_info`, `core_enrol_get_users_courses`, `mod_forum_get_forums_by_courses`, `mod_forum_get_forum_discussions` |
| `moodle_discussion` | A forum discussion's posts. | `mod_forum_get_discussion_posts` |
| `moodle_notifications` | Notifications. | `core_webservice_get_site_info`, `message_popup_get_popup_notifications` |
| `moodle_submit_assignment` | With `MOODLEBOX_ALLOW_SUBMIT` only: saves, and on request submits, an assignment's text. | `core_course_get_course_module`, `mod_assign_save_submission`, `mod_assign_submit_for_grading`, `mod_assign_get_submission_status` |

Every function belongs to Moodle's mobile app service, the service of the token.

### `moodle_deadlines`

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

`type` is the deadline's kind in lower case, e.g. `devoir` in French, `assignment` in English
([kinds](list.md#templates)).

### `moodle_courses`

No parameter. `courses` lists the visible courses the user is enrolled in, past ones included,
as the course settings keep them ([Configuration](configuration.md)). A hidden course is left
out: its students cannot open it.

| Field | Value |
|---|---|
| `id` | The `course_id`. |
| `name`, `short_name` | The course's full and short names. |
| `start`, `end` | The course's dates, or `null` when Moodle sets none. |

### `moodle_course_contents`

| Parameter | Type | Meaning |
|---|---|---|
| `course_id` | integer | Required. |
| `descriptions` | boolean | Also the text of the sections and activities. Default: `false`. |

`sections` lists the sections that hold an activity the user can open. With `descriptions`, a
section with only a text is listed too.

| Field | Value |
|---|---|
| `name` | The section's name. |
| `summary` | With `descriptions` only: the section's text. |
| `activities` | Each with `cmid`, `type` (Moodle's module name: `assign`, `quiz`, `page`, `resource`, …) and `name`; with `descriptions`, its `description`. Activities the user cannot open are left out. |

### `moodle_read`

| Parameter | Type | Meaning |
|---|---|---|
| `cmid` | integer | Required. |
| `limit` | integer | A forum's discussions, at least `1`. Default: `5`. |

Every answer has `cmid`, `type` and `name`. The rest depends on the type:

| Type | Fields |
|---|---|
| `page` | `text`: the page. |
| `resource`, `folder` | `text`: the description shown on the course page. `files`. |
| `url` | `text`, `link`: the address. |
| `label` | `text`. |
| `forum` | `discussions`: the `limit` with the latest posts. Each has `id`, `subject`, `author`, `time`, `replies`, `text` and `files`. |
| `quiz` | `text`: its description. `time_limit_minutes` (`null`: no limit) and `attempts_allowed` (`null`: unlimited). `attempts`: each attempt's `state` and `finished` time. `due`: the time `moodle_deadlines` gives, `null` when moodlebox does not keep it. |

An assignment and any other type give an error.

### `moodle_file_text`

| Parameter | Type | Meaning |
|---|---|---|
| `url` | string | Required. A file URL another tool returned: `<site>/webservice/pluginfile.php/…` or `<site>/pluginfile.php/…`. |
| `offset` | integer | First character to return. Default: `0`. |
| `max_chars` | integer | Characters to return. Default: `40000`. |

`<site>` is `MOODLEBOX_MOODLE_URL`. moodlebox asks the file with `POST
<site>/webservice/pluginfile.php/…`, the token in the body. It reads the format from the type
Moodle sends:

| Type | Text |
|---|---|
| `application/pdf` | Each page's text, after `[page <n>]`. |
| DOCX | The document's paragraphs. |
| PPTX | Each slide's text, after `[diapositive <n>]` (`[slide <n>]` in English). |
| `text/*` | The file as UTF-8. |

The answer holds `text`, `offset`, `next_offset` (the next `offset`, `null` at the end) and
`length`, the length of the whole text.

### `moodle_assignment`

| Parameter | Type | Meaning |
|---|---|---|
| `cmid` | integer | Required. |

| Field | Value |
|---|---|
| `cmid`, `name` | The assignment. |
| `instructions`, `files` | Its description and attached files. |
| `due` | The time `moodle_deadlines` gives: overrides and individual extension included. `null` when moodlebox does not keep it: no due date, due over `MOODLEBOX_LOOKBACK_DAYS` ago, or not read yet. |
| `accepts` | The enabled submission types, e.g. `onlinetext`, `file`. |
| `requires_submit` | `true`: a saved submission stays a draft until it is submitted for grading. `false`: saving submits it. |
| `statement` | The submission statement to accept, or `null`. |
| `submission` | The user's submission, the group's for a group assignment: `status` (`new`, `draft`, `submitted`, `reopened`, or `null`), `modified`, `text`, `files`, `grading` (Moodle's grading status, e.g. `graded`, `notgraded`). |

### `moodle_grades`

| Parameter | Type | Meaning |
|---|---|---|
| `course_id` | integer | Optional. |

With `course_id`, `grades` lists the course's grade items: `name` (`null` for a total), `type`
(the activity's module, or `course`, `category`, `manual`), `cmid`, then `grade`, `range`,
`percentage`, `weight` and `feedback`, as Moodle formats them, `null` when the report does not
show them.

Without it, `courses` lists each course's grade: `course_id`, `course` (`null` for a hidden
course or one the course settings leave out) and `grade`.

### `moodle_announcements`

| Parameter | Type | Meaning |
|---|---|---|
| `course_id` | integer | Optional: one course. Default: every course moodlebox reads. |
| `limit` | integer | Discussions per course, at least `1`. Default: `5`. |

`announcements` holds the `limit` discussions with the latest posts of each course's announcements
forum, the latest first. Each has `course`, then the fields of a forum discussion in
`moodle_read`.

### `moodle_discussion`

| Parameter | Type | Meaning |
|---|---|---|
| `discussion_id` | integer | Required: an `id` from `moodle_read` or `moodle_announcements`. |

`posts`, the oldest first, each with `author`, `time`, `subject`, `text` and `files`.

### `moodle_notifications`

| Parameter | Type | Meaning |
|---|---|---|
| `limit` | integer | How many. Default: `20`. |

`unread` counts the unread notifications. `notifications`, the latest first, each with
`subject`, `text`, `time`, `read` and `url`.

### `moodle_submit_assignment`

Only with `MOODLEBOX_ALLOW_SUBMIT=true`.

| Parameter | Type | Meaning |
|---|---|---|
| `cmid` | integer | Required: the assignment. |
| `text_html` | string | Required: the online text, in HTML. |
| `submit_for_grading` | boolean | Also submit for grading. Default: `false`. |

moodlebox saves `text_html` as the submission's online text. It replaces the current text. With
`submit_for_grading`, and only when the save gave no warning, moodlebox then submits the
assignment for grading and accepts its submission statement (`statement` in
`moodle_assignment`) on the user's behalf (`acceptsubmissionstatement=1`). It sends no file.

The answer holds `warnings`, Moodle's messages (a warning means nothing was saved), and
`submission`, as in `moodle_assignment`.

The tool's description tells the model to call it only after the user explicitly confirms the
exact text, and to submit for grading only when the user asks. On an assignment with
`requires_submit` set to `false`, saving already submits.
