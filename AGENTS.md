# moodlebox — development instructions

Always reply in French. The code, its comments, the README and any docs are in English: clear, precise, well structured, faithful to the code and kept up to date.

- Personal, single-user project: simplicity and maintainability first. No disproportionate
  safeguard, abstraction, setting or fallback mechanism; no hypothetical need. Prefer the
  dependencies' native capabilities.
- moodlebox displays deadlines and sends each one to Tempo as a task (source `moodle`); it
  schedules no work and never deletes anything in Tempo (no `delete_event`).
- Moodle is read-only: only read functions of the web service are called, never a submission,
  a send or a "viewed" mark. A deadline missing from a read is never removed; "submitted" is
  checked activity by activity, never through the to-do list.
- No secret in the repository, the logs or the image; Docker secrets only.
- Validation: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy src tests`,
  `uv run pytest -q`. The tests simulate Moodle (and Tempo), never a real service.
- The image is built by the CI, not locally. Keep the README up to date when the configuration
  or operations change.
