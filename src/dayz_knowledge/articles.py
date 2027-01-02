"""Articles about mechanics: reading them, and finding out whether the game still works as they say.

An article is a Markdown file that starts with TOML between two lines of `+++`:

    +++
    title = "Cholera"
    aliases = ["dirty water sickness"]

    [[claims]]
    says = "Vomiting costs 450 water"
    file = "scripts/4_World/.../Cholera.c"
    text = "WATER_DRAIN_FROM_VOMIT = 450"

    [[claims]]
    says = "A filter lasts 150 units"
    item = "GasMask_Filter"
    key = ["varquantitymax"]
    is = 150
    +++

A claim names a passage in a script or another text file, or a value in the configuration of an item, or of
something else if it names the `section`, such as "cfgAmmo". In the text, {items/Rope/name} stands for a fact.
"""

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .extract import Sources
from .scripts import without_comments
from .store import Facts

CURRENT, CHANGED, OUTDATED = "current", "to be checked", "outdated"


class ArticleError(Exception):
    """An article isn't written as it has to be."""


@dataclass
class Article:
    name: str  # of the file
    title: str
    aliases: list[str]
    claims: list[dict]
    body: str
    problems: list[str] = field(default_factory=list)


def read_articles(folder: Path) -> list[Article]:
    return [read_article(file.stem, file.read_text(encoding="utf-8")) for file in sorted(folder.glob("*.md"))]


def read_article(name: str, text: str) -> Article:
    parts = re.split(r"^\+\+\+\s*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) != 3 or parts[0].strip():
        raise ArticleError(f"{name}: has to start with its description between two lines of +++")
    try:
        found = tomllib.loads(parts[1])
    except tomllib.TOMLDecodeError as error:
        raise ArticleError(f"{name}: {error}") from error
    if not found.get("title") or not found.get("claims"):
        raise ArticleError(f"{name}: needs a title and claims")
    _verify_claims(name, found["claims"])
    return Article(name, found["title"], found.get("aliases", []), found["claims"], parts[2].strip())


def read_notes(folder: Path) -> list[Article]:
    """Sentences for the entries of items, from notes.toml. Each is treated as a tiny article.

    [[notes]]
    items = ["Rope", "Rope_Long"]    # their classes, which become the aliases here
    text = "It can't be used for climbing."
    claims = [{says = "...", file = "...", text = "..."}]
    """
    file = folder / "notes.toml"
    try:
        notes = tomllib.loads(file.read_text(encoding="utf-8")).get("notes", []) if file.exists() else []
    except tomllib.TOMLDecodeError as error:
        raise ArticleError(f"notes.toml: {error}") from error
    found = []
    for note in notes:
        if not note.get("items") or not note.get("text") or not note.get("claims"):
            raise ArticleError(f"notes.toml: a note needs items, text and claims: {note}")
        name = f"note on {note['items'][0]}"
        if any(other.name == name for other in found):
            raise ArticleError(f"notes.toml: {note['items'][0]} is the first item of two notes")
        _verify_claims(name, note["claims"])
        found.append(Article(name, "", note["items"], note["claims"], note["text"]))
    return found


def _verify_claims(name: str, claims: list[dict]) -> None:
    for claim in claims:
        if not claim.get("says") or not ({"file", "text"} <= claim.keys() or {"item", "key", "is"} <= claim.keys()):
            raise ArticleError(f"{name}: a claim needs `says`, and either `file` and `text`, or `item`, `key` and `is`")


def check(articles: list[Article], files: dict[str, bytes], sources: Sources, before: dict) -> dict[str, dict]:
    """The state of each article. `before` has the states of the last time, with the hashes of the sources.

    A source that has changed keeps an article in the state "to be checked" until somebody confirms it, by
    deleting its entry in articles.json.
    """
    texts: dict[str, str] = {}
    found = {}
    for article in articles:
        hashes, wrong = {}, []
        for claim in article.claims:
            if "item" in claim:
                section = claim.get("section")  # of the configuration, if it is no item, such as cfgammo
                view = (
                    sources.config.view(section.lower(), claim["item"])
                    if section
                    else sources.config.item(claim["item"])
                )
                value = view.deep(*(key.lower() for key in claim["key"])) if view else None
                hashes[f"{claim['item']}/{'/'.join(claim['key'])}"] = str(value)
                if value != claim["is"]:
                    wrong.append(claim["says"])
                continue
            name = claim["file"]
            if name not in texts:
                texts[name] = _script(files, name)
            hashes[name] = hashlib.sha256(texts[name].encode()).hexdigest()[:16]
            if _tight(claim["text"]) not in texts[name]:
                wrong.append(claim["says"])
        modified = sorted(
            entry.name
            for entry in sources.scripts.classes.values()
            if entry.modified_by and any(claim.get("file") == entry.file for claim in article.claims)
        )
        # A source that the article didn't name before is new to the article, not changed by the game
        old = before.get(article.name, {}).get("sources", {})
        confirmed = {name: old.get(name, value) for name, value in hashes.items()}
        state = OUTDATED if wrong else CHANGED if confirmed != hashes else CURRENT
        found[article.name] = {"state": state, "sources": confirmed if state == CHANGED else hashes}
        if wrong:
            found[article.name]["wrong"] = wrong
        if modified:
            found[article.name]["modified_by_mods"] = modified
    return found


def _script(files: dict[str, bytes], name: str) -> str:
    """A source without comments and white space, so that a line that is switched off doesn't count."""
    if name not in files:
        return ""
    text = files[name].decode("utf-8", "replace")
    return _tight(without_comments(text) if name.endswith(".c") else text)


def _tight(text: str) -> str:
    return re.sub(r"\s", "", text)


def fill(text: str, facts: Facts) -> str:
    """Replace references such as {items/Rope/name} by the facts."""
    return re.sub(r"\{([^{}]+)\}", lambda match: _fact(match[1], facts), text)


def _fact(path: str, facts: Facts) -> str:
    kind, _, rest = path.partition("/")
    # Some identifiers contain a slash themselves
    names = (name for name in facts.get(kind, {}) if rest == name or rest.startswith(f"{name}/"))
    name = max(names, key=len, default=None)
    if name is None:
        raise ArticleError(f"{{{path}}}: there is no such record")
    value, keys = facts[kind][name], rest[len(name) :].strip("/")
    for key in keys.split("/") if keys else ():
        if isinstance(value, list):
            value = value[int(key)]
        elif key in value:
            value = value[key]
        elif key == "loot":  # a record leaves out what it doesn't have
            return "nothing, it isn't loot"
        else:
            raise ArticleError(f"{{{path}}}: the record has no {key}")
    return f"{value:g}" if isinstance(value, float) else str(value)
