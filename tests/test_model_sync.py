"""The software model (docs/model/) against the code, so that it cannot drift: every name in
backticks exists in the code, and each diagram marked ``%% sync: <kind> <target>`` matches the
code exactly. Run as a script, it writes every Mermaid block of the docs for the CI to render."""

import ast
import dataclasses
import importlib
import pkgutil
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest
from pydantic import BaseModel

import moodlebox
from moodlebox.__main__ import Settings

ROOT = Path(__file__).parent.parent
MODEL = sorted((ROOT / "docs" / "model").glob("*.md"))
BLOCK = re.compile(r"```mermaid\n(.*?)```", re.S)
MODULES: dict[str, ModuleType] = {
    m.name: importlib.import_module(f"moodlebox.{m.name}")
    for m in pkgutil.iter_modules(moodlebox.__path__)
}
TREES = {name: ast.parse(Path(m.__file__ or "").read_text()) for name, m in MODULES.items()}


def _words() -> set[str]:
    """Every name the code uses or writes: definitions, attributes, arguments, imports and the
    words of its strings (Moodle's functions, Home Assistant's services)."""
    words: set[str] = set()
    for node in (n for tree in TREES.values() for n in ast.walk(tree)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            words.update(re.findall(r"\w+", node.value))
        for field in ("name", "id", "attr", "arg", "asname"):
            if isinstance(value := getattr(node, field, None), str):
                words.update(value.split("."))
    return words


def _blocks() -> list[tuple[str, str, str, str]]:
    """``(file, kind, target, block)`` for each ``%% sync:`` line."""
    return [
        (path.name, kind, target, block)
        for path in MODEL
        for block in BLOCK.findall(path.read_text())
        for kind, target in re.findall(r"%% sync: (\S+) (\S+)", block)
    ]


def _members(block: str, name: str) -> dict[str, bool]:
    """The members of class ``name`` in a class diagram: name -> derived (``/name``)."""
    body = re.search(rf"class {name} \{{(.*?)\}}", block, re.S)
    lines = [line.strip() for line in body[1].splitlines()] if body else []
    found = (re.match(r"[+\-#~]?(/?)(\w+)", line) for line in lines if line[:2] != "<<")
    members = {m[2]: bool(m[1]) for m in found if m}
    roles = re.findall(rf'^\s*{name} "[^"]*" \*-- "[^"]*" \w+ : (\w+)', block, re.M)
    return members | dict.fromkeys(roles, False)


def _code(name: str) -> Any:
    """A module of the package, or what one defines or imports under ``name``."""
    found = [getattr(m, name) for m in MODULES.values() if hasattr(m, name)]
    return MODULES.get(name) or (found[0] if found else None)


def _target(path: str) -> Any:
    module, name = path.rsplit(".", 1)
    return getattr(importlib.import_module(module), name)


@pytest.mark.parametrize("path", MODEL, ids=lambda p: p.name)
def test_every_name_in_backticks_is_in_the_code(path: Path) -> None:
    words = _words()
    for name in re.findall(r"`([A-Za-z_][\w.]*)(?:\(\)|=\w+)?`", path.read_text()):
        if name.startswith("MOODLEBOX_"):
            assert name[10:].lower() in Settings.model_fields, f"{path.name}: unknown {name}"
        else:
            assert set(name.split(".")) <= words, f"{path.name}: `{name}` is not in the code"


SYNCED = _blocks()


@pytest.mark.parametrize(("file", "kind", "target", "block"), SYNCED, ids=[s[1] for s in SYNCED])
def test_marked_diagrams_match_the_code(file: str, kind: str, target: str, block: str) -> None:
    where = f"docs/model/{file} ({kind} {target})"
    if kind == "modules":  # every module, and every import between them but `language`
        package = block.split("subgraph package")[1].split("\n    end")[0]
        nodes = {
            i: label.replace("\\_", "_") for i, label in re.findall(r'(\w+)\["([^"<]+)', package)
        }
        assert set(nodes.values()) == set(MODULES), f"{where}: modules differ from the package"
        drawn = {
            (nodes[source], nodes[t.strip()])
            for source, targets in re.findall(r"^\s*(\w+) -\.-> (.+)$", block, re.M)
            for t in targets.split("&")
            if source in nodes and t.strip() in nodes
        }
        imported = {
            (name, (node.module or "").split(".")[1])
            for name, tree in TREES.items()
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("moodlebox.")
        }
        assert drawn == {i for i in imported if i[1] != "language"}, f"{where}: imports differ"
    elif kind == "classes":  # every class and member drawn exists
        for name in re.findall(r"^\s*class (\w+)", block, re.M):
            code = _code(name)
            assert code is not None, f"{where}: no class {name} in the code"
            for member in _members(block, name):
                known = hasattr(code, member) or member in getattr(code, "model_fields", {})
                assert known, f"{where}: {name}.{member} is not in the code"
    elif kind == "json-state":  # every field of the state file and of the models it holds
        models = [_target(target)]
        while models:
            model = models.pop()
            assert set(_members(block, model.__name__)) == set(model.model_fields), (
                f"{where}: the fields of {model.__name__} differ from the code"
            )
            for field in model.model_fields.values():
                held = get_args(field.annotation) or (field.annotation,)
                models += [t for t in held if isinstance(t, type) and issubclass(t, BaseModel)]
    elif kind == "ha-item":  # Home Assistant's fields: the dataclass, and the uid that keys it
        item = _target(target)
        members = _members(block, item.__name__)
        stored = {name for name, derived in members.items() if not derived}
        assert stored == {f.name for f in dataclasses.fields(item)} | {"uid"}, f"{where}: fields"
        assert all(hasattr(item, name) for name, d in members.items() if d), f"{where}: derived"
    else:
        pytest.fail(f"{where}: unknown kind {kind}")


if __name__ == "__main__":  # the CI renders each block with mermaid-cli
    out = Path(sys.argv[1])
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for n, block in enumerate(BLOCK.findall(path.read_text())):
            name = str(path.relative_to(ROOT)).replace("/", "-")
            (out / f"{name}-{n}.mmd").write_text(block)
