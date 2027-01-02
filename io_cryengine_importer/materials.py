import os, os.path
import dataclasses
import math
import re
from collections import namedtuple
import bpy
from . import clothing_materials, constants, converter, sc_materials, unsplitter, utilities
from .CryXmlB.CryXmlReader import CryXmlSerializer

default_texture_file = os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets\\default_mat_warning.png")

# MWO's default paint (PaintStats.xml DefaultColor 0x666633), in linear RGB as the .mtl stores it.
DEFAULT_SKIN_COLOR = (0.13609855, 0.15415226, 0.078056589)
SKIN_COLOR_PARAMS = ("SkinColorPrimary", "SkinColorSecondary", "SkinColorTertiary")

# blend: an Illum blend layer's BlendFactor, BlendFalloff, BlendLayer2Tiling and BlendMaskTiling (None without one)
# colorizing: KCD2's (hue, saturation, brightness) for its textures' colours: one, a region mask's four, or none
# painted: whether KCD2 shades it by its vertex colours
# decal: a KCD2 decal's Decal settings, or None
MaterialInfo = namedtuple('MaterialInfo', 'name shader flags textures skin_colors diffuse specular glow tint blend dirt opacity alpha_test highlight colorizing painted decal smoothness translucency tiling')

# The older shaders' reflections (MWO, Crysis 3): gloss is Shininess / 255; spec_channels and gloss_channel pick
# channels of the specular map; from_diffuse is the brightness, offset, contrast and amount of a mask made from the diffuse
Highlight = namedtuple('Highlight', 'bias scale gloss spec_channels gloss_channel from_diffuse')


def _color(text):
    return tuple(float(v or 0) for v in text.split(","))  # MWO's shadow_a.mtl has "0,0,"


# Star Citizen names Illum's maps by slot (as the converter reads them).
SLOT_MAPS = {"TexSlot1": "Diffuse", "TexSlot2": "Bumpmap", "TexSlot4": "Specular"}


def read_material(material_xml, mtl=None):
    """What a .mtl <Material> asks for: shader (lowercased; the files mix
    MechCockpit/Mechcockpit/mechcockpit), StringGenMask flags, the first file
    of each texture map, the three paint colors, the Diffuse/Specular colors
    CryEngine multiplies onto their maps, GlowAmount, and the glass TintColor.
    Given the .mtl's path, texture paths written from its folder (./) are made full."""
    attrib = material_xml.attrib
    flags = frozenset(f for f in attrib.get("StringGenMask", "").split("%") if f)
    textures = {}
    for texture in material_xml.iter("Texture"):
        file = _from_mtl(texture.get("File"), mtl)
        textures.setdefault(texture.get("Map"), file)
        if texture.get("Map") in SLOT_MAPS:
            textures.setdefault(SLOT_MAPS[texture.get("Map")], file)
    params = material_xml.find("PublicParams")
    params = params.attrib if params is not None else {}
    skin_colors = tuple(_color(params[p]) if p in params else DEFAULT_SKIN_COLOR for p in SKIN_COLOR_PARAMS)
    kcd2 = any(p.startswith(KCD2_PARAMS) for p in params)
    return MaterialInfo(attrib.get("Name"), attrib.get("Shader", "").lower(), flags, textures, skin_colors,
                        _color(attrib.get("Diffuse", "1,1,1")), _color(attrib.get("Specular", "1,1,1")),
                        float(attrib.get("GlowAmount", 0)), _color(params.get("TintColor", "1,1,1")),
                        tuple(float(params.get(p, 1)) for p in ("BlendFactor", "BlendFalloff", "BlendLayer2Tiling"))
                        + (float(params["BlendMaskTiling"]) if "BlendMaskTiling" in params else None,),
                        (_color(params.get("DirtTint", "1,1,1"))[:3],
                         *(float(params.get(p, 1)) for p in ("DirtStrength", "DirtMapAlphaInfluence", "DirtTiling",
                                                             "DirtGlossFactor"))),
                        float(attrib.get("Opacity", 0)), float(attrib.get("AlphaTest", 0)), _highlight(attrib, params),
                        _colorizing(flags, params),
                        "VERTCOLORS" in flags and "SNDUVS" not in flags and kcd2,
                        Decal(*(float(params.get(f"Decal{p}", 1)) for p in ("AlphaMult", "Falloff", "DiffuseOpacity", "AngleBasedFading")))
                        if "DECAL" in flags and kcd2 else None,
                        float(attrib.get("Shininess", 255)) / 255 if kcd2 else None,
                        (float(params.get("BackDiffuseMultiplier", 0)),
                         _color(params.get("TransmittanceColor") or params.get("BackDiffuse", "1,1,1"))[:3])
                        if flags & {"LEAVES", "GRASS"} else None,
                        _tiling(material_xml))


TOP_DOWN = "3"  # TexMod_TexGenType: KCD2's grounds, whose textures lie on the map, by the metre
Tiling = namedtuple('Tiling', 'repeats offset top_down')


def _tiling(material_xml):
    """The Tiling the diffuse's TexMod gives every map (ModificatorTC.cfi), or None. Its rotations and movements are left out."""
    mod = next((t.find("TexMod") for t in material_xml.iter("Texture") if t.get("Map") in ("Diffuse", "TexSlot1")), None)
    if mod is None:
        return None
    tiling = Tiling(tuple(float(mod.get(f"Tile{side}") or 1) or 1.0 for side in "UV"),
                    tuple(float(mod.get(f"Offset{side}") or 0) for side in "UV"), mod.get("TexMod_TexGenType") == TOP_DOWN)
    return tiling if tiling != ((1.0, 1.0), (0.0, 0.0), False) else None


KCD2_PARAMS = ("RockDarkening", "Colorizing", "DecalDiffuseOpacity", "TransmittanceColor")  # Only its materials have these
Decal = namedtuple('Decal', 'strength falloff opacity angle')


def _colorizing(flags, params):
    if "COLORIZING_WITH_MASK" in flags:
        prefixes = ("Colorizing{}", "Mask{}1", "Mask{}2", "Mask{}3")
    else:
        prefixes = ("Colorizing{}",) if "COLORIZING" in flags else ()
    return tuple(tuple(float(params.get(prefix.format(part), default)) for part, default in
                       (("Hue", 0), ("Saturation", 1), ("Brightness", 1))) for prefix in prefixes)


def _highlight(attrib, params):
    """A material's Highlight, or None: KCD2's and Star Citizen's shaders are physically based and have no Fresnel settings."""
    if "FresnelBias" not in params:
        return None
    number = lambda name, default: float(params.get(name, default))
    return Highlight(number("FresnelBias", 1), number("FresnelScale", 1), float(attrib.get("Shininess", 10)) / 255,
                     (1.0, 0.0, 0.0) if "MERGED_TEXTURES" in attrib.get("StringGenMask", "")  # Plants': the green is their translucency
                     else tuple(number(f"SpecMapChannel{c}", 0) for c in "RGB"), number("GlossMapChannelB", 0),
                     tuple(number(f"GlossFromDiffuse{name}", default) for name, default in (
                         ("Brightness", 0.333), ("Offset", 0), ("Contrast", 1), ("Amount", 0))))


def _from_mtl(file, mtl):
    """file with a leading ./ (KCD2: most of its .mtls) put in mtl's folder."""
    if not file or not mtl or not file.startswith(("./", ".\\")):
        return file
    folder = mtl.replace("\\", "/").rpartition("/")[0]
    return f"{folder}/{file[2:]}" if folder else file[2:]


# Where the converter (2.1.1+) says each USD material came from.
MaterialSource = namedtuple('MaterialSource', 'mtl index name')
_USD_MATERIAL = re.compile(r'def Material "([^"]+)"')
_USD_STRING = r'uniform string cryengine:{}\s*=\s*"((?:[^"\\]|\\.)*)"'
_USD_MTL = re.compile(_USD_STRING.format("mtl"))
_USD_SUBMATERIAL_NAME = re.compile(_USD_STRING.format("submaterialName"))
_USD_SUBMATERIAL_INDEX = re.compile(r'uniform int cryengine:submaterialIndex\s*=\s*(\d+)')


def _usd_unescape(text):
    return re.sub(r'\\(.)', r'\1', text)


def read_material_sources(usda_text):
    """{material prim name: MaterialSource} for each material whose .mtl the
    converter recorded. Index or name is None if missing."""
    sources = {}
    parts = _USD_MATERIAL.split(usda_text)
    for prim, body in zip(parts[1::2], parts[2::2]):
        mtl = _USD_MTL.search(body)
        if not mtl:
            continue
        index = _USD_SUBMATERIAL_INDEX.search(body)
        name = _USD_SUBMATERIAL_NAME.search(body)
        sources[prim] = MaterialSource(_usd_unescape(mtl.group(1)),
                                       int(index.group(1)) if index else None,
                                       _usd_unescape(name.group(1)) if name else None)
    return sources


def placeholder_sources(usda_text, mtl):
    """{material prim name: MaterialSource} placing the materials the converter made up for a
    .mtl it couldn't find (an index, no cryengine:mtl) at their index in mtl. Their names
    (material0...) aren't the .mtl's, so only the index counts."""
    sources = {}
    parts = _USD_MATERIAL.split(usda_text)
    for prim, body in zip(parts[1::2], parts[2::2]):
        index = _USD_SUBMATERIAL_INDEX.search(body)
        if index and not _USD_MTL.search(body):
            sources[prim] = MaterialSource(mtl, int(index.group(1)), None)
    return sources


def material_source_file(mtl, basedir):
    """Where a cryengine:mtl path is on disk: relative paths (converter 2.1.1+)
    are under the game directory; absolute ones are used as is."""
    if os.path.isabs(mtl):
        return os.path.normpath(mtl)
    return os.path.normpath(os.path.join(basedir, mtl)) if basedir else None


def find_submaterial(mtl_root, index, name):
    """The .mtl <Material> a USD material came from: the submaterial at index,
    unless its name disagrees, then the one with that name. A .mtl without
    submaterials is itself the material."""
    submaterials = mtl_root.find("SubMaterials")
    if submaterials is None:
        return mtl_root
    submaterials = submaterials.findall("Material")
    if index is not None and index < len(submaterials) and name in (None, submaterials[index].get("Name")):
        return submaterials[index]
    return next((m for m in submaterials if name is not None and m.get("Name") == name), None)


MTL_FLAG_NODRAW = 0x400
MTL_FLAG_COLLISION_PROXY = 0x2000


def is_hidden_material(material_xml):
    """CryEngine never draws a material flagged no-draw or collision proxy,
    whatever its shader."""
    return bool(int(material_xml.get("MtlFlags", "0")) & (MTL_FLAG_NODRAW | MTL_FLAG_COLLISION_PROXY))


def override_targets(slot_sources, override_root, override_mtl):
    """For each slot's MaterialSource (or None): (Blender material name, .mtl
    <Material>) from the override .mtl, or None to keep the slot. A name the override lacks
    takes the submaterial at its index, as the game applies overrides."""
    stem = os.path.splitext(os.path.basename(override_mtl.replace("\\", "/")))[0]
    targets = []
    for source in slot_sources:
        submaterial = find_submaterial(override_root, source.index, source.name) if source else None
        if submaterial is None and source is not None:
            submaterial = find_submaterial(override_root, source.index, None)
        targets.append(None if submaterial is None else
                       (blender_material_name(override_mtl, submaterial.get("Name") or stem), submaterial))
    return targets


def slot_sources_info(material_names, sources):
    """Per slot, where its material comes from in the model's .mtl: {mtl, index,
    name} (index -1 / name "" when unknown), or {} for a slot the converter
    didn't tag. Stored on objects as cryengine_slots."""
    info = []
    for name in material_names:
        source = sources.get(name) if name else None
        info.append({} if source is None else
                    {"mtl": source.mtl, "index": -1 if source.index is None else source.index,
                     "name": source.name or ""})
    return info


def blender_material_name(matfile, name):
    """<mtl stem>_mtl_<submaterial>, the converter's USD material name."""
    stem = os.path.splitext(os.path.basename(matfile.replace("\\", "/")))[0]
    return f"{stem}_mtl_{name}"


def fix_submaterials(mats_raw):
    submats = mats_raw.findall("SubMaterials")
    if submats:
        print("Has Submats")
        return submats
    else:
        print("Does not have Submats")
        return mats_raw

def create_materials(matfile, basedir, use_dds=True, use_tif=False, paint_name=None):
    """The .mtl's materials by submaterial name. Painted ones share the paint group paint_name
    (a mech's own, "Adder.001 Paint"; default "<mech> Paint")."""
    # Identify material format
    materials = {}  # All the materials found for the asset
    if use_dds == True:
        print("Using DDS")
        file_extension = ".dds"
    elif use_tif == True:
        print("Using TIF")
        file_extension = ".tif"
    cry_xml = CryXmlSerializer()
    mats = cry_xml.read_file(matfile)
    paint = None  # One paint group per .mtl, made at its first painted material
    # Find if it has submaterial element
    for material_xml in mats.iter("Material"):
        if "Shader" in material_xml.attrib:
            if "Name" in material_xml.attrib:
                mat_name = material_xml.attrib["Name"]
            else:
                mat_name = os.path.splitext(os.path.basename(matfile))[0]
            print("Processing material " + mat_name)
            # An actual material.  Create the material, set to nodes, clear and rebuild using the info from the material XML file.
            # TODO:  Make sure the material doesn't already exist.  Figure out how to handle if so.
            material = bpy.data.materials.new(blender_material_name(matfile, mat_name))
            materials[mat_name] = material
            material.use_nodes = True
            info = read_material(material_xml, matfile)
            if info.shader == "nodraw":
                create_nodraw_shader_material(material_xml, material, file_extension)
            elif info.shader == "glass":
                build_glass(material, info, file_extension)
            elif info.shader in PBR_SHADERS:
                if "CUSTOMIZEDSKIN" in info.flags and paint is None:
                    paint = paint_group(paint_name or f"{mech_name(matfile)} Paint", info.skin_colors)
                build_material(material, info, file_extension, paint)
            else:
                tree_nodes = material.node_tree
                links = tree_nodes.links
                for n in tree_nodes.nodes:
                    tree_nodes.nodes.remove(n)
                # Every material will have a PrincipledBSDF and Material output.  Add, place, and link.
                shaderPrincipledBSDF = tree_nodes.nodes.new('ShaderNodeBsdfPrincipled')
                shaderPrincipledBSDF.inputs['Metallic'].default_value = 1.0
                shaderPrincipledBSDF.location =  200,500
                if "Diffuse" in material_xml.keys():
                    diffuseColor = utilities.convert_to_rgba(str(material_xml.attrib["Diffuse"]))
                    shaderPrincipledBSDF.inputs['Base Color'].default_value = (diffuseColor[0], diffuseColor[1], diffuseColor[2], diffuseColor[3])
                if "Specular" in material_xml.keys():
                    specColor = utilities.convert_to_rgba(str(material_xml.attrib["Specular"]))
                    shaderPrincipledBSDF.inputs['Specular Tint'].default_value = specColor
                if "IndirectColor" in material_xml.keys():
                    indirectColor = utilities.convert_to_rgba(str(material_xml.attrib["IndirectColor"]))
                    shaderPrincipledBSDF.inputs['IOR'].default_value = (indirectColor[0], indirectColor[1], indirectColor[2], indirectColor[3])
                if "Opacity" in material_xml.keys():
                    transmission = float(material_xml.attrib["Opacity"])
                    shaderPrincipledBSDF.inputs['Transmission Weight'].default_value = 1.0 - transmission                
                if "Shininess" in material_xml.keys():
                    clearcoat = material_xml.attrib["Shininess"]
                    shaderPrincipledBSDF.inputs['Specular IOR Level'].default_value = float(clearcoat) / 255
                shaderPrincipledBSDF.inputs['Transmission Weight'].default_value = 0.0
                shout=tree_nodes.nodes.new('ShaderNodeOutputMaterial')
                shout.location = 500,500
                links.new(shaderPrincipledBSDF.outputs[0], shout.inputs[0])
                # For each Texture element, add the file and plug in to the appropriate slot on the PrincipledBSDF shader
                for texture in material_xml.iter("Texture"):
                    if texture.attrib["Map"] == "Diffuse":
                        texturefile = utilities.get_filename(texture.attrib["File"], file_extension)
                        print("Texturefile: " + str(texturefile))
                        if os.path.isfile(texturefile):
                            matDiffuse = load_texture(texturefile)
                            shaderDiffImg = tree_nodes.nodes.new('ShaderNodeTexImage')
                            shaderDiffImg.image=matDiffuse
                            shaderDiffImg.location = 0,600
                            links.new(shaderDiffImg.outputs[0], shaderPrincipledBSDF.inputs['Base Color'])
                    if texture.attrib["Map"] == "Specular":
                        texturefile = utilities.get_filename(texture.attrib["File"], file_extension)
                        if os.path.isfile(texturefile):
                            matSpec = load_texture(texturefile)
                            matSpec.colorspace_settings.name = 'Non-Color'
                            shaderSpecImg=tree_nodes.nodes.new('ShaderNodeTexImage')
                            #shaderSpecImg.colorspace_settings.name = 'Non-Color'
                            shaderSpecImg.image=matSpec
                            shaderSpecImg.location = 0,325
                            links.new(shaderSpecImg.outputs[0], shaderPrincipledBSDF.inputs['Specular Tint'])
                    if texture.attrib["Map"] == "Bumpmap":
                        if os.path.isfile(texturefile):
                            texturefile = utilities.get_filename(texture.attrib["File"], file_extension)
                            matNormal = load_texture(texturefile)
                            matNormal.colorspace_settings.name = 'Non-Color'
                            shaderNormalImg=tree_nodes.nodes.new('ShaderNodeTexImage')
                            #shaderNormalImg.colorspace_settings.name = 'Non-Color'
                            shaderNormalImg.image=matNormal
                            shaderNormalImg.location = -100,0
                            converterNormalMap=tree_nodes.nodes.new('ShaderNodeNormalMap')
                            converterNormalMap.location = 100,0
                            links.new(shaderNormalImg.outputs[0], converterNormalMap.inputs[1])
                            links.new(converterNormalMap.outputs[0], shaderPrincipledBSDF.inputs['Coat Normal'])
    return materials

def create_nodraw_shader_material(material_xml, material, file_extension):
    print("Nodraw shader - creating transparent material")
    
    material.surface_render_method = 'BLENDED'
    material.use_transparent_shadow = True
    material.use_backface_culling = True  # Optional: cull backfaces
    
    tree_nodes = material.node_tree
    links = tree_nodes.links
    
    # Clear existing nodes
    for n in tree_nodes.nodes:
        tree_nodes.nodes.remove(n)
    
    # Create a Principled BSDF node
    shaderPrincipledBSDF = tree_nodes.nodes.new('ShaderNodeBsdfPrincipled')
    shaderPrincipledBSDF.location = 300, 600
    
    # Set to fully transparent
    shaderPrincipledBSDF.inputs['Base Color'].default_value = (1.0, 1.0, 1.0, 1.0)
    shaderPrincipledBSDF.inputs['Alpha'].default_value = 0.0  # Fully transparent
    
    output_node = tree_nodes.nodes.new('ShaderNodeOutputMaterial')
    output_node.location = 500, 600
    
    links.new(shaderPrincipledBSDF.outputs[0], output_node.inputs[0])
    
    # Check if there's a texture (though this should rarely happen for nodraw)
    for texture in material_xml.iter("Texture"):
        if texture.attrib["Map"] == "Diffuse":
            texture_node = create_image_texture_node(tree_nodes, texture.attrib["File"], file_extension)
            if texture_node:
                texture_node.location = 0, 600
                
    return shaderPrincipledBSDF  # Return the shader node for consistency

FROZEN_SHADERS = {"frozenlayerpgi", "frozenlayerwip"}  # MWO's snowed-on Illum; the snow and dirt it adds are left out
CUT_SHADERS = {"illum", "vegetation"} | FROZEN_SHADERS  # By their AlphaTest and Opacity
PBR_SHADERS = {"mech", "mechcockpit", "monitor"} | CUT_SHADERS
DETAIL_SCALE = 1 / 0.012  # The base diffuse sits near 0.012 linear; this brings it to about 1 so the paint keeps its color


def mech_name(matfile):
    """raven_body.mtl -> raven."""
    stem = os.path.splitext(os.path.basename(matfile))[0]
    return stem[:-len("_body")] if stem.endswith("_body") else stem


def _node(tree, kind, inputs=None, **props):
    """Add a node, set its properties, then feed its inputs (by index or
    name) with a socket to link or a value to set."""
    node = tree.nodes.new(kind)
    for key, value in props.items():
        setattr(node, key, value)
    for key, value in (inputs or {}).items():
        if isinstance(value, (int, float, tuple)):
            node.inputs[key].default_value = value
        else:
            tree.links.new(value, node.inputs[key])
    return node


def _math(tree, op, a, b=0.0, c=0.0, clamp=False):
    return _node(tree, 'ShaderNodeMath', {0: a, 1: b, 2: c}, operation=op, use_clamp=clamp).outputs[0]


def _group(name, inputs, outputs, build):
    """A shader node group shared by every material that uses it; built once."""
    group = bpy.data.node_groups.get(name)
    if group is None:
        group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
        for socket_name, kind in inputs:
            group.interface.new_socket(socket_name, in_out='INPUT', socket_type=kind)
        for socket_name, kind in outputs:
            group.interface.new_socket(socket_name, in_out='OUTPUT', socket_type=kind)
        build(group, group.nodes.new('NodeGroupInput').outputs, group.nodes.new('NodeGroupOutput').inputs)
    return group


def _build_normal(tree, given, result):
    # MWO normal maps are BC5: red and green only. Rebuild blue so the
    # normal is unit length, whatever the loader filled in.
    rgb = _node(tree, 'ShaderNodeSeparateColor', {0: given[0]}).outputs
    x = _math(tree, 'MULTIPLY_ADD', rgb[0], 2.0, -1.0)
    y = _math(tree, 'MULTIPLY_ADD', rgb[1], 2.0, -1.0)
    xy = _math(tree, 'ADD', _math(tree, 'MULTIPLY', x, x), _math(tree, 'MULTIPLY', y, y))
    z = _math(tree, 'SQRT', _math(tree, 'SUBTRACT', 1.0, xy, clamp=True))
    blue = _math(tree, 'MULTIPLY_ADD', z, 0.5, 0.5)
    color = _node(tree, 'ShaderNodeCombineColor', {0: rgb[0], 1: rgb[1], 2: blue}).outputs[0]
    tree.links.new(_node(tree, 'ShaderNodeNormalMap', {'Color': color}).outputs[0], result[0])


def _build_specular(tree, given, result):
    # CryEngine's spec map is F0 (reflectance head-on). Principled takes it
    # as an IOR, (1 + sqrt F0) / (1 - sqrt F0), and a tint for its color.
    f0 = _node(tree, 'ShaderNodeRGBToBW', {0: given[0]}).outputs[0]
    root = _math(tree, 'MINIMUM', _math(tree, 'SQRT', f0), 0.98)
    tree.links.new(_math(tree, 'DIVIDE', _math(tree, 'ADD', 1.0, root), _math(tree, 'SUBTRACT', 1.0, root)), result[0])
    tint = _node(tree, 'ShaderNodeMix', {0: 1.0, 6: given[0], 7: f0},
                 data_type='RGBA', blend_type='DIVIDE', clamp_result=True)
    tree.links.new(tint.outputs[2], result[1])
    tree.links.new(_math(tree, 'SUBTRACT', 1.0, given[1]), result[2])


def _build_highlight(tree, given, result):
    # DeferredShading.cfx: specular x (bias + scale x (1 - facing)^5), over the diffuse. Its normalised Blinn
    # highlight, exponent 2^(10 gloss + 1), is GGX's of alpha sqrt(2 / (exponent + 2)), Blender's roughness squared.
    facing = _node(tree, 'ShaderNodeLayerWeight', {'Blend': 0.5, 'Normal': given["Normal"]}).outputs['Facing']
    fresnel = _math(tree, 'MULTIPLY_ADD', _math(tree, 'POWER', facing, 5.0), given["Scale"], given["Bias"])
    color = _node(tree, 'ShaderNodeVectorMath', {0: given["Specular"], 'Scale': fresnel}, operation='SCALE').outputs[0]
    power = _math(tree, 'POWER', 2.0, _math(tree, 'MULTIPLY', given["Gloss"], 10.0))
    roughness = _math(tree, 'POWER', _math(tree, 'ADD', power, 1.0), -0.25)
    glossy = _node(tree, 'ShaderNodeBsdfGlossy', {'Color': color, 'Roughness': roughness, 'Normal': given["Normal"]})
    tree.links.new(_node(tree, 'ShaderNodeAddShader', {0: given["Surface"], 1: glossy.outputs[0]}).outputs[0], result[0])


def highlight_group():
    return _group("CryEngine Highlight", [("Surface", 'NodeSocketShader'), ("Specular", 'NodeSocketColor'), ("Gloss", 'NodeSocketFloat'),
                                          ("Bias", 'NodeSocketFloat'), ("Scale", 'NodeSocketFloat'), ("Normal", 'NodeSocketVector')],
                  [("Surface", 'NodeSocketShader')], _build_highlight)


def specular_group():
    return _group("CryEngine Specular", [("Specular", 'NodeSocketColor'), ("Gloss", 'NodeSocketFloat')],
                  [("IOR", 'NodeSocketFloat'), ("Tint", 'NodeSocketColor'), ("Roughness", 'NodeSocketFloat')],
                  _build_specular)


def normal_group():
    return _group("CryEngine Normal", [("Color", 'NodeSocketColor')], [("Normal", 'NodeSocketVector')],
                  _build_normal)


def paint_group(name, skin_colors):
    """The mech's paint: the _rgb mask's red, green and blue zones take the
    Primary, Secondary and Tertiary colors, keeping the diffuse's detail.
    Change a color node inside the group to repaint every material."""
    def build(tree, given, result):
        mask = _node(tree, 'ShaderNodeSeparateColor', {0: given[1]}).outputs
        paint = None
        for label, color, zone in zip(("Primary", "Secondary", "Tertiary"), skin_colors, mask):
            rgb = _node(tree, 'ShaderNodeRGB', label=label, name=label)
            rgb.outputs[0].default_value = color + (1.0,)
            zone_paint = _node(tree, 'ShaderNodeVectorMath', {0: rgb.outputs[0], 'Scale': zone}, operation='SCALE').outputs[0]
            paint = zone_paint if paint is None else _node(tree, 'ShaderNodeVectorMath', {0: paint, 1: zone_paint}, operation='ADD').outputs[0]
        detail = _node(tree, 'ShaderNodeValue', label="Detail", name="Detail")
        detail.outputs[0].default_value = DETAIL_SCALE
        brightness = _math(tree, 'MULTIPLY', _node(tree, 'ShaderNodeRGBToBW', {0: given[0]}).outputs[0], detail.outputs[0])
        painted = _math(tree, 'ADD', _math(tree, 'ADD', mask[0], mask[1]), mask[2], clamp=True)
        bare = _node(tree, 'ShaderNodeVectorMath', {0: given[0], 'Scale': _math(tree, 'SUBTRACT', 1.0, painted)}, operation='SCALE')
        detailed = _node(tree, 'ShaderNodeVectorMath', {0: paint, 'Scale': brightness}, operation='SCALE')
        total = _node(tree, 'ShaderNodeVectorMath', {0: bare.outputs[0], 1: detailed.outputs[0]}, operation='ADD')
        tree.links.new(total.outputs[0], result[0])
    return _group(name, [("Diffuse", 'NodeSocketColor'), ("Mask", 'NodeSocketColor')],
                  [("Color", 'NodeSocketColor')], build)


def _image(tree, file, file_extension, colorspace, location):
    node = create_image_texture_node(tree, file, file_extension)
    node.image.colorspace_settings.name = colorspace
    node.location = location
    return node


def _multiply(tree, color_socket, color, location):
    return _node(tree, 'ShaderNodeMix', {0: 1.0, 6: color_socket, 7: color + (1.0,)},
                 data_type='RGBA', blend_type='MULTIPLY', location=location).outputs[2]


def build_material(material, info, file_extension, paint=None):
    """A Principled material from the .mtl: Metallic 0 (MWO is spec/gloss),
    the spec map as IOR and tint, gloss in spec alpha as roughness (or, for the older
    shaders of MWO and Crysis 3, their own highlight), rebuilt normals, ALPHAGLOW emission and, for painted materials, the mech's paint. Screens (UI images,
    and Monitor materials: Crysis 3 screens, MWO neon signs) show their image as is, lit from within."""
    tree = material.node_tree
    tree.nodes.clear()
    bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {'Metallic': 0.0, 'Roughness': 0.5}, location=(300, 300))
    output = _node(tree, 'ShaderNodeOutputMaterial', {0: bsdf.outputs[0]}, location=(800, 300))
    textures, flags = info.textures, info.flags
    base = info.diffuse + (1.0,)
    dirt = diffuse = alpha = normal = None
    if "Diffuse" in textures:
        if utilities.ui_element_name(textures["Diffuse"]):
            diffuse = _screen_image(tree, textures["Diffuse"], file_extension)
        else:
            diffuse = _image(tree, textures["Diffuse"], file_extension, 'sRGB', (-900, 600))
        if utilities.ui_element_name(textures["Diffuse"]) or info.shader == "monitor":
            # Monitor's grain, interlacing and wobble are runtime effects, and GlowAmount feeds bloom: left out
            base = diffuse.outputs['Color']
            tree.links.new(base, bsdf.inputs['Emission Color'])
            bsdf.inputs['Emission Strength'].default_value = 1.0
        else:
            dirt = _dirt_layer(tree, info, diffuse.outputs['Color'], file_extension)
            color = dirt.outputs["Color"] if dirt is not None else _colorized(tree, info, diffuse.outputs['Color'], file_extension)
            base = _multiply(tree, color, info.diffuse, (-550, 600))  # The game tints after the dirt layer
        if "ALPHAGLOW" in flags and info.glow:
            tree.links.new(base, bsdf.inputs['Emission Color'])
            tree.links.new(_math(tree, 'MULTIPLY', diffuse.outputs['Alpha'], info.glow), bsdf.inputs['Emission Strength'])
        if "CUSTOMIZEDSKIN" in flags and "SubSurface" in textures and paint is not None:
            mask = _image(tree, textures["SubSurface"], file_extension, 'Non-Color', (-900, 900))
            base = _node(tree, 'ShaderNodeGroup', {0: base, 1: mask.outputs['Color']},
                         node_tree=paint, location=(-250, 700)).outputs[0]
    layer = _blend_layer(tree, info, file_extension) if isinstance(base, bpy.types.NodeSocket) else None
    if layer is not None:
        base = _node(tree, 'ShaderNodeMix', {0: layer.factor, 6: base, 7: layer.diffuse}, data_type='RGBA',
                     location=(-120, 600)).outputs[2]
    if info.painted and info.shader == "illum":  # CommonZPass.cfi: twice the colour, a half being neutral
        painted = _node(tree, 'ShaderNodeAttribute', attribute_name="displayColor", location=(-300, 900)).outputs['Vector']
        base = _node(tree, 'ShaderNodeVectorMath', {0: painted, 1: base[:3] if isinstance(base, tuple) else base},
                     operation='MULTIPLY', location=(-100, 900)).outputs[0]
        base = _node(tree, 'ShaderNodeVectorMath', {0: base, 'Scale': 2.0}, operation='SCALE', location=(50, 900)).outputs[0]
    if isinstance(base, tuple):
        bsdf.inputs['Base Color'].default_value = base
    else:
        tree.links.new(base, bsdf.inputs['Base Color'])
    if info.shader in CUT_SHADERS:
        if info.alpha_test > 0 and "Diffuse" in textures:  # Cut-outs: pixels below it are thrown away
            alpha = _math(tree, 'GREATER_THAN', diffuse.outputs['Alpha'], info.alpha_test)
        if info.opacity < 1 or info.decal is not None:  # Alpha-blended in the game: glass, decals, signs
            material.surface_render_method = 'BLENDED'
            blend = info.opacity
            if "Diffuse" in textures and "GLOSS_DIFFUSEALPHA" not in flags:
                blend = _math(tree, 'MULTIPLY', diffuse.outputs['Alpha'], info.opacity)
            if info.painted and info.shader == "illum":
                blend = _math(tree, 'MULTIPLY', blend, _node(tree, 'ShaderNodeAttribute', attribute_name=BLEND_MASK).outputs['Fac'])
            if info.decal is not None:
                blend = decal_alpha(tree, blend, info.decal)
            alpha = blend if alpha is None else _math(tree, 'MULTIPLY', alpha, blend)
        if isinstance(alpha, float):
            bsdf.inputs['Alpha'].default_value = alpha
        elif alpha is not None:
            tree.links.new(alpha, bsdf.inputs['Alpha'])
    older = info.highlight is not None and info.shader != "monitor"
    smooth = _gloss_file(textures.get("Bumpmap")) if info.smoothness is not None and info.shader in CUT_SHADERS else None
    matt = info.smoothness if info.shader == "vegetation" else None  # KCD2's plants without a map
    if ("Specular" in textures or smooth or matt is not None) and not older:
        gloss, color = 0.5 if matt is None else matt, info.specular + (1.0,)
        if "Specular" in textures:
            spec = _image(tree, textures["Specular"], file_extension, 'sRGB', (-900, 250))
            gloss = spec.outputs['Alpha'] if "SPECULARPOW_GLOSSALPHA" in flags else gloss
            color = spec.outputs['Color']
            if len(info.colorizing) > 1:  # Its green names regions
                color = _node(tree, 'ShaderNodeSeparateColor', {0: color}).outputs[0]
            color = _multiply(tree, color, info.specular, (-550, 250))
        if smooth:  # KCD2's: CommonZPass.cfi multiplies it by Shininess
            gloss = _math(tree, 'MULTIPLY', _image(tree, smooth, file_extension, 'Non-Color', (-900, -400)).outputs['Color'], info.smoothness)
        if dirt is not None:
            color = _node(tree, 'ShaderNodeVectorMath', {0: color if isinstance(color, bpy.types.NodeSocket) else color[:3], 'Scale': dirt.outputs["Specular Scale"]},
                          operation='SCALE', location=(-400, 250)).outputs[0]
        group = _node(tree, 'ShaderNodeGroup', {0: color, 1: gloss},
                      node_tree=specular_group(), location=(-250, 250))
        for name, target in (("IOR", "IOR"), ("Tint", "Specular Tint"), ("Roughness", "Roughness")):
            tree.links.new(group.outputs[name], bsdf.inputs[target])
    if "Bumpmap" in textures:
        normal = _image(tree, textures["Bumpmap"], file_extension, 'Non-Color', (-900, -100)).outputs['Color']
        if layer is not None and layer.normal is not None:
            normal = _node(tree, 'ShaderNodeMix', {0: layer.factor, 6: normal, 7: layer.normal}, data_type='RGBA',
                           location=(-500, -100)).outputs[2]
        group = _node(tree, 'ShaderNodeGroup', {0: normal}, node_tree=normal_group(), location=(-250, -100))
        normal = group.outputs[0]
        tree.links.new(normal, bsdf.inputs['Normal'])
    if older:
        _add_highlight(tree, info, bsdf, output, diffuse, dirt, alpha, normal, file_extension)
    if info.shader == "vegetation" and info.translucency is not None and info.translucency[0] and diffuse is not None:
        _add_translucency(tree, info, output, base, alpha, file_extension)


def _add_translucency(tree, info, output, base, alpha, file_extension):
    """The light leaves and grass let through (Vegetation.cfx), as much as the green of their merged map, or their
    Opacity map, says."""
    amount, color = info.translucency
    if "MERGED_TEXTURES" in info.flags and "Specular" in info.textures:
        spec = _image(tree, info.textures["Specular"], file_extension, 'sRGB', (-900, -700))
        amount = _math(tree, 'MULTIPLY', _node(tree, 'ShaderNodeSeparateColor', {0: spec.outputs['Color']}).outputs[1], amount, clamp=True)
    elif "LEAVES" in info.flags and "Opacity" in info.textures:
        amount = _math(tree, 'MULTIPLY', _image(tree, info.textures["Opacity"], file_extension, 'sRGB', (-900, -700)).outputs['Color'], amount, clamp=True)
    else:
        amount = min(amount, 1.0)
    color = _multiply(tree, base, color, (0, -700))
    for scale in (amount, alpha):
        if scale is not None:
            color = _node(tree, 'ShaderNodeVectorMath', {0: color, 'Scale': scale}, operation='SCALE').outputs[0]
    through = _node(tree, 'ShaderNodeBsdfTranslucent', {'Color': color}, location=(300, -700))
    surface = output.inputs['Surface'].links[0].from_socket
    tree.links.new(_node(tree, 'ShaderNodeAddShader', {0: surface, 1: through.outputs[0]}, location=(600, -100)).outputs[0], output.inputs['Surface'])


def decal_alpha(tree, alpha, decal):
    """How much of a KCD2 decal's colour shows, from its alpha (CommonZPass.cfi, DeferredShading.cfx)."""
    shown = _math(tree, 'POWER', _math(tree, 'MULTIPLY', alpha, decal.strength), decal.falloff, clamp=True)
    return _math(tree, 'MULTIPLY', shown, decal.opacity)


def _add_highlight(tree, info, bsdf, output, diffuse, dirt, alpha, normal, file_extension):
    """The older shaders' reflection over the diffuse surface: Specular by a mask (the specular map, the diffuse's alpha
    or one made from the diffuse: CommonZPass.cfi's ApplySpecMask), as sharp as Shininess and the map's gloss say.
    Crysis 3's deferred buffer keeps only its brightness; its forward pass, and MWO's tinted canopies, its colour."""
    highlight, flags = info.highlight, info.flags
    bsdf.inputs['Specular IOR Level'].default_value = 0.0
    mask, gloss = None, highlight.gloss
    dot = lambda color, weights: _node(tree, 'ShaderNodeVectorMath', {0: color, 1: weights}, operation='DOT_PRODUCT').outputs['Value']
    if "Specular" in info.textures:
        spec = _image(tree, info.textures["Specular"], file_extension, 'sRGB', (-900, 250))
        mask = spec.outputs['Color']
        if any(highlight.spec_channels):
            mask = _math(tree, 'MINIMUM', dot(mask, highlight.spec_channels), 1.0)
        if "SPECULARPOW_GLOSSALPHA" in flags:
            gloss = _math(tree, 'MULTIPLY', spec.outputs['Alpha'], gloss)
        elif highlight.gloss_channel:
            blue = _node(tree, 'ShaderNodeSeparateColor', {0: spec.outputs['Color']}).outputs[2]
            gloss = _math(tree, 'MULTIPLY', gloss, _math(tree, 'MULTIPLY_ADD', _math(tree, 'SUBTRACT', blue, 1.0), highlight.gloss_channel, 1.0))
    elif diffuse is not None and "GLOSS_DIFFUSEALPHA" in flags:
        mask = diffuse.outputs['Alpha']
    elif diffuse is not None and highlight.from_diffuse[3]:
        brightness, offset, contrast, amount = highlight.from_diffuse
        grey = _math(tree, 'ADD', dot(diffuse.outputs['Color'], (brightness,) * 3), offset, clamp=True)
        grey = _math(tree, 'MULTIPLY_ADD', grey, contrast, 0.5 - 0.5 * contrast, clamp=True)
        mask = _math(tree, 'MULTIPLY_ADD', grey, amount, 1.0 - amount, clamp=True)
    color = info.specular[:3]
    if mask is not None:
        color = _multiply(tree, mask, color, (-550, 250))
    for scale in (dirt.outputs["Specular Scale"] if dirt is not None else None, alpha):
        if scale is not None:
            color = _node(tree, 'ShaderNodeVectorMath', {0: color, 'Scale': scale}, operation='SCALE').outputs[0]
    if normal is None:
        normal = _node(tree, 'ShaderNodeNewGeometry').outputs['Normal']
    group = _node(tree, 'ShaderNodeGroup', node_tree=highlight_group(), location=(600, 300))
    for name, value in (("Surface", bsdf.outputs[0]), ("Specular", color), ("Gloss", gloss), ("Bias", highlight.bias),
                        ("Scale", highlight.scale), ("Normal", normal)):
        if isinstance(value, float):
            group.inputs[name].default_value = value
        elif isinstance(value, tuple):
            group.inputs[name].default_value = value + (1.0,)
        else:
            tree.links.new(value, group.inputs[name])
    tree.links.new(group.outputs[0], output.inputs['Surface'])


BlendLayer = namedtuple('BlendLayer', 'factor diffuse normal')
BLEND_MASK = "displayOpacity"  # The vertex alpha that says where the second layer shows


def _blend_layer(tree, info, file_extension):
    """An Illum blend layer (%BLENDLAYER: MWO's snow and moss variants), or None: the second
    layer's diffuse (Custom) and normal map ([1] Custom), tiled by BlendLayer2Tiling, and how
    much of it shows (the shared "CryEngine Blend Layer" group). The Mech shader's blend layer
    is a runtime damage/dirt layer, so it's left out."""
    textures = info.textures
    if info.shader != "illum" or "BLENDLAYER" not in info.flags or "Custom" not in textures:
        return None
    factor, falloff, tiling, mask_tiling = info.blend
    uv = _node(tree, 'ShaderNodeMapping', {'Vector': _node(tree, 'ShaderNodeTexCoord').outputs['UV'],
                                           'Scale': (tiling,) * 3}, location=(-1300, 1000)).outputs[0]
    diffuse = _image(tree, textures["Custom"], file_extension, 'sRGB', (-900, 1100))
    tree.links.new(uv, diffuse.inputs['Vector'])
    normal = None
    if "[1] Custom" in textures:
        normal = _image(tree, textures["[1] Custom"], file_extension, 'Non-Color', (-900, -400))
        tree.links.new(uv, normal.inputs['Vector'])
        normal = normal.outputs['Color']
    mask = _node(tree, 'ShaderNodeAttribute', attribute_name=BLEND_MASK, location=(-900, 1400)).outputs['Fac']
    given = {"Mask": mask, "Factor": factor, "Falloff": falloff,
             "Along Z": 1.0 if "BLENDLAYER_BLENDALONGZ" in info.flags else 0.0}
    if "Opacity" not in textures and mask_tiling is None:
        group = _node(tree, 'ShaderNodeGroup', given, node_tree=blend_layer_group(), location=(-550, 1300))
        return BlendLayer(group.outputs[0], diffuse.outputs['Color'], normal)
    given["Mask Map"] = 1.0
    if "Opacity" in textures:
        image = _image(tree, textures["Opacity"], file_extension, 'Non-Color', (-900, 1700))
        tree.links.new(_node(tree, 'ShaderNodeMapping', {'Vector': _node(tree, 'ShaderNodeTexCoord').outputs['UV'],
                                                         'Scale': (mask_tiling or 1.0,) * 3}, location=(-1300, 1700)).outputs[0],
                       image.inputs['Vector'])
        given["Mask Map"] = _node(tree, 'ShaderNodeSeparateColor', {0: image.outputs['Color']}).outputs[0]
    group = _node(tree, 'ShaderNodeGroup', given, node_tree=masked_blend_layer_group(), location=(-550, 1300))
    return BlendLayer(group.outputs[0], _multiply(tree, diffuse.outputs['Color'], info.diffuse, (-550, 1100)), normal)


def _colorized(tree, info, colour, file_extension):
    """KCD2's Colorizing: the diffuse's colour turned by the material's hue, saturation and brightness, or by
    those of the region the specular map's green names (as decoded from sRGB; WHColorizing.cfi)."""
    tints = info.colorizing
    if not tints or info.shader != "illum" or len(tints) > 1 and "Specular" not in info.textures:
        return colour
    result = _hsv(tree, colour, tints[0], (-750, 750))
    if len(tints) > 1:
        spec = _image(tree, info.textures["Specular"], file_extension, 'sRGB', (-900, 250))
        region = _node(tree, 'ShaderNodeSeparateColor', {0: spec.outputs['Color']}).outputs[1]
        for i, tint in enumerate(tints[1:], 1):
            result = _mix(tree, _math(tree, 'GREATER_THAN', region, i / 3.9999), result, _hsv(tree, colour, tint, (-750, 750 + 100 * i)))
    return result


def _dirt_layer(tree, info, base, file_extension):
    """Illum's dirt layer (%DIRTLAYER), or None: the shared "CryEngine Dirt Layer" group over base,
    its map (Custom) tiled by DirtTiling. Crysis 3 paints its cars with it: Custom is the
    diffuse again, DirtTint the paint's colour, vertex alpha 0 where the paint goes."""
    if info.shader != "illum" or "DIRTLAYER" not in info.flags or "Custom" not in info.textures:
        return None
    tint, strength, alpha_influence, tiling, gloss_factor = info.dirt
    uv = _node(tree, 'ShaderNodeMapping', {'Vector': _node(tree, 'ShaderNodeTexCoord').outputs['UV'],
                                           'Scale': (tiling,) * 3}, location=(-1300, 1000)).outputs[0]
    dirt = _image(tree, info.textures["Custom"], file_extension, 'sRGB', (-900, 1100))
    tree.links.new(uv, dirt.inputs['Vector'])
    mask = _node(tree, 'ShaderNodeAttribute', attribute_name=BLEND_MASK, location=(-900, 1400)).outputs['Fac']
    return _node(tree, 'ShaderNodeGroup', {"Base": base, "Dirt": dirt.outputs['Color'], "Dirt Alpha": dirt.outputs['Alpha'],
                                          "Mask": mask, "Tint": tint + (1.0,), "Strength": strength,
                                          "Alpha Influence": alpha_influence, "Gloss Factor": gloss_factor},
                 node_tree=dirt_layer_group(), location=(-120, 900))


def dirt_layer_group():
    """Illum's dirt layer, as the game's shader (CommonZPass.cfi) has it: blend = Strength ×
    lerp(1, Dirt Alpha, Alpha Influence) × (1 − Mask); Color = lerp(Base, Dirt × Tint, blend);
    the specular colour scaled by lerp(1, Gloss Factor, blend) (Specular Scale)."""
    def build(tree, given, result):
        opacity = _math(tree, 'ADD', 1.0, _math(tree, 'MULTIPLY', given["Alpha Influence"],
                                                _math(tree, 'SUBTRACT', given["Dirt Alpha"], 1.0)))
        blend = _math(tree, 'MULTIPLY', _math(tree, 'MULTIPLY', given["Strength"], opacity),
                      _math(tree, 'SUBTRACT', 1.0, given["Mask"]), clamp=True)
        tinted = _node(tree, 'ShaderNodeMix', {0: 1.0, 6: given["Dirt"], 7: given["Tint"]}, data_type='RGBA',
                       blend_type='MULTIPLY').outputs[2]
        mixed = _node(tree, 'ShaderNodeMix', {0: blend, 6: given["Base"], 7: tinted}, data_type='RGBA').outputs[2]
        tree.links.new(mixed, result["Color"])
        scale = _math(tree, 'ADD', 1.0, _math(tree, 'MULTIPLY', blend, _math(tree, 'SUBTRACT', given["Gloss Factor"], 1.0)))
        tree.links.new(scale, result["Specular Scale"])
    return _group("CryEngine Dirt Layer", [("Base", 'NodeSocketColor'), ("Dirt", 'NodeSocketColor'),
                                           ("Dirt Alpha", 'NodeSocketFloat'), ("Mask", 'NodeSocketFloat'),
                                           ("Tint", 'NodeSocketColor'), ("Strength", 'NodeSocketFloat'),
                                           ("Alpha Influence", 'NodeSocketFloat'), ("Gloss Factor", 'NodeSocketFloat')],
                  [("Color", 'NodeSocketColor'), ("Specular Scale", 'NodeSocketFloat')], build)


def blend_layer_group():
    """How much of an Illum blend layer shows: vertex alpha raised to Falloff, scaled by Factor;
    with Along Z only on surfaces facing up. An approximation of the engine's blend (its shader
    source isn't available), kept in one group so it can be tuned in one place."""
    def build(tree, given, result):
        up = _math(tree, 'MAXIMUM', _node(tree, 'ShaderNodeSeparateXYZ',
                                          {0: _node(tree, 'ShaderNodeNewGeometry').outputs['Normal']}).outputs['Z'])
        facing = _math(tree, 'ADD', 1.0, _math(tree, 'MULTIPLY', given["Along Z"], _math(tree, 'SUBTRACT', up, 1.0)))
        shown = _math(tree, 'POWER', _math(tree, 'MULTIPLY', given["Mask"], facing), given["Falloff"])
        tree.links.new(_math(tree, 'MULTIPLY', shown, given["Factor"], clamp=True), result["Factor"])
    return _group("CryEngine Blend Layer", [("Mask", 'NodeSocketFloat'), ("Along Z", 'NodeSocketFloat'),
                                            ("Factor", 'NodeSocketFloat'), ("Falloff", 'NodeSocketFloat')],
                  [("Factor", 'NodeSocketFloat')], build)


def masked_blend_layer_group():
    """How much of an Illum blend layer with a mask shows, as Crysis 3's and KCD2's shaders have it (shadeLib.cfi's
    GetLayerBlendingValue): (vertex alpha x Mask Map x (1 + |Factor|)) ^ Falloff, inverted by a negative Factor."""
    def build(tree, given, result):
        up = _math(tree, 'MAXIMUM', _node(tree, 'ShaderNodeSeparateXYZ',
                                          {0: _node(tree, 'ShaderNodeNewGeometry').outputs['Normal']}).outputs['Z'])
        facing = _math(tree, 'MULTIPLY_ADD', given["Along Z"], _math(tree, 'SUBTRACT', up, 1.0), 1.0)
        mask = _math(tree, 'MULTIPLY', _math(tree, 'MULTIPLY', given["Mask"], facing), given["Mask Map"])
        scaled = _math(tree, 'MULTIPLY', mask, _math(tree, 'ADD', _math(tree, 'ABSOLUTE', given["Factor"]), 1.0))
        shown = _math(tree, 'POWER', scaled, given["Falloff"], clamp=True)
        inverted = _math(tree, 'LESS_THAN', given["Factor"], 0.0)
        tree.links.new(_math(tree, 'ABSOLUTE', _math(tree, 'SUBTRACT', inverted, shown)), result["Factor"])
    return _group("CryEngine Masked Blend Layer", [("Mask", 'NodeSocketFloat'), ("Along Z", 'NodeSocketFloat'),
                                                   ("Factor", 'NodeSocketFloat'), ("Falloff", 'NodeSocketFloat'),
                                                   ("Mask Map", 'NodeSocketFloat')],
                  [("Factor", 'NodeSocketFloat')], build)


def build_glass(material, info, file_extension):
    """Thin cockpit glass: see-through, tinted by TintColor where the spec map's
    red (TINT_MAP) says, with sharp reflections on top and dirt from the diffuse
    alpha (DIRT_MAP). Alpha-blended, so it reads the same in Eevee and Cycles."""
    tree = material.node_tree
    tree.nodes.clear()
    textures, flags = info.textures, info.flags
    tint = info.tint + (1.0,)
    if "TINT_MAP" in flags and "Specular" in textures:
        mask = _image(tree, textures["Specular"], file_extension, 'Non-Color', (-900, 300))
        red = _node(tree, 'ShaderNodeSeparateColor', {0: mask.outputs['Color']}).outputs[0]
        tint = _node(tree, 'ShaderNodeMix', {0: red, 6: (1.0, 1.0, 1.0, 1.0), 7: tint}, data_type='RGBA').outputs[2]
    clear = _node(tree, 'ShaderNodeBsdfTransparent', {0: tint})
    reflection = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': (0.0, 0.0, 0.0, 1.0), 'Roughness': 0.05, 'IOR': 1.5})
    shader = _node(tree, 'ShaderNodeAddShader', {0: clear.outputs[0], 1: reflection.outputs[0]}).outputs[0]
    if "DIRT_MAP" in flags and "Diffuse" in textures:
        dirt_map = _image(tree, textures["Diffuse"], file_extension, 'sRGB', (-900, 0))
        dirt = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': dirt_map.outputs['Color'], 'Roughness': 0.6})
        shader = _node(tree, 'ShaderNodeMixShader', {0: dirt_map.outputs['Alpha'], 1: shader, 2: dirt.outputs[0]}).outputs[0]
    _node(tree, 'ShaderNodeOutputMaterial', {0: shader}, location=(600, 300))
    material.surface_render_method = 'BLENDED'
    material.use_transparent_shadow = True


# --- Star Citizen HardSurface ---------------------------------------------------

# What the vertex colours mean, read from the SC 4.6 Gladius rather than from documentation:
# red is cavity AO, and alpha (displayOpacity) is high along the edges where paint wears through
# to the Wear layer. Change these if a channel turns out to mean something else.
SC_AO_CHANNEL = 0
SC_WEAR_MASK = "displayOpacity"
SC_DEFAULT_F0 = (0.04, 0.04, 0.04, 1.0)  # Dielectric specular, linear
SC_DEFAULT_WEAR = 0.5


def _srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def tint(meshes, colour):
    """Give the meshes copies of their materials, named "<material> (<colour>)", whose base colour is
    multiplied by colour ("#RRGGBB", sRGB): a KCD2 hair colour. Copies, as other meshes share the .mtl."""
    linear = tuple(_srgb_to_linear(int(colour[i:i + 2], 16) / 255) for i in (1, 3, 5))
    for slot in (s for mesh in meshes for s in mesh.material_slots if s.material and s.material.use_nodes):
        name = f"{slot.material.name} ({colour})"
        copy = bpy.data.materials.get(name)
        if copy is None:
            copy = slot.material.copy()
            copy.name = name
            bsdf = next((n for n in copy.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
            if bsdf is not None:
                base = bsdf.inputs['Base Color']
                source = base.links[0].from_socket if base.is_linked else tuple(base.default_value)
                copy.node_tree.links.new(_node(copy.node_tree, 'ShaderNodeMix', {0: 1.0, 6: source, 7: linear + (1.0,)},
                                               data_type='RGBA', blend_type='MULTIPLY',
                                               location=(bsdf.location.x - 250, bsdf.location.y)).outputs[2], base)
        slot.material = copy


def sc_palette_group(name):
    """The node group "SC Palette <name>" shared by a ship's materials: the palette's entries
    A-C (Tint, Spec, Gloss), its Glass colour and Wear, how far paint wears through (0 clean).
    Neutral until set_sc_palette fills it; change its nodes to repaint every material."""
    outputs = [(f"{kind} {x}", 'NodeSocketFloat' if kind == "Gloss" else 'NodeSocketColor')
               for x in "ABC" for kind in ("Tint", "Spec", "Gloss")]
    outputs += [("Glass", 'NodeSocketColor'), ("Wear", 'NodeSocketFloat')]

    def build(tree, given, result):
        for socket_name, kind in outputs:
            if kind == 'NodeSocketColor':
                node = _node(tree, 'ShaderNodeRGB', name=socket_name, label=socket_name)
                node.outputs[0].default_value = SC_DEFAULT_F0 if socket_name.startswith("Spec") else (0.8, 0.8, 0.8, 1.0)
            else:
                node = _node(tree, 'ShaderNodeValue', name=socket_name, label=socket_name)
                node.outputs[0].default_value = SC_DEFAULT_WEAR if socket_name == "Wear" else 0.75
            tree.links.new(node.outputs[0], result[socket_name])
    return _group(f"SC Palette {name}", [], outputs, build)


def set_sc_palette(group, palette, wear=None):
    """Fill a palette group from a sc_entities.TintPalette (sRGB, turned linear here)."""
    nodes = group.nodes
    for x, entry in zip("ABC", palette.entries):
        nodes[f"Tint {x}"].outputs[0].default_value = tuple(map(_srgb_to_linear, entry.tint)) + (1.0,)
        nodes[f"Spec {x}"].outputs[0].default_value = tuple(map(_srgb_to_linear, entry.spec)) + (1.0,)
        nodes[f"Gloss {x}"].outputs[0].default_value = entry.gloss
    nodes["Glass"].outputs[0].default_value = tuple(map(_srgb_to_linear, palette.glass)) + (1.0,)
    if wear is not None:
        nodes["Wear"].outputs[0].default_value = wear


def sc_wear_group():
    """How much of the Wear layer shows: the wear mask, raised by Wear (0 clean, 1 worn through
    wherever the mask is), with the layers' heights breaking up the edge; none at all on a clean
    paint (the Carrack's masks are mostly 1, so its Wear 0 paints showed worn). An approximation of
    the engine's blend, kept in one group so it can be tuned in one place."""
    def build(tree, given, result):
        raised = _math(tree, 'ADD', _math(tree, 'ADD', given["Mask"], given["Wear"]), -1.0)
        height = _math(tree, 'MULTIPLY', _math(tree, 'SUBTRACT', given["Wear Height"], given["Base Height"]), 0.5)
        edge = _math(tree, 'MULTIPLY', _math(tree, 'ADD', raised, height), 8.0, clamp=True)
        worn = _math(tree, 'MULTIPLY', given["Wear"], 8.0, clamp=True)
        tree.links.new(_math(tree, 'MULTIPLY', edge, worn), result["Factor"])
    return _group("SC Wear Blend", [("Mask", 'NodeSocketFloat'), ("Wear", 'NodeSocketFloat'),
                                    ("Base Height", 'NodeSocketFloat'), ("Wear Height", 'NodeSocketFloat')],
                  [("Factor", 'NodeSocketFloat')], build)


def _sc_layer(tree, layer, uv, palette, file_extension, y):
    """A layer's colour, gloss, specular, normal map colour and height (sockets or constants)."""
    vector = uv if layer.tiling == 1 else _node(tree, 'ShaderNodeVectorMath', {0: uv, 'Scale': layer.tiling},
                                                    operation='SCALE').outputs[0]

    def image(slot, colorspace, x):
        file = layer.textures.get(slot)
        if not file:
            return None
        node = _image(tree, file, file_extension, colorspace, (x, y))
        tree.links.new(vector, node.inputs['Vector'])
        return node

    diffuse = image("TexSlot1", 'sRGB', -1400)
    # Without a diffuse map the layer's colour is its Diffuse: black for bare metals, whose look is their spec map.
    color = (_multiply(tree, diffuse.outputs['Color'], layer.tint, (-1100, y)) if diffuse
             else tuple(d * t for d, t in zip(layer.diffuse, layer.tint)) + (1.0,))
    entry = "ABC"[layer.palette_tint - 1] if palette and 1 <= layer.palette_tint <= 3 else None
    if entry:
        color = _node(tree, 'ShaderNodeMix', {0: 1.0, 6: color, 7: palette.outputs[f"Tint {entry}"]},
                      data_type='RGBA', blend_type='MULTIPLY').outputs[2]
    ddna = image("TexSlot2", 'Non-Color', -1400 + 300)
    gloss = ddna.outputs['Alpha'] if ddna else 0.5
    # Combining a split _ddna puts its gloss (the attached alpha) in a sibling _ddna_gloss file.
    gloss_file = os.path.splitext(layer.textures.get("TexSlot2", ""))[0] + "_gloss.dds"
    if ddna and os.path.isfile(utilities.get_filename(gloss_file, file_extension)):
        gloss_map = _image(tree, gloss_file, file_extension, 'Non-Color', (-1400 + 300, y - 300))
        tree.links.new(vector, gloss_map.inputs['Vector'])
        gloss = gloss_map.outputs['Color']
    gloss = _math(tree, 'MULTIPLY', gloss, layer.gloss_mult)
    if entry:
        gloss = _math(tree, 'MULTIPLY', gloss, palette.outputs[f"Gloss {entry}"])
    spec_map = image("TexSlot6", 'sRGB', -1400 + 600)
    spec = spec_map.outputs['Color'] if spec_map else palette.outputs[f"Spec {entry}"] if entry else SC_DEFAULT_F0
    blend = image("TexSlot8", 'Non-Color', -1400 + 900)
    height = _math(tree, 'MULTIPLY_ADD', blend.outputs['Color'], layer.height_scale, layer.height_bias) if blend else 0.5
    return {"color": color, "gloss": gloss, "spec": spec, "normal": ddna.outputs['Color'] if ddna else None,
            "height": height}


def _mix(tree, factor, a, b, data_type='RGBA'):
    if data_type == 'FLOAT':
        return _node(tree, 'ShaderNodeMix', {0: factor, 2: a, 3: b}, data_type='FLOAT').outputs[0]
    return _node(tree, 'ShaderNodeMix', {0: factor, 6: a, 7: b}, data_type='RGBA').outputs[2]


def build_glass_pbr(material, info, palette_name, file_extension):
    """Star Citizen's GlassPBR, thin: see-through, tinted by its Diffuse colour or, with
    USE_TINT_PALETTE, by the ship palette's Glass, with sharp reflections over its normal map.
    Its dirt and wear maps aren't drawn yet."""
    tree = material.node_tree
    tree.nodes.clear()
    clear = _node(tree, 'ShaderNodeBsdfTransparent', {0: info.diffuse + (1.0,)})
    if "USE_TINT_PALETTE" in info.flags and palette_name:
        palette = _node(tree, 'ShaderNodeGroup', node_tree=sc_palette_group(palette_name), location=(-600, 300))
        tree.links.new(palette.outputs["Glass"], clear.inputs['Color'])
    reflection = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': (0.0, 0.0, 0.0, 1.0), 'Roughness': 0.05, 'IOR': 1.5})
    if "TexSlot2" in info.textures:
        normal = _image(tree, info.textures["TexSlot2"], file_extension, 'Non-Color', (-900, -100))
        group = _node(tree, 'ShaderNodeGroup', {0: normal.outputs['Color']}, node_tree=normal_group(), location=(-250, -100))
        tree.links.new(group.outputs[0], reflection.inputs['Normal'])
    shader = _node(tree, 'ShaderNodeAddShader', {0: clear.outputs[0], 1: reflection.outputs[0]}).outputs[0]
    _node(tree, 'ShaderNodeOutputMaterial', {0: shader}, location=(600, 300))
    material.surface_render_method = 'BLENDED'
    material.use_transparent_shadow = True


def build_distance_clouds(material, info, params, file_extension):
    """DistanceClouds (sky domes, distant mountains): its image times Diffuse, unlit. The simple kind
    (it has an Opacity) fades by the image's alpha; the shaded one by its red, the clouds' height, and
    its shading, worked out from the sun, is left out."""
    tree = material.node_tree
    tree.nodes.clear()
    if "Diffuse" not in info.textures:
        return
    material.surface_render_method = 'BLENDED'
    image = _image(tree, info.textures["Diffuse"], file_extension, 'sRGB', (-600, 300))
    if "AlphaSaturation" in params:
        height = _node(tree, 'ShaderNodeSeparateColor', {0: image.outputs['Color']}, location=(-300, 100)).outputs[0]
        alpha = _math(tree, 'POWER', _math(tree, 'MULTIPLY', height, float(params.get("AlphaMultiplier", 1)), clamp=True),
                      float(params["AlphaSaturation"]))
        color = info.diffuse + (1.0,)
    else:
        alpha = _math(tree, 'MULTIPLY', image.outputs['Alpha'], float(params.get("Opacity", 1)))
        color = _multiply(tree, image.outputs['Color'], info.diffuse, (-300, 400))
    glow = _node(tree, 'ShaderNodeEmission', {'Color': color}, location=(0, 200)).outputs[0]
    clear = _node(tree, 'ShaderNodeBsdfTransparent', location=(0, 350)).outputs[0]
    mix = _node(tree, 'ShaderNodeMixShader', {0: alpha, 1: clear, 2: glow}, location=(250, 300))
    _node(tree, 'ShaderNodeOutputMaterial', {0: mix.outputs[0]}, location=(500, 300))


def build_mesh_decal(material, info, file_extension):
    """Star Citizen's MeshDecal: its diffuse map (TexSlot1) times Diffuse, blended over the hull
    by the map's alpha, with its normal map (TexSlot3). A decal whose map the game draws at run
    time ($RenderToTexture names, $TintPaletteDecal stencils) is left invisible."""
    tree = material.node_tree
    tree.nodes.clear()
    bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {'Alpha': 0.0}, location=(300, 300))
    _node(tree, 'ShaderNodeOutputMaterial', {0: bsdf.outputs[0]}, location=(600, 300))
    material.surface_render_method = 'BLENDED'
    material.use_transparent_shadow = True
    diffuse = info.textures.get("TexSlot1", "")
    if not diffuse or diffuse.startswith("$"):
        return
    image = _image(tree, diffuse, file_extension, 'sRGB', (-600, 400))
    tree.links.new(_multiply(tree, image.outputs['Color'], info.diffuse, (-250, 400)), bsdf.inputs['Base Color'])
    tree.links.new(image.outputs['Alpha'], bsdf.inputs['Alpha'])
    if "TexSlot3" in info.textures:
        normal = _image(tree, info.textures["TexSlot3"], file_extension, 'Non-Color', (-600, 0))
        group = _node(tree, 'ShaderNodeGroup', {0: normal.outputs['Color']}, node_tree=normal_group(), location=(-250, 0))
        tree.links.new(group.outputs[0], bsdf.inputs['Normal'])


def build_hard_surface(material, info, palette_name, file_extension):
    """A Principled material from a sc_materials.HardSurface: its Primary layer, with the Wear
    layer showing through where the vertex alpha's wear mask says, tinted by the ship's palette
    (the shared "SC Palette" group) and darkened by the vertex red's cavity AO."""
    tree = material.node_tree
    tree.nodes.clear()
    bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {'Metallic': 0.0}, location=(300, 300))
    _node(tree, 'ShaderNodeOutputMaterial', {0: bsdf.outputs[0]}, location=(600, 300))
    uv = _node(tree, 'ShaderNodeUVMap', uv_map="st", location=(-1900, 300)).outputs[0]
    palette = (_node(tree, 'ShaderNodeGroup', node_tree=sc_palette_group(palette_name), location=(-1900, -300))
               if palette_name else None)
    layers = [_sc_layer(tree, layer, uv, palette, file_extension, 600 - 1200 * i)
              for i, layer in enumerate(info.layers[:2])]  # Primary and Wear; Secondary isn't drawn yet
    if not layers:
        return
    result = layers[0]
    if len(layers) == 2:
        base, wear = layers
        mask = _node(tree, 'ShaderNodeAttribute', attribute_name=SC_WEAR_MASK).outputs['Fac']
        amount = palette.outputs["Wear"] if palette else SC_DEFAULT_WEAR
        factor = _node(tree, 'ShaderNodeGroup', {0: mask, 1: amount, 2: base["height"], 3: wear["height"]},
                       node_tree=sc_wear_group()).outputs[0]
        result = {"color": _mix(tree, factor, base["color"], wear["color"]),
                  "gloss": _mix(tree, factor, base["gloss"], wear["gloss"], 'FLOAT'),
                  "spec": _mix(tree, factor, base["spec"], wear["spec"]),
                  "normal": (_mix(tree, factor, base["normal"], wear["normal"])
                             if base["normal"] and wear["normal"] else base["normal"] or wear["normal"])}
    decals = info.textures.get("TexSlot9", "")
    if "DECALS" in info.flags and decals and not decals.startswith("$"):
        # An outfit's badges and labels (LayerBlend_V2), on a UV map the converter unpacks from its vertex colours
        decal = _image(tree, decals, file_extension, 'sRGB', (-1400, 1000))
        tree.links.new(_node(tree, 'ShaderNodeUVMap', uv_map="st_decal", location=(-1900, 1000)).outputs[0], decal.inputs['Vector'])
        result["color"] = _mix(tree, decal.outputs['Alpha'], result["color"], decal.outputs['Color'])
        result["spec"] = _mix(tree, decal.outputs['Alpha'], result["spec"], SC_DEFAULT_F0)
    color = result["color"]
    if "VERTCOLORS" in info.flags:
        vertex = _node(tree, 'ShaderNodeAttribute', attribute_name="displayColor").outputs['Color']
        ao = _node(tree, 'ShaderNodeSeparateColor', {0: vertex}).outputs[SC_AO_CHANNEL]
        color = _node(tree, 'ShaderNodeMix', {0: 1.0, 6: color, 7: _node(tree, 'ShaderNodeCombineColor', {0: ao, 1: ao, 2: ao}).outputs[0]},
                      data_type='RGBA', blend_type='MULTIPLY').outputs[2]
    if isinstance(color, tuple):
        bsdf.inputs['Base Color'].default_value = color
    else:
        tree.links.new(color, bsdf.inputs['Base Color'])
    specular = _node(tree, 'ShaderNodeGroup', {0: result["spec"], 1: result["gloss"]}, node_tree=specular_group())
    for output, target in (("IOR", "IOR"), ("Tint", "Specular Tint"), ("Roughness", "Roughness")):
        tree.links.new(specular.outputs[output], bsdf.inputs[target])
    if result["normal"]:
        normal = _node(tree, 'ShaderNodeGroup', {0: result["normal"]}, node_tree=normal_group())
        tree.links.new(normal.outputs[0], bsdf.inputs['Normal'])


# --- Star Citizen hair and eyes --------------------------------------------------
# The game ships no source for these shaders: what the maps and settings mean was read off the files.

HAIR_STOPS = 5  # Colours worked out along the strands' variation
HAIR_DEPTH = 3.5  # Unreal's is about 5.9: a plain surface doesn't pass light on from strand to strand. So that the game's blonde, red, brown and black look it
HAIR_SHINE = 0.05  # Cards lie flat where strands are round: more than this hides the hair's colour (judged by renders)


def melanin_colour(melanin, redness):
    """The linear colour of hair with that much pigment (0-1), redness of it the red kind: Unreal Engine's
    hair shader's maths, which Star Citizen's settings are named after."""
    amount = -math.log(max(1 - min(max(melanin, 0.0), 1.0), 0.0001))
    absorbed = (amount * ((1 - redness) * dark + redness * red)
                for dark, red in zip((0.506, 0.841, 1.653), (0.343, 0.733, 1.924)))
    return tuple(math.exp(-HAIR_DEPTH * math.sqrt(a)) for a in absorbed)


def is_sc_hair_or_eye(info):
    """Whether info is Star Citizen's hair or eye: other games' Hair and Eye name their maps otherwise."""
    return info.shader == "hairpbr" or info.shader in ("hair", "eye") and (
        "TexSlot1" in info.textures or any(f.startswith("EYE_") for f in info.flags))


def build_hair(material, info, params, file_extension):
    """Star Citizen's HairPBR and older Hair: strands or cards coloured by their melanin (a little
    different each, by the id map), caps (the scalp under them) and older hair by Diffuse, cut out by the
    opacity map. Left out: strand highlights along their direction map, dye that fades along the hair."""
    tree = material.node_tree
    tree.nodes.clear()
    number = lambda *names, default: next((float(params[n]) for n in names if n in params), default)
    bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {
        'Base Color': info.diffuse + (1.0,), 'Roughness': 1 - min(number("Smoothness", default=0.4), 0.8),
        'Specular IOR Level': HAIR_SHINE * min(number("SpecularMultiplier", default=0.5), 1.0)}, location=(300, 300))
    _node(tree, 'ShaderNodeOutputMaterial', {0: bsdf.outputs[0]}, location=(600, 300))
    file = info.textures.get("TexSlot1")
    image = _image(tree, file, file_extension, 'sRGB' if info.shader == "hair" else 'Non-Color', (-900, 0)) if file else None
    if image is not None:
        red = os.path.splitext(file)[0].lower().endswith("_opac")
        alpha = (_node(tree, 'ShaderNodeSeparateColor', {0: image.outputs['Color']}, location=(-600, 0)).outputs[0]
                 if red else image.outputs['Alpha'])
        if info.shader == "hair":
            tree.links.new(_multiply(tree, image.outputs['Color'], info.diffuse, (-250, 300)), bsdf.inputs['Base Color'])
            alpha = _math(tree, 'MULTIPLY', alpha, info.opacity * number("AlphaBlendMultiplier", default=1.0), clamp=True)
        tree.links.new(alpha, bsdf.inputs['Alpha'])
    if info.shader == "hair" or "HAIR_CAP" in info.flags:
        return
    base, redness = number("BaseMelanin", "MelaninBase", default=0.5), number("BaseMelaninRedness", "MelaninRedness", default=0.0)
    tint = _color(params.get("BaseTintColor") or params.get("TintColor", "1,1,1"))[:3]
    dye, dyed = _color(params.get("DyeColor", "1,1,1"))[:3], number("DyeAmount", default=0.0)

    def colour(melanin):
        return tuple((c * t) * (1 - dyed) + d * dyed for c, t, d in zip(melanin_colour(melanin, redness), tint, dye)) + (1.0,)

    bsdf.inputs['Base Color'].default_value = colour(base)
    if "TexSlot4" in info.textures:
        strand = _image(tree, info.textures["TexSlot4"], file_extension, 'Non-Color', (-900, 500))
        ramp = _node(tree, 'ShaderNodeValToRGB', {0: strand.outputs['Color']}, location=(-600, 500))
        stops = ramp.color_ramp.elements
        for i in range(1, HAIR_STOPS - 1):
            stops.new(i / (HAIR_STOPS - 1))
        for stop in stops:
            stop.color = colour(base + number("BaseMelaninVariation", default=0.0) * (stop.position - 0.5))
        tree.links.new(ramp.outputs[0], bsdf.inputs['Base Color'])


SKIN = "cryengine_skin"  # On a material: skin with a map


def build_skin(material, info, params, file_extension):
    """Star Citizen's HumanSkin_V2: its map, brought from its own average colour to the person's tone, with the
    decal map (face paint, tattoos) over it. Left out: the light under the skin, wrinkles, pores, and the
    character creator's makeup and blemishes."""
    tree = material.node_tree
    tree.nodes.clear()
    bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': info.diffuse + (1.0,)}, location=(300, 300))
    _node(tree, 'ShaderNodeOutputMaterial', {0: bsdf.outputs[0]}, location=(600, 300))
    textures = info.textures
    if "TexSlot1" not in textures:
        return
    tone = info.diffuse
    if "TONE_ADJUSTMENT" in info.flags:
        final, source = (_color(params.get(name, "1,1,1"))[:3] for name in ("FinalSkinTone", "SourceAverageColor"))
        tone = tuple(d * f / max(s, 0.001) for d, f, s in zip(tone, final, source))
    image = _image(tree, textures["TexSlot1"], file_extension, 'sRGB', (-900, 500))
    color = _multiply(tree, image.outputs['Color'], tone, (-500, 500))
    if "DECAL_MAP" in info.flags and "TexSlot9" in textures:
        decal = _image(tree, textures["TexSlot9"], file_extension, 'sRGB', (-900, 800))
        color = _mix(tree, decal.outputs['Alpha'], color, decal.outputs['Color'])
    tree.links.new(color, bsdf.inputs['Base Color'])
    shine = info.specular + (1.0,)
    if "TexSlot4" in textures:
        mask = _image(tree, textures["TexSlot4"], file_extension, 'Non-Color', (-900, 200))
        shine = _multiply(tree, mask.outputs['Color'], info.specular, (-500, 200))
    gloss_file = _gloss_file(textures.get("TexSlot2"))
    gloss = _image(tree, gloss_file, file_extension, 'Non-Color', (-900, -400)).outputs['Color'] if gloss_file else 0.5
    specular = _node(tree, 'ShaderNodeGroup', {0: shine, 1: gloss}, node_tree=specular_group())
    for output, target in (("IOR", "IOR"), ("Tint", "Specular Tint"), ("Roughness", "Roughness")):
        tree.links.new(specular.outputs[output], bsdf.inputs[target])
    if "TexSlot2" in textures:
        normal = _image(tree, textures["TexSlot2"], file_extension, 'Non-Color', (-900, -100))
        group = _node(tree, 'ShaderNodeGroup', {0: normal.outputs['Color']}, node_tree=normal_group())
        tree.links.new(group.outputs[0], bsdf.inputs['Normal'])


def build_eye(material, info, params, file_extension):
    """Star Citizen's Eye. The eyeball: its map, the iris (the map's alpha) tinted by IrisColor, under a clear
    cornea. Overlays: the lids' wet edge only reflects, and the shadow around the eye darkens by its
    map's alpha. Left out: refraction, the iris's depth and the pupil's size."""
    tree = material.node_tree
    tree.nodes.clear()
    output = _node(tree, 'ShaderNodeOutputMaterial', location=(600, 300))
    if "EYE_SPECULAR_OVERLAY" in info.flags:
        clear = _node(tree, 'ShaderNodeBsdfTransparent')
        wet = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': (0.0, 0.0, 0.0, 1.0), 'Roughness': 0.08, 'IOR': 1.376})
        tree.links.new(_node(tree, 'ShaderNodeAddShader', {0: clear.outputs[0], 1: wet.outputs[0]}).outputs[0], output.inputs[0])
    else:
        bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': info.diffuse + (1.0,), 'Roughness': 0.5}, location=(300, 300))
        tree.links.new(bsdf.outputs[0], output.inputs[0])
        image = (_image(tree, info.textures["TexSlot1"], file_extension, 'sRGB', (-900, 300))
                 if "TexSlot1" in info.textures else None)
        if "EYE_AO_OVERLAY" in info.flags:
            bsdf.inputs['Specular IOR Level'].default_value = 0.0
            if image is not None:
                tree.links.new(image.outputs['Alpha'], bsdf.inputs['Alpha'])
        else:
            if image is not None:
                white = _multiply(tree, image.outputs['Color'], info.diffuse, (-500, 400))
                iris = _multiply(tree, white, tuple(2 * c for c in _color(params.get("IrisColor", "0.5,0.5,0.5"))[:3]), (-250, 200))
                tree.links.new(_mix(tree, image.outputs['Alpha'], white, iris), bsdf.inputs['Base Color'])
            bsdf.inputs['Coat Weight'].default_value = 1.0
            bsdf.inputs['Coat Roughness'].default_value = 1 - float(params.get("CorneaSmoothness", 0.95))
            for slot, target in (("TexSlot2", 'Normal'), ("TexSlot3", 'Coat Normal')):
                if slot in info.textures:
                    normal = _image(tree, info.textures[slot], file_extension, 'Non-Color', (-900, -300 if slot == "TexSlot2" else -600))
                    group = _node(tree, 'ShaderNodeGroup', {0: normal.outputs['Color']}, node_tree=normal_group())
                    tree.links.new(group.outputs[0], bsdf.inputs[target])
            return
    material.surface_render_method = 'BLENDED'
    material.use_transparent_shadow = True


REBUILT_SHADERS = PBR_SHADERS | {"distanceclouds", "glass", "nodraw", "hardsurface", "glasspbr", "meshdecal", "layerblend_v2", "humanskin_v2"}


def _read_mtl(path):
    """A .mtl's root <Material>, or None if it can't be read."""
    try:
        mtl = CryXmlSerializer().read_file(path)
    except Exception as e:
        print(f"Can't read {path}: {e}")
        return None
    return mtl.getroot() if hasattr(mtl, "getroot") else mtl


def rebuild_usd_materials(usd_file, objects, file_extension):
    """Rebuild, in place and keeping their names, the objects' materials the
    converter (2.1.1+) tagged with their .mtl, for the shaders we handle. The
    rest keep the USD preview material. Each material is built once and marked
    with its .mtl, so repeated imports reuse it. Each mesh records its slots'
    .mtl sources as cryengine_slots."""
    sources = _usd_material_sources(usd_file)
    for obj in objects:
        if obj.type == 'MESH':
            obj["cryengine_slots"] = slot_sources_info([m.name if m else None for m in obj.data.materials], sources)
    mtls = {}
    for material in {slot.material for obj in objects for slot in obj.material_slots if slot.material}:
        source = sources.get(material.name)
        if source is None or material.get("cryengine_mtl"):
            continue
        if source.mtl not in mtls:
            mtls[source.mtl] = _load_mtl(source.mtl)
        material_xml = mtls[source.mtl] and find_submaterial(mtls[source.mtl], source.index, source.name)
        if material_xml is not None:
            _build_from_mtl(material, material_xml, source.mtl, file_extension)
    raise_cards(objects)
    lift_decals(objects)


def apply_mtl_override(usd_file, objects, override_mtl, file_extension):
    """Give the objects (a prefab brush with Material=) the override .mtl's
    materials, slot by slot, named <override stem>_mtl_<name> so the model's
    other copies keep their own. The replaced materials are kept (fake user)
    so either set can be chosen later. Slots the converter made up, because the model's
    own .mtl wasn't found (MWO's rivercity_blocks_nuclearplant_01), take the override's
    by index. False if the .mtl can't be read."""
    root = _load_mtl(override_mtl)
    if root is None:
        return False
    with open(usd_file, encoding="utf-8", errors="replace") as f:
        text = f.read()
    sources = {**placeholder_sources(text, override_mtl), **read_material_sources(text)}
    _assign_from_mtl(objects, sources, root, override_mtl, file_extension)
    return True


def apply_mtl_to_placeholders(usd_file, objects, mtl, file_extension):
    """Give the objects' slots that hold materials the converter made up, because their
    model's .mtl wasn't found, mtl's materials by index instead (Star Citizen items, whose
    DataForge record names the .mtl). False if mtl can't be read."""
    root = _load_mtl(mtl)
    if root is None:
        return False
    with open(usd_file, encoding="utf-8", errors="replace") as f:
        sources = placeholder_sources(f.read(), mtl)
    _assign_from_mtl(objects, sources, root, mtl, file_extension)
    return True


def _assign_from_mtl(objects, sources, root, mtl, file_extension):
    """Put the .mtl root's materials (built once, named <stem>_mtl_<name>) in the slots whose
    material sources says where in it to look; the replaced materials are kept (fake user).
    Those slots' cryengine_slots then name mtl (game-relative), for material sets."""
    game_mtl = _game_relative(mtl)
    subs = root.find("SubMaterials")
    order = list(subs) if subs is not None else []
    for obj in objects:
        slots = obj.data.materials
        targets = override_targets([sources.get(m.name) if m else None for m in slots], root, mtl)
        records = [dict(r) for r in obj.get("cryengine_slots", ())] + [{}] * len(slots)
        for i, target in enumerate(targets):
            if target is None:
                continue
            name, material_xml = target
            material = bpy.data.materials.get(name)
            if material is None:
                # The converter combined only the model's own .mtl's split textures, not these
                files = {os.path.normpath(utilities.get_filename(t, file_extension))
                         for t in read_material(material_xml, mtl).textures.values()}
                if any(unsplitter.needs_fixing(f) for f in files):
                    _fix_textures(files, unsplitter_command())
                material = bpy.data.materials.new(name)
                if not _build_from_mtl(material, material_xml, mtl, file_extension):
                    bpy.data.materials.remove(material)
                    continue
            if slots[i] is not None:
                slots[i].use_fake_user = True  # Keep the model's own material to switch back to
            slots[i] = material
            records[i] = {"mtl": game_mtl, "index": order.index(material_xml) if material_xml in order else -1,
                          "name": material_xml.get("Name") or ""}
        obj["cryengine_slots"] = records[:len(slots)]


def _game_relative(mtl):
    """mtl relative to the game folder with forward slashes, if it's an absolute path under it."""
    if os.path.isabs(mtl) and constants.basedir:
        relative = os.path.relpath(mtl, constants.basedir)
        if not relative.startswith(".."):
            return relative.replace("\\", "/")
    return mtl.replace("\\", "/")


def _usd_material_sources(usd_file):
    with open(usd_file, encoding="utf-8", errors="replace") as f:
        return read_material_sources(f.read())


def _load_mtl(mtl):
    """A cryengine:mtl / Material= path's root <Material>, or None."""
    path = material_source_file(mtl, constants.basedir)
    return _read_mtl(path) if path and os.path.isfile(path) else None


def tile(tree, tiling):
    """Repeat a material's maps as its Tiling says, the layers with a repeat of their own within it."""
    (u, v), (du, dv), top_down = tiling
    layers = [link for link in tree.links if link.from_node.type == 'TEX_COORD']
    source = (_node(tree, 'ShaderNodeNewGeometry', location=(-1700, 300)).outputs['Position'] if top_down
              else _node(tree, 'ShaderNodeTexCoord', location=(-1700, 300)).outputs['UV'])
    # The game's v runs down where Blender's runs up; from above it is -y
    mapping = _node(tree, 'ShaderNodeMapping', {'Vector': source, 'Scale': (u, v, 0.0 if top_down else 1.0),
                                                'Location': (du, 1.0 - dv - (0.0 if top_down else v), 0.0)}, location=(-1500, 300)).outputs[0]
    for target in [link.to_socket for link in layers] + [n.inputs['Vector'] for n in tree.nodes if n.type == 'TEX_IMAGE' and not n.inputs['Vector'].is_linked]:
        tree.links.new(mapping, target)


CARD = "cryengine_card"  # On a far tree's material: how far its corners can go, in metres
CARD_DEFORM = "15"       # VertexDeform's Type
FAR_TREES = "EngineAssets/Textures/BillboardAtlas/Diffuse/uberlods_facing_1_diff.tif"  # Seen from one of 8 sides


def _card_size(material_xml, info, file_extension):
    """A KCD2 far tree material's card size, or None: also without the atlas of their pictures (Engine.pak's)."""
    deform = material_xml.find("VertexDeform")
    if "BILLBOARD_ATLAS" not in info.flags or deform is None or deform.get("Type") != CARD_DEFORM:
        return None
    return float(deform.get("DividerX", 0)) if os.path.isfile(utilities.get_filename(FAR_TREES, file_extension)) else None


def raise_cards(objects):
    """Stand up KCD2's far trees: cards kept as a point each, their vertex colours saying how far each corner goes along
    the camera's right and up (WHBillboardQuads.cfi). Ours can't turn to the camera, so each is two, crossed."""
    import bmesh  # Here, as the tests without Blender have none
    from mathutils import Vector
    for mesh in {o.data for o in objects if o.type == 'MESH'}:
        sizes = {i: m[CARD] for i, m in enumerate(mesh.materials) if m is not None and CARD in m}
        if not sizes or not {"displayColor", BLEND_MASK} <= set(mesh.attributes.keys()):
            continue
        shape = bmesh.new()
        shape.from_mesh(mesh)
        color, alpha = shape.verts.layers.float_color["displayColor"], shape.verts.layers.float[BLEND_MASK]
        faces = [f for f in shape.faces if f.material_index in sizes]
        reach = {v: sizes[f.material_index] for f in faces for v in f.verts}
        copies = bmesh.ops.duplicate(shape, geom=faces)["vert_map"]
        for vertex, size in reach.items():
            (red, green, blue, _), high = vertex[color], vertex[alpha]  # Two bytes a number
            right, up = (((coarse * 256 + fine) / 257 * 2 - 1) * size for coarse, fine in ((green, red), (high, blue)))
            vertex.co += Vector((right, 0, up))
            copies[vertex].co += Vector((0, right, up))
        shape.to_mesh(mesh)
        shape.free()
        if "custom_normal" in mesh.attributes:  # From before they stood up
            mesh.attributes.remove(mesh.attributes["custom_normal"])


DECAL_SURFACE = "cryengine_decal_surface"  # On a material: a decal of the model's own. On a mesh: its slots already lifted
DECAL_LIFT = 0.001  # Metres, as the engine's r_ZFightingExtrude


def lift_decals(objects):
    """Push the models' own decals out along their normals, as the game does when it draws them (ModificatorVT.cfi):
    they lie exactly on the surface under them, which would show through in places."""
    from mathutils import Vector
    for mesh in {o.data for o in objects if o.type == 'MESH'}:
        lifted = list(mesh.get(DECAL_SURFACE, ()))
        slots = {i for i, m in enumerate(mesh.materials) if m is not None and DECAL_SURFACE in m} - set(lifted)
        if not slots:
            continue
        ways = {}
        for face in mesh.polygons:
            if face.material_index in slots:
                for corner in face.loop_indices:
                    vertex = mesh.loops[corner].vertex_index
                    ways[vertex] = ways.get(vertex, Vector()) + mesh.corner_normals[corner].vector
        for vertex, way in ways.items():
            mesh.vertices[vertex].co += way.normalized() * DECAL_LIFT
        mesh[DECAL_SURFACE] = lifted + sorted(slots)


def _build_from_mtl(material, material_xml, mtl, file_extension, paint_name=None, palette_name=None):
    """Rebuild a material from its .mtl <Material> and mark it with the .mtl.
    False, leaving it alone, if its shader isn't one we handle. A painted (mech)
    material uses the paint group paint_name, else the one named after the .mtl's mech;
    a Star Citizen one the palette palette_name, else its .mtl's DefaultPalette."""
    info = read_material(material_xml, mtl)
    shader = "nodraw" if is_hidden_material(material_xml) else info.shader
    if shader not in REBUILT_SHADERS and not is_sc_hair_or_eye(info):
        return False
    card = _card_size(material_xml, info, file_extension)
    if card:
        info = info._replace(textures={**info.textures, "Diffuse": FAR_TREES})
        material[CARD] = card
    params = material_xml.find("PublicParams")
    params = params.attrib if params is not None else {}
    material.use_nodes = True
    material.surface_render_method = 'DITHERED'  # The USD import blends cut-outs, and what's behind shows through
    if shader == "nodraw":
        create_nodraw_shader_material(material_xml, material, file_extension)
    elif shader == "glass":
        build_glass(material, info, file_extension)
    elif shader == "distanceclouds":
        build_distance_clouds(material, info, params, file_extension)
    elif shader in ("hairpbr", "hair"):
        build_hair(material, info, params, file_extension)
    elif shader == "humanskin_v2":
        material[SKIN] = "TexSlot1" in info.textures
        build_skin(material, info, params, file_extension)
    elif shader == "eye":
        build_eye(material, info, params, file_extension)
    elif shader == "meshdecal":
        build_mesh_decal(material, info, file_extension)
    elif shader in ("hardsurface", "glasspbr", "layerblend_v2"):
        root = _load_mtl(mtl)
        palette = palette_name or (sc_materials.default_palette(root) if root is not None else "")
        if shader == "glasspbr":
            build_glass_pbr(material, info, palette, file_extension)
        else:
            surface = sc_materials.read_hard_surface(material_xml, _load_mtl)
            if shader == "layerblend_v2":
                # Its 4 base and 4 wear layers are picked by blend and wear maps: only the first is drawn yet.
                surface = dataclasses.replace(surface, layers=surface.layers[:1])
            build_hard_surface(material, surface, palette, file_extension)
    else:
        paint = (paint_group(paint_name or f"{mech_name(mtl)} Paint", info.skin_colors)
                 if "CUSTOMIZEDSKIN" in info.flags else None)
        build_material(material, info, file_extension, paint)
    if info.tiling is not None:
        tile(material.node_tree, info.tiling)
    material["cryengine_mtl"] = mtl
    if shader == "meshdecal" or info.shader == "illum" and "DECAL" in info.flags:
        material[DECAL_SURFACE] = True
    return True


NEUTRAL = (0.5, 0.5, 0.5, 1.0)  # A clothing region no feature covers; also the macro maps' "no change"
ATLAS_MAPS = (("Diffuse", 'sRGB'), ("Specular", 'sRGB'), ("Normal", 'Non-Color'))
# Stands in for an atlas layer's smoothness map when it has none (DDS-Unsplitter before 1.3.0 drops
# the gloss attached to each atlas _ddna); judged by renders.
ATLAS_SMOOTHNESS = 0.5


def build_clothing(material, info, clothing, regions, basedir, file_extension):
    """A KCD2 clothing-system material (WHMaterialAtlas.cfi): each region (regions: {number: Tint}) is
    an atlas material, tiled and recoloured, overlaid by the piece's own maps (info: its MaterialInfo;
    clothing: its ClothingMtl). Grime, scratches and blood (runtime wear) are left out."""
    tree = material.node_tree
    tree.nodes.clear()
    bsdf = _node(tree, 'ShaderNodeBsdfPrincipled', {'Metallic': 0.0}, location=(900, 300))
    _node(tree, 'ShaderNodeOutputMaterial', {0: bsdf.outputs[0]}, location=(1200, 300))
    uv = _node(tree, 'ShaderNodeTexCoord', location=(-2400, 0)).outputs['UV']
    number = _clothing_region(tree, info, file_extension)
    albedo, specular, normal, smoothness, alpha = NEUTRAL, (0.04, 0.04, 0.04, 1.0), (0.5, 0.5, 1.0, 1.0), 0.5, 1.0
    for row, (region, tint) in enumerate(sorted(regions.items())):
        y = -row * 700
        mapped = _node(tree, 'ShaderNodeMapping', {'Vector': uv, 'Location': tint.offset + (0.0,),
                                                   'Rotation': (0.0, 0.0, math.radians(tint.rotate)),
                                                   'Scale': tint.tile + (1.0,)}, location=(-2100, y)).outputs[0]
        maps, cut = {}, 1.0
        for i, (kind, colorspace) in enumerate(ATLAS_MAPS):
            file = clothing_materials.atlas_file(basedir, kind, tint.texture_id)
            if file is not None:
                image = _image(tree, file, ".dds", colorspace, (-1800, y - i * 250))
                tree.links.new(mapped, image.inputs['Vector'])
                maps[kind] = image.outputs['Color']
                if kind == "Diffuse" and 0 < tint.alpha_test < 1:  # A cut-out: spur rowels, chainmail edges
                    cut = _math(tree, 'GREATER_THAN', image.outputs['Alpha'], tint.alpha_test)
        colour = _hsv(tree, maps["Diffuse"], (tint.hue, tint.saturation, tint.brightness), (-1500, y)) if "Diffuse" in maps else tint_colour(tint)
        spec = _multiply(tree, maps["Specular"], tint.specular, (-1500, y - 250)) if "Specular" in maps else tint.specular + (1.0,)
        mask = _math(tree, 'COMPARE', number, float(region), 0.5)
        if tint.alpha_test >= 1 or cut != 1.0:  # 1 or more hides the feature (NoDraw: spurs a boot doesn't wear)
            alpha = _mix(tree, mask, alpha, 0.0 if tint.alpha_test >= 1 else cut, 'FLOAT')
        albedo = _mix(tree, mask, albedo, colour)
        specular = _mix(tree, mask, specular, spec)
        gloss = clothing_materials.atlas_gloss(basedir, tint.texture_id)
        if gloss is not None:
            image = _image(tree, gloss, ".dds", 'Non-Color', (-1800, y - 750))
            tree.links.new(mapped, image.inputs['Vector'])
            smooth = _math(tree, 'MULTIPLY', image.outputs['Color'], tint.smoothness)
        else:
            smooth = tint.smoothness * ATLAS_SMOOTHNESS
        smoothness = _mix(tree, mask, smoothness, smooth, 'FLOAT')
        normal = _mix(tree, mask, normal, maps.get("Normal", (0.5, 0.5, 1.0, 1.0)))
    textures = info.textures
    if "Diffuse" in textures:  # The piece's own diffuse shades the atlas: micro + micro * (2 macro - 1) * scale
        macro = _image(tree, textures["Diffuse"], file_extension, 'sRGB', (-600, 700)).outputs['Color']
        overlay = _node(tree, 'ShaderNodeVectorMath', {0: macro, 1: (2.0,) * 3, 2: (-1.0,) * 3}, operation='MULTIPLY_ADD').outputs[0]
        overlay = _node(tree, 'ShaderNodeVectorMath', {0: overlay, 'Scale': clothing.diffuse_scale}, operation='SCALE').outputs[0]
        shade = _node(tree, 'ShaderNodeVectorMath', {0: overlay, 1: (1.0,) * 3}, operation='ADD').outputs[0]
        albedo = _node(tree, 'ShaderNodeVectorMath', {0: albedo, 1: shade}, operation='MULTIPLY').outputs[0]
    _link_or_set(tree, albedo, bsdf.inputs['Base Color'])
    _link_or_set(tree, alpha, bsdf.inputs['Alpha'])
    gloss = _gloss_file(textures.get("Bumpmap"))
    if gloss:  # The piece's gloss shades the atlas's: micro + micro * (2 macro - 1) * scale
        macro = _image(tree, gloss, ".dds", 'Non-Color', (-600, 0)).outputs['Color']
        shade = _math(tree, 'MULTIPLY_ADD', _math(tree, 'MULTIPLY_ADD', macro, 2.0, -1.0), clothing.gloss_scale, 1.0)
        smoothness = _math(tree, 'MULTIPLY', smoothness, shade, clamp=True)
    group = _node(tree, 'ShaderNodeGroup', {0: specular, 1: smoothness}, node_tree=specular_group(), location=(500, 200))
    for output, target in (("IOR", "IOR"), ("Tint", "Specular Tint"), ("Roughness", "Roughness")):
        tree.links.new(group.outputs[output], bsdf.inputs[target])
    if "Bumpmap" in textures:  # Tangent space: macro.xy * MacroBumpScale + micro.xy
        macro = _image(tree, textures["Bumpmap"], file_extension, 'Non-Color', (-600, -300)).outputs['Color']
        bump = clothing.bump_scale
        normal = _node(tree, 'ShaderNodeVectorMath', {0: _node(tree, 'ShaderNodeVectorMath', {0: macro, 1: (bump,) * 3,
                       2: (0.5 - 0.5 * bump,) * 3}, operation='MULTIPLY_ADD').outputs[0], 1: normal}, operation='ADD').outputs[0]
        normal = _node(tree, 'ShaderNodeVectorMath', {0: normal, 1: (0.5,) * 3}, operation='SUBTRACT').outputs[0]
    if isinstance(normal, bpy.types.NodeSocket):
        tree.links.new(_node(tree, 'ShaderNodeGroup', {0: normal}, node_tree=normal_group(), location=(500, -200)).outputs[0],
                       bsdf.inputs['Normal'])


def dress(meshes, clothing_name, features, tints, basedir, unsplitter_command, report):
    """Give a worn KCD2 piece's clothing-system slots its look: features {name: wardrobe.Feature} pick
    each region's ClothingMaterial from tints {name: Tint}. Materials are named <material> (<piece>),
    built once. Textures Blender can't read (split, SNORM) go through DDS-Unsplitter first."""
    unknown, unreadable = set(), set()
    for mesh in meshes:
        records = list(mesh.get("cryengine_slots", ()))
        for i, slot in enumerate(mesh.data.materials):
            record = dict(records[i]) if i < len(records) else {}
            mtl = record.get("mtl") or (slot.get("cryengine_mtl") if slot else None)
            root = _load_mtl(mtl) if mtl else None
            if root is None:
                continue
            subs = root.find("SubMaterials")
            xml = next((s for s in subs if s.get("Name") == record.get("name")), root) if subs is not None else root
            clothing = clothing_materials.clothing_mtl(xml)
            if clothing is None:
                continue
            regions = {}
            for number, name in clothing.slots.items():
                feature = features.get(name)
                if feature is not None and feature.material in tints:
                    regions[number] = clothing_materials.for_feature(tints[feature.material], feature)
                else:
                    unknown.add(name)
            name = f"{slot.name} ({clothing_name})"
            material = bpy.data.materials.get(name)
            if material is None:
                info = read_material(xml, mtl)
                unreadable |= _fix_textures(_clothing_textures(info, regions, basedir), unsplitter_command)
                material = bpy.data.materials.new(name)
                material.use_nodes = True
                build_clothing(material, info, clothing, regions, basedir, ".dds")
                material["cryengine_mtl"] = mtl
            slot.use_fake_user = True
            mesh.data.materials[i] = material
    if unknown:
        report.add_warning(f"{clothing_name}: no material for its features {', '.join(sorted(unknown))}; they're grey")
    if unreadable:
        report.add_warning(f"{clothing_name}: {len(unreadable)} textures Blender can't read (split or SNORM); install "
                           f"DDS-Unsplitter 1.3.0 or newer ({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")


def _clothing_textures(info, regions, basedir):
    """The .dds files a clothing material reads: the piece's own and its regions' atlas maps."""
    files = [utilities.get_filename(t, ".dds") for t in info.textures.values()]
    files += [os.path.join(basedir, f) for tint in regions.values() for kind, _ in ATLAS_MAPS
              if (f := clothing_materials.atlas_file(basedir, kind, tint.texture_id))]
    return {os.path.normpath(f) for f in files}


def unsplitter_command():
    """[DDS-Unsplitter] from the add-on's preference, the converter's folder or PATH, or None."""
    addon = bpy.context.preferences.addons.get(__package__)
    preferred, converter_path = (addon.preferences.unsplitter_path, addon.preferences.converter_path) if addon else ("", "")
    found = unsplitter.find(preferred, converter.find_converter(converter_path))
    return [found] if found else None


def _fix_textures(files, command):
    """Run DDS-Unsplitter (command) on the files that need it; returns those still unreadable."""
    todo = [f for f in sorted(files) if unsplitter.needs_fixing(f)]
    if not todo:
        return set()
    return set(unsplitter.run(command, todo)) if command else set(todo)


def _gloss_file(bumpmap):
    """A combined _ddna's gloss, which the converter and DDS-Unsplitter write beside it as _ddna_gloss.dds."""
    if not bumpmap:
        return None
    gloss = os.path.splitext(bumpmap)[0] + "_gloss.dds"
    return gloss if os.path.isfile(utilities.get_filename(gloss, ".dds")) else None


def _clothing_region(tree, info, file_extension):
    """Each pixel's region number: the vertex colour's blue (its low 5 bits) when below FEATURE_COUNT,
    else the _id map's colour (each channel 0, 1/2 or 1: r + 3g + 9b)."""
    blue = _node(tree, 'ShaderNodeSeparateColor', {0: _node(tree, 'ShaderNodeAttribute', attribute_name="displayColor",
                 location=(-2700, 600)).outputs['Color']}).outputs[2]
    vertex = _math(tree, 'FLOORED_MODULO', _math(tree, 'ROUND', _math(tree, 'MULTIPLY', blue, 255.0)), 32.0)
    if "Detail" not in info.textures:
        return vertex
    image = _image(tree, info.textures["Detail"], file_extension, 'Non-Color', (-2700, 300))
    image.interpolation = 'Closest'  # Region colours mustn't blend at their borders
    rgb = _node(tree, 'ShaderNodeSeparateColor', {0: image.outputs['Color']}).outputs
    level = lambda c: _math(tree, 'ROUND', _math(tree, 'MULTIPLY', c, 2.0))
    mapped = _math(tree, 'MULTIPLY_ADD', level(rgb[2]), 9.0, _math(tree, 'MULTIPLY_ADD', level(rgb[1]), 3.0, level(rgb[0])))
    use_map = _math(tree, 'GREATER_THAN', vertex, clothing_materials.FEATURE_COUNT - 0.5)
    return _math(tree, 'ADD', vertex, _math(tree, 'MULTIPLY', use_map, _math(tree, 'SUBTRACT', mapped, vertex)))


def _hsv(tree, colour, tint, location):
    """The colour through the game's TransformHSV matrix (tint: hue, saturation, brightness), clamped as it does."""
    channels = [_math(tree, 'ADD', _node(tree, 'ShaderNodeVectorMath', {0: colour, 1: row}, operation='DOT_PRODUCT').outputs['Value'],
                      0.0, clamp=True) for row in clothing_materials.hsv_matrix(*tint)]
    return _node(tree, 'ShaderNodeCombineColor', {0: channels[0], 1: channels[1], 2: channels[2]}, location=location).outputs[0]


def tint_colour(tint):
    """A region's colour when its atlas texture is missing: mid grey through its HSV matrix."""
    rows = clothing_materials.hsv_matrix(tint.hue, tint.saturation, tint.brightness)
    return tuple(min(max(sum(r * 0.5 for r in row), 0.0), 1.0) for row in rows) + (1.0,)


def _mix(tree, factor, a, b, data_type='RGBA'):
    """b where factor is 1, else a; values or sockets."""
    first, second = (6, 7) if data_type == 'RGBA' else (2, 3)
    return _node(tree, 'ShaderNodeMix', {0: factor, first: a, second: b}, data_type=data_type).outputs[2 if data_type == 'RGBA' else 0]


def _link_or_set(tree, value, socket):
    if isinstance(value, bpy.types.NodeSocket):
        tree.links.new(value, socket)
    else:
        socket.default_value = value


def flipbook_image(frames, gfx):
    """One packed image holding a UI movie's frames in a near-square grid, left
    to right from the top, or None if they aren't same-size frames. Built once
    per movie; its custom properties say how to play it."""
    name = os.path.splitext(os.path.basename(gfx))[0] + " Flipbook"
    atlas = bpy.data.images.get(name)
    if atlas is not None:
        return atlas
    images = [bpy.data.images.load(f, check_existing=True) for f in frames]
    if not utilities.is_flipbook([tuple(i.size) for i in images]):
        return None
    import numpy
    width, height = images[0].size
    columns, rows = utilities.flipbook_grid(len(images))
    grid = numpy.zeros((rows * height, columns * width, 4), dtype=numpy.float32)
    for k, image in enumerate(images):
        pixels = numpy.empty(width * height * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        y = (rows - 1 - k // columns) * height  # Blender's pixel rows run bottom-up
        grid[y:y + height, (k % columns) * width:(k % columns + 1) * width] = pixels.reshape(height, width, 4)
    atlas = bpy.data.images.new(name, columns * width, rows * height, alpha=True)
    atlas.pixels.foreach_set(grid.ravel())
    atlas.pack()
    with open(gfx, "rb") as f:
        rate = utilities.gfx_frame_rate(f.read(64)) or 15.0
    atlas["cryengine_flipbook"] = (len(images), columns, rows, rate)
    return atlas


def _flipbook_uv(tree, atlas):
    """UVs that show the atlas frame for the scene's current time, at the movie's
    own frame rate: a driver turns the frame into seconds, nodes do the rest."""
    count, columns, rows, rate = atlas["cryengine_flipbook"]
    seconds = _node(tree, 'ShaderNodeValue', label="Seconds", location=(-1500, 800))
    driver = seconds.outputs[0].driver_add("default_value").driver
    driver.type = 'SCRIPTED'
    fps = driver.variables.new()
    fps.name = "fps"
    fps.targets[0].id_type = 'SCENE'
    fps.targets[0].id = bpy.context.scene
    fps.targets[0].data_path = "render.fps"
    driver.expression = "frame / fps"
    index = _math(tree, 'FLOORED_MODULO', _math(tree, 'FLOOR', _math(tree, 'MULTIPLY', seconds.outputs[0], rate)), count)
    column = _math(tree, 'FLOORED_MODULO', index, columns)
    row = _math(tree, 'SUBTRACT', rows - 1, _math(tree, 'FLOOR', _math(tree, 'DIVIDE', index, columns)))
    offset = _node(tree, 'ShaderNodeCombineXYZ', {0: column, 1: row}).outputs[0]
    uv = _node(tree, 'ShaderNodeTexCoord').outputs['UV']
    moved = _node(tree, 'ShaderNodeVectorMath', {0: uv, 1: offset}, operation='ADD').outputs[0]
    return _node(tree, 'ShaderNodeVectorMath', {0: moved, 1: (columns, rows, 1.0)}, operation='DIVIDE').outputs[0]


def _screen_image(tree, texture, file_extension):
    """A cockpit screen's image: its UI movie as a flipbook when it is one,
    otherwise the movie's first bitmap."""
    frames, gfx = utilities.ui_texture_frames(texture)
    atlas = flipbook_image(frames, gfx) if len(frames) > 1 else None
    if atlas is None:
        return _image(tree, texture, file_extension, 'sRGB', (-900, 600))
    node = _node(tree, 'ShaderNodeTexImage', {'Vector': _flipbook_uv(tree, atlas)}, location=(-900, 600))
    node.image = atlas
    return node


def load_texture(path):
    """A texture image. Its alpha is data (gloss, glow, a cut-out), so it's channel packed: Blender's
    default premultiplies it into the colour, and a diffuse whose alpha is 0 (the old Marauder's) went black."""
    image = bpy.data.images.load(path, check_existing=True)
    image.alpha_mode = 'CHANNEL_PACKED'
    return image


def create_image_texture_node(tree_nodes, file, file_extension):
    texturefile = utilities.get_filename(file, file_extension)
    if not os.path.isfile(texturefile) and os.path.isfile(texturefile + ".0") and not os.path.isfile(texturefile + ".1"):
        texturefile += ".0"  # A split texture small enough for its first piece to hold it all (Crysis 3's defaults)
    texture_image = load_texture(texturefile if os.path.isfile(texturefile) else default_texture_file)
    texture_node = tree_nodes.nodes.new('ShaderNodeTexImage')
    texture_node.image = texture_image
    return texture_node

def remove_unlinked_materials():
    for material in bpy.data.materials:
        if material.users == 0:
            bpy.data.materials.remove(material)
