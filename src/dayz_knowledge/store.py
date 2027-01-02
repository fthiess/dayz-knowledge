"""Reads and writes the files of the data repository."""

import json
import tomllib
from pathlib import Path

KINDS = ("items", "recipes", "building", "places", "buildings", "areas", "spots")
Facts = dict[str, dict[str, dict]]


def write_facts(folder: Path, facts: Facts, manifest: dict) -> None:
    """One record per line, in a fixed order, so that a comparison shows exactly what has changed."""
    folder.mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        lines = [
            json.dumps(facts[kind][name], ensure_ascii=False, sort_keys=True)
            for name in sorted(facts[kind], key=lambda name: (name.lower(), name))
        ]
        (folder / f"{kind}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    write_json(folder / "manifest.json", manifest)


def read_facts(folder: Path) -> Facts:
    """All facts, or nothing if there aren't any yet."""
    found: Facts = {}
    for kind in KINDS:
        file = folder / f"{kind}.jsonl"
        lines = file.read_text(encoding="utf-8").split("\n") if file.exists() else []
        found[kind] = {record["id"]: record for record in (json.loads(line) for line in lines if line)}
    return found


def read_manifest(folder: Path) -> dict:
    return read_json(folder / "manifest.json")


def read_json(file: Path) -> dict:
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def write_json(file: Path, content: dict) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def read_toml(file: Path) -> dict:
    return tomllib.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
