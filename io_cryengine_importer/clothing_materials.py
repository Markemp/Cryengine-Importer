"""KCD2's clothing system (%CLOTHING_SYSTEM% .mtls): each region of a clothing piece, numbered by its
_id map or vertex colour and named by the .mtl's FeatureSlots, takes the material its piece gives
that feature (Libs/Tables/Character/ClothingMaterial.xml): one of 128 'material atlas' textures
(EngineAssets/Textures/MaterialAtlas), tiled and recoloured by hue/saturation/brightness. The maths
is the game's shader (WHMaterialAtlas.cfi). Pure Python."""

import math
import os
import xml.etree.ElementTree as ElementTree
from collections import namedtuple

MATERIALS = "Libs/Tables/Character/ClothingMaterial.xml"
ATLAS = "EngineAssets/Textures/MaterialAtlas"
FEATURE_COUNT = 27  # Region numbers below it in vertex colour; the _id map's 27 colours otherwise
DEFAULT_SMOOTHNESS = 0.5  # Assumed: no material at the root sets one
DEFAULT_SPECULAR = (0.04, 0.04, 0.04)  # Assumed: a dielectric's reflectance, linear

# A region's look: atlas layer, hue shift (degrees), saturation and brightness multipliers, specular
# (linear RGB), smoothness 0-1, tiling (u, v), UV rotation (degrees) and offset (u, v)
# alpha_test (WHMaterialAtlas.cfi): 1 or more hides the feature; below, its atlas diffuse's alpha is clipped there
Tint = namedtuple("Tint", "texture_id hue saturation brightness specular smoothness tile rotate offset alpha_test",
                  defaults=(0.0,))
ClothingMtl = namedtuple("ClothingMtl", "slots diffuse_scale bump_scale gloss_scale")  # slots: {region number: feature}


def tints(text):
    """ClothingMaterial.xml's text as {name: Tint}; a material takes what it doesn't set from its parents."""
    found = {}

    def visit(element, inherited):
        for child in element.iterfind("Material"):
            attributes = dict(inherited, **child.attrib)
            found[child.get("Name")] = _tint(attributes)
            visit(child, attributes)

    root = ElementTree.fromstring(text.lstrip("\ufeff").encode("utf-8"))
    for materials in root.iter("ClothingMaterials"):
        visit(materials, {})
    return found


def _tint(a):
    number = lambda key, default: float(a.get(key, default))
    specular = _linear_hex(a["Specular"]) if "Specular" in a else DEFAULT_SPECULAR
    return Tint(int(a.get("TextureId", 0)), number("Hue", 0), number("Saturation", 1), number("Brightness", 1),
                specular, number("Smoothness", DEFAULT_SMOOTHNESS * 255) / 255,
                (number("TileU", 1), number("TileV", 1)), number("RotateUV", 0),
                (number("OffsetU", 0), number("OffsetV", 0)), number("AlphaTest", 0) / 100)  # NoDraw's 200 hides


def _linear_hex(value):
    """'#565656' (sRGB) as linear RGB."""
    channels = [int(value.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)


def for_feature(tint, feature):
    """The tint as a piece's feature (wardrobe.Feature) uses it: its tiling multiplies the material's,
    its offset and rotation add to them."""
    return tint._replace(tile=(tint.tile[0] * feature.tile[0], tint.tile[1] * feature.tile[1]),
                         offset=(tint.offset[0] + feature.offset[0], tint.offset[1] + feature.offset[1]),
                         rotate=tint.rotate + feature.rotate)


def hsv_matrix(hue, saturation, brightness):
    """The 3×3 matrix (rows) the game's TransformHSV applies to an atlas colour."""
    v = brightness
    u, w = v * saturation * math.cos(math.radians(hue)), v * saturation * math.sin(math.radians(hue))
    return ((.299 * v + .701 * u + .168 * w, .587 * v - .587 * u + .330 * w, .114 * v - .114 * u - .497 * w),
            (.299 * v - .299 * u - .328 * w, .587 * v + .413 * u + .035 * w, .114 * v - .114 * u + .292 * w),
            (.299 * v - .3 * u + 1.25 * w, .587 * v - .588 * u - 1.05 * w, .114 * v + .886 * u - .203 * w))


def clothing_mtl(material):
    """A clothing-system <Material>'s (text or element) region names and macro scales, or None for any other."""
    root = ElementTree.fromstring(material.encode("utf-8")) if isinstance(material, str) else material
    if "%CLOTHING_SYSTEM" not in root.get("StringGenMask", ""):
        return None
    slots = root.find("FeatureSlots")
    params = root.find("PublicParams")
    param = lambda key: float(params.get(key, 1)) if params is not None else 1.0
    return ClothingMtl({int(k[4:]): v for k, v in (slots.attrib.items() if slots is not None else ()) if k.startswith("Slot")},
                       param("MacroDiffuseScale"), param("MacroBumpScale"), param("MacroGlossScale"))


def atlas_file(basedir, kind, texture_id):
    """The game-relative atlas texture of a kind (Diffuse, Normal, Specular) for a layer, or None."""
    folder = f"{ATLAS}/{kind}"
    try:
        names = os.listdir(os.path.join(basedir, folder))
    except OSError:
        return None
    prefix = f"{texture_id:03d}_"
    return next((f"{folder}/{n}" for n in sorted(names) if n.startswith(prefix) and n.lower().endswith(".dds")
                 and not n.lower().endswith("_gloss.dds")), None)


def atlas_gloss(basedir, texture_id):
    """A layer's smoothness map: the gloss attached to its atlas _ddna, which DDS-Unsplitter 1.3.0+
    writes beside it as _ddna_gloss.dds when it fixes the normal map. None if there's none."""
    normal = atlas_file(basedir, "Normal", texture_id)
    if normal is None:
        return None
    gloss = normal[:-4] + "_gloss.dds"
    return gloss if os.path.isfile(os.path.join(basedir, gloss)) else None
