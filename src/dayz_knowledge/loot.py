"""The mission's files: what spawns where, and what comes attached to or inside other things."""

from collections.abc import Callable
from dataclasses import dataclass, field
from xml.etree import ElementTree

Read = Callable[[str], bytes]  # gives a file of the mission


class LootError(Exception):
    """A loot table can't be read, or says something that we don't know how to interpret."""


@dataclass
class Loot:
    # By the item's name in lower case
    types: dict[str, dict] = field(default_factory=dict)
    vanilla_types: dict[str, dict] = field(default_factory=dict)
    hosts: dict[str, set[str]] = field(default_factory=dict)  # what an item comes attached to or inside
    events: dict[str, set[str]] = field(default_factory=dict)  # active events that place an item


def read_loot(read: Read) -> Loot:
    found = Loot()
    groups = _groups(read("cfglimitsdefinitionuser.xml"))
    original = ElementTree.fromstring(read("db/types.xml"))
    for entry in original:
        found.vanilla_types[entry.get("name", "").lower()] = _type(entry, groups)
    found.types = dict(found.vanilla_types)
    tags = {entry.get("name", "").lower(): {child.tag for child in entry} for entry in original}
    spawnable = [read("cfgspawnabletypes.xml")]
    for folder in ElementTree.fromstring(read("cfgeconomycore.xml")).iter("ce"):
        for file in folder.iter("file"):
            path, kind = f"{folder.get('folder')}/{file.get('name')}", file.get("type")
            if kind == "types":
                for entry in ElementTree.fromstring(read(path)):
                    name = entry.get("name", "").lower()
                    # Whether DayZ merges the two entries or replaces the first isn't confirmed (docs/PLAN.md).
                    # It makes no difference as long as ours leaves nothing out.
                    if missing := tags.get(name, set()) - {child.tag for child in entry}:
                        raise LootError(f"{path}: {name} leaves out {', '.join(sorted(missing))}")
                    found.types[name] = _type(entry, groups)
            elif kind == "spawnabletypes":
                spawnable.append(read(path))
            else:
                raise LootError(f"{path}: tables of the kind {kind} aren't supported yet")
    presets = _presets(read("cfgrandompresets.xml"))
    for table in spawnable:
        _add_hosts(found.hosts, table, presets)
    for event in ElementTree.fromstring(read("db/events.xml")):
        if event.findtext("active") == "1" and int(event.findtext("nominal") or 0) > 0:
            for child in event.iter("child"):
                found.events.setdefault(child.get("type", "").lower(), set()).add(event.get("name", ""))
    return found


def _groups(data: bytes) -> dict[str, list[str]]:
    """Names that stand for several others, such as TownVillage."""
    return {
        group.get("name", ""): [entry.get("name", "") for entry in group]
        for group in ElementTree.fromstring(data).iter("user")
    }


def _type(entry: ElementTree.Element, groups: dict[str, list[str]]) -> dict:
    def listed(tag: str) -> list[str]:
        names: list[str] = []
        for child in entry.iter(tag):
            names += [child.get("name", "")] if child.get("name") else groups.get(child.get("user", ""), [])
        return sorted(set(names))

    flags = entry.find("flags")
    found = {
        "name": entry.get("name", ""),
        "amount": int(entry.findtext("nominal") or 0),
        "minimum": int(entry.findtext("min") or 0),
        "lifetime": int(entry.findtext("lifetime") or 0),
        "places": listed("usage"),
        "tiers": listed("value"),
    }
    if flags is not None and flags.get("deloot") == "1":
        found["only_at_events"] = True
    if categories := listed("category"):
        found["categories"] = categories
    return found


def _presets(data: bytes) -> dict[str, list[str]]:
    return {
        preset.get("name", "").lower(): [item.get("name", "") for item in preset.iter("item") if _possible(item)]
        for preset in ElementTree.fromstring(data)
        if _possible(preset)
    }


def _possible(entry: ElementTree.Element) -> bool:
    """Whether its chance is more than zero. Without one, it is certain."""
    return float(entry.get("chance") or 1) > 0


def _add_hosts(hosts: dict[str, set[str]], data: bytes, presets: dict[str, list[str]]) -> None:
    for entry in ElementTree.fromstring(data):
        for group in entry:
            if group.tag not in ("attachments", "cargo") or not _possible(group):
                continue
            items = [item.get("name", "") for item in group.iter("item") if _possible(item)]
            items += presets.get((group.get("preset") or "").lower(), [])
            for item in items:
                hosts.setdefault(item.lower(), set()).add(entry.get("name", ""))


def starting_gear(data: object) -> set[str]:
    """Every item that a new character can have, from the JSON of the loadout."""
    found: set[str] = set()
    if isinstance(data, dict):
        if isinstance(data.get("itemType"), str):
            found.add(data["itemType"].lower())
        for name in data.get("simpleChildrenTypes", []):
            found.add(str(name).lower())
        for value in data.values():
            found |= starting_gear(value)
    elif isinstance(data, list):
        for value in data:
            found |= starting_gear(value)
    return found
