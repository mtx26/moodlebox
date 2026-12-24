# moodlebox — instructions for agents

- moodlebox is meant to be used and adapted by others. A choice specific to one home (delay,
  threshold, address) is a setting with a default value, documented in
  [docs/configuration.md](docs/configuration.md), never hard-coded. Nothing for a hypothetical
  need: no speculative safeguard, abstraction, setting or fallback. Prefer the dependencies'
  native capabilities.
- Moodle is read-only, except the assignment submission the user asks for
  (`moodle_submit_assignment`: text only, offered only with `MOODLEBOX_ALLOW_SUBMIT`; every MCP
  client has the same tools). A deadline missing from a read is never removed. "Submitted" is
  checked activity by activity, never through Moodle's to-do list.
- moodlebox keeps one Home Assistant to-do list: one item per deadline, as Moodle says, a
  manual change rewritten. It never touches an item without a Moodle link. It plans no work.
- Secrets are Docker secrets only: none in the repository, the logs or the image.
- Checks: [docs/development.md](docs/development.md). The tests never call a real service. The
  CI builds the image, not you.
- Docs and code are in English: one topic per file in `docs/` (tutorial, how-to, reference or
  explanation, never mixed), updated when behaviour, configuration or operations change. No
  history: it goes in the GitHub releases. The texts moodlebox writes exist in French and
  English (`moodlebox/language.py`): keep both.
