"""A tiny made-up game and server, in the formats of DayZ. Nothing here comes from DayZ or a mod."""

import io
import json
import struct
import tarfile

CONFIG = """
class CfgPatches { class Base { requiredAddons[] = {}; }; };
class CfgVehicles {
    class Inventory_Base { scope = 0; };
    class Clothing: Inventory_Base {};
    class Thing: Inventory_Base { scope = 2; displayName = "$STR_Thing"; itemSize[] = {1, 2}; weight = 100;
        repairableWithKits[] = {8}; };
    class Cord: Inventory_Base { scope = 2; displayName = "Cord"; };
    class Glue: Inventory_Base { scope = 2; displayName = "Glue"; repairKitType = 8; };
    class Needle: Inventory_Base { scope = 2; displayName = "Needle"; repairKitType = 2; };
    class Trousers_Long: Clothing { scope = 2; displayName = "Long Trousers"; repairableWithKits[] = {2, 8}; };
    class Trousers_Short: Trousers_Long { displayName = "Short Trousers"; };
    class Trousers_Work: Trousers_Long { displayName = "Work Trousers"; repairableWithKits[] = {8, 0}; };
    class Blade: Inventory_Base { scope = 2; displayName = "Blade"; };
    class Blade_Long: Blade { displayName = "Long Blade"; };
    class Pack_Red: Clothing {
        scope = 2; displayName = "Pack (Red)"; inventorySlot[] = {"Back"}; itemsCargoSize[] = {5, 4};
        attachments[] = {"Gadget"};
    };
    class Pack_Blue: Pack_Red { displayName = "Pack (Blue)"; };
    class Handle: Inventory_Base { scope = 2; displayName = "Handle"; inventorySlot = "weaponOptics"; };
    class Scope: Inventory_Base { scope = 2; displayName = "Scope"; inventorySlot = "WeaponOptics"; };
    class Tin: Inventory_Base { scope = 2; displayName = "Tin"; };
    class Tin_Opened: Inventory_Base {
        scope = 2; displayName = "Tin"; varQuantityMax = 400;
        class Nutrition { energy = 50; water = 25; };
    };
    class Tincture: Inventory_Base { scope = 2; displayName = "Tincture"; class Nutrition { energy = 0; }; };
    class Fish: Inventory_Base { scope = 2; displayName = "Fish"; varQuantityMax = 900;
        class Nutrition { energy = 500; water = 200; }; };
    class Root: Inventory_Base {
        scope = 2; displayName = "Root"; varQuantityMax = 50;
        class Food { class FoodStages {
            class Raw { nutrition_properties[] = {1, 100, 20, 1, 0, 4}; };
            class Baked { nutrition_properties[] = {1, 300, 10, 1, 0}; };
        }; };
    };
    class Wall: Inventory_Base { scope = 2; displayName = "Wall"; class Construction { class Main {
        class Low { name = "Low Part"; class Materials { class M1 { type = "Cord"; quantity = -1; }; }; };
    }; }; };
};
"""
# The weapons are in a section with another spelling, as in DayZ
WEAPONS = """
class CfgPatches { class Guns { requiredAddons[] = {"Base"}; }; };
class cfgWeapons {
    class DefaultWeapon {};
    class Gun: DefaultWeapon {
        scope = 2; displayName = "Gun"; attachments[] = {"weaponOptics"}; chamberableFrom[] = {"Ammo_9"};
        modes[] = {"Auto"}; class Auto { reloadTime = 0.1; };
    };
    class Other: DefaultWeapon { scope = 2; displayName = "Other"; attachments[] = {"weaponOptics"}; };
};
class cfgMagazines {
    class DefaultMagazine {};
    class Ammunition_Base: DefaultMagazine {};
    class Ammo_9: Ammunition_Base { scope = 2; displayName = "9 mm"; ammo = "Bullet_9"; count = 25; };
};
class cfgAmmo { class Bullet_9 { initSpeed = 300; class DamageApplied {
    class Health { damage = 40; }; class Blood { damage = 30; }; class Shock { damage = 20; };
}; }; };
"""
MOD = """
class CfgPatches { class Names { requiredAddons[] = {"Guns"}; }; };
class CfgWeapons { class Gun { displayName = "Real Gun 1"; attachments[] += {"Gadget"}; }; };
class CfgVehicles {
    class Inventory_Base;
    class Gadget: Inventory_Base { scope = 2; displayName = "Gadget"; inventorySlot[] = {"Gadget"}; };
};
"""
TEXTS = '"Language","original","english","czech"\n"STR_Thing","Thing","Useful Thing","Vec"\n'
RECIPES = """
class RecipeBase {}
class MakePack extends RecipeBase {
    override void Init() {
        m_Name = "Make a pack"; // not "Make a sack"
        m_MinQuantityIngredient[0] = 3;
        InsertIngredient(0, "Cord");
        m_IngredientAddQuantity[0] = -3;
        InsertIngredient(1, "Blade");
        //InsertIngredient(1, "Thing");
        AddResult("Pack_Red");
        AddResult("Cord");
        m_ResultSetQuantity[1] = 2;
    }
    override bool CanDo(ItemBase ingredients[], PlayerBase player) { return ingredients[0].IsEmpty(); }
}
class Unused extends MakePack {}
class AlsoUnused extends MakePack {}
class PluginRecipesManagerBase {
    void RegisterRecipies() {
        RegisterRecipe(new MakePack);
        //RegisterRecipe(new Unused);
        /* RegisterRecipe(new AlsoUnused); // */
    }
}
class Handle : Inventory_Base { override bool CanPutAsAttachment(EntityAI parent) {
    if (!super.CanPutAsAttachment(parent)) { return false; }
    if (parent.IsKindOf("Gun")) { return true; }
    return false;
} }
class Scope : Inventory_Base { override bool CanPutAsAttachment(EntityAI parent) { return parent.IsRuined(); } }
class Food : Inventory_Base { override void SetActions() { super.SetActions(); AddAction(ActionEatBig); } }
class Root : Food {}
class Tin_Opened : Food {}
class Fish : Inventory_Base { override void SetActions() { AddAction(ActionTakeItem); } }
class Tin : Inventory_Base { override void Open() { ReplaceEdibleWithNew("Tin_Opened"); } }
class Well {}
class Land_Pump extends Well {}
class ActionFindBlade : ActionBase { void Do() { Spawn("Blade_Long"); } }
"""
MOD_RECIPES = """
modded class PluginRecipesManagerBase {
    override void RegisterRecipies() { super.RegisterRecipies(); RegisterRecipe(new MakeGadget); }
}
class MakeGadget extends RecipeBase {
    int Cost() { if (!config) return 1; return config.GadgetCost; }
    override void Init() {
        string what = "Thing";
        m_MinQuantityIngredient[0] = Cost();
        m_IngredientAddQuantity[0] = -Cost();
        InsertIngredient(0, what);
        InsertIngredient(1, "Blade");
        AddResult("Gadget");
    }
    override bool CanDo(ItemBase ingredients[], PlayerBase player) { return GetConfig().Craft_Gadget(); }
}
"""
TYPES = """<types>
<type name="Gun"><nominal>5</nominal><lifetime>7200</lifetime><min>2</min><flags deloot="1"/>
  <usage name="Military"/></type>
<type name="Thing"><nominal>10</nominal><lifetime>3600</lifetime><min>5</min><flags deloot="0"/>
  <usage user="Homes"/><value name="Tier1"/></type>
<type name="Scope"><nominal>0</nominal><lifetime>3600</lifetime><min>0</min><flags deloot="0"/></type>
<type name="Tin"><nominal>4</nominal><lifetime>3600</lifetime><min>0</min><flags deloot="0"/></type>
<type name="Ghost"><nominal>1</nominal></type>
</types>"""
OURS = """<types><type name="Thing"><nominal>30</nominal><lifetime>3600</lifetime><min>5</min><flags deloot="0"/>
  <usage name="Town"/><value name="Tier1"/></type></types>"""

# The map has sides of 4 km. The west half is tier 1, the east half tier 2. The south-east quarter is painted as
# military, and the whole north as Town
WORLD = """
class CfgWorlds { class Enoch { class Names {
    class North { name = "N\u00f3rthby"; position[] = {1000, 3000}; type = "Village"; };
    class South { name = "Southam"; position[] = {3000, 1000}; type = "City"; };
}; }; };
"""
LIMITS = """<lists><usageflags><usage name="Military"/><usage name="Town"/><usage name="Village"/></usageflags>
<valueflags><value name="Tier1"/><value name="Tier2"/></valueflags></lists>"""
PROTOTYPES = """<prototype><defaults><default name="group" lootmax="6"/></defaults>
<group name="Land_Mil_Fort1" lootmax="20"><usage name="Military"/>
<container><category name="weapons"/></container></group>
<group name="Land_Hut_1"><usage name="Town"/><container><category name="tools"/></container></group>
<group name="Land_Pump" lootmax="1"><container><category name="tools"/></container></group></prototype>"""
BUILDINGS = (
    ("Land_Mil_Fort1", 3200, 600), ("Land_Mil_Fort1", 3300, 600), ("Land_Hut_1", 3250, 620), ("Land_Hut_1", 1000, 3100),
    ("Land_Hut_1", 1050, 3100), ("Land_Hut_1", 3500, 3500), ("Land_Hut_1", 3550, 3500), ("Land_Pump", 1000, 2000),
    ("Land_Unknown", 5, 5),
)  # fmt: skip


def area_map() -> bytes:
    side = 40  # cells of 100 meters
    zones, tiers = b"", []
    for row in range(side):
        for column in range(side):
            zones += struct.pack("<I", 2 if row >= side // 2 else 1 if column >= side // 2 else 0)
            tiers.append(1 if column < side // 2 else 2)
    pairs = bytes(first | second << 4 for first, second in zip(tiers[::2], tiers[1::2], strict=True))
    return struct.pack("<5i", side, side, 4000, 4000, 32) + zones + struct.pack("<i", 4) + pairs


def server_files(**changed: str) -> dict[str, bytes]:
    """All files of a snapshot. `changed` replaces some of those above."""
    given = {
        "config": CONFIG, "weapons": WEAPONS, "mod": MOD, "recipes": RECIPES, "types": TYPES, "ours": OURS,
        "settings": '{"GadgetCost": 7, "Craft_Gadget": "true"}', **changed,
    }  # fmt: skip
    limits = (
        '<user_lists><usageflags><user name="Homes"><usage name="Town"/><usage name="Village"/></user>'
        "</usageflags></user_lists>"
    )
    spawnable = (
        '<spawnabletypes><type name="Gun"><attachments chance="1">'
        '<item name="Scope" chance="1.00"/></attachments></type>'
        '<type name="ZmbM_Test"><cargo preset="pockets"/></type></spawnabletypes>'
    )
    events = (
        "<events><event name='InfectedTest'><nominal>3</nominal><active>1</active>"
        "<children><child type='ZmbM_Test'/></children></event>"
        "<event name='Off'><nominal>3</nominal><active>0</active>"
        "<children><child type='Root'/></children></event>"
        "<event name='VehicleTest'><nominal>2</nominal><min>1</min><max>3</max><active>1</active></event>"
        "<event name='VehicleOff'><nominal>2</nominal><active>0</active></event>"
        "<event name='AnimalDeer'><nominal>1</nominal><active>1</active>"
        "<children><child type='Animal_Elk'/></children></event></events>"
    )
    environment = (
        '<env><territories><file path="env/elk.xml"/>'
        '<territory name="Deer"><file usable="elk"/></territory></territories></env>'
    )
    positions = "".join(f'<group name="{name}" pos="{x} 5.5 {z}"/>' for name, x, z in BUILDINGS)
    files = {
        "addons/world/config.cpp": WORLD,
        "mission/areaflags.map": area_map(),
        "mission/cfglimitsdefinition.xml": LIMITS,
        "mission/mapgroupproto.xml": PROTOTYPES,
        "mission/mapgrouppos.xml": f"<map>{positions}</map>",
        "mission/cfgenvironment.xml": environment,
        "mission/env/elk.xml": '<t><zone name="Graze" x="2000" z="1000" r="200"/></t>',
        "mission/cfgeffectarea.json": json.dumps(
            {"Areas": [{"AreaName": "Fort", "Data": {"Pos": [3250, 0, 600], "Radius": 100}}]}
        ),
        "mission/cfgeventspawns.xml": '<e><event name="VehicleTest"><pos x="1100" z="3000"/><pos x="3000" z="3000"/>'
        '</event><event name="VehicleOff"><pos x="1" z="1"/></event></e>',
        "addons/base/config.cpp": given["config"],
        "addons/a_guns/config.cpp": given["weapons"],  # read first, although it needs the other
        "addons/base/stringtable.csv": TEXTS,
        "dta/scripts/recipes.c": given["recipes"],
        "@names/names/config.cpp": given["mod"],
        "@names/names/recipes.c": MOD_RECIPES,
        "mission/db/types.xml": given["types"],
        "mission/db/events.xml": events,
        "mission/ours/more.xml": given["ours"],
        "mission/cfglimitsdefinitionuser.xml": limits,
        "mission/cfgspawnabletypes.xml": spawnable,
        "mission/cfgrandompresets.xml": '<r><cargo name="pockets"><item name="Cord" chance="1"/></cargo></r>',
        "mission/cfgeconomycore.xml": '<e><ce folder="ours"><file name="more.xml" type="types"/></ce></e>',
        "config/loadout.json": '{"sets": [{"itemType": "Root", "simpleChildrenTypes": ["Blade"]}]}',
        "config/profiles/Names/settings.json": given["settings"],
        "config/profiles/Mod/LBGroup/NoBuildZones.json": json.dumps(
            {"enabled": 1, "zones": [{"name": "N", "x": 1000, "y": 3000, "r": 300}]}
        ),
        "config/REVISION": "abc",
        "versions/current.json": json.dumps(
            {"server_build": "1", "mods": [{"folder": "@names", "id": 1, "manifest": "m1"}]}
        ),
        "versions/launch.json": '{"repo_commit": "abc"}',
        "report.json": json.dumps(
            {"skipped": [], "damaged": [], "changed_meanwhile": False, "mods": ["@names"], "read": "2001-02-03"}
        ),
    }
    return {name: content if isinstance(content, bytes) else content.encode() for name, content in files.items()}


def as_snapshot(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as package:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            package.addfile(entry, io.BytesIO(data))
    return out.getvalue()


def pbo(prefix: str, files: dict[str, bytes], packed: dict[str, tuple[bytes, int]] | None = None) -> bytes:
    """An archive. `packed` has compressed files, each with its original size."""
    entries = [(name, 0, 0, data) for name, data in files.items()]
    entries += [(name, 0x43707273, size, data) for name, (data, size) in (packed or {}).items()]
    head = b"\0" + struct.pack("<5I", 0x56657273, 0, 0, 0, 0) + b"prefix\0" + prefix.encode() + b"\0\0"
    for name, method, original, data in entries:
        head += name.encode() + b"\0" + struct.pack("<5I", method, original, 0, 0, len(data))
    return head + b"\0" + bytes(20) + b"".join(data for *_, data in entries)


def rap() -> bytes:
    """The binary form of: class Outer: Parent { list[] = {1, "two"}; half = 0.5; list[] += {3}; };"""

    def text(value: str) -> bytes:
        return value.encode() + b"\0"

    body = text("Parent") + b"\x03"
    body += b"\x02" + text("List") + b"\x02" + b"\x02" + struct.pack("<i", 1) + b"\x00" + text("two")
    body += b"\x01\x01" + text("Half") + struct.pack("<f", 0.5)
    body += b"\x05" + struct.pack("<I", 1) + text("List") + b"\x01\x02" + struct.pack("<i", 3)
    root = text("") + b"\x01" + b"\x00" + text("Outer")
    return b"\0raP" + bytes(12) + root + struct.pack("<I", 16 + len(root) + 4) + body
