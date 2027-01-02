"""Looks up facts about DayZ. For LLM agents (the list TOOLS), and for programs (get_entry, top,
places_near).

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

FORMAT = 4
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

Topic = Literal[
    "unsure",
    "armor-and-weapons",
    "base-building",
    "bleeding",
    "blood-and-transfusions",
    "broken-legs",
    "bunker-lower-levels",
    "code-locks",
    "cold-flu-pneumonia",
    "condition-and-repair",
    "day-night-weather",
    "explosives-and-traps",
    "farming",
    "fire",
    "fishing",
    "food-and-water",
    "gas-zones",
    "health",
    "human-meat",
    "hunting",
    "immune-system",
    "infected",
    "loot",
    "meat",
    "medicines",
    "our-server",
    "raiding",
    "stamina",
    "stomach-illness",
    "storage",
    "unconscious-and-shock",
    "underground-bunker",
    "vehicles",
    "warmth",
    "wolves-and-bears",
    "wound-infection",
]  # the names of the articles. evaluation/retrieval_test.py compares them with the database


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
            if place := _place(_rows(database, "place"), name):
                hint += f" {place['name']} is a place on the map: use where."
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


def search(question: str, topic: Topic) -> str:
    """Find out how something in DayZ works, on our own server too: illness, injuries, dangers, needs, hunting,
    bases and raiding, vehicles, loot, fighting, and what to do in an emergency. Returns one article. Not for single
    items: use lookup for those.

    Args:
        question: What you want to know, in a few words, such as "cough after gas zone".
        topic: The article that fits best. Choose it by what has happened or what the player wants. Charges that
            beep on a gate are in "raiding", crashes, trains and other events in "loot", and restarts, groups and keys
            in "our-server". "unsure" looks for the words of the question instead, which can find the wrong one.
    """
    with closing(_open()) as database:
        rows, missing = _search(database, question)
        chosen = database.execute("SELECT title, body, warning FROM articles WHERE name = ?", (topic,)).fetchone()
        if chosen:
            rows, missing = [chosen, *(row for row in rows if row["title"] != chosen["title"])], []
        if not rows:
            titles = [row["title"] for row in database.execute("SELECT title FROM articles ORDER BY title")]
            return f"There is no article about that. There are articles about: {'; '.join(titles) or 'nothing yet'}."
        first, *others = rows
        gap = f"This is only the closest article. It doesn't mention: {', '.join(missing)}.\n" if missing else ""
        text = f"{gap}{first['title']}\n{first['warning'] + chr(10) if first['warning'] else ''}{first['body']}"
        return f"{text}\n(Other articles: {'; '.join(row['title'] for row in others[:3])})" if others else text


def where(what: str, near: str = "") -> str:
    """Find places on the map, Livonia: the nearest military base, clinic, police station, well or car, where an item
    can be found, where animals live, permanent gas zones, where building isn't allowed, tier areas, or where a named
    place is and what is there. Distances and directions are worked out, so never estimate them yourself.

    Args:
        what: One of these: a kind of loot area (military, police, medical, fire station, industrial, farm, hunting,
            town, village, office, school, prison, coast), optionally with a tier, such as "military tier 3"; a kind
            of building, such as "castle"; "well"; an animal; "car", "truck", "boat", "helicopter crash"; "gas zone";
            "no-build zone"; "tier 2"; an item, such as "M4"; or the name of a place, such as "Topolin".
        near: The place to start from, such as "Nadbor", or coordinates. Empty means the whole map. To get from one
            place to another, give the destination as `what` and the start as `near`.
    """
    with closing(_open()) as database:
        return _where(database, what, near)


TOOLS: list[Callable] = [lookup, rank, search, where]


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


def places_near(what: str, near: str = "", count: int = 5) -> list[dict]:
    """Where something is, the nearest first: each with x and z in meters, and distance and bearing from `near`.
    Without `near`, the largest first. Empty if `what` is unknown, and a ValueError if `near` is."""
    with closing(_open()) as database:
        places = _rows(database, "place")
        start = _start(database, places, near) if near.strip() else None
        if near.strip() and not start:
            raise ValueError(f"There is no place called {near}.")
        target = _target(database, places, what)
        found = _nearest(target, start["position"] if start else None)[:count] if target else []
        zones = [spot for group in _rows(database, "gas") for spot in group["spots"]]
        return [{**record, "gas": _in_gas(zones, record["points"])} for record in found]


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
    Single words mislead, though, so an article also gets points if one of its aliases, which are what players ask,
    is like the question as a whole.
    """
    words = [word for word in dict.fromkeys(re.findall(r"[a-z0-9]+", question.lower())) if word not in EMPTY]
    if not words:
        return [], []
    found: dict[int, sqlite3.Row] = {}
    hits: dict[int, int] = {}
    articles = database.execute("SELECT rowid, title, aliases FROM articles").fetchall()
    scores: dict[int, float] = {}
    words_in: dict[int, set[str]] = {}
    worth: dict[str, float] = {}  # of each word of the question
    for word in words:
        for column, weight in (("{title aliases}", 2), ("body", 1)):
            query = "SELECT rowid, title, body, warning FROM articles WHERE articles MATCH ?"
            rows = database.execute(query, (f'{column} : "{word}"',)).fetchall()
            for row in rows:
                found[row["rowid"]] = row
                words_in.setdefault(row["rowid"], set()).add(word)
                hits[row["rowid"]] = hits.get(row["rowid"], 0) + weight
                rare = math.log((len(articles) + 1) / len(rows))
                scores[row["rowid"]] = scores.get(row["rowid"], 0) + weight * rare
                worth[word] = max(worth.get(word, 0), rare)
    wanted = {_stem(word): worth.get(word, 0) for word in words}
    for row in articles:
        if row["rowid"] in scores:
            alike = max(_alike(wanted, phrase) for phrase in (row["title"], *row["aliases"].split("; ")))
            scores[row["rowid"]] += ALIKE * alike * sum(wanted.values())
    order = sorted((number for number in hits if hits[number] >= 2), key=lambda number: -scores[number])
    missing = [word for word in words if word not in words_in[order[0]]] if order else []
    return [found[number] for number in order], missing


ALIKE = 3.0  # how much a phrase that is like the question counts, compared with single words


def _alike(wanted: dict[str, float], phrase: str) -> float:
    """From 0 to 1: how much of the question is in the phrase, and how much of the phrase in the question."""
    stems = {_stem(word) for word in re.findall(r"[a-z0-9]+", phrase.lower()) if word not in EMPTY}
    common = sum(worth for stem, worth in wanted.items() if stem in stems)
    if not common:
        return 0.0
    of_question = common / sum(wanted.values())
    of_phrase = sum(stem in wanted for stem in stems) / len(stems)
    return 2 * of_question * of_phrase / (of_question + of_phrase)


def _stem(word: str) -> str:
    """Without common endings, so that locked and locking are the same word."""
    for ending in ("ing", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word.removesuffix(ending)
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] else word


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


def _is_spelled_like(entry: dict, query: str) -> bool:
    wanted = "".join(_words(query))
    names = [entry["name"], *entry.get("dayz_names", []), *entry.get("aliases", [])]
    return any(difflib.SequenceMatcher(None, wanted, "".join(_words(name))).ratio() >= SIMILAR for name in names)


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


# --- The map. Positions are meters from the south-west corner: east, then north

NEXT_TO = 150  # meters. Buildings that are closer together than this belong to one site
SMALL = 12  # a site with room for fewer items is only mentioned if there is nothing better
AT = 350  # meters. So close to the middle of a place, something is in it
AROUND = 500  # meters. What belongs to a place, when it is described
COMPASS = (
    "north", "north-northeast", "northeast", "east-northeast", "east", "east-southeast", "southeast",
    "south-southeast", "south", "south-southwest", "southwest", "west-southwest", "west", "west-northwest",
    "northwest", "north-northwest",
)  # fmt: skip
# What players say for the game's loot areas
ZONES = {
    "Military": "military, military base, military camp, army, army base, army camp, base, soldiers",
    "Medic": "medical, medic, medicine, hospital, clinic, doctor, pharmacy, medical center",
    "Police": "police, cops", "Firefighter": "fire station, firefighter, firemen, fire department",
    "Industrial": "industrial, industry, factory", "Farm": "farm, farming, farmland",
    "Hunting": "hunting, hunter, hunting camp", "Town": "town, city", "Village": "village", "Office": "office",
    "School": "school", "Prison": "prison, jail", "Coast": "coast, coastal", "Underground": "underground",
    "Lunapark": "amusement park, lunapark, fair, carnival",
}  # fmt: skip
# What players say for buildings that have another name here
BUILDINGS = {
    "gas station": "fuel station", "petrol station": "fuel station", "filling station": "fuel station",
    "supermarket": "store", "grocery store": "store", "shop": "store", "grocery": "store", "bar": "pub",
    "hunting stand": "deer stand", "train station": "rail station", "railway station": "rail station",
}  # fmt: skip
WELLS = "well, water, pump, water pump, well pump, drinking water, clean water, fountain"
KINDS = {
    "Village": "village", "City": "town", "Camp": "holiday camp", "Hill": "hill", "Local": "named spot",
    "Marine": "lake or water", "Ruin": "ruin",
}  # fmt: skip
NOT_WANTED = {
    "loot", "zone", "area", "place", "near", "nearest", "closest", "building", "spawn", "location", "spot", "where",
    "is", "in", "to", "get", "find", "nearby", "around", "any", "can", "we", "i", "you", "here", "there", "allowed",
}  # fmt: skip


def _rows(database: sqlite3.Connection, kind: str) -> list[dict]:
    return [json.loads(row["data"]) for row in database.execute("SELECT data FROM map WHERE kind = ?", (kind,))]


def _sound(text: str) -> str:
    """Polish names as an English speaker hears them: one letter for what sounds alike."""
    joined = "".join(_words(text))
    for written, heard in (("sch", "s"), ("sh", "s"), ("sz", "s"), ("cz", "c"), ("ch", "h"), ("ck", "k"), ("oo", "u")):
        joined = joined.replace(written, heard)
    joined = joined.translate(str.maketrans("wfjyzq", "vviisk"))
    return re.sub(r"(.)\1+", r"\1", joined)


def _place(places: list[dict], text: str, doubtful: bool = True) -> dict | None:
    """The named place that is meant. Without `doubtful`, only if the name is right."""
    wanted = "".join(_words(text))
    if not wanted:
        return None
    names = {"".join(_words(name)): place for place in places for name in (*place["aliases"], place["name"])}
    if wanted in names:
        return names[wanted]
    parts = [place for name, place in names.items() if len(wanted) > 3 and name.startswith(wanted)]
    if parts and all(place is parts[0] for place in parts):
        return parts[0]
    if not doubtful:
        return None
    sounds = {_sound(name): place for name, place in names.items()}
    close = difflib.get_close_matches(_sound(wanted), sounds, 1, 0.7)
    return sounds[close[0]] if close else None


def _similar_places(places: list[dict], text: str) -> list[str]:
    """Places that somebody could mean, if it isn't clear enough to assume it."""
    sounds = {_sound(name): place["name"] for place in places for name in (*place["aliases"], place["name"])}
    return list(dict.fromkeys(sounds[each] for each in difflib.get_close_matches(_sound(text), sounds, 3, 0.5)))


def _start(database: sqlite3.Connection, places: list[dict], text: str) -> dict | None:
    """Where the player is: a named place, coordinates, or a kind of building of which there is only one."""
    plain = re.sub(r"(?i)\b(map|grid|coordinates?|position|at|x|y|z)\b[:=]?", " ", text)
    if re.fullmatch(r"[\s\d.,;/<>()-]+", plain) and (numbers := re.findall(r"-?\d+(?:\.\d+)?", plain)):
        size = _size(database)
        if len(numbers) == 2 and all(re.fullmatch(r"\d{3}", number) for number in numbers):  # the grid of the map
            x, z = int(numbers[0]) * 100 + 50, size - int(numbers[1]) * 100 - 50
        elif len(numbers) in (2, 3) and max(map(float, numbers)) >= 1000:  # the game writes east, height, north
            x, z = float(numbers[0]), float(numbers[-1])
        else:
            return None
        inside = 0 <= x < size and 0 <= z < size
        return {"name": text.strip(), "position": [x, z], "exact": True} if inside else None
    if place := _place(places, text, doubtful=False):
        return place
    named = [building for building in _rows(database, "building") if _is_one_of(text, [building["label"]])]
    positions = [position for building in named for position in building["positions"]]
    if positions and all(math.dist(positions[0][:2], each[:2]) < AROUND for each in positions):
        return {"name": f"the {named[0]['label']}", "position": positions[0][:2]}
    return _place(places, text)


def _size(database: sqlite3.Connection) -> int:
    """How long the sides of the map are, in meters."""
    return len(_rows(database, "tiers")[0]["rows"]) * 100


def _wanted(text: str) -> list[str]:
    """The words that say what is meant, without "nearest", "zone" and the like."""
    return [word for word in _words(text) if word not in NOT_WANTED]


def _is_one_of(text: str, names: list[str]) -> bool:
    wanted = _wanted(text)
    return bool(wanted) and any(wanted == _wanted(name) for name in names)


def _target(database: sqlite3.Connection, places: list[dict], what: str) -> dict | None:
    """What somebody looks for, with all of its positions.

    `sites` are buildings: [x, z, room for items, label, tiers, whether it is itself of that kind].
    `spots` are [x, z, radius].
    """
    number = re.search(r"\btier\s*(\d|one|two|three|four)\b", what.lower())
    tier = f"Tier{NUMBERS.get(number[1], number[1])}" if number else None
    rest = re.sub(r"\btiers?\b\s*(\d|one|two|three|four)?\b", " ", what, flags=re.IGNORECASE)
    rest = next((name for said, name in BUILDINGS.items() if _is_one_of(rest, [said])), rest)
    words = _wanted(rest)
    if not words:
        return {"kind": "tiers", "title": tier or "tiers", "tier": tier} if re.search("tier", what.lower()) else None
    found = _special_target(database, rest, tier)
    if found or tier and tier[-1] not in _known_tiers(database):
        return found or {"kind": "tiers", "title": tier, "tier": tier}
    buildings = _rows(database, "building")
    if place := _place(places, rest, doubtful=False):
        return {"kind": "place", "title": place["name"], "place": place, "spots": [[*place["position"], 0]]}
    named = [building for building in buildings if set(words) <= set(_words(building["label"]))]
    if named:
        labels = sorted({building["label"] for building in named}, key=len)
        sites = [
            [*position[:2], building["loot"], building["label"], position[3] or building["tiers"], True]
            for building in named
            for position in building["positions"]
            if not tier or tier in (position[3] or building["tiers"])
        ]
        return {"kind": "building", "title": labels[0] if len(labels) == 1 else " ".join(words), "sites": sites}
    return _item_target(database, places, buildings, rest, tier)


def _special_target(database: sqlite3.Connection, rest: str, tier: str | None) -> dict | None:
    """Wells, gas, animals, vehicles, events and loot areas, which players have many words for."""
    if _is_one_of(rest, WELLS.split(", ")):
        wells = [building for building in _rows(database, "building") if building.get("well")]
        spots = [[*position[:2], 0] for building in wells for position in building["positions"]]
        return _in_tier(database, {"kind": "well", "title": "water pump", "spots": spots}, tier)
    for kind in ("gas", "nobuild", "animal", "event"):
        for group in _rows(database, kind):
            if _is_one_of(rest, [group["title"], *group["aliases"]]):
                spots = [[*spot[:-1], 0][:3] for spot in group["spots"]]
                target = {"kind": kind, "title": group["title"], "spots": spots, "at_once": group["at_once"]}
                return _in_tier(database, target, tier)
    for zone, names in ZONES.items():
        if _is_one_of(rest, names.split(", ")):
            rule = {"places": [zone], "tiers": [tier] if tier else [], "categories": []}
            title = PLACES.get(zone, zone).split(" (")[0] + (f", tier {tier[-1]}" if tier else "")
            sites = _matching(_rows(database, "building"), [rule])
            return {"kind": "loot", "title": title, "sites": sites, "tier": tier}
    return None


def _in_tier(database: sqlite3.Connection, target: dict, tier: str | None) -> dict:
    """Only the spots in one tier, if one is wanted."""
    if tier:
        rows = _rows(database, "tiers")[0]["rows"]
        target["spots"] = [spot for spot in target["spots"] if tier[-1] in _tier_at(rows, *spot[:2])]
        target.update(title=f"{target['title']}, tier {tier[-1]}", tier=tier, at_once=None)
    return target


def _item_target(
    database: sqlite3.Connection, places: list[dict], buildings: list[dict], name: str, tier: str | None
) -> dict | None:
    """An item, or else a place whose name is misspelled. What is closer to the spelling counts."""
    found, _ = _find(database, name)
    called = [each for each in found if _is_called(_entry(database, each), name)]
    if not called and (place := _place(places, name)):
        return {"kind": "place", "title": place["name"], "place": place, "spots": [[*place["position"], 0]]}
    if not called:  # only what is spelled alike. What merely shares a word is something else
        found = [each for each in found if _is_spelled_like(_entry(database, each), name)]
    if len(found) > 1:
        return {"kind": "several", "title": name, "names": found}
    if not found:
        return None
    entry = _entry(database, found[0])
    get = entry.get("get", {})
    target = {"kind": "item", "title": entry["name"], "entry": entry, "doubtful": not called}
    if "loot" in get:
        # Some variants have no kind of place. Whether the game puts them anywhere or nowhere isn't known
        rules = [rule for rule in get["loot"]["rules"] if rule["places"]]
        if tier:
            rules = [dict(rule, tiers=[tier]) for rule in rules if not rule["tiers"] or tier in rule["tiers"]]
            target["title"] += f", tier {tier[-1]}"
        return {**target, "sites": _matching(buildings, rules)}
    for group in _rows(database, "event"):
        numbers = {number for number, event in enumerate(group["events"]) if event in get.get("events", ())}
        if numbers:
            spots = [[*spot[:2], 0] for spot in group["spots"] if spot[-1] in numbers]
            return {**target, "kind": "event", "spots": spots, "at_once": None}
    return target


def _matching(buildings: list[dict], rules: list[dict]) -> list[list]:
    """Buildings where something with one of these rules can appear as loot.

    What a building is and what is painted on the map there both count. The game's documentation doesn't say so, but
    tiers and contaminated areas are only painted.
    """
    found = []
    for building in buildings:
        own, categories = set(building["zones"]), set(building["categories"])
        rest = [rule for rule in rules if not rule["categories"] or categories & set(rule["categories"])]
        for x, z, zones, painted in building["positions"] if rest else ():
            tiers = painted or building["tiers"]
            for rule in rest:
                if (not rule["places"] or not own.union(zones).isdisjoint(rule["places"])) and (
                    not rule["tiers"] or not set(tiers).isdisjoint(rule["tiers"])
                ):
                    itself = not own.isdisjoint(rule["places"])
                    found.append([x, z, building["loot"], building["label"], tiers, itself])
                    break
    return found


def _sites(buildings: list[list]) -> list[list[list]]:
    """Buildings that stand close together, as groups."""
    squares: dict[tuple[int, int], list[list]] = {}
    for building in buildings:
        squares.setdefault((building[0] // NEXT_TO, building[1] // NEXT_TO), []).append(building)
    found = []
    while squares:
        square, todo = squares.popitem()
        if len(todo) > 1:
            squares[square] = todo[1:]
        todo, site = todo[:1], []
        while todo:
            building = todo.pop()
            site.append(building)
            east, north = building[0] // NEXT_TO, building[1] // NEXT_TO
            for near in ((east + i, north + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                if near in squares:
                    close = [each for each in squares[near] if math.dist(each[:2], building[:2]) <= NEXT_TO]
                    left = [each for each in squares[near] if math.dist(each[:2], building[:2]) > NEXT_TO]
                    todo += close
                    if left:
                        squares[near] = left
                    else:
                        del squares[near]
        found.append(site)
    return found


def _nearest(target: dict, start: list[float] | None) -> list[dict]:
    """The places of a target as records, the nearest first, or the largest if there is no start.

    `distance` and `bearing` lead to the nearest part, and `to_middle` and `bearing_to_middle` to x and z.
    """
    found = []
    for site in _sites(target.get("sites", [])):
        # A clinic counts, and not the sheds beside it or a roadblock, though medicine can be there too
        core = [each for each in site if each[5] and each[2] > 2] or [each for each in site if each[5]] or site
        middle = [sum(each[axis] for each in core) / len(core) for axis in (0, 1)]
        x, z, *_ = min(core, key=lambda each: math.dist(each[:2], middle))
        kinds: dict[str, int] = {}
        for each in site:  # the same goes for the order in which the buildings are named
            kinds[each[3]] = kinds.get(each[3], 0) + each[2] * (100 if each in core else 1)
        record = {
            "x": x,
            "z": z,
            "points": [each[:2] for each in site],
            "buildings": len(site),
            "room": sum(each[2] for each in site),
            "labels": sorted(kinds, key=lambda label: -kinds[label]),
            "tiers": sorted({tier for each in site for tier in each[4]}),
        }
        if start:
            near = min(core, key=lambda each: math.dist(each[:2], start))
            record.update(distance=math.dist(near[:2], start), bearing=_bearing(start, near))
        found.append(record)
    for x, z, radius in target.get("spots", ()):
        record = {"x": x, "z": z, "radius": radius, "points": [[x, z]]}
        if start:
            far = math.dist((x, z), start)
            reach = radius if target["kind"] == "nobuild" or far <= radius else 0
            reach = radius + 20 if target["kind"] == "gas" else reach
            record.update(distance=max(0.0, far - reach), bearing=_bearing(start, (x, z)))
        found.append(record)
    for record in found if start else ():
        here = (record["x"], record["z"])
        record.update(to_middle=math.dist(here, start), bearing_to_middle=_bearing(start, here))
    return sorted(found, key=lambda each: each["distance"] if start else -each.get("room", 0))


def _bearing(start: list[float] | tuple, end: list[float] | tuple) -> float:
    """In degrees, clockwise from north."""
    return math.degrees(math.atan2(end[0] - start[0], end[1] - start[1])) % 360


def _where(database: sqlite3.Connection, what: str, near: str) -> str:
    places = _rows(database, "place")
    what, near = _sorted_out(database, places, what, near)
    start = _start(database, places, near) if near.strip() else None
    if near.strip() and not start:
        names = " or ".join(_similar_places(places, near))
        hint = (
            f" Ask whether {names} is meant." if names else " All names on it are Polish. Ask for another place nearby."
        )
        return f'There is no place called "{near}" on the map of Livonia.{hint}'
    target = _target(database, places, what)
    if target is None:
        hint = (
            "A place to start from belongs in `near`. If it is an item, use lookup to find its right name. "
            "For how something works, use search."
        )
        return f'There is nothing on the map for "{what}". {hint}'
    if target["kind"] == "several":
        return f'"{what}" can be one of these. Ask for one of them: {_list(target["names"])}.'
    head = f'"{what}" is taken as {target["title"]}. ' if target.get("doubtful") else ""
    if start and not start.get("exact") and not _same_name(start, near):
        head += f'"{near}" is taken as {start["name"]}. '
    if target["kind"] == "place":
        if not _same_name(target["place"], what):
            head += f'"{what}" is taken as {target["title"]}. '
        if start and start["position"] != target["place"]["position"]:
            return "\n".join([head + _way(target["place"], start), *_gas_around(database, target["place"]["position"])])
        return head + _describe_place(database, places, target["place"])
    if target["kind"] == "tiers" or target.get("tier") and target["tier"][-1] not in _known_tiers(database):
        return head + _describe_tiers(database, places, target["tier"], start)
    found = _nearest(target, start["position"] if start else None)
    zones = [spot for group in _rows(database, "gas") for spot in group["spots"]]
    for record in found:
        record["gas"] = _in_gas(zones, record["points"])
    if not found:
        if target["kind"] == "item" and "loot" in target["entry"].get("get", {}) and ", tier " in target["title"]:
            return f"{head}There is no {target['title']}. {_how_to_get(target['entry'])}"
        if target["kind"] == "item":
            ways = _how_to_get(target["entry"]).replace("crafting, see below", "crafting: lookup has the recipe")
            return f"{head}{target['title']} isn't loot in a certain kind of place. {ways}"
        return f"{head}Nothing on this map fits: {target['title']}."
    return head + _say_found(database, places, target, found, start)


def _sorted_out(database: sqlite3.Connection, places: list[dict], what: str, near: str) -> tuple[str, str]:
    """`what` and `near`, also if both are in `what`, or if they are exchanged."""
    if not near.strip():
        for match in re.finditer(r"(?i)\s(?:in|near|nearest to|closest to|at|around|from|by)\s", what):
            start = re.sub(r"(?i)^the\s", "", what[match.end() :])
            if _place(places, start, doubtful=False) or re.fullmatch(r"\d{3} \d{3}", start):
                return what[: match.start()], start
    elif _place(places, what, doubtful=False) and not _place(places, near, doubtful=False):
        labels = [building["label"] for building in _rows(database, "building")]
        if _special_target(database, near, None) or _is_one_of(near, [*labels, *BUILDINGS]):
            return near, what
    return what, near


def _same_name(place: dict, text: str) -> bool:
    return "".join(_words(text)) in {"".join(_words(name)) for name in (place["name"], *place.get("aliases", ()))}


def _in_gas(zones: list[list], points: list[list]) -> str:
    """Whether permanent gas covers "all", "some" or none of the points. It reaches a little beyond its radius."""
    covered = [any(math.dist(zone[:2], point[:2]) <= zone[2] + 20 for zone in zones) for point in points]
    return "all" if all(covered) else "some" if any(covered) else ""


def _say_found(
    database: sqlite3.Connection, places: list[dict], target: dict, found: list[dict], start: dict | None
) -> str:
    kind, title = target["kind"], target["title"]
    size = _size(database)
    lines, notes, shown = [], [], []
    danger = {
        "": "",
        "some": ". WARNING: permanent gas covers part of it, deadly without a gas mask",
        "all": ". WARNING: it is inside permanent gas, deadly without a gas mask",
    }
    if "sites" in target:
        good = [site for site in found if site["room"] >= SMALL]
        small = [site for site in found if site["room"] < SMALL]
        if kind == "building" or not good:
            good, small = found, []
        shown = good[:5]
        for site in shown:
            tiers = [tier.removeprefix("Tier") for tier in site["tiers"] if tier.startswith("Tier")]
            count = f"{site['buildings']} building{'s' if site['buildings'] > 1 else ''} ({_list(site['labels'], 4)})"
            facts = [
                count,
                f"tier {' and '.join(tiers)}" if tiers else "no tier",
                f"room for up to {site['room']} items",
            ]
            gas = danger[site["gas"]]
            lines.append(f"{_position(places, site, start, size)}: {', '.join(facts)}{gas}")
        if start and small and small[0]["distance"] < (shown[0]["distance"] if shown else math.inf):
            spot = _position(places, small[0], start, size)
            gas = danger[small[0]["gas"]]
            notes.append(f"Closer, but with little room for loot: {small[0]['labels'][0]}, {spot}{gas}.")
        if start and shown and kind != "building":  # a big base is worth a longer way
            around = max(3000, 2 * shown[-1]["distance"])
            bigger = [site for site in good[5:] if site["distance"] <= around]
            best = max(bigger, key=lambda site: (not site["gas"], site["room"]), default=None)
            if best and best["room"] > max(site["room"] for site in shown):
                spot = _position(places, best, start, size)
                notes.append(
                    f"Farther, but larger: {spot}, {best['buildings']} buildings, "
                    f"room for up to {best['room']} items{danger[best['gas']]}."
                )
        if len(good) > len(shown):
            notes.append(f"There are {len(good) - len(shown)} more on the map.")
    else:
        for spot in found:  # circles that overlap are one place for a player
            if kind in ("animal", "event") and any(
                math.dist((spot["x"], spot["z"]), (each["x"], each["z"])) < 400 for each in shown
            ):
                continue
            shown.append(spot)
        most = len(shown) if kind == "gas" or kind == "nobuild" and not start else 5
        for spot in shown[:most]:
            gas = danger["" if kind == "gas" else spot["gas"]]
            if kind == "gas":
                gas = f": gas {spot['radius'] + 20:.0f} m in every direction from there"
            if kind == "nobuild":
                gas = f": {spot['radius']:.0f} m in every direction from there"
            lines.append(_position(places, spot, start, size) + gas)
        if len(shown) > most and start:
            notes.append(f"There are {len(shown) - most} more on the map.")
    if kind == "item":
        first = f"{title} can be found as loot here"
        ways = _how_to_get(target["entry"])
        notes.append(ways.replace("crafting, see below", "crafting: lookup has the recipe"))
        notes.append("Loot is random, so nothing says whether one is there now.")
    elif kind == "well":
        first = "Pumps with clean water"
        notes.append("Only these pumps work. The old roofed wells in villages are decoration.")
    elif kind == "animal":
        first = f"Areas where {title} can appear"
        notes.append("They move, so not every area has some at any moment.")
    elif kind == "event":
        first = f"Possible spots for: {title}"
        if target["at_once"]:
            notes.append(
                f"The server uses at most about {target['at_once']} of {len(target['spots'])} spots at a time."
            )
        notes.append("Nothing here says which are used now.")
    elif kind == "nobuild":
        first = "Circles in which building isn't allowed"
        if start:
            inside = bool(shown) and shown[0]["distance"] == 0
            notes.append(f"So at {start['name']} building is {'NOT allowed' if inside else 'allowed'}.")
            notes.append("The first distance is where the circle begins.")
        notes.append("Inside, nobody can place kits, tents, storage or flags. Fireplaces and traps are fine.")
    elif kind == "gas":
        first = "Permanent gas zones, which partly overlap"
        if start:
            notes.append("The first distance is where the gas begins.")
        notes.append("Temporary ones appear elsewhere as well, and nothing here says where one is now.")
    else:
        first = title[0].upper() + title[1:]
    if start:
        order = f", the nearest to {start['name']} first. Distances are in a straight line"
    else:
        order = ", the largest first" if "sites" in target else "" if kind in ("gas", "nobuild") else ", some of them"
        if not start and "sites" not in target and kind not in ("gas", "nobuild"):
            notes.append(f"There are {len(shown)} on the map. Ask with a place to get the nearest.")
    return "\n".join([f"{first}{order}:", *(f"{n}. {line}" for n, line in enumerate(lines, 1)), *notes])


def _far(meters: float) -> str:
    return f"{round(meters / 10) * 10} m" if meters < 950 else f"{meters / 1000:.1f} km"


def _direction(degrees: float) -> str:
    return COMPASS[round(degrees / 22.5) % 16]


def _position(places: list[dict], spot: dict, start: dict | None, size: int) -> str:
    """Where a spot is: from the start, by the nearest named place, and on the grid that the game's map shows."""
    parts = []
    here = (spot["x"], spot["z"])
    if start:
        first = "right there" if spot["distance"] < 30 else _course(spot["distance"], spot["bearing"])
        if spot["to_middle"] - spot["distance"] > 100:
            first += f", its middle {_course(spot['to_middle'], spot['bearing_to_middle'])}"
        parts.append(first)
    place = min(places, key=lambda each: math.dist(each["position"], here)) if places else None
    if place and not (start and place["name"] == start["name"]):
        far = math.dist(place["position"], here)
        bearing = _bearing(place["position"], here)
        parts.append(f"at {place['name']}" if far <= AT else f"{_far(far)} {_direction(bearing)} of {place['name']}")
    parts.append(f"map {_grid(here, size)}")
    return ", ".join(parts)


def _course(meters: float, degrees: float) -> str:
    return f"{_far(meters)} {_direction(degrees)} ({degrees:.0f}°)"


def _grid(here: tuple[float, float] | list[float], size: int) -> str:
    """As the game's map writes it: hundreds of meters from the west and from the north."""
    return f"{int(here[0] // 100):03} {int((size - here[1]) // 100):03}"


def _region(here: tuple[float, float] | list[float], size: int) -> str:
    column = ("west", "", "east")[min(2, int(here[0] * 3 // size))]
    row = ("south", "", "north")[min(2, int(here[1] * 3 // size))]
    return f"the {row}{column} of the map" if row or column else "the middle of the map"


def _way(place: dict, start: dict) -> str:
    here, there = start["position"], place["position"]
    course = _course(math.dist(here, there), _bearing(here, there))
    return f"{place['name']} is {course} of {start['name']}, in a straight line."


def _tier_at(rows: list[str], x: float, z: float, around: int = 0) -> dict[str, int]:
    """How many squares of 100 m around a position are in each tier."""
    found: dict[str, int] = {}
    for row in range(int(z // 100) - around, int(z // 100) + around + 1):
        for column in range(int(x // 100) - around, int(x // 100) + around + 1):
            if 0 <= row < len(rows) and 0 <= column < len(rows[row]) and rows[row][column] != "0":
                found[rows[row][column]] = found.get(rows[row][column], 0) + 1
    return dict(sorted(found.items(), key=lambda each: -each[1]))


def _say_tier(found: dict[str, int]) -> str:
    first, *others = found or ["none"]
    return f"tier {first}" + (f", partly {' and '.join(others)}" if others else "")


def _gas_around(database: sqlite3.Connection, here: list[float]) -> list[str]:
    zones = [spot for group in _rows(database, "gas") for spot in group["spots"]]
    nearest = min((math.dist(zone[:2], here) - zone[2] - 20 for zone in zones), default=math.inf)
    if nearest >= AROUND:
        return []
    where_it_is = "covers the middle of it" if nearest <= 0 else f"begins {_far(nearest)} from its middle"
    return [f"WARNING: permanent gas {where_it_is}, deadly without a gas mask."]


def _describe_place(database: sqlite3.Connection, places: list[dict], place: dict) -> str:
    x, z = place["position"]
    size, rows = _size(database), _rows(database, "tiers")[0]["rows"]
    kind = f" ({KINDS.get(place['kind'], place['kind'].lower())})" if place["kind"] else ""
    lines = [f"{place['name']}{kind} is in {_region((x, z), size)}, map {_grid((x, z), size)}."]
    others = sorted(
        (each for each in places if each["position"] != [x, z]), key=lambda each: math.dist(each["position"], (x, z))
    )
    ways = []
    for other in others[:4]:
        east, north = other["position"][0] - x, other["position"][1] - z
        ways.append(
            f"{other['name']} {_far(math.hypot(east, north))} {_direction(math.degrees(math.atan2(east, north)) % 360)}"
        )
    lines.append(f"From there: {'; '.join(ways)}.")
    lines.append(f"Loot tier: {_say_tier(_tier_at(rows, x, z, 3))}.")
    zones: dict[str, int] = {}
    labels: dict[str, int] = {}
    wells = 0
    for building in _rows(database, "building"):
        near = [each for each in building["positions"] if math.dist(each[:2], (x, z)) <= AROUND]
        for each in near:
            for zone in {*building["zones"], *each[2]}:
                zones[zone] = zones.get(zone, 0) + 1
        if near:
            labels[building["label"]] = labels.get(building["label"], 0) + len(near)
            wells += len(near) if building.get("well") else 0
    order = sorted(zones.keys() - {"Coast", "Special", "SeasonalEvent"}, key=lambda zone: (-zones[zone], zone))
    counts = "; ".join(f"{PLACES.get(zone, zone)} {zones[zone]}" for zone in order) or "none"
    lines.append(f"Buildings with loot within {AROUND} m, by loot area (one can count for several): {counts}.")
    special = [label for label in labels if re.search(SPECIAL, label)]
    if special:
        lines.append(f"Among them: {', '.join(f'{labels[label]} {label}' for label in special)}.")
    lines.append(f"Water pumps within {AROUND} m: {wells or 'none'}.")
    lines += _gas_around(database, [x, z])
    circles = [spot for group in _rows(database, "nobuild") for spot in group["spots"]]
    if circles:
        away = min(math.dist(circle[:2], (x, z)) - circle[2] for circle in circles)
        allowed = "isn't allowed in its middle" if away <= 0 else "is allowed in its middle"
        edge = f"; a no-build zone begins {_far(away)} away" if 0 < away < 1000 else ""
        lines.append(f"Building {allowed}{edge}.")
    return "\n".join(lines)


SPECIAL = (
    "clinic|station|barracks|hospital|castle|prison|store|pub$|church|medical|tower|sawmill|plant|works|mine$|bunker"
    "|airfield|underground|school|headquarters|ferris"
)


def _known_tiers(database: sqlite3.Connection) -> list[str]:
    return sorted({square for row in _rows(database, "tiers")[0]["rows"] for square in row} - {"0"})


def _describe_tiers(database: sqlite3.Connection, places: list[dict], tier: str | None, start: dict | None) -> str:
    size, rows = _size(database), _rows(database, "tiers")[0]["rows"]
    known = _known_tiers(database)
    if tier and tier[-1] not in known:
        return f"This map has no tier {tier[-1]}, only {', '.join(known)}."
    lines = []
    if start:
        x, z = start["position"]
        lines.append(f"{start['name']} is in {_say_tier(_tier_at(rows, x, z, 3))}.")
    for number in [tier[-1]] if tier else known:
        squares = [
            (c * 100 + 50, r * 100 + 50) for r, row in enumerate(rows) for c, each in enumerate(row) if each == number
        ]
        middle = [sum(each[axis] for each in squares) / len(squares) for axis in (0, 1)]
        share = len(squares) / sum(map(len, rows))
        names = [
            place["name"]
            for place in places
            if place["kind"] and next(iter(_tier_at(rows, *place["position"], 3)), "") == number
        ]
        text = f"Tier {number} is {share:.0%} of the map, around {_region(middle, size)}. "
        text += f"Places in it: {', '.join(names) or 'none'}."
        if start:
            x, z = start["position"]
            near = min(squares, key=lambda each: math.dist(each, (x, z)))
            far = math.dist(near, (x, z))
            if far > 150:
                bearing = math.degrees(math.atan2(near[0] - x, near[1] - z)) % 360
                text += f" From {start['name']}, it begins {_far(far)} {_direction(bearing)}."
        lines.append(text)
    return "\n".join(lines)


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
    lines += [f"Important: {note}" for note in entry.get("notes", [])]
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
        stages = [f"{stage} {_nutrition(values)}{_illness(stage, values)}" for stage, values in food["stages"].items()]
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
    "Town": "towns", "Village": "villages", "Farm": "farms", "Industrial": "industrial places",
    "Coast": "areas with coastal loot (Livonia has no sea)",
    "Office": "offices", "School": "schools", "Prison": "prison", "Underground": "underground",
    "SeasonalEvent": "seasonal events", "Lunapark": "amusement park", "Special": "special places",
}  # fmt: skip


COOKED = ("baked", "boiled", "dried")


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


def _illness(stage: str, values: dict) -> str:
    if "disease" not in values:
        return ""
    return " (can make you ill even though it is cooked)" if stage in COOKED else " (can make you ill)"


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
