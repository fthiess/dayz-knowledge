"""DayZ's configuration files: decoding them, merging them in load order, and looking things up.

Names of classes and properties are case-insensitive throughout. DayZ itself writes both `CfgWeapons` and
`cfgWeapons`. Everything here is stored under the name in lower case; `ConfigClass.name` keeps the original.
"""

import re
import struct
from collections.abc import Iterator

SECTIONS = ("cfgvehicles", "cfgweapons", "cfgmagazines")


class ConfigError(Exception):
    """A configuration file can't be read."""


class ConfigClass:
    """One class: its values, the classes in it, and the name of its parent."""

    __slots__ = ("name", "parent", "values", "appended", "classes", "origin")

    def __init__(self, name: str, parent: str = ""):
        self.name, self.parent = name, parent
        self.values: dict[str, object] = {}
        self.appended: dict[str, list] = {}  # from `name[] += {...}`, for values that are inherited
        self.classes: dict[str, ConfigClass] = {}
        self.origin = ""  # the mod, or "" for DayZ, that defined it first

    def append(self, key: str, more: list) -> None:
        if key in self.values:
            self.values[key] = [*self.values[key], *more]
        else:
            self.appended[key] = [*self.appended.get(key, []), *more]

    def merge(self, other: "ConfigClass", origin: str) -> None:
        """Add a later definition of the same class."""
        for key, value in other.values.items():
            self.values[key] = value
            self.appended.pop(key, None)
        for key, more in other.appended.items():
            self.append(key, more)
        for key, added in other.classes.items():
            mine = self.classes.get(key)
            if mine is None:
                mine = self.classes[key] = ConfigClass(added.name, added.parent)
                mine.origin = origin
            elif added.parent:
                mine.parent = added.parent
            mine.merge(added, origin)


# --- Binary files ("raP")


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def byte(self) -> int:
        self.at += 1
        return self.data[self.at - 1]

    def number(self, form: str) -> int | float:
        self.at += 4
        return struct.unpack_from(form, self.data, self.at - 4)[0]

    def text(self) -> str:
        end = self.data.index(0, self.at)
        found = self.data[self.at : end].decode("utf-8", "replace")
        self.at = end + 1
        return found

    def count(self) -> int:
        value = shift = 0
        while True:
            byte = self.byte()
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value

    def value(self, kind: int) -> object:
        if kind in (0, 4):
            return self.text()
        if kind == 1:
            return round(self.number("<f"), 6)
        if kind == 2:
            return self.number("<i")
        if kind == 3:
            return self.array()
        raise ConfigError(f"unknown kind of value {kind}")

    def array(self) -> list:
        return [self.value(self.byte()) for _ in range(self.count())]

    def body(self, name: str, offset: int) -> ConfigClass:
        back, self.at = self.at, offset
        found = ConfigClass(name, self.text())
        for _ in range(self.count()):
            entry = self.byte()
            if entry == 0:
                inner = self.text()
                place = int(self.number("<I"))
                found.classes[inner.lower()] = self.body(inner, place)
            elif entry == 1:
                kind = self.byte()
                key = self.text().lower()
                found.values[key] = self.value(kind)
            elif entry == 2:
                key = self.text().lower()
                found.values[key] = self.array()
            elif entry in (3, 4):  # a class that is defined elsewhere, or is deleted
                self.text()
            elif entry == 5:
                self.number("<I")
                key = self.text().lower()
                found.append(key, self.array())
            else:
                raise ConfigError(f"unknown kind of entry {entry}")
        self.at = back
        return found


def read_binary(data: bytes) -> ConfigClass:
    if data[:4] != b"\0raP":
        raise ConfigError("not a binary configuration file")
    try:
        return _Reader(data).body("", 16)
    except (IndexError, ValueError, struct.error) as error:
        raise ConfigError(f"damaged: {error}") from error


# --- Text files

_TOKEN = re.compile(
    r'\s+|//[^\n]*|/\*.*?\*/|(?P<text>"(?:[^"]|"")*")|(?P<sign>\+=|[{}\[\]=;:,])|(?P<word>[^\s{}\[\]=;:,"]+)',
    re.DOTALL,
)


def _tokens(text: str) -> list[str]:
    found, at = [], 0
    while at < len(text):
        match = _TOKEN.match(text, at)
        if not match:
            raise ConfigError(f"can't be understood at: {text[at : at + 40]!r}")
        if match.lastgroup:
            found.append(match[0])
        at = match.end()
    return found


def _literal(words: list[str]) -> object:
    if len(words) == 1 and words[0].startswith('"'):
        return words[0][1:-1].replace('""', '"')
    joined = " ".join(words)
    for convert in (int, float):
        try:
            return convert(joined)
        except ValueError:
            pass
    return joined


class _TextParser:
    def __init__(self, text: str):
        self.tokens, self.at = _tokens(text), 0

    def next(self, *expected: str) -> str:
        if self.at >= len(self.tokens):
            raise ConfigError("ends too early")
        token = self.tokens[self.at]
        if expected and token not in expected:
            raise ConfigError(f"{' or '.join(expected)} expected, not {token}")
        self.at += 1
        return token

    def body(self, found: ConfigClass, end: str | None) -> ConfigClass:
        while True:
            if end is None and self.at == len(self.tokens):
                return found
            token = self.next()
            if token == end:
                return found
            if token == ";":
                continue
            if token.startswith("#"):
                raise ConfigError("has commands for a preprocessor, which aren't supported")
            if token.lower() == "class":
                name, parent, sign = self.next(), "", self.next(":", "{", ";")
                if sign == ":":
                    parent, sign = self.next(), self.next("{", ";")
                if sign == "{":
                    found.classes[name.lower()] = self.body(ConfigClass(name, parent), "}")
            elif token.lower() == "delete":
                self.next()
            else:
                self.assignment(found, token.lower())

    def assignment(self, found: ConfigClass, key: str) -> None:
        sign = self.next("[", "=")
        if sign == "=":
            found.values[key] = _literal(self.until(";"))
            return
        self.next("]")
        sign = self.next("=", "+=")
        self.next("{")
        values = self.array()
        if sign == "=":
            found.values[key] = values
        else:
            found.append(key, values)

    def until(self, *ends: str) -> list[str]:
        words = []
        while self.tokens[self.at : self.at + 1] and self.tokens[self.at] not in ends:
            words.append(self.next())
        return words

    def array(self) -> list:
        values = []
        while True:
            token = self.next()
            if token == "}":
                return values
            if token == "{":
                values.append(self.array())
            elif token != ",":
                self.at -= 1
                values.append(_literal(self.until(",", "}")))


def read_text(text: str) -> ConfigClass:
    return _TextParser(text.lstrip("\ufeff")).body(ConfigClass(""), None)


def read_config(data: bytes) -> ConfigClass:
    if data[:4] == b"\0raP":
        return read_binary(data)
    return read_text(data.decode("utf-8", "replace"))


# --- Load order


def load_order(files: list[ConfigClass]) -> list[int]:
    """Sort files so that each comes after the addons it requires, and otherwise stay with the given order."""
    provider: dict[str, int] = {}
    for number, file in enumerate(files):
        for name in _patches(file):
            provider.setdefault(name, number)
    done: dict[int, bool] = {}
    order: list[int] = []

    def visit(number: int) -> None:
        if number in done:  # finished, or a circle, which DayZ tolerates too
            return
        done[number] = False
        for patch in _patches(files[number]).values():
            for needed in patch.values.get("requiredaddons", []):
                if str(needed).lower() in provider:
                    visit(provider[str(needed).lower()])
        done[number] = True
        order.append(number)

    for number in range(len(files)):
        visit(number)
    return order


def _patches(file: ConfigClass) -> dict[str, ConfigClass]:
    section = file.classes.get("cfgpatches")
    return section.classes if section else {}


# --- Looking things up


class View:
    """A class together with what it inherits."""

    __slots__ = ("node", "parent", "_outer")

    def __init__(self, node: ConfigClass, parent: "View | None", outer):
        self.node, self.parent, self._outer = node, parent, outer

    def value(self, key: str, default: object = None) -> object:
        found = self._value(key)
        return default if found is None else found

    def _value(self, key: str) -> object:
        if key in self.node.values:
            return self.node.values[key]
        inherited = self.parent._value(key) if self.parent else None
        if key in self.node.appended:
            return [*(inherited or []), *self.node.appended[key]]
        return inherited

    def child(self, key: str) -> "View | None":
        """A class in this one. It only inherits from what it names, like every class."""
        node = self.node.classes.get(key)
        inherited = self.parent.child(key) if self.parent else None
        if node is None:
            return inherited
        if not node.parent:
            return View(node, None, self._find)
        wanted = node.parent.lower()
        parent = inherited if wanted == key else self._find(wanted)
        return View(node, parent, self._find)

    def _find(self, name: str) -> "View | None":
        return self.child(name) or (self._outer(name) if self._outer else None)

    def at(self, *path: str) -> "View | None":
        found: View | None = self
        for key in path:
            found = found.child(key) if found else None
        return found

    def deep(self, *path: str, default: object = None) -> object:
        """A value in a class in this class."""
        view = self.at(*path[:-1])
        return view.value(path[-1], default) if view else default

    def children(self) -> dict[str, "View"]:
        names = dict(self.parent.children()) if self.parent else {}
        names.update(dict.fromkeys(self.node.classes))
        return {name: view for name in names if (view := self.child(name))}


class Config:
    """All configuration files, merged."""

    def __init__(self) -> None:
        self.root = ConfigClass("")
        self._views: dict[tuple[str, str], View | None] = {}

    def add(self, file: ConfigClass, origin: str = "") -> None:
        self.root.merge(file, origin)
        self._views.clear()

    def view(self, section: str, name: str) -> View | None:
        key = (section, name.lower())
        if key not in self._views:
            self._views[key] = None  # a class that inherits from itself ends here
            node = self.root.classes.get(section)
            node = node.classes.get(key[1]) if node else None
            if node:
                parent = self.view(section, node.parent) if node.parent else None
                self._views[key] = View(node, parent, lambda wanted: self.view(section, wanted))
        return self._views[key]

    def item(self, name: str) -> View | None:
        """An item, wherever it is defined."""
        for section in SECTIONS:
            if found := self.view(section, name):
                return found
        return None

    def names(self, *sections: str) -> Iterator[str]:
        for section in sections:
            node = self.root.classes.get(section)
            yield from node.classes if node else ()


def ancestors(view: View | None) -> list[str]:
    """The names of a class and everything it inherits from, in lower case."""
    found = []
    while view:
        found.append(view.node.name.lower())
        view = view.parent
    return found
