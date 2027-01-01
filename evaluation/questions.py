"""Reads questions.toml, and fills in the facts of the data repository."""

import re
import tomllib
from pathlib import Path

FILE = Path(__file__).with_name("questions.toml")


def read_questions(facts: dict, stage: int = 1) -> list[dict]:
    """The questions that can be answered at this stage."""
    found = []
    for question in tomllib.loads(FILE.read_text(encoding="utf-8"))["question"]:
        if question.get("stage", 1) <= stage and "expect" in question:
            question["expect"] = fill(question["expect"], facts)
            question["has"] = [fill(text, facts) for text in question.get("has", ())]
            found.append(question)
    return found


def fill(text: str, facts: dict) -> str:
    return re.sub(r"\{([^{}]+)\}", lambda match: _fact(match[1], facts), text)


def _fact(path: str, facts: dict) -> str:
    kind, _, rest = path.partition("/")
    # Some identifiers contain a slash themselves
    name = max((name for name in facts[kind] if rest == name or rest.startswith(f"{name}/")), key=len, default=None)
    if name is None:
        raise KeyError(f"{path}: there is no such record")
    value, keys = facts[kind][name], rest[len(name) :].strip("/")
    for key in keys.split("/") if keys else ():
        if isinstance(value, list):
            value = value[int(key)]
        elif key in value:
            value = value[key]
        elif key == "loot":  # a record leaves out what it doesn't have
            return "nothing, it isn't loot"
        else:
            raise KeyError(f"{path}: the record has no {key}")
    return f"{value:g}" if isinstance(value, float) else str(value)
