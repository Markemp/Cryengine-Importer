"""Kingdom Come: Deliverance 2's level lights as Blender lights.

Their brightness is physical: the multiplier is what a surface 1 m away gets (3DEngineLight.cpp
scales it so; shadeLib.cfi's GetPhysicalBulbLightAttenuationWH), in the unit its sun is in
(10,000 lux), so candles and sun keep their proportions. Defaults are Scripts/Entities/Lights/Light.lua's."""

import math

import bpy

from .sc_lights import AIM  # The game's lights shine along x too

DEFAULT_BULB = 0.05
# Blender's watts for a white surface 1 m away, facing the light, to show as 1
POINT_WATTS = 4 * math.pi ** 2
AREA_WATTS = math.pi ** 2


def is_seen(properties):
    """Whether it lights surfaces at all: not switched off, nor for flares or fog only."""
    options = _block(properties, "Options")
    return (properties.get("bActive") != "0" and options.get("bFakeLight") != "1"
            and options.get("bAffectsVolumetricFogOnly") != "1")


def add(parsed, matrix, collection):
    """The light entity as an object in collection, at its world matrix."""
    properties = parsed.properties
    colour, projector, shape = (_block(properties, name) for name in ("Color", "Projector", "Shape"))
    number = lambda block, name, default: float(block.get(name) or default)
    bulb = max(number(properties, "fAttenuationBulbSize", DEFAULT_BULB), 0.001)
    kind = 'AREA' if shape.get("bAreaLight") == "1" else 'SPOT' if projector.get("texture_Texture") else 'POINT'
    data = bpy.data.lights.new(parsed.name, type=kind)
    data.color = [float(c) for c in colour.get("clrDiffuse", "1,1,1").split(",")][:3]
    watts = number(colour, "fDiffuseMultiplier", 1) * (1 + bulb) ** 2
    if kind == 'AREA':
        data.shape = 'RECTANGLE'
        data.size, data.size_y = number(shape, "fPlaneWidth", 1), number(shape, "fPlaneHeight", 1)
        data.energy = watts * AREA_WATTS
    else:
        data.shadow_soft_size = bulb
        data.energy = watts * POINT_WATTS
    if kind == 'SPOT':
        data.spot_size = math.radians(min(number(projector, "fProjectorFov", 90), 180))
    data.use_shadow = _block(properties, "Shadows").get("nCastShadows", "0") != "0"
    data.use_custom_distance, data.cutoff_distance = True, number(properties, "Radius", 10)
    light = bpy.data.objects.new(parsed.name, data)
    collection.objects.link(light)
    light.matrix_world = matrix @ AIM
    return light


def _block(properties, name):
    block = properties.get(name)
    return block if isinstance(block, dict) else {}
