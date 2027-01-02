"""Turns a snapshot into facts: one record per item, recipe and building part. places.py adds those on the map."""

import csv
import io
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath

from .configs import SECTIONS, Config, View, ancestors, load_order, read_config
from .loot import Loot, read_loot, starting_gear
from .places import read_places
from .scripts import (
    Scripts,
    active_recipes,
    attachment_rules,
    can_be_eaten,
    mentioned_items,
    opened_items,
    recipe,
    stays_infected,
)

GAME = ("addons", "dta", "sakhal", "nasdara")
STAGES = ("raw", "baked", "boiled", "dried", "burned", "rotten")
# Where clothing is worn, by the slot's name in lower case
WORN = {
    "headgear": "head", "mask": "face", "eyewear": "eyes", "body": "torso", "vest": "vest", "back": "back",
    "gloves": "hands", "hips": "belt", "legs": "legs", "feet": "feet", "armband": "arm",
}  # fmt: skip
# Classes that are in the configuration, but that no player can hold or use as an item
NOT_ITEMS = re.compile(
    r"^(static_|staticobj_|testobject|land_|wreck_|contaminatedarea|gardenplot|plant_|(fe)?male\w*head|head$|heads?_)"
    r"|(_preview|_hologram|_placing|hologram)$"
)
PARENTS = {"inventory_base", "defaultweapon", "defaultmagazine", "car", "boat", "motorbike"}
# Values of an item that are compared with DayZ without mods and without our settings
COMPARED = (
    "name", "size", "weight", "capacity", "loot", "lifetime", "food", "liquid", "ammunition", "weapon", "magazine",
)  # fmt: skip


@dataclass
class Sources:
    """A snapshot, read into the forms that the rest works with."""

    config: Config
    texts: dict[str, str]
    scripts: Scripts
    loot: Loot
    starting: set[str]
    settings: dict[str, object]  # of the mods, by file name

    def text(self, value: object) -> str:
        """The English text for a name such as `$STR_AKM0`, or "" if there is none."""
        if not isinstance(value, str):
            return ""
        if value[:1] in "$#":
            value = self.texts.get(value.lstrip("$#").lower(), "")
        return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", value)).strip()


def read_sources(files: dict[str, bytes], with_mods: bool = True) -> Sources:
    """`with_mods=False` gives DayZ alone, without mods and without our settings."""
    mods = json.loads(files["report.json"])["mods"] if with_mods else []
    folders = {folder: number for number, folder in enumerate((*GAME, *mods))}
    wanted = [name for name in files if name.split("/")[0] in folders]
    wanted.sort(key=lambda name: (folders[name.split("/")[0]], name.lower()))

    configs, origins, texts, scripts = [], [], {}, Scripts()
    for name in wanted:
        file = PurePosixPath(name.lower())
        if file.name == "config.bin" or (
            # DayZ prefers the binary version, if an archive has both
            file.name == "config.cpp" and name[: -len("cpp")] + "bin" not in files
        ):
            configs.append(read_config(files[name]))
            folder = name.split("/")[0]
            origins.append("" if folder in GAME else folder.lstrip("@"))
        elif file.name == "stringtable.csv":
            texts.update(_texts(files[name]))
        elif file.suffix == ".c":
            scripts.add(files[name].decode("utf-8", "replace"), name)
    config = Config()
    for number in load_order(configs):
        config.add(configs[number], origins[number])

    loot = read_loot(lambda name: files[f"mission/{name}"])
    settings: dict[str, object] = {}
    starting: set[str] = set()
    if with_mods:
        for name in files:
            if name.startswith("config/profiles/"):
                settings[PurePosixPath(name).stem] = json.loads(files[name].decode("utf-8-sig"))
        starting = starting_gear(json.loads(files["config/loadout.json"])) if "config/loadout.json" in files else set()
    else:
        loot.types = loot.vanilla_types
    for content in settings.values():
        for key, value in content.items() if isinstance(content, dict) else ():
            value = {"true": True, "false": False}.get(value, value) if isinstance(value, str) else value
            scripts.settings[key.lower()] = value
    return Sources(config, texts, scripts, loot, starting, settings)


def _texts(data: bytes) -> dict[str, str]:
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"), newline=""))
    header = [column.strip().lower() for column in next(rows, [])]
    english = header.index("english") if "english" in header else 1
    found = {}
    for row in rows:
        if len(row) > 1:
            found[row[0].strip().lower()] = (row[english] if len(row) > english else "") or row[1]
    return found


# --- Items


def item_names(sources: Sources) -> list[str]:
    """Every class that is an item, as the configuration spells it."""
    found = {}
    for name in sources.config.names(*SECTIONS):
        view = sources.config.item(name)
        if NOT_ITEMS.search(name) or not view or not PARENTS & set(ancestors(view)):
            continue
        listed = name in sources.loot.types
        if (view.value("scope") == 2 and sources.text(view.value("displayname"))) or listed:
            found[view.node.name.lower()] = view.node.name
    return [found[name] for name in sorted(found)]


def items(sources: Sources) -> dict[str, dict]:
    names = item_names(sources)
    obtainable = _obtainable(sources)
    opened_from: dict[str, list[str]] = {}
    for closed, opened in opened_items(sources.scripts).items():
        if view := sources.config.item(closed):
            opened_from.setdefault(opened.lower(), []).append(view.node.name)
    animals = _animals(sources)
    boxes = _boxes(sources, names)
    only_on, special = attachment_rules(sources.scripts)
    mentioned = mentioned_items(sources.scripts)
    kits = _repair_kits(sources, names)
    found = {}
    for name in names:
        view = sources.config.item(name)
        record = {"id": name, **_item(sources, view)}
        key = name.lower()
        entry = sources.loot.types.get(key)
        if entry:
            record["lifetime"] = entry["lifetime"]
            if entry["amount"] > 0:
                kept = ("amount", "minimum", "places", "tiers", "only_at_events", "categories")
                record["loot"] = {field: entry[field] for field in kept if field in entry}
        ways = {
            "events": sorted(sources.loot.events.get(key, ())),
            "comes_with": _hosts(sources, key, obtainable),
            "opened_from": sorted(opened_from.get(key, ())),
            "unpacked_from": sorted(boxes.get(key, ())),
            "animals": sorted(animals.get(key, ())),
        }
        record.update({way: value for way, value in ways.items() if value})
        if "inventory" in record.get("comes_with", {}):
            record["comes_with"].pop("inventory")
        if key in sources.starting:
            record["starting_gear"] = True
        if not ways_to_get(record) and key in mentioned:
            record["mentioned_by"] = sorted(mentioned[key])
        types = view.value("repairablewithkits")
        if repaired := [kit for kind in (types if isinstance(types, list) else ()) for kit in kits.get(kind, ())]:
            record["repaired_with"] = list(dict.fromkeys(repaired))
        for above in ancestors(view):
            if above in only_on:
                hosts = {host.lower() for host in only_on[above]}
                record["only_fits"] = [other for other in names if hosts & set(ancestors(sources.config.item(other)))]
                break
        if record["kind"] == "food" and not can_be_eaten(sources.scripts, ancestors(view)):
            record.setdefault("food", {})["prepare_first"] = True
        if key in special:
            record["attachment_rules"] = True
        found[name] = record
    return found


def ways_to_get(record: dict) -> list[str]:
    ways = ("loot", "events", "comes_with", "opened_from", "unpacked_from", "animals", "starting_gear")
    return [way for way in ways if way in record]


def _item(sources: Sources, view: View) -> dict:
    above = ancestors(view)
    slots = _names(view.value("inventoryslot"))
    record: dict = {
        "kind": _kind(view, above, slots),
        "name": sources.text(view.value("displayname")),
        "origin": view.node.origin or "dayz",
        "description": sources.text(view.value("descriptionshort")),
    }
    size = view.value("itemsize")
    if isinstance(size, list) and len(size) == 2 and record["kind"] != "vehicle":
        record["size"] = size
    most = _number(view.value("varquantitymax"))
    weight = _number(view.value("weight")) + _number(view.value("weightperquantityunit")) * most
    if weight > 0 and record["kind"] != "vehicle":
        record["weight"] = round(weight)
    cargo = view.value("itemscargosize") or view.deep("cargo", "itemscargosize")
    if isinstance(cargo, list) and len(cargo) == 2 and min(cargo) > 0:
        record["capacity"] = cargo[0] * cargo[1]
    if slots:
        record["slots"] = slots
    if attachments := _names(view.value("attachments")):
        record["attachments"] = attachments
    worn = [WORN[slot.lower()] for slot in slots if slot.lower() in WORN]
    if record["kind"] in ("clothing", "backpack") and worn:
        record["worn"] = worn[0]
        record["insulation"] = _number(view.value("heatisolation"))
        for against, key in (("projectile", "bullets"), ("melee", "melee"), ("infected", "infected")):
            passes = view.deep("damagesystem", "globalarmor", against, "health", "damage")
            shock = view.deep("damagesystem", "globalarmor", against, "shock", "damage")
            if isinstance(passes, (int, float)) and passes < 1:
                record.setdefault("protection", {})[key] = {
                    "health": round(1 - passes, 3),
                    "shock": round(1 - _number(shock, 1), 3),
                }
    for part, value in (
        ("food", _food(view, most)),
        ("liquid", _liquid(sources, view, most)),
        ("weapon", _weapon(sources, view) if record["kind"] == "weapon" else None),
        ("magazine", _magazine(view) if record["kind"] == "magazine" else None),
        ("ammunition", _ammunition(sources, view) if record["kind"] == "ammunition" else None),
        ("vehicle", _vehicle(view) if record["kind"] == "vehicle" else None),
    ):
        if value:
            record[part] = value
    if stays_infected(sources.scripts, view.node.name):
        for stage, values in record.get("food", {}).get("stages", {}).items():
            if stage in ("baked", "boiled", "dried"):
                values["disease"] = True
    return record


def _kind(view: View, above: list[str], slots: list[str]) -> str:
    lower = [slot.lower() for slot in slots]
    if {"car", "boat", "motorbike"} & set(above):
        return "vehicle"
    if "defaultweapon" in above:
        return "weapon"
    if "ammunition_base" in above:
        return "ammunition"
    if "defaultmagazine" in above or any(slot.startswith("magazine") for slot in lower):
        return "magazine"
    if view.child("nutrition") or view.at("food", "foodstages"):
        return "food"
    if {"clothing", "clothing_base"} & set(above):
        return "backpack" if "back" in lower else "clothing"
    if any(slot.startswith("weaponoptics") for slot in lower) or "itemoptics" in above:
        return "optic"
    if any(slot.startswith(("weapon", "pistol", "suppressor")) for slot in lower):
        return "weapon attachment"
    cargo = view.value("itemscargosize")
    if isinstance(cargo, list) and len(cargo) == 2 and min(cargo) > 0:
        return "container"
    return "item"


def _names(value: object) -> list[str]:
    """A list of names without repetitions. Some configurations have a single name instead of a list."""
    values = value if isinstance(value, list) else [value]
    return list(dict.fromkeys(entry for entry in values if isinstance(entry, str) and entry.strip()))


def _number(value: object, default: float = 0) -> float:
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return value if isinstance(value, (int, float)) else default


def _food(view: View, quantity: float) -> dict | None:
    """Energy and water. DayZ's values are for 100 units, so they are converted to the whole item."""
    stages = {}
    for stage in STAGES:
        values = view.deep("food", "foodstages", stage, "nutrition_properties")
        if isinstance(values, list) and len(values) >= 3:  # the order is that of FoodStage.c
            stages[stage] = _nutrition(values[1], values[2], quantity)
            if len(values) > 5 and values[5]:
                stages[stage]["disease"] = True  # it carries agents. Articles say which
    if stages:
        return {"stages": stages}
    nutrition = view.child("nutrition")
    if nutrition and (nutrition.value("energy") or nutrition.value("water")):
        return _nutrition(nutrition.value("energy"), nutrition.value("water"), quantity)
    return None


def _nutrition(energy: object, water: object, quantity: float) -> dict:
    found = {"energy_per_100": _number(energy), "water_per_100": _number(water)}
    if quantity > 0:
        found["energy"] = round(_number(energy) * quantity / 100)
        found["water"] = round(_number(water) * quantity / 100)
    return found


def _liquid(sources: Sources, view: View, quantity: float) -> dict | None:
    """What a container is filled with when it is found, and how much fits in."""
    # The type is a number, or a sum such as "1 + 2 + 4" in a text. Only whether there is one matters here
    if view.value("liquidcontainertype") in (None, 0, "", "0") or not quantity:
        return None
    found: dict = {"holds_ml": quantity}
    content = view.value("varliquidtypeinit")
    for name in sources.config.names("cfgliquiddefinitions"):
        liquid = sources.config.view("cfgliquiddefinitions", name)
        if content and liquid.value("type") == content:
            found["found_with"] = sources.text(liquid.value("displayname")) or name
            nutrition = liquid.child("nutrition")
            if nutrition:
                found.update(_nutrition(nutrition.value("energy"), nutrition.value("water"), quantity))
    return found


def _weapon(sources: Sources, view: View) -> dict:
    modes = {}
    for mode in _names(view.value("modes")):
        pause = _number(view.deep(mode.lower(), "reloadtime"))
        modes[mode] = round(60 / pause) if pause else None
    found = {
        "ammunition": _existing(sources, view.value("chamberablefrom")),
        "magazines": _existing(sources, view.value("magazines")),
        "rounds_per_minute": modes,
        "internal_rounds": int(_number(view.value("chambersize"))),
        "noise": _number(view.deep("noiseshoot", "strength")),
    }
    return {key: value for key, value in found.items() if value}


def _magazine(view: View) -> dict:
    return {"rounds": int(_number(view.value("count"))), "ammunition": _names(view.value("ammoitems"))}


def _ammunition(sources: Sources, view: View) -> dict | None:
    bullet = sources.config.view("cfgammo", str(view.value("ammo") or ""))
    if not bullet:
        return None
    found = {"per_stack": int(_number(view.value("count")))}
    for key in ("health", "blood", "shock"):
        found[f"{key}_damage"] = _number(bullet.deep("damageapplied", key, "damage"))
    found["speed"] = _number(bullet.value("initspeed"))
    if (pellets := _number(bullet.value("projectilescount"))) > 1:
        found["projectiles"] = int(pellets)
    return found


def _vehicle(view: View) -> dict:
    crew = view.child("crew")
    return {"fuel_liters": _number(view.value("fuelcapacity")), "seats": len(crew.children()) if crew else 0}


def _existing(sources: Sources, value: object) -> list[str]:
    """Names of items that really exist, as the configuration spells them."""
    views = [sources.config.item(name) for name in _names(value)]
    return [view.node.name for view in views if view and view.value("scope") == 2]


# --- Ways to obtain an item


def _obtainable(sources: Sources) -> set[str]:
    """Everything that appears in the world by itself: as loot, with an event, or with something that does."""
    found = {name for name, entry in sources.loot.types.items() if entry["amount"] > 0}
    found |= set(sources.loot.events)
    while True:
        more = {
            item
            for item, hosts in sources.loot.hosts.items()
            if item not in found and any(host.lower() in found for host in hosts)
        }
        if not more:
            return found
        found |= more


def _hosts(sources: Sources, name: str, obtainable: set[str]) -> dict:
    """What an item comes with. The infected are only counted, because there are hundreds."""
    hosts = sorted(host for host in sources.loot.hosts.get(name, ()) if host.lower() in obtainable)
    infected = [host for host in hosts if host.lower().startswith("zmb")]
    others = [host for host in hosts if not host.lower().startswith("zmb")]
    return {key: value for key, value in (("items", others), ("infected", len(infected))) if value}


def _repair_kits(sources: Sources, names: Iterable[str]) -> dict[object, list[str]]:
    """The items that repair others, by the type of repair. 0 stands for none."""
    found: dict[object, list[str]] = {}
    for name in names:
        if kind := sources.config.item(name).value("repairkittype"):
            found.setdefault(kind, []).append(name)
    return found


def _animals(sources: Sources) -> dict[str, set[str]]:
    """What skinning gives."""
    found: dict[str, set[str]] = {}
    for name in sources.config.names("cfgvehicles"):
        view = sources.config.view("cfgvehicles", name) if name.startswith("animal_") else None
        skinning = view.child("skinning") if view and view.value("scope") == 2 else None
        label = sources.text(view.value("displayname")) if skinning else ""
        for part in skinning.children().values() if skinning and label else ():
            if isinstance(part.value("item"), str):
                found.setdefault(part.value("item").lower(), set()).add(label)
    return found


def _boxes(sources: Sources, names: Iterable[str]) -> dict[str, set[str]]:
    """What is in boxes of ammunition."""
    found: dict[str, set[str]] = {}
    for name in names:
        resources = sources.config.item(name).child("resources")
        for content in resources.children() if resources else ():
            found.setdefault(content, set()).add(name)
    return found


# --- Recipes


def recipes(sources: Sources, known: dict[str, dict]) -> dict[str, dict]:
    spelled = {name.lower(): name for name in known}
    below = _descendants(sources, known)
    found = {}
    for name in active_recipes(sources.scripts):
        entry = recipe(sources.scripts, name)
        if entry.pop("switched_off"):
            continue
        entry["title"] = sources.text(entry["title"]) or _words(name)
        entry["origin"] = _origin(sources, name)
        if not entry["amounts_in_code"]:
            del entry["amounts_in_code"]
        if condition := entry.pop("condition"):
            entry.update(_requirements(condition))
        for ingredient in entry["ingredients"]:
            listed: dict[str, None] = {}
            for item in ingredient["any_of"]:
                key = item.lower()
                # Every item that inherits from an ingredient is accepted as well
                if key in spelled:
                    listed[spelled[key]] = None
                listed.update(dict.fromkeys(below.get(key, ())))
            if "inventory_base" in (item.lower() for item in ingredient["any_of"]):
                ingredient["any_item"] = True  # which ones is in the condition
                listed = {}
            ingredient["any_of"] = sorted(listed)
        results = []
        for result in entry["results"]:
            key = result["item"].lower()
            if result.pop("any_color", False):
                names = [spelled[other] for other in sorted(spelled) if other.startswith(key)]
            else:
                names = [spelled[key]] if key in spelled else []
            if names:  # all results are made, but each can have several colors
                results.append({"any_of": names, "amount": result["amount"]})
        entry["results"] = results
        ingredients = {item for side in entry["ingredients"] for item in side["any_of"]}
        mentioned = [spelled[item.lower()] for item in entry.pop("mentioned") if item.lower() in spelled]
        if not results and (others := [item for item in mentioned if item not in ingredients]):
            entry["possible_results"] = others
        found[name] = entry
    return found


# What conditions in code mean, if they have one of the usual forms. The rest is DayZ's way of writing them.
_REQUIREMENTS = (
    (r"\w+(?:\[\d\])?\.IsEmpty\(\)", "containers and clothing have to be empty"),
    (r"!\w+(?:\[\d\])?\.GetIsFrozen\(\)", "nothing may be frozen"),
    (r"\w+(?:\[\d\])?\.GetInventory\(\)\.AttachmentCount\(\)==0", "nothing may be attached to it"),
)
_BOILERPLATE = re.compile(
    r"ItemBase\w+=ingredients\[\d\];|if\((?:&&)*\)|\{?return(?:true|false)?;\}?|else|&&"
    # The switches of two mods in their settings. `switched_off` in scripts.py and building() deal with them
    r"|if\(GetAllKitCraftingDisabled\(\)\)|returnGetBBKitCraftingEnabled\(\);"
    r"|if\(ItemBase\)|returnGetMMGConfigManagerPlugin\(\)\.GetConfig\(\)\.\w+\(\);|[{};]"
)


def _requirements(condition: str) -> dict:
    """A recipe's condition in words, and whether there is more to it than that."""
    rest, found = re.sub(r"\s", "", condition), {}
    for form, meaning in _REQUIREMENTS:
        rest, count = re.subn(form, "", rest)
        if count:
            found.setdefault("requirements", []).append(meaning)
    while (shorter := _BOILERPLATE.sub("", rest)) != rest:
        rest = shorter
    if rest:
        found["more_conditions"] = True
    return found


def _origin(sources: Sources, name: str) -> str:
    folder = sources.scripts.classes[name.lower()].file.split("/")[0]
    return "dayz" if folder in GAME else folder.lstrip("@")


def _descendants(sources: Sources, known: dict[str, dict]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for name in known:
        for above in ancestors(sources.config.item(name))[1:]:
            found.setdefault(above, []).append(name)
    return found


def _words(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_", " ", name).strip()


# --- Base building

MATERIALS = {"NAILS": "Nail", "PLANKS": "WoodenPlank", "LOGS": "WoodenLog", "METALSHEETS": "MetalPlate"}


def building(sources: Sources) -> dict[str, dict]:
    """What each part of a base costs."""
    found = {}
    for name in sources.config.names("cfgvehicles"):
        view = sources.config.view("cfgvehicles", name)
        construction = view.node.classes.get("construction") and view.child("construction")
        label = sources.text(view.value("displayname")) if construction else ""
        # RaG's parts have costs in the configuration too, but those in its settings replace them
        if not label or view.value("scope") != 2 or view.node.origin == "rag_basebuilding":
            continue
        for group in construction.children().values():
            for key, part in group.children().items():
                needed = part.child("materials")
                materials = {
                    str(material.value("type")): _number(material.value("quantity"), 1)
                    for material in (needed.children().values() if needed else ())
                }
                title = sources.text(part.value("name")) or _words(part.node.name)
                found[f"{view.node.name}/{key}"] = {
                    "id": f"{view.node.name}/{key}",
                    "name": title,
                    "structure": label,
                    "origin": view.node.origin or "dayz",
                    "materials": materials,
                    "after": _names(part.value("required_parts")),
                }
    costs = sources.settings.get("RaG_BaseBuilding")
    for part in costs.get("PartCosts", []) if isinstance(costs, dict) else ():
        materials = {item: part.get(key, 0) for key, item in MATERIALS.items() if part.get(key, 0) > 0}
        if unknown := set(part) - set(MATERIALS) - {"Part"}:
            raise ValueError(f"RaG_BaseBuilding.json has unknown materials: {', '.join(sorted(unknown))}")
        key = f"rag_basebuilding/{part['Part']}"
        found[key] = {
            "id": key,
            "name": _words(part["Part"]),
            "structure": "RaG BaseBuilding",
            "origin": "rag_basebuilding",
            "materials": materials,
            "after": [],
        }
    return dict(sorted(found.items()))


# --- Everything


def extract(files: dict[str, bytes], sources: Sources | None = None) -> tuple[dict[str, dict[str, dict]], list[str]]:
    """All facts, by kind and identifier, with DayZ's own values where ours differ.

    Also names in loot tables that no configuration explains, for `verify`.
    """
    sources, original = sources or read_sources(files), read_sources(files, with_mods=False)
    found = items(sources)
    for name, before in items(original).items():
        if name not in found:
            continue
        now = found[name]
        different = {key: before.get(key) for key in COMPARED if before.get(key) != now.get(key)}
        if different:
            now["vanilla"] = different
    everything = (*SECTIONS, "cfgnonaivehicles")  # the last one has objects that belong to others
    unknown = [
        entry["name"]
        for entry in sources.loot.types.values()
        if not any(sources.config.view(section, entry["name"]) for section in everything)
    ]
    facts = {"items": found, "recipes": recipes(sources, found), "building": building(sources)}
    return {**facts, **read_places(files, sources)}, unknown
