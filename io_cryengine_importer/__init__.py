# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

# <pep8 compliant>

# Cryengine Importer 4.0 (Blender Python module)
# https://www.heffaypresents.com/GitHub

import bpy
import bpy.types
import bpy.utils
from bpy.props import (
        BoolProperty,
        CollectionProperty,
        FloatProperty,
        IntProperty,
        PointerProperty,
        StringProperty,
        EnumProperty)
from bpy_extras.io_utils import ImportHelper, orientation_helper

import os
import posixpath
from . import Cryengine_Importer
from . import converter
from . import animations
from . import bones
from . import sc_animations, sc_lights, sc_parts, sky, vehicle_import
from . import material_sets
from . import cast, cutscenes, human_rig, level_pak, level_regions, regions
from . import materials, texture_size, unsplitter
from .import_report import ImportReport
from .placements import chosen_by_default, descendants

# Handoff state for the modal animation import operator
_anim_import_state = {
    "anim_files": [],
    "armature": None,
    "asset_name": "",
    "save_path": None,  # auto-save target once all clips are in
    "in_place": False,  # take each clip's ground travel out of the root bone
    "model": None,  # name actions after their clip, without this model's name (Asset import)
}

def _selected_file_ok(op):
    """Blender's file browser can't disable its Import button: with nothing
    selected the operator gets '<folder>\\.ext' or a folder. Reject anything
    but an existing file of the importer's type before touching the scene."""
    path = op.properties.filepath
    extensions = getattr(op, "extensions", (op.filename_ext,))
    if os.path.isfile(path) and path.lower().endswith(extensions):
        return True
    op.report({'ERROR'}, f"Select a {' / '.join(extensions)} file to import.")
    return False

bl_info = {
    "name": 'Cryengine Importer',
    "description": 'Imports Cryengine assets converted to USD with Cryengine Converter.',
    "author": 'Geoff Gerber',
    "category": 'Import-Export',
    "version": (4, 0, 0),
    "blender": (5, 0, 0),
    "location": 'File > Import-Export',
    "warning": 'Requires all Cryengine .cga and .cgf files to be converted to USD (.usda) using Cryengine Converter 2.0 prior to use.',
    "doc_url": 'https://github.com/markemp/Cryengine-Importer',
    "support": "COMMUNITY"
    }

@orientation_helper(axis_forward='Y', axis_up='Z')
class AssetImporter(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.cryassets"
    bl_label = "Import Cryengine Asset"
    bl_options = {'PRESET', 'UNDO'}
    filename_ext = ".usda"
    check_extension: BoolProperty(
        default=True)
    filter_glob: StringProperty(
        default="*.usda",
        options={'HIDDEN'})
    import_animations: BoolProperty(
        name="Import Animations",
        description="Import animation files found in the same directory",
        default=True)
    animation_filter: StringProperty(
        name="Animation Filter",
        description="Filename pattern to filter animations (e.g. *idle*, *run*)",
        default="*")
    animation_max_count: IntProperty(
        name="Max Animations",
        description="Maximum number of animations to import (0 = unlimited)",
        default=0,
        min=0)

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        filepath = self.properties.filepath
        objects = Cryengine_Importer.import_asset_geometry(filepath)

        if self.import_animations:
            anim_files, armature = Cryengine_Importer.discover_asset_animations(filepath, objects)
            if anim_files and armature:
                anim_files = animations.filter_animation_files(anim_files, self.animation_filter)

                # Apply max count limit
                if self.animation_max_count > 0:
                    anim_files = anim_files[:self.animation_max_count]

                if anim_files:
                    _anim_import_state["anim_files"] = anim_files
                    _anim_import_state["armature"] = armature
                    _anim_import_state["asset_name"] = os.path.basename(filepath)
                    _anim_import_state["save_path"] = None
                    _anim_import_state["in_place"] = False
                    _anim_import_state["model"] = Cryengine_Importer.asset_name(filepath)
                    bpy.ops.import_scene.cryassets_anims('INVOKE_DEFAULT')

        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.prop(self, "import_animations")
        sub = layout.column()
        sub.enabled = self.import_animations
        sub.prop(self, "animation_filter")
        sub.prop(self, "animation_max_count")

@orientation_helper(axis_forward='Y', axis_up='Z')
class MechImporter(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.mech"
    bl_label = "Import Mech"
    bl_options = {'PRESET', 'UNDO'}
    filename_ext = ".cdf"
    check_extension: BoolProperty(
        default=True)
    auto_save_file: BoolProperty(
        name="Save File",
        description="Automatically save file",
        default=True)
    filter_glob: StringProperty(
        default="*.cdf",
        options={'HIDDEN'}
    )
    add_control_bones: BoolProperty(
        name="Add Control Bones",
        description="Add IK bones to make creating animations easier",
        default=True)
    import_loadouts: BoolProperty(
        name="Import Loadouts",
        description="Link variant-specific weapons into Variants/<VARIANT> collections "
                    "by reading Libs/MechLoadout/<variant>.xml",
        default=True)
    convert_models: BoolProperty(
        name="Convert Models",
        description="Convert the mech's body and cockpit models whose .usda is missing or from an older converter, "
                    "with their animations, with Cryengine Converter (set in the add-on preferences, or found "
                    "automatically). The first import of a mech takes a few minutes",
        default=True)
    import_animations: BoolProperty(
        name="Import Animations",
        description="Import the mech's animation clips as actions for use in the NLA",
        default=False)
    animation_filter: StringProperty(
        name="Filter",
        description="Filename pattern to filter animations (e.g. walk, *run_fwd*)",
        default="")
    in_place_animations: BoolProperty(
        name="In Place",
        description="Hold the root bone at its first frame so clips play in place, as the game does. "
                    "Each clip's motion is kept on its action as root_distance, root_speed, "
                    "root_travel and root_turn",
        default=True)
    texture_type: EnumProperty(
        name="Texture Type",
        description="Identify the type of texture file imported into the Texture nodes.",
        items=(('ON', "DDS", "Reference DDS files for textures."),
               ('OFF', "TIF", "Reference TIF files for textures."),
        ))
    use_dds: BoolProperty(
        name = "Use DDS",
        description = "Use DDS format for image textures",
        default = True)
    use_tif: BoolProperty(
        name = "Use TIF",
        description = "Use TIF format for image textures",
        default = False)

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        if self.texture_type == 'OFF':
            self.use_tif = True
            self.use_dds = False
        else:
            self.use_dds = True
            self.use_tif = False
        keywords = self.as_keywords(ignore=("texture_type", 
                                            "filter_glob",
                                            "import_animations",
                                            "animation_filter",
                                            "in_place_animations",
                                            "path_mode",
                                            "filepath",
                                            "check_extension",
                                            "axis_forward",
                                            "axis_up"))
        fdir = self.properties.filepath
        keywords["path"] = fdir
        # Clips import in a modal (one per tick, with progress text), so
        # auto-save waits for it to finish.
        keywords["auto_save_file"] = self.auto_save_file and not self.import_animations
        report = Cryengine_Importer.import_mech(context, **keywords)
        if report is not None:
            self.report({report.severity}, report.summary())
        if not self.import_animations or report is None or report.error:
            return {'FINISHED'}

        # import_mech leaves the mech's armature active; clips are retargeted
        # onto it, so they must come in after the rig is built.
        armature = context.view_layer.objects.active
        anim_files = Cryengine_Importer.find_mech_animations(
            fdir, Cryengine_Importer.get_body_dir(fdir), self.animation_filter)
        save_path = fdir if self.auto_save_file else None
        if anim_files and armature is not None and armature.type == 'ARMATURE':
            _anim_import_state["anim_files"] = anim_files
            _anim_import_state["armature"] = armature
            _anim_import_state["asset_name"] = os.path.basename(fdir)
            _anim_import_state["save_path"] = save_path
            _anim_import_state["in_place"] = self.in_place_animations
            _anim_import_state["model"] = None  # Mech clips keep their file names
            bpy.ops.import_scene.cryassets_anims('INVOKE_DEFAULT')
        elif save_path:
            Cryengine_Importer.save_file(save_path)
        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout
        row = layout.row(align = True)
        box = layout.box()
        box.label(text="Select texture type")
        row = box.row()
        row.prop(self, "texture_type", expand = True)
        row = layout.row(align=True)
        row.prop(self, "auto_save_file")
        row = layout.row(align=True)
        row.prop(self, "convert_models")
        row = layout.row(align=True)
        row.prop(self, "add_control_bones")
        row = layout.row(align=True)
        row.prop(self, "import_loadouts")
        row = layout.row(align=True)
        row.prop(self, "import_animations")
        sub = layout.column()
        sub.enabled = self.import_animations
        sub.prop(self, "animation_filter")
        sub.prop(self, "in_place_animations")

@orientation_helper(axis_forward='Y', axis_up='Z')
class PrefabImporter(bpy.types.Operator, ImportHelper):
    """Import a prefab library (Prefabs/*.xml) or a Star Citizen object container (.socpak)"""
    bl_idname = "import_scene.prefab"
    bl_label = "Import Cryengine Prefab"
    bl_options = {'PRESET', 'UNDO'}
    filename_ext = ".xml"
    extensions = (".xml", ".socpak")
    check_extension: BoolProperty(
        default=False)
    auto_save_file: BoolProperty(
        name="Save File",
        description="Automatically save file",
        default=True)
    filter_glob: StringProperty(
        default="*.xml;*.socpak",
        options={'HIDDEN'}
    )
    convert_models: BoolProperty(
        name="Convert Models",
        description="Convert the models whose .usda is missing or from an older converter "
                    "with Cryengine Converter (set in the add-on preferences, or found automatically)",
        default=True)
    child_containers: BoolProperty(
        name="Child Containers",
        description="Star Citizen .socpak: also bring in the containers it places (a hangar's elevators, "
                    "a station's modules), and theirs",
        default=True)
    lights: BoolProperty(
        name="Lights",
        description="Star Citizen .socpak: bring in its lights, switchable between normal running and emergency",
        default=True)
    decals: BoolProperty(
        name="Decals",
        description="Star Citizen .socpak: bring in the rust, dirt, puddles and markings on its surfaces. They don't "
                    "follow what you move afterwards",
        default=True)
    texture_type: EnumProperty(
        name="Texture Type",
        description="Identify the type of texture file imported into the Texture nodes.",
        items=(('ON', "DDS", "Reference DDS files for textures."),
               ('OFF', "TIF", "Reference TIF files for textures."),
        )
    )
    use_dds: BoolProperty(
        name = "Use DDS",
        description = "Use DDS format for image textures",
        default = True)
    use_tif: BoolProperty(
        name = "Use TIF",
        description = "Use TIF format for image textures",
        default = False)
    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        if self.texture_type == 'OFF':
            self.use_tif = True
            self.use_dds = False
        else:
            self.use_dds = True
            self.use_tif = False
        if self.filepath.lower().endswith(".socpak"):
            report = Cryengine_Importer.import_socpak(
                context, use_dds=self.use_dds, use_tif=self.use_tif, auto_save_file=self.auto_save_file,
                convert_models=self.convert_models, child_containers=self.child_containers, lights=self.lights,
                decals=self.decals, path=self.filepath)
            self.report({report.severity}, report.summary())
            return {'FINISHED'}
        keywords = self.as_keywords(ignore=("texture_type", "child_containers", "lights", "decals",
                                            "filter_glob",
                                            "path_mode",
                                            "filepath",
                                            "check_extension",
                                            "axis_forward",
                                            "axis_up"
                                            ))
        fdir = self.properties.filepath
        keywords["path"] = fdir
        report = Cryengine_Importer.import_prefab(context, **keywords)
        if report is not None and hasattr(report, "severity"):
            self.report({report.severity}, report.summary())
        return {'FINISHED'}
    def draw(self, context):
        layout = self.layout
        row = layout.row(align = True)
        box = layout.box()
        box.label(text="Select texture type")
        row = box.row()
        row.prop(self, "texture_type", expand = True)
        row = layout.row(align=True)
        row.prop(self, "auto_save_file")
        layout.prop(self, "convert_models")
        box = layout.box()
        box.label(text="Star Citizen .socpak")
        box.prop(self, "child_containers")
        box.prop(self, "lights")
        box.prop(self, "decals")

def _online_access():
    return bpy.app.online_access


_versions = {}  # (path, mtime) -> version: draw() runs on every redraw


def _cached_version(path):
    key = (path, os.path.getmtime(path))
    if key not in _versions:
        _versions[key] = converter.converter_version([path])
    return _versions[key]


class InstallConverter(bpy.types.Operator):
    """Download the latest Cryengine Converter installer from GitHub, check its signature and install it for this user"""
    bl_idname = "preferences.cryengine_install_converter"
    bl_label = "Install Cryengine Converter"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Install Cryengine Converter?",
            message="Downloads the latest signed installer (about 30 MB) from github.com/Markemp/Cryengine-Converter "
                    "and installs it for this Windows user.",
            confirm_text="Download and Install")

    def execute(self, context):
        if not _online_access():
            self.report({'ERROR'}, "Blender's online access is off (Preferences > System > Network): "
                                   "turn it on, or install Cryengine Converter yourself")
            return {'CANCELLED'}
        try:
            version = converter.install_latest_converter()
        except (OSError, RuntimeError) as e:
            self.report({'ERROR'}, f"Cryengine Converter was not installed: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Installed Cryengine Converter {'.'.join(map(str, version))}")
        return {'FINISHED'}


class CryengineImporterPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    converter_path: StringProperty(
        name="Cryengine Converter",
        description="cgf-converter.exe, used to convert missing or outdated models on import. "
                    "Leave empty to find it automatically (installer, PATH)",
        subtype='FILE_PATH')
    unsplitter_path: StringProperty(
        name="DDS-Unsplitter",
        description="DDS-Unsplitter.exe (1.3.0 or newer), used to make textures Blender can't read (split, SNORM) "
                    "readable, such as KCD2's clothing atlas and Crysis 3's grounds. Leave empty to find it "
                    "automatically (Cryengine Converter's installer brings it, else PATH)",
        subtype='FILE_PATH')

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "unsplitter_path")
        found_unsplitter = unsplitter.find(self.unsplitter_path, converter.find_converter(self.converter_path))
        layout.label(text=f"Using {found_unsplitter}" if found_unsplitter
                     else f"DDS-Unsplitter not found: install Cryengine Converter, or get it from {unsplitter.DOWNLOAD_URL}",
                     icon='CHECKMARK' if found_unsplitter else 'INFO')
        layout.prop(self, "converter_path")
        found = converter.find_converter(self.converter_path)
        version = found and _cached_version(found)
        if version and version >= converter.MINIMUM_VERSION:
            layout.label(text=f"Using {'.'.join(map(str, version))}: {found}", icon='CHECKMARK')
            return
        minimum = ".".join(map(str, converter.MINIMUM_VERSION))
        layout.label(text=f"Found {'.'.join(map(str, version))}, which is older than {minimum}" if version
                     else "Cryengine Converter not found", icon='ERROR')
        layout.operator(InstallConverter.bl_idname, icon='IMPORT')


def is_huge_level(path):
    """Whether a level.pak is one of Kingdom Come: Deliverance 2's, whose models alone can fill the memory."""
    return os.path.basename(path).lower() == "level.pak" and os.path.isfile(level_pak.terrain_pak(path))


class LevelOptions:
    """Options both level operators take: the file browser's, passed on to the layer picker."""
    texture_type: EnumProperty(
        name="Texture Type",
        description="Identify the type of texture file imported into the Texture nodes.",
        items=(('ON', "DDS", "Reference DDS files for textures."),
               ('OFF', "TIF", "Reference TIF files for textures.")))
    mode: EnumProperty(
        name="Placement",
        description="How placed models are created",
        items=(('AUTO', "Auto", "Objects for up to 5,000 placements, instances above"),
               ('OBJECTS', "Objects", "One selectable object per placement (slow for big levels)"),
               ('INSTANCES', "Instances", "Geometry Nodes instances: fast, but not individually selectable")))
    vegetation: BoolProperty(
        name="Vegetation",
        description="Import vegetation (hidden in the view layer by default)",
        default=True)
    ground_cover: BoolProperty(
        name="Ground Cover",
        description="Import grass and flowers the editor merged into the level (Crysis 3: up to 1.7 million, "
                    "hidden in the view layer by default)",
        default=True)
    decals: BoolProperty(
        name="Roads and Decals",
        description="Import roads, painted lines and tracks, and the cracks, dirt and puddles projected onto the "
                    "ground and models. They don't follow what you move afterwards",
        default=True)
    terrain: EnumProperty(
        name="Terrain",
        description="Terrain mesh resolution: metres between grid points. Each step down has four times the quads. "
                    "A level stored coarser than this comes in as stored",
        items=(('NONE', "None", "No terrain"),
               ('32', "32 m", "65 k quads for an 8 km level"),
               ('16', "16 m", "0.26 M quads"),
               ('8', "8 m", "1 M quads for an 8 km level: good for cities and setting up a scene"),
               ('4', "4 m", "4 M quads: for cliffs and rough ground near the camera; close to full detail"),
               ('2', "2 m", "Full detail in MechWarrior Online and Crysis 3. 17 M quads for an 8 km level: slow renders, 2-3 times the memory, a 600 MB .blend. "
                                   "Fine for small levels (Crysis 3's)")),
        default='8')
    region_radius: FloatProperty(
        name="Region Radius",
        description="Import only what lies within this distance of the centre (snapped out to 64 m "
                    "sectors, but in Kingdom Come 2's maps), with full-resolution terrain there. 0 imports the whole "
                    "level (Kingdom Come 2: its terrain alone)",
        default=0.0, min=0.0, unit='LENGTH')
    region_x: FloatProperty(name="Centre X", description="Region centre, world X (defaults to the 3D cursor)",
                            unit='LENGTH')
    region_y: FloatProperty(name="Centre Y", description="Region centre, world Y (defaults to the 3D cursor)",
                            unit='LENGTH')
    convert_models: BoolProperty(
        name="Convert Models",
        description="Convert models whose .usda is missing or from an older converter with Cryengine "
                    "Converter (set in the add-on preferences, or found automatically)",
        default=True)
    entities: BoolProperty(
        name="Entities",
        description="Import the mission's entities: models and lights, in the layers picked next",
        default=True)
    characters: BoolProperty(
        name="Characters",
        description="Import the characters entities place (soldiers, aliens, animals, cutscene actors). "
                    "Adds a long load time",
        default=True)
    auto_save_file: BoolProperty(
        name="Save File",
        description="Save the .blend next to level.pak",
        default=True)

    def import_level(self, context, layers):
        use_tif = self.texture_type == 'OFF'
        report = Cryengine_Importer.import_level(
            context, use_dds=not use_tif, use_tif=use_tif, auto_save_file=self.auto_save_file,
            mode=self.mode, vegetation=self.vegetation, ground_cover=self.ground_cover, entities=self.entities,
            terrain_spacing=None if self.terrain == 'NONE' else int(self.terrain),
            region_centre=(self.region_x, self.region_y), region_radius=self.region_radius,
            convert_models=self.convert_models, characters=self.characters, layers=layers,
            decals=self.decals, contents=not is_huge_level(self.filepath), path=self.filepath)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}

    def level_options(self):
        """The options, to pass on to the layer picker."""
        return {name: getattr(self, name) for name in LevelOptions.__annotations__}

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Select texture type")
        box.row().prop(self, "texture_type", expand=True)
        layout.prop(self, "mode")
        layout.prop(self, "terrain")
        layout.prop(self, "convert_models")
        region = layout.box()
        region.label(text="Import Region")
        region.prop(self, "region_radius")
        if self.region_radius == 0 and is_huge_level(self.filepath):
            region.label(text="A Kingdom Come 2 map comes in as its terrain: add parts of it from the", icon='INFO')
            region.label(text="sidebar's Level Regions panel (Cryengine tab), or set a radius here", icon='BLANK1')
        row = region.row(align=True)
        row.enabled = self.region_radius > 0
        row.prop(self, "region_x")
        row.prop(self, "region_y")
        layout.prop(self, "vegetation")
        layout.prop(self, "ground_cover")
        layout.prop(self, "decals")
        layout.prop(self, "entities")
        row = layout.row()
        row.enabled = self.entities
        row.prop(self, "characters")
        layout.prop(self, "auto_save_file")


class LevelImporter(LevelOptions, bpy.types.Operator, ImportHelper):
    """Import a CryEngine level's brushes, vegetation and entities from its level.pak: pick the
    level.pak, then the layers to import"""
    bl_idname = "import_scene.cryengine_level"
    bl_label = "Import Cryengine Level"
    bl_options = {'PRESET', 'UNDO'}
    filename_ext = ".pak"
    filter_glob: StringProperty(default="*.pak", options={'HIDDEN'})  # A bare name never matches in the browser
    layers: StringProperty(
        name="Layers",
        description="The layers to import, separated by ';' (for scripts: the dialog asks otherwise)",
        options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        self.region_x, self.region_y = context.scene.cursor.location[:2]
        return ImportHelper.invoke(self, context, event)

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        if not self.entities:  # Nothing to pick: brushes on every layer
            return self.import_level(context, None)
        if self.layers:
            return self.import_level(context, [name for name in self.layers.split(";") if name])
        if bpy.app.background:  # A script naming no layers: the dialog's default
            return self.import_level(context, chosen_by_default(Cryengine_Importer.levels.layer_list(self.filepath), MAIN_LAYER))
        try:
            return bpy.ops.import_scene.cryengine_level_layers('INVOKE_DEFAULT', filepath=self.filepath,
                                                               **self.level_options())
        except RuntimeError as e:  # An operator called from Python raises its error reports: pass them on
            self.report({'ERROR'}, str(e).removeprefix("Error: ").strip())
            return {'CANCELLED'}


MAIN_LAYER = "main"  # Ticked by default: MWO's base map (its other layers are game modes)


def _tick_children(self, context):
    """Ticking a layer in the picker ticks (or unticks) the layers under it."""
    items = context.window_manager.cryengine_level_layers
    index = next(i for i, item in enumerate(items) if item.as_pointer() == self.as_pointer())
    for i in descendants([item.depth for item in items], index):
        if items[i].chosen != self.chosen:
            items[i].chosen = self.chosen


def fill_layers(items, rows):
    """The picker's list from levels.layer_list's rows, with the main layer and those under it ticked."""
    items.clear()
    for name, depth, count in rows:
        item = items.add()
        item.name, item.depth, item.count = name, depth, count
    for item in items:  # Once every row is there: ticking one ticks its children
        if item.name.lower() == MAIN_LAYER:
            item.chosen = True


class CryengineLevelLayer(bpy.types.PropertyGroup):
    """One of a level's layers in the picker (name), how deep it's nested and what it places (count)"""
    chosen: BoolProperty(name="Import", default=False, update=_tick_children)
    depth: IntProperty(default=0)
    count: IntProperty(default=0)


class CRYENGINE_UL_level_layers(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row()
        row.separator(factor=2.0 * item.depth)
        row.prop(item, "chosen", text=f"{item.name.rsplit('/', 1)[-1]} ({item.count})")  # KCD2's are paths


class LevelLayerPicker(LevelOptions, bpy.types.Operator):
    """Pick the level's layers to import"""
    bl_idname = "import_scene.cryengine_level_layers"
    bl_label = "Import Cryengine Level: Layers"
    bl_options = {'UNDO', 'INTERNAL'}
    filepath: StringProperty(options={'HIDDEN'})
    active_layer: IntProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        try:
            rows = Cryengine_Importer.levels.layer_list(self.filepath)
        except ValueError as e:
            self.report({'ERROR'}, f"{os.path.basename(os.path.dirname(self.filepath))}: {e}")
            return {'CANCELLED'}
        if not rows:  # Nothing to pick
            return self.import_level(context, None)
        fill_layers(context.window_manager.cryengine_level_layers, rows)
        return context.window_manager.invoke_props_dialog(self, width=450)

    def draw(self, context):
        layout = self.layout
        items = context.window_manager.cryengine_level_layers
        layout.label(text="Tick the layers whose entities and brushes to import (number: what each places)")
        if not any(item.name.lower() == MAIN_LAYER for item in items):
            layout.label(text="This level has no main layer: tick at least one layer to import its objects",
                         icon='INFO')
        layout.template_list("CRYENGINE_UL_level_layers", "", context.window_manager, "cryengine_level_layers",
                             self, "active_layer", rows=15)

    def execute(self, context):
        layers = [item.name for item in context.window_manager.cryengine_level_layers if item.chosen]
        result = self.import_level(context, layers)
        if not layers:
            self.warn_nothing_ticked()  # After the import's own summary: the status bar shows the last report
        return result

    def warn_nothing_ticked(self):
        self.report({'WARNING'}, "No layers were ticked: the level's brushes and entities were left out")


class CharacterImporter(bpy.types.Operator, ImportHelper):
    """Import a CryEngine character (.cdf), or a lone .skin or .chr, onto one armature"""
    bl_idname = "import_scene.cryengine_character"
    bl_label = "Import Cryengine Character"
    bl_options = {'PRESET', 'UNDO'}
    filename_ext = ".cdf"
    extensions = (".cdf", ".skin", ".chr")
    filter_glob: StringProperty(default="*.cdf;*.skin;*.chr", options={'HIDDEN'})

    texture_type: EnumProperty(
        name="Texture Type",
        description="Identify the type of texture file imported into the Texture nodes.",
        items=(('ON', "DDS", "Reference DDS files for textures."),
               ('OFF', "TIF", "Reference TIF files for textures.")))
    convert_models: BoolProperty(
        name="Convert Models",
        description="Convert models whose .usda is missing or from an older converter with Cryengine "
                    "Converter (set in the add-on preferences, or found automatically)",
        default=True)
    material_overrides: BoolProperty(
        name="Material Overrides",
        description="Use the materials the .cdf assigns to its parts. Off: each part keeps its own "
                    "(preview characters point their armour at placeholder materials)",
        default=True)
    facial_poses: BoolProperty(
        name="Facial Poses",
        description="Add a head's facial poses (<head>_poses.xml, KCD2) as shape keys",
        default=True)
    auto_save_file: BoolProperty(
        name="Save File",
        description="Save the .blend next to the character",
        default=True)

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        use_tif = self.texture_type == 'OFF'
        report = Cryengine_Importer.import_character(
            context, use_dds=not use_tif, use_tif=use_tif, auto_save_file=self.auto_save_file,
            convert_models=self.convert_models, facial_poses=self.facial_poses,
            material_overrides=self.material_overrides, path=self.properties.filepath)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Select texture type")
        box.row().prop(self, "texture_type", expand=True)
        layout.prop(self, "convert_models")
        layout.prop(self, "material_overrides")
        layout.prop(self, "facial_poses")
        layout.prop(self, "auto_save_file")


class SCShipOptions:
    """Options both Star Citizen ship operators take: the file browser's, passed on to the picker."""
    texture_type: EnumProperty(
        name="Texture Type",
        description="Identify the type of texture file imported into the Texture nodes.",
        items=(('ON', "DDS", "Reference DDS files for textures."),
               ('OFF', "TIF", "Reference TIF files for textures.")))
    convert_models: BoolProperty(
        name="Convert Models",
        description="Convert the ship's and its loadout's models whose .usda is missing or from an older "
                    "converter with Cryengine Converter (set in the add-on preferences, or found automatically)",
        default=True)
    interiors: BoolProperty(
        name="Interiors",
        description="Bring in the ship's object containers (interiors) as Geometry Nodes instances. "
                    "A big ship's interior has about a thousand models to convert the first time",
        default=True)
    lights: BoolProperty(
        name="Lights",
        description="Bring in the interiors' lights, switchable between normal running and emergency "
                    "(a big ship has about two thousand)",
        default=True)
    decals: BoolProperty(
        name="Decals",
        description="Bring in the rust, dirt and markings on the interiors' surfaces. They don't follow what you "
                    "move afterwards",
        default=True)
    auto_save_file: BoolProperty(
        name="Save File",
        description="Save the .blend next to the ship's model",
        default=True)

    def import_ship(self, context, ship):
        use_tif = self.texture_type == 'OFF'
        report = Cryengine_Importer.import_sc_ship(
            context, use_dds=not use_tif, use_tif=use_tif, auto_save_file=self.auto_save_file,
            convert_models=self.convert_models, interiors=self.interiors, lights=self.lights, decals=self.decals,
            path=self.filepath, ship=ship)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


_sc_ship_items = {}  # Per database path; Blender needs enum items kept alive while it shows them


def _sc_ship_enum(self, context):
    if self.filepath not in _sc_ship_items:
        _sc_ship_items[self.filepath] = [(n, n, "") for n in Cryengine_Importer.sc_ship_names(self.filepath)]
    return _sc_ship_items[self.filepath]


def _sc_ship_search(self, context, edit_text):
    """The import dialog's Ship suggestions: the ships of the database selected in the file browser."""
    if not self.filepath.lower().endswith(".dcb") or not os.path.isfile(self.filepath):
        return []
    return [n for n, _, _ in _sc_ship_enum(self, context) if edit_text.lower() in n.lower()]


class SCShipImporter(SCShipOptions, bpy.types.Operator, ImportHelper):
    """Import a Star Citizen ship or ground vehicle with its default loadout: pick the game's
    Data/Game2.dcb, then the ship"""
    bl_idname = "import_scene.sc_ship"
    bl_label = "Import Star Citizen Ship"
    bl_options = {'PRESET', 'UNDO'}
    filename_ext = ".dcb"
    filter_glob: StringProperty(default="*.dcb", options={'HIDDEN'})
    ship: StringProperty(
        name="Ship",
        description="The ship to import (its DataForge name, e.g. AEGS_Gladius), suggested once Game2.dcb is "
                    "selected; empty to choose from a list",
        search=_sc_ship_search)

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        if self.ship:
            return self.import_ship(context, self.ship)
        return bpy.ops.import_scene.sc_ship_pick('INVOKE_DEFAULT', filepath=self.filepath, texture_type=self.texture_type,
                                                 convert_models=self.convert_models, interiors=self.interiors,
                                                 lights=self.lights, decals=self.decals,
                                                 auto_save_file=self.auto_save_file)

    def draw(self, context):
        layout = self.layout
        note = layout.box().column(align=True)
        note.label(text="Select Game2.dcb", icon='INFO')
        note.label(text="Star Citizen's DataForge database,")
        note.label(text="in the game's Data folder.")
        note.label(text="Then type the ship's name below")
        note.label(text="(or leave it empty for a list).")
        box = layout.box()
        box.label(text="Select texture type")
        box.row().prop(self, "texture_type", expand=True)
        layout.prop(self, "ship")
        layout.prop(self, "convert_models")
        layout.prop(self, "interiors")
        column = layout.column()
        column.enabled = self.interiors
        column.prop(self, "lights")
        column.prop(self, "decals")
        layout.prop(self, "auto_save_file")


class SCShipPicker(SCShipOptions, bpy.types.Operator):
    """Choose the Star Citizen ship or ground vehicle to import"""
    bl_idname = "import_scene.sc_ship_pick"
    bl_label = "Import Star Citizen Ship"
    bl_options = {'UNDO', 'INTERNAL'}
    bl_property = "ship"
    filepath: StringProperty(options={'HIDDEN'})
    ship: EnumProperty(name="Ship", items=_sc_ship_enum)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        return self.import_ship(context, self.ship)


class CryengineAnimationDatabase(bpy.types.PropertyGroup):
    """One of a character's animation databases (name: its game-relative .dba path) or folders of
    loose clips (name: "<folder>/*.caf"); clips: how many it holds (0 if unknown)"""
    chosen: BoolProperty(name="Import", default=False)
    clips: IntProperty(default=0)


class CRYENGINE_UL_animation_databases(bpy.types.UIList):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.use_filter_show = True  # The name filter open: hundreds of databases and folders to search

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if not item.name.lower().endswith(".dba"):  # A folder of loose clips: a cutscene's, aim poses...
            layout.prop(item, "chosen", text=f"{posixpath.basename(posixpath.dirname(item.name))} ({item.clips} clips)",
                        icon='FILE_FOLDER')
        else:
            name = os.path.splitext(os.path.basename(item.name))[0]
            layout.prop(item, "chosen", text=f"{name} ({item.clips} clips)" if item.clips else name)


class CharacterAnimationImporter(bpy.types.Operator):
    """Convert the chosen animation databases and folders of loose clips of the selected character and add their clips as actions"""
    bl_idname = "import_scene.cryengine_character_animations"
    bl_label = "Import Cryengine Character Animations"
    bl_options = {'UNDO'}

    databases: CollectionProperty(type=CryengineAnimationDatabase, options={'SKIP_SAVE'})
    active_database: IntProperty(options={'HIDDEN', 'SKIP_SAVE'})
    in_place: BoolProperty(
        name="In Place",
        description="Strip root motion so clips play on the spot",
        default=False)

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        if obj is not None and obj.type == 'ARMATURE' and Cryengine_Importer.character_import.CHR_PROPERTY in obj:
            return True
        cls.poll_message_set("Select a character's armature, imported with Import Cryengine Character")
        return False

    def invoke(self, context, event):
        self.databases.clear()
        for path, clips in Cryengine_Importer.character_animation_databases(context.active_object):
            item = self.databases.add()
            item.name, item.clips = path, clips or 0
        for pattern, count in Cryengine_Importer.character_clip_folders(context.active_object):
            item = self.databases.add()
            item.name, item.clips = pattern, count
        if not self.databases:
            self.report({'WARNING'}, "The character's .chrparams lists no animations")
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=450)

    def draw(self, context):
        layout = self.layout
        folders = sum(1 for d in self.databases if not d.name.lower().endswith(".dba"))
        layout.label(text=f"{len(self.databases) - folders} databases, {folders} folders of loose clips: "
                          "tick the ones to convert and import")
        layout.template_list("CRYENGINE_UL_animation_databases", "", self, "databases",
                             self, "active_database", rows=12)
        layout.prop(self, "in_place")

    def execute(self, context):
        chosen = [d.name for d in self.databases if d.chosen]
        if not chosen:
            self.report({'WARNING'}, "Nothing ticked")
            return {'CANCELLED'}
        report = Cryengine_Importer.import_character_animations(
            context, context.active_object, chosen, in_place=self.in_place)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


class AnimationImportModal(bpy.types.Operator):
    """Import animations one at a time with progress feedback."""
    bl_idname = "import_scene.cryassets_anims"
    bl_label = "Importing Animations..."
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        self._anim_files = _anim_import_state["anim_files"]
        self._armature = _anim_import_state["armature"]
        self._asset_name = _anim_import_state["asset_name"]
        self._save_path = _anim_import_state["save_path"]
        self._in_place = _anim_import_state["in_place"]
        self._model = _anim_import_state.get("model")
        self._actions = []
        self._total = len(self._anim_files)
        self._index = 0
        self._imported = 0

        # Find a 3D viewport area for header text
        self._area = None
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                self._area = area
                break

        self._timer = context.window_manager.event_timer_add(0.01, window=context.window)
        context.window_manager.modal_handler_add(self)

        if self._area:
            self._area.header_text_set(
                f"{self._asset_name} — Importing animation 0/{self._total}...")

        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC':
            self._cleanup(context)
            self.report({'INFO'},
                        f"Animation import cancelled. Imported {self._imported}/{self._total}.")
            return {'CANCELLED'}

        if event.type == 'TIMER':
            if self._index >= self._total:
                self._cleanup(context)
                self.report({'INFO'},
                            f"Imported {self._imported} animations for {self._asset_name}.")
                return {'FINISHED'}

            anim_file = self._anim_files[self._index]
            anim_name = os.path.basename(anim_file)

            if self._area:
                self._area.header_text_set(
                    f"{self._asset_name} — Importing animation "
                    f"{self._index + 1}/{self._total}: {anim_name}")

            action = animations.import_animation(
                anim_file, self._armature, self._in_place,
                animations.clip_name(anim_file, self._model) if self._model else None)
            if action:
                self._imported += 1
                self._actions.append(action)

            self._index += 1

        return {'RUNNING_MODAL'}

    def _cleanup(self, context):
        context.window_manager.event_timer_remove(self._timer)
        if self._area:
            self._area.header_text_set(None)
        animations.orient_root_travel(self._actions, self._anim_files)
        # Saved on cancel too: the mech and the clips imported so far are kept.
        if self._save_path:
            Cryengine_Importer.save_file(self._save_path)

# -----------------------------------------------------------------------------
#                                                                          Menu

class MessageOperator(bpy.types.Operator):
    """ Display message in log from application """
    bl_idname = "wm.display_message"
    bl_label = "Message"
    
    message: bpy.props.StringProperty(name="message", default="")
    severity: bpy.props.StringProperty(name="severity", default="INFO")

    def execute(self, context):
        self.report({self.severity}, self.message)
        return {'FINISHED'}

def _has_ik_switch(context):
    return bones.find_mech_armature(context.object) is not None

class SnapIkToFk(bpy.types.Operator):
    """Move the IK controls onto the current animated pose and switch to IK"""
    bl_idname = "pose.cryengine_snap_ik_to_fk"
    bl_label = "Snap IK to Animation"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _has_ik_switch(context)

    def execute(self, context):
        bones.snap_ik_to_fk(bones.find_mech_armature(context.object))
        return {'FINISHED'}

class BakePathSpeed(bpy.types.Operator):
    """Key the mech's Follow Path so it moves along its curve as fast as its NLA clips walk"""
    bl_idname = "object.cryengine_bake_path_speed"
    bl_label = "Bake Path Speed"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _has_ik_switch(context)

    def execute(self, context):
        scene = context.scene
        try:
            travelled, length = animations.bake_path_speed(
                bones.find_mech_armature(context.object), scene.frame_start, scene.frame_end)
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        if travelled > length:
            self.report({'WARNING'}, f"Clips travel {travelled:.1f} m but the curve is {length:.1f} m: "
                                     "the mech stops at its end")
        else:
            self.report({'INFO'}, f"Baked {travelled:.1f} m along a {length:.1f} m curve")
        return {'FINISHED'}

class MechRigPanel(bpy.types.Panel):
    bl_label = "IK Rig"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    @classmethod
    def poll(cls, context):
        return _has_ik_switch(context)

    def draw(self, context):
        armature = bones.find_mech_armature(context.object)
        self.layout.prop(armature, f'["{bones.IK_FK_PROP}"]', text="IK (1) / Animation (0)", slider=True)
        self.layout.operator(SnapIkToFk.bl_idname)
        if human_rig.EYE_AIM in armature:
            self.layout.prop(armature, f'["{human_rig.EYE_AIM}"]', text="Eyes on Target", slider=True)
        curls = [k for k in armature.keys() if k.startswith("curl_")]
        if curls:
            self.layout.label(text="Finger Curl")
            grid = self.layout.grid_flow(columns=2, even_columns=True, row_major=True)
            for finger in human_rig.FINGER_NAMES:  # Left hand in the left column
                for side in ("L", "R"):
                    if f"curl_{finger}.{side}" in curls:
                        grid.prop(armature, f'["curl_{finger}.{side}"]', text=f"{finger} {side}", slider=True)
        self.layout.operator(BakePathSpeed.bl_idname)

class SCLightState(bpy.types.Operator):
    """Switch the active Star Citizen ship's interior lights to normal running or emergency"""
    bl_idname = "object.sc_light_state"
    bl_label = "Ship Lights"
    bl_options = {'REGISTER', 'UNDO'}
    state: EnumProperty(items=(('DEFAULT', "Normal", "Lights as in normal running"),
                               ('EMERGENCY', "Emergency", "Emergency lighting")))

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        sc_lights.set_state(context.object, self.state.lower())
        return {'FINISHED'}


class SCLightGroup(bpy.types.Operator):
    """Switch one of the active Star Citizen ship's light groups (a container's lights) on or off"""
    bl_idname = "object.sc_light_group"
    bl_label = "Light Group"
    bl_options = {'REGISTER', 'UNDO'}
    collection: StringProperty()

    def execute(self, context):
        collection = bpy.data.collections.get(self.collection)
        if collection is None:
            return {'CANCELLED'}
        sc_lights.set_group(collection, not sc_lights.group_on(collection))
        return {'FINISHED'}


class SCShipParts(bpy.types.Operator):
    """Open or close a group of the active Star Citizen ship's parts (landing gear: lower or raise), or one part"""
    bl_idname = "object.sc_ship_parts"
    bl_label = "Ship Parts"
    bl_options = {'REGISTER', 'UNDO'}
    open: BoolProperty(name="Open", default=True)
    group: StringProperty(name="Group")
    part: StringProperty(name="Part", description="One part of the group; empty for all")

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        sc_animations.set_parts(context.object, self.open, self.group, self.part or None)
        return {'FINISHED'}


class SCAnimateParts(bpy.types.Operator):
    """Play the group's (or part's) opening or closing animation from the current frame, as NLA strips"""
    bl_idname = "object.sc_animate_parts"
    bl_label = "Animate Ship Parts"
    bl_options = {'REGISTER', 'UNDO'}
    open: BoolProperty(name="Open", default=True)
    group: StringProperty(name="Group")
    part: StringProperty(name="Part", description="One part of the group; empty for all")

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        sc_animations.animate_parts(context.object, self.open, context.scene.frame_current, self.group,
                                    self.part or None)
        return {'FINISHED'}


class SCExpandParts(bpy.types.Operator):
    """Show or hide the group's parts"""
    bl_idname = "object.sc_expand_parts"
    bl_label = "Expand Ship Parts"
    group: StringProperty(name="Group")

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        ship = context.object
        expanded = list(ship.get(sc_animations.EXPANDED_PROPERTY, ()))
        ship[sc_animations.EXPANDED_PROPERTY] = ([g for g in expanded if g != self.group] if self.group in expanded
                                                 else expanded + [self.group])
        return {'FINISHED'}


def _parts_row(layout, ship, found, group, label=None, text=None, expandable=False):
    """A row of the Star Citizen Ship panel: a group's (or part's) Open/Close switch and its Animate buttons."""
    row = layout.row(align=True)
    if expandable:
        expanded = group in ship.get(sc_animations.EXPANDED_PROPERTY, ())
        row.operator(SCExpandParts.bl_idname, text="", emboss=False,
                     icon='DISCLOSURE_TRI_DOWN' if expanded else 'DISCLOSURE_TRI_RIGHT').group = group
    row.label(text=text or label or group)
    state = sc_animations.group_state(ship, group, label, found)
    gear = group == sc_parts.LANDING_GEAR
    for opened, word in ((True, "Down" if gear else "Open"), (False, "Up" if gear else "Close")):
        op = row.operator(SCShipParts.bl_idname, text=word, depress=state is opened)
        op.open, op.group, op.part = opened, group, label or ""
    for opened, icon in ((True, 'PLAY'), (False, 'PLAY_REVERSE')):
        op = row.operator(SCAnimateParts.bl_idname, text="", icon=icon)
        op.open, op.group, op.part = opened, group, label or ""


class SCShipPanel(bpy.types.Panel):
    bl_label = "Star Citizen Ship"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    @classmethod
    def poll(cls, context):
        return context.object is not None and any(p in context.object for p in (
            sc_lights.STATE_PROPERTY, sc_animations.CLIPS_PROPERTY))

    def draw(self, context):
        ship = context.object
        groups = {}
        found = sc_animations.find_parts(ship) if sc_animations.CLIPS_PROPERTY in ship else []  # Once: 18 ms on a Carrack
        for _, part in found:
            groups.setdefault(part.group, []).append(part)
        ordered = sorted(groups, key=lambda g: [*sc_parts.GROUP_ORDER, g].index(g))
        search = context.window_manager.cryengine_part_search
        if found:
            self.layout.prop(context.window_manager, "cryengine_part_search", text="", icon='VIEWZOOM')
        if search.strip():  # Only the matching parts, whatever their group; no group switches to hit by mistake
            box = self.layout.column(align=True)
            for group in ordered:
                for part in groups[group]:
                    if sc_parts.matches(part.label, search):
                        _parts_row(box, ship, found, group, part.label)
            ordered = []
        for group in ordered:
            box = self.layout.column(align=True)
            _parts_row(box, ship, found, group, expandable=True)
            if group in ship.get(sc_animations.EXPANDED_PROPERTY, ()):
                for part in groups[group]:
                    _parts_row(box, ship, found, group, part.label, text="    " + part.label)
        if sc_lights.STATE_PROPERTY in ship:
            current = ship[sc_lights.STATE_PROPERTY]
            row = self.layout.row(align=True)
            row.label(text="Lights")
            for state, text in (('DEFAULT', "Normal"), ('EMERGENCY', "Emergency")):
                row.operator(SCLightState.bl_idname, text=text, depress=current == state.lower()).state = state
            self.layout.prop(ship, "cryengine_light_brightness", slider=True)
            column = self.layout.column(align=True)
            for label, collection in sc_lights.light_groups(ship):
                on = sc_lights.group_on(collection)
                column.operator(SCLightGroup.bl_idname, text=label, depress=on,
                                icon='LIGHT' if on else 'OUTLINER_DATA_LIGHT').collection = collection.name


_set_items = []  # Blender needs the enum items kept alive while the menu is open


def _material_set_items(self, context):
    host = material_sets.host_of(context.object)
    _set_items[:] = [(name, name, "") for name in material_sets.names(host)] if host else []
    return _set_items


class ApplyMaterialSet(bpy.types.Operator):
    """Put a material set (a camo, paint or .mtl variant) on the active object's host"""
    bl_idname = "object.cryengine_material_set"
    bl_label = "Material Set"
    bl_options = {'REGISTER', 'UNDO'}
    material_set: EnumProperty(name="Material Set", items=_material_set_items)

    @classmethod
    def poll(cls, context):
        return material_sets.host_of(context.object) is not None

    def execute(self, context):
        material_sets.apply(material_sets.host_of(context.object), self.material_set)
        return {'FINISHED'}


_preset_items = []  # Kept alive while the search popup is open


def _paint_preset_items(self, context):
    host = material_sets.host_of(context.object)
    _preset_items[:] = [(name, name, "") for name in material_sets.presets(host)] if host else []
    return _preset_items


class PaintPreset(bpy.types.Operator):
    """Colour this paint zone with one of the game's colours"""
    bl_idname = "object.cryengine_paint_preset"
    bl_label = "Paint Colour"
    bl_options = {'REGISTER', 'UNDO'}
    bl_property = "preset"
    zone: StringProperty(options={'HIDDEN'})
    preset: EnumProperty(name="Colour", items=_paint_preset_items)

    @classmethod
    def poll(cls, context):
        host = material_sets.host_of(context.object)
        return host is not None and bool(material_sets.presets(host))

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        material_sets.set_paint(material_sets.host_of(context.object), self.zone, self.preset)
        return {'FINISHED'}


class VehicleLights(bpy.types.Operator):
    """Switch one of the selected vehicle's light groups on or off"""
    bl_idname = "object.cryengine_vehicle_lights"
    bl_label = "Vehicle Lights"
    bl_options = {'REGISTER', 'UNDO'}
    group: StringProperty()

    def execute(self, context):
        root = vehicle_import.vehicle_of(context.object)
        if root is None:
            return {'CANCELLED'}
        vehicle_import.set_group(root, self.group, not vehicle_import.group_on(root, self.group))
        return {'FINISHED'}


class VehiclePanel(bpy.types.Panel):
    bl_label = "Vehicle"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    @classmethod
    def poll(cls, context):
        return vehicle_import.vehicle_of(context.object) is not None

    def draw(self, context):
        root = vehicle_import.vehicle_of(context.object)
        self.layout.label(text=root.name)
        column = self.layout.column(align=True)
        for group in vehicle_import.light_groups(root):
            on = vehicle_import.group_on(root, group)
            column.operator(VehicleLights.bl_idname, text=group, depress=on,
                            icon='LIGHT' if on else 'OUTLINER_DATA_LIGHT').group = group
        for key, text in (("steer", "Steer"), ("distance", "Distance")):
            if key in root:
                self.layout.prop(root, f'["{key}"]', text=text, slider=key == "steer")
        travel = sorted(k for k in root.keys() if k.startswith("suspension:"))
        if travel:
            box = self.layout.column(align=True)
            box.label(text="Suspension")
            for key in travel:
                box.prop(root, f'["{key}"]', text=key.split(":", 1)[1], slider=True)
        for label, yaw, pitch in vehicle_import.turrets(root):
            box = self.layout.column(align=True)
            box.label(text=label)
            for key, text in ((yaw, "Yaw"), (pitch, "Pitch")):
                if key:
                    box.prop(root, f'["{key}"]', text=text, slider=True)


class MatchCameras(bpy.types.Operator):
    """Set every camera and 3D view still at Blender's default clip distances to see the whole level, distant mountains included"""
    bl_idname = "scene.cryengine_match_cameras"
    bl_label = "Match Cameras to Level"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        Cryengine_Importer.levels.see_whole_level(context.scene.objects)
        return {'FINISHED'}


def place_names(root, context, text):
    """A level's named places that hold every word of text, for its panel's Place field."""
    return [place.name for place in level_regions.places_of(root).places if all(word in place.name.lower() for word in text.lower().split())]


def place_size(root):
    """How big the place named in a level's Place field is (a street or building only in models), or None if that names none."""
    places = level_regions.places_of(root)
    place = next((p for p in places.places if p.name == root.cryengine_region_place), None)
    if place is None:
        return None
    models = f"{place.count:,} model{'' if place.count == 1 else 's'}"
    if not place.outline:
        return models
    x0, y0, x1, y1 = places.region(place.name, 0).square
    return f"{x1 - x0:.0f} x {y1 - y0:.0f} m, {models}"


class AddRegion(bpy.types.Operator):
    """Import a place of the map, or what lies within the radius of the 3D cursor: buildings whole, without what other regions have"""
    bl_idname = "scene.cryengine_add_region"
    bl_label = "Add Region at 3D Cursor"
    bl_options = {'REGISTER', 'UNDO'}
    level: StringProperty(options={'HIDDEN'})
    place: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        root, settings = bpy.data.collections[self.level], context.window_manager
        if not self.place:
            region = regions.around(context.scene.cursor.location, settings.cryengine_region_radius)
        elif self.place in place_names(root, context, ""):
            region = level_regions.places_of(root).region(self.place, settings.cryengine_region_margin)
        else:
            self.report({'ERROR'}, f"{root.name} has no place called {self.place}")
            return {'CANCELLED'}
        report = Cryengine_Importer.add_level_region(context, root, region)
        self.report({report.severity}, report.summary())
        return {'FINISHED'} if report.error is None else {'CANCELLED'}


class RemoveRegion(bpy.types.Operator):
    """Remove this region and the models and textures nothing else uses. What another region left to it stays out until that one is added again"""
    bl_idname = "scene.cryengine_remove_region"
    bl_label = "Remove Region"
    bl_options = {'REGISTER', 'UNDO'}
    level: StringProperty(options={'HIDDEN'})
    region: StringProperty(options={'HIDDEN'})

    def execute(self, context):
        level_regions.remove(bpy.data.collections[self.level], bpy.data.collections[self.region])
        return {'FINISHED'}


class LevelRegionsPanel(bpy.types.Panel):
    bl_label = "Level Regions"
    bl_idname = "CRYENGINE_PT_level_regions"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    @classmethod
    def poll(cls, context):
        return bool(level_regions.levels_in(context.scene))

    def draw(self, context):
        for root in level_regions.levels_in(context.scene):
            box = self.layout.box()
            box.label(text=root.name)
            for collection, _ in level_regions.regions_of(root):
                row = box.row(align=True)
                row.label(text=collection.name, icon='OUTLINER_COLLECTION')
                remove = row.operator(RemoveRegion.bl_idname, text="", icon='X')
                remove.level, remove.region = root.name, collection.name
            box.row().prop(root, "cryengine_texture_size", expand=True)
            if level_regions.PLACES in root:
                column = box.column()
                column.prop(root, "cryengine_region_place", icon='VIEWZOOM')
                size = place_size(root)
                if size:
                    column.label(text=size)
                column.prop(context.window_manager, "cryengine_region_margin")
                row = column.row()
                row.enabled = size is not None
                add = row.operator(AddRegion.bl_idname, text="Add Place", icon='HOME')
                add.level, add.place = root.name, root.cryengine_region_place
            column = box.column()
            column.prop(context.window_manager, "cryengine_region_radius")
            column.operator(AddRegion.bl_idname, icon='CURSOR').level = root.name


class SkyPanel(bpy.types.Panel):
    bl_label = "Time of Day"
    bl_idname = "CRYENGINE_PT_sky"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    @classmethod
    def poll(cls, context):
        return sky.sun_of(context.scene.world) is not None

    def draw(self, context):
        sun = sky.sun_of(context.scene.world)
        self.layout.use_property_split = True
        self.layout.use_property_decorate = True  # The dot that keyframes it
        self.layout.prop(sun, f'["{sky.HOUR}"]', text="Hour", slider=True)
        self.layout.operator(MatchCameras.bl_idname)


class MaterialSetsPanel(bpy.types.Panel):
    bl_label = "Material Sets"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    @classmethod
    def poll(cls, context):
        return material_sets.host_of(context.object) is not None

    def draw(self, context):
        host = material_sets.host_of(context.object)
        self.layout.label(text=material_sets.title(host))
        self.layout.operator_menu_enum(ApplyMaterialSet.bl_idname, "material_set", text=material_sets.current(host))
        for zone, socket in material_sets.paint_zones(host):
            row = self.layout.row(align=True)
            row.prop(socket, "default_value", text=zone)
            row.operator(PaintPreset.bl_idname, text="", icon='COLOR').zone = zone


class CastAdd(bpy.types.Operator, ImportHelper):
    """Add a character (.cdf, or a lone .skin or .chr) to the Cast, at the scene origin"""
    bl_idname = "object.cryengine_cast_add"
    bl_label = "Add Character"
    bl_options = {'UNDO'}
    filename_ext = ".cdf"
    extensions = (".cdf", ".skin", ".chr")
    filter_glob: StringProperty(default="*.cdf;*.skin;*.chr", options={'HIDDEN'})
    convert_models: BoolProperty(name="Convert Models", default=True,
                                 description="Convert its models first if their .usda is missing or outdated")

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        report = ImportReport()
        converter = Cryengine_Importer.converter_command(context, report) if self.convert_models else None
        cast.add_character(self.properties.filepath, converter=converter, report=report)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


def _cast_game():
    """The game folder of the Cast's latest character, or ""."""
    return next(reversed([c["game"] for c in cast._load()["characters"]]), "")


def _soul_search(self, context, edit_text):
    """Add NPC's suggestions: the people of the game folder."""
    if not os.path.isdir(self.game):
        return []
    return [n for n in cast.souls(self.game) if edit_text.lower() in n.lower()]


class CastAddNPC(bpy.types.Operator):
    """Add one of the game's people to the Cast, at the scene origin, with their head, hair and outfit (Kingdom Come: Deliverance II, Star Citizen)"""
    bl_idname = "object.cryengine_cast_add_npc"
    bl_label = "Add NPC"
    bl_options = {'UNDO'}
    game: StringProperty(name="Game Folder", subtype='DIR_PATH', description="The extracted game's folder (Star Citizen's: Data, with Game2.dcb in it)")
    soul: StringProperty(name="NPC", search=_soul_search, description="Who to add: type part of a name to search. In KCD2 a soul; in Star Citizen people with a name come first")
    convert_models: BoolProperty(name="Convert Models", default=True,
                                 description="Convert its models first if their .usda is missing or outdated")

    def invoke(self, context, event):
        self.game = self.game or _cast_game()
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        report = ImportReport()
        converter = Cryengine_Importer.converter_command(context, report) if self.convert_models else None
        cast.add_npc(self.game, self.soul, converter=converter, unsplitter=_unsplitter_command(context), report=report)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


class CastSelect(bpy.types.Operator):
    """Select this character"""
    bl_idname = "object.cryengine_cast_select"
    bl_label = "Select Character"
    name: StringProperty()

    def execute(self, context):
        armature = cast._armature(self.name)
        if armature is None:
            return {'CANCELLED'}
        for obj in context.selected_objects:
            obj.select_set(False)
        armature.select_set(True)
        context.view_layer.objects.active = armature
        return {'FINISHED'}


class CastRemove(bpy.types.Operator):
    """Remove this character from the scene and the Cast"""
    bl_idname = "object.cryengine_cast_remove"
    bl_label = "Remove Character"
    bl_options = {'UNDO'}
    name: StringProperty()

    def execute(self, context):
        cast.remove(self.name)
        return {'FINISHED'}


class CastRebuild(bpy.types.Operator):
    """Import the Cast again as its recipe (the "Cast Recipe" text) says"""
    bl_idname = "object.cryengine_cast_rebuild"
    bl_label = "Rebuild Cast"
    bl_options = {'UNDO'}
    convert_models: BoolProperty(name="Convert Models", default=True)

    def execute(self, context):
        report = ImportReport()
        converter = Cryengine_Importer.converter_command(context, report) if self.convert_models else None
        cast.rebuild(converter=converter, unsplitter=_unsplitter_command(context), report=report)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


def _unsplitter_command(context):
    """[DDS-Unsplitter] from the preference or PATH, or None."""
    return materials.unsplitter_command()


_wearable_items = {}  # Character name -> enum items: Blender keeps no references to returned strings


def _wearable_enum(self, context):
    _wearable_items[self.name] = [(n, n, "") for n in sorted(cast.wearable(self.name))] if self.name else []
    return _wearable_items[self.name]


class CastWear(bpy.types.Operator):
    """Dress this character in one of its game's clothing pieces (KCD2), replacing what's in its slot"""
    bl_idname = "object.cryengine_cast_wear"
    bl_label = "Wear Clothing"
    bl_options = {'UNDO'}
    bl_property = "item"
    name: StringProperty(options={'HIDDEN'})
    item: EnumProperty(name="Clothing", items=_wearable_enum)
    convert_models: BoolProperty(name="Convert Models", default=True)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        report = ImportReport()
        converter = Cryengine_Importer.converter_command(context, report) if self.convert_models else None
        cast.wear(self.name, self.item, converter=converter, unsplitter=_unsplitter_command(context), report=report)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


class CastWearFile(bpy.types.Operator, ImportHelper):
    """Dress this character in a .skin or a .cdf's skins, replacing what's in the slot"""
    bl_idname = "object.cryengine_cast_wear_file"
    bl_label = "Wear File"
    bl_options = {'UNDO'}
    filename_ext = ".skin"
    extensions = (".skin", ".cdf")
    filter_glob: StringProperty(default="*.skin;*.cdf", options={'HIDDEN'})
    name: StringProperty(options={'HIDDEN'})
    slot: StringProperty(name="Slot", description="The slot it fills; empty: the model's name")
    convert_models: BoolProperty(name="Convert Models", default=True)

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        report = ImportReport()
        converter = Cryengine_Importer.converter_command(context, report) if self.convert_models else None
        cast.wear(self.name, self.properties.filepath, slot=self.slot or None, converter=converter,
                  unsplitter=_unsplitter_command(context), report=report)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


class CastTakeOff(bpy.types.Operator):
    """Take off what this character wears in this slot"""
    bl_idname = "object.cryengine_cast_take_off"
    bl_label = "Take Off"
    bl_options = {'UNDO'}
    name: StringProperty()
    slot: StringProperty()

    def execute(self, context):
        cast.take_off(self.name, self.slot)
        return {'FINISHED'}


class CastAddRig(bpy.types.Operator):
    """Add an IK rig to this character: hand and foot controls, elbow and knee poles. Its clips keep playing until IK is switched on (IK Rig panel)"""
    bl_idname = "object.cryengine_cast_add_rig"
    bl_label = "Add IK Rig"
    bl_options = {'UNDO'}
    name: StringProperty()

    def execute(self, context):
        report = ImportReport()
        if not cast.add_rig(self.name, report):
            self.report({'ERROR'}, report.error)
            return {'CANCELLED'}
        return {'FINISHED'}


_cutscene_names = {}  # level.pak -> its cutscenes: reading them takes a second or two


def _cutscene_search(self, context, edit_text):
    """The Add Cutscene dialog's suggestions: the cutscenes of the level.pak selected in the file browser."""
    if not self.filepath.lower().endswith(".pak") or not os.path.isfile(self.filepath):
        return []
    if self.filepath not in _cutscene_names:
        _cutscene_names[self.filepath] = cutscenes.cutscene_names(self.filepath)
    return [n for n in _cutscene_names[self.filepath] if edit_text.lower() in n.lower()]


_cutscene_items = {}  # level.pak -> its cutscenes as enum items: Blender needs them kept alive


def _cutscene_enum(self, context):
    """The cutscene list's entries: the cutscenes of the chosen level.pak."""
    if self.filepath not in _cutscene_items:
        _cutscene_items[self.filepath] = [(n, n, "") for n in cutscenes.cutscene_names(self.filepath)]
    return _cutscene_items[self.filepath]


def _pend_cutscene(operator, context, level, name):
    """Make the level's cutscene the Cast panel's choice, its actors waiting for characters."""
    found = cutscenes.read_cutscene(level, name)
    if found is None:
        operator.report({'ERROR'}, f"{os.path.basename(level)} has no cutscene {name!r}")
        return {'CANCELLED'}
    pending = context.scene.cryengine_cutscene
    pending.level, pending.name = level, found.name
    pending.actors.clear()
    for actor in found.actors:
        pending.actors.add().actor = actor.name
    return {'FINISHED'}


def _cast_search(self, context, edit_text):
    """An actor's character suggestions: the Cast."""
    return [n for n in cast.characters() if edit_text.lower() in n.lower()]


class CastCutsceneActor(bpy.types.PropertyGroup):
    actor: StringProperty()
    character: StringProperty(name="Character", search=_cast_search,
                              description="The Cast's character playing this actor; empty: left out")


class CastCutscene(bpy.types.PropertyGroup):
    """The cutscene being cast in the Cast panel."""
    level: StringProperty()
    name: StringProperty()
    actors: CollectionProperty(type=CastCutsceneActor)


class CastPickCutscene(bpy.types.Operator, ImportHelper):
    """Cast a KCD2 cutscene: pick its level's level.pak, then the cutscene; map its actors in the Cast panel"""
    bl_idname = "object.cryengine_cast_pick_cutscene"
    bl_label = "Add Cutscene"
    filename_ext = ".pak"
    filter_glob: StringProperty(default="*.pak", options={'HIDDEN'})
    cutscene: StringProperty(name="Cutscene", search=_cutscene_search,
                             description="One of the cutscenes in the selected level.pak")

    def execute(self, context):
        if not _selected_file_ok(self):
            return {'CANCELLED'}
        if not self.cutscene:
            return self.open_list()
        return _pend_cutscene(self, context, self.properties.filepath, self.cutscene)

    def open_list(self):
        return bpy.ops.object.cryengine_cast_pick_cutscene_list('INVOKE_DEFAULT', filepath=self.properties.filepath)

    def draw(self, context):
        note = self.layout.box().column(align=True)
        note.label(text="Select a KCD2 level's level.pak,", icon='INFO')
        note.label(text="then type the cutscene's name below")
        note.label(text="(or leave it empty for a list).")
        self.layout.prop(self, "cutscene")


class CastPickCutsceneList(bpy.types.Operator):
    """Choose one of the level's cutscenes to cast"""
    bl_idname = "object.cryengine_cast_pick_cutscene_list"
    bl_label = "Add Cutscene"
    bl_options = {'INTERNAL'}
    bl_property = "cutscene"
    filepath: StringProperty(options={'HIDDEN'})
    cutscene: EnumProperty(name="Cutscene", items=_cutscene_enum)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        return _pend_cutscene(self, context, self.filepath, self.cutscene)


class CastPlayCutscene(bpy.types.Operator):
    """Play the cutscene with the characters chosen for its actors, from the current frame"""
    bl_idname = "object.cryengine_cast_play_cutscene"
    bl_label = "Play Cutscene"
    bl_options = {'UNDO'}
    convert_clips: BoolProperty(name="Convert Clips", default=True)

    def execute(self, context):
        pending = context.scene.cryengine_cutscene
        report = ImportReport()
        command = (Cryengine_Importer.converter_command(context, report, minimum=converter.ANIMATION_MINIMUM_VERSION,
                                                        purpose="convert the cutscene's clips")
                   if self.convert_clips else None)
        cast.add_cutscene(pending.level, pending.name, {a.actor: a.character for a in pending.actors if a.character},
                          start=context.scene.frame_current, converter=command, report=report)
        _clear_cutscene(pending)
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


class CastAutoCast(bpy.types.Operator):
    """Cast the cutscene's empty actors with KCD2 NPCs built from their souls; change any before playing"""
    bl_idname = "object.cryengine_cast_auto_cast"
    bl_label = "Auto-cast"
    bl_options = {'UNDO'}
    named_only: BoolProperty(name="Named Souls Only", default=True,
                             description="Leave out generic souls: the game picks their looks and clothes at random")
    convert_models: BoolProperty(name="Convert Models", default=True,
                                 description="Convert their models first if their .usda is missing or outdated")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        pending = context.scene.cryengine_cutscene
        report = ImportReport()
        converter = Cryengine_Importer.converter_command(context, report) if self.convert_models else None
        filled = cast.auto_cast(pending.level, pending.name, {a.actor: a.character for a in pending.actors if a.character},
                                self.named_only, converter, _unsplitter_command(context), report)
        for actor in pending.actors:
            actor.character = filled.get(actor.actor, "")
        self.report({report.severity}, report.summary())
        return {'FINISHED'}


class CastCancelCutscene(bpy.types.Operator):
    """Leave this cutscene uncast"""
    bl_idname = "object.cryengine_cast_cancel_cutscene"
    bl_label = "Cancel"

    def execute(self, context):
        _clear_cutscene(context.scene.cryengine_cutscene)
        return {'FINISHED'}


def _clear_cutscene(pending):
    pending.level = pending.name = ""
    pending.actors.clear()


class CRYENGINE_PT_cast(bpy.types.Panel):
    bl_label = "Cast"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cryengine"

    def draw(self, context):
        active = context.view_layer.objects.active
        for name in cast.characters():
            row = self.layout.row(align=True)
            row.operator(CastSelect.bl_idname, text=name, icon='ARMATURE_DATA').name = name
            row.operator(CastRemove.bl_idname, text="", icon='X').name = name
            if active is not None and active.get(cast.CAST_PROPERTY) == name:
                self.draw_wardrobe(name)
        row = self.layout.row(align=True)
        row.operator(CastAdd.bl_idname, icon='ADD')
        row.operator(CastRebuild.bl_idname, text="Rebuild", icon='FILE_REFRESH')
        self.layout.operator(CastAddNPC.bl_idname, icon='USER')
        pending = context.scene.cryengine_cutscene
        if pending.name:
            self.draw_cutscene(pending)
        else:
            self.layout.operator(CastPickCutscene.bl_idname, icon='SEQUENCE')

    def draw_cutscene(self, pending):
        """The cutscene being cast: a character for each of its actors."""
        box = self.layout.box()
        box.label(text=pending.name, icon='SEQUENCE')
        for actor in pending.actors:
            box.prop(actor, "character", text=actor.actor.removeprefix(pending.name.split("__")[0] + "_"))
        row = box.row(align=True)
        row.operator(CastAutoCast.bl_idname, icon='COMMUNITY')
        row.operator(CastPlayCutscene.bl_idname, text="Play", icon='PLAY')
        row.operator(CastCancelCutscene.bl_idname)

    def draw_wardrobe(self, name):
        """The selected character's outfit, one row per slot, and ways to add to it."""
        box = self.layout.box()
        for slot, item in sorted(cast.outfit(name).items()):
            row = box.row(align=True)
            row.label(text=f"{slot}: {os.path.splitext(os.path.basename(item))[0]}")
            take_off = row.operator(CastTakeOff.bl_idname, text="", icon='X')
            take_off.name, take_off.slot = name, slot
        row = box.row(align=True)
        if cast.wearable(name):
            row.operator(CastWear.bl_idname, icon='MOD_CLOTH').name = name
        row.operator(CastWearFile.bl_idname, icon='FILE').name = name
        if not cast.rigged(name):
            box.operator(CastAddRig.bl_idname, icon='CON_KINEMATIC').name = name


def menu_func_mech_import(self, context):
    self.layout.operator(MechImporter.bl_idname, text="Import Mech")

def menu_func_asset_import(self, context):
    self.layout.operator(AssetImporter.bl_idname, text="Import Cryengine Asset")

def menu_func_prefab_import(self, context):
    self.layout.operator(PrefabImporter.bl_idname, text="Import Cryengine Prefab")

def menu_func_character_import(self, context):
    self.layout.operator(CharacterImporter.bl_idname, text="Import Cryengine Character")
    self.layout.operator(CharacterAnimationImporter.bl_idname, text="Import Cryengine Character Animations")

def menu_func_level_import(self, context):
    self.layout.operator(LevelImporter.bl_idname, text="Import Cryengine Level")

def menu_func_sc_ship_import(self, context):
    self.layout.operator(SCShipImporter.bl_idname, text="Import Star Citizen Ship")

classes = (
     InstallConverter,
     CryengineImporterPreferences,
     AssetImporter,
     MechImporter,
     PrefabImporter,
     LevelImporter,
     CryengineLevelLayer,
     CRYENGINE_UL_level_layers,
     LevelLayerPicker,
     CharacterImporter,
     SCShipImporter,
     SCShipPicker,
     CryengineAnimationDatabase,
     CRYENGINE_UL_animation_databases,
     CharacterAnimationImporter,
     AnimationImportModal,
     SnapIkToFk,
     BakePathSpeed,
     MechRigPanel,
     SCLightState,
     SCLightGroup,
     SCShipParts,
     SCAnimateParts,
     SCExpandParts,
     SCShipPanel,
     VehicleLights,
     VehiclePanel,
     MatchCameras,
     SkyPanel,
     AddRegion,
     RemoveRegion,
     LevelRegionsPanel,
     ApplyMaterialSet,
     PaintPreset,
     MaterialSetsPanel,
     CastAdd,
     CastSelect,
     CastRemove,
     CastRebuild,
     CastWear,
     CastWearFile,
     CastTakeOff,
     CastAddRig,
     CastCutsceneActor,
     CastCutscene,
     CastAddNPC,
     CastPickCutscene,
     CastPickCutsceneList,
     CastPlayCutscene,
     CastAutoCast,
     CastCancelCutscene,
     CRYENGINE_PT_cast,
     MessageOperator
 )

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.cryengine_cutscene = PointerProperty(type=CastCutscene)
    # The level layer picker's list (a window manager's, so ticking a layer can tick its children)
    bpy.types.WindowManager.cryengine_level_layers = CollectionProperty(type=CryengineLevelLayer)
    bpy.types.WindowManager.cryengine_region_radius = FloatProperty(
        name="Radius", description="How far around the 3D cursor to import", default=25.0, min=1.0, soft_max=500.0, unit='LENGTH')
    bpy.types.WindowManager.cryengine_region_margin = FloatProperty(
        name="Margin", description="How far past a town's outline to import (a street or building takes what is nearest to it)",
        default=20.0, min=0.0, soft_max=200.0, unit='LENGTH')
    bpy.types.Collection.cryengine_region_place = StringProperty(
        name="Place", description="A town, castle or mill of the map, or a street or building of Kuttenberg",
        search=place_names, search_options=set())
    bpy.types.Collection.cryengine_texture_size = EnumProperty(
        name="Textures", description="The size of the level's textures. Blender holds each whole, so big regions may not fit in memory",
        items=(('FULL', "Full", "The game's own textures: for the final render, if they fit"),
               ('HALF', "Half", "Half as wide and high, a quarter of the memory. The copies (<texture>.half.dds) are made beside the originals"),
               ('QUARTER', "Quarter", "A quarter as wide and high, a sixteenth of the memory: for setting up and animating")),
        update=lambda root, context: texture_size.apply(root, root.cryengine_texture_size))
    # A UI setting, not the ship's: the Star Citizen Ship panel's part search, filtering as you type
    bpy.types.WindowManager.cryengine_part_search = StringProperty(
        name="Search Parts", description="Show only the parts whose name holds every word typed", options={'TEXTEDIT_UPDATE'})
    # Kept on the ship by sc_lights, which sets every light's energy when it changes
    bpy.types.Object.cryengine_light_brightness = FloatProperty(
        name="Brightness", description="Every light of the ship, relative to its imported brightness",
        min=0.0, soft_max=4.0, get=sc_lights.brightness, set=sc_lights.set_brightness)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_asset_import)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_mech_import)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_prefab_import)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_level_import)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_character_import)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_sc_ship_import)

def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_asset_import)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_mech_import)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_prefab_import)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_level_import)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_character_import)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_sc_ship_import)
    del bpy.types.Scene.cryengine_cutscene
    del bpy.types.Object.cryengine_light_brightness
    del bpy.types.WindowManager.cryengine_part_search
    del bpy.types.WindowManager.cryengine_level_layers
    del bpy.types.WindowManager.cryengine_region_radius
    del bpy.types.WindowManager.cryengine_region_margin
    del bpy.types.Collection.cryengine_region_place
    del bpy.types.Collection.cryengine_texture_size
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

if __name__ == "__main__":
    register()
