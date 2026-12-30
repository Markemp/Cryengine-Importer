import os
import sys
import tempfile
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

from io_cryengine_importer.weapons import item_models, primary_weapon  # noqa: E402

FELINE = """<item name="CellFeline" class="Weapon" category="primary">
 <geometry>
  <firstperson name="Objects/weapons/us/feline/feline_cell_fp.cdf" GAME="SP"/>
  <thirdperson name="Objects/weapons/us/feline/feline_tp.cdf" GAME="SP"/>
  <thirdperson name="Objects/weapons/us/feline/feline_mp_tp.cgf" GAME="MP"/>
 </geometry>
</item>"""
KVOLT = """<item name="K-Volt" class="Weapon"><geometry>
 <thirdperson name="Objects/weapons/us/kvolt/k-volt_tp.cgf" angles="0,0,0"/></geometry></item>"""
CELL_KVOLT = """<item name="CellK-Volt" inherit="K-Volt" class="Weapon"><geometry>
 <thirdperson name="Objects/weapons/us/kvolt/k-volt_tp.cgf" material="Objects/weapons/us/kvolt/kvolt_tp_cell.mtl"/>
 </geometry></item>"""
INHERITED = """<item name="KVoltElite" inherit="K-Volt" class="Weapon"/>"""
PACK = """<EquipPack name="CELL_Trooper" primary="CellFeline"><Items><CellFeline type="ItemGivable" setup="|LaserSight|"/>
 <AIEMPGrenades type="ItemGivable"/></Items></EquipPack>"""


class TestWeapons(unittest.TestCase):
    """Crysis 3: an equipment pack's primary item, its third-person model from the item's script."""
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        for path, text in (("Scripts/Entities/Items/Crysis2/Weapons/Humans/CellFeline.xml", FELINE),
                           ("Scripts/Entities/Items/Crysis2/Weapons/Humans/K-Volt.xml", KVOLT),
                           ("Scripts/Entities/Items/Crysis2/Weapons/Humans/CellK-Volt.xml", CELL_KVOLT),
                           ("Scripts/Entities/Items/Other/KVoltElite.xml", INHERITED),
                           ("Scripts/Entities/Items/ItemPackages.xml", "<ItemPackages/>"),
                           ("Scripts/Entities/Items/Broken.xml", "<item name="),
                           ("Libs/EquipmentPacks/CELL_Trooper.xml", PACK),
                           ("Libs/EquipmentPacks/Unarmed.xml", '<EquipPack name="Unarmed" primary="NoWeapon"/>')):
            os.makedirs(os.path.dirname(os.path.join(self.folder.name, path)), exist_ok=True)
            with open(os.path.join(self.folder.name, path), "w") as f:
                f.write(text)
        self.items = item_models(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_single_player_third_person_model(self):
        self.assertEqual(("Objects/weapons/us/feline/feline_tp.cdf", None), self.items["cellfeline"])

    def test_material_override(self):
        self.assertEqual(("Objects/weapons/us/kvolt/k-volt_tp.cgf", "Objects/weapons/us/kvolt/kvolt_tp_cell.mtl"),
                         self.items["cellk-volt"])

    def test_inherited_geometry(self):
        self.assertEqual(("Objects/weapons/us/kvolt/k-volt_tp.cgf", None), self.items["kvoltelite"])

    def test_primary_of_a_pack(self):
        self.assertEqual(("Objects/weapons/us/feline/feline_tp.cdf", None),
                         primary_weapon("cell_trooper", self.folder.name, self.items))

    def test_no_weapon(self):
        for pack in ("Unarmed", "Gone", None):
            self.assertIsNone(primary_weapon(pack, self.folder.name, self.items), pack)


if __name__ == "__main__":
    unittest.main()
