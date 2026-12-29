"""A level's sun, moon and sky by the hour, from its mission's TimeOfDay and Environment.

No bpy. TimeOfDay holds ~120 variables (sun colour, fog, night sky...), each keyed over the day;
Environment the sun's path and when dusk and dawn hand the light over to the moon and back.
The sun's path, the fades and the sky's colours follow the engine's own maths (its sky is
Nishita's single scattering plus a gradient), so each map's sky comes out as its own planet's.
Colours are linear.
"""

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from typing import Optional

import numpy as np

_KEY = re.compile(r"([^:,]+):(\([^)]*\)|[^:,]+)(?::[^,]*)?,?")

EARTH_RADIUS, ATMOSPHERE = 6368.0, 100.0  # km
MIE_HEIGHT, RAYLEIGH_HEIGHT = 1.2, 7.994  # km: where the haze and the air thin out
DATED_LATITUDE, DATED_NOON = 49.95, 13.0  # Levels with a date are KCD2's: Kuttenberg, on summer time
LUX = 10000                               # The engine's scale for a sun given in lux
SCATTERING_UNIT = 1e-4                    # The editor's Mie and Rayleigh values are in these
NIGHT_HORIZON = -0.1                      # Height (sine) below which the night gradient is all horizon
VIEW_STEPS, SUN_STEPS = 32, 16
SHARPEST_GLOW = 0.985                     # The haze's glow round the sun, kept wide enough for the sky image's pixels
LUMINANCE = (0.2126, 0.7152, 0.0722)
DARKEST = 0.01                            # Brightness below which exposure() lifts no further
_DOME = np.array([(math.cos(a) * math.cos(r), math.sin(a) * math.cos(r), math.sin(r))
                  for a in np.arange(8) * math.pi / 4 for r in (0.2, 0.7, 1.2)])  # Directions to sample the sky in


@dataclass(frozen=True)
class TimeOfDay:
    start: float       # The hour the level starts at
    keys: dict         # Variable name -> [(hour, values)]
    sun_rotation: float
    sun_longitude: float
    moon_latitude: float
    moon_longitude: float
    dawn: tuple        # Hours: the moon is out from the first, the sun full from the second
    dusk: tuple
    ocean_material: Optional[str] = None  # Its .mtl's path, without the extension
    day: Optional[int] = None    # Of the year, if the level has a date: its sun is then the real one

    def value(self, name, hours):
        """A variable's values (one number, or a colour's three) at an hour, or None if the level lacks it.
        Keys are joined by straight lines, as most of the games' are."""
        keys = self.keys.get(name)
        if not keys:
            return None
        times = [time for time, _ in keys]
        return tuple(float(np.interp(hours, times, channel)) for channel in zip(*(values for _, values in keys)))

    def colour(self, name, hours):
        """A colour variable times its multiplier, or None."""
        colour = self.value(name, hours)
        if colour is None:
            return None
        multiplier = self.value(f"{name} multiplier", hours) or (1.0,)
        return tuple(max(channel * multiplier[0], 0.0) for channel in colour)

    def sun_direction(self, hours):
        """The unit vector to the sun: overhead at noon, on a circle turned by SunRotation and
        tilted by Longitude, or where the real sun is for a level with a date (north is +y)."""
        if self.day is not None:
            angle, latitude = math.radians(15 * (hours - DATED_NOON)), math.radians(DATED_LATITUDE)
            declination = math.radians(23.44) * math.sin(2 * math.pi * (284 + self.day) / 365)
            return (-math.cos(declination) * math.sin(angle),
                    math.sin(declination) * math.cos(latitude) - math.cos(declination) * math.cos(angle) * math.sin(latitude),
                    math.sin(declination) * math.sin(latitude) + math.cos(declination) * math.cos(angle) * math.cos(latitude))
        angle = 2 * math.pi * (hours + 12) / 24
        tilt = math.radians(90 - self.sun_longitude)
        turn = math.radians(-self.sun_rotation)
        x, y, z = math.sin(angle), math.cos(angle) * math.cos(tilt), -math.cos(angle) * math.sin(tilt)
        return (x * math.cos(turn) - z * math.sin(turn), -(x * math.sin(turn) + z * math.cos(turn)), y)

    def moon_direction(self):
        latitude, longitude = math.radians(self.moon_latitude - 180), math.radians(90 - self.moon_longitude)
        return (math.sin(longitude) * math.cos(latitude), math.sin(longitude) * math.sin(latitude), math.cos(longitude))

    def light_direction(self, hours):
        """The unit vector to whichever lights the level: the sun, or the moon from mid-dusk to mid-dawn."""
        return self.sun_direction(hours) if sum(self.dawn) / 2 <= hours % 24 < sum(self.dusk) / 2 else self.moon_direction()

    def light_colour(self, hours):
        """The sun's or moon's colour and strength, faded out and in where they change over."""
        lux = self.value("Sun intensity", hours)
        if lux is None:
            colour = self.colour("Sun color", hours) or (1.0, 1.0, 1.0)
        else:  # KCD2
            colour = tuple(channel * lux[0] / LUX for channel in self.value("Sun color", hours) or (1.0, 1.0, 1.0))
        fade = 1.0
        for first, last in (self.dawn, self.dusk):
            half = (last - first) / 2
            if half > 0:
                fade = min(fade, abs(hours % 24 - (first + last) / 2) / half)
        return tuple(channel * fade for channel in colour)

    def exposure(self, hours):
        """What to multiply the sun and sky by, standing in for the game's eye adaptation: half of what
        would bring a dark level to a brightness of 1. Raw, Crysis 3's days are ten times darker than MWO's."""
        ambient = self.colour("Sky color", hours) or self.sky(_DOME, hours).mean(axis=0)
        lit = np.dot(self.light_colour(hours), LUMINANCE) * max(self.light_direction(hours)[2], 0)
        return float(np.clip(lit + np.dot(ambient, LUMINANCE), DARKEST, 1) ** -0.5)

    def sky(self, directions, hours):
        """The sky's colour in each direction (an n x 3 array of unit vectors) as an n x 3 array."""
        directions = directions / np.linalg.norm(directions, axis=1, keepdims=True)
        steady, haze = self.sky_layers(directions, hours)
        return steady + haze * glow(directions @ np.array(self.sun_direction(hours)), self.sharpness(hours))[:, None]

    def sky_layers(self, directions, hours):
        """The sky in two smooth n x 3 parts: the air and night, and the haze, to be multiplied by the
        sun's glow() (which is too sharp, and moves too fast, to keep in a small picture of the sky)."""
        haze, air = self._day_sky(directions, hours)
        return self._night_sky(directions[:, 2], hours) + air, haze

    def sharpness(self, hours):
        """How tightly the haze glows round the sun (Nishita's g)."""
        g = (self.value("Sky light: Sun anisotropy factor", hours) or (-0.99,))[0]
        return float(np.clip(g, -SHARPEST_GLOW, SHARPEST_GLOW))

    def _night_sky(self, heights, hours):
        horizon = np.array(self.colour("Night sky: Horizon color", hours) or (0, 0, 0))
        zenith = np.array(self.colour("Night sky: Zenith color", hours) or (0, 0, 0))
        shift = (self.value("Night sky: Zenith shift", hours) or (0.25,))[0]
        blend = np.clip((heights - NIGHT_HORIZON) / max(shift - NIGHT_HORIZON, 1e-3), 0, 1)
        return horizon + (zenith - horizon) * (blend * (2 - blend))[:, None]

    def _day_sky(self, directions, hours):
        """Sunlight scattered once towards the viewer by the haze (Mie; without its glow) and the air (Rayleigh)."""
        intensity = self.colour("Sky light: Sun intensity", hours)
        if intensity is None:
            return np.zeros_like(directions), np.zeros_like(directions)
        number = lambda name, default: (self.value(f"Sky light: {name}", hours) or (default,))[0]
        mie = SCATTERING_UNIT * number("Mie scattering", 4.8)
        wavelengths = np.array([number(f"Wavelength ({c})", w) for c, w in zip("RGB", (650, 570, 475))])
        rayleigh = SCATTERING_UNIT * number("Rayleigh scattering", 2.0) * (wavelengths / 1000) ** -4
        sun = np.array(self.sun_direction(hours))

        view = directions.copy()
        view[:, 2] = np.maximum(view[:, 2], 0)  # Below the horizon: as at it
        view /= np.linalg.norm(view, axis=1, keepdims=True)
        viewer = np.array((0, 0, EARTH_RADIUS))
        length = _to_atmosphere(viewer, view)
        # Samples crowd towards the viewer, where the air is thick
        fractions = np.linspace(0, 1, VIEW_STEPS + 1) ** 3
        middles, widths = (fractions[1:] + fractions[:-1]) / 2, np.diff(fractions)
        points = viewer + view[:, None, :] * (length[:, None] * middles)[:, :, None]
        steps = length[:, None] * widths
        haze, air = _densities(points)
        haze_seen = np.cumsum(haze * steps, axis=1) - haze * steps / 2
        air_seen = np.cumsum(air * steps, axis=1) - air * steps / 2
        haze_lit, air_lit = _depths_to_sun(points, sun)
        lost = np.exp(-4 * math.pi * (mie * (haze_seen + haze_lit)[..., None] + rayleigh * (air_seen + air_lit)[..., None]))
        haze_light = (haze[..., None] * lost * steps[..., None]).sum(axis=1)
        air_light = (air[..., None] * lost * steps[..., None]).sum(axis=1)

        rayleigh_phase = 0.75 * (1 + (directions @ sun) ** 2)
        return np.array(intensity) * haze_light * mie, np.array(intensity) * air_light * rayleigh * rayleigh_phase[:, None]


def glow(cosines, g):
    """How much of its light the haze sends each way (Mie's phase): cosines of the angles from the sun."""
    return 1.5 * (1 - g * g) / (2 + g * g) * (1 + cosines ** 2) / (1 + g * g + 2 * g * cosines) ** 1.5


def _to_atmosphere(points, directions):
    """Distance from each point along its direction to the top of the atmosphere."""
    along = (points * directions).sum(axis=-1)
    return -along + np.sqrt(along ** 2 - (points ** 2).sum(axis=-1) + (EARTH_RADIUS + ATMOSPHERE) ** 2)


def _densities(points):
    height = np.maximum(np.linalg.norm(points, axis=-1) - EARTH_RADIUS, 0)
    return np.exp(-height / MIE_HEIGHT), np.exp(-height / RAYLEIGH_HEIGHT)


def _depths_to_sun(points, sun):
    """How much haze and air lie between each point and the sun: endless where the earth is in the way."""
    length = _to_atmosphere(points, sun)
    fractions = np.linspace(0, 1, SUN_STEPS + 1) ** 2
    haze = air = 0.0
    for middle, width in zip((fractions[1:] + fractions[:-1]) / 2, np.diff(fractions)):
        densities = _densities(points + sun * (length * middle)[..., None])
        haze, air = haze + densities[0] * length * width, air + densities[1] * length * width
    along = (points * sun).sum(axis=-1)
    closest = np.sqrt(np.maximum((points ** 2).sum(axis=-1) - along ** 2, 0))
    blocked = (along < 0) & (closest < EARTH_RADIUS)
    return np.where(blocked, 1e10, haze), np.where(blocked, 1e10, air)


def read(mission):
    """The TimeOfDay in a mission_mission0.xml's bytes, or None. Raises ValueError if it isn't XML."""
    if not mission:
        return None
    try:
        root = ET.fromstring(mission)
    except ET.ParseError as e:
        raise ValueError(f"Mission is not XML: {e}") from e
    node = root.find("TimeOfDay")
    if node is None:
        return None
    number = lambda element, name, default: float(element.get(name, default)) if element is not None else default
    first, last = number(node, "TimeStart", 12.0), number(node, "TimeEnd", 12.0)
    # The engine starts at TimeStart, which for a clock running all day is midnight: the hour it was saved at instead
    start = number(node, "Time", first) if last - first > 12 else first
    lighting, moon, ocean = (root.find(f"Environment/{name}") for name in ("Lighting", "Moon", "Ocean"))
    minutes = lambda name, default: number(lighting, name, default) / 60
    dawn, dawn_half = minutes("DawnTime", 355.0), minutes("DawnDuration", 10.0) / 2
    dusk, dusk_half = 12 + minutes("DuskTime", 365.0), minutes("DuskDuration", 10.0) / 2
    return TimeOfDay(start=start, keys={v.get("Name"): _keys(v.find("Spline")) for v in node.findall("Variable")},
                     sun_rotation=number(lighting, "SunRotation", 240.0), sun_longitude=number(lighting, "Longitude", 90.0),
                     moon_latitude=number(moon, "Latitude", 240.0), moon_longitude=number(moon, "Longitude", 45.0),
                     dawn=(dawn - dawn_half, dawn + dawn_half), dusk=(dusk - dusk_half, dusk + dusk_half),
                     ocean_material=ocean.get("Material") if ocean is not None else None, day=_day_of_year(node))


def _day_of_year(node):
    try:
        return date(*(int(node.get(part)) for part in ("Year", "Month", "Day"))).timetuple().tm_yday
    except (TypeError, ValueError):
        return None


def _keys(spline):
    """A Spline's Keys ("fraction of the day:value:flags,", a colour's value "(r:g:b)") as [(hour, values)]."""
    if spline is None:
        return []
    return sorted((float(time) * 24, tuple(float(v) for v in value.strip("()").split(":")))
                  for time, value in _KEY.findall(spline.get("Keys", "")))
