"""dayz-knowledge: builds the dataset about DayZ from the files of our server."""

import argparse
import sys
import tomllib
from pathlib import Path

from . import fetch as fetching
from .articles import ArticleError, check, fill, read_articles, read_notes
from .configs import ConfigError
from .extract import extract, read_sources
from .loot import LootError
from .pack import pack
from .places import MapError
from .report import report
from .scripts import ScriptError
from .store import read_facts, read_json, read_manifest, read_toml, write_facts, write_json
from .verify import verify

PROBLEMS = (
    ArticleError, fetching.FetchError, ConfigError, LootError, MapError, ScriptError, ValueError, KeyError, OSError,
)  # fmt: skip


class Workplace:
    """The paths in the data repository, from settings.toml."""

    def __init__(self, settings: Path):
        if not settings.exists():
            raise ValueError(f"{settings} is missing. Copy settings.example.toml and fill it in.")
        found = tomllib.loads(settings.read_text(encoding="utf-8"))
        self.data = (settings.parent / found["data"]).resolve()
        self.server: dict = found.get("server", {})
        if not self.data.is_dir():
            raise ValueError(f"{self.data} doesn't exist. Clone the data repository there.")
        self.facts, self.snapshots = self.data / "facts", self.data / "snapshots"
        self.articles, self.states = self.data / "articles", self.facts / "articles.json"
        self.database, self.report = self.data / "build/dayz.db", self.data / "build/report.md"

    def snapshot(self, chosen: Path | None) -> Path:
        files = sorted(self.snapshots.glob("*.tar.gz"), key=lambda file: file.stat().st_mtime)
        if not chosen and not files:
            raise ValueError("There is no snapshot yet. Run `dayz-knowledge fetch`.")
        return chosen or files[-1]

    def aliases(self) -> dict:
        return read_toml(self.data / "aliases.toml").get("aliases", {})

    def place_aliases(self) -> dict:
        return read_toml(self.data / "aliases.toml").get("places", {})

    def fetch(self) -> Path:
        folders = [self.server[key] for key in ("game", "config", "versions")]
        return fetching.fetch(self.server["host"], folders, self.snapshots)


def do_fetch(place: Workplace, args: argparse.Namespace) -> int:
    if args.dry_run:
        print(f"Would read from {place.server['host']} into {place.snapshots}")
        return 0
    file = place.fetch()
    print(f"Snapshot: {file.name}")
    for name in fetching.check_report(fetching.unpack(file.read_bytes()))["skipped"]:
        print(f"  skipped, because it isn't readable: {name}")
    return 0


def do_extract(place: Workplace, args: argparse.Namespace) -> int:
    file = place.snapshot(args.snapshot)
    files = fetching.unpack(file.read_bytes())
    fetching.check_report(files)
    sources = read_sources(files)
    (facts, unknown), manifest = extract(files, sources), fetching.manifest(files)
    counts = ", ".join(f"{len(records):,} {kind}" for kind, records in facts.items())
    print(f"Facts: {counts}, from {file.name}")
    before, old = read_facts(place.facts), read_manifest(place.facts)
    problems = verify(facts, before, unknown, read_toml(place.data / "known.toml"), place.aliases())
    for problem in problems:
        print(f"  wrong: {problem}", file=sys.stderr)
    if problems and not args.accept:
        print("Nothing was changed. --accept uses these facts anyway.", file=sys.stderr)
        return 1
    articles = [*read_articles(place.articles), *read_notes(place.articles)]
    for article in articles:
        fill(article.body, facts)  # a fact that is missing stops here, before anything is written
    states = check(articles, files, sources, read_json(place.states))
    _tell_states(states)
    if args.dry_run:
        print("Nothing was written, because of --dry-run.")
        return 0
    write_json(place.states, states)
    if old.get("contents") == manifest["contents"]:
        manifest["read"] = old["read"]  # so that nothing changes if nothing has changed
    write_facts(place.facts, facts, manifest)
    if facts == before and place.report.exists():
        print(f"Nothing has changed since the last time. {place.report} still says what changed then.")
        return 0
    place.report.parent.mkdir(exist_ok=True)
    place.report.write_text(report(before, facts, old, manifest), encoding="utf-8", newline="\n")
    print(f"What has changed: {place.report}")
    return 0


def _tell_states(states: dict[str, dict]) -> None:
    for name, state in states.items():
        if "wrong" in state:
            print(f"Article {name} is outdated. No longer true: {'; '.join(state['wrong'])}")
        elif state["state"] != "current":
            print(f"Article {name} has to be checked, because one of its sources has changed.")
        if "modified_by_mods" in state:
            print(
                f"Article {name}: mods change {', '.join(state['modified_by_mods'])}. Does it take that into account?"
            )


def do_pack(place: Workplace, args: argparse.Namespace) -> int:
    facts = read_facts(place.facts)
    if not facts["items"]:
        raise ValueError("There are no facts yet. Run `dayz-knowledge update`.")
    if args.dry_run:
        print(f"Would write {place.database}")
        return 0
    states = read_json(place.states)
    articles, notes = (
        [(each, fill(each.body, facts), states.get(each.name, {})) for each in read(place.articles)]
        for read in (read_articles, read_notes)
    )
    pack(
        facts,
        read_toml(place.data / "known.toml"),
        place.aliases(),
        read_manifest(place.facts),
        place.database,
        articles,
        place.place_aliases(),
        notes,
    )
    print(f"Database: {place.database}, {place.database.stat().st_size / 1e6:.1f} MB")
    return 0


def do_update(place: Workplace, args: argparse.Namespace) -> int:
    if args.dry_run:
        print(f"Would read from {place.server['host']}. Nothing is read in a dry run, so changes there aren't noticed.")
        if not any(place.snapshots.glob("*.tar.gz")):
            return 0
        print("What follows is about the newest snapshot.")
        return do_extract(place, args)
    return do_fetch(place, args) or do_extract(place, args) or do_pack(place, args)


def do_check(place: Workplace, args: argparse.Namespace) -> int:
    """Compares versions only. It doesn't read the game's files again."""
    manifest = read_manifest(place.facts)
    versions = place.server["versions"]
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        place.server["host"],
        f"cat {versions}/current.json; tail -n 1 {versions}/launches.jsonl",
    ]
    changes = fetching.compare_versions(manifest, fetching.run(command).decode())
    for change in changes:
        print(change)
    print("Run `dayz-knowledge update`." if changes else "The dataset is up to date.")
    return 1 if changes else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dayz-knowledge", description=__doc__)
    parser.add_argument("--settings", type=Path, default=Path("settings.toml"), help="default: settings.toml here")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, action, text in (
        ("update", do_update, "fetch, extract and pack. This is all you normally need"),
        ("fetch", do_fetch, "read the files from the server into a snapshot"),
        ("extract", do_extract, "turn a snapshot into facts, and check them"),
        ("pack", do_pack, "build the database for agents from the facts"),
        ("check", do_check, "say whether the server has changed since then"),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(action=action, snapshot=None)
        if name != "check":
            command.add_argument("--dry-run", action="store_true", help="write nothing")
        if name in ("update", "extract"):
            command.add_argument("--accept", action="store_true", help="use the facts although a check fails")
        if name == "extract":
            command.add_argument("--snapshot", type=Path, help="default: the newest one")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    try:
        return args.action(Workplace(args.settings), args)
    except PROBLEMS as error:
        what = f"{error} is missing" if isinstance(error, KeyError) else error
        print(f"Error: {what}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
