# Writing articles

An article explains one mechanic of DayZ that no single fact expresses, such as an illness. An LLM reads it out to players, often in the middle of a game. This is the brief for whoever writes or checks one, person or LLM. The format is in `docs/PLAN.md`, under Articles, and the files are in `articles/` of the data repository.

## Sources

- **Only the files in a snapshot:** the game's scripts, the configuration, the mission files and our settings. Look at mods too: they can change a class with `modded class`.
- Not wikis or other websites (D3), and not what you know about DayZ. That knowledge is useful for finding the right script, and is often outdated or wrong in detail.
- A description of an item in the game is not a source. The one for charcoal tablets says that they treat poisoning, but in the code they only work against salmonella.
- Whatever a fact already has, such as names, amounts in the world or energy, is written as a reference, never as a number or a name.

## Content

1. **Start with what to do,** in the order in which to do it. Somebody may be dying.
2. Then how to recognize it, how bad it is, how long it takes, what helps and what doesn't.
3. Turn values of the code into what a player notices: seconds and minutes, not units. Work them out from the code, including how often it runs, and check how values are rounded and capped.
4. Say what is commonly believed and wrong, if the code shows that.
5. Say where our server differs.
6. Write 200 to 450 words, in plain sentences that can be spoken. Short lists are fine, tables aren't.
7. What no source supports, but is good advice, goes under the heading "From experience".

Choose the title and aliases as players would ask: symptoms, slang, and what it is confused with.

## Claims

Each number and each statement about causes and cures has a claim. Quote enough of the source that the claim fails when the meaning changes, usually the line with the name of the constant. Run `dayz-knowledge extract` to see whether all hold.

## Checking

Somebody else checks each article against the sources before it is used: a person, or an LLM that hasn't seen how it was written. They recompute every number, and look for what is missing that would put a player in danger.
