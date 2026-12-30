"""Star Citizen object containers for tests: .socpak zips like the game's and .soc files with
brush and decal records. No bpy."""

import struct
import zipfile


def write_socpak(path, files):
    """A zip like the game's: entries in folders have backslashes in their local headers."""
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED if len(data) > 8 else zipfile.ZIP_STORED)
    raw = bytearray(open(path, "rb").read())
    for name in files:
        if "/" in name:
            at = raw.index(name.encode())  # the first occurrence is the local header's
            raw[at:at + len(name)] = name.replace("/", "\\").encode()
    open(path, "wb").write(bytes(raw))


def name_slots(names):
    return b"".join(n.encode().ljust(256, b"\0") for n in names)


BOX = struct.pack("<6d", -1, -1, -1, 1, 1, 1)


def brush_record(index, matrix, tail=b"\0" * 32):
    """A brush: lead 1, bounding box, type word, model index, 3x4 matrix, then a tail whose length varies."""
    return (struct.pack("<I", 1) + BOX + struct.pack("<I4sHH", 0, bytes.fromhex("0830b8a0"), index, 0x6464)
            + struct.pack("<12d", *matrix) + bytes(16) + tail)


def decal_record(material, quat, position, radius, depth=126, priority=16):
    """A decal: lead 16, bounding box, rotation (x, y, z, w), position and radius, then its material's index,
    a flag, its depth (a byte: 126 is 0.5) and its priority."""
    return (struct.pack("<I", 16) + BOX + struct.pack("<I4sHH", 0, bytes(4), 0, 0x6464)
            + struct.pack("<8d", *quat, *position, radius) + struct.pack("<HBBI", material, 0, depth, priority))


def soc_file(models, records, materials=(), palettes=(), entities=None):
    """A CrCh .soc holding an IncludedObjects chunk (0x10), and an entity chunk (0x4) if entities
    (its XML, as bytes) is given."""
    body = b"".join(records)
    chunk = (struct.pack("<II", 0, len(models)) + name_slots(models)
             + struct.pack("<HH", len(materials), len(palettes)) + name_slots(materials) + name_slots(palettes)
             + bytes(28) + struct.pack("<I", len(body)) + body)
    chunks = [(0x10, chunk)] + ([(0x4, entities)] if entities is not None else [])
    offset = 16 + 16 * len(chunks)
    table, body = b"", b""
    for i, (kind, data) in enumerate(chunks):
        table += struct.pack("<HHIII", kind, 1, i + 1, len(data), offset + len(body))
        body += data
    return struct.pack("<4sIII", b"CrCh", 0x746, len(chunks), 16) + table + body


IDENTITY = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)


def entities(*xml):
    """A .soc entity chunk (text XML) holding these <Entity> elements."""
    return ("<Entities>" + "".join(xml) + "</Entities>").encode()


def light_xml(kind, default, emergency, temperature=False, active=True, fov=90.0, shadows=False,
              texture="textures/lights/a.dds"):
    """A light's EntityComponentLight; default/emergency: (intensity, (r, g, b), temperature)."""
    def state(tag, values):
        return (f'<{tag} intensity="{values[0]}" temperature="{values[2]}">'
                f'<color r="{values[1][0]}" g="{values[1][1]}" b="{values[1][2]}"/></{tag}>')
    return (f'<EntityComponentLight __type="LightComponentParams" active="{int(active)}" lightType="{kind}" '
            f'useTemperature="{int(temperature)}">'
            '<sizeParams lightRadius="4.0" bulbRadius="0.05" planeWidth="0.5" planeHeight="2.0"/>'
            + state("defaultState", default) + state("auxiliaryState", (9, (1, 1, 1), 6600))
            + state("emergencyState", emergency)
            + f'<projectorParams texture="{texture}" FOV="{fov}"/>'
            + f'<shadowParams shadowCasting="{int(shadows)}"/></EntityComponentLight>')


OFF = (0.0, (1, 1, 1), 6600)
LIGHT_GROUP = ('<Entity Name="LightGroup_Bridge" Pos="10,0,0" EntityClass="LightGroup"><PropertiesDataCore/>'
               '<EntityComponentLightGroup><BakedInLights>'
               '<Light EntityCryGUID="1">' + light_xml("Projector", (0.5, (0.1, 0.2, 0.5), 15000), OFF, fov=140.0, shadows=True,
                                                      texture="textures/lights/generic/spot_075.dds")
               + '<RelativeXForm rotation="0.70710678,0.70710678,0,0" translation="0,2,3"/></Light>'
               '<Light EntityCryGUID="2">' + light_xml("Planar", OFF, OFF)
               + '<RelativeXForm rotation="1,0,0,0" translation="0,0,0"/></Light>'
               '<Light EntityCryGUID="3">' + light_xml("Planar", OFF, (2.0, (0.9, 0.3, 0.1), 6600))
               + '<RelativeXForm rotation="1,0,0,0" translation="1,0,0"/></Light>'
               '</BakedInLights></EntityComponentLightGroup></Entity>')
LONE_LIGHT = ('<Entity Name="Light-626" Pos="3,0,1" EntityClass="Light"><PropertiesDataCore>'
              + light_xml("SoftOmni", (0.01, (0.2, 0.2, 0.1), 2000), OFF, temperature=True, active=False)
              + '</PropertiesDataCore></Entity>')
