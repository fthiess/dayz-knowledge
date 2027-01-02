"""Reads questions.toml here and in the data repository, and fills in the facts."""

import tomllib
from pathlib import Path

from dayz_knowledge.articles import fill
from dayz_knowledge.store import read_facts

FILE = Path(__file__).with_name("questions.toml")


def read_questions(data: Path, stage: int = 1) -> list[dict]:
    """The questions that can be answered at this stage."""
    facts, found = read_facts(data / "facts"), []
    files = [file for file in (FILE, data / "questions.toml") if file.exists()]
    for question in [each for file in files for each in tomllib.loads(file.read_text(encoding="utf-8"))["question"]]:
        if question.get("stage", 1) <= stage and "expect" in question:
            question["expect"] = fill(question["expect"], facts)
            question["has"] = [fill(text, facts) for text in question.get("has", ())]
            found.append(question)
    return found
