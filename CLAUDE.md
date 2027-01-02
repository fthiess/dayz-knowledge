# dayz-knowledge

Facts about DayZ as played on our server, for LLM agents to look up. **Start with `docs/PLAN.md`.** Read `DECISIONS-INDEX.md` before changing the design.

- Follow the `dev-workflow` skill (https://github.com/fthiess/claude-skills): plan, approval, branch, pull request. Merges wait for the owner's approval.
- **This repository is public.** No personal names, and nothing about other machines or private projects. No data from DayZ or mods either, not even in tests, issues or pull requests: tests use made-up files. Data belongs in `dayz-knowledge-extract`, which is private and has to stay private (D6).
- Facts are generated. Never edit `facts/*.jsonl` by hand: correct the extractor and build again.
- Don't copy content from the DayZ wikis or WOBO (D3).
- The server is read only. Never read `profiles`, `storage_*` or secrets there, and don't work around files that can't be read (D4).
- No player data in either repository.
- Design documents are written engineer to engineer: precise, with defined terms.
- Tests: `uv run python -m unittest discover -s tests -t .`. Lint: `uv run ruff check .` and `uv run ruff format .`.

## Where things stand (2027-01-01)

The plan is approved. Stage 1 (facts, `lookup`, `rank`, evaluation) is merged. The owner's own questions showed four gaps, which are closed (N5). Of stage 2, the support for articles and `search` are built, and the twelve articles of the first group, illness and injuries, are written and checked (N8, N10). Stage 3, the map with the tool `where`, is merged (D9, N12); the owner hasn't compared it with the game yet. All articles of N5 are written and checked twice (N10, N13, N14); the last 20 wait for the owner's review. Next is stage 4, live use.

`more_conditions` and `attachment_rules` in the facts mark what else has to be described in articles.

## Traps

The plan lists the extraction rules. Breaking one gives a wrong result that looks right, without any error message. Compare new kinds of facts with something you know from the game.

- Before believing that an answer in the evaluation is wrong, look at the game's file. In the first run, four of the expected answers were wrong, and the tools right (N4).
- `lookup` has to work for speech recognition. Try misspelled names after every change to `_find` and `_score`.
- Positions are meters from the **south-west**, east first. The grid on the game's map counts from the **north-west**. After a change to `places.py` or `where`, compare a few results with the map in the game.
- A new or renamed article also needs its name in `Topic` in `dayz_tools.py`. The retrieval test says so.
- A change to the database's format needs a new `FORMAT` in `pack.py` and in `dayz_tools.py`.
