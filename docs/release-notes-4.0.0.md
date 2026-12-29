# Cryengine Importer 4.0

4.0 is a rewrite for **Blender 5.0+**. Blender 5 dropped Collada, so the add-on now reads the USD (`.usda`) output of [Cryengine Converter](https://github.com/Markemp/Cryengine-Converter) **2.2.0**. It was built and tested on MechWarrior Online, Kingdom Come: Deliverance II and Star Citizen.

## Breaking changes

- Needs **Blender 5.0 or newer**. On Blender 4.x, keep using 3.1 with Collada output.
- Models must be converted to `.usda` (Cryengine Converter 2.2.0). The add-on can download and install the converter for you (Preferences → **Install Cryengine Converter**), and most importers convert what they need themselves.

## New importers

- **Cryengine Level** (`level.pak`): brushes, vegetation, mission entities, lights and terrain, read straight from the pak. Big levels use Geometry Nodes instances, and a region radius brings in only part of a map. The level's own sun and sky light it, at the hour it starts, and its ocean, lakes and rivers are water. A Time of Day panel changes the hour, and can be keyframed to run a day into night. The 3D views and the scene's camera are set to see the whole map (clip distances 1 m to 100,000 m) if they still have Blender's defaults. Crysis 3 levels work too. Characters the level places (soldiers, animals, cutscene actors) come in with their skeletons. Crysis 3's grass and flowers (up to 1.7 million in a level) come in as instances in a Ground Cover collection, hidden until you switch it on. Crysis 3's vehicles (buggies, the ICV, helicopters, the VTOL) come in whole, built from their vehicle scripts, with the modification and paint the level gives them.
- **Cryengine Character** (`.cdf`, `.skin`, `.chr`): one armature with its skins and nested characters, KCD2 facial poses as shape keys.
- **Cryengine Character Animations**: pick a character's animation databases and folders of loose clips; the add-on converts and imports them as actions, facial clips on the head's shape keys.
- **Star Citizen Ship** (`Game2.dcb`): any of the 859 ships and ground vehicles, with its default loadout, paints, landing gear, interiors and lights.

## Mechs (MechWarrior Online)

- Several mechs in one scene, two of a kind included, each in its own collection with its own paint.
- Clips import as actions, with root motion kept on the action and an **In Place** option; additive clips (hit reactions, the King Crab's claws) play on a *Combine* strip.
- **Weapon recoil**: each weapon's fire clip comes in as an action of the mech (`<part>_fire`, e.g. `osr_left_arm_upperarm_ac10_bh1_fire`), its moving barrels on hidden bones of the mech's own skeleton, so walking and firing share one NLA. The Mech importer converts the mech's `body` and `cockpit_standard` folders itself, with their animations (**Convert Models**); parts converted by hand without `-anim` are listed in the import report.
- IK controls with an IK / Animation switch, **Snap IK to Animation** and **Bake Path Speed** for walking along a curve.
- Fixes: arm parts out of place (#33), weapons left on the ground (#43), the Crusader's window material (#37), shading on the Battlemaster's arms (#27), the Annihilator's neck and weapons (#35).

## Assets

- Animated `.cga` models (Crysis 3 doors and machines, MWO weapons) converted with `-anim` come in as an armature with their `.anm` clips as actions, named after the clip (`opening`, `rotation`). The armature is named `<model> Armature`, and each Asset import gets its own collection.

## Materials

- Full `.mtl` materials for every importer: Illum, MWO mech paint, glass, decals, MWO snow/moss blend layers, Star Citizen HardSurface layers with their palettes and wear.
- **Material Sets** panel: MWO camos and paint colours with the game's presets, Star Citizen paints, and sibling material variants (snow, night, wet, damaged...).
- KCD2 clothing in its game colours (the material atlas; see the README for the one-time setup with DDS-Unsplitter 1.3.1).

## Prefabs and Star Citizen containers

- Prefab libraries (MWO, KCD2, Star Citizen) with nested prefabs, lights and material overrides, converting their models. Large prefabs become instances.
- Crysis 3 vehicles: pick a vehicle script (`Scripts/Entities/Vehicles/Implementations/Xml`) in the Prefab importer to bring in that vehicle alone. Vehicles in levels and prefabs come in the same way. Their lights come in switched off, and the Cryengine sidebar's Vehicle panel switches them by group (Headlights, Brake, Reverse, Warning). Their paints are material sets. Each vehicle is rigged: the Vehicle panel aims turrets, steers, rolls the wheels and moves each wheel's suspension (wishbones and dampers follow), all within the game's limits, and the vehicle's own clips (helicopter rotors, alien gunship wings and thrusters) are actions.
- Star Citizen object containers (`.socpak`): hangars, stations and ship interiors, with child containers, lights (normal and emergency) and animated doors and elevators.

## Star Citizen Ship panel

- Open and close the ship's parts by group (landing gear, doors, elevators, storage...) or one by one, or play their real clips onto the NLA.
- Light state, brightness, and each container's lights on or off.

## Cast (Kingdom Come: Deliverance II)

- Build scenes of characters, recorded so **Rebuild** brings them back.
- **Wardrobe**: dress characters in the game's clothing by slot.
- **Add NPC**: the game's named characters, from their souls: head, hair, beard and outfit by the game's own rules.
- **Add Cutscene**: play a cutscene with your cast, its cameras and cuts; **Auto-cast** builds the actors.
- **Add IK Rig** for KCD2 and Star Citizen humans: arm and leg IK, finger curls, eyes on a target.

## Known limits

- Asset imports need the model converted beforehand.
- Levels' decals, roads and water volumes aren't imported. Kingdom Come: Deliverance 2 levels bring in their textured terrain only, not their objects.
- Star Citizen planets aren't imported; layer-blended materials show their first layer only.
- MWO materials can look too shiny (the game's older specular model).
- Converting runs on Windows only.
