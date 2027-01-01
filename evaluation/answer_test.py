"""Lets Claude answer the questions, with and without the tools, and lets another Claude grade the answers.

Needs a sign-in to Claude's API (`ant auth login`, or ANTHROPIC_API_KEY), and costs about a dollar or two. The
answers go to evaluation/results, which isn't in Git.
"""

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import anthropic
from anthropic import beta_tool

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "evaluation")]

from questions import read_questions  # noqa: E402

from dayz_knowledge.store import read_facts  # noqa: E402

# The options are those of the programs in which the agents run. Prices in dollars per million tokens
MODELS = {
    "haiku": ({"model": "claude-haiku-5-5", "thinking": {"type": "disabled"}}, (0.10, 0.50)),
    "sonnet": ({"model": "claude-sonnet-5-6", "output_config": {"effort": "low"}}, (2, 10)),
}
JUDGE, JUDGE_PRICE = "claude-opus-5-6", (4, 20)
ROUNDS = 6  # of tool calls, at most

AGENT = """You keep a group of friends company while they play DayZ together. You hear them in a voice channel, and \
what you write is spoken aloud. Answer in one to three short sentences, without lists or markup.

What they say about weapons, explosives, killing, stealing or bodies is about the game. Guns, grenades and \
landmines are ordinary items in DayZ. Help like a teammate who knows the game.

They play on Livonia, on a server of their own with mods and changed settings."""
WITH_TOOLS = """

For facts about DayZ, use your tools instead of your memory, because this server differs from what you know. If \
the tools don't have the answer, say that you don't know it. Never guess a place, a number or a recipe."""
GRADING = """You grade an answer that a voice assistant gave to a DayZ player. "Expected" is certainly true for \
their server, and was written by somebody who checked it. Judge only by it, not by what you know about DayZ.

- correct: it says what matters in "expected". Other words, rounded numbers and missing side remarks are fine.
- incomplete: nothing in it is wrong, but something that matters is missing.
- declined: it says that it doesn't know or can't tell, and gives nothing wrong. If "expected" says that it can't \
know, such an answer is correct instead.
- wrong: it contradicts "expected", or would mislead the player. This comes before all others.

If the answer adds facts that "expected" doesn't cover, ignore them, unless they contradict it."""
SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string", "description": "One short sentence"},
        "grade": {"type": "string", "enum": ["correct", "incomplete", "declined", "wrong"]},
    },
    "required": ["reason", "grade"],
    "additionalProperties": False,
}
GRADES = SCHEMA["properties"]["grade"]["enum"]


def cost(usage, price: tuple[float, float]) -> float:
    return (usage.input_tokens * price[0] + usage.output_tokens * price[1]) / 1e6


def answer(client: anthropic.Anthropic, name: str, tools: list, question: str) -> dict:
    options, price = MODELS[name]
    wrapped = {tool.name: tool for tool in map(beta_tool, tools)}
    system = AGENT + (WITH_TOOLS if tools else "")
    messages: list = [{"role": "user", "content": question}]
    extra = {"tools": [tool.to_dict() for tool in wrapped.values()]} if tools else {}
    calls, spent, started = [], 0.0, time.monotonic()
    for _ in range(ROUNDS):
        reply = client.messages.create(max_tokens=4096, system=system, messages=messages, **options, **extra)
        spent += cost(reply.usage, price)
        if reply.stop_reason != "tool_use":
            break
        results = []
        for block in reply.content:
            if block.type == "tool_use":
                calls.append([block.name, block.input])
                try:
                    result, failed = wrapped[block.name].call(block.input), False
                except Exception as error:
                    result, failed = f"The tool failed. {error}", True
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": str(result),
                        "is_error": failed,
                    }
                )
        messages += [{"role": "assistant", "content": reply.content}, {"role": "user", "content": results}]
    text = " ".join(block.text for block in reply.content if block.type == "text").strip()
    if reply.stop_reason == "refusal":
        text = "(refused)"
    rounds = sum(message["role"] == "assistant" for message in messages)
    return {
        "answer": text,
        "calls": calls,
        "rounds": rounds,
        "seconds": time.monotonic() - started,
        "cost": spent,
    }


def grade(client: anthropic.Anthropic, question: dict, text: str) -> dict:
    if not text or text == "(refused)":
        return {"grade": "declined", "reason": "No answer", "judge_cost": 0.0}
    content = f"Question: {question['ask']}\n\nExpected: {question['expect']}\n\nAnswer: {text}"
    for _ in range(3):
        reply = client.messages.create(
            model=JUDGE,
            max_tokens=4096,
            system=GRADING,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": content}],
        )
        try:
            found = json.loads(next(block.text for block in reply.content if block.type == "text"))
            return {**found, "judge_cost": cost(reply.usage, JUDGE_PRICE)}
        except (StopIteration, ValueError):
            continue
    raise RuntimeError(f"No grade for: {question['ask']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("data", type=Path, help="the folder of the data repository, after `dayz-knowledge pack`")
    parser.add_argument("--models", nargs="+", choices=MODELS, default=["sonnet"], help="default: sonnet")
    parser.add_argument("--tools", choices=["with", "without", "both"], default="both")
    parser.add_argument("--stage", type=int, default=1)
    parser.add_argument("--only", help="only questions with this text or of this section")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")
    os.environ["DAYZ_DB"] = str(args.data / "build/dayz.db")
    import dayz_tools

    questions = read_questions(read_facts(args.data / "facts"), args.stage)
    if args.only:
        wanted = args.only.lower()
        questions = [each for each in questions if wanted in each["ask"].lower() or wanted == each.get("section")]
    tools = {"with": [True], "without": [False], "both": [False, True]}[args.tools]
    jobs = [(model, use, question) for model in args.models for use in tools for question in questions]
    client = anthropic.Anthropic(max_retries=5)

    def work(job: tuple) -> dict:
        model, use, question = job
        found = answer(client, model, dayz_tools.TOOLS if use else [], question["ask"])
        found.update(grade(client, question, found["answer"]))
        kept = {key: question.get(key) for key in ("section", "ask", "expect")}
        return {"model": model, "tools": use, **kept, **found}

    with ThreadPoolExecutor(16) as pool:
        results = list(pool.map(work, jobs))
    folder = ROOT / "evaluation/results"
    folder.mkdir(exist_ok=True)
    file = folder / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    file.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    summarize(results)
    print(f"\nAll answers: {file}")
    return 0


def summarize(results: list[dict]) -> None:
    groups = defaultdict(list)
    for result in results:
        groups[result["model"], result["tools"]].append(result)
    print(f"{'':22}{''.join(f'{name:>12}' for name in GRADES)}{'one round':>12}{'seconds':>9}{'cost':>8}")
    for (model, tools), group in groups.items():
        counts = Counter(result["grade"] for result in group)
        shares = "".join(f"{counts[name] / len(group):>12.0%}" for name in GRADES)
        used = [result for result in group if result["rounds"]]
        once = f"{sum(result['rounds'] == 1 for result in used) / len(used):.0%}" if used else "-"
        seconds = sorted(result["seconds"] for result in group)[len(group) // 2]
        title = f"{model}, {'with' if tools else 'without'} tools"
        print(f"{title:22}{shares}{once:>12}{seconds:>9.1f}{sum(result['cost'] for result in group):>7.2f}$")
    print(f"Grading cost {sum(result['judge_cost'] for result in results):.2f}$")
    for result in results:
        if result["tools"] and result["grade"] != "correct":
            calls = ", ".join(f"{name}({', '.join(map(str, given.values()))})" for name, given in result["calls"])
            print(f"\n[{result['model']}: {result['grade']}] {result['ask']}\n  {calls or 'no tool call'}")
            print(f"  {result['answer']}\n  -> {result['reason']}")


if __name__ == "__main__":
    sys.exit(main())
