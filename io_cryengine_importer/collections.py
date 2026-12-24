import os
import bpy
from . import constants

def create_collection(collection_name, as_child_of=""):
    if collection_name not in bpy.data.collections.keys():
        collection = bpy.data.collections.new(collection_name)
        if as_child_of != "":
            if as_child_of in bpy.data.collections.keys():
                col = bpy.data.collections[as_child_of]
                col.children.link(collection)
        return collection


# Mechs' collections are found by these tags, never by name: a scene holds several mechs (two Adders
# are Adder and Adder.001), and users rename collections.
MECHS_TAG = "cryengine_mechs"       # The one collection holding every mech
MECH_TAG = "cryengine_mech"         # A mech's own collection, named after its armature
PART_TAG = "cryengine_mech_part"    # Its Weapons, Variants...: the constants.*_COLLECTION it is
VARIANT_TAG = "cryengine_variant"   # A variant's collection under Variants: the variant (ADR-A)
MECH_PARTS = (constants.WIDGETS_COLLECTION, constants.EMPTIES_COLLECTION, constants.WEAPONS_COLLECTION,
              constants.DAMAGED_PARTS_COLLECTION, constants.VARIANTS_COLLECTION, constants.COCKPIT_COLLECTION)
# Showcase geometry, hidden after import. Variants stays shown: a parent's hide reaches its
# children, and clicking a variant's eye shows just its weapons (one-click loadout preview).
HIDDEN_PARTS = (constants.WIDGETS_COLLECTION, constants.EMPTIES_COLLECTION, constants.WEAPONS_COLLECTION,
                constants.DAMAGED_PARTS_COLLECTION, constants.COCKPIT_COLLECTION)


def _collection(collection):
    return bpy.data.collections[collection] if isinstance(collection, str) else collection


def _find_layer_collection(layer_collection, collection):
    """The layer collection showing collection (a collection or its name), or None."""
    if layer_collection.collection == collection or layer_collection.collection.name == collection:
        return layer_collection
    for child in layer_collection.children:
        result = _find_layer_collection(child, collection)
        if result is not None:
            return result
    return None


def hide_in_view_layer(collection):
    """Close the outliner eyeball for a collection (or its name) in the active view layer
    without disabling it (so the eye stays clickable, not greyed out), and keep
    it out of renders, which ignore the eye (showing it again takes both icons)."""
    collection = _collection(collection)
    collection.hide_render = True
    layer = _find_layer_collection(bpy.context.view_layer.layer_collection, collection)
    if layer is not None:
        layer.hide_viewport = True

def add_collection_to_parent(parent_collection, child_collection):
    parent_collection.children.link(child_collection)

def link_object_to_collection(object, collection):
    """Link object into collection (a collection or its name)."""
    collection = _collection(collection)
    if object.name in [o.name for o in collection.objects]:
        return
    collection.objects.link(object)

def unlink_object_except_from_collection(object, collection):
    collection = _collection(collection)
    for other in object.users_collection:
        if other != collection:
            other.objects.unlink(object)

def move_object_to_collection(object, collection, include_children=True):
    """Make collection (a collection or its name) the object's only collection."""
    collection = _collection(collection)
    if object.name not in [o.name for o in collection.objects]:
        collection.objects.link(object)
    unlink_object_except_from_collection(object, collection)

def get_collection_object(collection_name):
    if collection_name in bpy.data.collections.keys():
        return bpy.data.collections[collection_name]

def mechs_collection():
    """The scene's collection of mechs (found by its tag, so a renamed one is still it), made if missing."""
    mechs = next((c for c in bpy.data.collections if c.get(MECHS_TAG)), None)
    if mechs is None:
        mechs = bpy.data.collections.new(constants.MECHS_COLLECTION)
        mechs[MECHS_TAG] = True
    scene = bpy.context.scene.collection
    if mechs not in scene.children_recursive:
        scene.children.link(mechs)
    return mechs

def _new(name, parent, tag, value):
    collection = bpy.data.collections.new(name)
    collection[tag] = value
    parent.children.link(collection)
    return collection

def set_up_collections(file_path, armature):
    """Name the mech's armature after the mech (the .cdf's name: Adder, then Adder.001) and give it
    a collection of its own under Mechs, named after it, holding it and its part collections
    (Adder Weapons, Adder Variants/Adder ADR-A...). Returns the mech's collection."""
    armature.name = os.path.splitext(os.path.basename(file_path))[0].capitalize()
    root = _new(armature.name, mechs_collection(), MECH_TAG, True)
    move_object_to_collection(armature, root)
    for kind in MECH_PARTS:
        _new(f"{root.name} {kind}", root, PART_TAG, kind)
    variants = get_variant_names(file_path)
    for variant in variants:
        _new(f"{root.name} {variant}", mech_part(armature, constants.VARIANTS_COLLECTION), VARIANT_TAG, variant)
    # Collection-level hides drive what shows; objects' own eyes stay open
    for kind in HIDDEN_PARTS:
        hide_in_view_layer(mech_part(armature, kind))
    for variant in variants:
        hide_in_view_layer(mech_variant(armature, variant))
    return root

def mech_root(armature):
    """The mech's own collection, or None (not a mech's armature)."""
    return next((c for c in armature.users_collection if c.get(MECH_TAG)), None)

def mech_part(armature, kind):
    """The mech's collection of kind (constants.WEAPONS_COLLECTION...), or None."""
    root = mech_root(armature)
    return next((c for c in root.children if c.get(PART_TAG) == kind), None) if root else None

def mech_variant(armature, variant):
    """The mech's collection for the variant (ADR-A), or None."""
    variants = mech_part(armature, constants.VARIANTS_COLLECTION)
    return next((c for c in variants.children if c.get(VARIANT_TAG) == variant), None) if variants else None

def set_up_asset_collections():
    create_collection(constants.WIDGETS_COLLECTION)
    create_collection(constants.EMPTIES_COLLECTION)

def get_variant_names(file_path):
    mdf_files = []
    directory = os.path.dirname(file_path)
    for file in os.listdir(directory):
        if file.endswith(".mdf"):
            file_name_without_extension = os.path.splitext(file)[0].upper()
            mdf_files.append(file_name_without_extension)
    return mdf_files
