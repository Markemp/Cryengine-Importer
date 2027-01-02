"""DataForge files with Star Citizen entity records shaped like SC 4.6's (EntityClassDefinition.AEGS_Gladius,
Mount_Gimbal_S3, ...), for the sc_entities and ship import tests. No bpy."""

import uuid

from dataforge_fixtures import BYTE, CLASS, INT32, SINGLE, REFERENCE, STRING, STRONG_POINTER, Arr, DataForgeBuilder, Prop, Ptr, Ref
from io_cryengine_importer.dataforge import DataForge

NO_REF = Ref("00000000-0000-0000-0000-000000000000")
PALETTE_ID = "6048f4e2-cccb-c978-e90a-674923548f91"
CAMO_PALETTE_ID = "0f0e0d0c-0b0a-0908-0706-050403020100"


class Game:
    """A DataForge file with entity records shaped like SC's."""

    def __init__(self):
        b = self.b = DataForgeBuilder()
        srgb = b.struct("SRGB8", Prop("r", BYTE), Prop("g", BYTE), Prop("b", BYTE))
        tint_entry = b.struct("TintEntry", Prop("tintColor", CLASS, srgb), Prop("specColor", CLASS, srgb),
                              Prop("glossiness", BYTE))
        tint_palette = b.struct("TintPalette", Prop("name", STRING), Prop("entryA", CLASS, tint_entry),
                                Prop("entryB", CLASS, tint_entry), Prop("entryC", CLASS, tint_entry),
                                Prop("glassColor", CLASS, srgb))
        self.palette = b.struct("TintPaletteTree", Prop("root", CLASS, tint_palette))
        path = b.struct("GlobalResourceGeometry", Prop("path", STRING))
        material = b.struct("GlobalResourceMaterial", Prop("path", STRING))
        palette_ref = b.struct("TintPaletteRef", Prop("RootRecord", REFERENCE))
        data = b.struct("SGeometryDataParams", Prop("Geometry", CLASS, path), Prop("Material", CLASS, material),
                        Prop("Palette", CLASS, palette_ref), Prop("Wear", SINGLE))
        # SC's SubGeometry entries are SGeometryNodeParams too; the reader only goes by field names.
        sub_node = b.struct("SGeometrySubNodeParams", Prop("Tags", STRING), Prop("Geometry", CLASS, data))
        self.variant_node = b.struct("SGeometryMaterialVariantParams", Prop("Tags", STRING), Prop("Material", CLASS, material))
        variants = b.struct("SGeometryMaterialParams", Prop("materialVariants", CLASS, self.variant_node, array=True))
        node = b.struct("SGeometryNodeParams", Prop("Geometry", CLASS, data),
                        Prop("SubGeometry", CLASS, sub_node, array=True))
        self.geometry = b.struct("SGeometryResourceParams", Prop("Geometry", CLASS, node),
                                 Prop("Material", CLASS, variants))

        self.entry = b.struct("SItemPortLoadoutEntryParams", Prop("itemPortName", STRING),
                              Prop("entityClassName", STRING), Prop("entityClassReference", REFERENCE),
                              Prop("loadout", STRONG_POINTER))
        self.manual = b.struct("SItemPortLoadoutManualParams", Prop("entries", CLASS, self.entry, array=True))
        self.xml_loadout = b.struct("SItemPortLoadoutXMLParams", Prop("loadoutPath", STRING))
        self.random_loadout = b.struct("SItemPortLoadoutRandomGeneratedParams", Prop("seed", INT32))
        outfit = b.struct("SItemPortLoadoutOutfitTagParams", Prop("Loadouts", STRONG_POINTER, array=True))
        self.outfits = b.struct("SItemPortLoadoutOutfitParams", Prop("BaseLoadout", STRONG_POINTER),
                                Prop("Outfits", CLASS, outfit, array=True))
        self.default_loadout = b.struct("SEntityComponentDefaultLoadoutParams", Prop("loadout", STRONG_POINTER))

        vec3 = b.struct("Vec3", Prop("x", SINGLE), Prop("y", SINGLE), Prop("z", SINGLE))
        ang3 = b.struct("Ang3", Prop("x", SINGLE), Prop("y", SINGLE), Prop("z", SINGLE))
        quat_t = b.struct("QuatT", Prop("Rotation", CLASS, ang3), Prop("Position", CLASS, vec3))
        types = b.struct("SItemPortDefTypes", Prop("Type", STRING), Prop("SubTypes", STRING, array=True))
        helper = b.struct("SItemPortDefHelper", Prop("Name", STRING), Prop("Offset", CLASS, quat_t))
        helper_node = b.struct("SItemPortDefHelperNode", Prop("Helper", CLASS, helper))
        attachment = b.struct("SItemPortDefAttachmentImplementationEntity", Prop("Helper", CLASS, helper_node))
        self.port_def = b.struct("SItemPortDef", Prop("Name", STRING), Prop("MinSize", INT32), Prop("MaxSize", INT32),
                             Prop("Types", CLASS, types, array=True),
                             Prop("AttachmentImplementation", STRONG_POINTER))
        self.attachment = attachment
        self.ports = b.struct("SItemPortContainerComponentParams", Prop("Ports", CLASS, self.port_def, array=True))

        item_def = b.struct("SItemDefinition", Prop("Type", STRING), Prop("SubType", STRING), Prop("Tags", STRING))
        self.attachable = b.struct("SAttachableComponentParams", Prop("AttachDef", CLASS, item_def))

        container = b.struct("SVehicleObjectContainerParams", Prop("fileName", STRING), Prop("Offset", CLASS, quat_t),
                             Prop("boneName", STRING))
        self.vehicle_params = b.struct("VehicleComponentParams", Prop("vehicleDefinition", STRING),
                                       Prop("objectContainers", CLASS, container, array=True),
                                       Prop("landingSystem", REFERENCE))
        gear = b.struct("VehicleLandingGear", Prop("bone", STRING), Prop("geometry", CLASS, path))
        self.landing_gear_system = b.struct("VehicleLandingGearSystem", Prop("gears", CLASS, gear, array=True))

        chunk = b.struct("SCItemClothingMeshChunkParams", Prop("MeshChunk", STRING), Prop("Layer", INT32))
        hidden = b.struct("SCItemClothingHiddenPartsParams", Prop("PortName", STRING))
        self.clothing_params = b.struct("SCItemClothingParams", Prop("Chunks", CLASS, chunk, array=True),
                                        Prop("HiddenParts", CLASS, hidden, array=True))

        self.entity_def = b.struct("EntityClassDefinition", Prop("Components", STRONG_POINTER, array=True))

    def item_type(self, attach_type, sub_type="UNDEFINED", tags=""):
        return Ptr(self.attachable, self.b.instance(self.attachable, (attach_type, sub_type, tags)))

    def xml(self, path):
        return Ptr(self.xml_loadout, self.b.instance(self.xml_loadout, path))

    def dressed(self, base, *outfits):
        """An actor's loadout: its base .xml and its outfits'."""
        rows = tuple((Arr(tuple(self.xml(path) for path in outfit)),) for outfit in outfits)
        return self.default(Ptr(self.outfits, self.b.instance(self.outfits, self.xml(base), Arr(rows))))

    def random_looks(self):
        return self.default(Ptr(self.random_loadout, self.b.instance(self.random_loadout, 7)))

    def clothing(self, zones, hides=()):
        """zones: (zone, layer); hides: port names."""
        return Ptr(self.clothing_params, self.b.instance(self.clothing_params, Arr(tuple(zones)), Arr(tuple((h,) for h in hides))))

    def model(self, geometry, material="", palette=NO_REF, wear=0.0, paints=(), subs=(), variants=()):
        """paints: its SubGeometry, (tags, material, palette Ref, wear), or subs, (tags, model[, material]).
        variants: (tags, material)."""
        subs = (tuple((tags, ((geometry,), (mtl,), (ref,), w)) for tags, mtl, ref, w in paints)
                + tuple((tags, ((model,), (mtl[0] if mtl else "",), (NO_REF,), 0.0)) for tags, model, *mtl in subs))
        return Ptr(self.geometry, self.b.instance(self.geometry, (((geometry,), (material,), (palette,), wear),
                                                                  Arr(subs)),
                                                        (Arr(tuple((tags, (mtl,)) for tags, mtl in variants)),)))

    def loadout(self, *entries):
        """entries: (port, class name, Ref or NO_REF, child loadout Ptr or None)."""
        return Ptr(self.manual, self.b.instance(self.manual, Arr(tuple(entries))))

    def port(self, name, helper, min_size, max_size, *types, rotation=(0, 0, 0), position=(0, 0, 0)):
        """types: (type, (subtypes...)); rotation (degrees) and position: the helper's Offset."""
        impl = Ptr(self.attachment, self.b.instance(self.attachment, ((helper, (rotation, position)),)))
        return (name, min_size, max_size, Arr(tuple((t, Arr(tuple(subs))) for t, subs in types)), impl)

    def entity(self, name, record_id=None, *components, folder="entities/scitem/ships"):
        self.b.record(f"EntityClassDefinition.{name}", self.entity_def, record_id or str(uuid.uuid4()), Arr(components),
                      file_name=f"libs/foundry/records/{folder}/{name.lower()}.xml")

    def default(self, loadout):
        return Ptr(self.default_loadout, self.b.instance(self.default_loadout, loadout))

    def vehicle(self, *containers, landing_system=NO_REF):
        """containers: (file name, rotation (x, y, z) in degrees, position (x, y, z), bone name)."""
        rows = tuple((name, (rotation, position), bone) for name, rotation, position, bone in containers)
        return Ptr(self.vehicle_params, self.b.instance(self.vehicle_params, "", Arr(rows), landing_system))

    def landing_system(self, name, *gears):
        """A VehicleLandingGearSystem record; gears: (bone, model). Returns its Ref."""
        record_id = str(uuid.uuid4())
        self.b.record(f"VehicleLandingGearSystem.{name}", self.landing_gear_system, record_id,
                      Arr(tuple((bone, (model,)) for bone, model in gears)),
                      file_name=f"libs/foundry/records/entities/scitem/ships/landingsystem/{name.lower()}.xml")
        return Ref(record_id)

    def item_ports(self, *ports):
        return Ptr(self.ports, self.b.instance(self.ports, Arr(ports)))

    def open(self):
        return DataForge(self.b.build())


GIMBAL_ID = "11111111-2222-3333-4444-555555555555"
GATLING_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def gladius_builder(containers=(), gimbal_helper="hardpoint_weapon", gun_offset=((0, 0, 0), (0, 0, 0)), gear=()):
    """The Gladius with a few loadout items, as a Game (write g.b.build() to make a Game2.dcb).
    containers: its object containers, as Game.vehicle takes them; gimbal_helper: the helper the
    gimbal's gun port names, gun_offset its Offset (rotation in degrees, position); gear: its landing
    gear, as Game.landing_system takes them."""
    g = Game()
    landing = g.landing_system("AEGS_Gladius_LandingSystem", *gear) if gear else NO_REF
    g.b.record("TintPaletteTree.aegs_gladius", g.palette, PALETTE_ID,
               ("aegs_gladius", ((124, 134, 112), (59, 59, 59), 195), ((72, 76, 66), (59, 59, 59), 131),
                ((163, 135, 83), (59, 59, 59), 178), (234, 195, 136)))
    g.b.record("TintPaletteTree.fleetweek_level2_camo", g.palette, CAMO_PALETTE_ID,
               ("fleetweek_level2_camo", ((240, 240, 240), (59, 59, 59), 200), ((20, 20, 20), (59, 59, 59), 100),
                ((200, 30, 30), (59, 59, 59), 150), (200, 200, 200)))
    g.entity("GATS_BallisticGatling_S3", GATLING_ID, g.model("Objects\\Spaceships\\Weapons\\GATS\\gats_s3.cga",
                                                             "Objects/Spaceships/Weapons/GATS/gats.mtl"),
             g.item_type("WeaponGun", "Gun"))
    g.entity("Mount_Gimbal_S3", GIMBAL_ID, g.model("Objects/Spaceships/Weapon_Mounts/Gimbal/mount_gimbal_s2.cga"),
             g.item_ports(g.port("hardpoint_class_2", gimbal_helper, 2, 3, ("WeaponGun", ("Gun",)),
                                 rotation=gun_offset[0], position=gun_offset[1])),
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
             g.model("Objects\\Spaceships\\Ships\\AEGS\\Gladius\\AEGS_Gladius.cga", "", Ref(PALETTE_ID), 0.25,
                     paints=(("Paint_Gladius_FW_White_Camo", "Objects/Spaceships/Ships/AEGS/Gladius/aegs_gladius_camo_fw21.mtl",
                              Ref(CAMO_PALETTE_ID), 0.0),
                             ("GladiusValiant", "", Ref(PALETTE_ID), 0.5),
                             ("Paint_Gladius_Nothing", "", NO_REF, 0.0))),
             g.default(g.loadout(("hardpoint_gun_nose", "", Ref(GIMBAL_ID), gun),
                                 ("hardpoint_powerplant", "POWR_AEGS_S01_Charger", NO_REF, None),
                                 ("hardpoint_missilerack_left_wing_outer", "MRCK_S03_BEHR_Dual_S02", NO_REF, missiles),
                                 ("hardpoint_paint", "", NO_REF, None),
                                 ("Hardpoint_cooler_left", "COOL_AEGS_S01_Bracer", NO_REF, None),
                                 ("hardpoint_gun_right_wing", "", Ref(GIMBAL_ID), gun))),
             *([g.vehicle(*containers, landing_system=landing)] if containers or gear else []),
             folder="entities/spaceships")
    g.entity("AEGS_Gladius_PU_AI_Derelict", None, folder="entities/spaceships")
    g.entity("AEGS_Gladius_Template", None, folder="entities/spaceships")
    g.entity("ANVL_Arrow", None, folder="entities/spaceships")
    g.entity("TMBL_Cyclone", None, folder="entities/groundvehicles")
    return g


def gladius_game():
    return gladius_builder().open()
