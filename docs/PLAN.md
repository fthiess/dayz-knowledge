# `dayz-knowledge`: engineering design and development plan

**Status:** approved by the owner on 2027-01-01. What stage 1 changed in the design is included (N1 to N4). The state of the work is in `CLAUDE.md`.
**Date:** 2027-01-01

## Purpose

LLM agents need accurate, detailed facts about DayZ as it is played on our server. Claude knows a good deal about DayZ from training, but it mixes up versions, doesn't know our mods or settings, and the smaller models invent details. This project builds a dataset of static facts and the tools with which agents query it.

*Static* means: does not change during play. It does change between restarts, when we tune a setting, when a mod is added or updated, and when Bohemia updates the game. So the dataset is always the output of a repeatable build, never something that is edited by hand, and noticing that it is out of date is part of the design (see Drift).

There are two kinds of consumer:

- **Conversational agents** answer players by voice or text. Ours run in two programs, and both load tools as Python files with a list of functions.
- **The strategic planner for AI NPCs** will decide where to go and what to look for. It is not built yet. It needs the same facts as structured data.

**Acceptance criterion:** in the evaluation described below, a conversational agent with these tools scores about as well as expected, and the owner confirms in the voice channel that the answers are right and come fast enough.

**Not in scope:** anything live (who is online, where they are, what has spawned), anything that changes the game, tactics as an authoritative source, and maps other than Livonia.

## Terminology

| Term | Meaning |
|---|---|
| **Source** | A file that DayZ, a mod or our server configuration is made of |
| **Snapshot** | A copy of all relevant sources, taken from the server at one moment, with a manifest |
| **Class name** | The game's internal identifier, such as `AKM`. Case-insensitive |
| **Entity** | Something that can be looked up: an item, a place, a recipe |
| **Family** | Items that differ only in color or condition of the same model, such as the variants of a jacket |
| **Fact** | A value extracted from a source by a program |
| **Effective** value | What applies on our server, with mods and our settings |
| **Vanilla** value | What the same build of DayZ has without mods and without our settings |
| **Article** | A short text about a mechanic that no single fact expresses, such as cholera. Written by an LLM from the sources, and reviewed |
| **Claim** | A statement in an article that is tied to an exact passage in a source, so that a program can check whether it still holds |
| **Dataset** | Facts and articles of one version, packed into one SQLite file, `dayz.db` |

## Architecture

```text
 DayZ server (read only)          private data repository                 consumers
+--------------------+  fetch  +-----------+  extract  +---------------+
| game archives      | ------> | snapshot  | --------> | facts/*.jsonl |--+
| mod archives       |         | (not in   |           | facts         |  | pack  +---------+
| mission files      |         |  Git)     |           +---------------+  +-----> | dayz.db |
| server settings    |         +-----------+                              |       +---------+
| version record     |               |      verify      +---------------+  |            |
+--------------------+               +----------------> | articles/*.md |--+    +---------------+
                                       claims           | mechanics     |       | dayz_tools.py |
                                                        +---------------+       +---------------+
                                                                                 |             |
                                                                           conversational   planner
                                                                               agents
```

The programs are in this repository, which is public. What they produce is in a second, private one, `dayz-knowledge-extract` (D6).

There are five commands, each a subcommand of one program, `dayz-knowledge`:

| Command | Does |
|---|---|
| `fetch` | Reads the sources from the server into a snapshot |
| `extract` | Turns a snapshot into `facts/*.jsonl` |
| `verify` | Checks the invariants of the facts and the claims of the articles against the snapshot |
| `pack` | Builds `dayz.db` from `facts/`, `articles/` and `aliases.toml` |
| `check` | Says whether the server has changed since the dataset was built |

`update` runs the first four in order and writes the change report. It is the only command that is needed in normal use. All have `--help`, and those that write have `--dry-run`. `extract`, `verify` and `pack` need no network, so any step can be repeated on an old snapshot.

`extract` and `pack` are deterministic: the same snapshot and articles give the same `facts/` files, byte for byte, and a database with the same content. Without that, a diff would not mean anything.

## Sources

**The server is the only source.** It has the complete game data, all mods and the effective mission files. A test read all 5,349 relevant files in 7 seconds at the lowest CPU priority. All 3,333 game files were identical to those of an installed game, but that holds only until one of the two is updated first. Reading from the server means that the dataset always describes what players are actually on, and that our own tuning is picked up without any extra mechanism.

| Source on the server | Gives |
|---|---|
| `addons`, `nasdara`, `sakhal`, `dta` | Item configuration, English texts, scripts, place names |
| `@*` (every mod in the running command line) | The same, added to or changed by mods |
| `mpmissions/dayzOffline.enoch` except `storage_*` | Loot tables with our changes, loot places, building positions, events, `cfggameplay.json` |
| `/opt/dayz/server/config` | Mods in load order, schedule, starting gear, mods' settings that we set |
| `/srv/dayz/versions` | Build of the game, version of every mod, commit of the server's repository |

Our player guide (`SERVER-GUIDE-FOR-PLAYERS.md`), in the server's public repository, is a source for articles about our rules.

**Never read:** `/srv/dayz/profiles` (players' names, IDs and positions, and the admin lists), `storage_*` (the world), `secrets.env`, backups. `fetch` has a list of what it may read, not of what it may not. Files that the account can't read are skipped and reported. If a file is protected on purpose, it must not be read by other means.

**No websites.** The DayZ wikis and WOBO tell AI crawlers to stay out, or refused our requests (D3). Their content is not copied, neither into facts nor into articles.

### `fetch`

`fetch` sends a small Python program to the server through SSH and runs it with `python3 -`. It writes nothing there. It seeks through each archive, reads only configuration, scripts and texts, and streams them back as one compressed tar file. It reads the version record before and after, and fails if they differ, because then an update was running.

Mission files and mods are put in place when the server starts, so a snapshot describes the last start. If the configuration in `/opt/dayz/server/config` is from a newer commit than that start, something has been deployed but is not in effect yet. `fetch` then stops and says so.

The manifest records the build of the game, the version of every mod, the server repository's commit, and the SHA-256 of every source file.

## Facts

### Extraction rules

Each of these was found by getting a wrong result, or by reading the files. Each becomes a unit test.

1. **Class and property names are case-insensitive.** The weapons are in `cfgWeapons`, everything else in `CfgWeapons`. Treating them as different loses every gun without any error.
2. **Configurations are merged in load order.** DayZ's own addons are ordered by their `requiredAddons`, then mods in the order of the running command line. A later class with the same name adds to the earlier one and replaces single properties. `+=` appends to an array, and properties are inherited from the parent class. Names, attachments and mod changes all depend on this.
3. **Only registered recipes exist.** DayZ has 234 recipe files, but registers 143. The others, among them all recipes for painting weapons, are commented out. Mods register 75 more, and remove one. So 217 are active.
4. **Comments and strings are parsed in one pass.** Registered recipes are disabled both with `//` and with a block comment around 60 lines.
5. **A recipe's conditions can be in code.** 69 of DayZ's 143 active recipes have a condition in `CanDo` that the ingredient list doesn't show. The extractor marks them, and the condition is described in a note (see Notes).
6. **Attachment compatibility is a match of slots, minus exceptions in code.** An item fits if its `inventorySlot` is among the `attachments` of the other. 71 methods in DayZ's scripts restrict this further. Those that only name the things on which an attachment fits are read by the extractor: an M4's carry handle doesn't fit on an M16, although it has the right slot. The others are marked, and will be described in the same way.
7. **Food values are in one of two places:** in `Nutrition`, or per cooking stage in `FoodStages`, as an array whose order is defined in `FoodStage.c` (fullness, energy, water, nutritional index, toxicity, agents). **They are for 100 units, not for the item** (`PlayerStomach.c`). An open can with the value 150 and 400 g of content gives 600. Facts contain both.
8. **A nominal amount of 0 does not mean that an item can't be found.** It can still come attached to or inside another item (`cfgspawnabletypes.xml`), or with an event such as a helicopter crash or a vehicle. 142 and 225 of the 1,357 such entries in DayZ's own table do.
9. **Mods' settings decide about recipes.** They contain amounts, such as the planks for a RaG kit, and switches that turn recipes off. Scripts refer to them by name, so the extractor looks them up in the settings that we deploy.
10. **A recipe can have several results, and each has its own amount.** All of them are made. Several colors of one result are alternatives. 26 active recipes change amounts in code (`Do`), and are marked.
11. **A nutritional value doesn't mean that something can be eaten.** A whole fish or fox has one, but has to be cut up first. What can be eaten has an action for it in `SetActions`.
12. **What is painted on the map has no documentation.** `areaflags.map` starts with five integers: cells east and north, meters east and north, and the bits per cell for loot areas (32). Then come the loot areas of each cell, row by row from the south-west, another integer (4, the bits for tiers), and the tiers, two cells to a byte, the lower half first. The bits are in the order of `cfglimitsdefinition.xml`. Read from the north instead, it gives plausible tiers that are all wrong.

### Ways to obtain an item

Because of rule 8, each item gets a list of ways in which a player can obtain it, instead of a yes or no: **loot** (with amount, categories of places, tiers), **attached to or inside** another item, **event**, **crafted**, **starting gear**, or **none known**. "None known" is how an agent can say that something exists in DayZ but not on our server.

### Our loot tables on top of DayZ's

The mission registers our loot tables in addition to `types.xml`. Nineteen entries are in both today, and ours are always complete entries. So it makes no difference today whether the game replaces an entry or merges it field by field. We have not been able to confirm which it does: a search result quotes Bohemia's documentation as saying that it is per field, but the page refused our request. Until this is settled, the extractor replaces the entry, and **fails if one of our entries is incomplete**, so that a future change can't be read wrongly without anyone noticing.

### Vanilla and effective values

`extract` runs the same code twice: on everything, and on DayZ alone with its unmodified `types.xml`. Where the results differ, the record keeps both. An agent can then say "on this server, M4s are three times as common as normal", and can handle a player who quotes the value from a wiki. It is also how we see all of our own tuning in one place.

`types.xml` has to be unmodified for that. Our server's repository keeps it that way, since all changes go through tables of our own. For files that it does change, it keeps DayZ's version beside them as `*.original.*`.

### Records

Facts are stored as JSON Lines, one record per line, sorted by identifier, with sorted keys. One file per kind:

| File | One record per | Main content |
|---|---|---|
| `items.jsonl` | Class that a player can hold, wear, drive or place | Names, family, category, size, weight, capacity, origin (DayZ or which mod), ways to obtain, and by kind: food, medicine, weapon, ammunition, magazine, clothing, tool, vehicle |
| `recipes.jsonl` | Active recipe | Ingredients with amounts, tools, results, whether ingredients are used up, condition |
| `building.jsonl` | Part of a base | Materials, and which part has to be there before |
| `places.jsonl` | Named place in Livonia | Name, kind, position |
| `buildings.jsonl` | Kind of building | Its own loot areas, kinds of items, room for items, whether it is a well, and each position with what is painted there |
| `areas.jsonl` | Row of squares of 100 m, from south to north | The tier of each square |
| `spots.jsonl` | Animal, event or permanent gas zone | Positions, for animals and gas with a radius |
| `settings.jsonl` (stage 2) | Setting that players notice | Effective and vanilla value |

Every record names the mod that it comes from. What belongs together, such as a weapon and its optics, isn't stored, but worked out by `pack` in both directions. **Names** are a list with an origin each, because three kinds matter: what players see now (`Colt M4A1`), what DayZ calls it (`M4-A1`), and the class name (`M4A1`). Mods rename 550 of the 3,287 entries in the loot tables, so most guides that a player has read use other names than the game shows.

Livonia has 5,753 building positions and 60 named places. Positions are in the game's coordinates: meters from the south-west corner, east first. Distances, neighbors and groups of buildings aren't stored. The tool works them out for each question in a few milliseconds, because they depend on what is asked (N12).

**Where loot is** comes from two sources, which are combined: what a building is for (`mapgroupproto.xml`), and what is painted on the map at its position (`areaflags.map`). Tiers and contaminated areas are nearly always only painted. The game's documentation doesn't say how it combines them.

### Notes

Some facts are only in code: the conditions of recipes, the exceptions for attachments, effects of medicine. Interpreting script code with a program isn't worth it for about 150 short methods. An LLM writes one sentence for each, stored in `articles/notes.toml` with its items and claims, as in articles. From then on it is treated as an article. `lookup` shows it at the top of the entry, after "Important". Notes are also the place for whatever makes an item dangerous, useless or misleading, because agents often look up the item and don't search (N13).

## Articles

Articles cover mechanics. The list is settled at the start of stage 2. We expect 25 to 40, such as: each disease; bleeding, shock and blood; blood types and transfusion; medicine; immune system; hunger, thirst and stomach; temperature and wetness; cooking and preserving; water; hunting, from tracking to storing the meat (N9); fishing and farming; item condition and repair; damage and armor; stamina; vehicles; base building; flags and raiding here; storage and how long things last; explosives and traps; contaminated areas; the infected; loot tiers and events; day, night and weather here; our mods; server rules.

An article is a Markdown file that starts with TOML, which Python can read by itself:

```markdown
+++
title = "Cholera"
aliases = ["dirty water sickness"]

[[claims]]
says = "Vomiting costs 450 water"
file = "dta/scripts/.../Cholera.c"
text = "WATER_DRAIN_FROM_VOMIT = 450"
+++
In short: ...
```

Every number, and every statement of cause and cure, has a claim. `text` has to occur literally in the named source, ignoring white space and comments. A claim can also name a value in the configuration of an item (`item`, `key`, `is`). That is a crude check, but it needs no parser, and it fails when a stated value changes. It doesn't notice when the value stays and the code around it starts to use it differently. The state "to be checked" below is for that. Values that are already facts are not repeated in articles. They are written as references (`{items/Rope/name}`) that `pack` fills in, so tuning can't make an article wrong.

Advice from general knowledge is allowed where it helps, but only under the heading "From experience", which tells the agent that no source supports it.

**How they are written:** several subagents in parallel, each with one group of related topics, the brief `docs/WRITING-ARTICLES.md`, and the snapshot. A fresh subagent then checks each article against the sources without seeing the author's reasoning. What it finds is resolved, and the owner reads a selection. Since the brief is in the repository, the articles can also be written again from scratch, though not with identical wording.

## Drift

| What happens | What `update` does without help | What is left to do |
|---|---|---|
| We tune a setting, such as more M4s | Picks up the new value. The vanilla value stays beside it | Nothing |
| A mod adds or changes items or recipes | Picks them up, with names and origin | Look at the report |
| A mod is removed | Removes what came from it | Look at the report |
| Bohemia changes a value in the configuration | Picks it up | Nothing |
| Bohemia or a mod changes a mechanic | Finds every claim that no longer holds, and every article with a changed source | Correct those articles |
| A new mechanic or a new mod with scripts | Lists new scripts and overridden classes that no article names as a source | Decide whether an article is needed |
| The format of the files changes | Fails a check of the invariants, and keeps the old dataset | Correct the extractor |

So a full rebuild is automatic for facts, but not for articles: a program can find out that an article is outdated, but correcting it needs an LLM and a review. Articles are in one of three states:

- **Current:** all claims hold and no source has changed.
- **To be checked:** all claims hold, but a source has changed. It is used as it is, and each update names it until somebody has confirmed it by deleting its entry in `facts/articles.json`. An update also names articles whose sources are changed by a mod.
- **Outdated:** a claim no longer holds. `pack` still includes the article, with a sentence in front that says which statement may be wrong since the update. An agent that knows less but admits it is better than one that is silent or wrong.

**The change report** compares the new dataset with the previous one: items, recipes and places added, removed and changed, names changed, differences between vanilla and effective values, and the states of the articles. Since facts are text files in Git, the pull request of an update also shows every single change.

**Invariants.** `verify` refuses a dataset if something is obviously wrong: if one of about 20 well-known facts in `known.toml` is missing (the M4 has a muzzle slot, an apple has energy, Gliniska exists), if the number of records of any kind has dropped by more than a tenth, if an entry in a loot table has no configuration and isn't on the list of known cases (seven today), or if a registered recipe has no definition. `--accept` overrides the drop in numbers after someone has looked at it, such as when a large mod was removed.

**When to run it.** By hand, after any change to the server's mods, loot or settings, and after an update of DayZ. `check` compares the server's version record and the hashes of the settings with the dataset's manifest, which reads only a few small files, so it can be run at any time. An automatic schedule is left out at first, because all of these changes are made by us with a command anyway.

## Retrieval

### Why no vector database

Retrieval by embeddings finds texts that are similar in meaning. Most questions here name a thing, or compare numbers. "What fits on an M4?" needs the exact entity and a complete list. "Which food has the most energy?" needs sorting. Embeddings do neither. The dataset is also small: about 1,060 families of items and at most 40 articles. Full-text search over 40 articles with good titles and aliases should find the right one, and the evaluation measures whether it does. If it doesn't, embeddings can be added for `search` alone, without changing the tools.

Putting everything into the context was considered as well. The facts are far too large, and for a chatbot that answers in two seconds, even all articles would be a burden. A short list of article titles in the description of `search` is cheap, and is included.

### Tools for conversational agents

Every round of tool use adds about a second to a spoken answer, so each tool is made to answer in one call. None has side effects.

**`lookup(name)`** returns everything relevant about one item: names, what it is, values, ways to obtain it, what attaches to it and what it attaches to, recipes that make it and recipes that use it. Lists are shortened sensibly ("12 optics, including ..."), and say so.

**`search(question, topic)`** returns one article in full, and the titles of three others. The LLM chooses the topic from the names of all articles (N15). With "unsure", the words of the question decide, and the result says which of them the article doesn't have, so that an article about gas isn't taken for one about food poisoning.

**`rank(kind, by, only)`** returns the top ten of a kind by a value, such as food by energy or backpacks by capacity, optionally only what can be obtained here. Kinds and values are enumerations, so the LLM can't ask for something that doesn't exist.

**`where(what, near)`** answers every question about the map: the nearest loot area of a kind, optionally in one tier, a kind of building, a well, an animal, a vehicle or an event, an item, a tier, or a named place. Each result has distance, compass direction, the nearest named place, and the grid that the game's map shows. The program does the arithmetic, because LLMs get directions wrong. Without `near`, it gives the largest on the whole map, or describes the place. It warns if a result is in permanent gas.

Results are text for an LLM to read, normally below 2,500 characters. Where the effective value differs from the vanilla one, both are given.

### Finding the right name

Names arrive from speech recognition, so they are often misspelled. `lookup` tries these in order and stops at the first that gives a result:

1. The normalized name (lower case, no accents, no punctuation) equals a name, alias or class name.
2. All words of the query occur in a name, in full or as its beginning. This finds "Ada" for *Ada 4x4*, which comparing whole strings does not.
3. Similar spelling, by trigrams and then `difflib`. In a first trial, "glinishka", "radoonin", "mosin nagant" and "tetra cycline" were all resolved correctly in under 5 ms.
4. Similar sound, if the evaluation shows that it is needed.

If several families match equally well, the result lists them with one line each, so that the agent can choose or ask. If nothing matches, it says so and gives the closest names. It never silently returns a doubtful match: the result always begins with the name that was found. Variants of one family are answered together.

Aliases that players use but no file contains ("NVGs", "mozzie", "tetra") are in `aliases.toml`. This is the only file of facts written by hand.

### Implementation

`dayz_tools.py` is a single file that needs only Python's standard library. Both agent programs load a tool file by its path, and have pinned dependencies of their own, so anything else would have to be installed into each of them. Its list `TOOLS` has the functions above. Python's own SQLite has the needed full-text search, including trigrams.

It looks for `dayz.db` beside itself and opens it read-only for each call. Tools run in threads, possibly at the same time, and a connection per call avoids sharing. It also means that **a new dataset takes effect at once**, without restarting an agent, as long as the file is replaced atomically. The database has a format version, and the tools refuse a database that they don't understand, with a message that says what to do.

Below the tools are functions that return data (`get_entry`, `top` and `places_near`). The tools only turn their results into text. The planner will use these functions directly.

### Deployment

`deploy.py` copies `dayz_tools.py` and `dayz.db` to a folder on the computer where an agent runs, and replaces them atomically. The agent's settings name the tool file.

An agent's instructions need two sentences: use these tools for facts about DayZ instead of memory, and say so if they don't have the answer. The exact wording is found in the evaluation.

## Evaluation

About 80 questions, written before the tools, so that they aren't fitted to what the tools can do. They include the owner's, which come from real players, and cover:

- names before and after renaming, and names as speech recognition writes them
- several steps ("how do I get from a burlap sack to an improvised backpack?")
- comparisons and superlatives
- things that differ from vanilla here
- false assumptions ("how do I paint my AK black?", which isn't possible any more)
- things that the dataset can't know ("where is a helicopter crash right now?"), where the right answer is to say so

**Expected answers refer to facts, not numbers,** wherever a fact exists. The question about the energy of an apple names the field, and the number is filled in from the dataset. Otherwise every tuning would break the tests. Some questions are pinned to literal values that somebody has checked in the game, to catch errors of the extractor itself.

There are two tests. The **retrieval test** checks without an LLM that the right tool call returns the needed fact. It runs in the CI of the data repository, as do the checks of the facts. The claims of the articles need a snapshot, so they are only checked during an update. The **answer test** asks the real question in the real prompt format, with Sonnet (D8), with and without the tools, and optionally with a local model. An LLM grades each answer as correct, incomplete, wrong, or declined. Its grading is checked on a sample. It also counts tool calls and tokens.

**Expected results, with the tools:** about 90% correct and 3% wrong for Sonnet, and one tool call is enough in about 80% of the questions. A wrong answer is worse than a declined one, so it has a figure of its own.

These numbers are hypotheses, not thresholds (D7). They aren't derived from any measurement of what players experience. A result in their neighborhood is good enough, and isn't a reason to go on tuning until it matches. A result far from them means that something is seriously wrong, in the data, the tools or the assumptions behind the numbers, and has to be diagnosed.

## Repositories

`dayz-knowledge` (public) has the programs, the documentation and the questions:

```text
src/dayz_knowledge/    fetch, extract, verify, pack, check
dayz_tools.py          what agents load
evaluation/            questions, test programs
docs/                  this plan, WRITING-ARTICLES.md
tests/
settings.toml          where the server and the data are. Not in Git
```

`dayz-knowledge-extract` (private) has everything whose content comes from DayZ or a mod:

```text
facts/                 generated, one file per kind, and the manifest
aliases.toml           names that players use
known.toml             well-known facts and accepted exceptions, for `verify`
questions.toml         questions about the map and hunting, whose answers are values from the game
articles/              articles and notes.toml
build/                 dayz.db. Not in Git
snapshots/             Not in Git
```

Committing the generated facts gives a history of what changed on the server and when, a review of every update as a diff, a way back, and tests against the real data without the game. An old version of the game can't be read again once the server has been updated. Articles are in our own words, but are derived from scripts and quote short passages in their claims, so they are private as well, at least at first. They can be made public later, but the opposite isn't possible.

In this repository, unit tests use small made-up files in the formats of the game, never real ones. The tests against the real data run in the CI of the private repository, which checks out this one.

Python 3.13, standard library only, `ruff`, `unittest`. Nothing needs Windows or DayZ Tools (N1).

Snapshots contain the mods' own files and are never committed. The last three are kept locally.

No player data enters either repository at any point.

## Stages

Each stage ends with a test by the owner.

1. **Facts and `lookup`.** The questions first. Then `fetch`, `extract` for items, recipes and slots, `verify`, `pack`, `lookup` and `rank`, and the change report. The answer test, with and without tools. *Owner's test:* typed questions to an agent.
2. **Articles and `search`.** The list of topics, one article as a sample for its style, then the rest by subagents, the check by others, and states and claims in `verify`. *Owner's test:* read a few on topics that he knows well.
3. **Places.** `places`, `buildings`, `areas`, `spots` and `where`. Built before the rest of the articles, at the owner's request. *Owner's test:* compare some answers with the map in the game.
4. **Live.** One agent first, then the chatbots, with a test in the voice channel. Then one complete `update` after a real change to the server, to prove the cycle.

The functions for the planner are a by-product of stages 1 and 3. Whether they fit is decided when the planner is designed.

## Risks and open points

| Point | How it is handled |
|---|---|
| The game's engine isn't in the sources. Damage, ballistics and some loot behavior are only partly visible | Articles say what is unknown. WOBO's measurements would be the alternative, with permission (D3) |
| How the game merges a loot entry that exists twice | Fails on incomplete entries until it is confirmed (see above) |
| A mod's script changes a mechanic without touching a file that an article names | The list of overridden classes in the report. It can't be complete |
| An LLM may ignore the tools and answer from memory, as Haiku did | Measured by the answer test. Wording of the instructions, and no LLM weaker than Sonnet (D8) |
| Recognition turns a name into another valid name | The result begins with the name found, so a mistake can be heard |
| The server is updated, but nobody runs `update` | `check`, and a line in the procedure. A schedule later, if it happens |
