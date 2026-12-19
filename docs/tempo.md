# Deadlines in Tempo

This page explains how a Moodle deadline lives as a task in Tempo, and why moodlebox sends
what it sends. The exact request is in [Tempo task](tempo-task.md).

## One task per deadline

Each deadline is one Tempo task of source `moodle`, with the external id `moodle:<cmid>`.
Tempo finds the task by this id on every send, so a deadline never becomes two tasks.

moodlebox describes the deadline: title, course, link, start of the work, due time, and
whether it is submitted. It sends no duration. Tempo keeps the task unplanned (`to_confirm`)
until the user gives an estimate through Lia. Then Tempo plans the work between its start and
its due time.

moodlebox needs Tempo 0.22.1 or later. Tempo 0.22.0 sends a « Séances à confirmer »
notification for each new or changed task without an estimate. Tempo 0.22.1 lists a Moodle task
with its due time and sends no notification.

## Life of a task

```mermaid
stateDiagram-v2
    state "To confirm, untouched" as Waiting
    state "Estimated or edited" as Protected
    [*] --> Waiting: first send
    [*] --> Done: first send, already submitted
    Waiting --> Waiting: new version, updated in place
    Waiting --> Protected: user estimates or edits it
    Protected --> Protected: new version, becomes a proposal
    Protected --> Waiting: user approves a proposal
    Waiting --> Done: submitted, or user marks it done
    Protected --> Done: submitted, or user marks it done
    Done --> Protected: user reopens it
    Waiting --> Cancelled: user cancels it
    Protected --> Cancelled: user cancels it
    Cancelled --> Waiting: user approves a proposal
```

A "new version" is a send that changes anything but `completed` since the last one Tempo
received for that deadline: a moved due time, a new title or course, a new opening date.

## What Tempo protects

Tempo protects a task the user has touched: estimated, edited, locked, completed or cancelled.
moodlebox never overwrites such a task.

| Task in Tempo | Same version as last received | New version |
|---|---|---|
| To confirm, untouched | `unchanged` | `updated`: written in place |
| Estimated or edited | `unchanged` | `proposed`: Tempo asks the user |
| Done or cancelled | `unchanged` | `proposed`: Tempo asks the user |

The proposal reads « « moodle » a modifié « <title> » ». Approving it writes moodlebox's
version and lifts the protection. The task then loses its estimate and waits for a new one.
Approving it on a done task changes nothing.

## Submitted and reopened

- **Submitted.** moodlebox sends `completed`. Tempo marks the task done, even when the user
  estimated or edited it, and even after the due time. A cancelled task stays cancelled.
- **Reopened.** A submission reopened in Moodle stays done in Tempo. The deadline comes back
  in the feed and in the MCP tool. To plan work on it again, reopen the task through Lia.

Since `completed` is not part of the version, a submission completes an estimated task without
a proposal, as long as nothing else changed.

## Why the start of the work is fixed

Tempo's version includes the start of the work. If moodlebox left the start to Tempo, Tempo
would take the time of each send. Every send would then be a new version, and a protected task
would get a proposal on each submission.

So moodlebox takes the start from Moodle only: a quiz's opening date, or 1 January 2026 for an
assignment or a quiz Moodle gives none. The same deadline always gives the same start. A start
in the past costs nothing: Tempo plans nothing before now.

An assignment's submission date (`allowsubmissionsfromdate`) is not its start: the student can
usually read the assignment and work on it before submissions open. Used as the start, it would
keep Tempo from planning that work, and Tempo would refuse an estimate longer than the
submission window.

## When moodlebox loses track

moodlebox remembers, per deadline, the last task Tempo answered. It loses this memory when the
state file is deleted or its `tempo` key is removed. It then sends every deadline not yet due
again. Tempo matches each one by its external id:

- a task Tempo does not have is created;
- an untouched open task is updated in place, or `unchanged` if nothing differs;
- a protected task gets a proposal only if the version differs from the last one Tempo
  received;
- a submitted deadline completes its task, unless the task is already done or cancelled.

## Limits

What moodlebox sends, and when, is in the [send rules](tempo-task.md#send-rules). Their
consequences:

- **Late submission after losing track.** A deadline already due is sent only if Tempo had it
  from moodlebox. After moodlebox loses track, a past deadline submitted late is not sent, and
  its task in Tempo stays open. Complete it through Lia.
- **No deletion.** A deadline that disappears from Moodle stays in Tempo as it was. moodlebox
  never calls `delete_event`.
