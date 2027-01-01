"""Refuses facts that are obviously wrong, such as after a change of the game's file formats."""

from .store import Facts

LARGEST_LOSS = 0.1


def verify(facts: Facts, before: Facts, unknown: list[str], known: dict, aliases: dict | None = None) -> list[str]:
    """Everything that is wrong. `known` is known.toml of the data repository, and `unknown` comes from `extract`."""
    problems = []
    for kind, records in facts.items():
        old = len(before.get(kind, {}))
        if not records:
            problems.append(f"There are no {kind} at all.")
        elif old and len(records) < old * (1 - LARGEST_LOSS):
            problems.append(f"Only {len(records)} of {old} {kind} are left.")
    for check in known.get("check", []):
        if problem := _check(facts, check):
            problems.append(problem)
    tolerated = {name.lower() for name in known.get("loot_without_configuration", [])}
    items = {name.lower() for name in facts["items"]}
    for name in unknown:
        if name.lower() not in tolerated:
            problems.append(f"{name} is in a loot table, but no configuration has it.")
    impossible = known.get("recipes_without_items", [])
    for alias, target in (aliases or {}).items():
        if target not in facts["items"]:
            problems.append(f"aliases.toml: {alias} stands for {target}, which isn't an item.")
    for name, recipe in facts["recipes"].items():
        if name in impossible:
            continue
        for ingredient in recipe["ingredients"]:
            if not ingredient["any_of"] and not ingredient.get("any_item"):
                problems.append(f"The recipe {name} has an ingredient that doesn't exist.")
    for name, part in facts["building"].items():
        for material in part["materials"]:
            if material.lower() not in items:
                problems.append(f"{name} needs {material}, which isn't an item.")
    return problems


def _check(facts: Facts, check: dict) -> str | None:
    """One well-known fact: `in` and `id` name a record, `path` leads to a value that `is` or `has` something."""
    name = f"{check['id']}: {'.'.join(check['path'])}"
    value: object = facts.get(check["in"], {}).get(check["id"])
    for key in check["path"]:
        if isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            value = value.get(key) if isinstance(value, dict) else None
    if "is" in check and value != check["is"]:
        return f"{name} is {value!r}, not {check['is']!r}."
    entries = [str(entry).lower() for entry in value] if isinstance(value, (list, dict)) else []
    if "has" in check and str(check["has"]).lower() not in entries:  # DayZ doesn't distinguish capitals either
        return f"{name} doesn't have {check['has']!r}."
    return None
