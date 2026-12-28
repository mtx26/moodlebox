# Development

How-to guides for working on moodlebox. You need Python 3.13 and
[uv](https://docs.astral.sh/uv/).

## Run the checks

```sh
uv sync
uv run ruff format --check .
uv run ruff check .
uv run mypy src tests
uv run pytest -q
```

The CI runs the same checks on every push and pull request, and renders every Mermaid diagram
of the docs with mermaid-cli. On a pull request it also builds the image, without publishing it,
and loads every module there: a dependency declared only for development is missing in the image.

The tests call no real service: they simulate Moodle and Home
Assistant with `httpx2.MockTransport`. `tests/test_model_sync.py` keeps the
[software model](model/README.md) in line with the code.

## Release a version

1. Set the version in `pyproject.toml`, e.g. `version = "0.2.1"`, and run `uv lock`.
2. Merge into `main`.
3. Tag the merge commit and push the tag:

   ```sh
   git tag v0.2.1
   git push origin v0.2.1
   ```

4. The CI checks that the tag matches `pyproject.toml`, then publishes
   `ghcr.io/mtx26/moodlebox:0.2.1`.
5. Write the release notes on GitHub.

Do not build the image locally: the CI builds and publishes it.
