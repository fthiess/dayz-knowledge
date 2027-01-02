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

## N1: Own readers for the game's formats, no DayZ Tools (2027-01-01)

The plan was to convert text configurations with `CfgConvert`, which needs Windows. None of ours uses a preprocessor, so a parser of about 100 lines is enough. It gave the same result as `CfgConvert` for all 16 files, apart from rounding. A file with preprocessor commands is refused.

## N2: What was found by looking at the output (2027-01-01)

Several mistakes gave plausible results. They are now extraction rules in the plan, with tests: sections spelled with other capitals (all weapons were missing), food values for 100 units instead of the item, recipes that are defined but not registered, several results of one recipe shown as alternatives, slots that suggest attachments which code forbids, and the energy of a whole raw fox, which nobody can eat. Reading whole answers found more than the tests did.

As an independent check, the list of differences from DayZ contains exactly the changes that we have made on the server, and one weight that a mod changes.

## N3: Some attachments and recipes are only partly understood (2027-01-01)

54 active recipes have a condition in code that isn't one of the three usual ones, and 26 decide in code how much is used up. Tools say so. 40 entries, such as all fish, are only known from being mentioned in a script of an action. They count as perhaps obtainable, and `rank` says that. Two recipes of DayZ need items that no longer exist, and are left out (`known.toml`).

## N4: First evaluation (2027-01-01)

60 questions, one run each. Shares of correct and wrong answers; the rest was incomplete or declined:

| | Haiku | Sonnet |
|---|---|---|
| Without tools (59 questions) | 20% and 68% | 47% and 36% |
| With tools, first run (58 questions) | 83% and 9% | 95% and 5% |
| With tools, final version | 95% and 2% | 100% and 0% |

That is better than D7 expected. Half of the answers took less than about 2 seconds, and nearly all needed one round of tools.

The final figures flatter the tools, because the tools were improved with the same questions. In the first run, four expected answers were wrong themselves, and the tools right. Questions by real players are still to come. They are the better test.

## N5: What the owner's questions showed (2027-01-01)

Eleven questions, asked before the tools were improved with them. With Sonnet, seven were answered well, one wrongly, and three not at all. Haiku managed about three. So the results in N4 were too good, as expected there. Three of them need stage 2 and two stage 3. The others showed these gaps, which are closed:

- What repairs what wasn't extracted. It is now given in both directions, because an LLM looks up the kit as often as the damaged thing.
- "Mosin rifle" and "cooked beef" found nothing. General words are now left out if nothing fits, then misspelled words are corrected, and the answer says that nothing is called exactly that.
- "Pants" only gave a list. It now also says what repairs them.
- A recipe now leads to raw materials, if an ingredient isn't loot.

Until there are articles, Haiku searches for one, finds none and gives up, even where `lookup` would have helped, such as for bleeding without a bandage.

Order of the articles: illness and injuries first, then daily needs, our server, getting things, fighting.

## N6: The Northmen wiki isn't used either (2027-01-01)

The owner suggested it as a source. Its `robots.txt` excludes AI crawlers as well, so nothing but that file was read (D3).

## N7: Every article is checked by somebody who didn't write it (2027-01-01)

The first version of the article on gas was written from the scripts, all its claims held, and both LLMs got full marks with it. It would have killed players: it said that the poison fades, which a method further down in the same file prevents for everybody who is seriously ill. The expected answers had the same mistake, because the same author wrote them.

An LLM without that history found it by recomputing everything, and in a second round found that the order of the advice was deadly for an unconscious player, that one bag of blood is often not enough, and that a crafted filter is empty. So each article gets such a check, and a second one after corrections. It covers the expected answers too. The claims only show that a later update hasn't changed what was quoted.

With the final version, Sonnet answered all gas questions correctly in four runs. Haiku once answered an emergency from memory, without using a tool, and wrongly.

## N8: The owner's review of the first article (2027-01-01)

The length is right for a subject as complicated as gas, so the brief now allows up to 900 words there. Two pieces of advice in it looked like a contradiction, because the reason for the different order was missing. The brief now asks for reasons. The owner also proposed a section on tactics, from experience. Checking it against the game confirmed most of it and added details, such as the height of temporary zones and how many infected carry filters. So experience of players is a good source for what to look up, and articles get such a section.

## D8: Only Sonnet is tested (2027-01-01, owner's call)

Haiku isn't capable enough for the agents, so the answer test and the articles don't have to suit it. `--models haiku` still works. Its results in N4, N5 and N7 stay as a record.

## N9: Hunting gets an article of its own (2027-01-01, owner's suggestion)

It covers how to find and track an animal, which weapons to use, how to butcher it, how to cook the meat, and how to store it. That is the order in which a player needs it, so it is better than a part in an article on fishing and farming. It opens the second group, daily needs. Cooking and preserving in general stay a separate article, which it points to.

## N10: What the checks of the first group found (2027-01-01)

Twelve articles on illness and injuries, each written by one agent, checked by a second, corrected by hand, and checked again by a third. All claims held at every step, and still each round found advice that kills: three in the first check of the revised article on gas, several in the others, and about ten more in the second round. So two rounds are necessary, and corrections need a check as well.

Most of them were of four kinds:

- **A symptom with a second cause.** Each article was right about its own subject, and left out that gas causes the same symptoms.
- **A second cause of death,** such as bleeding after the antidote, hunger besides thirst, or cold besides pneumonia.
- **A number for the average case,** such as the pills for a flu that has just begun. A player can't see how far it has come, so the advice has to say when to stop instead.
- **Articles that contradict each other,** because different agents wrote them.

Whether to use the antidote or bandages first on somebody who passed out in gas depends on the seconds that have gone by. In a simulation, bandages first saves more players within about 13 seconds, and nobody after about 16. The article keeps the antidote first as the rule, because asking an agent takes time, and names the exception.

The search counted only how many words matched, so a question about passing out in gas led to the article on low blood. Rare words now count more, and `lookup` names the articles in which a thing is explained.

## N11: The owner's review of the first group (2027-01-01)

The owner found nothing wrong in the twelve articles, and added about 25 remarks. Those about the game were checked against its files. Most were confirmed, and every unknown can causes food poisoning, not only most. New were that ruined shoes make the feet bleed, and that getting out of a car above 8 km/h causes a wound. Two don't hold on our server: at 8 km/h or less, getting out is harmless, and human bodies give no fat. The code does infect human fat, and the first correction said so, until a check showed that no body has any. So a claim can hold for code that never runs. Three lessons are now in the brief: say whether pills are taken together or one after the other, say "nothing helps" instead of a list of what doesn't, and use the name that players use (Kuru).

`search` returns one article per question, which is about 500 to 1,650 tokens. In a prototype, the opening and the three best sections of an article came to half of that, and left out what the question needed in 4 of 47 cases.

## D9: The map comes before the other articles (2027-01-01, owner's call)

The owner asked whether agents know where the tiers and the kinds of loot areas are. They didn't: an entry said "military places, tier 2 and 3", but not where those are. So stage 3 is built before the next group of articles. Hunting (N9) follows, and can now say where animals live.

## N12: How the map is read (2027-01-01)

**Source of the tiers.** The plan had missed it: `areaflags.map`, a binary file without documentation. It holds 32 bits for loot areas and 4 for tiers per cell of about 3 m, in the order of `cfglimitsdefinition.xml`, row by row from the south-west. The order was confirmed by comparing it with buildings: nearly all fire stations, prisons and town buildings stand where their own kind is painted, and with north and south exchanged, hardly any do. `verify` checks a few of them, so a new format can't be read wrongly without notice.

**One tool instead of several.** The plan had `find_near(place, what)`, and named places in `lookup`. `where(what, near)` covers both, so an LLM has one choice fewer to make. It also takes items, so that "where near here do I find this?" needs one call instead of two. For an item, a building has to have the right area, tier and kind of item. Many buildings in a base never hold weapons.

**Groups.** Buildings up to 150 m apart are one result. Single wrecks and sheds count as loot areas too, so what has little room for items is only mentioned if it is closer.

**Gas.** In the first version, the nearest medical loot for one town was in permanent gas, and nothing said so. Every result is now compared with the permanent zones.

**Names.** Place names are compared by sound, with a limit at which none of about 20 names from other maps or other words was taken for a place here. Below it, the tool asks back. In `what`, an item comes before a place that only sounds similar.

**Wells.** Only objects whose script class is a well give water. The terrain file also has old roofed wells without any class, which are decoration. A search of the terrain itself found no working pump that the positions lack.

**What the review found.** Somebody who hadn't written it recomputed some 260 lists and all distances between places from the raw files. The map was read rightly, and the geometry was right. Wrong was what surrounds it: no gas warning on the way to a named place, half of the gas zones left out because they overlap, words for gas that never matched, "military base" taken for a belt, an item's own tiers ignored if the question had one, and lists sorted by the nearest building but showing the distance to the middle. Each has a test now.

**Not known:** whether variants without any loot area appear everywhere or nowhere. `where` leaves them out.

The questions about the map are in the data repository, because their answers are positions from the game (D6).

## N13: Hunting became three articles (2027-01-01)

N9 planned one article. With what the first check added, it would have had well over 1,000 words, and the owner wants short answers. So there are three, by what somebody asks in one situation: wolves and bears that attack, hunting up to skinning, and meat from cooking to storing. Each has about 500 to 700 words.

**What the checks found.** The draft said that three shots kill a bear. Its armor is in the configuration, per zone, and the author had only read its health. The second check found that a whole steak eaten straight from the fire kills, that a frying pan doesn't fit on a campfire, and that the barrel for smoking starts closed. None of these broke a claim. Playing through a situation step by step, with only the text at hand, found more than checking sentence by sentence, so the instructions for checkers should keep that.

**Articles aren't enough.** Asked about cooked wolf meat, the LLM used `lookup`, which called it safe, and didn't search. The extractor now reads which meat can stay infected when it is cooked. So whatever makes an item dangerous belongs in its entry too.

**Not settled by the files:** whether a script takes the damage of a hit from an animal a second time, as it seems. Shots to kill are given as rough numbers, with the advice to be ready to shoot again. Whether a closed door, a fire or a car stops wolves isn't known either, and the article says so.

The questions about hunting are in the data repository, like those about the map.

## N14: The remaining articles (2027-01-01)

Daily needs, our server, getting things and fighting, 20 articles in one batch, because the owner wanted to review them together. Six authors wrote three each, with a shared list of who writes what, so that they don't contradict each other. Each set was then checked twice by others. Two subjects were split off when they got long: code locks, and the lower levels of the bunker.

**What the checks found.** As before, all claims held and every check still found something deadly or expensive. New kinds of mistakes:

- **A condition left out of bold advice:** "bury it", which keeps things for only 14 days, and "you can always get out", which isn't true below the flooded room.
- **An action that the game doesn't offer there:** from the wrong side of a wall, from the bank instead of in the water, on a campfire instead of an oven.
- **A tool or item that exists, but not on our server,** such as the chainsaw.
- **Settings of ours that don't do what was meant.** They are reported to the owner, and the articles describe how it is now.

**Positions in the terrain.** The way out of the bunker was worked out from the models and the terrain of an installed game, which aren't in the snapshot. So no claim protects it, and an update of the map would go unnoticed.

## N15: The agent chooses the article (2027-01-01)

`search` looked for the words of a question. With 12 articles that was right in nearly all cases. With more than 30, it opened the wrong one for about a quarter of 62 questions that it hadn't been tuned for. Comparing whole phrases helped a little. Now `search` has a second argument with the names of all articles, and the LLM chooses. In the same 62 questions, Sonnet opened the right article at once wherever it needed one, except in about five cases, and then mostly corrected itself. The list costs about 150 tokens. It is in the code, because a tool's description can't depend on the database, and the retrieval test compares the two. The word search remains for "unsure".

## N16: Notes on items (2027-01-01)

N13 had shown that agents look up an item and don't search. So `articles/notes.toml`, which the plan had foreseen, now holds what makes an item dangerous, useless or misleading, with claims as in articles. `lookup` shows it first. Claims can also quote parts of the configuration that aren't items, such as ammunition.

`where` also knows the circles in which our settings forbid building.

## N17: Two settings corrected, and doors (2027-01-01)

The owner had the two settings from N14 corrected on the server: one raid saw can now be enough for a lock, and all storage of that mod lasts equally long. After the next `update`, the claims named exactly the articles and notes that had become wrong.

The owner also knows from playing that wolves and infected can't open doors or get through closed ones. The files don't show that. So it stands in the articles without a claim, and it changes the first advice: into a house, and close the door. For bears it isn't known.
