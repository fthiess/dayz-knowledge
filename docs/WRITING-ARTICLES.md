# Writing articles

An article explains one mechanic of DayZ that no single fact expresses, such as an illness. An LLM reads it out to players, often in the middle of a game. This is the brief for whoever writes or checks one, person or LLM. The format is in `docs/PLAN.md`, under Articles, and the files are in `articles/` of the data repository.

## Sources

- **Only the files in a snapshot:** the game's scripts, the configuration, the mission files and our settings. Look at mods too: they can change a class with `modded class`.
- Not wikis or other websites (D3), and not what you know about DayZ. That knowledge is useful for finding the right script, and is often outdated or wrong in detail.
- **Read every file that you use to its end,** and look for what overrides or calls a value. The first version of the article on gas said that the poison fades, because of `m_DieOffSpeed = 0.1`. A method further down in the same file sets that to 0 for everybody who is seriously ill. Players would have waited, and died.
- A description of an item in the game is not a source. Nor is an earlier finding: this brief once said that charcoal tablets only work against salmonella, until somebody read `FoodPoisonAgent.c`.
- Whatever a fact already has, such as names, amounts in the world or energy, is written as a reference, never as a number or a name.

## Content

1. **Start with what to do,** in the order in which to do it. Somebody may be dying.
2. Then how to recognize it, how bad it is, how long it takes, what helps and what doesn't.
   **Name what it could be confused with,** and how to tell, before any treatment that takes time. Most deadly mistakes in the first twelve articles were of this kind: gas makes people cough, vomit, bleed and lose blood, so the articles on flu, vomiting, bleeding and low blood have to rule it out first.
3. Turn values of the code into what a player notices: seconds and minutes, not units. Work them out from the code, including how often it runs, and check how values are rounded and capped.
4. Say what is commonly believed and wrong, if the code shows that.
5. Say where our server differs.
6. Write as briefly as the subject allows, in plain sentences that can be spoken: about 200 to 600 words, and up to 900 for something as complicated as gas. Short lists are fine, tables aren't.
7. End with tactics, if there are any: how to avoid the problem, and what to have at hand. Advice from players that no source supports belongs there, under a heading that says "from experience". Check whatever can be checked in it.
8. Give the reason wherever the order of steps matters or changes. Otherwise two right pieces of advice look like a contradiction.
9. For doses, say whether they are taken together or one after the other, and how long to wait in between.
10. If nothing helps, say that, and not a list of what doesn't.
11. If something makes an item dangerous, useless or misleading, write a note in `articles/notes.toml`, which `lookup` shows first. Agents often look up the item and don't search (N13, N16).
12. Bold advice needs its condition in the same sentence: "bury it, but only if you come back within 13 days". It is often all that is read out.
13. Check that the game offers the action in that place, from that side, and with that in the hands, and that the thing exists on our server.
14. About 300 to 700 words. If an article gets longer, split it by what somebody asks in one situation. A new article's name has to go into `Topic` in `dayz_tools.py`.

Choose the title and aliases as players would ask: symptoms, slang, and what it is confused with. If players have a name of their own for it, such as Kuru, use it in the text too.

## Claims

Each number and each statement about causes and cures has a claim. Quote enough of the source that the claim fails when the meaning changes, usually the line with the name of the constant. Run `dayz-knowledge extract` to see whether all hold.

## Checking

Somebody else checks each article against the sources before it is used: a person, or an LLM that hasn't seen how it was written. They don't rely on the claims, which only show that a quoted line exists, and not that it means what the article says. They recompute every number, and look for what is missing that would put a player in danger. They also play through a few situations step by step, with only the text at hand: that is how missing first steps are found, such as a lid that has to be opened (N13).

The same goes for the questions in the evaluation. Whoever writes an article and the expected answer makes the same mistake in both, and the test passes. The check has to cover the expected answers as well.
