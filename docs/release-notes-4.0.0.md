# Cryengine Importer 4.0

4.0 is a rewrite for **Blender 5.0+**. Blender 5 dropped Collada, so the add-on now reads the USD (`.usda`) output of [Cryengine Converter](https://github.com/Markemp/Cryengine-Converter) **2.2.0**. It was built and tested on MechWarrior Online, Kingdom Come: Deliverance II, Star Citizen and Crysis 3 Remastered.

## Breaking changes

- Needs **Blender 5.0 or newer**. On Blender 4.x, keep using 3.1 with Collada output.
- Models must be converted to `.usda` by Cryengine Converter **2.2.0**. The add-on can download and install the converter for you (Preferences → **Install Cryengine Converter**), and most importers convert what they need themselves, including models from an older version.

## New importers

- **Cryengine Level** (`level.pak`): whole MWO and Crysis 3 levels, and any part of KCD2's maps, read straight from the pak. See [Levels](#levels).
- **Cryengine Character** (`.cdf`, `.skin`, `.chr`): one armature with its skins and nested characters, KCD2 facial poses as shape keys.
- **Cryengine Character Animations**: pick a character's animation databases and folders of loose clips; the add-on converts and imports them as actions, facial clips on the head's shape keys.
- **Star Citizen Ship** (`Game2.dcb`): any of the 859 ships and ground vehicles, with its default loadout, paints, landing gear, interiors and lights.

## Levels

- **Pick your layers**: after you choose a `level.pak`, a dialog lists the level's layers. Each one you tick comes in as a collection of its own. Crysis 3 levels start with none ticked, so tick at least one.
- **Big levels** use Geometry Nodes instances, and **Region Radius** brings in only part of a map. Trees and bushes start hidden, to keep the view fast.
- **Ground**: the terrain wears the level's own colours and detail textures, with separate textures on cliffs. You choose how fine it is, from 32 m down to 2 m.
- **Roads and decals**: roads, painted lines, tracks, cracks, dirt and puddles, on the ground and on models.
- **Sun, sky and time of day**: the level's own sun and sky, at the hour it starts. The *Time of Day* panel changes the hour, and you can keyframe it to run a day into night.
- **Water**: the ocean, lakes and rivers, clear or murky as in the game.
- **Viewing distance**: the 3D views and the scene's camera are set to see the whole map if they still have Blender's defaults. **Match Cameras to Level** does the same for cameras you add later.
- **Crysis 3**:
  - Characters come in with their skeletons, soldiers holding their weapons. Turn **Characters** off for a faster import.
  - Props and vehicles come in too, vehicles with the paint and modification the level gives them.
  - Grass and flowers (up to 1.7 million in a level) are instances in a *Ground Cover* collection, hidden until you switch it on.

- **Kingdom Come: Deliverance II**: a map comes in as its terrain and the hills around it, then you add places by name (towns, castles, mills, Kuttenberg's streets and buildings) or what's around the 3D cursor, from the sidebar's *Level Regions* panel, and remove them again. A **Textures** switch there sets them to full, half or quarter size.
  - Buildings come in by the game's own groups, each interior in its own collection.
  - Doors, chests, furniture and lamps come in by the editor's layers. Lamps have the game's real brightness.
  - Trees, bushes, grass and fallen leaves are instances, hidden until you switch them on.

## Mechs (MechWarrior Online)

- Several mechs in one scene, two of a kind included, each in its own collection with its own paint.
- Clips import as actions, with root motion kept on the action and an **In Place** option; additive clips (hit reactions, the King Crab's claws) play on a *Combine* strip.
- **Weapon recoil**: each weapon's fire clip comes in as an action of the mech (`<part>_fire`, e.g. `osr_left_arm_upperarm_ac10_bh1_fire`), its moving barrels on hidden bones of the mech's own skeleton, so walking and firing share one NLA. The Mech importer converts the mech's `body` and `cockpit_standard` folders itself, with their animations (**Convert Models**); parts converted by hand without `-anim` are listed in the import report.
- IK controls with an IK / Animation switch, **Snap IK to Animation** and **Bake Path Speed** for walking along a curve.
- Fixes: arm parts out of place (#33), weapons left on the ground (#43), the Crusader's window material (#37), shading on the Battlemaster's arms (#27), the Annihilator's neck and weapons (#35).

## Assets

- Animated `.cga` models (Crysis 3 doors and machines, MWO weapons) converted with `-anim` come in as an armature with their `.anm` clips as actions, named after the clip (`opening`, `rotation`). The armature is named `<model> Armature`, and each Asset import gets its own collection.

## Materials

- Full `.mtl` materials for every importer: Illum, MWO mech paint, glass, decals, MWO snow/moss blend layers, Crysis 3 car paints and screens, cut-outs (fences, grates, wires), Star Citizen HardSurface layers with their palettes and wear.
- MWO and Crysis 3 materials reflect light the way those games do, so roads and walls no longer turn white at low angles.
- **Material Sets** panel: MWO camos and paint colours with the game's presets, Star Citizen paints, and sibling material variants (snow, night, wet, damaged...).
- KCD2 buildings and props in their game colours: recoloured textures, moss and dirt where the game puts them, painted shading, and decals as strong as the game draws them.
- Plants as the games draw them: crisp leaves in their own tint, with light shining through.
- Textures repeat as often as the material says (rocks, plaster, ground).
- KCD2 clothing in its game colours (the material atlas; see the README for the one-time setup).
- Split textures that no model names (ground, roads, decals, clothing) are put together by [DDS-Unsplitter](https://github.com/Markemp/DDS-Unsplitter), which now comes with the converter's installer.

## Prefabs and Star Citizen containers

- Prefab libraries (MWO, KCD2, Star Citizen) with nested prefabs, lights and material overrides, converting their models. Large prefabs become instances.
- Crysis 3 vehicles: pick a vehicle script (`Scripts/Entities/Vehicles/Implementations/Xml`) in the Prefab importer to bring in that vehicle alone. Vehicles in levels and prefabs come in the same way. Their lights come in switched off, and the Cryengine sidebar's Vehicle panel switches them by group (Headlights, Brake, Reverse, Warning). Their paints are material sets. Each vehicle is rigged: the Vehicle panel aims turrets, steers, rolls the wheels and moves each wheel's suspension (wishbones and dampers follow), all within the game's limits, and the vehicle's own clips (helicopter rotors, alien gunship wings and thrusters) are actions.
- Star Citizen object containers (`.socpak`): hangars, stations and ship interiors, with child containers, lights (normal and emergency), animated doors and elevators, and the rust, dirt, puddles and markings on their surfaces.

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
- Whole Kingdom Come: Deliverance II maps, and all of Kuttenberg at once, need far more memory than most PCs have: import regions.
- Levels have no fog, and water is still. Decals, in levels and in Star Citizen's interiors, stay where they are if you move the model under them.
- Star Citizen planets aren't imported; layer-blended materials show their first layer only.
- Converting runs on Windows only.
