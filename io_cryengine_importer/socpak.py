"""Star Citizen object containers (.socpak): zips of .soc files (the placed content) and an
.xml (layers, tags, item ports). No bpy."""

import struct
import zipfile
import zlib

LOCAL_HEADER_SIZE = 30


def read_socpak(path, suffixes=(".soc", ".xml")):
    """{name: bytes} for the files in the .socpak whose names end with one of suffixes.
    Entries are read straight from their local headers: the game writes those names with
    backslashes, which zipfile refuses as not matching the central directory."""
    files = {}
    with zipfile.ZipFile(path) as z, open(path, "rb") as f:
        for info in z.infolist():
            if not info.filename.lower().endswith(suffixes):
                continue
            f.seek(info.header_offset)
            name_length, extra_length = struct.unpack("<HH", f.read(LOCAL_HEADER_SIZE)[26:30])
            f.seek(info.header_offset + LOCAL_HEADER_SIZE + name_length + extra_length)
            data = f.read(info.compress_size)
            files[info.filename] = zlib.decompress(data, -15) if info.compress_type == zipfile.ZIP_DEFLATED else data
    return files
