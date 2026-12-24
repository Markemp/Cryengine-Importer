"""Star Citizen lights from object containers (socpak.SocLight) as Blender lights.

Each light keeps its default and emergency states in custom properties; set_state switches
every light under a ship between them, and the ship remembers which one is on. A ship's lights
are in one "<container> Lights" collection per container (light_groups), each switched on or off
as a whole; brightness scales them all.
"""

import math

import bpy
import mathutils

ENERGY_SCALE = 100.0  # Blender watts per unit of SC intensity, judged by eye
STATE_PROPERTY = "sc_light_state"  # on the ship: "default" or "emergency"
STATES = ("default", "emergency")
BRIGHTNESS_PROPERTY = "sc_light_brightness"  # on the ship: a factor on every light's energy
GROUP_SUFFIX = " Lights"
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


def light_groups(ship):
    """[(label, collection)] of the collections holding ship's SC lights, in name order. Found from
    the collections (a light's parents lead to the ship): children_recursive takes a second on a Carrack."""
    groups = []
    for collection in bpy.data.collections:
        if not collection.name.endswith(GROUP_SUFFIX):
            continue
        light = next((o for o in collection.objects if "sc_light_default" in o), None)
        while light is not None and light != ship:
            light = light.parent
        if light is not None:
            groups.append((_label(collection.name, ship.name), collection))
    return sorted(groups, key=lambda g: g[1].name)


def _label(collection, ship):
    """"ANVL_Carrack front Lights" is Front; a container's own (a hangar's "hangar Lights") its name."""
    name = collection[:-len(GROUP_SUFFIX)]
    name = name[len(ship) + 1:] if name.startswith(ship + " ") else name
    return " ".join(w.capitalize() for w in name.replace("_", " ").split())


def group_on(collection):
    return not collection.hide_render


def set_group(collection, on):
    """Show or hide a light group in the viewport and renders; lights the game has off stay hidden."""
    collection.hide_render = collection.hide_viewport = not on


def brightness(ship):
    return ship.get(BRIGHTNESS_PROPERTY, 1.0)


def set_brightness(ship, value):
    """Scale every SC light under ship by value (1 is as imported), in whichever state it's in."""
    ship[BRIGHTNESS_PROPERTY] = value
    set_state(ship, ship.get(STATE_PROPERTY, "default"))


def set_state(ship, state):
    """Switch every SC light under ship to state ("default" or "emergency")."""
    factor = brightness(ship)
    for _, collection in light_groups(ship):
        for obj in collection.objects:
            if f"sc_light_{state}" in obj:
                _apply(obj, state, factor)
    ship[STATE_PROPERTY] = state


def _apply(obj, state, factor=1.0):
    values = obj[f"sc_light_{state}"]
    data = obj.data
    data.energy = values["intensity"] * ENERGY_SCALE * factor
    data.use_temperature = values["temperature"] > 0
    if data.use_temperature:
        data.temperature, data.color = values["temperature"], (1.0, 1.0, 1.0)
    else:
        data.color = tuple(values["color"])
