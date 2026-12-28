import math
import sys
import unittest
from unittest.mock import MagicMock

import numpy as np

bpy_mock = MagicMock()
bpy_mock.types.Operator = type("Operator", (), {})
bpy_mock.types.AddonPreferences = type("AddonPreferences", (), {})
bpy_mock.types.Panel = type("Panel", (), {})
bpy_mock.types.PropertyGroup = type("PropertyGroup", (), {})
bpy_mock.types.UIList = type("UIList", (), {})
sys.modules["bpy"] = bpy_mock
sys.modules["bpy.types"] = bpy_mock.types
sys.modules["bpy.utils"] = bpy_mock.utils
sys.modules["bpy.props"] = MagicMock()
bpy_extras_mock = MagicMock()
bpy_extras_mock.io_utils.ImportHelper = type("ImportHelper", (), {})
sys.modules["bpy_extras"] = bpy_extras_mock
sys.modules["bpy_extras.io_utils"] = bpy_extras_mock.io_utils
sys.modules["mathutils"] = MagicMock()
sys.modules["rna_prop_ui"] = MagicMock()

from io_cryengine_importer import time_of_day


def mission(attributes='Time="12" TimeStart="16.65" TimeEnd="16.65"', variables="", lighting=""):
    return f"""<Mission><Environment>
  <Lighting SunRotation="0" Longitude="90" DawnTime="355" DawnDuration="10" DuskTime="365" DuskDuration="10" {lighting}/>
  <Moon Latitude="180" Longitude="45"/></Environment>
 <TimeOfDay {attributes}>{variables}</TimeOfDay></Mission>""".encode()


def number(name, keys):
    return f'<Variable Name="{name}" Value="9"><Spline Keys="{keys}"/></Variable>'


def colour(name, keys):
    return f'<Variable Name="{name}" Color="9,9,9"><Spline Keys="{keys}"/></Variable>'


class TestRead(unittest.TestCase):
    def test_a_mission_without_a_time_of_day(self):
        self.assertIsNone(time_of_day.read(None))
        self.assertIsNone(time_of_day.read(b"<Mission><Environment/></Mission>"))

    def test_a_level_starts_at_its_start_time(self):  # The engine sets TimeStart when it loads
        self.assertAlmostEqual(16.65, time_of_day.read(mission()).start)

    def test_a_level_running_the_whole_day_starts_where_the_editor_left_it(self):  # KCD2: 0 to 23, saved at 13:10
        self.assertAlmostEqual(13.16, time_of_day.read(mission('Time="13.16" TimeStart="0" TimeEnd="23"')).start)

    def test_values_between_their_keys(self):  # Keys are at fractions of the day
        tod = time_of_day.read(mission(variables=number("Sun color multiplier", "0:2:0,0.5:4:36,1:2:0,")
                                       + colour("Sun color", "0:(0:0:0):0,0.5:(1:0.5:0.25):36,")))
        self.assertEqual((3,), tod.value("Sun color multiplier", 6))
        self.assertEqual((1, 0.5, 0.25), tod.value("Sun color", 18))  # After the last key
        self.assertIsNone(tod.value("Sky color", 6))

    def test_a_colour_takes_its_multiplier(self):
        tod = time_of_day.read(mission(variables=number("Sun color multiplier", "0:2:36,")
                                       + colour("Sun color", "0:(1:0.5:0.25):36,") + colour("Sky color", "0:(1:1:1):36,")))
        self.assertEqual((2, 1, 0.5), tod.colour("Sun color", 12))
        self.assertEqual((1, 1, 1), tod.colour("Sky color", 12))


class TestSun(unittest.TestCase):
    def setUp(self):
        self.tod = time_of_day.read(mission(variables=number("Sun color multiplier", "0:2:36,")
                                            + colour("Sun color", "0:(1:1:1):36,")))

    def assertDirection(self, expected, hours):
        for a, b in zip(expected, self.tod.light_direction(hours)):
            self.assertAlmostEqual(a, b, places=5)

    def test_the_sun_goes_over_the_top_from_side_to_side(self):
        self.assertDirection((0, 0, 1), 12)
        self.assertDirection((math.sqrt(0.5), 0, math.sqrt(0.5)), 15)
        self.assertDirection((-math.sqrt(0.5), 0, math.sqrt(0.5)), 9)

    def test_a_sun_in_lux(self):  # KCD2's; its old multiplier is still there, unused
        tod = time_of_day.read(mission(variables=number("Sun color multiplier", "0:0.002:36,") + number("Sun intensity", "0:80000:36,")
                                       + colour("Sun color", "0:(0.25:0.25:0.25):36,")))
        self.assertAlmostEqual(2, tod.light_colour(12)[0])

    def test_at_night_the_light_is_the_moon(self):  # Dusk is at 18:05, 5 minutes to either side
        self.assertDirection((math.sqrt(0.5), 0, math.sqrt(0.5)), 23)

    def test_the_light_fades_out_and_in_at_dusk_and_dawn(self):
        self.assertEqual((2, 2, 2), self.tod.light_colour(12))
        self.assertAlmostEqual(0, self.tod.light_colour(18 + 5 / 60)[0], places=5)
        self.assertAlmostEqual(1, self.tod.light_colour(18 + 2.5 / 60)[0], places=5)
        self.assertAlmostEqual(1, self.tod.light_colour(6 - 7.5 / 60)[0], places=5)
        self.assertEqual((2, 2, 2), self.tod.light_colour(0))


class TestExposure(unittest.TestCase):
    """The game's eyes adapt; ours do half as much, so a dark level (Crysis 3) shows but night stays darker than day.
    Bright levels (MWO's) are left as they are."""
    def exposure(self, sky, hours=12, sun=0):
        return time_of_day.read(mission(variables=colour("Sun color", f"0:({sun}:{sun}:{sun}):36,")
                                        + colour("Sky color", f"0:({sky}:{sky}:{sky}):36,"))).exposure(hours)

    def test_it_lifts_the_dark_half_way(self):
        self.assertAlmostEqual(1, self.exposure(1))
        self.assertAlmostEqual(5, self.exposure(0.04))
        self.assertAlmostEqual(1, self.exposure(1, sun=3))

    def test_a_low_sun_counts_for_less(self):
        self.assertAlmostEqual(1 / math.sqrt(0.1 + 0.3 * math.sqrt(0.5)), self.exposure(0.1, hours=15, sun=0.3))

    def test_a_pitch_black_level_isnt_blown_up(self):
        self.assertAlmostEqual(10, self.exposure(0))


class TestDatedSun(unittest.TestCase):
    """KCD2 dates its levels (14 July 1403): the real sun over Bohemia, on summer time."""
    def setUp(self):
        self.tod = time_of_day.read(mission('Time="13" TimeStart="0" TimeEnd="23" Year="1403" Month="7" Day="14"'))

    def test_it_is_highest_in_the_south_at_one(self):
        x, y, z = self.tod.sun_direction(13)
        self.assertAlmostEqual(0, x, places=5)
        self.assertLess(y, 0)
        self.assertAlmostEqual(61.5, math.degrees(math.asin(z)), delta=1)

    def test_it_rises_in_the_east_at_five_and_sets_in_the_west_at_nine(self):
        for hours, side in ((5, 1), (21, -1)):
            x, _, z = self.tod.sun_direction(hours)
            self.assertLess(abs(math.degrees(math.asin(z))), 2)
            self.assertGreater(side * x, 0.7)


class TestSky(unittest.TestCase):
    UP, SIDE = (0, 0, 1), (0, 1, 0)

    def sky(self, hours, variables, directions=(UP, SIDE)):
        return time_of_day.read(mission(variables=variables)).sky(np.array(directions, dtype=float), hours)

    def test_the_night_gradient(self):  # Terra Therma's red sky
        colours = self.sky(12, colour("Night sky: Horizon color", "0:(1:0:0):36,")
                           + colour("Night sky: Zenith color", "0:(0:0:1):36,") + number("Night sky: Zenith shift", "0:0.25:36,"),
                           (self.UP, (0, 1, -0.1)))
        self.assertTrue(np.allclose(colours[0], (0, 0, 1)))
        self.assertTrue(np.allclose(colours[1], (1, 0, 0), atol=0.02))

    DAY = (colour("Sky light: Sun intensity", "0:(1:1:1):36,") + number("Sky light: Sun intensity multiplier", "0:20:36,")
           + number("Sky light: Mie scattering", "0:4.8:36,") + number("Sky light: Rayleigh scattering", "0:2:36,")
           + number("Sky light: Sun anisotropy factor", "0:-0.99:36,") + number("Sky light: Wavelength (R)", "0:650:36,")
           + number("Sky light: Wavelength (G)", "0:570:36,") + number("Sky light: Wavelength (B)", "0:475:36,"))

    def test_an_earthly_day_sky_is_blue_overhead_and_paler_at_the_horizon(self):
        up, side = self.sky(9, self.DAY)
        self.assertGreater(up[2], 2 * up[0])
        self.assertGreater(side[0] / side[2], up[0] / up[2])

    def test_the_layers_and_the_suns_glow_make_the_sky(self):  # What Blender's nodes put together
        tod = time_of_day.read(mission(variables=self.DAY))
        directions = np.array(((0, 0, 1), (0.6, 0, 0.8), (1, 0, 0)), dtype=float)
        steady, haze = tod.sky_layers(directions, 15)
        cosines = directions @ np.array(tod.sun_direction(15))
        self.assertTrue(np.allclose(tod.sky(directions, 15), steady + haze * time_of_day.glow(cosines, tod.sharpness(15))[:, None]))

    def test_it_reddens_as_the_sun_sets_and_goes_out_at_night(self):
        (noon,), (dusk,), (night,) = (self.sky(hours, self.DAY, ((1, 0, 0.05),)) for hours in (12, 18, 24))
        self.assertGreater(dusk[0] / dusk[2], 2 * noon[0] / noon[2])
        self.assertLess(night.max(), noon.max() / 1000)


if __name__ == "__main__":
    unittest.main()
