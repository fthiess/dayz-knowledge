# dayz-knowledge

Facts about DayZ as played on our server, for LLM agents to look up. **Start with `docs/PLAN.md`.** Read `DECISIONS-INDEX.md` before changing the design.

- Follow the `dev-workflow` skill (https://github.com/fthiess/claude-skills): plan, approval, branch, pull request. Merges wait for the owner's approval.
- **This repository is public.** No personal names, and nothing about other machines or private projects. No data from DayZ or mods either, not even in tests, issues or pull requests: tests use made-up files. Data belongs in `dayz-knowledge-extract`, which is private and has to stay private (D6).
- Facts are generated. Never edit `facts/*.jsonl` by hand: correct the extractor and build again.
- Don't copy content from the DayZ wikis or WOBO (D3).
- The server is read only. Never read `profiles`, `storage_*` or secrets there, and don't work around files that can't be read (D4).
- No player data in either repository.
- Design documents are written engineer to engineer: precise, with defined terms.
- Tests: `uv run python -m unittest discover tests`. Lint: `uv run ruff check .` and `uv run ruff format .`.

## Where things stand (2027-01-01)

The plan is approved. Stage 1, facts and `lookup`, is being built.

## Traps

The plan lists the extraction rules. Breaking one gives a wrong result that looks right, without any error message. Compare new kinds of facts with something you know from the game.
