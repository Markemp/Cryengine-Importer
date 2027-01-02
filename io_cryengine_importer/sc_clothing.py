"""What Star Citizen's clothes cover, as the game decides it. No bpy.

Bodies, and the clothes worn under others, are cut into body zones (upper arm, belly, foot). An item's
record lists the zones it has and its layer (the body 0, shirts and trousers 1, jackets 2), and each zone
shows only its highest layer, so skin never pokes through."""

from collections import namedtuple

Clothing = namedtuple('Clothing', 'port zones hides')  # Its item port, {zone: layer}, the ports whose items it hides whole

# The models only number their zones, by an order the game gets from their names in a way we don't know: these were
# told by where they are on the female body, the only one with all of them. The torso's: 1 chest, 2 belly, 3 back
# and sides, 4 the same lower down, as open jackets cover only the last two.
BODY_ZONES = ("r_leg01", "l_arm05", "l_leg01", "torso02", "r_leg02", "underwear", "r_arm03", "l_arm04", "r_hand",
              "r_shoulder", "r_arm01", "l_leg04", "l_shoulder", "r_arm04", "l_arm02", "vneck", "r_arm02", "r_leg03",
              "l_arm03", "l_foot", "r_arm05", "torso04", "torso03", "r_leg04", "l_leg03", "r_foot", "l_hand",
              "underwear_top", "l_arm01", "torso01", "l_leg02")
MALE_ZONES = tuple(z for z in BODY_ZONES if z != "underwear_top")


def zone_names(numbers):
    """{zone number: name} for a body with those zone numbers; empty if it's cut up in a way we don't know."""
    return next((dict(enumerate(zones)) for zones in (BODY_ZONES, MALE_ZONES) if set(numbers) == set(range(len(zones)))), {})


def covered(worn):
    """What doesn't show of worn, {key: (its Clothing, the names of the zones its model is cut into)}:
    the keys hidden whole, and {key: the zones hidden}."""
    hidden_ports = {port for clothing, _ in worn.values() for port in clothing.hides if port != clothing.port}
    whole = {key for key, (clothing, _) in worn.items() if clothing.port in hidden_ports}
    shown = {key: value for key, value in worn.items() if key not in whole}
    zones = {}
    for key, (clothing, pieces) in shown.items():
        others = [other.zones for k, (other, _) in shown.items() if k != key]
        lowest = min(clothing.zones.values(), default=0)
        hidden = {zone for zone in pieces
                  if any(other.get(name, -1) > clothing.zones.get(zone, lowest) for other in others
                         for name in ((zone,) if clothing.port == "Body" else (zone, f"{zone}_torso0")))}  # A shirt's own cuffs
        if hidden:
            zones[key] = hidden
    return whole, zones
