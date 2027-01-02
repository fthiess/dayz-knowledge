import json
import unittest

from dayz_knowledge.extract import extract
from dayz_knowledge.loot import LootError
from dayz_knowledge.scripts import Scripts, active_recipes, without_comments
from tests.made_up import OURS, RECIPES, server_files


class Facts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        facts, cls.unknown = extract(server_files())
        cls.items, cls.recipes, cls.building = facts["items"], facts["recipes"], facts["building"]

    def test_names_from_mods_and_from_dayz(self):
        gun = self.items["Gun"]
        self.assertEqual((gun["name"], gun["vanilla"]["name"]), ("Real Gun 1", "Gun"))
        self.assertEqual((gun["origin"], self.items["Gadget"]["origin"]), ("dayz", "names"))
        self.assertEqual(self.items["Thing"]["name"], "Useful Thing")

    def test_a_mod_can_add_a_slot(self):
        self.assertEqual(self.items["Gun"]["attachments"], ["weaponOptics", "Gadget"])

    def test_rules_in_code_for_attachments(self):
        self.assertEqual(self.items["Handle"]["only_fits"], ["Gun"])
        self.assertTrue(self.items["Scope"]["attachment_rules"])  # a rule that isn't understood
        self.assertNotIn("attachment_rules", self.items["Handle"])

    def test_kinds(self):
        kinds = {name: item["kind"] for name, item in self.items.items()}
        self.assertEqual(
            {name: kinds[name] for name in ("Gun", "Ammo_9", "Pack_Red", "Scope", "Root", "Cord")},
            {
                "Gun": "weapon",
                "Ammo_9": "ammunition",
                "Pack_Red": "backpack",
                "Scope": "optic",
                "Root": "food",
                "Cord": "item",
            },
        )

    def test_food_is_for_the_whole_item(self):
        food = self.items["Tin_Opened"]["food"]
        self.assertEqual((food["energy_per_100"], food["energy"], food["water"]), (50, 200, 100))
        stages = self.items["Root"]["food"]["stages"]
        self.assertEqual(
            (stages["baked"]["energy"], stages["raw"].get("disease"), stages["baked"].get("disease")),
            (150, True, None),
        )

    def test_meat_that_cooking_does_not_make_safe(self):
        keeps = """class Root : Food { override void HandleFoodStageChangeAgents(int before, int after) {
            int kept = 0;
            if (Math.RandomFloat01() <= Settings.SHARE) { kept |= eAgents.GERM; }
            RemoveAllAgentsExcept(kept);
        } }"""
        facts, _ = extract(server_files(recipes=RECIPES.replace("class Root : Food {}", keeps)))
        stages = facts["items"]["Root"]["food"]["stages"]
        self.assertEqual((stages["raw"].get("disease"), stages["baked"].get("disease")), (True, True))

    def test_what_repairs_it(self):
        self.assertEqual(self.items["Trousers_Long"]["repaired_with"], ["Needle", "Glue"])
        self.assertEqual(self.items["Trousers_Work"]["repaired_with"], ["Glue"])
        self.assertNotIn("repaired_with", self.items["Cord"])

    def test_what_has_to_be_prepared_first(self):
        self.assertTrue(self.items["Fish"]["food"]["prepare_first"])
        self.assertEqual(self.items["Tincture"]["food"], {"prepare_first": True})  # without any value
        self.assertNotIn("prepare_first", self.items["Root"]["food"])
        self.assertNotIn("prepare_first", self.items["Tin_Opened"]["food"])

    def test_weapon_and_ammunition(self):
        self.assertEqual(self.items["Gun"]["weapon"], {"ammunition": ["Ammo_9"], "rounds_per_minute": {"Auto": 600}})
        self.assertEqual(self.items["Ammo_9"]["ammunition"]["shock_damage"], 20)

    def test_our_loot_and_that_of_dayz(self):
        thing = self.items["Thing"]
        self.assertEqual(thing["loot"], {"amount": 30, "minimum": 5, "places": ["Town"], "tiers": ["Tier1"]})
        self.assertEqual(
            (thing["vanilla"]["loot"]["amount"], thing["vanilla"]["loot"]["places"]),
            (10, ["Town", "Village"]),
        )

    def test_ways_to_get_something_that_is_not_loot(self):
        self.assertTrue(self.items["Gun"]["loot"]["only_at_events"])
        self.assertEqual(self.items["Scope"]["comes_with"], {"items": ["Gun"]})
        self.assertEqual(self.items["Cord"]["comes_with"], {"infected": 1})
        self.assertEqual(self.items["Tin_Opened"]["opened_from"], ["Tin"])
        self.assertTrue(self.items["Root"]["starting_gear"] and self.items["Blade"]["starting_gear"])
        self.assertNotIn("events", self.items["Root"])  # that event is switched off
        self.assertEqual(self.items["Blade_Long"]["mentioned_by"], ["ActionFindBlade"])

    def test_only_registered_recipes(self):
        self.assertEqual(sorted(self.recipes), ["MakeGadget", "MakePack"])

    def test_recipe(self):
        recipe = self.recipes["MakePack"]
        cord, blade = recipe["ingredients"]
        self.assertEqual((cord["any_of"], cord["at_least"], cord["uses"]), (["Cord"], 3, 3))
        self.assertEqual(blade["any_of"], ["Blade", "Blade_Long"])  # what inherits from it is accepted too
        self.assertEqual(
            recipe["results"], [{"any_of": ["Pack_Red"], "amount": None}, {"any_of": ["Cord"], "amount": 2}]
        )
        self.assertEqual(recipe["requirements"], ["containers and clothing have to be empty"])
        self.assertNotIn("more_conditions", recipe)

    def test_amounts_from_variables_and_settings_of_a_mod(self):
        thing = self.recipes["MakeGadget"]["ingredients"][0]
        self.assertEqual((thing["any_of"], thing["at_least"], thing["uses"]), (["Thing"], 7, 7))

    def test_a_setting_switches_a_recipe_off(self):
        facts, _ = extract(server_files(settings='{"GadgetCost": 7, "Craft_Gadget": "false"}'))
        self.assertEqual(sorted(facts["recipes"]), ["MakePack"])

    def test_amounts_that_code_decides(self):
        recipes = RECIPES.replace(
            "class Unused",
            "class Code extends MakePack { override void Do() { ingredients[0].AddQuantity(-4); } }\nclass Unused",
        ).replace("RegisterRecipe(new MakePack);", "RegisterRecipe(new MakePack); RegisterRecipe(new Code);")
        found = extract(server_files(recipes=recipes))[0]["recipes"]
        self.assertTrue(found["Code"]["amounts_in_code"])
        self.assertNotIn("amounts_in_code", found["MakePack"])

    def test_no_chance_to_appear(self):
        files = server_files()
        name = "mission/cfgspawnabletypes.xml"
        for before, after in (
            (b'<attachments chance="1">', b'<attachments chance="0.00">'),
            (b'chance="1.00"', b'chance="0"'),
        ):
            with self.subTest(after):
                changed = {**files, name: files[name].replace(before, after)}
                self.assertNotEqual(changed[name], files[name])
                self.assertNotIn("comes_with", extract(changed)[0]["items"]["Scope"])

    def test_building(self):
        part = self.building["Wall/low"]
        self.assertEqual((part["name"], part["structure"], part["materials"]), ("Low Part", "Wall", {"Cord": -1}))

    def test_costs_of_rag_come_from_its_settings(self):
        files = server_files()
        files["config/profiles/R/RaG_BaseBuilding.json"] = json.dumps(
            {"PartCosts": [{"Part": "LowWall", "NAILS": 5.0, "PLANKS": 0.0, "LOGS": 1.0, "METALSHEETS": 0.0}]}
        ).encode()
        part = extract(files)[0]["building"]["rag_basebuilding/LowWall"]
        self.assertEqual((part["name"], part["materials"]), ("Low Wall", {"Nail": 5.0, "WoodenLog": 1.0}))

    def test_loot_without_configuration_is_reported(self):
        self.assertEqual(self.unknown, ["Ghost"])

    def test_an_incomplete_loot_entry_is_refused(self):
        with self.assertRaisesRegex(LootError, "thing leaves out value"):
            extract(server_files(ours=OURS.replace('<value name="Tier1"/>', "")))

    def test_an_unknown_recipe_is_refused(self):
        with self.assertRaisesRegex(Exception, "defined nowhere"):
            extract(server_files(recipes=RECIPES.replace("new MakePack", "new Missing")))


class Comments(unittest.TestCase):
    def test_marks_in_texts_and_other_comments_mean_nothing(self):
        text = 'a("// no"); // b /* c\nd(); /* e // */ f();'
        self.assertEqual(without_comments(text).split(), ['a("//', 'no");', "d();", "f();"])

    def test_a_mod_can_remove_a_recipe(self):
        scripts = Scripts()
        scripts.add(
            "class R1 {} class PluginRecipesManagerBase { void RegisterRecipies() { RegisterRecipe(new R1); } }"
        )
        scripts.add(
            'modded class PluginRecipesManagerBase { override void RegisterRecipies() { UnregisterRecipe("R1"); } }'
        )
        self.assertEqual(active_recipes(scripts), [])


if __name__ == "__main__":
    unittest.main()
