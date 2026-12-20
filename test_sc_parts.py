"""Star Citizen ship parts: an armature's clips as switchable parts (an open/close pair, or a gear
leg's deploy/retract), sorted into groups by name. No bpy. Clip names are SC 4.6's (the Aurora's,
the Gladius')."""

import sys
import unittest
from unittest.mock import MagicMock

# Mock Blender modules so the package imports without Blender
bpy_mock = MagicMock()
bpy_mock.types.Operator = type("Operator", (), {})
bpy_mock.types.Panel = type("Panel", (), {})
sys.modules["bpy"] = bpy_mock
sys.modules["bpy.types"] = bpy_mock.types
sys.modules["bpy.utils"] = bpy_mock.utils
sys.modules["bpy.props"] = MagicMock()
bpy_extras_mock = MagicMock()
bpy_extras_mock.io_utils.ImportHelper = type("ImportHelper", (), {})
bpy_extras_mock.io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras"] = bpy_extras_mock
sys.modules["bpy_extras.io_utils"] = bpy_extras_mock.io_utils
sys.modules["mathutils"] = MagicMock()
sys.modules["rna_prop_ui"] = MagicMock()

from io_cryengine_importer.sc_parts import Part, parts

AURORA = "rsi_aurora_gs"


def clips(model, *names):
    return [f"{model}_anim_{n}" for n in names]


class PartTests(unittest.TestCase):
    def test_an_open_and_close_pair_is_one_part_named_after_what_it_moves(self):
        self.assertEqual([Part(AURORA, "Comp Left", "Compartments", f"{AURORA}_anim_{AURORA}_comp_left_open",
                               f"{AURORA}_anim_{AURORA}_comp_left_close")],
                         parts(AURORA, clips(AURORA, f"{AURORA}_comp_left_close", f"{AURORA}_comp_left_open")))

    def test_parts_are_grouped_by_what_their_name_says(self):
        found = parts("AEGS_Gladius", clips("AEGS_Gladius", "canopy_open", "canopy_close", "cooler_left_open",
                                            "cooler_left_close", "landingdoor_open", "landingdoor_close",
                                            "exterior_door_left_open", "vtol_open"))
        self.assertEqual({"Canopy": "Doors", "Cooler Left": "Compartments", "Landingdoor": "Landing Gear",
                          "Exterior Door Left": "Doors", "Vtol": "Other"},
                         {p.label: p.group for p in found})

    def test_a_clip_that_neither_opens_nor_closes_is_no_part(self):
        self.assertEqual([], parts(AURORA, clips(AURORA, f"{AURORA}_vtol", f"{AURORA}_comp_bot_compress")))

    def test_a_part_may_have_only_one_side(self):
        [part] = parts("AEGS_Gladius", clips("AEGS_Gladius", "deploy"))
        self.assertEqual(("AEGS_Gladius", "AEGS_Gladius_anim_deploy", None), (part.label, part.open, part.close))

    def test_a_landing_gear_leg_is_one_part_named_after_its_object(self):
        leg = "RSI_Aurora_Landing_Gear_anim_rsi_aurora_landing_gear"
        self.assertEqual([Part("RSI_Aurora_Landing_Gear.001", "RSI_Aurora_Landing_Gear.001", "Landing Gear",
                               f"{leg}_extend", f"{leg}_retract")],
                         parts("RSI_Aurora_Landing_Gear.001", [f"{leg}_compress", f"{leg}_extend", f"{leg}_retract"],
                               leg=True))


if __name__ == "__main__":
    unittest.main()
