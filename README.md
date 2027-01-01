# dayz-knowledge

Gives LLM agents accurate facts about DayZ, as it is played on one particular server: items, recipes, weapons, food and how to get things. The facts are read from the game's own files, the installed mods and the server's settings, so they include the server's own changes, and can be rebuilt after every update. Agents look them up through a few Python functions.

This repository has the programs and the documentation, but **no data**. What the programs extract belongs to Bohemia Interactive and to the mods' authors, so it stays in a private repository. To get the data for a server of your own, you need that server, and DayZ Tools on Windows.

The design is in [docs/PLAN.md](docs/PLAN.md), and the reasons behind it in [DECISIONS.md](DECISIONS.md). This is an independent project, not affiliated with Bohemia Interactive.
