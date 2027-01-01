# Decision log

Append-only. To change a decision, add a new entry that names the old one. `DECISIONS-INDEX.md` shows what currently applies, and `docs/PLAN.md` has the design as a whole.

## D1: Extracted facts in SQLite, articles for mechanics, no vector database (2027-01-01, approved by the owner)

Most questions name a thing or compare numbers, which embeddings don't answer. There are about 1,060 families of items and at most 40 articles. A single SQLite file with full-text search needs no service and no library beyond Python's own, so the same tool file works in every program that runs our agents, and later in the NPC planner. Embeddings can be added for articles if the evaluation shows a need.

## D2: Name and scope (2027-01-01, approved by the owner)

`dayz-knowledge`. Livonia only for now.

## D3: No data from wikis or WOBO for now (2027-01-01, owner's call)

dayz.wiki.gg and wobo.tools exclude AI crawlers in `robots.txt`, WOBO also says "All Rights Reserved" and refused our request, and so did the Fandom wiki. The game's files cover most of what was wanted from them. If we are unhappy with the data, we reconsider, starting with asking for permission.

## D4: The server is the only source, and is only read (2027-01-01)

The server has all game data, mods and effective settings, so the dataset describes what players are on, including our tuning. An installed game is updated at other times. Reading takes seconds and writes nothing. Player data, the world and secrets are never read. Files that are protected on purpose are skipped.

## D5: The dataset is always rebuilt, and detects when it is outdated (2027-01-01, owner's requirement)

Our tuning, new mods and updates by Bohemia all change "static" data. Facts are therefore never edited by hand, and keep the vanilla value beside ours. Articles can't be rebuilt by a program, so their statements are tied to passages in the sources, and a build reports those that no longer hold.

## D6: Programs in a public repository, data in a private one (2027-01-01, owner's call)

The owner wants the project to be public. Committing the generated facts is worth it as well, for the history, the review of updates as diffs, and tests with real data, but they come from DayZ and from mods whose authors don't allow their files to be passed on. So the facts go to `dayz-knowledge-extract`. Articles go there too, since they quote short passages of scripts. They could be made public later, and the opposite isn't possible.

## D7: The expected results are hypotheses, not thresholds (2027-01-01, owner's call)

They aren't derived from what players experience. Close to them is good enough. Far from them means that something is seriously wrong and has to be diagnosed.
