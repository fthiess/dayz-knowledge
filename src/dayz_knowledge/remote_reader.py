"""Runs on the server: reads what the dataset needs, and writes it to its output as a tar file.

fetch.py sends this file through SSH to `python3 -`, so it is a single file without other imports, and works
with the Python of the server. It writes nothing on the server.

It names what it may read. Players' data, the world and passwords are not among it. The last entry of the tar
file is `report.json`. If it is missing, the connection broke off.
"""

import io
import json
import struct
import sys
import tarfile
import time
from pathlib import Path

WANTED = (".bin", ".cpp", ".c", ".csv", ".xml", ".json")
UNWANTED = ("texheaders.bin",)
LARGEST = 30_000_000
GAME = ("addons", "dta", "sakhal", "nasdara")
MISSION = "mpmissions/dayzOffline.enoch"
MISSION_FOLDERS = ("db", "env", "woodrow")
CONFIG = ("mods.toml", "schedule.toml", "loadout.json", "gameplay.json", "REVISION")
COMPRESSED, HEADER = 0x43707273, 0x56657273


def decompress(source, size):
    """LZSS, as in PBO archives."""
    out, at = bytearray(), 0
    while len(out) < size:
        flags = source[at]
        at += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags >> bit & 1:
                out.append(source[at])
                at += 1
                continue
            low, high = source[at], source[at + 1]
            at += 2
            start = len(out) - (low | (high & 0xF0) << 4)
            for _ in range((high & 15) + 3):
                out.append(out[start] if start >= 0 else 32)
                start += 1
                if len(out) >= size:
                    break
    return bytes(out)


def read_archive(file):
    """Give the name and content of each wanted file in a PBO archive, without reading the rest."""

    def text():
        found = bytearray()
        while True:
            letter = file.read(1)
            if not letter:
                raise ValueError("the archive ends too early")
            if letter == b"\0":
                return found.decode("utf-8", "replace")
            found += letter

    prefix, entries = "", []
    while True:
        name = text()
        method, original, _, _, size = struct.unpack("<5I", file.read(20))
        if not name and method == HEADER:
            while True:
                key = text()
                if not key:
                    break
                value = text()
                if key == "prefix":
                    prefix = value
            continue
        if not name:
            break
        entries.append((name, method, original, size))
    position = file.tell()
    for name, method, original, size in entries:
        lower = name.lower()
        if lower.endswith(WANTED) and not lower.endswith(UNWANTED) and size <= LARGEST:
            file.seek(position)
            data = file.read(size)
            if method == COMPRESSED or (original and original != size):
                data = decompress(data, original)
            parts = (prefix + "\\" + name).replace("/", "\\").split("\\")
            yield "/".join(part for part in parts if part and part != ".." and ":" not in part), data
        position += size


def main():
    root, config, versions = (Path(given) for given in sys.argv[1:4])
    package = tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz")
    report = {"skipped": [], "damaged": [], "read": time.strftime("%Y-%m-%d", time.gmtime())}

    def add(name, data):
        entry = tarfile.TarInfo(name)
        entry.size = len(data)
        package.addfile(entry, io.BytesIO(data))

    def version():
        return (versions / "current.json").read_bytes(), (versions / "launches.jsonl").read_bytes()

    before = version()
    installed = json.loads(before[0])
    mods = [mod["folder"] for mod in installed["mods"]]
    for folder in (*GAME, *mods):
        for path in sorted((root / folder).rglob("*")):
            if path.suffix.lower() != ".pbo":
                continue
            try:
                with open(path, "rb") as file:
                    for name, data in read_archive(file):
                        add(f"{folder}/{path.stem}/{name}", data)
            except PermissionError:
                report["skipped"].append(f"{folder}/{path.name}")
            except (ValueError, IndexError, struct.error) as error:
                report["damaged"].append(f"{folder}/{path.name}: {error}")
    mission = root / MISSION
    places = [mission, *(mission / folder for folder in MISSION_FOLDERS)]
    for path in sorted(path for place in places for path in place.glob("*")):
        if path.is_file() and (path.suffix.lower() in (".xml", ".json", ".map") or path.name == "init.c"):
            add(f"mission/{path.relative_to(mission).as_posix()}", path.read_bytes())
    for name in CONFIG:
        if (config / name).is_file():
            add(f"config/{name}", (config / name).read_bytes())
    for path in sorted((config / "profiles").rglob("*.json")):  # the mods' settings that we deploy, not players' data
        add(f"config/{path.relative_to(config).as_posix()}", path.read_bytes())
    add("versions/current.json", before[0])
    add("versions/launch.json", before[1].splitlines()[-1])
    report["changed_meanwhile"] = version() != before
    report["mods"] = mods
    add("report.json", json.dumps(report).encode())
    package.close()


if __name__ == "__main__":
    main()
