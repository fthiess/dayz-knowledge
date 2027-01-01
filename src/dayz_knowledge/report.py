"""Says in words what an update has changed."""

from .store import Facts

MOST = 40  # lines in one section


def report(before: Facts, now: Facts, old: dict, new: dict) -> str:
    lines = ["# What has changed", ""]
    if not any(before.values()):
        lines += ["This is the first dataset.", ""]
    lines += _versions(old, new)
    for kind in now:
        was, is_now = before.get(kind, {}), now[kind]
        lines += _section(
            f"{kind.capitalize()}: new", [_label(is_now[name]) for name in is_now if name not in was], was
        )
        lines += _section(f"{kind.capitalize()}: gone", [_label(was[name]) for name in was if name not in is_now], True)
        changed = []
        for name in is_now:
            if name in was and was[name] != is_now[name]:
                keys = sorted(key for key in {*was[name], *is_now[name]} if was[name].get(key) != is_now[name].get(key))
                changed.append(f"{_label(is_now[name])}: " + "; ".join(_change(key, was, is_now, name) for key in keys))
        lines += _section(f"{kind.capitalize()}: changed", changed, True)
    ours = [
        f"{_label(item)}: "
        + "; ".join(f"{key} {_short(was)} → {_short(item.get(key))}" for key, was in changes.items())
        for item in now["items"].values()
        if (changes := {key: value for key, value in item.get("vanilla", {}).items() if key != "name"})
    ]
    lines += _section("Different from DayZ because of our settings or a mod (without names)", ours, True)
    return "\n".join(lines)


def _versions(old: dict, new: dict) -> list[str]:
    lines = []
    if old and old.get("game_build") != new["game_build"]:
        lines.append(f"- DayZ: build {old.get('game_build')} → {new['game_build']}")
    was = {mod["folder"]: mod["manifest"] for mod in old.get("mods", [])}
    now = {mod["folder"]: mod["manifest"] for mod in new["mods"]}
    for folder in sorted({*was, *now}) if old else ():
        if was.get(folder) != now.get(folder):
            what = "added" if folder not in was else "removed" if folder not in now else "updated"
            lines.append(f"- {folder}: {what}")
    return _section("Versions", [line.removeprefix("- ") for line in lines], True)


def _section(title: str, entries: list[str], wanted: object) -> list[str]:
    if not entries or not wanted:  # everything is new in the first dataset, which needn't be listed
        return []
    lines = [f"## {title} ({len(entries)})", "", *(f"- {entry}" for entry in entries[:MOST])]
    if len(entries) > MOST:
        lines.append(f"- and {len(entries) - MOST} more. The comparison in Git shows them all")
    return [*lines, ""]


def _label(record: dict) -> str:
    return f"{record.get('name') or record.get('title')} ({record['id']})"


def _change(key: str, was: dict, now: dict, name: str) -> str:
    return f"{key} {_short(was[name].get(key))} → {_short(now[name].get(key))}"


def _short(value: object) -> str:
    text = "nothing" if value is None else str(value)
    return text if len(text) <= 120 else f"{text[:117]}..."
