# Cryengine Importer

Cryengine Importer is a Blender add-on that brings Cryengine game assets into Blender: single models, prefabs, whole levels, characters, MechWarrior Online mechs, Star Citizen ships and Crysis 3 vehicles, with their materials, skeletons and animations. It reads the USD (`.usda`) files written by [Cryengine Converter](https://github.com/Markemp/Cryengine-Converter), and most importers run the converter for you.

It was built and tested on MechWarrior Online, Kingdom Come: Deliverance II, Star Citizen and Crysis 3 Remastered; other Cryengine games mostly work for models, prefabs and levels.

**Version 4.0 needs Blender 5.0 or newer.** Blender 5 removed Collada, so 4.0 moved from Collada (`.dae`) to USD. For Blender 4.x, use the 3.1 release of the add-on with Collada output from the converter.

## Requirements

- **Blender 5.0+**
- **Cryengine Converter 2.2.0+**. Models converted by an older version are converted again as you import them. The add-on can download and install it for you; see [Setting up the converter](#setting-up-the-converter).
- **An extracted game.** Unpack the game's `.pak` files (they're zip files; 7-Zip works) into one folder, keeping their paths. That folder, the one holding `Objects/`, `Textures/`, `Prefabs/`, `Levels/`, is the *game directory*. Level imports read `level.pak` directly, but the models and textures it refers to must be extracted.

## Installation

1. Download `io_cryengine_importer-<version>.zip` from the [Releases page](https://github.com/Markemp/Cryengine-Importer/releases).
2. In Blender, open **Edit → Preferences → Add-ons**, click the **⌄** menu at the top right and choose **Install from Disk…**.
3. Pick the zip, then make sure **Cryengine Importer** is ticked.

The importers appear under **File → Import**.

### Setting up the converter

Open the add-on's preferences (Edit → Preferences → Add-ons → Cryengine Importer). The add-on looks for `cgf-converter.exe` in this order:

1. the **Cryengine Converter** path you set there,
2. the location the converter's installer recorded in the registry,
3. your `PATH`,
4. the installer's default folder (`%LocalAppData%\Programs\Cryengine Converter`).

The preferences show which converter was found and its version. If there's none, or it's too old, **Install Cryengine Converter** downloads the latest signed installer from GitHub and installs it for your user (this needs Blender's *Allow Online Access*).

Importers that convert for you do so only when a model's `.usda` is missing, or was written by a converter older than the minimum. Converted files are written next to the game files.

## The importers

### Cryengine Asset (`.usda`)

Imports one converted model with its materials. *Import Animations* also brings in the animation clips converted next to it (`<model>_anim_*.usda`), optionally filtered by name and capped in number.

Convert the model first, e.g. `cgf-converter chair.cgf -gamedir D:\depot\MWO`.

### Cryengine Prefab (`.xml`, `.socpak`)

Imports a prefab library from the game's `Prefabs` folder: each prefab becomes a collection placed where the prefab puts it, with full `.mtl` materials, lights, material overrides and the prefabs it nests. Use it to build or dress your own scenes. Small prefabs come in as real, editable objects; above 5,000 placements they become Geometry Nodes instances, as levels do.

It also imports a Star Citizen object container (`.socpak`: hangars, stations, ship interiors), everything hung on one empty named after it:

- **Child Containers** brings in the containers it places (a hangar's elevators, a station's modules), and theirs.
- **Lights** brings in its lights, switchable between normal and emergency in the *Star Citizen Ship* panel.
- **Decals** brings in the rust, dirt, puddles and markings on its surfaces, in `<container> Decals` collections you can hide. They're fixed in place: if you move a model, its decals stay behind.
- Animated parts (doors, elevators) come in with their clips, switchable in the same panel.

For a Crysis 3 vehicle on its own, pick its script in `Scripts/Entities/Vehicles/Implementations/Xml`. The vehicles that levels and prefabs place come in the same way: rigged, with their lights off. With one selected, the **Vehicle** panel (3D view sidebar, Cryengine tab) has:

- **Lights**: a switch for each group (Headlights, Brake, Reverse, Warning).
- **Steer** and **Distance**, which rolls the wheels, a **Suspension** slider for each wheel, and **Yaw** and **Pitch** for each turret, within the game's limits. They can all be keyframed.

The vehicle's own clips (helicopter rotors, alien gunship wings) come in as actions, and its paints are in the *Material Sets* panel.

**Convert Models** converts missing or outdated models first.

### Mech (`.cdf`, MechWarrior Online)

Imports a mech from `Objects/mechs/<mech>/<mech>.cdf` onto one rigged armature, with MWO's paint materials. With **Convert Models** on (the default), the import converts the mech's `body` and `cockpit_standard` folders itself, with their animations: the first import of a mech takes a few minutes, later ones convert only what changed.

Each mech gets its own collection under a *Mechs* collection, so a scene can hold several, two of a kind included, each with its own paint. Its camos and paint colours are in the *Material Sets* panel.

- **Add Control Bones** adds IK controls for the feet, knees, hands and so on, shown in the *Control Bones* collection.
- **Import Loadouts** links each variant's weapons into `Variants/<VARIANT>` collections.
- **Import Animations** adds the mech's clips as actions (with a name filter) for the NLA editor. **In Place** holds the root still so clips play on the spot, as the game does; the distance each clip travels is kept on the action. Additive clips (`_additive_` in the name: hit reactions, the King Crab's claw doors) hold offsets from a pose: put them on a strip above a base clip with **Blend** set to **Combine**. **Add** sums their rotations and throws the mech apart.
- The **IK Rig** panel (3D view sidebar, Cryengine tab, with a mech armature selected) has an **IK / Animation** slider (0 plays the clips, 1 hands the limbs to the IK controls), **Snap IK to Animation**, which moves the IK controls onto the current animated pose, and **Bake Path Speed**, which keys a Follow Path constraint so the mech moves along its curve as fast as its NLA clips walk.

### Cryengine Level (`level.pak`)

Imports a level's brushes, vegetation, entities and terrain from `Levels/<level>/level.pak`, without extracting it.

- **Placement**: *Objects* makes one selectable object per placement; *Instances* uses Geometry Nodes instances, which is far faster for big levels; *Auto* switches to instances above 5,000 placements.
- **Terrain**: the distance between the ground's points, from 32 m down to 2 m; each step down has four times as many. 8 m suits cities and setting up a scene. 4 m is better with cliffs or rough ground near the camera (at 8 m their textures smear) and looks nearly the same as 2 m. 2 m is MechWarrior Online's and Crysis 3's own detail (Kingdom Come: Deliverance 2 stores 1 m, which looks the same; an import region has it): fine for Crysis 3's small levels and Kingdom Come's, but on an 8 km map renders take two to four times as long, with two to three times the memory, and it makes a 600 MB `.blend`. It wears the level's own ground colours and detail textures; levels without a colour map get plain earth. As in the game, cliffs have their own textures, and the detail fades with distance. Crysis 3's split textures need DDS-Unsplitter, which comes with Cryengine Converter's installer.
- **Sun and sky**: the level's own, at the hour it starts: a Sun light (the moon, at night) and the planet's sky as the scene's world, with its sky domes and distant mountains. Dark levels are brightened a little, as the game's eye adaptation would. They only come in if the scene still has Blender's default grey world, so a scene you've lit yourself keeps its lighting. EEVEE's shadow resolution is halved, or the sun's shadows wouldn't fit its memory.
- **Time of day**: the *Time of Day* panel (3D view sidebar, Cryengine tab) sets the hour. It moves the sun, hands over to the moon at dusk, and changes the light, the sky and the ocean as the level's own settings do. Click the dot beside *Hour* to keyframe it; past 24 is the next day, so 20 to 30 runs through the night. Maps the game keeps at a fixed hour may have little set for the others. The whole day is saved in the .blend, so it renders without the add-on.
- **Ocean**: where some of the ground is below the level's ocean height, water in the level's colour runs out to the horizon, with the game's own waves (still, and without foam).
- **Lakes and rivers** come in on their level layer, clear or murky as in the game: the shallows show the ground, deep water its own colour. In Crysis 3 they're mostly on the `Lighting_...` layers, so tick those too. The depth is measured to the terrain, so water over a bottom built from models may be too clear or too murky. A few Crysis 3 volumes that the game's scripts move, such as Canyon's flood, are left out.
- **Roads and Decals** brings in roads, painted lines and tracks, and the cracks, dirt and puddles on the ground and models, in `<layer> Roads` and `<layer> Decals` collections you can hide. They're fixed in place: if you move a model, its decals stay behind. Roads need the terrain. If a patch on the ground ends in a hard straight line, import finer terrain: *4 m* or *2 m*, or an import region, which has full detail.
- **Viewing distance**: Blender only draws the nearest kilometre by default, so the import sets the 3D views' and the scene camera's *Clip Start* to 1 m and *End* to 100,000 m, unless you've changed them. For cameras you add later, press **Match Cameras to Level** in the sidebar's Time of Day panel, or set the same in the *Camera* properties (*Lens*): otherwise far mountains go missing and distant surfaces flicker. To get close to something small, lower the view's *Clip Start* (sidebar, *View* tab).
- **Kingdom Come: Deliverance 2** maps have everything the other games' do, but they are huge (Kuttenberg places 470,000 models and 23 million plants), so the import brings in only the terrain and the hills and forests around the map. Then open the sidebar (`N`) and its **Cryengine** tab, and in **Level Regions**:
  - Pick a **Place** by the game's own names: towns, castles and mills, and in Kuttenberg its streets and buildings (*Kuttenberg > Tarmark > 02 Apothecary*). **Add Place** imports it with a margin around it. Or put the 3D cursor anywhere and **Add Region at 3D Cursor**. Buildings come in whole.
  - Add as many regions as you like: each is a collection under *Regions*, brings in only what the others haven't, and can be removed with its **X** to free its memory.
  - **Textures** switches the level between full, half and quarter size textures at any time. Blender holds every texture whole, so work at half or quarter and go back to full for the final render if it fits. The smaller copies (`<texture>.half.dds`) are made beside the originals.
  - Their models are under *Layers* in the game's own groups: an area, a building in it, that building's interior in its own collection.
  - The layers in the second dialog are the editor's tree. `Main` is the world (doors, chests, furniture, lamps) and starts ticked. `cinematics` holds the cutscenes' own sets, which stand in the middle of the world, so leave it off unless you want one. Quests keep some variants of a place on layers under `Main`: if two versions of something overlap, untick one.
  - Lamps have the game's real brightness, to the same scale as its sun, so candles hardly show by day. Raise the scene's *Exposure* for interiors and nights.
  - Three quarters of the plants are fallen leaves and branches: they're in a *Fallen Leaves* collection of their own, hidden like *Vegetation* and *Ground Cover*.
- **Region Radius** imports only what lies near a centre point (the 3D cursor by default), so you can bring in part of a large map (Kingdom Come: Deliverance 2: also from the sidebar, afterwards).
- **Entities** adds the mission's models and lights. After you pick the `level.pak`, a second dialog lists the level's layers (nested as the level nests them, with how many objects each places): tick the ones to import. Only `main` is ticked at first; a level with no `main` layer (Crysis 3) imports no brushes or entities until you tick at least one. Each layer comes in as a collection under *Layers* holding its brushes, entities and lights, so you can switch it off in the outliner. To add a layer later, import the level again with just that layer.
- **Characters** brings in the soldiers, aliens, animals and cutscene actors the level places, with their skeletons; Crysis 3's soldiers hold their weapons. They take a long time to load (60 to 120 in most Crysis 3 levels), so turn it off if you don't need them.
- **Ground Cover** brings in Crysis 3's and Kingdom Come: Deliverance 2's grass and flowers as instances, in a *Ground Cover* collection that starts hidden.
- **Convert Models** converts missing or outdated models first, including the brushes stored inside `level.pak` (they're extracted next to it).

Collision proxies, terrain shadow casters and other never-drawn helpers go into the excluded *Hidden In Game* collection, destroyed versions of destructibles into *Destroyed*, and vegetation starts hidden. Models that have no `.usda` show up as outlined boxes in *<level> Missing*, which renders leave out.

### Cryengine Character (`.cdf`, `.skin`, `.chr`)

Imports a character onto one armature: its skeleton, every attached skin and the characters nested on its bones. Physics proxies go into an excluded *Physics* collection. It also takes a lone `.skin` or `.chr` (Kingdom Come: Deliverance 2 heads have no `.cdf`).

- **Material Overrides**: use the materials the `.cdf` assigns to its parts. Turn it off when a `.cdf` points at a placeholder material and the parts look untextured.
- **Facial Poses**: adds a head's facial poses (`<head>_poses.xml`, KCD2) as shape keys.
- **Convert Models** converts missing or outdated parts first.

### Cryengine Character Animations

With a character's armature selected, **File → Import → Import Cryengine Character Animations** lists the animation databases (`.dba`) its `.chrparams` names, then the folders of loose `.caf` clips it takes (Kingdom Come: Deliverance 2: one folder per cutscene, each actor's part a clip, plus aim and look poses). Tick the ones you want: the add-on converts them (Cryengine Converter 2.2.0+) and adds every clip as an action, ready for the NLA editor. Big characters list hundreds of databases, so pick only what you need. **In Place** strips root motion.

Facial clips (KCD2's `facials.dba`) become actions on the head's shape keys, so import the character with **Facial Poses** on. To play one, assign it to the head's shape keys in the Dope Sheet's *Shape Key Editor*, or add it as an NLA strip there.

### Star Citizen Ship (`Game2.dcb`)

Imports a Star Citizen ship or ground vehicle from the game's DataForge database (`Data/Game2.dcb`), with its default loadout and paints, converting the models it needs. Pick the ship in the **Ship** field (it suggests the 859 ships and vehicles as you type), or leave it empty to search a list.

- Loadout items sit on their hardpoints, nested items on their items' hardpoints, in a `<ship> Components` collection. The landing gear comes in down.
- **Interiors** brings in the ship's object containers as Geometry Nodes instances, one collection per container; **Lights** brings in their lights. A Carrack's interior lights slow EEVEE renders: turn their groups off in the panel for exterior shots. **Decals** brings in the interiors' rust, dirt and markings.

The **Star Citizen Ship** panel (Cryengine sidebar tab, with the ship selected):

- **Parts**: the ship's moving parts grouped as Landing Gear, Doors, Elevators, Compartments, Storage, Seats and Beds, Screens and Other. Each group opens or closes at once, or expands to switch its parts one by one; a search box finds parts by name. The ▶ and ◀ buttons play the real clips onto the NLA from the current frame.
- **Lights**: normal or emergency lighting, a brightness slider, and each container's lights on or off.

The ship's paints are in the *Material Sets* panel.

### Material Sets (Cryengine sidebar tab)

Switches what a selected mech, character, ship or asset wears, keeping the original as *Default*:

- **MechWarrior Online camos** (from the game's paint tables) and the mech's three paint colours, each with the game's named colour presets.
- **Star Citizen paints**: each paint's palette and, where it has one, its own material.
- **Material variants**: sibling `.mtl` files with the same parts (`_snow`, `_night` and `_moss` on MWO, `_dark` and `_wet` on KCD2, hair colours and damage on Star Citizen).

### Cast and Wardrobe (Cryengine sidebar tab)

The **Cast** panel builds a scene of characters: **Add Character** imports one at the scene origin (the *Cast Origin* empty), and the cast is recorded in the *Cast Recipe* text block, so **Rebuild** brings it all back. Select a character to see its outfit: **Wear Clothing** searches its game's clothing (Kingdom Come: Deliverance 2), **Wear File** puts on any `.skin` or `.cdf`, one item per slot.

KCD2 clothing is coloured at runtime from a shared set of materials, the *material atlas*, which lives in the game's `Engine/Engine.pak`. To see it:

1. Extract `Engine.pak`'s `EngineAssets` folder into your extracted game folder (beside `Objects` and `Libs`).
2. DDS-Unsplitter comes with Cryengine Converter's installer (2.2.0 or newer), and the add-on finds it there. If you only downloaded `cgf-converter.exe`, get [DDS-Unsplitter](https://github.com/Markemp/DDS-Unsplitter/releases) 1.3.1 or newer (1.3.0 could mix up textures whose names start alike) and set its path in the add-on preferences. It makes textures Blender can't read (split, or BC5 SNORM normal maps) readable.

Clothing shows as new: the game's grime, scratches and blood aren't drawn.

Kingdom Come: Deliverance II also has:

- **Add NPC**: builds one of the game's named characters from their soul (head, hair, beard and outfit, by the game's own rules), e.g. `tzel_david`. In Star Citizen (pick the `Data` folder holding `Game2.dcb`) it builds the mission givers by name, e.g. `Miles Eckhart`, and about 1,500 guards, shopkeepers and other people; clothes hide the skin under them.
- **Add Cutscene**: pick a `level.pak` and one of its cutscenes, then a cast character for each actor (or **Auto-cast** to build the named NPCs). **Play** places and animates them from the current frame, adds the cutscene's cameras and marks its cuts. Lights, props and audio aren't brought in yet.
- **Add IK Rig**: an IK rig for a selected KCD2 or Star Citizen human: arm and leg IK with poles, finger curl sliders, and eyes on a target. It's controlled from the *IK Rig* panel, starts at 0 on its *IK / Animation* slider so clips still play, and **Snap IK to Animation** moves the controls onto the current pose.

## Known limits

- Asset imports need the model converted beforehand.
- Whole Kingdom Come: Deliverance 2 maps, and all of Kuttenberg at once, need far more memory than most PCs have: import regions.
- Star Citizen: planets and other procedural locations aren't imported. Materials that blend several layers (`LayerBlend`: weapons, components) show their first layer only. Legacy `Prefabs/*.xml` work, but their editor (Designer) meshes are left out.
- Converting runs on Windows only.

## Reporting issues

Please report problems on the [Issues tab](https://github.com/Markemp/Cryengine-Importer/issues), with the game, the file you imported and what Blender's Info log said.

## License

GPL v2 or later; see the license block at the top of each source file.
