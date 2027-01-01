import json
import os
import tempfile
import unittest
from pathlib import Path

import dayz_tools
from dayz_knowledge import fetch
from dayz_knowledge.extract import extract
from dayz_knowledge.pack import pack
from dayz_knowledge.report import report
from dayz_knowledge.store import read_facts, read_manifest, write_facts
from dayz_knowledge.verify import verify
from tests.made_up import as_snapshot, server_files

ALIASES = {"boomstick": "Gun"}


class WithFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.file = Path(folder.name) / "dayz.db"
        facts, _ = extract(server_files())
        pack(facts, {}, ALIASES, {"game_build": "1"}, cls.file)
        before = os.environ.get("DAYZ_DB")
        os.environ["DAYZ_DB"] = str(cls.file)
        cls.addClassCleanup(lambda: os.environ.pop("DAYZ_DB") if before is None else os.environ.update(DAYZ_DB=before))

    def test_every_kind_of_name_leads_to_the_entry(self):
        for name in ("Real Gun 1", "real gun one", "gun", "GUN!", "boomstick", "boomstik"):
            with self.subTest(name):
                self.assertTrue(dayz_tools.lookup(name).startswith("Real Gun 1 - weapon"), dayz_tools.lookup(name))

    def test_colors_are_one_entry(self):
        text = dayz_tools.lookup("packs")
        self.assertIn("Pack - backpack. Variants: Blue, Red.", text)
        self.assertIn("Holds 20 slots", text)

    def test_both_directions(self):
        self.assertIn("Fits on: Real Gun 1, Other.", dayz_tools.lookup("scope"))
        self.assertIn("Accepts (optics): Handle, Scope.", dayz_tools.lookup("gun"))
        self.assertIn("Fits on: Real Gun 1.", dayz_tools.lookup("handle"))
        self.assertIn("Accepts (optics): Scope.", dayz_tools.lookup("other"))
        self.assertIn("Used by: Real Gun 1.", dayz_tools.lookup("9 mm"))
        self.assertIn("Fires 9 mm (40 health and 20 shock damage)", dayz_tools.lookup("gun"))

    def test_recipe_has_all_results(self):
        text = (
            "3 Cord + Blade or Long Blade (not used up) = Pack and 2 Cord (containers and clothing have to be empty)."
        )
        self.assertIn(f"Crafting: {text}", dayz_tools.lookup("pack"))
        self.assertIn(f"Used for crafting: {text}", dayz_tools.lookup("cord"))

    def test_how_to_get_it(self):
        self.assertIn(
            "loot: towns, tier 1; the server tries to keep 30 in the world, DayZ normally 10",
            dayz_tools.lookup("useful thing"),
        )
        self.assertIn(
            "only at events such as helicopter crashes, not in buildings;",
            dayz_tools.lookup("gun"),
        )
        self.assertIn("sometimes found on or in: Real Gun 1", dayz_tools.lookup("scope"))
        self.assertIn("mention it in: find blade", dayz_tools.lookup("long blade"))

    def test_building(self):
        self.assertIn("Building Low Part takes: 1 Cord.", dayz_tools.lookup("wall"))

    def test_an_unknown_name(self):
        self.assertEqual(dayz_tools.lookup("zzzzqqqq"), 'There is no entry for "zzzzqqqq".')
        self.assertEqual(dayz_tools.lookup("?!"), 'There is no entry for "?!".')
        self.assertIsNone(dayz_tools.get_entry("zzzzqqqq"))

    def test_rank(self):
        text = dayz_tools.rank("food", "energy")
        self.assertEqual(text.splitlines()[1:], ["1. Tin: 200", "2. Root: 150 (baked)"])
        self.assertEqual(dayz_tools.top("food", "energy", lowest=True)[0]["name"], "Root")
        self.assertEqual(dayz_tools.rank("vehicle", "seats"), "No items of the kind vehicle have a value for seats.")
        self.assertIn("with 9 mm", dayz_tools.rank("weapon", "health_damage"))

    def test_for_programs(self):
        entry = dayz_tools.get_entry("gun")
        self.assertEqual(entry["get"]["event_loot"]["amount"], 5)

    def test_problems_with_the_file(self):
        try:
            os.environ["DAYZ_DB"] = str(self.file.with_name("missing.db"))
            with self.assertRaisesRegex(dayz_tools.DataError, "missing"):
                dayz_tools.lookup("gun")
            other = self.file.with_name("other.db")
            other.write_bytes(b"something else" * 100)
            os.environ["DAYZ_DB"] = str(other)
            with self.assertRaises(dayz_tools.DataError):
                dayz_tools.lookup("gun")
        finally:
            os.environ["DAYZ_DB"] = str(self.file)

    def test_a_wrong_alias_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Nothing"):
            pack(extract(server_files())[0], {}, {"x": "Nothing"}, {}, self.file.with_name("bad.db"))


class Checking(unittest.TestCase):
    def setUp(self):
        self.facts, self.unknown = extract(server_files())
        self.known = {"loot_without_configuration": ["Ghost"]}

    def test_good_facts(self):
        # The made-up wall needs only things that exist
        self.assertEqual(verify(self.facts, self.facts, self.unknown, self.known), [])

    def test_unknown_loot(self):
        self.assertIn("Ghost", verify(self.facts, {}, self.unknown, {})[0])

    def test_loss_of_many_records(self):
        before = {**self.facts, "items": {**self.facts["items"], **{str(number): {} for number in range(9)}}}
        self.assertIn("items are left", verify(self.facts, before, self.unknown, self.known)[0])

    def test_well_known_facts(self):
        def problems(**check):
            check = {"in": "items", "id": "Gun", **check}
            return verify(self.facts, {}, self.unknown, {**self.known, "check": [check]})

        self.assertEqual(problems(path=["attachments"], has="WEAPONOPTICS"), [])
        self.assertEqual(problems(path=["weapon", "rounds_per_minute", "Auto"], **{"is": 600}), [])
        self.assertEqual(len(problems(path=["attachments"], has="sail")), 1)
        self.assertEqual(len(problems(path=["weapon", "missing"], **{"is": 1})), 1)
        self.assertEqual(len(problems(id="Missing", path=["kind"], has="x")), 1)


class Files(WithFolder):
    def test_facts_survive_being_stored_and_do_not_depend_on_the_order(self):
        facts, _ = extract(server_files())
        write_facts(self.folder, facts, {"b": 1, "a": 2})
        first = {file.name: file.read_bytes() for file in self.folder.iterdir()}
        self.assertEqual(read_facts(self.folder), facts)
        self.assertEqual(read_manifest(self.folder), {"a": 2, "b": 1})
        write_facts(
            self.folder,
            {kind: dict(reversed(each.items())) for kind, each in facts.items()},
            {"a": 2, "b": 1},
        )
        self.assertEqual({file.name: file.read_bytes() for file in self.folder.iterdir()}, first)

    def test_report(self):
        before, _ = extract(server_files())
        after, _ = extract(
            server_files(types=server_files()["mission/db/types.xml"].decode().replace("<nominal>4<", "<nominal>9<"))
        )
        del before["items"]["Scope"]
        old = {"game_build": "1", "mods": [{"folder": "@a", "manifest": "1"}]}
        new = {"game_build": "2", "mods": [{"folder": "@b", "manifest": "1"}]}
        text = report(before, after, old, new)
        for expected in (
            "build 1 → 2",
            "@a: removed",
            "@b: added",
            "Items: new (1)",
            "Scope (Scope)",
            "Tin (Tin): loot",
            "'amount': 9",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("new (", report({}, after, {}, new))

    def test_snapshot(self):
        path = fetch.store(as_snapshot(server_files()), self.folder)
        files = fetch.unpack(path.read_bytes())
        self.assertEqual(files, server_files())
        self.assertEqual(fetch.manifest(files)["mods"], [{"folder": "@names", "id": 1, "manifest": "m1"}])

    def test_only_the_newest_snapshots_are_kept(self):
        for number in range(5):
            path = fetch.store(as_snapshot(server_files(types=f"<types>{number}</types>")), self.folder)
            os.utime(path, (number, number))
        self.assertEqual(len(list(self.folder.iterdir())), fetch.KEPT)
        self.assertTrue(path.exists())

    def test_bad_snapshots_are_refused(self):
        files = server_files()
        report = json.loads(files["report.json"])
        for name, content, message in (
            ("report.json", json.dumps({**report, "changed_meanwhile": True}), "while it was read"),
            ("report.json", json.dumps({**report, "damaged": ["x.pbo"]}), "x.pbo"),
            ("config/REVISION", "newer", "next restart"),
        ):
            with self.subTest(message), self.assertRaisesRegex(fetch.FetchError, message):
                fetch.store(as_snapshot({**files, name: content.encode()}), self.folder)
        with self.assertRaisesRegex(fetch.FetchError, "incomplete"):
            fetch.store(as_snapshot(files)[:-50], self.folder)
        del files["report.json"]
        with self.assertRaisesRegex(fetch.FetchError, "broke off"):
            fetch.store(as_snapshot(files), self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_versions(self):
        files = server_files()
        manifest = fetch.manifest(files)
        answer = files["versions/current.json"].decode() + "\n" + files["versions/launch.json"].decode()
        self.assertEqual(fetch.compare_versions(manifest, answer), [])
        changed = answer.replace('"1"', '"2"').replace("m1", "m2").replace("abc", "def")
        self.assertEqual(
            fetch.compare_versions(manifest, changed),
            [
                "DayZ has been updated to build 2.",
                "@names has changed.",
                "The server runs with other settings.",
            ],
        )


if __name__ == "__main__":
    unittest.main()
