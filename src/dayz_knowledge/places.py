"""Where things are on the map: named places, buildings with loot, tiers, and what appears in certain areas.

Positions are in meters from the south-west corner: east first, then north.
"""

import json
import struct
from collections import Counter
from typing import TYPE_CHECKING
from xml.etree import ElementTree

if TYPE_CHECKING:
    from .extract import Sources

WORLD = "enoch"  # the map of our mission, Livonia
MISSION_MAP = "areaflags.map"
DIGITS = {"Tier1": "1", "Tier2": "2", "Tier3": "3", "Tier4": "4"}
SQUARE = 100  # meters. The tiers are stored for squares of this size
SAMPLES = 5  # in each direction, in such a square


class MapError(Exception):
    """A file about the map can't be read."""


class Areas:
    """areaflags.map: what is painted on the map, in cells of a few meters.

    Header: cells east and north, meters east and north, bits per cell for the zones. Then the zones of each cell,
    row by row from the south-west. Then the bits per cell for the tiers, and the tiers, two cells to a byte.
    The bits are in the order of cfglimitsdefinition.xml. None of this is documented. It was found by comparing the
    file with the buildings (docs/PLAN.md, rule 12).
    """

    HEADER = struct.Struct("<5i")

    def __init__(self, data: bytes, limits: bytes):
        lists = ElementTree.fromstring(limits)
        self.zones = [entry.get("name", "") for entry in lists.find("usageflags")]
        self.tiers = [entry.get("name", "") for entry in lists.find("valueflags")]
        self.data = data
        self.across, self.up, self.width, self.height, bits = self.HEADER.unpack_from(data)
        cells = self.across * self.up
        self.tiers_at = self.HEADER.size + cells * 4 + 4
        if bits != 32 or len(data) != self.tiers_at + (cells + 1) // 2:
            raise MapError(f"{MISSION_MAP} has another format than before.")
        if struct.unpack_from("<i", data, self.tiers_at - 4)[0] != 4 or len(self.tiers) > 4 or len(self.zones) > 32:
            raise MapError(f"{MISSION_MAP} has another format than before.")

    def at(self, x: float, z: float) -> tuple[list[str], list[str]]:
        """The zones and the tiers there."""
        if not (0 <= x < self.width and 0 <= z < self.height):
            return [], []
        cell = int(z / self.height * self.up) * self.across + int(x / self.width * self.across)
        zones = struct.unpack_from("<I", self.data, self.HEADER.size + 4 * cell)[0]
        both = self.data[self.tiers_at + cell // 2]
        tiers = both >> 4 if cell % 2 else both & 15
        return (
            [name for bit, name in enumerate(self.zones) if zones >> bit & 1],
            [name for bit, name in enumerate(self.tiers) if tiers >> bit & 1],
        )


def read_places(files: dict[str, bytes], sources: "Sources") -> dict[str, dict[str, dict]]:
    if f"mission/{MISSION_MAP}" not in files:
        raise MapError(f"The snapshot has no {MISSION_MAP}. Run `dayz-knowledge fetch`.")
    areas = Areas(files[f"mission/{MISSION_MAP}"], files["mission/cfglimitsdefinition.xml"])
    return {
        "places": _named(sources),
        "buildings": _buildings(files, sources, areas),
        "areas": _tiers(areas),
        "spots": {**_gas(files), **_no_build(files), **_events(files), **_animals(files)},
    }


def _named(sources: "Sources") -> dict[str, dict]:
    """Places with a name on the game's map."""
    found = {}
    for entry in sources.config.root.classes["cfgworlds"].classes[WORLD].classes["names"].classes.values():
        x, z = entry.values["position"][:2]
        found[entry.name] = {
            "id": entry.name,
            "name": sources.text(entry.values.get("name")) or entry.name.replace("_", " "),
            "kind": entry.values.get("type", ""),
            "position": [round(x, 1), round(z, 1)],
        }
    return found


def _buildings(files: dict[str, bytes], sources: "Sources", areas: Areas) -> dict[str, dict]:
    """Every kind of building with loot, and where each is, with what is painted there."""
    found: dict[str, dict] = {}
    root = ElementTree.fromstring(files["mission/mapgroupproto.xml"])
    usual = next((int(each.get("lootmax")) for each in root.iter("default") if each.get("name") == "group"), 0)
    kinds = {group.get("name", ""): group for group in root.findall("group")}
    for group in ElementTree.fromstring(files["mission/mapgrouppos.xml"]).findall("group"):
        name = group.get("name", "")
        kind = kinds.get(name)
        if kind is None:
            continue
        if name not in found:
            found[name] = {
                "id": name,
                "name": name,
                "zones": sorted({usage.get("name", "") for usage in kind.findall("usage")}),
                "tiers": sorted({value.get("name", "") for value in kind.findall("value")}),
                "categories": sorted({category.get("name", "") for category in kind.iter("category")}),
                "loot": int(kind.get("lootmax") or usual),  # so many things fit, at most
                "positions": [],
            }
            if any(entry.name == "Well" for entry in sources.scripts.chain(name)):
                found[name]["well"] = True
        x, _, z = map(float, group.get("pos", "").split())
        found[name]["positions"].append([round(x, 1), round(z, 1), *areas.at(x, z)])
    for record in found.values():
        record["positions"].sort()
    return found


def _tiers(areas: Areas) -> dict[str, dict]:
    """Rows of squares from south to north. Each square has the number of the tier that most of it belongs to."""
    found = {}
    step = SQUARE / SAMPLES
    for row in range(areas.height // SQUARE):
        tiers = ""
        for column in range(areas.width // SQUARE):
            seen: Counter[str] = Counter()
            for east in range(SAMPLES):
                for north in range(SAMPLES):
                    x, z = column * SQUARE + (east + 0.5) * step, row * SQUARE + (north + 0.5) * step
                    numbers = [DIGITS[name] for name in areas.at(x, z)[1] if name in DIGITS]
                    seen[numbers[-1] if numbers else "0"] += 1
            tiers += seen.most_common(1)[0][0]
        name = f"north{row * SQUARE:05}"
        found[name] = {"id": name, "name": name, "tiers": tiers}
    return found


def _gas(files: dict[str, bytes]) -> dict[str, dict]:
    """Gas that never goes away."""
    found = {}
    for area in json.loads(files["mission/cfgeffectarea.json"]).get("Areas", []):
        x, _, z = area["Data"]["Pos"]
        name = f"gas/{area['AreaName']}"
        spot = [round(x), round(z), round(area["Data"]["Radius"])]
        found[name] = {"id": name, "name": area["AreaName"], "kind": "gas", "spots": [spot]}
    return found


def _no_build(files: dict[str, bytes]) -> dict[str, dict]:
    """Circles in which our settings of the mod Advanced Groups forbid building."""
    found = {}
    for path in files:
        if not path.endswith("/LBGroup/NoBuildZones.json"):
            continue
        settings = json.loads(files[path].decode("utf-8-sig"))
        for number, zone in enumerate(settings["zones"] if settings.get("enabled") else ()):
            name = f"nobuild/{number:02}"
            spot = [round(zone["x"]), round(zone["y"]), round(zone["r"])]
            found[name] = {"id": name, "name": zone.get("name", ""), "kind": "nobuild", "spots": [spot]}
    return found


def _active(files: dict[str, bytes]) -> dict[str, dict]:
    found = {}
    for event in ElementTree.fromstring(files["mission/db/events.xml"]):
        least, most, usual = (int(event.findtext(key) or 0) for key in ("min", "max", "nominal"))
        if event.findtext("active") == "1" and (usual or most):
            found[event.get("name", "")] = {
                "usual": usual,
                "least": least,
                "most": most,
                "items": sorted({child.get("type", "") for child in event.iter("child")}),
            }
    return found


def _events(files: dict[str, bytes]) -> dict[str, dict]:
    """Where vehicles and events such as crashes can appear. Only some of these spots are used at a time."""
    found, active = {}, _active(files)
    for event in ElementTree.fromstring(files["mission/cfgeventspawns.xml"]):
        name = event.get("name", "")
        spots = sorted([round(float(pos.get("x")), 1), round(float(pos.get("z")), 1)] for pos in event.findall("pos"))
        if name in active and spots:
            key = f"event/{name}"
            found[key] = {"id": key, "name": name, "kind": "event", **active[name], "spots": spots}
    return found


def _animals(files: dict[str, bytes]) -> dict[str, dict]:
    """Where animals live: circles with a radius."""
    active = _active(files)
    environment = ElementTree.fromstring(files["mission/cfgenvironment.xml"])
    paths = {
        path.rsplit("/", 1)[-1].removesuffix(".xml"): path
        for file in environment.iter("file")
        if (path := file.get("path"))
    }
    found = {}
    for territory in environment.iter("territory"):
        name = territory.get("name", "")
        event = name if name in active else f"Animal{name}"
        uses = [file.get("usable", "") for file in territory.iter("file")]
        if event not in active or not any(item.startswith("Animal_") for item in active[event]["items"]):
            continue
        spots = []
        for use in uses:
            for zone in ElementTree.fromstring(files[f"mission/{paths[use]}"]).iter("zone"):
                if not zone.get("name", "").startswith("Infected"):
                    spots.append([round(float(zone.get(key))) for key in ("x", "z", "r")])
        short = name.removeprefix("Ambient")
        found[f"animal/{short}"] = {
            "id": f"animal/{short}",
            "name": short,
            "kind": "animal",
            "items": active[event]["items"],
            "spots": sorted(spots),
        }
    return found
