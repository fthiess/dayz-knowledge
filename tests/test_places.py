import os
import tempfile
import unittest
from pathlib import Path

import dayz_tools
from dayz_knowledge.extract import extract
from dayz_knowledge.pack import building_label, pack
from dayz_knowledge.places import Areas, MapError
from tests.made_up import LIMITS, area_map, server_files

OTHER_NAMES = {"outpost": "Land_Mil_Fort1", "big town": "South"}


class MapFacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts, _ = extract(server_files())

    def test_what_is_painted(self):
        areas = Areas(area_map(), LIMITS.encode())
        self.assertEqual(areas.at(50, 50), ([], ["Tier1"]))
        self.assertEqual(areas.at(1999, 50), ([], ["Tier1"]))
        self.assertEqual(areas.at(2000, 50), (["Military"], ["Tier2"]))
        self.assertEqual(areas.at(50, 3999), (["Town"], ["Tier1"]))
        self.assertEqual(areas.at(4000, 50), ([], []))  # outside

    def test_another_format_is_refused(self):
        with self.assertRaises(MapError):
            Areas(area_map() + b"more", LIMITS.encode())

    def test_an_old_snapshot_is_refused(self):
        files = server_files()
        del files["mission/areaflags.map"]
        with self.assertRaisesRegex(MapError, "fetch"):
            extract(files)

    def test_places(self):
        self.assertEqual(self.facts["places"]["North"]["name"], "N\u00f3rthby")
        self.assertEqual(self.facts["places"]["North"]["position"], [1000, 3000])

    def test_buildings(self):
        fort = self.facts["buildings"]["Land_Mil_Fort1"]
        self.assertEqual((fort["zones"], fort["categories"], fort["loot"]), (["Military"], ["weapons"], 20))
        self.assertEqual(fort["positions"][0], [3200, 600, ["Military"], ["Tier2"]])
        self.assertEqual(self.facts["buildings"]["Land_Hut_1"]["loot"], 6)  # the default
        self.assertTrue(self.facts["buildings"]["Land_Pump"]["well"])
        self.assertNotIn("well", fort)
        self.assertNotIn("Land_Unknown", self.facts["buildings"])  # without a prototype, there is no loot

    def test_tiers_by_squares(self):
        self.assertEqual(self.facts["areas"]["north00000"]["tiers"], "1" * 20 + "2" * 20)
        self.assertEqual(len(self.facts["areas"]), 40)

    def test_spots_of_active_events_only(self):
        self.assertEqual(set(self.facts["spots"]), {"gas/Fort", "nobuild/00", "event/VehicleTest", "animal/Deer"})
        self.assertEqual(self.facts["spots"]["animal/Deer"]["spots"], [[2000, 1000, 200]])


class Labels(unittest.TestCase):
    def test_names_of_buildings(self):
        for name, label in (
            ("Land_City_BigHall_3", "hall"),
            ("Land_Mil_Fort1", "fort"),
            ("Land_Wreck_abc01_aban1_blue", "car wreck"),
            ("Land_Village_Windmill_7Q02", "windmill"),
        ):
            with self.subTest(name):
                self.assertEqual(building_label(name), label)


class Where(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        file = Path(folder.name) / "dayz.db"
        facts, _ = extract(server_files())
        pack(facts, {}, {}, {"game_build": "1"}, file, place_aliases=OTHER_NAMES)
        before = os.environ.get("DAYZ_DB")
        os.environ["DAYZ_DB"] = str(file)
        cls.addClassCleanup(lambda: os.environ.pop("DAYZ_DB") if before is None else os.environ.update(DAYZ_DB=before))

    def test_distance_and_direction(self):
        self.assertIn("Southam is 2.8 km southeast (135\u00b0) of N\u00f3rthby", dayz_tools.where("Southam", "Northby"))
        self.assertIn("2.8 km northwest (315\u00b0)", dayz_tools.where("Northby", "Southam"))

    def test_every_direction(self):
        for east, north, direction in (
            (0, 1, "north"), (1, 1, "northeast"), (1, 0, "east"),
            (0, -1, "south"), (-1, 0, "west"), (-1, 1, "northwest"),
        ):  # fmt: skip
            with self.subTest(direction):
                place = {"name": "there", "position": [2000 + 500 * east, 2000 + 500 * north]}
                start = {"name": "here", "position": [2000, 2000]}
                self.assertRegex(dayz_tools._way(place, start), rf" m {direction} \(")

    def test_loot_area_with_buildings_that_stand_together(self):
        text = dayz_tools.where("army base", "Southam")
        self.assertIn("3 buildings (fort, hut), tier 2, room for up to 46 items", text)
        self.assertIn("450 m south-southeast (153°)", text)
        self.assertIn("map 033 034", text)

    def test_gas_is_mentioned(self):
        self.assertIn("inside permanent gas", dayz_tools.where("military", "Southam"))
        self.assertIn("WARNING: permanent gas", dayz_tools.where("outpost"))
        self.assertNotIn("gas", dayz_tools.where("town", "Northby"))
        self.assertEqual(dayz_tools.places_near("military", "Southam")[0]["gas"], "all")
        self.assertIn("Permanent gas zones", dayz_tools.where("gas zone"))

    def test_tier_limits_the_result(self):
        self.assertIn("map 010 009", dayz_tools.where("town tier 1", "Southam"))
        self.assertNotIn("map 035 005", dayz_tools.where("town tier 1", "Southam"))
        self.assertIn("map 035 005", dayz_tools.where("town, tier two", "Southam"))

    def test_an_item_needs_the_area_the_tier_and_the_right_shelf(self):
        text = dayz_tools.where("useful thing", "Southam")  # Town, tier 1
        self.assertIn("1. 2.9 km", text)
        self.assertNotIn("2. ", text)

    def test_an_item_that_is_no_loot(self):
        self.assertIn("isn't loot in a certain kind of place", dayz_tools.where("long blade", "Southam"))

    def test_kinds_of_things(self):
        self.assertIn("map 010 020", dayz_tools.where("water", "Northby"))
        self.assertIn("red deer can appear", dayz_tools.where("deer", "Northby"))
        self.assertIn("1. 100 m east", dayz_tools.where("car", "Northby"))
        self.assertIn("at most about 3 of 2 spots", dayz_tools.where("car", "Northby"))
        self.assertIn("Fort, the nearest", dayz_tools.where("fort", "Northby"))

    def test_tiers(self):
        self.assertIn("Tier 1 is 50% of the map", dayz_tools.where("tier 1"))
        self.assertIn("From N\u00f3rthby, it begins 1.1 km east.", dayz_tools.where("tier 2", "Northby"))
        self.assertIn("no tier 4, only 1, 2", dayz_tools.where("tier 4"))

    def test_a_place(self):
        text = dayz_tools.where("north bee")
        self.assertTrue(text.startswith('"north bee" is taken as N\u00f3rthby. N\u00f3rthby (village) is in'), text)
        self.assertIn("Loot tier: tier 1.", text)
        self.assertIn("towns 2", text)
        self.assertIn("is a place on the map: use where", dayz_tools.lookup("Southam"))

    def test_where_to_start(self):
        for near in ("big town", "3000 1000", "030 029"):
            with self.subTest(near):
                self.assertIn(
                    "m southeast (1", dayz_tools.where("military", near).replace("south-southeast", "southeast")
                )
        self.assertIn('no place called "elsewhere"', dayz_tools.where("military", "elsewhere"))

    def test_gas_is_mentioned_on_the_way_to_a_place(self):
        self.assertIn("WARNING: permanent gas covers the middle", dayz_tools.where("outpost", "Northby"))
        self.assertNotIn("gas", dayz_tools.where("Northby", "Southam"))

    def test_how_far_gas_reaches(self):
        text = dayz_tools.where("gas", "Southam")
        self.assertIn("1. 350 m south-southeast", text)  # its edge, and not its middle
        self.assertIn("gas 120 m in every direction", text)

    def test_every_word_for_gas(self):
        for what in ("gas zone", "gas", "toxic zone", "contaminated area", "contaminated zone", "toxic gas"):
            with self.subTest(what):
                self.assertIn("Permanent gas zones", dayz_tools.where(what, "Northby"))

    def test_what_the_description_promises(self):
        for what in ("military", "military base", "nearest military base", "military tier 2", "military base tier 2"):
            with self.subTest(what):
                self.assertIn("3 buildings (fort, hut), tier 2", dayz_tools.where(what, "Northby"))
        for what in ("fort in Southam", "a fort near Southam", "fort"):
            with self.subTest(what):
                self.assertIn("2 buildings (fort)", dayz_tools.where(what, "" if " " in what else "Southam"))

    def test_an_item_keeps_its_own_tiers(self):
        self.assertIn("There is no Useful Thing, tier 2", dayz_tools.where("useful thing tier 2", "Southam"))
        self.assertIn("map 010 009", dayz_tools.where("useful thing tier 1", "Southam"))

    def test_an_unrelated_item_is_no_answer(self):
        self.assertIn("nothing on the map", dayz_tools.where("useful bridge"))
        self.assertIn('"usefull think" is taken as Useful Thing', dayz_tools.where("usefull think", "Southam"))

    def test_exchanged(self):
        self.assertEqual(dayz_tools.where("Southam", "military"), dayz_tools.where("military", "Southam"))
        self.assertEqual(dayz_tools.where("Southam", "hut"), dayz_tools.where("hut", "Southam"))

    def test_the_distance_is_to_the_nearest_building(self):
        found = dayz_tools.places_near("military", "Southam")[0]
        self.assertAlmostEqual(found["distance"], 447, delta=1)
        self.assertEqual(round(found["bearing"]), 153)

    def test_coordinates(self):
        for near, valid in (
            ("map 030 029", True), ("3000 120.5 1000", True), ("3000, 1000", True),
            ("30 29", False), ("-500 3000", False), ("20000 20000", False), ("", True),
        ):  # fmt: skip
            with self.subTest(near):
                self.assertEqual("no place called" not in dayz_tools.where("military", near), valid)

    def test_a_tier_counts_for_spots_too(self):
        self.assertIn("Nothing on this map fits: water pump, tier 2", dayz_tools.where("well tier 2"))

    def test_where_building_is_forbidden(self):
        self.assertIn("at Nórthby building is NOT allowed", dayz_tools.where("no-build zone", "Northby"))
        self.assertIn("is allowed", dayz_tools.where("can we build a base here", "Southam"))
        text = dayz_tools.where("can I build", "Southam")
        self.assertIn("at Southam building is allowed", text)
        self.assertIn("1. 2.5 km northwest", text)
        self.assertIn("Building isn't allowed in its middle.", dayz_tools.where("Northby"))
        self.assertIn("Building is allowed in its middle.", dayz_tools.where("Southam"))

    def test_nothing(self):
        self.assertIn("nothing on the map", dayz_tools.where("unicorns"))
        self.assertEqual(dayz_tools.places_near("unicorns"), [])
        with self.assertRaises(ValueError):
            dayz_tools.places_near("military", "elsewhere")
