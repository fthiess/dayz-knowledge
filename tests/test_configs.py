import io
import unittest

from dayz_knowledge.configs import (
    Config,
    ConfigError,
    ancestors,
    load_order,
    read_binary,
    read_config,
    read_text,
)
from dayz_knowledge.remote_reader import decompress, read_archive
from tests.made_up import pbo, rap


def config(*texts: str) -> Config:
    found = Config()
    for number, text in enumerate(texts):
        found.add(read_text(text), f"mod{number}" if number else "")
    return found


class Reading(unittest.TestCase):
    def test_binary(self):
        outer = read_binary(rap()).classes["outer"]
        self.assertEqual((outer.name, outer.parent), ("Outer", "Parent"))
        self.assertEqual(outer.values, {"list": [1, "two", 3], "half": 0.5})

    def test_damaged_binary_is_reported(self):
        with self.assertRaises(ConfigError):
            read_binary(rap()[:-3])

    def test_text(self):
        found = read_config(b'class A: B { x = "say ""hi"""; y[] = {1, {2.5, "c"}}; /* z = 1; */ text = two words; };')
        self.assertEqual(found.classes["a"].values, {"x": 'say "hi"', "y": [1, [2.5, "c"]], "text": "two words"})

    def test_a_preprocessor_is_refused(self):
        with self.assertRaises(ConfigError):
            read_text("#include <x>\nclass A {};")

    def test_archive(self):
        data = pbo(
            "My\\Mod",
            {"config.cpp": b"abc", "picture.paa": b"no", "..\\evil.c": b"x"},
            {"s.c": (b"\xffabcabcab", 8)},
        )
        self.assertEqual(
            dict(read_archive(io.BytesIO(data))),
            {"My/Mod/config.cpp": b"abc", "My/Mod/evil.c": b"x", "My/Mod/s.c": b"abcabcab"},
        )

    def test_decompress_repeats(self):
        # Three letters, then six more copied from three places back
        self.assertEqual(decompress(b"\x07abc\x03\x03", 9), b"abcabcabc")


class Merging(unittest.TestCase):
    def test_sections_and_names_ignore_capitals(self):
        found = config("class cfgVehicles { class A { X = 1; }; };", "class CfgVehicles { class a { y = 2; }; };")
        self.assertEqual((found.item("A").value("x"), found.item("a").value("y")), (1, 2))

    def test_later_values_win_and_the_rest_stays(self):
        found = config(
            "class CfgVehicles { class B { n = 1; m = 1; }; class A: B {}; };",
            "class CfgVehicles { class B { n = 2; }; };",
        )
        self.assertEqual((found.item("A").value("n"), found.item("A").value("m")), (2, 1))
        self.assertEqual(found.item("A").node.origin, "")

    def test_appending_to_an_inherited_list(self):
        found = config(
            'class CfgVehicles { class B { s[] = {"one"}; }; class A: B {}; };',
            'class CfgVehicles { class A { s[] += {"two"}; }; };',
        )
        self.assertEqual(found.item("A").value("s"), ["one", "two"])
        self.assertEqual(found.item("B").value("s"), ["one"])

    def test_an_inner_class_inherits_only_if_it_says_so(self):
        found = config(
            "class CfgVehicles { class B { class D { x = 1; y = 1; }; };"
            " class New: B { class D { x = 2; }; }; class More: B { class D: D { x = 2; }; }; class Same: B {}; };"
        )
        self.assertIsNone(found.item("New").deep("d", "y"))
        self.assertEqual(found.item("More").deep("d", "y"), 1)
        self.assertEqual(found.item("Same").deep("d", "x"), 1)

    def test_ancestors_and_circles(self):
        found = config("class CfgVehicles { class A: B {}; class B: C {}; class C {}; class X: X {}; };")
        self.assertEqual(ancestors(found.item("A")), ["a", "b", "c"])
        self.assertEqual(ancestors(found.item("X")), ["x"])

    def test_load_order_follows_the_requirements(self):
        files = [
            read_text('class CfgPatches { class Late { requiredAddons[] = {"EARLY"}; }; };'),
            read_text("class CfgPatches { class Early { requiredAddons[] = {}; }; };"),
            read_text('class CfgPatches { class Other { requiredAddons[] = {"missing"}; }; };'),
        ]
        self.assertEqual(load_order(files), [1, 0, 2])


if __name__ == "__main__":
    unittest.main()
