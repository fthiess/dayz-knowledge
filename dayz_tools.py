"""Looks up facts about DayZ. For LLM agents (the list TOOLS), and for programs (get_entry, top).

This is one file without dependencies, so that any program can load it. It reads `dayz.db` in the same folder, or
where the environment variable DAYZ_DB says. `dayz-knowledge pack` makes that file. The file is opened for
each call, so a new one takes effect at once.
"""

import difflib
import json
import math
import os
import re
import sqlite3
import unicodedata
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Literal

FORMAT = 2
MOST_NAMES = 12  # in one list
MOST_RECIPES = 8
FEW_USES = 5  # so many recipes that use something are written out
FEW = 2  # so many entries are written out at once, if a name can mean several

Kind = Literal[
    "any", "food", "backpack", "clothing", "container", "weapon", "magazine", "ammunition", "vehicle", "optic"
]
Measure = Literal[
    "energy", "water", "capacity", "insulation", "bullet_protection", "melee_protection", "rounds_per_minute",
    "magazine_rounds", "health_damage", "shock_damage", "speed", "fuel_liters", "seats", "weight", "amount_in_world",
]  # fmt: skip


class DataError(Exception):
    """The database is missing or doesn't suit this file."""


# --- Tools for agents


def lookup(name: str) -> str:
    """Look up one DayZ item, weapon, vehicle or base part: what it is, its values, where to find it, what fits on it
    or what it fits on, how to craft it, what it is used for, and how long it stays on the ground before it despawns.
    Values and loot are those of our own server.

    Args:
        name: The name of one thing, such as "M4", "burlap sack" or "canned peaches". A misspelled name is fine.
    """
    with closing(_open()) as database:
        found, others = _find(database, name)
        if not found:
            hint = f" Similar names: {'; '.join(others)}." if others else ""
            return f'There is no entry for "{name}".{hint} For how something works, use search.'
        entries = [_entry(database, each) for each in found]
        start = (
            ""
            if any(_is_called(entry, name) for entry in entries)
            else f'Nothing is called exactly "{name}". Closest: '
        )
        if len(found) > FEW:
            text = f'"{name}" can be one of these. Look up the one that is meant: {"; ".join(found[:MOST_NAMES])}'
            if len(found) > MOST_NAMES:
                text += f"; and {len(found) - MOST_NAMES} more"
            return f"{text}.{_common_repairs(entries)}"
        if len(found) > 1:
            return f'"{name}" can be any of these {len(found)}.\n\n' + "\n\n".join(map(describe, entries))
        text = start + describe(entries[0]) + _explained(database, found[0])
        return f"{text}\n(Other entries with similar names: {'; '.join(others)})" if others else text


def rank(kind: Kind, by: Measure, lowest: bool = False, only_obtainable: bool = True) -> str:
    """List the DayZ items of one kind with the highest values, such as the food with the most energy, the backpacks
    with the largest capacity or the most common weapons.

    Args:
        kind: Which items to compare. "any" compares all.
        by: The value to compare. Energy, water and capacity are for the whole item. health_damage,
            shock_damage of a weapon are those of its strongest ammunition. amount_in_world is how many the server
            tries to keep as loot.
        lowest: True gives the lowest values instead.
        only_obtainable: False includes items that exist in DayZ, but that can't be found on our server.
    """
    found = top(kind, by, lowest=lowest, only_obtainable=only_obtainable)
    if not found:
        return f"No items of the kind {kind} have a value for {by}."
    lines = [f"{'Lowest' if lowest else 'Highest'} {by.replace('_', ' ')}, {kind}:"]
    for number, row in enumerate(found, 1):
        remarks = [row["detail"]] if row["detail"] else []
        if row["obtainable"] == 2:
            remarks.append("not loot, perhaps caught, grown or made")
        elif not row["obtainable"]:
            remarks.append("not on our server")
        detail = f" ({'; '.join(remarks)})" if remarks else ""
        lines.append(f"{number}. {row['name']}: {_measure(by, row['value'])}{detail}")
    return "\n".join(lines)


def search(question: str) -> str:
    """Find out how something in DayZ works: illness, injuries and how to treat them, dangers, and what to do about
    them. Not for single items: use lookup for those.

    Args:
        question: What you want to know, in a few words, such as "cough after gas zone".
    """
    with closing(_open()) as database:
        rows, missing = _search(database, question)
        if not rows:
            titles = [row["title"] for row in database.execute("SELECT title FROM articles ORDER BY title")]
            return f"There is no article about that. There are articles about: {'; '.join(titles) or 'nothing yet'}."
        first, *others = rows
        gap = f"This is only the closest article. It doesn't mention: {', '.join(missing)}.\n" if missing else ""
        text = f"{gap}{first['title']}\n{first['warning'] + chr(10) if first['warning'] else ''}{first['body']}"
        return f"{text}\n(Other articles: {'; '.join(row['title'] for row in others[:3])})" if others else text


TOOLS: list[Callable] = [lookup, rank, search]


# --- For programs


def get_entry(name: str) -> dict | None:
    """Everything about one thing, or None if the name is unknown or could be several."""
    with closing(_open()) as database:
        found, _ = _find(database, name)
        return _entry(database, found[0]) if len(found) == 1 else None


def all_entries() -> list[dict]:
    """Everything that there is."""
    with closing(_open()) as database:
        return [json.loads(row["data"]) for row in database.execute("SELECT data FROM entries ORDER BY id")]


def top(kind: str, by: str, lowest: bool = False, only_obtainable: bool = True, count: int = 10) -> list[dict]:
    """The items with the highest or lowest values."""
    with closing(_open()) as database:
        rows = database.execute(
            f"""
            SELECT entries.name, value, detail, obtainable FROM measures JOIN entries ON entries.id = entry
            WHERE measure = ? AND (? = 'any' OR measures.kind = ?) AND (obtainable OR NOT ?)
            ORDER BY value {"ASC" if lowest else "DESC"}, entries.name LIMIT ?
            """,
            (by, kind, kind, only_obtainable, count),
        )
        return [dict(row) for row in rows]


# --- The database


def _open() -> sqlite3.Connection:
    file = Path(os.environ.get("DAYZ_DB") or Path(__file__).with_name("dayz.db"))
    if not file.exists():
        raise DataError(f"{file} is missing. `dayz-knowledge pack` makes it.")
    database = sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)
    database.row_factory = sqlite3.Row
    try:
        found = database.execute("SELECT value FROM meta WHERE key = 'format'").fetchone()
    except sqlite3.DatabaseError as error:
        database.close()
        raise DataError(f"{file} isn't a database for this program: {error}") from error
    if not found or found[0] != str(FORMAT):
        database.close()
        raise DataError(f"{file} was made for another version of dayz_tools.py. Update both together.")
    return database


def _entry(database: sqlite3.Connection, name: str) -> dict:
    return json.loads(database.execute("SELECT data FROM entries WHERE name = ?", (name,)).fetchone()[0])


# --- Finding an article

# Words that say nothing about the subject of a question
EMPTY = set(
    (
        "a about after all am an and any are as at be been before but by can could day did do does don each for "
        "from game get go got had has have help how i if in into is it its just keep kind long make many me much "
        "my myself need no not now of off on one or out over self should so some somebody still that the them then "
        "there they this to too until up us use was way we what when where which who why will with without won "
        "would you your "
    ).split()
)


def _search(database: sqlite3.Connection, question: str) -> tuple[list[sqlite3.Row], list[str]]:
    """Articles about the question, the best first, and the words of the question that the best one doesn't have.

    One word in the title or two in the text are enough. The fewer articles have a word, the more it counts: after
    gas, somebody unconscious needs the article about gas, although others say more about being unconscious.
    """
    words = [word for word in dict.fromkeys(re.findall(r"[a-z0-9]+", question.lower())) if word not in EMPTY]
    if not words:
        return [], []
    found: dict[int, sqlite3.Row] = {}
    hits: dict[int, int] = {}
    count = database.execute("SELECT count(*) FROM articles").fetchone()[0]
    scores: dict[int, float] = {}
    words_in: dict[int, set[str]] = {}
    for word in words:
        for column, weight in (("{title aliases}", 2), ("body", 1)):
            query = "SELECT rowid, title, body, warning FROM articles WHERE articles MATCH ?"
            rows = database.execute(query, (f'{column} : "{word}"',)).fetchall()
            for row in rows:
                found[row["rowid"]] = row
                words_in.setdefault(row["rowid"], set()).add(word)
                hits[row["rowid"]] = hits.get(row["rowid"], 0) + weight
                scores[row["rowid"]] = scores.get(row["rowid"], 0) + weight * math.log((count + 1) / len(rows))
    order = sorted((number for number in hits if hits[number] >= 2), key=lambda number: -scores[number])
    missing = [word for word in words if word not in words_in[order[0]]] if order else []
    return [found[number] for number in order], missing


def _explained(database: sqlite3.Connection, name: str) -> str:
    """Which articles say what the thing is good for. An entry only has its values."""
    word = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    found = []
    for row in database.execute("SELECT title, body FROM articles"):
        if times := len(word.findall(row["body"])):
            found.append((f"**{name}:**" not in row["body"], -times, row["title"]))  # one that defines it comes first
    titles = "; ".join(title for *_, title in sorted(found)[:3])
    return f"\nWhat it does and when to use it is in these articles, for search: {titles}." if titles else ""


# --- Finding a name

NUMBERS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10",
}  # fmt: skip
FILLER = {"the", "a", "an", "of", "for", "dayz"}
# Words that say what kind of thing is meant, or in which state it is. Alone, they don't lead to one thing
GENERAL = {
    "rifle", "gun", "weapon", "pistol", "shotgun", "car", "vehicle", "truck", "item", "thing", "food", "gear",
    "my", "some", "cooked", "raw", "baked", "boiled", "dried", "grilled", "fried", "rotten", "damaged", "broken",
    "ruined", "torn", "full", "empty", "new", "old", "small", "big", "large", "black", "blue", "green", "red",
    "white", "yellow", "orange", "brown", "grey", "gray", "tan", "beige", "camo", "pink",
}  # fmt: skip
KIND_FIRST = ("weapon", "vehicle", "food", "backpack")  # what somebody more likely means by a short name
SIMILAR = 0.72  # how alike two spellings have to be


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.replace("ł", "l").replace("Ł", "L").replace("×", "x"))
    plain = "".join(letter for letter in plain if not unicodedata.combining(letter)).lower()
    words = re.findall(r"[a-z0-9]+", re.sub(r"(?<=\d)[.,](?=\d)", "", plain.replace("'", "")))
    words = [NUMBERS.get(word, word) for word in words if word not in FILLER]
    return [word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in words]


def _find(database: sqlite3.Connection, query: str) -> tuple[list[str], list[str]]:
    """The names of the entries that are meant, normally one, and of others that are similar."""
    wanted = _words(query)
    if not wanted:
        return [], []
    names = [
        (row["spelling"], row["entry"], int(row["obtainable"] > 0), int(row["kind"] in KIND_FIRST))
        for row in database.execute(
            "SELECT names.name AS spelling, entries.name AS entry, kind, obtainable "
            "FROM names JOIN entries ON entries.id = names.entry"
        )
    ]
    spellings = [(_words(spelling), *rest) for spelling, *rest in names]
    known: dict[str, int] = {}  # in how many names each word is
    for words, *_ in spellings:
        for word in set(words):
            known[word] = known.get(word, 0) + 1

    def correct(words: list[str]) -> list[str]:
        return [
            word if word in known else (difflib.get_close_matches(word, known, 1, 0.85) or [word])[0] for word in words
        ]

    # "mosin rifle" and "cooked beef" have words that no name has. General words are left out first
    special = [word for word in wanted if word not in GENERAL]
    for words in (wanted, special, correct(special)):
        if words and (found := _with_words(spellings, words))[0]:
            return found
    others = []
    for words in (wanted, special):
        if words:
            found, others = _spelled_like(spellings, words)
            if found:
                return found, others
    # Then those that are in no name, and then the ones that are in most
    while len(special) > 1:
        special.remove(max(special, key=lambda word: (word not in known, known.get(word, 0))))
        if (found := _with_words(spellings, special))[0]:
            return found
    return [], others


def _with_words(spellings: list[tuple], wanted: list[str]) -> tuple[list[str], list[str]]:
    """Entries with a name that has all of these words, or at least their beginnings."""
    joined = "".join(wanted)
    best: dict[str, tuple[float, int, int]] = {}
    for words, entry, obtainable, kind_first in spellings:
        if words and (score := _score(wanted, joined, words, "".join(words))):
            best[entry] = max(best.get(entry, (0.0, 0, 0)), (score, obtainable, kind_first))
    if not best:
        return [], []
    order = sorted(best, key=lambda name: (*(-part for part in best[name]), len(name), name))
    highest = best[order[0]]
    if highest[0] == 1:
        same = [name for name in order if best[name][0] == 1]
        exact = [name for name in same if best[name][1]] or same  # rather what can be obtained
        return exact, [name for name in order if name not in exact][:4]
    close = [name for name in order if best[name][0] >= highest[0] - 0.12 and best[name][1:] == highest[1:]]
    if len(close) <= FEW:
        return close, [name for name in order if name not in close][:4]
    return order, []


def _spelled_like(spellings: list[tuple], wanted: list[str]) -> tuple[list[str], list[str]]:
    """Entries with a name that is spelled nearly like this."""
    joined = "".join(wanted)
    entries: dict[str, set[str]] = {}
    for words, entry, *_ in spellings:
        if words:
            entries.setdefault("".join(words), set()).add(entry)

    def names(alike: list[str]) -> list[str]:
        return list(dict.fromkeys(name for spelling in alike for name in sorted(entries[spelling])))

    alike = difflib.get_close_matches(joined, entries, 6, SIMILAR)
    if not alike:
        return [], names(difflib.get_close_matches(joined, entries, 6, 0.5))[:6]
    first, *rest = (difflib.SequenceMatcher(None, joined, spelling).ratio() for spelling in alike)
    if first - (rest[0] if rest else 0) >= 0.05 and len(entries[alike[0]]) == 1:
        return names(alike)[:1], names(alike)[1:5]
    return names(alike)[:6], []


def _is_called(entry: dict, query: str) -> bool:
    """Whether each word of the query is in one of the names that an entry shows, or in its class."""
    wanted = [word for word in _words(query) if word not in GENERAL] or _words(query)
    names = [entry["name"], *entry.get("dayz_names", []), *entry.get("classes", []), *entry.get("aliases", [])]
    joined = ["".join(_words(name)) for name in names]
    return any(all(word in name for word in wanted) for name in joined)


def _score(wanted: list[str], joined: str, words: list[str], together: str) -> float:
    """1 if it is the name, less if it is a part of it, 0 if it isn't."""
    if joined == together:
        return 1.0
    left, whole = list(words), 0
    for word in wanted:
        match = next((other for other in left if other == word), None) or next(
            (other for other in left if other.startswith(word) and len(word) > 1), None
        )
        if not match:
            break
        left.remove(match)
        whole += match == word
    else:  # a whole word counts for more than the beginning of one: SCAR isn't a scarf
        return 0.1 + 0.3 * whole / len(wanted) + 0.55 * len(joined) / len(together)
    if len(joined) > 1 and together.startswith(joined):
        return 0.1 + 0.55 * len(joined) / len(together)
    return 0.0


# --- Writing an entry for an LLM


def _common_repairs(entries: list[dict]) -> str:
    """What repairs things with a general name, such as pants."""
    groups: dict[tuple[str, ...], list[str]] = {}
    for entry in entries:
        if kits := entry.get("repaired_with"):
            groups.setdefault(tuple(kits), []).append(entry["name"])
    if not groups:
        return ""
    texts = []
    for number, (kits, names) in enumerate(sorted(groups.items(), key=lambda group: -len(group[1]))):
        which = "most of them" if number == 0 and len(groups) > 1 else _list(names, 5) if number else "all of them"
        texts.append(f"{which}: {' or '.join(kits)}")
    return f" What repairs them, unless they are ruined: {'; '.join(texts)}."


def describe(entry: dict) -> str:
    """What `lookup` says about an entry."""
    lines = [_title(entry)]
    if entry.get("description"):
        lines.append(f"The game says: {entry['description']}")
    groups = entry.get("facts", [])
    for group in groups:
        if facts := _facts(group):
            lines.append((f"{_list(group['of'])}: " if len(groups) > 1 else "") + facts)
    if entry["kind"] != "base building":
        lines.append(_how_to_get(entry))
    if entry.get("fits_on"):
        lines.append(f"Fits on: {_list(entry['fits_on'], 60)}.")
    accepts: dict[str, list[str]] = {}
    for slot, names in entry.get("accepts", {}).items():
        label = _slot(slot)
        accepts[label] = list(dict.fromkeys([*accepts.get(label, []), *names]))
    for label, names in accepts.items():
        lines.append(f"Accepts ({label}): {_list(names, 20)}.")
    for adapter, optics in entry.get("adapters", {}).items():
        lines.append(f"The {adapter} is an adapter. With it, these fit too: {_list(optics, 20)}.")
    if entry.get("attachment_rules"):
        lines.append("The game has additional rules for what can be attached here, which aren't listed.")
    if entry.get("used_by"):
        lines.append(f"Used by: {_list(entry['used_by'])}.")
    for part in entry.get("parts", []):
        needed = ", ".join(f"{_amount(amount)} {name}" for name, amount in part["materials"].items()) or "nothing"
        lines.append(f"Building {part['name']} takes: {needed}.")
    if repairs := entry.get("repairs"):
        kinds = [f"{kind} ({len(names)} kinds), such as {_list(names[:4])}" for kind, names in repairs.items()]
        lines.append(f"Repairs, if they aren't ruined: {'; '.join(kinds)}.")
    if kits := entry.get("repaired_with"):
        lines.append(f"Repaired with: {' or '.join(kits)}, unless it is ruined.")
    if lifetime := entry.get("get", {}).get("lifetime"):
        lines.append(f"Lying on the ground untouched, it disappears after {_duration(lifetime)}.")
    lines += [f"Crafting the kit: {_recipe(recipe)}" for recipe in entry.get("kit_made_by", [])[:MOST_RECIPES]]
    made = entry.get("made_by", [])
    for recipe in made[:MOST_RECIPES]:
        lines.append(f"Crafting: {_recipe(recipe)}")
    for material in entry.get("materials", []):
        for recipe in material["recipes"][:2]:
            lines.append(f"Making the {material['name']} for it: {_recipe(recipe)}")
    recipes = [recipe for recipe in entry.get("used_in", []) if not recipe["title"].lower().startswith("repair")]
    made_here = [
        recipe for recipe in recipes if recipe["results"] and not recipe["title"].lower().startswith("dismantle")
    ]
    if len(made_here) <= FEW_USES:
        lines += [f"Used for crafting: {_recipe(recipe)}" for recipe in made_here]
        recipes = [recipe for recipe in recipes if recipe not in made_here]
    used = [_use(recipe) for recipe in recipes]
    if used:
        lines.append(f"Used for: {_list(sorted(dict.fromkeys(used)), 25)}.")
    return "\n".join(lines)


def _title(entry: dict) -> str:
    text = f"{entry['name']} - {entry['kind']}"
    if entry.get("dayz_names"):
        text += f". Without the Real Names mod, DayZ calls it {' or '.join(entry['dayz_names'])}"
    mods = [origin for origin in entry.get("origin", []) if origin != "dayz"]
    if mods:
        text += f". From the mod {' and '.join(mod.replace('_', ' ') for mod in mods)}"
    if entry.get("variants"):
        text += f". Variants: {_list(entry['variants'], 20)}"
    return text + "."


def _facts(group: dict) -> str:
    parts = []
    if "size" in group:
        parts.append(f"takes {group['size'][0]}x{group['size'][1]} slots")
    if "weight" in group:
        parts.append(
            f"weighs {_weight(group['weight'])}" + (" when full" if "food" in group or "liquid" in group else "")
        )
    if "capacity" in group:
        parts.append(f"holds {group['capacity']} slots")
    if group.get("worn"):
        parts.append(f"worn on {group['worn']}, insulation {group.get('insulation', 0):g} of 1")
    for against, values in group.get("protection", {}).items():
        against = {"bullets": "bullets", "melee": "melee hits", "infected": "hits by infected"}[against]
        parts.append(
            f"stops {values['health']:.0%} of the health damage and {values['shock']:.0%} of the shock from {against}"
        )
    food = group.get("food", {})
    if "prepare_first" in food:
        parts.append("can't be eaten or drunk as it is")
    if "stages" in food:
        stages = [
            f"{stage} {_nutrition(values)}{' (can make you ill)' if 'disease' in values else ''}"
            for stage, values in food["stages"].items()
        ]
        parts.append(f"food value of the whole item: {'; '.join(stages)}")
    elif "energy_per_100" in food:
        parts.append(f"food value of the whole item: {_nutrition(food)}")
    if liquid := group.get("liquid"):
        found = f", found with {liquid['found_with']}: {_nutrition(liquid)}" if "found_with" in liquid else ""
        parts.append(f"holds {liquid['holds_ml']:g} ml{found}")
    if weapon := group.get("weapon"):
        if damage := weapon.get("damage"):
            shots = [
                f"{name} ({health:g} health and {shock:g} shock damage)" for name, (health, shock) in damage.items()
            ]
            parts.append(f"fires {_list(shots)}")
        if weapon.get("magazines"):
            parts.append(f"magazines: {_list(weapon['magazines'], 20)}")
        if weapon.get("internal_rounds", 0) > 1:
            parts.append(f"holds {weapon['internal_rounds']} rounds without a magazine")
        rates = [f"{mode} {rate} per minute" for mode, rate in weapon.get("rounds_per_minute", {}).items() if rate]
        if rates:
            parts.append(f"highest rate of fire: {', '.join(rates)}")
    if magazine := group.get("magazine"):
        parts.append(f"holds {magazine['rounds']} rounds of {_list(magazine.get('ammunition', []))}")
    if bullet := group.get("ammunition"):
        parts.append(
            f"damage without armor: {bullet['health_damage']:g} health, {bullet['shock_damage']:g} shock, "
            f"{bullet['blood_damage']:g} blood; speed {bullet['speed']:g} m/s; up to {bullet['per_stack']} in a stack"
        )
        if "projectiles" in bullet:
            parts.append(f"{bullet['projectiles']} projectiles per shot, each with that damage")
    if vehicle := group.get("vehicle"):
        parts.append(f"{vehicle['seats']} seats, {vehicle['fuel_liters']:g} liters of fuel")
    return (
        f"{'; '.join(parts).capitalize() if not parts else parts[0][0].upper() + '; '.join(parts)[1:]}."
        if parts
        else ""
    )


PLACES = {
    "ContaminatedArea": "contaminated areas (gas)", "Medic": "medical buildings", "Military": "military places",
    "Police": "police stations", "Firefighter": "fire stations", "Hunting": "hunting places",
    "Town": "towns", "Village": "villages", "Farm": "farms", "Industrial": "industrial places", "Coast": "coast",
    "Office": "offices", "School": "schools", "Prison": "prison", "Underground": "underground",
    "SeasonalEvent": "seasonal events", "Lunapark": "amusement park", "Special": "special places",
}  # fmt: skip


def _how_to_get(entry: dict) -> str:
    get, parts = entry.get("get", {}), []
    for way in ("loot", "event_loot"):
        if loot := get.get(way):
            places = _list([PLACES.get(place, place) for place in loot["places"]]) or "no particular place"
            if loot["tiers"]:
                places += f", tier {', '.join(tier.removeprefix('Tier') for tier in loot['tiers'])}"
            if way == "event_loot":
                text = "only at events such as helicopter crashes, not in buildings"
            else:
                text = f"loot: {places}"
            if len(entry["classes"]) > 1 and len(loot["variants"]) < len(entry["classes"]):
                text = f"{_list(loot['variants'])}: {text}"
            parts.append(f"{text}; the server tries to keep {loot['amount']} in the world")
    if parts and "vanilla_amount" in get:
        parts[-1] += f", DayZ normally {get['vanilla_amount']}"
    if "events" in get:
        parts.append(f"placed by the event {_list([_split(name) for name in get['events']])}")
    if "animals" in get:
        parts.append(f"skinning: {_list(get['animals'])}")
    if "opened_from" in get:
        parts.append(f"opening {_sources(get['opened_from'])} with a can opener or a blade")
    if "unpacked_from" in get:
        parts.append(f"unpacking {_sources(get['unpacked_from'])}")
    if "comes_with" in get:
        parts.append(f"sometimes found on or in: {_list(get['comes_with'], 8)}")
    if get.get("on_infected"):
        parts.append("sometimes carried by infected")
    if get.get("starting_gear"):
        parts.append("new characters can start with it")
    if entry.get("made_by"):
        parts.append("crafting, see below")
    if not parts and "kit" in entry:
        return f"How to get it: place a {entry['kit']}{', then build the parts below' if entry.get('parts') else ''}."
    if not parts and "mentioned_by" in get:
        actions = _list([_split(re.sub(r"^(Action|YieldItem)", "", name)) for name in get["mentioned_by"]], 5)
        return f"How to get it: it isn't loot and has no recipe. The game's scripts mention it in: {actions}."
    if not parts:
        vanilla = (
            f" In DayZ without our changes, there are {get['vanilla_amount']}." if get.get("vanilla_amount") else ""
        )
        return (
            "How to get it: no way is known on our server. It exists in DayZ, but it isn't in the loot here and has "
            f"no recipe.{vanilla}"
        )
    text = f"How to get it: {'. Also '.join(parts)}."
    if "loot" not in get and "event_loot" not in get and get.get("vanilla_amount"):
        text += f" It isn't loot on our server. DayZ normally has {get['vanilla_amount']}."
    return text


def _sources(found: dict[str, list[str]]) -> str:
    """What something is in, and where that is."""
    texts = []
    for name, places in found.items():
        where = f" (loot: {_list([PLACES.get(place, place) for place in places])})" if places else ""
        texts.append(name + where)
    return _list(texts, 5)


def _recipe(recipe: dict) -> str:
    sides = []
    for ingredient in recipe["ingredients"]:
        names = "almost any item" if ingredient.get("any_item") else _either(ingredient["any_of"])
        uses, least = ingredient.get("uses"), ingredient.get("at_least")
        if uses:
            amount = (
                f"{_amount(max(uses, least or 0))} "
                if (least or 0) <= uses
                else f"{_amount(uses)} (of at least {_amount(least)}) "
            )
            sides.append(amount + names)
        elif ingredient["used_up"]:
            needed = f" (with at least {_amount(least)} units left)" if (least or 0) > 1 else ""
            sides.append((f"1 {names}" if not ingredient.get("any_item") else names) + needed)
        elif uses is None or least is None:
            sides.append(f"an amount of {names} that a setting of the mod determines")
        else:
            needed = f"at least {_amount(least)} " if least else ""
            sides.append(f"{needed}{names}{'' if recipe.get('amounts_in_code') else ' (not used up)'}")
    results = [
        (f"{_amount(result['amount'])} " if (result["amount"] or 0) > 1 else "")
        + _either(result["any_of"])
        + (" (empty)" if result["amount"] == 0 else "")
        for result in recipe["results"]
    ]
    text = f"{' + '.join(sides)} = {' and '.join(results) or 'a result that is not listed'}"
    if recipe.get("requirements"):
        text += f" ({'; '.join(recipe['requirements'])})"
    if recipe.get("amounts_in_code"):
        text += " (the game's code decides how much is used up or made, which isn't listed)"
    if recipe.get("more_conditions"):
        text += " (the game checks a further condition, which isn't listed)"
    return text + "."


def _use(recipe: dict) -> str:
    names = [result["any_of"] for result in recipe["results"]]
    if not names or recipe["title"].lower().startswith("dismantle") or any(len(each) > 3 for each in names):
        return recipe["title"].lower()
    return f"making {' and '.join(map(_either, names))}"


def _nutrition(values: dict) -> str:
    if "energy" not in values:
        return f"{values['energy_per_100']:g} energy, {values['water_per_100']:g} water per 100 units"
    return f"{values['energy']:g} energy, {values['water']:g} water"


def _measure(by: str, value: float) -> str:
    if by == "weight":
        return _weight(value)
    if by.endswith("_protection"):
        return f"{value:.0%} of the health damage"
    unit = {
        "capacity": " slots", "rounds_per_minute": " per minute", "magazine_rounds": " rounds", "speed": " m/s",
        "fuel_liters": " liters", "insulation": " of 1",
    }.get(by, "")  # fmt: skip
    return f"{value:g}{unit}"


def _duration(seconds: float) -> str:
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= 2 * size:
            return f"{seconds / size:.3g} {unit}"
    return f"{seconds:g} seconds"


def _weight(grams: float) -> str:
    return f"{grams / 1000:g} kg" if grams >= 1000 else f"{grams:g} g"


def _amount(value: float | None) -> str:
    return "?" if value is None else f"{value:g}"


def _split(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_", " ", name).lower()


def _slot(name: str) -> str:
    for part in ("buttstock", "handguard", "muzzle", "bayonet", "optics"):
        if part in name.lower():
            return part
    name = re.sub(r"^(?i:weapon|att_|pistol)", "", name) or name
    return _split(re.sub(r"_?\d+(_\d+)*$|(?<=[a-z])[A-D]$", "", name))


def _either(names: list[str]) -> str:
    if len(names) <= 1:
        return names[0] if names else "nothing that is listed"
    shown = names[:MOST_NAMES]
    rest = f", or {len(names) - len(shown)} others" if len(names) > len(shown) else f" or {shown.pop()}"
    return f"{'one of ' if len(names) > 2 else ''}{', '.join(shown)}{rest}"


def _list(names: list[str], most: int = MOST_NAMES) -> str:
    rest = f" and {len(names) - most} more" if len(names) > most else ""
    return f"{', '.join(names[:most])}{rest}"
