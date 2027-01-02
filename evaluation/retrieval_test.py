"""Checks without an LLM that the tools find what each question needs. Ends with 1 if one doesn't."""

import argparse
import os
import sys
from pathlib import Path
from typing import get_args

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "evaluation")]

from questions import read_questions  # noqa: E402

from dayz_knowledge.articles import read_articles  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="the folder of the data repository, after `dayz-knowledge pack`")
    parser.add_argument("--stage", type=int, default=1)
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")
    os.environ["DAYZ_DB"] = str(args.data / "build/dayz.db")
    import dayz_tools

    tools = {tool.__name__: tool for tool in dayz_tools.TOOLS}
    checked = failed = longest = 0
    topics = set(get_args(dayz_tools.Topic)) - {"unsure"}
    articles = {article.name for article in read_articles(args.data / "articles")}
    if topics != articles:
        failed = checked = 1
        print(f"Topic in dayz_tools.py isn't up to date: {', '.join(sorted(topics ^ articles))}")
    for question in read_questions(args.data, args.stage):
        if "call" not in question:
            continue
        name, *arguments = question["call"]
        result = tools[name](*arguments)
        longest = max(longest, len(result))
        checked += 1
        if missing := [text for text in question["has"] if text.lower() not in result.lower()]:
            failed += 1
            print(f"{question['ask']}\n  {name}({', '.join(arguments)}) doesn't have: {'; '.join(missing)}")
            print(f"  but: {result[:300]!r}")
    for entry in dayz_tools.all_entries():  # an unusual one must not make the tool fail
        try:
            dayz_tools.describe(entry)
        except Exception as error:
            failed += 1
            checked += 1
            print(f"{entry['name']} can't be written out. {type(error).__name__}: {error}")
    print(f"{checked - failed} of {checked} are found. The longest result has {longest:,} letters.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
