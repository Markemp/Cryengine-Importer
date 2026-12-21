# Cryengine Importer

Cryengine Importer is a Blender add-on that brings Cryengine game assets into Blender: single models, prefabs, whole levels, characters and MechWarrior Online mechs, with their materials, skeletons and animations. It reads the USD (`.usda`) files written by [Cryengine Converter](https://github.com/Markemp/Cryengine-Converter), and for levels and characters it can run the converter for you.

**Version 4.0 needs Blender 5.0 or newer.** Blender 5 removed Collada, so 4.0 moved from Collada (`.dae`) to USD. For Blender 4.x, use the 3.1 release of the add-on with Collada output from the converter.

## Requirements

- **Blender 5.0+**
- **Cryengine Converter 2.1.2+** (2.2.0+ for character animations). The add-on can download and install it for you; see [Setting up the converter](#setting-up-the-converter).
- **An extracted game.** Unpack the game's `.pak` files (they're zip files; 7-Zip works) into one folder, keeping their paths. That folder, the one holding `Objects/`, `Textures/`, `Prefabs/`, `Levels/`, is the *game directory*. Level imports read `level.pak` directly, but the models and textures it refers to must be extracted.

## Installation

1. Download `io_cryengine_importer-<version>.zip` from the [Releases page](https://github.com/Markemp/Cryengine-Importer/releases) (4.0 is listed as a pre-release until it ships).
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

### Cryengine Prefab (`.xml`)

Imports a prefab library from the game's `Prefabs` folder: each prefab becomes a collection of real, editable objects placed where the prefab puts them, with full `.mtl` materials, lights and material overrides. Use it to build or dress your own scenes. The models must already be converted.

### Mech (`.cdf`, MechWarrior Online)

Imports a mech from `Objects/mechs/<mech>/<mech>.cdf` onto one rigged armature, with MWO's paint materials. Convert the mech's folder first.

- **Add Control Bones** adds IK controls for the feet, knees, hands and so on, shown in the *Control Bones* collection.
- **Import Loadouts** links each variant's weapons into `Variants/<VARIANT>` collections.
- **Import Animations** adds the mech's clips as actions (with a name filter) for the NLA editor. **In Place** holds the root still so clips play on the spot, as the game does; the distance each clip travels is kept on the action. Additive clips (`_additive_` in the name: hit reactions, the King Crab's claw doors) hold offsets from a pose: put them on a strip above a base clip with **Blend** set to **Combine**. **Add** sums their rotations and throws the mech apart.
- The **Mech Rig** panel (3D view sidebar, with a mech armature selected) has **Snap IK to Animation**, which moves the IK controls onto the current animated pose, and **Bake Path Speed**, which keys a Follow Path constraint so the mech moves along its curve as fast as its NLA clips walk.

### Cryengine Level (`level.pak`)

Imports a level's brushes, vegetation, entities and terrain from `Levels/<level>/level.pak`, without extracting it.

- **Placement**: *Objects* makes one selectable object per placement; *Instances* uses Geometry Nodes instances, which is far faster for big levels; *Auto* switches to instances above 5,000 placements.
- **Terrain**: grid spacing from 32 m down to 2 m (8 m is a good default; 2 m is about 4 GB).
- **Region Radius** imports only what lies near a centre point (the 3D cursor by default), so you can bring in part of a large map.
- **Entities** adds the mission's models and lights, by layer; only the `main` layer is shown at first.
- **Convert Models** converts missing or outdated models first, including the brushes stored inside `level.pak` (they're extracted next to it).

Collision proxies and other never-drawn helpers go into the excluded *Hidden In Game* collection, destroyed versions of destructibles into *Destroyed*, and vegetation starts hidden. Models that have no `.usda` show up as boxes in *<level> Missing*.

### Cryengine Character (`.cdf`, `.skin`, `.chr`)

Imports a character onto one armature: its skeleton, every attached skin and the characters nested on its bones. Physics proxies go into an excluded *Physics* collection. It also takes a lone `.skin` or `.chr` (Kingdom Come: Deliverance 2 heads have no `.cdf`).

- **Material Overrides**: use the materials the `.cdf` assigns to its parts. Turn it off when a `.cdf` points at a placeholder material and the parts look untextured.
- **Facial Poses**: adds a head's facial poses (`<head>_poses.xml`, KCD2) as shape keys.
- **Convert Models** converts missing or outdated parts first.

### Cryengine Character Animations

With a character's armature selected, **File → Import → Import Cryengine Character Animations** lists the animation databases (`.dba`) its `.chrparams` names, then the folders of loose `.caf` clips it takes (Kingdom Come: Deliverance 2: one folder per cutscene, each actor's part a clip, plus aim and look poses). Tick the ones you want: the add-on converts them (Cryengine Converter 2.2.0+) and adds every clip as an action, ready for the NLA editor. Big characters list hundreds of databases, so pick only what you need. **In Place** strips root motion.

Facial clips (KCD2's `facials.dba`) become actions on the head's shape keys, so import the character with **Facial Poses** on. To play one, assign it to the head's shape keys in the Dope Sheet's *Shape Key Editor*, or add it as an NLA strip there.

### Cast and Wardrobe (Cryengine sidebar tab)

The **Cast** panel builds a scene of characters: **Add Character** imports one at the scene origin (the *Cast Origin* empty), and the cast is recorded in the *Cast Recipe* text block, so **Rebuild** brings it all back. Select a character to see its outfit: **Wear Clothing** searches its game's clothing (Kingdom Come: Deliverance 2), **Wear File** puts on any `.skin` or `.cdf`, one item per slot.

KCD2 clothing is coloured at runtime from a shared set of materials, the *material atlas*, which lives in the game's `Engine/Engine.pak`. To see it:

1. Extract `Engine.pak`'s `EngineAssets` folder into your extracted game folder (beside `Objects` and `Libs`).
2. Install [DDS-Unsplitter](https://github.com/Markemp/DDS-Unsplitter/releases) 1.3.0 or newer, and set its path in the add-on preferences (or put it on your `PATH`). It makes textures Blender can't read (split, or BC5 SNORM normal maps) readable.

Clothing shows as new: the game's grime, scratches and blood aren't drawn.

## Known limits

- Mech, Asset and Prefab imports need the models converted beforehand.
- Level terrain is imported as a mesh without its terrain materials yet; decals, roads and water volumes aren't imported.
- Converting runs on Windows only.

## Reporting issues

Please report problems on the [Issues tab](https://github.com/Markemp/Cryengine-Importer/issues), with the game, the file you imported and what Blender's Info log said.

## License

GPL v2 or later; see the license block at the top of each source file.
