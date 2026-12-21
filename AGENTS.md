# moodlebox — development instructions

Always reply in French. The code, its comments, the README and any docs are in English: clear, precise, well structured, faithful to the code and kept up to date.

- Personal, single-user project: simplicity first. No safeguard, abstraction, setting or
  fallback for a hypothetical need. Prefer the dependencies' native capabilities.
- Moodle is read-only, except the assignment submission the user asks for
  (`moodle_submit_assignment`: text only, offered only with `MOODLEBOX_ALLOW_SUBMIT`; every MCP
  client has the same tools). A deadline missing from a read is
  never removed. "Submitted" is checked activity by activity, never through Moodle's to-do list.
- moodlebox keeps Home Assistant's to-do list « Remises Moodle »: one item per deadline, as
  Moodle says, a manual change rewritten. It never touches an item without a Moodle link. It
  plans no work and sends nothing to Tempo.
- No secret in the repository, the logs or the image: Docker secrets only.
- Checks: see [docs/development.md](docs/development.md). The tests never call a real service.
  The CI builds the image.
- Docs: a short README, then one topic per file in `docs/` (tutorial, how-to, reference or
  explanation, never mixed). Update the matching file when behaviour, configuration or
  operations change. No history: it goes in the GitHub releases.
