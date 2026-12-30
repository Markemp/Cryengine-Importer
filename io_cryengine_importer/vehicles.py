"""CryEngine vehicles (Crysis 3) from their scripts, Scripts/Entities/Vehicles/Implementations/Xml/<class>.xml (no bpy).

A script's Animated (or Static) element names the body model. A part whose AnimatedJoint
names a filename puts that model on the body's node named after the part (the VTOL's
wings, the buggy's rocket pods); a part's SubPart puts its model's geometryname node, or
the whole model when it names none, there too (wheels, wishbones, dampers). A
Modification sets attributes on the elements its Elems' idRef name, after its parent
modification's; a Paint names a material. A Light (or PulsingLight) part shines from
its helper with its type's settings (DefaultVehicleLights.xml), in the group the driver
switches it with (a Lights seat action's activation). Seats, physics and destroyed models
are left out; parts are at rest (no wheel turning, suspension IK or turret aiming)."""

from dataclasses import dataclass, field
import glob
import os
import re
from typing import Optional
import xml.etree.ElementTree as ET

SCRIPTS = ("Scripts", "Entities", "Vehicles", "Implementations", "Xml")
LIGHT_DEFAULTS = ("Scripts", "Entities", "Vehicles", "Lights", "DefaultVehicleLights.xml")
# A Lights seat action's activation, and a light no action lists by its type: its group
GROUPS = {"toggle": "Headlights", "brake": "Brake", "reverse": "Reverse"}
TYPE_GROUPS = {"Brake": "Brake", "Reverse": "Reverse", "WarningLight": "Warning"}
JOINTS = ("AnimatedJoint", "SubPartWheel", "SuspensionPart")  # Part classes that move: the rig's bones
STEER_MAX = 30.0  # Degrees, for a vehicle whose movement gives no v0SteerMax


@dataclass(frozen=True)
class VehiclePart:
    name: str                # The part, and the body node it sits on
    model: str               # Game-relative model path
    geometry: Optional[str]  # The node of the model to take; None for the whole model


@dataclass(frozen=True)
class Vehicle:
    name: str
    body: Optional[str]                         # Game-relative body model
    parts: list = field(default_factory=list)   # [VehiclePart]
    hidden: set = field(default_factory=set)    # Body nodes the game hides (isHidden)
    paints: dict = field(default_factory=dict)  # Paint name -> material path
    lights: list = field(default_factory=list)  # [VehicleLight]
    joints: dict = field(default_factory=dict)  # Moving part -> its parent moving part (None: the body)
    turrets: list = field(default_factory=list)  # [Turret]
    wheels: list = field(default_factory=list)  # [Wheel]
    steer_max: float = STEER_MAX  # How far its steering wheels turn standing still (v0SteerMax), degrees
    suspension: list = field(default_factory=list)  # [Suspension]


@dataclass(frozen=True)
class Suspension:
    part: str              # A SuspensionPart (wishbone, damper)
    target: str            # The part it follows
    helper: str            # The body node it aims at or stretches to, riding the target
    mode: str              # rotate (aims) or stretch
    ignore_rotation: bool  # The helper follows the target's travel, not its turning (a steered, rolling wheel)


@dataclass(frozen=True)
class Wheel:
    name: str
    axle: int
    rim_radius: Optional[float]  # The rim's, not the tyre's; often unset
    suspension: float            # How far it travels (suspLength), metres


@dataclass(frozen=True)
class Turret:
    yaw: Optional[str]     # The part turning about its z
    yaw_limits: tuple      # (min, max) degrees
    pitch: Optional[str]   # The part turning about its x
    pitch_limits: tuple


@dataclass(frozen=True)
class VehicleLight:
    name: str
    type: str                # Headlight, Brake...
    group: str               # Headlights, Brake or Reverse
    position: tuple          # Its helper's, in vehicle space
    direction: tuple         # Where it shines
    colour: tuple            # Linear RGB, 0-1
    strength: float          # The type's diffuseMult
    radius: float            # How far it reaches, metres
    angle: Optional[float]   # A spot's cone, degrees; None for a point light
    part: Optional[str] = None  # The part its helper rides


def light_defaults(basedir):
    """{light type: its attributes} from the game's DefaultVehicleLights.xml, or {} without it."""
    try:
        root = ET.parse(os.path.join(basedir, *LIGHT_DEFAULTS)).getroot()
    except (OSError, ET.ParseError):
        return {}
    return {light.get("type"): dict(light.attrib) for light in root.iter("Light") if light.get("type")}


def vehicle_scripts(basedir):
    """{vehicle class (lower case): script path} for the game's vehicle scripts. An
    entity's class is its script's root name."""
    scripts = {}
    for path in sorted(glob.glob(os.path.join(basedir, *SCRIPTS, "*.xml"))):
        try:
            name = ET.parse(path).getroot().get("name")
        except (OSError, ET.ParseError):
            continue
        if name:
            scripts[name.lower()] = path
    return scripts


def is_vehicle_script(path):
    """Whether the file is a vehicle script (its root is <Vehicle>)."""
    try:
        for _, element in ET.iterparse(path, events=("start",)):
            return element.tag == "Vehicle"
    except (OSError, ET.ParseError):
        return False
    return False


def archetype_properties(folder):
    """{<library>.<prototype> (lower case): its Properties attributes} from the entity archetype
    libraries in folder (Libs/EntityArchetypes), or {} if there is no such folder."""
    found = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.xml"))):
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError):  # Binary (CryXmlB) libraries hold no vehicles
            continue
        for prototype in root.iter("EntityPrototype"):
            properties = prototype.find("Properties")
            key = f"{root.get('Name', '')}.{prototype.get('Name', '')}".lower()
            found[key] = dict(properties.attrib) if properties is not None else {}
    return found


def vehicle_options(properties, archetype, archetypes):
    """(modification, paint) of a vehicle entity, None for either it doesn't set: its
    archetype's when it has one (Crysis 3's vehicle entities carry no properties of their
    own), else its own properties'."""
    if archetype:
        properties = archetypes.get(archetype.lower(), {})
    return properties.get("Modification") or None, properties.get("Paint") or None


def read_vehicle(path, modification=None, defaults=None):
    """The vehicle a script describes, with the named modification (any case) applied; its
    lights with the defaults (light_defaults) for their types, a type with none making no light."""
    root = ET.parse(path).getroot()
    _modify(root, modification)
    body, parts, hidden = None, [], set()
    for part in root.iter("Part"):
        name = part.get("name", "")
        if part.get("isHidden") == "1":
            hidden.add(name)
        for element in part:
            model = element.get("filename")
            if element.tag in ("Animated", "Static") and body is None:
                body = model or None
            elif element.tag in ("AnimatedJoint", "SubPart") and model:
                parts.append(VehiclePart(name, model, element.get("geometryname") or None))
    paints = {p.get("name"): p.get("material") for p in root.iter("Paint") if p.get("name") and p.get("material")}
    movement = next((m for m in root.iter() if m.get("v0SteerMax")), None)
    return Vehicle(root.get("name", ""), body, parts, hidden, paints, _lights(root, defaults or {}),
                   _joints(root), _turrets(root), _wheels(root),
                   float(movement.get("v0SteerMax")) if movement is not None else STEER_MAX, _suspension(root))


def _suspension(root):
    found = []
    for part in root.iter("Part"):
        ik = part.find("IK")
        if part.get("class") == "SuspensionPart" and ik is not None and ik.get("target") and ik.get("targetHelper"):
            found.append(Suspension(part.get("name", ""), ik.get("target"), ik.get("targetHelper"),
                                    ik.get("mode", "rotate"), ik.get("ignoreTargetRotation") == "1"))
    return found


def clip_joints(text):
    """The node names (a joint path's last part) a converted clip file's animations key."""
    joints, animating = set(), False
    for line in text.splitlines():
        if "def SkelAnimation" in line:
            animating = True
        elif animating and "uniform token[] joints" in line:
            joints.update(path.rsplit("/", 1)[-1] for path in re.findall(r'"([^"]+)"', line))
            animating = False
    return joints


def _wheels(root):
    wheels = []
    for part in root.iter("Part"):
        wheel = part.find("SubPartWheel")
        if part.get("class") == "SubPartWheel" and wheel is not None:
            rim = wheel.get("rimRadius")
            wheels.append(Wheel(part.get("name", ""), int(wheel.get("axle", 0)), float(rim) if rim else None,
                                float(wheel.get("suspLength", 0))))
    return wheels


def _joints(root):
    joints = {}

    def walk(element, parent):
        for part in element.findall("Parts/Part"):
            name = part.get("name", "")
            moving = part.get("class") in JOINTS and name
            if moving:
                joints[name] = parent
            walk(part, name if moving else parent)
    walk(root, None)
    return joints


def _turrets(root):
    turrets = []
    for rotate in root.iter("RotateTurret"):
        axes = {}
        for axis in ("Yaw", "Pitch"):
            element = rotate.find(axis)
            limits = [float(limit.get("value", 0)) for limit in element.iter("Limit")] if element is not None else []
            axes[axis] = (element.get("part") if element is not None else None,
                          (min(limits), max(limits)) if len(limits) >= 2 else (-180.0, 180.0))
        if axes["Yaw"][0] or axes["Pitch"][0]:
            turrets.append(Turret(*axes["Yaw"], *axes["Pitch"]))
    return turrets


def _lights(root, defaults):
    helpers = {h.get("name"): h for h in root.iter("Helper")}
    groups = {}
    for action in root.iter("Lights"):
        for part in action.iter("LightPart"):
            groups.setdefault(part.get("value"), GROUPS.get(action.get("activation"), "Headlights"))
    lights = []
    for part in root.iter("Part"):
        light, helper = part.find("Light"), helpers.get(part.get("helper"))
        if part.get("class") not in ("Light", "PulsingLight") or light is None or helper is None:
            continue
        kind = light.get("type", "")
        settings = {**defaults.get(kind, {}), **{k: v for k, v in light.attrib.items() if k != "type"}}
        if not settings:
            continue
        name = part.get("name", "")
        angle = settings.get("frustumAngle")
        lights.append(VehicleLight(name, kind, groups.get(name, TYPE_GROUPS.get(kind, "Headlights")),
                                   _vec(helper.get("position")), _vec(helper.get("direction"), (0, 1, 0)),
                                   _vec(settings.get("diffuse"), (1, 1, 1)), float(settings.get("diffuseMult", 1)),
                                   float(settings.get("radius", 1)), float(angle) if angle else None,
                                   helper.get("part")))
    return lights


def _vec(text, default=(0, 0, 0)):
    try:
        values = tuple(float(v) for v in text.split(","))
    except (AttributeError, ValueError):
        return default
    return values if len(values) == 3 else default


def _modify(root, name, depth=0):
    if not name or depth > 8:
        return
    modification = next((m for m in root.iter("Modification") if (m.get("name") or "").lower() == name.lower()), None)
    if modification is None:
        return
    _modify(root, modification.get("parent"), depth + 1)
    by_id = {e.get("id"): e for e in root.iter() if e.get("id")}
    for elem in modification.iter("Elem"):
        target = by_id.get(elem.get("idRef"))
        if target is not None and elem.get("name"):
            target.set(elem.get("name"), elem.get("value", ""))
