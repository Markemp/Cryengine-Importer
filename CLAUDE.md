# CLAUDE.md

Guidance for Claude Code (claude.ai/code) in this repository: what the add-on is, how it's built and tested, and what we've learnt the hard way. Keep it current: when a decision is made or a trap is found, add it here.

## Project overview

Cryengine Importer is a Blender add-on (Python, GPL v2+) that imports Cryengine game assets into **Blender 5.0+**. Since 4.0 it reads the USD (`.usda`) output of **Cryengine Converter** (`cgf-converter`, C#, sibling repo `C:\Users\Geoff\Source\Repos\Cryengine-Converter`, GitHub `Markemp/Cryengine-Converter`). Blender 5 dropped Collada, which is why 4.0 moved from `.dae` to `.usda`. Both projects have the same author (Geoff, GitHub Markemp), so converter output and importer input can be changed together.

Importers (File → Import):

| Operator | Input | Notes |
|---|---|---|
| `import_scene.cryassets` (Asset) | one `.usda` | optional clip import from `<model>_anim_*.usda` |
| `import_scene.prefab` (Prefab) | `Prefabs/*.xml`, SC `.socpak` | editable real objects (instances past `INSTANCES_THRESHOLD`); used for building custom maps. Converts its models. A `.socpak` comes in with its child containers; SC libraries pull in the prefabs and DataForge entities they reference |
| `import_scene.mech` (Mech, MWO) | `<mech>.cdf` | rig, IK controls, loadouts, clips, root motion, MWO paint |
| `import_scene.cryengine_level` (Level) | `level.pak` | Geometry Nodes instancing, terrain.dat, mission entities, region |
| `import_scene.cryengine_character` (Character) | `.cdf`, `.skin`, `.chr` | one armature, nested characters, facial poses as shape keys |
| `import_scene.cryengine_character_animations` | selected character armature | checklist of `.dba` databases and folders of loose `.caf` clips, converted with `-animdb` |
| `import_scene.sc_ship` (Star Citizen Ship) | `Data/Game2.dcb` | then a search popup (`import_scene.sc_ship_pick`) of 859 ships and ground vehicles; default loadout; `ship=` skips the popup |

The Level, Character, Prefab and Star Citizen Ship importers run the converter themselves; Asset and Mech expect converted files. The user-facing description is in `README.md`.

### Where 4.0 stands

Scope agreed with Geoff (in order): ① asset/prefab `.mtl` materials ✔ ② level importer ✔ ③ character importer with animations ✔ ④ **MWO camo picker + material-set switcher** ✔ ⑤ **Cast workflow** for characters (next) ⑥ **full Star Citizen prefab support**. ⑤ and ⑥ joined on 2026-12-18: Geoff records the tutorial videos once, at the end, and SC's announced release (mid-2027) should bring users. 4.0 ships when ⑥ is done; the converter's 2.2.0 ships at the same time.

Mechs, characters and SC ships share one model: a **host** (armature or object) with named **slots** (hardpoints, clothing layers/attachment slots, item ports) filled by items, plus **material sets** (camos, clothing colour variants, paints). Design ④ for all three.

④ decisions (2026-12-19): sets are found at import and stored on the host as JSON (`material_sets`), built only when applied; one *Material Sets* panel in the Cryengine sidebar tab; slices ① mechanism + MWO camos ✔ ② MWO colour presets ✔ ③ SC paints ✔ ④ sibling `.mtl` variants ✔; applying a camo keeps the mech's paint colours (as the game, where camo and colours are picked apart). With the mech's default colours (all three the same olive) a camo looks like Default: its pattern is only in the `_rgb` zones.

④ notes: camos live in `Objects/mechs/skins/<camo>_a/<mech>_<camo>_a.mtl` (~50 camos). Their `<mech>_body`/`<mech>_variant` submaterials use `<mech>_<camo>_a_body_dif/_spc/_rgb` (rgb = paint mask, in the SubSurface slot; the normal map stays the mech's) and `SkinColorPrimary/Secondary/Tertiary`, which `materials.paint_group` already understands. The material-set switcher picks which `.mtl` an object uses (day/night, snow, damaged, SC `_dmg`/`_wear` variants): variants are sibling `<base>_<suffix>.mtl` files whose submaterial names/order match the base. Build both on one mechanism. Sibling variants (2026-12-19): only Asset, Character and Mech imports look for them (prefab/level objects are often instances sharing a mesh); a sibling counts if its submaterial names match the base's (case ignored; about half of same-prefix siblings are other parts, `_glass`, `_emi`); one set per suffix, swapping every `.mtl` on the host that has it (`mtl_variants.variant_sets`; an asset with no armature hosts them on each top-level object). Common suffixes: MWO `snow`, `brk`, `night`, `moss`; KCD2 `dark`, `wet`, `moss`; SC hair colours (`red`, `blonde`...), `dmg`, `ice`. A `.cdf`/prefab `Material=` override records its `.mtl` in the slots it changes, so its variants are the ones offered. Many variants differ only through shader features: MWO snow/moss add an Illum `%BLENDLAYER` (drawn, see *Illum blend layers*), KCD2 `_dark`/`_wet` change the `Diffuse` tint (visible since `./` textures load). Camo list: `Libs/Items/PaintStats.xml` (UTF-8 with a byte-order mark): `MechPaintGroup Name=<mech> IDs`, and per `PaintCustomization` (name, `FileName`) `PaintStats` entries naming the mech by `MechGroup` or a `MechIDs` id, their `.mtl` from `MTL` or else `<DefaultSkinPath><FileName>/<mech>_<FileName>.mtl` (29-33 per mech; the Default scheme lists heroes' own skins). `ColorStats.xml`: 308 named colours (`value="0x703737"`, sRGB; localised labels, so `mwo_paints.colors` names them from the label: `@ui_Col_Basic_Free_Red` → Basic Free Red) and 60 palettes (shop groupings, unused). The host stores its paint group's name and the presets; the panel shows the three zones' colours with a searchable preset list each (`material_sets.set_paint`, linear in the RGB nodes).

⑤ decisions (2026-12-19): slices ① Cast core ✔ (panel, scene-origin empty `Cast Origin`, placement, API, recipe) ② Wardrobe ✔ ②b KCD2 clothing materials ✔ ③ loose `.caf` clips ✔ ④ cutscene casting ⑤ KCD2 NPC presets. The recipe is a JSON text block (`Cast Recipe`: data, never executed; `cast.rebuild()` reads it). Wardrobe slots: KCD2 items use the game's `Libs/Tables/item/equipment_slot.xml` (`head_coif`, `head_helmet`, `body_coat`...: by `ArmorTypes`, with `RequiresFilledSlot`/`RequiresEmptySlot`; an item's armour type is its clothing name's prefix, `TunicShort05_m09` → `TunicShort`), other items a slot the caller names, defaulting to the model's name. KCD2 skins also name an `EquipmentPart` (torso, waist...), but clothing layers, so that isn't the slot.

Loose clips (2026-12-19): a `.chrparams` takes them by wildcard, not by name: KCD2's male sets `#filepath Animations\humans\male` then `* *\*.caf`, which the converter (and `characters.clip_folders`) searches recursively, the folder itself included: 2,041 clips in 230 folders, 227 of them cutscenes (`cinematics/<cutscene>/<cutscene>_<actor>.caf`, one clip per actor on a shared timeline, median 5 per folder, up to 72; parts `_p01`, `_p02`), plus `aimposes` (22) and `lookposes` (25). `Animations/Animations.img` is the game's precompiled index of every clip. The animation dialog offers one entry per folder (Geoff's choice); a ticked folder goes to the converter as `-animdb <folder>/*.caf` (`-animdb` takes `.caf` paths and wildcards too, converter 2.2.0). Actions keep the clip's file name. Cutscene clips carry their root motion in scene space (Henry's intro ride travels ~290 m over 4,833 frames). Where KCD2 keeps the cutscene sequences (actor bindings, cameras, timing) isn't known yet: no extracted file outside `Animations.img` names a cutscene, so probably inside the level `.pak`s.

Wardrobe (2026-12-19): `cast.wear(name, item, slot=None)`: an item is a KCD2 clothing name (`wardrobe.py` reads `CharacterComponent.xml`: `Component FilePath` gives the model folder under `Objects/characters/`, `Race`/`Gender` components own the clothing, offered to a character whose `.chr` is under that folder) or a `.skin`/`.cdf` file. One item per slot; the game's `RequiresFilledSlot`/`RequiresEmptySlot` are warned about, not enforced. An item's armour type is the longest known type its name starts with (`HoodGodwin_m01` → Hood); 25 types have no slot in the data (the game maps them in code), so `wardrobe.EXTRA_SLOTS` does; 151 of the male's 2,175 pieces keep their own name as slot (prop helmets, chains). `Clothing` entries nest: groupings with no models (`Decor`, `Helmet`, 49) are left out, and a piece without models of its own is a variant wearing its nearest ancestor's (409 bases, 1,621 variants; the variant's tint is reported as not applied). Worn meshes carry `cryengine_slot`; skins are in character space, so `character_import.wear` moves them onto an already-placed armature. Not handled: `HidingGroups`/`Morphs` (some clipping), `JointElement`s (rigid parts on joints).

KCD2 clothing materials (2026-12-19, `clothing_materials.py`, `materials.build_clothing`/`dress`; the maths is the game's own shader source, `Engine/Shaders.pak`: `WHMaterialAtlas.cfi`, `WHGrime.cfi`, `CommonZPass.cfi`): a `%CLOTHING_SYSTEM%` `.mtl` names regions by `FeatureSlots SlotNN="CoatBase"`. A pixel's region is its vertex colour's blue byte & 31 when below 27 (17% of `.mtl`s have no `_id` map), else its `_id` (Detail) map colour, each channel 0/½/1: r + 3g + 9b. The piece's `<Features>` give each feature a `ClothingMaterial.xml` name (a feature with no `Material` keeps its base's; its `TileU/V` multiply the material's, `OffsetU/V`/`RotateUV` add), variants overriding by name; materials inherit unset attributes from their parents. `TextureId` N is `EngineAssets/Textures/MaterialAtlas/{Diffuse,Normal,Specular,Mask}/NNN_*.dds` (128 layers, in `Engine/Engine.pak`, extracted into the depot by hand). Albedo = the atlas colour through `TransformHSV`'s matrix (hue in degrees; grey stays grey, so textile atlases are red-only and hue makes the colour), overlaid by the piece's `_diff`: `micro × (1 + (2·macro − 1) × MacroDiffuseScale)`; specular = feature × atlas spec; normals `macro.xy × MacroBumpScale + micro.xy`; smoothness `feature × atlas × (1 + (2·gloss − 1) × MacroGlossScale)`. Atlas smoothness is the gloss attached after each atlas `_ddna`'s mips (`CExtAttC`, a length, a BC4 DDS); DDS-Unsplitter 1.3.0 writes it as `_ddna_gloss.dds` when it fixes the normal map (`clothing_materials.atlas_gloss`). Without it (older versions drop it) `materials.ATLAS_SMOOTHNESS` (0.5) stands in. An atlas normal fixed by 1.2.0 lost its gloss for good (the original is its `.dds.0`): extract `EngineAssets` again. Grime/scratch/blood are runtime condition: left out (clean items). Atlas normals are BC5 SNORM, which Blender can't read: DDS-Unsplitter (Geoff's tool, `unsplitter.py`; not the converter) fixes them in place; v1.1.0 writes an unreadable truncated file, so `unsplitter.run` checks the result. Worn skins are converted with `-mtl <element .mtl>` (else placeholders and split textures), and again if their `.usda` doesn't name it. Templates (every feature `Placeholder*`) aren't offered.

⑤ notes: a Cast panel lists the scene's character armatures; each gets an outfit, animations and placement. Wardrobe = search `.skin`/`.cdf` and bind by bone names (Armature modifier; extra cloth bones merged; one item per slot). NPC presets from KCD2 soul names (chain below). Loose `.caf` clips and cutscene casting: KCD2 cutscenes are loose `.caf`s, one per actor, sharing a timeline (`Cinematics/Animations/humans/<sex>/cinematics/<cutscene>/<cutscene>_<actor>.caf`, e.g. `cin_s1950t_kejkliri__michaldavid_song` for the Zhelejov bards' song); casting maps actors to armatures and lays the clips on the NLA at one start frame. All characters parent to a scene-origin empty. A Python API with plain string arguments (used by the panel too) plus a recipe text block in the `.blend`, so the MCP can build and rebuild scenes.

KCD2 outfit chain: soul (`Libs/Tables/rpg/soul__*.xml`, `soul_name`) → Storm rule in `Libs/Storm/equipment/**` (`hasName` → `setInventory`) → `Libs/Tables/item/InventoryPreset__*.xml` (`ClothingPresetRef Name`) → `clothing_preset.xml` (item GUIDs) → `item*.xml` (`Clothing="Coat05_m05"`) → `Libs/Tables/Character/CharacterComponent.xml`: the base `<Clothing>` (`Coat05_m01`) has `SkinElement Model=… .skin Material=… .mtl`, relative to `objects/characters/humans/<sex>/clothing/`; `_mNN` variants (in `DerivedComponents`) only override per-feature `ClothingMaterial.xml` tints. Those `.mtl`s are `%CLOTHING_SYSTEM%`: an `_id` texture marks regions named by `FeatureSlots`, each tinted per variant (`TextureId` target still unknown). Heads/hair/beards/bodies come from `Libs/Storm/appearance/**` (`setHead m_head_040` → `objects/characters/humans/male/head/m_head_040/m_head_040.skin`).

Ship animations (added to 4.0 on 2026-12-19, part of ⑥): slices ① landing gear ✔ (legs, their clips, the ship's gear-door clips, *Landing Gear Down/Up* in the Star Citizen Ship panel; ships come in gear down) ② every other model with a `.chrparams` (exterior doors, canopies, dashboards, storage) through the same mechanism. Each animated part is an armature whose clips come in as actions (fake user, listed in `sc_clips`); the switch evaluates a clip at its first or last frame into the pose bones and leaves no action assigned. Gear legs are in their own `VehicleLandingGearSystem` record (`VehicleComponentParams.landingSystem` → `gears[]`: `bone`, `geometry`): 785 of 859 vehicles, 2,414 legs `.cdf`, 613 `.cga`; before this the import never placed them (ships had gear doors but no struts). A part's `.chrparams` sits beside its model (a `.cdf`'s beside its `.chr`) and names a shared `.dba`: the converter (`-animdb`) writes only the clips whose bones the model has, warning about the rest. Which clip is which goes by name (no Mannequin): on a leg `deploy`/`extend` end down and `retract` ends up (no retract: the deploy clip's first frame); on the ship only clips naming `landing` (the Aurora's `landingdoor_open/close`; it also has `comp_*`, `ground_fuel`, `vtol`), `open` down, `close` up; `compress` is never used. Blender's USD import reads a joint's rotations only when its translations and scales are there too (test fixtures write all three).

⑥ decisions (2026-12-18): 4.0 covers object containers (`.socpak`: ship interiors, stations, hangars), ships with their default loadouts and paints, and the legacy `Prefabs/*.xml` as a bonus; PU levels/planets come after. We write our own DataForge reader, in the add-on (`dataforge.py`): the converter converts geometry and animations, the importer brings assets into Blender. (A C# reader was written first and left on the converter's unpushed `feature/dataforge` branch.)

Ship interiors (2026-12-18): the ship import brings in its object containers by default, with an option to leave them out. Container geometry is placed as Geometry Nodes instances, like levels (a Carrack's containers place ~1,000 distinct models). One collection per container under the ship. Standalone `.socpak` import belongs to the Prefab importer, sharing `placements.py`; there it follows the level rule (`INSTANCES_THRESHOLD`: objects below, instances above), so small prefabs stay editable.

⑥ findings (SC 4.6, `D:\depot\SC4.6\Data` is the game dir):
- `Game2.dcb` (DataForge v6, ~300 MB, unencrypted) holds what files don't: item class → model (`SGeometryResourceParams` → `Geometry.Geometry.Geometry.path`), ships' default loadouts (`SEntityComponentDefaultLoadoutParams.loadout.entries`: `itemPortName`, `entityClassName` or `entityClassReference`, nested `loadout`), item ports (`SItemPortContainerComponentParams`), tint palettes, and the class ids `.soc` entities use (`EntityClassGUID`). The class name can be empty with only the reference set: the reference is authoritative. Loadout port names match helpers in the converted ship `.usda` (`hardpoint_gun_nose`).
- `Scripts/Loadouts/**` XML loadouts aren't reliable (the Gladius Survival one uses ports the model doesn't have); use DataForge's.
- `.socpak` is a zip with backslashes in its local headers (Python's `zipfile` refuses it). Its `.xml` lists layers, tags and item ports; the `.soc` (CrCh 0x746, 16-byte chunk table entries) holds the content. Chunk 0x10 (IncludedObjects, as scdatatools calls it) has model names, then material and tint palette names (256-byte slots), 7 unknown words, the records' byte length and the records: each starts with a kind (1 = brush: bounding box, model index at +60, 3×4 float64 matrix at +64; 16 = instance: quaternion x,y,z,w, position and uniform scale at +64) and ends in a tail whose length varies and isn't decoded, so `socpak.soc_brushes` steps to the next plausible record (99% of the models named in 800 sampled `.soc`s get placed; all of the Carrack's). Chunk 0x4 = CryXmlB entities with `EntityClassGUID`.
- `Prefabs/*.xml` (505, in subfolders) are CryXmlB `PrefabsLibrary` like MWO's, mostly old Arena Commander/Crusader content and buildingsets (~16% of sampled brush `.cgf`s are gone). Handled (`prefabs.expand_references`, `resolve_archetypes`): nested `Type="Prefab"` (`PrefabGUID`, else `PrefabName` = `<library>.<prefab>`, the library being its path under `Prefabs/`, matched case-insensitively; each reference becomes an empty holding copies, ids prefixed so a prefab placed twice stays apart: Levski 11,424 → 18,024 placements) and `EntityArchetype` (`Prototype` id, else `PrototypeName` → `Libs/EntityArchetypes/<library>.xml` `EntityPrototype Class` → DataForge model; ships come in as bare hulls; 108 of 291 resolve, the rest are nameless or name gone libraries). Editor names are stale (an archetype named `ANVL_Hornet_F7CM-002` is a 350r). Not handled: `Designer` (1,893 inline meshes, base64 `Region`/`Mesh` blobs, format unknown: after 4.0 unless asked). Prefab libraries convert their models (Convert Models, any game) and follow the level rule.
- Ships' weapon ports are defined in their vehicle XML (`VehicleComponentParams.vehicleDefinition`); DataForge's `SItemPortContainerComponentParams` holds items' ports (a gimbal's `hardpoint_class_2`) and a ship's utility ports. `SubTypes` is an array of strings. Loadout entries name items by `entityClassReference`, by `entityClassName`, or both (empty = no item); the 7 XML-kind loadouts all have empty paths. Model paths vary in case (`objects/` vs `Objects/`) and a few start with `Data/` (from the SC root): `sc_entities` strips that; resolve files case-insensitively.
- Ship and item hardpoints are skeleton joints in the converted `.usda`, so they come in as bones and items are bone-parented (Blender keeps the joint's orientation as the bone's). A loadout port attaches to the helper its host's `SItemPortDef` names (`AttachmentImplementation.Helper.Helper.Name`), else to the bone of the port's own name. Some ports name no bone at all (the Gladius' `hardpoint_fuel_port`): reported and left out. The ship list filters `EntityClassDefinition` records by file path (`/entities/spaceships/`, templates dropped); reading every ship record takes 7 s, so the list never reads records.
- A ship's containers are `VehicleComponentParams.objectContainers[]` (`SVehicleObjectContainerParams`: `fileName`, `guid`, `Offset` QuatT, `boneName`, e.g. the Carrack's `front.socpak` 37 m forward on `animated_interior_front`). 858 of 859 ships list 1–6. The Carrack's `front`/`middle`/`rear` place 1,350/2,558/2,076 brushes of 446/311/206 models.
- A `.soc`'s entity chunk (0x4, CryXmlB `<Entities>`) places entities: `Pos`, `Rotate` (w,x,y,z), `Scale`, `EntityClassGUID`, sometimes `Material` (no extension: goes through `prefabs.override_mtl_path`). Only top-level ones count (entities nested in an area shape are references by `EntityCryGUID`). Of the Carrack's ~1,900, ~170 have a model: inline in `PropertiesDataCore/EntityGeometryResource` (`GeomEntity`s, and other classes overriding theirs: screens, holograms), else their DataForge class's. Entities whose class has a default loadout come in as objects carrying it (the mess table's seats). A static `.cgf` host's hardpoints are nodes, not joints (the extinguisher cabinet's `cabinet_attach_loc`): `utilities.import_usd_objects` records the empties' matrices before deleting them, and items parent to the host mesh (`sc_items.host_of`). Items whose model is a `.cdf` (the extinguisher: `.chr`, `.skin`, two `CA_BONE` displays) are built by `character_import.import_cdf`, and the run converts the models it names (`sc_items.model_sources`). So are container entities whose model is a `.cdf` (food, punching dummies: 35 in 4 of 300 sampled containers), always as objects since armatures can't be instances (`Entity.is_object`). Prefabs' ~20 `.cdf` references and bare skeleton `.chr` entities (NPC spawn markers) are still reported as missing. A port's helper `Offset` (QuatT, `Ang3` in degrees, set on ~9% of item ports: weapon racks turn theirs 180°) puts the item at helper @ offset; checked on a real rack (`Weapon_Rack_Cz_003`: without offsets its three magazines stack in one spot and the rifle hangs over the tray's divider). DataForge sometimes names the wrong model for a rack (`Idris_Armory_WeaponRack` names `armoury_qm_weapons_rack.cga`; only `_8.cga` has its `$slot_weapon_*` helpers).
- Container lights: most are baked into `LightGroup` entities (one per room), at group matrix × `RelativeXForm` (rotation w,x,y,z); standalone `Light` entities are all `active=0` in the Carrack (imported hidden). `LightBox` entities are only volumes. Each light's `EntityComponentLight` has `lightType` (Projector → spot, Planar → rectangle area, Omni/SoftOmni → point), `sizeParams`, `projectorParams FOV`, `shadowParams shadowCasting` and four states (default, auxiliary, emergency, cinematic: intensity, colour, temperature if `useTemperature`); we keep default and emergency, switched per ship by `sc_lights.set_state` (sidebar panel *Star Citizen Ship*). SC lights shine along their **x** axis, like Cryengine projectors (settled by renders, `sc_lights.AIM`). Intensity units are unknown: `ENERGY_SCALE` (100 W per unit) was judged by eye. A light with `useTemperature` also names a colour (the F7C's red lights: 1000 K and `(1,0,0)`; some 1000 K with cyan): we use the temperature and drop the colour, since how SC combines them is unknown (Blender 5's *Tint* could carry it). Only lights whose `shadowCasting` is set cast shadows: with all ~1,900 of the Carrack's casting, EEVEE overflows its shadow buffer and renders 6× slower.
- Standalone `.socpak` (Prefab importer, `sc_containers.import_socpak`): ~36% of containers place children (`ChildObjectContainers/Child`: `name` = `.socpak`, `pos`, `rot` w,x,y,z); stations nest several levels, hangars place elevators. Children with no `name` are a planet's procedural locations (`RastarLocationEntity`) and are left out. Ships' containers almost never have children (2 of 537, VFX/audio), so the ship import doesn't recurse. Everything hangs on an empty named after the container (it carries the light switch); the level rule picks objects or instances over the whole tree. Some containers hold their own Designer meshes (`<stem>/brush/designer_N.cgf` + `.cgfm`, named `<container>//Brush/designer_N.cgf`): `socpak.extract_meshes` unpacks them beside the `.socpak`, like levels' in-pak brushes. A medium hangar (`hangar_medfrnt_001`, 10 containers, ~1,850 objects, 606 lights) imports in ~45 s once converted.
- USD prim names hold only letters, digits and `_` (the converter's `CleanPathString`), so SC's `$slot_seat_01` helper is the joint `_slot_seat_01`: `utilities.find_bone` also tries `usd_name(name)`. Model paths may start `Data/` (one `.soc` even `data/data/`): `sc_entities.game_path` strips them.
- Ship paints are items (`AttachDef.Type='Paints'`, tags like `@GladiusProcyon`) with no material of their own. The ship's `SGeometryResourceParams.Geometry.SubGeometry[]` entries (one per paint, `Tags` = `Paint_Gladius_FW_White_Camo`) give a palette (`Palette.RootRecord`), `Wear` and sometimes a `.mtl` swap (`aegs_gladius_camo_fw21.mtl`). The ship import stores them as material sets (`sc_entities.ship_paints`, Gladius 12): each puts its palette on the hull's `.mtl`s (those the ship's own meshes' slots come from) and its `.mtl` in place of the main one. Agreed 2026-12-19: one palette group per paint, never rewriting a shared group: paint materials are copies named `<material> (<palette>)` using "SC Palette <palette>", filled only if new (a group already in the file may be another ship's). Palettes are named after their **record**, as `.mtl`s' `DefaultPalette` names them: 223 of 2,028 leave their own `name` empty and 131 give a stale one. The ship's own model can also swap its `.mtl` (the F7A Mk2's `anvl_hornet_f7_mk2_camo_c.mtl`), not used yet.

Before 4.0 ships (tabled 2026-12-18): **converter memory**. A first Carrack import (~1,000 interior models in one run) was killed for low memory; the converter converts `ProcessorCount` files at once, each combining its textures (`-ut`). The importer now converts in runs of 100 files (`converter.CONVERT_BATCH`; by hand, 173 models in two batches went fine). Still to do: measure peak memory at `-mt 16` vs `-mt 4` (maybe pass `-mt`), and have the converter combine each texture once per run. Also a converter bug: textures missing from the game (`EngineAssets/...`) are resolved against the working directory instead of `-gamedir`.

After 4.0 (don't start without asking): terrain materials, decals/roads/water volumes, fitting a lone head onto a body, Star Citizen/Crysis morph targets, importing straight from unextracted `.pak`s (see *Paths* below), renaming the converter's `-objectdir` to `-gamedir` everywhere.

## Working in this repo

- **Branches:** `release/4.0` is the integration branch; work on `feature/*` branches off it and PR back into it. `master` holds released code. Converter work for 4.0 goes into the converter's `release/2.2`; no interim converter releases.
- **Test first.** Write the failing test, then the minimum code. Keep code minimal; no speculative features.
- **Ask Geoff** before design decisions (offer options with a recommendation), pushing, opening or merging PRs, and version bumps. Tested commits on a feature branch don't need asking.
- Run git as `git -C <repo>`; don't prefix commands with `cd`.
- **Data:** extracted games are in `D:\depot\` (`MWO`, `KCD2`, `SC…`). Converted outputs there (`.usda`, unsplit textures) are disposable and can be regenerated in place. Never modify source game files (`.cgf`, `.mtl`, `.dds`, prefab `.xml`, `.pak`) or Geoff's `.blend` files.
- **Geoff's Blender session** (reachable through the Blender MCP server) is his: don't run tests or imports there without asking. Use background Blender.
- Big converter runs can exhaust memory: converting every database of a KCD2 character at once was killed by the OS. Convert narrowly.

## Commands

```powershell
# Deploy the working tree into Blender's add-on folder (default Blender 5.1); restart Blender afterwards
.\Deploy-Addon.ps1 [-BlenderVersion "5.1"] [-Force]

# Build the release zip from HEAD (committed files only) into dist\io_cryengine_importer-<bl_info version>.zip
.\Build-Release.ps1
```

Both zips are gitignored; release zips are attached to GitHub Releases. `bl_info["version"]` in `__init__.py` is the version Build-Release uses.

### Tests

Two kinds, all plain `unittest`, no game data needed (fixtures are tiny synthetic files written to temp folders):

```bash
# Pure-Python suites (bpy is mocked or not imported)
python test_characters.py      # also: test_materials, test_prefabs, test_mech_geometry, test_mech_import_guards,
                               # test_animations, test_terrain_dat, test_placements, test_level_pak, test_mission,
                               # test_terrain, test_converter, test_cryxmlreader, test_dataforge, test_sc_entities,
                               # test_sc_materials, test_socpak, test_mwo_paints, test_mtl_variants, test_wardrobe,
                               # test_clothing_materials, test_unsplitter

# Blender suites: run in background Blender, never in Geoff's session
"/c/Program Files/Blender Foundation/Blender 5.1/blender.exe" -b --factory-startup --python-exit-code 1 --python test_characters_blender.py
                               # also: test_levels_blender, test_instancing_blender, test_prefabs_blender, test_sc_ships_blender,
                               # test_sc_materials_blender, test_material_sets_blender, test_materials_blender, test_cast_blender,
                               # test_mech_import_blender
```

Run every suite before committing. `validate_mech_import.py`, `validate_loadouts.py` and `validate_prefabs.py` check imports against the real data in `D:\depot\MWO` (inside Blender); they're slow sanity checks, not unit tests.

## Code map (`io_cryengine_importer/`)

Modules marked *no bpy* are pure Python and unit-tested without Blender; keep logic there when possible.

| Module | Role |
|---|---|
| `__init__.py` | `bl_info`, operators, preferences (converter path, Install Converter), menus, Mech Rig panel, the modal `AnimationImportModal` |
| `Cryengine_Importer.py` | per-importer entry points (`import_mech`, `import_asset_geometry`, `import_prefab`, `import_level`, `import_character`, `import_character_animations`), `converter_command`, `get_base_dir` |
| `converter.py` | *no bpy.* find the converter, its version, the `.usda` version stamp, what needs (re)converting, installer download, `convert_animations` |
| `conversion.py` | runs a conversion inside an import with Blender's progress bar and the outcome in the report |
| `materials.py` | `.mtl` reading (text or CryXmlB) and node trees: Illum, Mech paint, Glass, Nodraw, UI flipbooks, SC HardSurface/GlassPBR/MeshDecal and the shared "SC Palette" group; rebuilds USD materials from `cryengine:mtl` |
| `sc_materials.py` | *no bpy.* SC HardSurface materials: their layers (from layer `.mtl`s), flags and palette |
| `animations.py` | clip import, retargeting, root motion, NLA path speed |
| `bones.py`, `widgets.py` | mech armature (re-aimed tails, IK controls, bone collections, widgets) |
| `collections.py`, `constants.py` | mech collection tree and names |
| `loadouts.py`, `cockpit.py` | MWO variant weapons; cockpit screens |
| `mwo_paints.py` | MWO camos a mech offers (`PaintStats.xml`) as material sets; paint colours (`ColorStats.xml`) |
| `mtl_variants.py` | sibling `.mtl` variants (`<base>_<suffix>.mtl`, same submaterials) as material sets, one per suffix |
| `material_sets.py` | a host's material sets (alternative `.mtl`s, SC paints with their palette): stored as JSON on the host, `apply` swaps the slots whose `.mtl` some set swaps (by `cryengine_slots`) and back to Default; MWO paint zones and preset colours |
| `prefabs.py` | PrefabsLibrary XML → objects or instances, lights, material overrides; SC nested prefab references and entity archetypes |
| `placements.py` | *no bpy.* flat placement list for prefabs/levels; region filter; `INSTANCES_THRESHOLD` (5,000) |
| `instancing.py` | placements → objects or Geometry Nodes instances |
| `levels.py` | level import orchestration (collection layout in its docstring) |
| `level_pak.py`, `terrain_dat.py`, `mission.py`, `terrain.py` | read `level.pak` in place; decode `terrain.dat`; mission entities; heightmap grid (numpy allowed only in `terrain.py`) |
| `characters.py` | *no bpy.* `.cdf` parsing, facial poses, animation-database lists, facial clip weights |
| `dataforge.py` | *no bpy.* Star Citizen's DataForge database (`Game2.dcb`): records by name or id, read by seeking |
| `sc_entities.py` | *no bpy.* SC entities from DataForge: model (with palette and wear), item ports, default loadout tree (with item types), ship list, hull-internal components, tint palettes |
| `socpak.py` | *no bpy.* SC object containers: `.socpak` files (read past their backslashed zip headers), the brushes, entities and lights a `.soc` places, child containers, unpacking Designer meshes |
| `sc_containers.py` | SC containers: `read_container`, `place_container` (instances or objects; Entities, Lights), the standalone `.socpak` import with children |
| `sc_items.py` | SC items: `convert_models` (with DataForge's `.mtl` for models whose own is missing), `import_model`, `attach` (loadout items on a host's hardpoint bones) |
| `sc_lights.py` | SC container lights as Blender lights; default/emergency state switch (`set_state`) |
| `sc_animations.py` | SC animated parts: a model's clips (its `.chrparams`' databases, reusing current converted clips) as actions; landing gear down/up (`set_landing_gear`) |
| `sc_ship_import.py` | SC ship + default loadout: one converter run, items bone-parented to hardpoints, nested items to their item's bones, `<ship> Components` collection; landing gear legs on their bones (`sc_landing_gear`), clips as actions, gear down; object containers as Geometry Nodes instances (`<ship> <container>`, on the container's bone; prototypes in excluded `<ship> Prototypes`), their entities in `<ship> <container> Entities` and lights in `<ship> <container> Lights`, options **Interiors** and **Lights** |
| `cast.py` | the Cast: characters on a scene-origin empty, placed, dressed, recorded in the `Cast Recipe` JSON text block; `add_character`, `place`, `remove`, `wear`, `take_off`, `outfit`, `wearable`, `rebuild` (plain arguments, for the panel and scripts) |
| `clothing_materials.py` | *no bpy.* KCD2 clothing tints (`ClothingMaterial.xml` with inheritance), the shader's HSV matrix, clothing `.mtl` regions, material atlas files |
| `unsplitter.py` | *no bpy.* find and run DDS-Unsplitter on textures Blender can't read (split, BC4/BC5 SNORM) |
| `wardrobe.py` | *no bpy.* KCD2 clothing catalogue (`CharacterComponent.xml`: pieces, their skins, variants) and equipment slots (`equipment_slot.xml` plus `EXTRA_SLOTS`), slot rules |
| `character_import.py` | character → one armature; physics collection; animation and facial-clip import |
| `import_report.py` | per-item outcomes shown after an import |
| `utilities.py` | `import_usd` (never touches the scene frame range), `cleanup_usd_import`, bone tail maths, transforms, submaterial assignment |
| `CryXmlB/CryXmlReader.py` | binary CryXML (`CryXmlB`) and text XML |

## Converter contract

What the importer relies on from the converter's USD output. Change both sides together.

- **Version stamp:** each `.usda` header carries `doc = "Generated by CgfConverter X.Y.Z"`. `converter.MINIMUM_VERSION` (2.1.2) is the oldest output accepted without reconverting; `ANIMATION_MINIMUM_VERSION` (2.2.0) is needed for `-animdb`. The converter prints its version with `-version`.
- **Invocation:** `cgf-converter <file> -usd -gamedir <game dir> -keepext [-ut]`; many files at once through `@listfile`. Character animations add `-animdb <db>` per chosen database or folder of loose clips (`<folder>/*.caf`; repeatable, wildcards allowed, implies `-anim`).
- **Output names:** `<name>.usda`, except that with `-keepext` (converter 2.2.0) a `.chr`/`.skin` writes `<name>.chr.usda`/`<name>.skin.usda` and its clips `<name>.chr_anim_<clip>.usda`: 351 SC models share a name between a `.chr`/`.skin` and a `.cgf`/`.cga` (`food_grub_1_a`, prop helmets), and one `.usda` overwrote the other. The importer always passes it; `converter.usda_path` is the name it writes, `converter.existing_usda` the one to read (falling back to an old-style `<name>.usda` only when no `.cgf`/`.cga` of that name could have written it, so hand-converted characters still load).
- **Materials:** meshes carry `cryengine:mtl` (game-relative `.mtl` path), `cryengine:submaterialIndex` and `cryengine:submaterialName`. Blender materials are named `<mtl stem>_mtl_<submaterial>` and keep a `cryengine_mtl` property.
- **Animations:** a model with several clips gets one `<stem>_anim_<clip>.usda` per clip beside it (or in `-outputdir`); a single clip stays inside the model's file. Clip files carry `cryengine:additive` and the motion metadata `cryengine:startRotation`, `moveSpeed`, `distance`, etc. Text `.usda` is about 27× its `.dba`; a binary `.usdc` writer was considered and judged not worth it yet.

## Things we've learnt (troubleshooting)

### USD import in Blender 5

- Always import through `utilities.import_usd`; Blender's operator resets the scene frame range otherwise. `cleanup_usd_import` removes the empties USD leaves behind (root, `_materials`, SkelRoot) and per-part skeletons.
- Blender drops USD joints that aren't in the skeleton. KCD2 facial clips animate `FA_POSE_*` and `blend_control_*` joints that aren't bones, so `characters.facial_weights` reads the weights from the `.usda` text instead (weight = translation.x, 0–1).
- Blender 5 actions are layered: curves live in `action.layers[0].strips[0].channelbags[…].fcurves`. `action.fcurve_ensure_for_datablock(id, path)` raises unless the action is assigned to that datablock first: assign, build the curves, restore the previous action.
- Blender 5 binds an action to an object through a *slot*, found by name. A clip's slot comes out of the USD import named after the clip's own skeleton (e.g. `OBmale`), so picking it in the Action Editor would bind nothing (NLA strips still bind). `retarget_action` renames the slots after the target armature; keep that. Facial actions get their Key's slot when they're built.

### Animation retargeting

- The converter's skeletons are game-faithful; Blender-specific fixes belong in the importer (like Blender's glTF importer), not in converter output.
- Mech armatures are rebuilt by `bones.import_armature` (tails re-aimed, rolls zeroed), so `animations.retarget_action` conjugates every key: `c⁻¹·q·c` with `c = anim_rest⁻¹ @ mech_rest`.
- Character armatures keep the USD rest pose, so `c` is the identity; `retarget_action` skips any bone with `|w|` within `SAME_REST` of 1. That took a KCD2 clip from 3.6 s to 0.2 s.
- MWO walk clips hold Bip01 at −90° about Z and the pelvis at +90°: never reset the root to rest. Mechs face +Y in model space.
- Root-motion direction: on some mechs the root keys are sideways, on others the converter's metadata is. `animations.pick_travel` picks whichever candidate matches the planted feet. Don't treat either source as authoritative.
- Additive clips are deltas in Bip01's frame; on the bind pose hit reactions roll instead of pitching. Geoff treats that as authored.
- The Mech importer's real clip path is the modal `AnimationImportModal` in `__init__.py`, not `import_all_animations_from_files`: change and test both.

### Importing into a busy scene

- An import touches only the objects it makes: users import a mech beside a level and a ship. The Mech importer used to take the file's first armature as its rig and sort every object in the file by name (an Adder took the Aurora's cooler as its rig and moved the ship's laser barrels and River City's damaged cars into its collections). `bones.import_armature` returns the armature, `import_mech` passes it and its new objects (`set(bpy.data.objects)` before/after) to every step, and loadouts find parts among those by name, `.NNN` suffix allowed. Never look an armature or object up file-wide (`find_armature_in_objects(bpy.data.objects)`, `bpy.data.objects.get(name)`). Not handled yet: the Mech collections are found by name, so a second mech shares the first's. The collections the Mech importer hides (Weapons, Variants/<variant>, Damaged Parts, Cockpit, Widgets, Empties) get both the outliner eye closed and `hide_render`: renders ignore the eye (an Atlas once rendered with all 211 weapons).

### Characters (KCD2 is the reference game)

- KCD2 NPC heads have no `.cdf`, so the importer also takes a lone `.skin`/`.chr`. Henry's own head `.skin` isn't shipped.
- Facial poses (`<head>_poses.xml`) are SSDR joint deltas, bone-local, `DeltaR` as XYZ Euler; they become shape keys with the `FA_POSE_` prefix dropped.
- `CA_FACE` attachments are skipped and reported (legacy, Crysis only). Physics proxies (`CA_PROX`/`PROW`/`CLOTH*`) go to an excluded `<name> Physics` collection.
- A `.cdf` may assign a placeholder material (KCD2's knight uses `preview.mtl`): that's what **Material Overrides** off is for.
- The armature stores its `.chr` path in the `cryengine_chr` custom property; the animation operator finds the `.chrparams` beside it. `.chrparams` `$TracksDatabase` entries may be wildcards (`Animations\humans\male\*.dba`); KCD2's male lists 269 databases plus `facials.dba`.

### Levels

- `level.pak` paths are relative to the level folder. Brushes inside the pak (`%level%/Brush/N.cgf`) are extracted next to it and converted; the importer then looks for `Levels/<level>/brush/N.usda`.
- `_occlusion_*` and `_physics_proxy_*` meshes are real geometry the game never draws: filtered by name. Collision proxies, HiddenInGame and editor/nodraw entities go to excluded *Hidden In Game*; destroyed models to excluded *Destroyed*; ambient lights are skipped.
- KCD2's `terrain.dat` (v29) body isn't decoded yet.
- Known converter crash: `rivercity_blocks_plateauzone_03_lot_b.cgf` fails with a UTF-8 "output char buffer is too small" error.

### Binary XML

- `CryXmlB` strings are NUL-terminated UTF-8: `read_c_string` reads the bytes, then decodes them whole (bytes that aren't UTF-8 become U+FFFD). Star Citizen's vehicle XML has non-ASCII text, even inside numbers: the Gladius' has `51501.51` followed by an invisible U+202C, which `float()` rejects, so strip it before converting.

### Star Citizen materials

- Ships are mostly `HardSurface`: no textures of their own, but `<MatLayers>` naming layer `.mtl`s (`Shader="Layer"`: TexSlot1 diff, 2 ddna, 6 spec, 7 detail, 8 blend/height). Primary always, Wear on ~70%, Secondary rarely (220 of 13,814). A layer's `PaletteTint` 1–3 tints it by palette entry A–C. The root `.mtl`'s `DefaultPalette` names the palette; the ship's DataForge palette and `Wear` fill the shared "SC Palette <name>" group.
- What the vertex colours mean was read off the Gladius, not documented: red = cavity AO, alpha (`displayOpacity`) = edge-wear mask, green and blue unknown. They're constants (`SC_AO_CHANNEL`, `SC_WEAR_MASK`); the wear blend ("SC Wear Blend") is an approximation. Converter output before 2.2.0 has broken vertex colours (divided by 255 twice, alpha dropped).
- SC textures ship split (`.dds` header + `.dds.N` mips, `.dds.Na` alpha). Blender reads split files as black or not at all, so they must be combined (`-ut`); 2.2.0 combines every layer's textures, not only those in the USD. A combined `_ddna` keeps its gloss in a sibling `_ddna_gloss.dds`.
- `Illum` maps are named by slot (TexSlot1 diffuse, 2 normal, 4 specular), as in the converter's `Texture.cs`. `GlassPBR`'s `Diffuse` is its tint (`%USE_TINT_PALETTE`: the palette's glass colour). `MeshDecal`s whose map is a runtime texture (`$RenderToTexture`, `$TintPaletteDecal`) are left invisible.
- `LayerBlend_V2` (6,291 ship materials: components, blades, weapons, missile parts) has HardSurface's layer format but 4 base and 4 wear layers, picked by a blend map (TexSlot12), a wear map (TexSlot11) and vertex data (`%WEAR_DIRT_AO_VERTEX`). Only its first base layer is drawn yet.
- Some items' models name a `.mtl` that doesn't exist (the KLWE repeater asks for `KLWE_las_rep_s1_3`; DataForge names `KLWE_las_rep_s1-3.mtl`). The converter then writes placeholder materials (`material<i>`: a `submaterialIndex`, no `cryengine:mtl`). After the usual run, `sc_items.convert_models` converts such models again with the converter's `-mtl <DataForge .mtl>` (one run per `.mtl`, since `-mtl` applies to the whole run), so they get the real materials and `-ut` combines their textures (the Pisces' KLWE repeater). Without a converter, the import still fills placeholder slots from DataForge's `.mtl` by index.

- `.mtl` texture paths starting `./` are relative to the `.mtl`'s folder (3,761 of KCD2's 4,831 text `.mtl`s; none in MWO or SC). `materials.read_material(material_xml, mtl)` makes them full (before that they came in as the warning texture); pass the `.mtl` wherever a `<Material>` is read.

### Legacy specular (backlog, 2026-12-19)

- MWO's Illum materials use CryEngine 3's older specular model, but the importer reads every game's `Specular` as physically based F0 (KCD2: median 0.038, never above 1). MWO's median is 0.415, with 63 values above 1 (up to 4.0) and `Shininess` exponents around 110: a highlight strength and a Phong-style exponent. Read as F0, MWO materials come out about 10× too reflective (buildings look metallic), and a bright spec map times `Specular` > 1 hits the IOR cap: the River City ship's helipad (`radar_tile`, 1.24 × its own `_sdf`) is a mirror. MWO's `Illum.ext` also has flags we ignore: `%GLOSS_DIFFUSEALPHA` (specular mask in diffuse alpha), `%GLOSS_MAP` (separate gloss texture). Its `Shaders.pak` holds only `.ext` files (code is compiled), so any mapping is an approximation. Geoff put it in the backlog (how to tell the games apart isn't settled); the importer has no game detection yet.

### Illum blend layers

- `%BLENDLAYER` on Illum (409 MWO submaterials, mostly snow/moss/sulphur variants; 117 add `BLENDLAYER_BLENDALONGZ`): a second diffuse in `Custom` and its normal map in `[1] Custom`, tiled by `BlendLayer2Tiling`, shown by vertex alpha (`displayOpacity`) through the shared "CryEngine Blend Layer" group: `clamp(alpha^BlendFalloff × BlendFactor)`, times the upward-facing normal's Z when along Z. The engine's formula isn't available: this is an approximation, judged by renders (snow settles on a wall's tops, sides stay bare; 83% of that wall's vertices are at the unpainted alpha 1). The layer needs converter 2.2.0 output: older `.usda`s drop vertex alpha, so the layer never shows.
- The `Mech` shader's `%BLENDLAYER` (10,238 MWO submaterials, every mech body) is a runtime damage/dirt layer: left out.

### Paths

Everything assumes an extracted game for now, but importing straight from `.pak`s is the long-term goal. So: keep paths game-relative (the same in a pak or on disk), never bake absolute OS paths into converter output, and read game files through one resolver so a pak-backed one can replace it later. The game root is found by `get_base_dir()` walking up from the input file.

## Conventions

- PEP 8. Docstrings say what a function is for; comments explain why, not what.
- Report problems through `ImportReport` (shown after the import) rather than raising; `wm.display_message` remains for older paths.
- Enter edit/pose mode explicitly (`bpy.ops.object.mode_set`) and set the active object before bone work.
