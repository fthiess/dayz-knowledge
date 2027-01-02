"""Builds dayz.db, the file that agents' tools read, from the facts.

Items that differ only in color are one entry there, a family, because nobody asks about 18 car covers one by one.
Everything that an answer needs is worked out here, in both directions: what fits on a weapon and what an
optic fits on, what an item is made of and what it is used for. The tools only find entries and write them out.
"""

import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from .articles import Article
from .extract import ways_to_get
from .store import Facts

FORMAT = 4  # dayz_tools.py refuses a file with another number

# Slots for carrying, cooking and storing things. They say nothing about what belongs together
GENERAL_SLOT = re.compile(
    r"^(shoulder|melee|bow$|directcooking|smoking|ingredient|trap_bait|material_|weaponboxshoulder|lefthand|magazine\d*$"
    r"|(headgear|mask|eyewear|body|vest|back|gloves|hips|legs|feet|armband)\d*$"  # racks that store clothes
    r"|lights$|birchbark|cookingequipment|cookingbase|cookingtripod|firewood|longwoodenstick|stones|rags$|woodensticks?$)",
    re.IGNORECASE,
)
SAME = (
    "kind", "size", "weight", "capacity", "worn", "insulation", "protection", "food", "liquid", "weapon",
    "magazine", "ammunition", "vehicle",
)  # fmt: skip


def pack(
    facts: Facts,
    known: dict,
    aliases: dict,
    manifest: dict,
    file: Path,
    articles: Iterable[tuple[Article, str, dict]] = (),
    place_aliases: dict | None = None,
    notes: Iterable[tuple[Article, str, dict]] = (),
) -> None:
    """Write the database. It replaces the old one only when it is complete.

    `articles` has each article with its text, in which the facts are filled in, and its state.
    """
    entries = build_entries(facts, known, aliases)
    add_notes(entries, notes)
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_suffix(".new")
    new.unlink(missing_ok=True)
    database = sqlite3.connect(new)
    try:
        with database:
            database.executescript(
                """
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
                CREATE TABLE entries (id INTEGER PRIMARY KEY, name TEXT, kind TEXT, obtainable INTEGER, data TEXT);
                CREATE TABLE names (name TEXT, entry INTEGER, source TEXT);
                CREATE TABLE measures (kind TEXT, measure TEXT, entry INTEGER, value REAL, detail TEXT);
                CREATE VIRTUAL TABLE articles USING fts5
                    (title, aliases, body, warning UNINDEXED, name UNINDEXED, tokenize = 'porter');
                CREATE TABLE map (kind TEXT, data TEXT);
                CREATE INDEX by_measure ON measures (measure, kind, value);
                """
            )
            meta = {"format": FORMAT, "manifest": json.dumps(manifest, sort_keys=True)}
            database.executemany("INSERT INTO meta VALUES (?, ?)", [(key, str(value)) for key, value in meta.items()])
            for number, entry in enumerate(entries, 1):
                names, measures = entry.pop("names"), entry.pop("measures", {})
                row = (
                    number,
                    entry["name"],
                    entry["kind"],
                    entry["obtainable"],
                    json.dumps(entry, ensure_ascii=False),
                )
                database.execute("INSERT INTO entries VALUES (?, ?, ?, ?, ?)", row)
                database.executemany(
                    "INSERT INTO names VALUES (?, ?, ?)",
                    [(name, number, source) for name, source in names.items()],
                )
                database.executemany(
                    "INSERT INTO measures VALUES (?, ?, ?, ?, ?)",
                    [(entry["kind"], measure, number, *value) for measure, value in measures.items()],
                )
            rows = build_map(facts, place_aliases or {})
            database.executemany(
                "INSERT INTO map VALUES (?, ?)", [(kind, json.dumps(data, ensure_ascii=False)) for kind, data in rows]
            )
            for article, body, state in articles:
                wrong = (
                    f"Since an update of the game, this may be wrong: {'; '.join(state['wrong'])}."
                    if "wrong" in state
                    else ""
                )
                row = (article.title, "; ".join(article.aliases), body, wrong, article.name)
                database.execute("INSERT INTO articles VALUES (?, ?, ?, ?, ?)", row)
    finally:
        database.close()
    new.replace(file)


def add_notes(entries: list[dict], notes: Iterable[tuple[Article, str, dict]]) -> None:
    """What an entry has to say besides its values, such as that something explodes when it is touched."""
    by_class = {name: entry for entry in entries for name in entry.get("classes", ())}
    for note, text, state in notes:
        if missing := [name for name in note.aliases if name not in by_class]:
            raise ValueError(f"notes.toml: there is no item {', '.join(missing)}")
        if "wrong" in state:
            text = f"{text} (Since an update of the game, this may be wrong.)"
        for entry in {id(by_class[name]): by_class[name] for name in note.aliases}.values():
            entry.setdefault("notes", []).append(text)


def base_name(name: str) -> str:
    """The name without the color, which the mod Real Names adds in parentheses."""
    return re.sub(r"\s*\([^()]*\)$", "", name) or name


def _variant(name: str) -> str:
    match = re.search(r"\(([^()]*)\)$", name)
    return match[1] if match else ""


def build_entries(facts: Facts, known: dict, aliases: dict) -> list[dict]:
    items = facts["items"]
    impossible = set(known.get("recipes_without_items", []))
    recipes = [recipe for name, recipe in facts["recipes"].items() if name not in impossible]
    families: dict[str, list[dict]] = defaultdict(list)
    for item in items.values():
        families[base_name(item["name"])].append(item)
    family_of = {item["id"]: name for name, members in families.items() for item in members}
    links = _Links(items, recipes, family_of)
    aliased: dict[str, list[str]] = defaultdict(list)
    for alias, target in aliases.items():
        if target not in family_of:
            raise ValueError(f"aliases.toml: there is no item {target}")
        aliased[family_of[target]].append(alias)
    entries = [_family(name, families[name], links, aliased[name]) for name in sorted(families)]
    _add_kits(entries, family_of, links)
    return entries + _building(facts, entries, family_of)


class _Links:
    """What belongs together, by family."""

    def __init__(self, items: dict[str, dict], recipes: list[dict], family_of: dict[str, str]):
        self.family_of = family_of
        self.amount: dict[str, int] = defaultdict(int)  # to list common things first
        self.places: dict[str, list[str]] = defaultdict(list)
        self.weapons = {family_of[item["id"]] for item in items.values() if item["kind"] == "weapon"}
        for item in items.values():
            self.amount[family_of[item["id"]]] += item.get("loot", {}).get("amount", 0)
            places = self.places[family_of[item["id"]]]
            places += [place for place in item.get("loot", {}).get("places", ()) if place not in places]
        by_slot: dict[str, set[str]] = defaultdict(set)
        hosts: dict[str, set[str]] = defaultdict(set)
        for item in items.values():
            for slot in item.get("slots", ()):
                if not GENERAL_SLOT.match(slot):
                    by_slot[slot.lower()].add(family_of[item["id"]])
            for slot in item.get("attachments", ()):
                if not GENERAL_SLOT.match(slot):
                    hosts[slot.lower()].add(family_of[item["id"]])
        self.by_slot, self.hosts = by_slot, hosts
        # What an action gives, such as sticks from a bush. That is easier than any recipe for it
        self.by_hand = {family_of[item["id"]] for item in items.values() if "mentioned_by" in item}
        self.only_fits: dict[str, set[str]] = defaultdict(set)
        for item in items.values():
            if "only_fits" in item:
                self.only_fits[family_of[item["id"]]] |= set(self.families(item["only_fits"]))
        self.carried: dict[str, set[str]] = defaultdict(set)  # what optics and mounts accept themselves
        for item in items.values():
            for slot in item.get("attachments", ()) if item["kind"] == "optic" else ():
                if re.search("optic|mount|rail", slot, re.IGNORECASE):
                    self.carried[family_of[item["id"]]] |= by_slot.get(slot.lower(), set())
        self.damage = {
            name: [item["ammunition"]["health_damage"], item["ammunition"]["shock_damage"]]
            for name, item in items.items()
            if "ammunition" in item
        }
        self.used_by: dict[str, set[str]] = defaultdict(set)
        for item in items.values():
            for part in ("weapon", "magazine"):
                for key in ("ammunition", "magazines"):
                    for name in item.get(part, {}).get(key, ()):
                        if name in family_of:
                            self.used_by[family_of[name]].add(family_of[item["id"]])
        self.made_by: dict[str, list[dict]] = defaultdict(list)
        self.used_in: dict[str, list[dict]] = defaultdict(list)
        for recipe in recipes:
            short = self._recipe(recipe)
            for result in short["results"]:
                for name in result["any_of"]:
                    self.made_by[name].append(short)
            for name in {name for ingredient in short["ingredients"] for name in ingredient["any_of"]}:
                self.used_in[name].append(short)

        self.obtainable = self._obtainable(items, recipes)
        # What a kit repairs, by kind, with what can be obtained and is common first
        repaired: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for item in items.values():
            for kit in item.get("repaired_with", ()):
                if self.obtainable.get(family_of[item["id"]]):
                    repaired[family_of[kit]][item["kind"]].add(family_of[item["id"]])
        self.kit_repairs = {
            kit: {kind: self.ordered(names) for kind, names in sorted(kinds.items(), key=lambda each: -len(each[1]))}
            for kit, kinds in repaired.items()
        }

    def _obtainable(self, items: dict[str, dict], recipes: list[dict]) -> dict[str, int]:
        """1 for what can be obtained, and 2 for what perhaps can, because a script mentions it, such as all fish."""
        found = {self.family_of[item["id"]]: 1 for item in items.values() if ways_to_get(item)}
        makes = [self._recipe(recipe) for recipe in recipes]
        for level in (1, 2):
            if level == 2:
                for item in items.values():
                    if "mentioned_by" in item:
                        found.setdefault(self.family_of[item["id"]], 2)
            while True:
                more = {
                    name
                    for recipe in makes
                    if all(
                        side.get("any_item") or any(name in found for name in side["any_of"])
                        for side in recipe["ingredients"]
                    )
                    for result in recipe["results"]
                    for name in result["any_of"]
                    if name not in found
                }
                if not more:
                    break
                found.update(dict.fromkeys(more, level))
        return found

    def repairs(self, members: list[dict]) -> list[str]:
        """The kits that repair all of these, in the order that the game gives."""
        kits = [list(dict.fromkeys(self.family_of[kit] for kit in item.get("repaired_with", ()))) for item in members]
        return [kit for kit in kits[0] if all(kit in others for others in kits)] if kits else []

    def materials(self, name: str) -> list[dict]:
        """How to make the ingredients that aren't loot, step by step, so that one answer leads to raw materials."""
        found, seen, todo = [], {name}, [name]
        while todo:
            for recipe in self.made_by.get(todo.pop(0), ()):
                if recipe["title"].lower().startswith(("dismantle", "break down")):
                    continue
                for side in recipe["ingredients"]:
                    wanted = side["any_of"][0] if len(side["any_of"]) == 1 else None
                    if wanted is None or wanted in seen or self.amount[wanted] or wanted in self.by_hand:
                        continue
                    seen.add(wanted)
                    # What is got by breaking something else down is no way to make it
                    ways = [
                        other
                        for other in self.made_by.get(wanted, ())
                        if [wanted] in [result["any_of"] for result in other["results"]]
                        and not other["title"].lower().startswith(("dismantle", "break down"))
                    ]
                    if ways:
                        found.append({"name": wanted, "recipes": ways})
                        todo.append(wanted)
        return found

    def fits(self, attachment: str, host: str) -> bool:
        """Whether a rule in the game's code allows what the slots suggest."""
        return attachment not in self.only_fits or host in self.only_fits[attachment]

    def _recipe(self, recipe: dict) -> dict:
        found = {
            "title": recipe["title"],
            "ingredients": [
                {**ingredient, "any_of": self.families(ingredient["any_of"])} for ingredient in recipe["ingredients"]
            ],
            "results": [{**result, "any_of": self.families(result["any_of"])} for result in recipe["results"]],
        }
        if recipe.get("possible_results"):  # named by the code that makes it, so one of them is the result
            found["results"] = [{"any_of": self.families(recipe["possible_results"]), "amount": None}]
        for key in ("requirements", "more_conditions", "amounts_in_code"):
            if key in recipe:
                found[key] = recipe[key]
        return found

    def families(self, names) -> list[str]:
        return self.ordered({self.family_of[name] for name in names if name in self.family_of})

    def ordered(self, names) -> list[str]:
        """Common things first, because long lists are cut off."""
        return sorted(names, key=lambda name: (-self.amount[name], name))


def _family(name: str, members: list[dict], links: _Links, aliases: list[str]) -> dict:
    members = sorted(members, key=lambda item: item["id"])
    entry: dict = {"name": name, "kind": _common_kind(members)}
    variants = [variant for item in members if (variant := _variant(item["name"]))]
    if variants:
        entry["variants"] = sorted(set(variants))
    before = sorted({base_name(item["vanilla"]["name"]) for item in members if "name" in item.get("vanilla", {})})
    entry["dayz_names"] = [other for other in before if other and other != name]
    entry["classes"] = [item["id"] for item in members]
    entry["aliases"] = aliases
    entry["origin"] = sorted({item["origin"] for item in members})
    entry["description"] = next((item["description"] for item in members if item["description"]), "")
    entry["facts"] = _grouped(members)
    entry["get"] = _ways(members, links)
    entry["made_by"] = links.made_by.get(name, [])
    entry["used_in"] = links.used_in.get(name, [])
    entry["obtainable"] = links.obtainable.get(name, 0)
    possible = [item for item in members if ways_to_get(item)] or members
    slots = {slot.lower() for item in possible for slot in item.get("slots", ())}
    if entry["kind"] not in ("weapon", "clothing", "backpack", "magazine", "ammunition"):
        fitting = links.ordered({host for slot in slots for host in links.hosts.get(slot, ())} - {name})
        fitting = [host for host in fitting if links.fits(name, host)]
        entry["fits_on"] = sorted(fitting, key=lambda host: host not in links.weapons)
    accepted, adapters = {}, {}
    for slot in dict.fromkeys(slot for item in possible for slot in item.get("attachments", ())):
        fitting = links.ordered(links.by_slot.get(slot.lower(), set()) - {name})
        if fitting := [other for other in fitting if links.fits(other, name)]:
            accepted[slot] = fitting
            if "optics" in slot.lower():
                for adapter in fitting:
                    if "Mount" not in adapter:  # some sights have a place for a smaller one on top
                        continue
                    if optics := links.ordered(links.carried.get(adapter, set()) - {adapter, name} - set(fitting)):
                        adapters[adapter] = optics
    entry["accepts"] = accepted
    entry["adapters"] = adapters  # mounts that make other optics fit
    entry["used_by"] = links.ordered(links.used_by.get(name, ()))
    entry["repaired_with"] = links.repairs(possible)
    entry["repairs"] = links.kit_repairs.get(name, {})
    entry["materials"] = links.materials(name)
    if any("attachment_rules" in item for item in members):
        entry["attachment_rules"] = True
    for group in entry["facts"]:
        if "weapon" in group:
            # Loading aids for several cartridges are in this list too. They have no damage of their own
            fired = [name for name in group["weapon"].get("ammunition", ()) if name in links.damage]
            damage = {links.family_of[name]: links.damage[name] for name in fired}
            group["weapon"] = {**group["weapon"], "damage": damage}
    for part in ("weapon", "magazine"):
        for key in ("ammunition", "magazines"):
            for group in entry["facts"]:
                if key in group.get(part, {}):
                    group[part] = {**group[part], key: links.families(group[part][key])}
    entry["names"] = _search_names(name, members, entry, aliases)
    entry["measures"] = _measures(members, entry, links)
    return {key: value for key, value in entry.items() if value not in ([], {}, "", None) or key == "obtainable"}


def _add_kits(entries: list[dict], family_of: dict[str, str], links: _Links) -> None:
    """Things that are placed with a kit, such as a fence. Their classes have the same name, apart from "Kit"."""
    by_class = {name.lower().replace("_", ""): family for name, family in family_of.items()}
    for entry in entries:
        for name in entry["classes"]:
            kit = by_class.get(f"{name.lower().replace('_', '')}kit")
            if kit and kit != entry["name"]:
                entry["kit"] = kit
                entry["kit_made_by"] = links.made_by.get(kit, [])
                entry["obtainable"] = max(entry["obtainable"], links.obtainable.get(kit, 0))


def _common_kind(members: list[dict]) -> str:
    """A closed can is an item, and an open one is food. Together they are food."""
    kinds = [item["kind"] for item in members]
    special = [kind for kind in kinds if kind != "item"]
    return max(sorted(set(special or kinds)), key=(special or kinds).count)


def _label(item: dict, members: list[dict]) -> str:
    """What to call one variant: its color, or its class if the variants have no such names."""
    if variant := _variant(item["name"]):
        return variant
    return "the plain one" if any(_variant(other["name"]) for other in members) else item["id"]


def _grouped(members: list[dict]) -> list[dict]:
    """Facts that are the same for all variants once, and otherwise per group of variants."""
    groups: dict[str, dict] = {}
    for item in members:
        facts = {key: item[key] for key in SAME if key in item}
        group = groups.setdefault(json.dumps(facts, sort_keys=True), {**facts, "of": []})
        group["of"].append(_label(item, members))
    return list(groups.values())


def _ways(members: list[dict], links: _Links) -> dict:
    found: dict = {}
    # What only appears at events is kept apart. Otherwise the places of one variant would seem to be those of all
    for way, at_events in (("loot", False), ("event_loot", True)):
        loot = [item for item in members if "loot" in item and ("only_at_events" in item["loot"]) == at_events]
        if loot:
            found[way] = {
                "amount": sum(item["loot"]["amount"] for item in loot),
                "places": sorted({place for item in loot for place in item["loot"]["places"]}),
                "tiers": sorted({tier for item in loot for tier in item["loot"]["tiers"]}),
                "variants": sorted({_label(item, members) for item in loot}),
            }
            rules = [{key: item["loot"].get(key, []) for key in ("places", "tiers", "categories")} for item in loot]
            found[way]["rules"] = [rule for number, rule in enumerate(rules) if rule not in rules[:number]]
    if any("loot" in item.get("vanilla", {}) for item in members):
        before = [
            item["vanilla"]["loot"] if "loot" in item.get("vanilla", {}) else item.get("loot")
            for item in members
            if item["origin"] == "dayz"  # DayZ itself doesn't have those of mods
        ]
        found["vanilla_amount"] = sum(entry["amount"] for entry in before if entry)
    for way in ("events", "animals", "mentioned_by"):
        if names := sorted({name for item in members for name in item.get(way, ())}):
            found[way] = names
    for way in ("opened_from", "unpacked_from"):
        if names := links.families(name for item in members for name in item.get(way, ())):
            found[way] = {name: links.places[name] for name in names}
    hosts = [item["comes_with"] for item in members if "comes_with" in item]
    if names := links.families(name for host in hosts for name in host.get("items", ())):
        found["comes_with"] = names
    if any(host.get("infected") for host in hosts):
        found["on_infected"] = True
    if any("starting_gear" in item for item in members):
        found["starting_gear"] = True
    lifetimes = {item["lifetime"] for item in members if item.get("lifetime")}
    if len(lifetimes) == 1:
        found["lifetime"] = lifetimes.pop()
    return found


def _search_names(name: str, members: list[dict], entry: dict, aliases: list[str]) -> dict[str, str]:
    """Every name that leads here, and what kind of name it is. The best source wins."""
    found = {alias: "alias" for alias in aliases}
    found.setdefault(name, "name")
    for other in entry.get("dayz_names", ()):
        found.setdefault(other, "DayZ's name")
    # Some families have hundreds of classes that nobody can get, such as covers for cars of other mods
    possible = [item for item in members if ways_to_get(item)] or members
    for item in possible:
        found.setdefault(item["name"], "name")
        found.setdefault(re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_", " ", item["id"]), "class")
        found.setdefault(item["id"], "class")
    return found


def _measures(members: list[dict], entry: dict, links: _Links) -> dict[str, tuple[float, str]]:
    """Values to sort by, each with a remark."""
    found: dict[str, tuple[float, str]] = {}

    def offer(measure: str, value: float | None, detail: str = "") -> None:
        if value and (measure not in found or value > found[measure][0]):
            found[measure] = (value, detail)

    for item in members:
        offer("weight", item.get("weight"))
        offer("capacity", item.get("capacity"))
        offer("insulation", item.get("insulation"))
        protection = item.get("protection", {})
        for against in ("bullets", "melee"):
            offer(
                f"{'bullet' if against == 'bullets' else against}_protection",
                protection.get(against, {}).get("health"),
            )
        food = item.get("food", {})
        stages = {} if "prepare_first" in food else food.get("stages") or {"": food}
        for stage, values in stages.items():
            if stage not in ("burned", "rotten"):
                detail = f"{stage}, can make you ill" if "disease" in values else stage
                for measure in ("energy", "water"):
                    offer(measure, values.get(measure), detail)
        offer("water", item.get("liquid", {}).get("water"), item.get("liquid", {}).get("found_with", ""))
        offer(
            "rounds_per_minute",
            max([0, *(rate or 0 for rate in item.get("weapon", {}).get("rounds_per_minute", {}).values())]),
        )
        offer("magazine_rounds", item.get("magazine", {}).get("rounds"))
        for measure in ("health_damage", "shock_damage", "speed"):
            offer(measure, item.get("ammunition", {}).get(measure))
        for name in item.get("weapon", {}).get("ammunition", ()):
            for measure, value in zip(("health_damage", "shock_damage"), links.damage.get(name, ()), strict=False):
                offer(measure, value, f"with {links.family_of[name]}")
        for measure in ("fuel_liters", "seats"):
            offer(measure, item.get("vehicle", {}).get(measure))
    offer("amount_in_world", sum(entry["get"].get(way, {}).get("amount", 0) for way in ("loot", "event_loot")))
    return found


def _building(facts: Facts, entries: list[dict], family_of: dict[str, str]) -> list[dict]:
    """Parts of a fence are listed with the fence. RaG's walls and floors have no such entry, so each gets one."""
    by_name = {entry["name"]: entry for entry in entries}
    found = []
    for part in facts["building"].values():
        # -1 stands for one piece, such as a coil of wire
        materials = {family_of.get(item, item): abs(amount) for item, amount in part["materials"].items()}
        if part["structure"] in by_name:
            short = {"name": part["name"], "materials": materials}
            by_name[part["structure"]].setdefault("parts", []).append(short)
            continue
        if kit := by_name.get(f"{part['name']} Kit"):  # who asks about the kit usually needs this too
            kit.setdefault("parts", []).append({"name": f"the {part['name'].lower()} itself", "materials": materials})
        name = f"{part['name']} ({part['structure']})"
        found.append(
            {
                "name": name,
                "kind": "base building",
                "origin": [part["origin"]],
                "obtainable": 1,
                "parts": [{"name": part["name"], "materials": materials}],
                "names": {part["name"]: "name", name: "name", f"RaG {part['name']}": "name"},
                "measures": {},
            }
        )
    return found


# --- The map

ANIMALS = {
    "Deer": "red deer", "RoeDeer": "roe deer", "Hen": "chicken", "Cow": "cow", "WildBoar": "wild boar", "Hare": "hare",
}  # fmt: skip
OTHER_NAMES = {
    "red deer": ["deer", "stag"], "chicken": ["hen", "rooster"], "wild boar": ["boar"],
    "hare": ["rabbit", "bunny", "bunnies"], "cow": ["cattle", "bull"], "sheep": ["ram"],
    "wolf": ["wolves", "wolf pack"], "fox": ["foxes"],
}  # fmt: skip
# Events by what their names contain: what to call them, and what else players call them
EVENTS = (
    ("HeliCrash", "helicopter crash", ["heli crash", "crashed helicopter", "crash site", "helicopter"]),
    ("MilitaryConvoy", "military convoy", ["convoy"]),
    ("PoliceSituation", "police checkpoint", ["police situation", "police cars"]),
    ("Train", "train wreck", ["train"]),
    ("ContaminatedArea", "temporary gas zone", ["temporary gas", "gas strike"]),
    ("Planks", "pile of planks", ["planks", "wooden planks"]),
    ("Truck", "truck", ["lorry"]),
    ("Motorbike", "motorcycle", ["motorbike", "bike"]),
    ("Boat", "boat", []),
    ("Vehicle", "car", ["vehicle"]),
)
# Parts of the names of buildings that say nothing to a player
NOT_IN_LABELS = re.compile(
    r"^(land|misc|mil|enoch|dam|village|city|build|building|base|main|side|old|yellow|white|blue|red|green|brown|grey"
    r"|black|orange|wine|lightblue|mrust|wgreen|smooth|brick|metal|wood|big|small|medium|half|double|left|right|large"
    r"|spawn|nolc|aban|closed|aoh|bo|mo|moh|storage|tisy|[a-z]|tc)$"
)
LABELS = {
    "health care": "clinic", "house pub": "pub", "workshop fuel station": "fuel station",
    "guardhouse": "guard house", "wreck": "car wreck", "wreck caravan": "caravan", "wreck ikarus": "bus wreck",
    "roadblock table": "roadblock", "roadblock wooden crate": "roadblock", "atc": "air traffic control",
    "slum house": "shack", "ruin house": "ruined house", "ruin church": "ruined church", "toilet dry": "outhouse",
    "table market": "market table", "castle bergfrit": "castle tower", "sawmill illuminanttower": "sawmill",
    "airfield hq": "headquarters", "underground ammo": "underground ammunition store",
    "underground hospital": "underground hospital",
}  # fmt: skip


def building_label(name: str) -> str:
    """What a player would call a building, from the name of its class, such as Land_City_RedTower_2."""
    parts = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_|\d+", " ", name).lower().split()
    words = [part for part in parts if not NOT_IN_LABELS.match(part)]
    if words[:1] == ["wreck"] and not {"caravan", "ikarus", "mining"} & set(words):
        words = ["fire", "truck", "wreck"] if "firetruck" in words else ["wreck"]
    label = " ".join(words) or " ".join(parts)
    return LABELS.get(label, label)


def build_map(facts: Facts, aliases: dict) -> list[tuple[str, dict]]:
    """Rows for the table `map`. The tools work out distances and groups of buildings themselves."""
    places, buildings = facts.get("places", {}), facts.get("buildings", {})
    found: list[tuple[str, dict]] = []
    others: dict[str, list[str]] = defaultdict(list)
    for alias, target in aliases.items():
        if target in places:
            others[target].append(alias)
        elif target in buildings:  # a place without a name on the map, such as an airfield
            others[target].append(alias)
        else:
            raise ValueError(f"aliases.toml: there is no place or building {target}")
    for place in places.values():
        record = {key: place[key] for key in ("name", "kind", "position")}
        found.append(("place", {**record, "aliases": [place["id"].replace("_", " "), *others[place["id"]]]}))
    for target in others.keys() - places.keys():
        name, *more = others[target]
        position = buildings[target]["positions"][0][:2]
        found.append(("place", {"name": name, "kind": "", "position": position, "aliases": more}))
    for building in buildings.values():
        kept = ("zones", "tiers", "categories", "loot", "positions", "well")
        label = building_label(building["id"])
        found.append(("building", {"label": label, **{key: building[key] for key in kept if key in building}}))
    if areas := facts.get("areas"):
        found.append(("tiers", {"rows": [areas[name]["tiers"] for name in sorted(areas)]}))
    grouped: dict[tuple[str, str], dict] = {}
    for spot in facts.get("spots", {}).values():
        if spot["kind"] == "event":
            title, more = next(((title, more) for part, title, more in EVENTS if part in spot["name"]), (None, []))
            if title is None:
                title = spot["name"]
        elif spot["kind"] == "animal":
            title = ANIMALS.get(spot["name"], spot["name"].lower())
            more = OTHER_NAMES.get(title, [])
        elif spot["kind"] == "nobuild":
            title, more = (
                "no-build zone",
                ["no build", "build", "build base", "building forbidden", "can I build", "building allowed"],
            )
        else:
            title, more = (
                "permanent gas zone",
                ["gas", "toxic", "toxic gas", "contaminated", "contamination", "poison gas", "permanent gas"],
            )
        # All kinds of cars are one group here. Each spot keeps the name of its event, for questions about one of them
        group = grouped.setdefault(
            (spot["kind"], title), {"title": title, "aliases": more, "spots": [], "at_once": 0, "events": []}
        )
        number = len(group["events"])
        group["events"].append(spot["name"])
        group["spots"] += [[*place, number] for place in spot["spots"]]
        group["at_once"] += spot.get("usual", 0) if not spot.get("most") else max(spot["most"], spot["usual"])
    return [*found, *((kind, group) for (kind, _), group in grouped.items())]
