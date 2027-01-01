"""Reads questions.toml, and fills in the facts of the data repository."""

import tomllib
from pathlib import Path

from dayz_knowledge.articles import fill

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
