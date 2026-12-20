"""Star Citizen lights from object containers (socpak.SocLight) as Blender lights.

Each light keeps its default and emergency states in custom properties; set_state switches
every light under a ship between them, and the ship remembers which one is on.
"""

import math

import bpy
import mathutils

ENERGY_SCALE = 100.0  # Blender watts per unit of SC intensity, judged by eye
STATE_PROPERTY = "sc_light_state"  # on the ship: "default" or "emergency"
STATES = ("default", "emergency")
_TYPES = {"Projector": 'SPOT', "Planar": 'AREA'}  # Omni, SoftOmni: point lights
# Cryengine lights shine along their x axis, Blender's along -z: turn -z onto x (x goes onto z).
AIM = mathutils.Matrix(((0, 0, -1, 0), (0, 1, 0, 0), (1, 0, 0, 0), (0, 0, 0, 1)))


def make_light(light, collection):
    """A light object for the SocLight in collection, in its default state; hidden if it's off.
    Place it at its matrix @ AIM."""
    data = bpy.data.lights.new(light.name, _TYPES.get(light.kind, 'POINT'))
    if data.type == 'SPOT':
        data.spot_size = math.radians(min(light.fov, 180.0))
        data.spot_blend = light.softness  # The game's projector textures fade out: no hard cone edge
    if data.type == 'AREA':
        # The plane faces x, its height up z and width along y: AIM puts z on Blender's x
        data.shape, data.size, data.size_y = 'RECTANGLE', light.height, light.width
    else:
        data.shadow_soft_size = light.bulb_radius
    data.use_custom_distance, data.cutoff_distance = True, light.radius
    data.use_shadow = light.shadows  # Most don't, and EEVEE runs out of shadow space with ~2,000 that do
    obj = bpy.data.objects.new(light.name, data)
    collection.objects.link(obj)
    for name in STATES:
        state = getattr(light, name)
        obj[f"sc_light_{name}"] = {"intensity": state.intensity, "color": state.color,
                                   "temperature": state.temperature or 0.0}
    _apply(obj, "default")
    obj.hide_render = obj.hide_viewport = not light.active
    return obj


def set_state(ship, state):
    """Switch every SC light under ship to state ("default" or "emergency")."""
    for obj in ship.children_recursive:
        if f"sc_light_{state}" in obj:
            _apply(obj, state)
    ship[STATE_PROPERTY] = state


def _apply(obj, state):
    values = obj[f"sc_light_{state}"]
    data = obj.data
    data.energy = values["intensity"] * ENERGY_SCALE
    data.use_temperature = values["temperature"] > 0
    if data.use_temperature:
        data.temperature, data.color = values["temperature"], (1.0, 1.0, 1.0)
    else:
        data.color = tuple(values["color"])
