"""Star Citizen entities from DataForge: an entity's model, its item ports and its default
loadout as a tree, each item with its own model. The fixtures copy the nesting of SC 4.6's
records (EntityClassDefinition.AEGS_Gladius, Mount_Gimbal_S3, ...)."""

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

from sc_fixtures import GATLING_ID, NO_REF, Game, gladius_game
from io_cryengine_importer.sc_entities import (EntityModel, ItemPort, LandingGear, LoadoutEntry, ObjectContainer,
                                               default_loadout, landing_gears,
                                               entity_model, is_hull_internal, item_ports, model_materials, object_containers,
                                               ship_models, ship_names, ship_paints, TintEntry, tint_palette)

class EntityModelTests(unittest.TestCase):

    def test_a_ship_gives_its_model_with_forward_slashes_its_tint_palette_and_wear(self):
        self.assertEqual(EntityModel("Objects/Spaceships/Ships/AEGS/Gladius/AEGS_Gladius.cga", "",
                                     "TintPaletteTree.aegs_gladius", wear=0.25),
                         entity_model(gladius_game(), "AEGS_Gladius"))

    def test_an_entity_is_found_by_full_record_name_or_id(self):
        dcb = gladius_game()

        self.assertEqual("Objects/Spaceships/Weapon_Mounts/Gimbal/mount_gimbal_s2.cga",
                         entity_model(dcb, "EntityClassDefinition.Mount_Gimbal_S3").geometry)
        self.assertEqual("Objects/Spaceships/Weapons/GATS/gats_s3.cga", entity_model(dcb, GATLING_ID.upper()).geometry)

    def test_an_entity_without_a_model_or_a_record_gives_none(self):
        dcb = gladius_game()

        self.assertIsNone(entity_model(dcb, "POWR_AEGS_S01_Charger"))
        self.assertIsNone(entity_model(dcb, "AEGS_Nonexistent"))

    def test_a_path_written_from_the_sc_root_is_made_game_relative(self):
        # SC 4.6's Controller_Flight_AEGS_Gladius writes "Data/Objects/...": the game dir is Data.
        g = Game()
        g.entity("Controller_Flight", None, g.model("Data/Objects/Spaceships/blades/s01/blad_mite_s01_pl01.cga",
                                                    "Data\\Objects\\Spaceships\\blades\\blades.mtl"))

        self.assertEqual(EntityModel("Objects/Spaceships/blades/s01/blad_mite_s01_pl01.cga",
                                     "Objects/Spaceships/blades/blades.mtl", ""),
                         entity_model(g.open(), "Controller_Flight"))


class ObjectContainerTests(unittest.TestCase):
    def test_a_ships_containers_give_file_offset_and_bone(self):
        g = Game()
        g.entity("ANVL_Carrack", None, g.vehicle(
            ("objectcontainers/ships/anvl/carrack/front.socpak", (0, 0, 0), (0, 37, -3), "animated_interior_front"),
            ("Data\\ObjectContainers\\Ships\\AEGS\\Hammerhead\\tail.socpak", (0, 0, -180), (0, -20, 0), "")),
            folder="entities/spaceships")

        self.assertEqual([ObjectContainer("objectcontainers/ships/anvl/carrack/front.socpak", (0, 37, -3), (0, 0, 0),
                                          "animated_interior_front"),
                          ObjectContainer("ObjectContainers/Ships/AEGS/Hammerhead/tail.socpak", (0, -20, 0), (0, 0, -180),
                                          "")],
                         object_containers(g.open(), "ANVL_Carrack"))

    def test_an_entity_that_isnt_a_vehicle_has_none(self):
        self.assertEqual([], object_containers(gladius_game(), "GATS_BallisticGatling_S3"))
        self.assertEqual([], object_containers(gladius_game(), "No_Such_Ship"))


class LandingGearTests(unittest.TestCase):
    """A vehicle's landing gear is in its own VehicleLandingGearSystem record (SC 4.6's
    RSI_Aurora_LandingSystem), which VehicleComponentParams.landingSystem references."""

    def test_a_ships_gear_give_their_bone_and_model(self):
        g = Game()
        system = g.landing_system("RSI_Aurora_LandingSystem",
                                  ("Hardpoint_Nose_Landing_Gear",
                                   "Objects/Spaceships/Ships/RSI/LandingGear/Aurora/RSI_Aurora_Front_Landing_Gear.cga"),
                                  ("Hardpoint_Wing_Landing_Gear_Left",
                                   "Data\\Objects\\Spaceships\\Ships\\RSI\\LandingGear\\Aurora\\RSI_Aurora_Landing_Gear.cga"),
                                  ("Hardpoint_Wing_Landing_Gear_Right", ""))
        g.entity("RSI_Aurora_GS_LN", None, g.vehicle(landing_system=system), folder="entities/spaceships")

        self.assertEqual([LandingGear("Hardpoint_Nose_Landing_Gear",
                                      "Objects/Spaceships/Ships/RSI/LandingGear/Aurora/RSI_Aurora_Front_Landing_Gear.cga"),
                          LandingGear("Hardpoint_Wing_Landing_Gear_Left",
                                      "Objects/Spaceships/Ships/RSI/LandingGear/Aurora/RSI_Aurora_Landing_Gear.cga")],
                         landing_gears(g.open(), "RSI_Aurora_GS_LN"))

    def test_a_vehicle_without_landing_gear_has_none(self):
        g = Game()
        g.entity("ANVL_Carrack", None, g.vehicle(), folder="entities/spaceships")

        self.assertEqual([], landing_gears(g.open(), "ANVL_Carrack"))
        self.assertEqual([], landing_gears(gladius_game(), "GATS_BallisticGatling_S3"))
        self.assertEqual([], landing_gears(gladius_game(), "No_Such_Ship"))


class ItemPortTests(unittest.TestCase):

    def test_an_items_ports_give_helper_sizes_and_accepted_types(self):
        self.assertEqual([ItemPort("hardpoint_class_2", "hardpoint_weapon", 2, 3, ("WeaponGun.Gun",))],
                         item_ports(gladius_game(), "Mount_Gimbal_S3"))

    def test_a_port_without_a_helper_attaches_at_its_own_name(self):
        g = Game()
        g.entity("Mount_Fixed_S1", None, g.item_ports(g.port("hardpoint_class_1", "", 1, 1, ("WeaponGun", ()))))

        self.assertEqual([ItemPort("hardpoint_class_1", "hardpoint_class_1", 1, 1, ("WeaponGun",))],
                         item_ports(g.open(), "Mount_Fixed_S1"))

    def test_a_port_gives_its_helpers_offset(self):
        g = Game()
        g.entity("Rack", None, g.item_ports(g.port("Pistol_Port_01", "$slot_display_01", 1, 1, ("WeaponPersonal", ()),
                                                    rotation=(0, 0, 180), position=(0, 0.1, 0))))

        port = item_ports(g.open(), "Rack")[0]
        self.assertEqual(((0, 0, 180), (0, 0.1, 0)), (port.rotation, tuple(round(v, 6) for v in port.position)))

    def test_an_entity_without_ports_has_none(self):
        self.assertEqual([], item_ports(gladius_game(), "GATS_BallisticGatling_S3"))


class DefaultLoadoutTests(unittest.TestCase):

    def test_a_ships_loadout_is_a_tree_of_items_with_their_types_models_and_materials(self):
        loadout = default_loadout(gladius_game(), "AEGS_Gladius")

        self.assertEqual(LoadoutEntry("hardpoint_gun_nose", "Mount_Gimbal_S3", "Turret",
                                      "Objects/Spaceships/Weapon_Mounts/Gimbal/mount_gimbal_s2.cga",
                                      (LoadoutEntry("hardpoint_class_2", "GATS_BallisticGatling_S3", "WeaponGun",
                                                    "Objects/Spaceships/Weapons/GATS/gats_s3.cga", (),
                                                    "Objects/Spaceships/Weapons/GATS/gats.mtl"),)),
                         loadout[0])

    def test_items_named_rather_than_referenced_are_found_by_name(self):
        rack = default_loadout(gladius_game(), "AEGS_Gladius")[2]

        self.assertEqual(("MRCK_S03_BEHR_Dual_S02", "Objects/Spaceships/Missile_Racks/mrck_s03_dual.cga"),
                         (rack.item, rack.geometry))
        self.assertEqual(["missile_01_attach", "missile_02_attach"], [e.port for e in rack.entries])
        self.assertEqual("MISL_S02_IR_FSKI_Ignite", rack.entries[1].item)

    def test_items_without_a_model_are_kept_and_empty_ports_are_left_out(self):
        loadout = default_loadout(gladius_game(), "AEGS_Gladius")

        self.assertEqual(LoadoutEntry("hardpoint_powerplant", "POWR_AEGS_S01_Charger", "PowerPlant", "", ()), loadout[1])
        self.assertNotIn("hardpoint_paint", [e.port for e in loadout])

    def test_an_item_missing_from_the_database_keeps_its_name(self):
        g = Game()
        g.entity("AEGS_Gladius", None, g.default(g.loadout(("hardpoint_radar", "RADR_Retired", NO_REF, None))))

        self.assertEqual([LoadoutEntry("hardpoint_radar", "RADR_Retired", "", "", ())],
                         default_loadout(g.open(), "AEGS_Gladius"))

    def test_an_entity_without_a_default_loadout_has_an_empty_one(self):
        self.assertEqual([], default_loadout(gladius_game(), "GATS_BallisticGatling_S3"))


class HullInternalTests(unittest.TestCase):

    def test_components_inside_the_hull_are_told_apart_from_outside_items(self):
        internal = {e.port: is_hull_internal(e) for e in default_loadout(gladius_game(), "AEGS_Gladius")}

        self.assertTrue(internal["Hardpoint_cooler_left"])
        self.assertTrue(internal["hardpoint_powerplant"])
        self.assertFalse(internal["hardpoint_gun_nose"])
        self.assertFalse(internal["hardpoint_missilerack_left_wing_outer"])


class TintPaletteTests(unittest.TestCase):

    def test_a_palette_by_name_with_its_three_entries_and_glass_in_0_to_1(self):
        palette = tint_palette(gladius_game(), "AEGS_Gladius")
        self.assertEqual("aegs_gladius", palette.name)
        self.assertEqual(TintEntry((124 / 255, 134 / 255, 112 / 255), (59 / 255,) * 3, 195 / 255), palette.entries[0])
        self.assertEqual([72 / 255, 163 / 255], [e.tint[0] for e in palette.entries[1:]])
        self.assertEqual((234 / 255, 195 / 255, 136 / 255), palette.glass)

    def test_the_full_record_name_works_too(self):
        self.assertEqual("aegs_gladius", tint_palette(gladius_game(), "TintPaletteTree.aegs_gladius").name)

    def test_a_palette_is_named_after_its_record_as_mtls_name_it(self):
        # SC 4.6's fleetweek_level1_military (the Gladius' FW Green Orange paint) leaves its own name empty;
        # thcn_mining_gadget_1 calls itself tint_palette_test_blue
        g = Game()
        white = ((1, 1, 1), (1, 1, 1), 1)
        g.b.record("TintPaletteTree.fleetweek_level1_military", g.palette, "01010101-0101-0101-0101-010101010101",
                   ("", white, white, white, (1, 1, 1)))
        g.b.record("TintPaletteTree.thcn_mining_gadget_1", g.palette, "02020202-0202-0202-0202-020202020202",
                   ("tint_palette_test_blue", white, white, white, (1, 1, 1)))
        dcb = g.open()
        self.assertEqual("fleetweek_level1_military", tint_palette(dcb, "fleetweek_level1_military").name)
        self.assertEqual("thcn_mining_gadget_1", tint_palette(dcb, "thcn_mining_gadget_1").name)

    def test_an_unknown_palette(self):
        self.assertIsNone(tint_palette(gladius_game(), "nope"))


class ShipPaintTests(unittest.TestCase):

    def test_each_subgeometry_entry_is_a_paint_named_after_its_tag(self):
        paints = ship_paints(gladius_game(), "AEGS_Gladius")
        self.assertEqual(["Gladius FW White Camo", "GladiusValiant"], [p.name for p in paints])

    def test_a_paint_gives_its_material_palette_and_wear(self):
        camo, valiant = ship_paints(gladius_game(), "AEGS_Gladius")
        self.assertEqual("Objects/Spaceships/Ships/AEGS/Gladius/aegs_gladius_camo_fw21.mtl", camo.material)
        self.assertEqual("fleetweek_level2_camo", camo.palette.name)
        self.assertEqual(200 / 255, camo.palette.entries[0].gloss)
        self.assertEqual(("", "aegs_gladius", 0.5), (valiant.material, valiant.palette.name, valiant.wear))

    def test_an_entity_without_paints_has_none(self):
        self.assertEqual([], ship_paints(gladius_game(), "COOL_AEGS_S01_Bracer"))
        self.assertEqual([], ship_paints(gladius_game(), "POWR_AEGS_S01_Charger"))


class ShipNameTests(unittest.TestCase):

    def test_ships_and_ground_vehicles_are_listed_by_short_name_sorted_with_variants_but_no_templates(self):
        self.assertEqual(["AEGS_Gladius", "AEGS_Gladius_PU_AI_Derelict", "ANVL_Arrow", "TMBL_Cyclone"],
                         ship_names(gladius_game()))


class ModelsTests(unittest.TestCase):

    def test_a_ship_needs_its_own_model_and_each_distinct_item_model_once(self):
        dcb = gladius_game()

        self.assertEqual(["Objects/Spaceships/Ships/AEGS/Gladius/AEGS_Gladius.cga",
                          "Objects/Spaceships/Weapon_Mounts/Gimbal/mount_gimbal_s2.cga",
                          "Objects/Spaceships/Weapons/GATS/gats_s3.cga",
                          "Objects/Spaceships/Missile_Racks/mrck_s03_dual.cga",
                          "Objects/Spaceships/Missiles/misl_s02.cga",
                          "Objects/Spaceships/Coolers/cool_aegs_s01.cga"],
                         ship_models(entity_model(dcb, "AEGS_Gladius"), default_loadout(dcb, "AEGS_Gladius")))

    def test_the_models_dataforge_names_a_material_for_give_it(self):
        dcb = gladius_game()

        self.assertEqual({"Objects/Spaceships/Weapons/GATS/gats_s3.cga": "Objects/Spaceships/Weapons/GATS/gats.mtl"},
                         model_materials(entity_model(dcb, "AEGS_Gladius"), default_loadout(dcb, "AEGS_Gladius")))


if __name__ == "__main__":
    unittest.main()
