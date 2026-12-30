"""Star Citizen's HardSurface materials, read from their .mtl. No bpy.

A HardSurface material has no textures of its own for its surface: it stacks layers (Primary,
Wear, sometimes Secondary), each a "Layer" .mtl with tiling maps (TexSlot1 diffuse, TexSlot2
normal with gloss in alpha, TexSlot6 specular, TexSlot7 detail, TexSlot8 height for blending).
A layer's PaletteTint (1-3) takes the tint of the ship's palette entry A-C; 0 takes none. The
material's own textures are whole-object maps (TexSlot1 AO, TexSlot3 normal, TexSlot6 height,
TexSlot14 emissive), and the mesh's vertex colours carry its masks.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Layer:
    name: str
    textures: dict = field(default_factory=dict)  # TexSlotN -> game path
    tint: tuple = (1.0, 1.0, 1.0)
    palette_tint: int = 0  # 1-3: the palette entry A-C it takes its tint from; 0: none
    gloss_mult: float = 1.0
    tiling: float = 1.0  # UVTiling times the layer's own LayerTiling
    height_bias: float = 0.0
    height_scale: float = 1.0
    diffuse: tuple = (1.0, 1.0, 1.0)  # The layer .mtl's Diffuse: its colour where it has no diffuse map


@dataclass(frozen=True)
class HardSurface:
    layers: tuple = ()
    textures: dict = field(default_factory=dict)  # The material's own maps, TexSlotN -> game path
    flags: frozenset = frozenset()
    wear_blend_base: float = 0.0
    dirt_color: tuple = None


def read_hard_surface(material_xml, read_mtl):
    """The HardSurface <Material>'s layers and maps. read_mtl(game path) gives a layer .mtl's
    root <Material>, or None if it can't be read (the layer then keeps only its own values)."""
    params = _params(material_xml)
    return HardSurface(
        layers=tuple(_layer(layer, read_mtl) for layer in material_xml.iterfind("MatLayers/Layer")),
        textures=_textures(material_xml),
        flags=frozenset(f for f in material_xml.get("StringGenMask", "").split("%") if f),
        wear_blend_base=float(params.get("WearBlendBase", 0)),
        dirt_color=_color(params["DirtColor"]) if "DirtColor" in params else None)


def default_palette(mtl_root):
    """The name of the tint palette the .mtl's ship uses by default ("aegs_gladius_default"),
    or "": its DefaultPalette is the palette record's path."""
    return mtl_root.get("DefaultPalette", "").replace("\\", "/").rpartition("/")[2].lower()


def _layer(layer, read_mtl):
    mtl = read_mtl(layer.get("Path", "")) if layer.get("Path") else None
    layer_tiling = float(_params(mtl).get("LayerTiling", 1)) if mtl is not None else 1.0
    return Layer(name=layer.get("Name", ""),
                 textures=_textures(mtl) if mtl is not None else {},
                 tint=_color(layer.get("TintColor", "1,1,1")),
                 palette_tint=int(layer.get("PaletteTint", 0)),
                 gloss_mult=float(layer.get("GlossMult", 1)),
                 tiling=float(layer.get("UVTiling", 1)) * layer_tiling,
                 height_bias=float(layer.get("HeightBias", 0)),
                 height_scale=float(layer.get("HeightScale", 1)),
                 diffuse=_color(mtl.get("Diffuse", "1,1,1")) if mtl is not None else (1.0, 1.0, 1.0))


def _textures(material_xml):
    return {t.get("Map"): t.get("File") for t in material_xml.iterfind("Textures/Texture") if t.get("File")}


def _params(material_xml):
    params = material_xml.find("PublicParams") if material_xml is not None else None
    return params.attrib if params is not None else {}


def _color(text):
    return tuple(float(v) for v in text.split(","))
