"""DDS-Unsplitter (github.com/Markemp/DDS-Unsplitter): combines textures CryEngine splits into a header
and mip files, and turns BC4/BC5 SNORM textures into UNORM ones, neither of which Blender can read.
The converter combines the textures its materials name; this is for the others (KCD2's material atlas).
Pure Python."""

import os
import shutil
import struct
import subprocess

EXE_NAME = "DDS-Unsplitter.exe"
DOWNLOAD_URL = "https://github.com/Markemp/DDS-Unsplitter/releases"
SNORM_FORMATS = {81, 84}  # DXGI BC4_SNORM, BC5_SNORM


def find(preferred="", which=shutil.which):
    """DDS-Unsplitter's path: the preference, then PATH. None if neither exists."""
    return next((p for p in (preferred, which(EXE_NAME)) if p and os.path.isfile(p)), None)


def needs_fixing(path):
    """Whether the texture at path is split (its first mip file is bigger than it, or it's missing
    and its header is in path.0: Crysis 3's) or SNORM."""
    if not os.path.isfile(path):
        return os.path.isfile(path + ".0") and os.path.isfile(path + ".1")
    try:
        with open(path, "rb") as f:
            header = f.read(148)
        size = os.path.getsize(path)
    except OSError:
        return False
    if os.path.isfile(path + ".1") and size < os.path.getsize(path + ".1"):
        return True
    return header[84:88] == b"DX10" and len(header) >= 132 and struct.unpack("<I", header[128:132])[0] in SNORM_FORMATS


def run(command, paths):
    """Fix each texture in place with command (a list: DDS-Unsplitter's path); returns those that failed,
    including any still unreadable afterwards (versions before 1.2.0 don't convert SNORM)."""
    failed = []
    for path in paths:
        result = subprocess.run([*command, path], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode != 0 or needs_fixing(path):
            failed.append(path)
    return failed
