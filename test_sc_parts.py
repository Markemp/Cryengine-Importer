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

from io_cryengine_importer.sc_parts import GROUP_ORDER, Part, matches, parts, place_name

AURORA = "rsi_aurora_gs"


def clips(model, *names):
    return [f"{model}_anim_{n}" for n in names]


class PartTests(unittest.TestCase):
    def test_an_open_and_close_pair_is_one_part_named_after_what_it_moves(self):
        self.assertEqual([Part(AURORA, "Comp Left", "Compartments", f"{AURORA}_anim_{AURORA}_comp_left_open",
                               f"{AURORA}_anim_{AURORA}_comp_left_close")],
                         parts(AURORA, clips(AURORA, f"{AURORA}_comp_left_close", f"{AURORA}_comp_left_open")))

    def test_a_search_matches_labels_holding_every_word_in_any_case(self):
        self.assertEqual([True, True, False, True],
                         [matches("Door Rn Bridge Top Cargo", "bridge top"), matches("Door Rn Bridge Top Cargo", "CARGO  door"),
                          matches("Door Rn Bridge Top Cargo", "bridge bottom"), matches("Door Rn Bridge Top Cargo", "  ")])

    def test_parts_are_grouped_by_what_their_name_says(self):
        found = parts("AEGS_Gladius", clips("AEGS_Gladius", "canopy_open", "canopy_close", "cooler_left_open",
                                            "cooler_left_close", "landingdoor_open", "landingdoor_close",
                                            "exterior_door_left_open", "vtol_open"))
        self.assertEqual({"Canopy": "Doors", "Cooler Left": "Compartments", "Landingdoor": "Landing Gear",
                          "Exterior Door Left": "Doors", "Vtol": "Other"},
                         {p.label: p.group for p in found})

    def test_a_clip_that_names_no_group_takes_its_models(self):
        # The Carrack's cargo doors: the clip's words left after the model's are only "cargo"
        [part] = parts("door-021", clips("anvl_crk_door", "anvl_crk_door_cargo_open", "anvl_crk_door_cargo_close"))
        self.assertEqual(("Cargo", "Doors"), (part.label, part.group))

    def test_containers_models_have_groups_of_their_own(self):
        def group(model, clip):
            [part] = parts(model, clips(model, clip))
            return part.group
        self.assertEqual(["Doors", "Doors", "Elevators", "Storage", "Storage", "Seats and Beds", "Seats and Beds",
                          "Screens", "Compartments", "Other"],
                         [group("LoadingPlatformFrontGate_FreightElevator", "open"), group("col_a_shutters_c", "open"),
                          group("LoadingPlatform_FreightElevator", "open"), group("crk_crew_quarters_locker_mid", "close"),
                          group("anvl_crk_gunrack", "anvl_crk_gunrack_close"), group("orig_890j_bridge_seat", "seat_deploy"),
                          group("med_bay_bed_b", "open"), group("rsi_aurora_dashboard_pilot", "dashboard_deploy"),
                          group("anvl_crk_eng_component_case_powerplant", "close"),
                          # "rack" is in Carrack: only gun and weapon racks count
                          group("anvl_carrack_misc", "vtol_open")])

    def test_groups_are_listed_in_order(self):
        self.assertEqual(("Landing Gear", "Doors", "Elevators", "Compartments", "Storage", "Seats and Beds", "Screens",
                          "Other"), GROUP_ORDER)

    def test_a_clip_that_neither_opens_nor_closes_is_no_part(self):
        self.assertEqual([], parts(AURORA, clips(AURORA, f"{AURORA}_vtol", f"{AURORA}_comp_bot_compress")))

    def test_a_part_may_have_only_one_side(self):
        [part] = parts("AEGS_Gladius", clips("AEGS_Gladius", "deploy"))
        self.assertEqual(("AEGS_Gladius", "AEGS_Gladius_anim_deploy", None), (part.label, part.open, part.close))

    def test_a_landing_gear_leg_is_one_part_named_after_its_bone(self):
        leg = "RSI_Aurora_Landing_Gear_anim_rsi_aurora_landing_gear"
        self.assertEqual([Part("RSI_Aurora_Landing_Gear.001", "Wing Landing Gear Right", "Landing Gear",
                               f"{leg}_extend", f"{leg}_retract")],
                         parts("RSI_Aurora_Landing_Gear.001", [f"{leg}_compress", f"{leg}_extend", f"{leg}_retract"],
                               leg=True, name=place_name("Hardpoint_Wing_Landing_Gear_Right")))

    def test_an_items_parts_are_named_after_its_port(self):
        door = "rsi_aurora_gs_exterior_door_left"
        rack = "rsi_aurora_gs_weapon_storage"
        fuel = "rsi_aurora_gs_fuelport_door"
        dash = "rsi_aurora_gs_dashboard_pilot"
        self.assertEqual(["Door Left"], [p.label for p in parts("Door_RN", clips(door, f"{door}_open", f"{door}_close"),
                                                                name=place_name("hardpoint_door_left"))])
        self.assertEqual(["Weapon Rack Left Door", "Weapon Rack Right Door"],
                         [p.label for p in parts("Rack", clips(rack, f"{rack}_left_door_open", f"{rack}_right_door_open"),
                                                 name=place_name("hardpoint_weapon_rack"))])
        self.assertEqual(["Fuelport Door"], [p.label for p in parts("Fuel", clips(fuel, f"{fuel}_door_open"),
                                                                    name=place_name("hardpoint_fuelport_door"))])
        # The clip shares the model's first words: rsi_aurora_gs_dashboard on rsi_aurora_gs_dashboard_pilot
        self.assertEqual(["Dashboard Pilot"], [p.label for p in parts("Dash", clips(dash, "rsi_aurora_gs_dashboard_deploy"),
                                                                      name=place_name("Hardpoint_Dashboard_Pilot"))])

    def test_swept_back_wings_are_a_part_of_their_own(self):
        # The Hornet's legs stand straight only on swept wings, but the wings sweep without the gear too
        sweep = "ANVL_Hornet_anim_wings_sweep_back"
        self.assertEqual([Part("Ship", "Wings Sweep", "Other", sweep, None)],
                         parts("Ship", [sweep, "ANVL_Hornet_anim_chair_turn_back"]))

    def test_a_place_is_named_without_its_hardpoint_or_helper_prefix(self):
        self.assertEqual(["Door Left", "Landing Gear Front", "Seat Pilot"],
                         [place_name(n) for n in ("hardpoint_door_left", "helper_landing_gear_front", "Seat_Pilot")])


if __name__ == "__main__":
    unittest.main()
