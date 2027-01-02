# dayz-knowledge

Gives LLM agents accurate facts about DayZ, as it is played on one particular server: items, recipes, weapons, food and how to get things. The facts are read from the game's own files, the installed mods and the server's settings, so they include the server's own changes, and can be rebuilt after every update. Agents look them up through a few Python functions.

This repository has the programs and the documentation, but **no data**. What the programs extract belongs to Bohemia Interactive and to the mods' authors, so it stays in a private repository. To get the data for a server of your own, you need to adapt the paths in `settings.toml` and a few assumptions about how ours is organized.

## Use

You need [uv](https://docs.astral.sh/uv/), a clone of the data repository beside this one, and SSH access to the server without a password. Copy `settings.example.toml` to `settings.toml` and fill it in. Then:

```
uv run dayz-knowledge update
```

This reads the game's files from the server, without changing anything there, and checks them. It writes the facts and the database for agents into the data repository, and says what has changed. Look at `build/report.md` there before you commit the facts. It takes about 20 seconds. Run it after every change of the server's mods, loot or settings, and after every update of DayZ. `uv run dayz-knowledge check` says whether that is necessary.

If a check fails, nothing is changed. After looking at the reasons, `--accept` uses the facts anyway.

## For agents

`dayz_tools.py` is a single file without dependencies. Its list `TOOLS` has four functions, with descriptions for an LLM: `lookup` tells everything about one thing, `rank` compares, `search` gives an article about how something works, and `where` finds places on the map, with distance and direction. It needs `dayz.db` in the same folder, or its path in the environment variable `DAYZ_DB`. A new database takes effect at once. Programs can use `get_entry`, `top` and `places_near` for data instead of text.

Tell the agent to use the tools instead of its memory, and to say when they don't have an answer. `evaluation/answer_test.py` has a wording that works.

## Development

```
uv run python -m unittest discover -s tests -t .
uv run ruff check .
uv run python evaluation/retrieval_test.py ../dayz-knowledge-extract
uv run python evaluation/answer_test.py ../dayz-knowledge-extract
```

The first two need no data. The third checks that the tools find what each question in `evaluation/questions.toml` needs. The last one lets Claude answer them, which costs about 1.50 dollars.

The design is in [docs/PLAN.md](docs/PLAN.md), and the reasons behind it in [DECISIONS.md](DECISIONS.md). This is an independent project, not affiliated with Bohemia Interactive.
