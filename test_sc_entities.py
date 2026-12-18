"""Star Citizen entities from DataForge: an entity's model, its item ports and its default
loadout as a tree, each item with its own model. The fixtures copy the nesting of SC 4.6's
records (EntityClassDefinition.AEGS_Gladius, Mount_Gimbal_S3, ...)."""

import sys
import unittest
import uuid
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

from dataforge_fixtures import CLASS, INT32, REFERENCE, STRING, STRONG_POINTER, Arr, DataForgeBuilder, Prop, Ptr, Ref
from io_cryengine_importer.dataforge import DataForge
from io_cryengine_importer.sc_entities import (EntityModel, ItemPort, LoadoutEntry, default_loadout, entity_model,
                                               is_hull_internal, item_ports, ship_models, ship_names)

NO_REF = Ref("00000000-0000-0000-0000-000000000000")
PALETTE_ID = "6048f4e2-cccb-c978-e90a-674923548f91"


class Game:
    """A DataForge file with entity records shaped like SC's."""

    def __init__(self):
        b = self.b = DataForgeBuilder()
        self.palette = b.struct("TintPaletteTree", Prop("name", STRING))
        path = b.struct("GlobalResourceGeometry", Prop("path", STRING))
        material = b.struct("GlobalResourceMaterial", Prop("path", STRING))
        palette_ref = b.struct("TintPaletteRef", Prop("RootRecord", REFERENCE))
        data = b.struct("SGeometryDataParams", Prop("Geometry", CLASS, path), Prop("Material", CLASS, material),
                        Prop("Palette", CLASS, palette_ref))
        node = b.struct("SGeometryNodeParams", Prop("Geometry", CLASS, data))
        self.geometry = b.struct("SGeometryResourceParams", Prop("Geometry", CLASS, node))

        self.entry = b.struct("SItemPortLoadoutEntryParams", Prop("itemPortName", STRING),
                              Prop("entityClassName", STRING), Prop("entityClassReference", REFERENCE),
                              Prop("loadout", STRONG_POINTER))
        self.manual = b.struct("SItemPortLoadoutManualParams", Prop("entries", CLASS, self.entry, array=True))
        self.default_loadout = b.struct("SEntityComponentDefaultLoadoutParams", Prop("loadout", STRONG_POINTER))

        types = b.struct("SItemPortDefTypes", Prop("Type", STRING), Prop("SubTypes", STRING, array=True))
        helper = b.struct("SItemPortDefHelper", Prop("Name", STRING))
        helper_node = b.struct("SItemPortDefHelperNode", Prop("Helper", CLASS, helper))
        attachment = b.struct("SItemPortDefAttachmentImplementationEntity", Prop("Helper", CLASS, helper_node))
        self.port_def = b.struct("SItemPortDef", Prop("Name", STRING), Prop("MinSize", INT32), Prop("MaxSize", INT32),
                             Prop("Types", CLASS, types, array=True),
                             Prop("AttachmentImplementation", STRONG_POINTER))
        self.attachment = attachment
        self.ports = b.struct("SItemPortContainerComponentParams", Prop("Ports", CLASS, self.port_def, array=True))

        item_def = b.struct("SItemDefinition", Prop("Type", STRING), Prop("SubType", STRING))
        self.attachable = b.struct("SAttachableComponentParams", Prop("AttachDef", CLASS, item_def))

        self.entity_def = b.struct("EntityClassDefinition", Prop("Components", STRONG_POINTER, array=True))

    def item_type(self, attach_type, sub_type="UNDEFINED"):
        return Ptr(self.attachable, self.b.instance(self.attachable, (attach_type, sub_type)))

    def model(self, geometry, material="", palette=NO_REF):
        return Ptr(self.geometry, self.b.instance(self.geometry, (((geometry,), (material,), (palette,)),)))

    def loadout(self, *entries):
        """entries: (port, class name, Ref or NO_REF, child loadout Ptr or None)."""
        return Ptr(self.manual, self.b.instance(self.manual, Arr(tuple(entries))))

    def port(self, name, helper, min_size, max_size, *types):
        """types: (type, (subtypes...))."""
        impl = Ptr(self.attachment, self.b.instance(self.attachment, ((helper,),)))
        return (name, min_size, max_size, Arr(tuple((t, Arr(tuple(subs))) for t, subs in types)), impl)

    def entity(self, name, record_id=None, *components, folder="entities/scitem/ships"):
        self.b.record(f"EntityClassDefinition.{name}", self.entity_def, record_id or str(uuid.uuid4()), Arr(components),
                      file_name=f"libs/foundry/records/{folder}/{name.lower()}.xml")

    def default(self, loadout):
        return Ptr(self.default_loadout, self.b.instance(self.default_loadout, loadout))

    def item_ports(self, *ports):
        return Ptr(self.ports, self.b.instance(self.ports, Arr(ports)))

    def open(self):
        return DataForge(self.b.build())


GIMBAL_ID = "11111111-2222-3333-4444-555555555555"
GATLING_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def gladius_game():
    g = Game()
    g.b.record("TintPaletteTree.aegs_gladius", g.palette, PALETTE_ID, "aegs_gladius")
    g.entity("GATS_BallisticGatling_S3", GATLING_ID, g.model("Objects\\Spaceships\\Weapons\\GATS\\gats_s3.cga"),
             g.item_type("WeaponGun", "Gun"))
    g.entity("Mount_Gimbal_S3", GIMBAL_ID, g.model("Objects/Spaceships/Weapon_Mounts/Gimbal/mount_gimbal_s2.cga"),
             g.item_ports(g.port("hardpoint_class_2", "hardpoint_weapon", 2, 3, ("WeaponGun", ("Gun",)))),
             g.item_type("Turret", "GunTurret"))
    g.entity("POWR_AEGS_S01_Charger", None, g.item_type("PowerPlant", "Power"))  # no model
    g.entity("COOL_AEGS_S01_Bracer", None, g.model("Objects/Spaceships/Coolers/cool_aegs_s01.cga"), g.item_type("Cooler"))
    g.entity("MISL_S02_IR_FSKI_Ignite", None, g.model("Objects/Spaceships/Missiles/misl_s02.cga"),
             g.item_type("Missile", "Missile"))
    g.entity("MRCK_S03_BEHR_Dual_S02", None, g.model("Objects/Spaceships/Missile_Racks/mrck_s03_dual.cga"),
             g.item_type("MissileLauncher", "MissileRack"))
    gun = g.loadout(("hardpoint_class_2", "", Ref(GATLING_ID), None))
    missiles = g.loadout(("missile_01_attach", "MISL_S02_IR_FSKI_Ignite", NO_REF, None),
                         ("missile_02_attach", "MISL_S02_IR_FSKI_Ignite", NO_REF, None))
    g.entity("AEGS_Gladius", None,
             g.model("Objects\\Spaceships\\Ships\\AEGS\\Gladius\\AEGS_Gladius.cga", "", Ref(PALETTE_ID)),
             g.default(g.loadout(("hardpoint_gun_nose", "", Ref(GIMBAL_ID), gun),
                                 ("hardpoint_powerplant", "POWR_AEGS_S01_Charger", NO_REF, None),
                                 ("hardpoint_missilerack_left_wing_outer", "MRCK_S03_BEHR_Dual_S02", NO_REF, missiles),
                                 ("hardpoint_paint", "", NO_REF, None),
                                 ("Hardpoint_cooler_left", "COOL_AEGS_S01_Bracer", NO_REF, None),
                                 ("hardpoint_gun_right_wing", "", Ref(GIMBAL_ID), gun))),
             folder="entities/spaceships")
    g.entity("AEGS_Gladius_PU_AI_Derelict", None, folder="entities/spaceships")
    g.entity("AEGS_Gladius_Template", None, folder="entities/spaceships")
    g.entity("ANVL_Arrow", None, folder="entities/spaceships")
    return g.open()


class EntityModelTests(unittest.TestCase):

    def test_a_ship_gives_its_model_with_forward_slashes_and_its_tint_palette(self):
        self.assertEqual(EntityModel("Objects/Spaceships/Ships/AEGS/Gladius/AEGS_Gladius.cga", "",
                                     "TintPaletteTree.aegs_gladius"),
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


class ItemPortTests(unittest.TestCase):

    def test_an_items_ports_give_helper_sizes_and_accepted_types(self):
        self.assertEqual([ItemPort("hardpoint_class_2", "hardpoint_weapon", 2, 3, ("WeaponGun.Gun",))],
                         item_ports(gladius_game(), "Mount_Gimbal_S3"))

    def test_a_port_without_a_helper_attaches_at_its_own_name(self):
        g = Game()
        g.entity("Mount_Fixed_S1", None, g.item_ports(g.port("hardpoint_class_1", "", 1, 1, ("WeaponGun", ()))))

        self.assertEqual([ItemPort("hardpoint_class_1", "hardpoint_class_1", 1, 1, ("WeaponGun",))],
                         item_ports(g.open(), "Mount_Fixed_S1"))

    def test_an_entity_without_ports_has_none(self):
        self.assertEqual([], item_ports(gladius_game(), "GATS_BallisticGatling_S3"))


class DefaultLoadoutTests(unittest.TestCase):

    def test_a_ships_loadout_is_a_tree_of_items_with_their_types_and_models(self):
        loadout = default_loadout(gladius_game(), "AEGS_Gladius")

        self.assertEqual(LoadoutEntry("hardpoint_gun_nose", "Mount_Gimbal_S3", "Turret",
                                      "Objects/Spaceships/Weapon_Mounts/Gimbal/mount_gimbal_s2.cga",
                                      (LoadoutEntry("hardpoint_class_2", "GATS_BallisticGatling_S3", "WeaponGun",
                                                    "Objects/Spaceships/Weapons/GATS/gats_s3.cga", ()),)),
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


class ShipNameTests(unittest.TestCase):

    def test_ships_are_listed_by_short_name_sorted_with_variants_but_no_templates(self):
        self.assertEqual(["AEGS_Gladius", "AEGS_Gladius_PU_AI_Derelict", "ANVL_Arrow"], ship_names(gladius_game()))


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


if __name__ == "__main__":
    unittest.main()
