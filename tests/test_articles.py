import os
import tempfile
import unittest
from pathlib import Path

import dayz_tools
from dayz_knowledge.articles import ArticleError, check, fill, read_article, read_notes
from dayz_knowledge.extract import extract, read_sources
from dayz_knowledge.pack import add_notes, build_entries, pack
from tests.made_up import RECIPES, server_files

TEXT = """+++
title = "Packs and how to make them"
aliases = ["rucksack"]

[[claims]]
says = "A pack takes three cords"
file = "dta/scripts/recipes.c"
text = "m_MinQuantityIngredient[0]   =   3;"

[[claims]]
says = "A tin holds 400"
item = "Tin_Opened"
key = ["varQuantityMax"]
is = 400
+++
Take {recipes/MakePack/ingredients/0/uses} of {items/Cord/name}. Tie them around a blade.
"""


def states(text: str = TEXT, before: dict | None = None, **changed: str) -> dict:
    files = server_files(**changed)
    return check([read_article("packs", text)], files, read_sources(files), before or {})["packs"]


NOTES = """[[notes]]
items = ["Blade", "Blade_Long"]
text = "It makes a {items/Pack_Red/name}."
claims = [{says = "So", file = "dta/scripts/recipes.c", text = 'InsertIngredient(1, "Blade")'}]
"""


class Notes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def read(self, text: str) -> list:
        (self.folder / "notes.toml").write_text(text, encoding="utf-8")
        return read_notes(self.folder)

    def test_lookup_says_them(self):
        files = server_files()
        facts, _ = extract(files)
        for recipes, warning in ((RECIPES, False), (RECIPES.replace('InsertIngredient(1, "Blade");', ""), True)):
            notes = self.read(NOTES)
            changed = server_files(recipes=recipes)
            found = check(notes, changed, read_sources(changed), {})
            entries = build_entries(facts, {}, {})
            add_notes(entries, [(note, fill(note.body, facts), found[note.name]) for note in notes])
            for name in ("Blade", "Long Blade"):
                text = dayz_tools.describe(next(entry for entry in entries if entry["name"] == name))
                self.assertIn("Important: It makes a Pack (Red).", text)
                self.assertEqual("may be wrong" in text, warning)

    def test_mistakes_are_refused(self):
        self.assertEqual(read_notes(self.folder), [])  # without the file
        for wrong in (NOTES.replace("claims", "other"), NOTES + NOTES, NOTES.replace("says", "said"), "x"):
            with self.subTest(wrong[:40]), self.assertRaises(ArticleError):
                self.read(wrong)
        facts, _ = extract(server_files())
        notes = [(note, note.body, {}) for note in self.read(NOTES.replace("Blade_Long", "Nothing"))]
        with self.assertRaisesRegex(ValueError, "Nothing"):
            add_notes(build_entries(facts, {}, {}), notes)


class States(unittest.TestCase):
    def test_current(self):
        found = states()
        self.assertEqual(found["state"], "current")
        self.assertEqual(states(before={"packs": found}), found)

    def test_a_claim_that_no_longer_holds(self):
        recipes = RECIPES.replace("m_MinQuantityIngredient[0] = 3;", "m_MinQuantityIngredient[0] = 4;")
        found = states(recipes=recipes)
        self.assertEqual((found["state"], found["wrong"]), ("outdated", ["A pack takes three cords"]))

    def test_a_line_that_is_switched_off_does_not_count(self):
        recipes = RECIPES.replace("m_MinQuantityIngredient[0] = 3;", "//m_MinQuantityIngredient[0] = 3;\n")
        self.assertEqual(states(recipes=recipes)["state"], "outdated")

    def test_a_value_in_the_configuration(self):
        found = states(TEXT.replace("is = 400", "is = 500"))
        self.assertEqual(found["wrong"], ["A tin holds 400"])
        self.assertEqual(states(TEXT.replace("Tin_Opened", "Gone"))["state"], "outdated")

    def test_a_value_outside_of_items(self):
        claim = 'item = "Bullet_9"\nsection = "cfgAmmo"\nkey = ["initSpeed"]\nis = '
        text = TEXT.replace('item = "Tin_Opened"\nkey = ["varQuantityMax"]\nis = ', claim)
        self.assertEqual(states(text.replace("is = 400", "is = 300"))["state"], "current")
        self.assertEqual(states(text)["state"], "outdated")

    def test_a_changed_source_stays_to_be_checked_until_it_is_confirmed(self):
        before = {"packs": states()}
        changed = {"recipes": RECIPES + "\nclass More {}"}
        found = states(before=before, **changed)
        self.assertEqual(found["state"], "to be checked")
        self.assertEqual(states(before={"packs": found}, **changed)["state"], "to be checked")
        self.assertEqual(states(before={}, **changed)["state"], "current")

    def test_a_new_source_in_the_article_is_no_change_of_the_game(self):
        before = {"packs": states()}
        more = TEXT.replace(
            "+++\nTake", '[[claims]]\nsays = "x"\nfile = "config/loadout.json"\ntext = "sets"\n+++\nTake'
        )
        self.assertEqual(states(more, before)["state"], "current")

    def test_mods_that_change_a_source(self):
        # The mod changes the class that registers recipes, which is in the same file
        self.assertEqual(states()["modified_by_mods"], ["PluginRecipesManagerBase"])


class Reading(unittest.TestCase):
    def test_mistakes_are_refused(self):
        for text, message in (
            ("no description", "start with"),
            (TEXT.replace('title = "Packs and how to make them"', ""), "needs a title"),
            (TEXT.replace('says = "A tin holds 400"', ""), "needs `says`"),
            (TEXT.replace("is = 400", ""), "needs `says`"),
            (TEXT.replace("is = 400", "is = = 4"), "packs"),
        ):
            with self.subTest(message), self.assertRaisesRegex(ArticleError, message):
                read_article("packs", text)

    def test_facts_are_filled_in(self):
        facts, _ = extract(server_files())
        self.assertTrue(fill(read_article("packs", TEXT).body, facts).startswith("Take 3 of Cord."))
        with self.assertRaisesRegex(ArticleError, "no such record"):
            fill("{items/Gone/name}", facts)
        with self.assertRaisesRegex(ArticleError, "has no gone"):
            fill("{items/Cord/gone}", facts)


class Search(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "dayz.db"
        before = os.environ.get("DAYZ_DB")
        os.environ["DAYZ_DB"] = str(self.file)
        self.addCleanup(lambda: os.environ.pop("DAYZ_DB") if before is None else os.environ.update(DAYZ_DB=before))

    def pack(self, state: dict | None = None) -> None:
        facts, _ = extract(server_files())
        packs = read_article("packs", TEXT)
        other = read_article("knots", TEXT.replace("Packs and how to make them", "Knots").replace("rucksack", "rope"))
        pack(facts, {}, {}, {}, self.file, [(packs, packs.body, state or {}), (other, "A blade cuts a knot.", {})])

    def test_the_best_article_first(self):
        self.pack()
        self.assertTrue(
            dayz_tools.search("how do I make a rucksack?", "unsure").startswith("Packs and how to make them\nTake")
        )
        self.assertTrue(dayz_tools.search("what is a knot?", "unsure").startswith("Knots"))
        self.assertIn("(Other articles: ", dayz_tools.search("knots for packs", "unsure"))

    def test_a_rare_word_counts_more(self):
        facts, _ = extract(server_files())
        articles = [
            (read_article(title, TEXT.replace("Packs and how to make them", title)), body, {})
            for title, body in (
                ("Swamp", "Somebody asleep there needs help."),
                ("Asleep in bed", "Asleep. A swamp is no place for that."),
                ("Asleep at night", "Night."),
                ("Asleep by day", "Day."),
                ("Blankets", "Wool."),
            )
        ]
        pack(facts, {}, {}, {}, self.file, articles)
        self.assertTrue(dayz_tools.search("asleep in the swamp", "unsure").startswith("Swamp"))

    def test_lookup_names_the_articles_about_a_thing(self):
        facts, _ = extract(server_files())
        packs = read_article("packs", TEXT)
        pack(facts, {}, {}, {}, self.file, [(packs, fill(packs.body, facts), {})])
        self.assertIn("in these articles, for search: Packs and how to make them.", dayz_tools.lookup("cord"))
        self.assertNotIn("for search", dayz_tools.lookup("blade"))

    def test_it_says_what_the_article_leaves_out(self):
        self.pack()
        text = dayz_tools.search("knots for horses", "unsure")
        self.assertTrue(text.startswith("This is only the closest article. It doesn't mention: horses.\nKnots"), text)

    def test_the_topic_decides(self):
        self.pack()
        # The made-up articles aren't in the list of topics, but the names in the database count
        first = dayz_tools.search("rope", "packs").split("\n")[0]
        self.assertEqual(first, "Packs and how to make them")
        self.assertEqual(dayz_tools.search("anything at all", "packs").split("\n")[0], first)

    def test_one_word_in_the_text_is_not_enough(self):
        self.pack()
        self.assertEqual(
            dayz_tools.search("where is my blade?", "unsure"),
            "There is no article about that. There are articles about: Knots; Packs and how to make them.",
        )
        self.assertIn("no article", dayz_tools.search("how is it?", "unsure"))
        self.assertIn("no article", dayz_tools.search('"; DROP TABLE articles', "unsure"))

    def test_a_warning_if_it_is_outdated(self):
        self.pack({"state": "outdated", "wrong": ["A pack takes three cords"]})
        self.assertIn("may be wrong: A pack takes three cords.", dayz_tools.search("rucksack", "unsure"))


if __name__ == "__main__":
    unittest.main()
