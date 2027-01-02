"""DayZ's scripts (Enforce Script): which recipes are active, and a few facts that are only written in code.

This doesn't run scripts. It recognizes the few forms in which DayZ and the mods write such facts, and says so
when something has another form.
"""

import re
from dataclasses import dataclass, field

_COMMENT_OR_TEXT = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
_CLASS = re.compile(r"\b(modded\s+)?class\s+(\w+)(?:\s*<[^>{]*>)?\s*(?:(?:extends|:)\s*(\w+)[^{;]*)?\{")
_METHOD = re.compile(r"\b(?!else\b|return\b|new\b)\w+(?:\s*<[^>;{}]*>)?\s+(\w+)\s*\(([^(){};]*)\)\s*\{")
_ENOUGH = 30  # classes between a class and its most distant ancestor


def without_comments(text: str) -> str:
    """Remove comments in one pass, so that a mark inside a text or another comment means nothing."""
    return _COMMENT_OR_TEXT.sub(lambda found: found[0] if found[0][0] == '"' else " ", text)


def _block(masked: str, start: int) -> int:
    """Where the block ends whose opening brace is just before `start`."""
    depth = 1
    for brace in re.compile(r"[{}]").finditer(masked, start):
        depth += 1 if brace[0] == "{" else -1
        if not depth:
            return brace.start()
    return len(masked)


def _masked(text: str) -> str:
    """The same text with the contents of its strings blanked, for finding braces."""
    return re.sub(r'"(?:\\.|[^"\\\n])*"', lambda found: '"' + " " * (len(found[0]) - 2) + '"', text)


@dataclass
class ScriptClass:
    name: str
    parent: str
    # What each definition adds: the first one, then one for each `modded class`, in load order
    layers: list[dict[str, str]] = field(default_factory=list)
    file: str = ""
    modified_by: list[str] = field(default_factory=list)  # files of mods


class Scripts:
    def __init__(self) -> None:
        self.classes: dict[str, ScriptClass] = {}
        # What the mods' settings files say, by the name in lower case. Scripts refer to these names
        self.settings: dict[str, object] = {}

    def add(self, text: str, file: str = "") -> None:
        text = without_comments(text)
        masked = _masked(text)
        at = 0
        while match := _CLASS.search(masked, at):
            end = at = _block(masked, match.end())
            methods = self._methods(text, masked, match.end(), end)
            known = self.classes.get(match[2].lower())
            if known and match[1]:
                known.layers.append(methods)
                known.modified_by.append(file)
            elif known:  # a mod that modifies it was read before, or the same file exists twice
                known.parent, known.file = match[3] or "", file
                known.layers.insert(0, methods)
            else:
                found = ScriptClass(match[2], match[3] or "", [methods], file)
                self.classes[match[2].lower()] = found

    @staticmethod
    def _methods(text: str, masked: str, start: int, end: int) -> dict[str, str]:
        found, at = {}, start
        while (match := _METHOD.search(masked, at, end)) and match.end() <= end:
            at = _block(masked, match.end())
            found[match[1].lower()] = text[match.end() : at]
        return found

    def chain(self, name: str) -> list[ScriptClass]:
        """The class and what it inherits from."""
        found: list[ScriptClass] = []
        while (entry := self.classes.get(name.lower())) and len(found) < _ENOUGH:
            found.append(entry)
            name = entry.parent
        return found

    def method(self, name: str, method: str) -> str | None:
        """The body that runs when this method of a class is called."""
        for entry in self.chain(name):
            for layer in reversed(entry.layers):
                if method.lower() in layer:
                    return layer[method.lower()]
        return None

    def expanded(self, name: str, method: str) -> str:
        """All bodies that run, if each calls the one before it at its beginning, as is usual."""
        bodies = [
            layer[method.lower()]
            for entry in self.chain(name)
            for layer in reversed(entry.layers)
            if method.lower() in layer
        ]
        needed = []
        for body in bodies:
            needed.append(body)
            if not re.search(rf"\bsuper\s*\.\s*{method}\s*\(", body, re.IGNORECASE):
                break
        return "\n".join(reversed(needed))


# --- Recipes

_TRIVIAL = ("", "returntrue;")
_SETTING = re.compile(r"\bm_(\w+)\s*\[\s*(\d)\s*\]\s*=\s*([^;]+);")
_NAME = re.compile(r"\bm_Name\s*=\s*([^;]+);")
_INGREDIENT = re.compile(r"\b(Insert|Remove)Ingredient(?:Ex)?\s*\(\s*(\d)\s*,\s*([^,)]+(?:\(\))?)")
_RESULT = re.compile(r"\bAddResult\s*\(\s*([^;]+?)\s*\)\s*;")
_LOCAL = re.compile(r"\b(?:int|float|bool|string)\s+(\w+)\s*=\s*([^;]+);")
_SWITCH = re.compile(r"\.\s*(\w+)\s*\(\s*\)")
_USES_UP = re.compile(r"\.\s*(AddQuantity|SetQuantity|Delete\w*|Server\w*AmmoCount)\s*\(|\bObjectDelete\s*\(")
_REGISTER = re.compile(r'\bRegisterRecipe\s*\(\s*new\s+(\w+)|\bUnregisterRecipe\s*\(\s*"(\w+)"')


def active_recipes(scripts: Scripts) -> list[str]:
    """The names of all recipes that the game registers. Many more are defined."""
    active: dict[str, None] = {}
    for manager in ("PluginRecipesManagerBase", "PluginRecipesManager"):
        entry = scripts.classes.get(manager.lower())
        for layer in entry.layers if entry else ():
            for body in layer.values():
                for new, old in _REGISTER.findall(body):
                    if new and new.lower() in scripts.classes:
                        active[scripts.classes[new.lower()].name] = None
                    elif new:
                        raise ScriptError(f"the recipe {new} is registered, but defined nowhere")
                    else:
                        active.pop(old, None)
    return sorted(active)


class ScriptError(Exception):
    """A script says something that can't be understood, although it has to be."""


def recipe(scripts: Scripts, name: str) -> dict:
    """What a recipe needs and gives. Amounts that depend on a mod's settings are `None`."""
    body = scripts.expanded(name, "Init")
    for variable, value in _LOCAL.findall(body):
        if _value(scripts, name, value) is not None:
            body = re.sub(rf"\b{variable}\b(?!\s*=)", lambda _, value=value: value.strip(), body)
    settings = {(key.lower(), int(at)): _value(scripts, name, value) for key, at, value in _SETTING.findall(body)}
    sides: dict[int, list[str]] = {0: [], 1: []}
    for action, side, value in _INGREDIENT.findall(body):
        item = _value(scripts, name, value)
        if not isinstance(item, str):
            raise ScriptError(f"{name}: the ingredient {value} can't be understood")
        listed = sides[int(side)]
        if action == "Remove":
            listed[:] = [other for other in listed if other != item]
        elif item not in listed:
            listed.append(item)
    ingredients = []
    for side, items in sides.items():
        least = settings.get(("minquantityingredient", side), -1)
        change = settings.get(("ingredientaddquantity", side), 0)
        ingredients.append(
            {
                "any_of": items,
                "at_least": None if least is None else max(least, 0),
                "uses": None if change is None else max(-change, 0),
                "used_up": bool(settings.get(("ingredientdestroy", side), False)),
                "damage": max(-(settings.get(("ingredientaddhealth", side)) or 0), 0),
            }
        )
    results = []
    for at, value in enumerate(_RESULT.findall(body)):
        item = _value(scripts, name, value)
        if not isinstance(item, str):
            raise ScriptError(f"{name}: the result {value} can't be understood")
        amount = settings.get(("resultsetquantity", at), -1)
        result = {"item": item, "amount": None if amount is None or amount < 0 else amount}
        if (settings.get(("resultinheritscolor", at)) or 0) >= 0 and ("resultinheritscolor", at) in settings:
            result["any_color"] = True  # the color of an ingredient is added to the name
        results.append(result)
    title = _NAME.search(body)
    condition = re.sub(r"\s+", " ", scripts.expanded(name, "CanDo")).strip()
    done = scripts.expanded(name, "Do")
    return {
        "id": name,
        "title": _value(scripts, name, title[1]) if title else None,
        "ingredients": ingredients,
        "results": results,
        "switched_off": any(scripts.settings.get(switch.lower()) is False for switch in _SWITCH.findall(condition)),
        "condition": None if condition.replace(" ", "") in _TRIVIAL else condition,
        "amounts_in_code": bool(_USES_UP.search(done)),
        "mentioned": sorted(set(re.findall(r'"(\w+)"', done))),
    }


def _value(scripts: Scripts, owner: str, text: str) -> object:
    """A literal, or what a method of the same class returns, if that is a literal or a mod's setting."""
    text = text.strip()
    if match := re.fullmatch(r'"([^"]*)"', text):
        return match[1]
    if text in ("true", "false"):
        return text == "true"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d*\.\d+f?", text):
        return float(text.rstrip("f"))
    if match := re.fullmatch(r"(-?)\s*(\w+)\s*\(\s*\)", text):
        body = scripts.method(owner, match[2]) or ""
        returned = re.findall(r"\breturn\s+([^;]+);", body)
        value = _value(scripts, owner, returned[0]) if len(returned) == 1 else None
        if returned and (setting := re.fullmatch(r"\w+\s*\.\s*(\w+)", returned[-1].strip())):
            value = scripts.settings.get(setting[1].lower())  # the last one. Before it is the default
        return -value if match[1] and isinstance(value, (int, float)) else value
    return None


# --- Other facts


def opened_items(scripts: Scripts) -> dict[str, str]:
    """Which item a closed can turns into when it is opened."""
    found = {}
    for entry in scripts.classes.values():
        body = scripts.method(entry.name, "Open") or ""
        if match := re.search(r'ReplaceEdibleWithNew\s*\(\s*"(\w+)"', body):
            found[entry.name.lower()] = match[1]
    return found


def stays_infected(scripts: Scripts, name: str) -> bool:
    """Whether cooking can leave germs in the meat, as with wolves. Ordinary meat loses them in Cooking.c."""
    body = scripts.method(name, "HandleFoodStageChangeAgents") or ""
    return bool(re.search(r"RandomFloat01\(\).*?\|=\s*eAgents\.", body, re.DOTALL))


def can_be_eaten(scripts: Scripts, classes: list[str]) -> bool:
    """Whether a player can eat or drink it as it is. A whole fish has a nutritional value, but must be cut up first.

    `classes` are the item and what it inherits from. The first one that has a script decides.
    """
    name = next((name for name in classes if name in scripts.classes), "")
    actions = scripts.expanded(name, "SetActions")
    return bool(re.search(r"\bAddAction\s*\(\s*Action(Eat|Drink|Consume|TakeTablet)", actions))


def attachment_rules(scripts: Scripts) -> tuple[dict[str, list[str]], set[str]]:
    """Rules about what can be attached, beyond the slots. Both by the class in lower case.

    The first are attachments that only fit on certain things, with the classes of those. The second are classes
    with any other rule, which would have to be read by somebody.
    """
    only_on, other = {}, set()
    for name, entry in scripts.classes.items():
        for method in ("canreceiveattachment", "canputasattachment"):
            # The last definition counts. It is that of a mod, if one has changed the rule
            body = next((layer[method] for layer in reversed(entry.layers) if method in layer), "")
            body = re.sub(r"\s", "", body)
            body = re.sub(r"if\(!super\.CanPutAsAttachment\(parent\)\)\{?returnfalse;\}?", "", body)
            if re.fullmatch(r'(if\(parent\.IsKindOf\("\w+"\)\)(\{returntrue;\}|returntrue;))+returnfalse;', body):
                only_on[name] = re.findall(r'IsKindOf\("(\w+)"', body)
            elif body not in _TRIVIAL:
                other.add(name)
    return only_on, other


def mentioned_items(scripts: Scripts) -> dict[str, set[str]]:
    """Items that are named by something that a player does or harvests, such as making a rope belt.

    This doesn't say that the player gets the item, only that there may be a way that isn't a recipe.
    """
    found: dict[str, set[str]] = {}
    for entry in scripts.classes.values():
        if not re.match(r"(?i)action|plant|.*(yield|trap|fish|catch)", entry.name):
            continue
        if any(above.name == "RecipeBase" for above in scripts.chain(entry.name)):
            continue
        for layer in entry.layers:
            for body in layer.values():
                for name in re.findall(r'"([A-Za-z]\w+)"', body):
                    found.setdefault(name.lower(), set()).add(entry.name)
    return found
