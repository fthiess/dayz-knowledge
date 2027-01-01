"""Reads the sources from the server into a snapshot, a tar file with a name that says what it describes."""

import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

READER = Path(__file__).with_name("remote_reader.py")
KEPT = 3
TIME_LIMIT = 600  # seconds. Reading takes ten, but somebody may have to approve the connection first


class FetchError(Exception):
    """The sources can't be read. The message says why."""


def fetch(host: str, folders: list[str], destination: Path, python: str = "python3") -> Path:
    """Read everything through SSH. `folders` are the game's, our configuration's and the version record's."""
    command = ["ssh", "-o", "BatchMode=yes", host, f"nice -n 19 {python} - {' '.join(folders)}"]
    return store(run(command, READER.read_bytes()), destination)


def run(command: list[str], given: bytes = b"") -> bytes:
    """Run SSH. What it says goes straight to the screen: Tailscale, for one, can ask for an approval there and wait."""
    try:
        done = subprocess.run(command, input=given, stdout=subprocess.PIPE, timeout=TIME_LIMIT)
    except subprocess.TimeoutExpired as error:
        raise FetchError(f"The server gave no answer within {TIME_LIMIT // 60} minutes.") from error
    if done.returncode:
        raise FetchError("Reading from the server failed. The reason is above.")
    return done.stdout


def store(data: bytes, destination: Path) -> Path:
    files = unpack(data)
    check_report(files)
    launch = json.loads(files["versions/launch.json"])
    revision = files.get("config/REVISION", b"").decode().strip()
    if revision and launch.get("repo_commit") != revision:
        raise FetchError(
            "The server has newer settings than it is running with. They take effect at its next restart: "
            "run this again after that."
        )
    destination.mkdir(parents=True, exist_ok=True)
    build = json.loads(files["versions/current.json"])["server_build"]
    path = destination / f"{build}-{contents(files)[:12]}.tar.gz"
    path.write_bytes(data)
    for old in sorted(destination.glob("*.tar.gz"), key=lambda file: file.stat().st_mtime)[:-KEPT]:
        old.unlink()
    return path


def unpack(data: bytes) -> dict[str, bytes]:
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as package:
            return {entry.name: package.extractfile(entry).read() for entry in package if entry.isfile()}
    except (tarfile.TarError, EOFError, OSError) as error:
        raise FetchError(f"The snapshot is incomplete: {error}") from error


def check_report(files: dict[str, bytes]) -> dict:
    if "report.json" not in files:
        raise FetchError("The snapshot is incomplete: the connection broke off.")
    report = json.loads(files["report.json"])
    if report["changed_meanwhile"]:
        raise FetchError("The server was started or updated while it was read. Run this again.")
    if report["damaged"]:
        raise FetchError(f"Archives that can't be read: {'; '.join(report['damaged'])}")
    return report


def contents(files: dict[str, bytes]) -> str:
    """A hash of everything that matters for the dataset, so not of when the server was started."""
    total = hashlib.sha256()
    for name in sorted(files):
        if not name.startswith(("versions/", "report.json")):
            total.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return total.hexdigest()


def manifest(files: dict[str, bytes]) -> dict:
    """What the snapshot describes."""
    current = json.loads(files["versions/current.json"])
    report = json.loads(files["report.json"])
    return {
        "contents": contents(files),
        "game_build": current["server_build"],
        "mods": [{key: mod[key] for key in ("folder", "id", "manifest")} for mod in current["mods"]],
        "read": report["read"],
        "server_commit": json.loads(files["versions/launch.json"]).get("repo_commit"),
        "skipped": report["skipped"],
    }


def compare_versions(manifest: dict, answer: str) -> list[str]:
    """What is different on the server now. `answer` is current.json and the last line of launches.jsonl."""
    current, end = json.JSONDecoder().raw_decode(answer.lstrip())
    launch = json.loads(answer.lstrip()[end:])
    changes = []
    if manifest.get("game_build") != current["server_build"]:
        changes.append(f"DayZ has been updated to build {current['server_build']}.")
    was = {mod["folder"]: mod["manifest"] for mod in manifest.get("mods", [])}
    now = {mod["folder"]: mod["manifest"] for mod in current["mods"]}
    changes += [f"{folder} has changed." for folder in sorted({*was, *now}) if was.get(folder) != now.get(folder)]
    if manifest.get("server_commit") != launch.get("repo_commit"):
        changes.append("The server runs with other settings.")
    return changes
