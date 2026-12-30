"""Writes small DataForge (.dcb, version 6 or 8) files, so the reader is tested without
Star Citizen's 300 MB Game2.dcb."""

import struct
from dataclasses import dataclass, field

BOOLEAN, INT32, BYTE, STRING, SINGLE, GUID = 0x01, 0x04, 0x06, 0x0A, 0x0B, 0x0E
CLASS, STRONG_POINTER, REFERENCE = 0x10, 0x110, 0x310

POOLS = ("bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "f32", "f64", "guid",
         "string", "locale", "enum", "strong", "weak", "reference", "enumoption")
_POOL_OF = {BOOLEAN: "bool", INT32: "i32", BYTE: "u8", STRING: "string", SINGLE: "f32", GUID: "guid",
            STRONG_POINTER: "strong", REFERENCE: "reference"}


@dataclass(frozen=True)
class Prop:
    name: str
    data_type: int
    struct: int = -1
    array: bool = False


@dataclass(frozen=True)
class Ptr:
    """A strong pointer to an instance added with DataForgeBuilder.instance."""
    struct: int
    index: int


@dataclass(frozen=True)
class Ref:
    """A reference to a record by id (text form)."""
    id: str


@dataclass(frozen=True)
class Arr:
    """An array property's elements: scalars, Ptr, Ref, or tuples for a class array."""
    items: tuple


def guid_bytes(text):
    """A record id as stored: two little-endian halves of the text form."""
    hexed = text.replace("-", "")
    return struct.pack("<QQ", int(hexed[:16], 16), int(hexed[16:], 16))


class _Strings:
    def __init__(self):
        self.data = bytearray()
        self.offsets = {}

    def offset(self, s):
        if s not in self.offsets:
            self.offsets[s] = len(self.data)
            self.data += s.encode("utf-8") + b"\0"
        return self.offsets[s]


@dataclass
class DataForgeBuilder:
    structs: list = field(default_factory=list)      # (name, parent, props)
    instances: list = field(default_factory=list)    # per struct: list of value tuples
    records: list = field(default_factory=list)      # (name, struct, id, instance)

    def struct(self, name, *props, parent=-1):
        self.structs.append((name, parent, props))
        self.instances.append([])
        return len(self.structs) - 1

    def instance(self, struct_index, *values):
        """Adds an instance (values for every property, parents' first); returns its index."""
        self.instances[struct_index].append(values)
        return len(self.instances[struct_index]) - 1

    def record(self, name, struct_index, record_id, *values, file_name=None):
        file_name = file_name or f"libs/foundry/records/{name.lower()}.xml"
        self.records.append((name, struct_index, record_id, self.instance(struct_index, *values), file_name))

    def _props(self, s):
        name, parent, props = self.structs[s]
        return (self._props(parent) if parent >= 0 else ()) + tuple(props)

    def _size(self, s):
        sizes = {BOOLEAN: 1, INT32: 4, BYTE: 1, STRING: 4, SINGLE: 4, GUID: 16, STRONG_POINTER: 8, REFERENCE: 20}
        return sum(8 if p.array else self._size(p.struct) if p.data_type == CLASS else sizes[p.data_type]
                   for p in self._props(s))

    def build(self, version=6):
        values, names = _Strings(), _Strings()
        pools = {p: bytearray() for p in POOLS}
        counts = dict.fromkeys(POOLS, 0)

        # Class arrays add instances (to any struct) while encoding: go until none are new.
        encoded = [[] for _ in self.structs]
        added = True
        while added:
            added = False
            for s in range(len(self.structs)):
                while len(encoded[s]) < len(self.instances[s]):
                    encoded[s].append(self._encode(s, self.instances[s][len(encoded[s])], values, pools, counts))
                    added = True

        struct_names = [names.offset(s[0]) for s in self.structs]
        prop_names = [names.offset(p.name) for s in self.structs for p in s[2]]
        record_names = [(names.offset(r[0]), values.offset(r[4])) for r in self.records]

        out = bytearray(struct.pack("<II4H", 0, version, 0, 0, 0, 0))
        out += struct.pack("<5I", len(self.structs), len(prop_names), 0, len(self.structs), len(self.records))
        out += struct.pack(f"<{len(POOLS)}I", *(counts[p] for p in POOLS))
        out += struct.pack("<II", len(values.data), len(names.data))
        first = 0
        for s, (_, parent, props) in enumerate(self.structs):
            out += struct.pack("<IIHHI", struct_names[s], 0xFFFFFFFF if parent < 0 else parent, len(props), first, 0)
            first += len(props)
        props = [p for s in self.structs for p in s[2]]
        for p, name in zip(props, prop_names):
            out += struct.pack("<IHHHH", name, max(p.struct, 0), p.data_type, 1 if p.array else 0, 0)
        for s in range(len(self.structs)):
            out += struct.pack("<II", len(self.instances[s]), s)
        for (name, s, record_id, index, _), (name_off, file_off) in zip(self.records, record_names):
            out += struct.pack("<II", name_off, file_off)
            if version == 8:
                out += struct.pack("<I", 0xDEADBEEF)  # SC 5.0's extra record field, meaning unknown
            out += struct.pack("<I", s) + guid_bytes(record_id)
            out += struct.pack("<HH", index, self._size(s))
        for p in POOLS:
            out += pools[p]
        out += values.data + names.data
        for rows in encoded:
            for row in rows:
                out += row
        return bytes(out)

    def _encode(self, s, row_values, values, pools, counts):
        row = bytearray()
        for prop, value in zip(self._props(s), row_values):
            if prop.array:
                if prop.data_type == CLASS:
                    first = len(self.instances[prop.struct])
                    self.instances[prop.struct].extend(value.items)
                    row += struct.pack("<II", len(value.items), first)
                else:
                    pool = _POOL_OF[prop.data_type]
                    row += struct.pack("<II", len(value.items), counts[pool])
                    for item in value.items:
                        pools[pool] += _value(prop.data_type, item, values)
                        counts[pool] += 1
            elif prop.data_type == CLASS:
                row += self._encode(prop.struct, value, values, pools, counts)
            else:
                row += _value(prop.data_type, value, values)
        return bytes(row)


def _value(data_type, value, values):
    if data_type == BOOLEAN:
        return struct.pack("<?", value)
    if data_type == INT32:
        return struct.pack("<i", value)
    if data_type == BYTE:
        return struct.pack("<B", value)
    if data_type == STRING:
        return struct.pack("<I", values.offset(value))
    if data_type == SINGLE:
        return struct.pack("<f", value)
    if data_type == GUID:
        return guid_bytes(value)
    if data_type == STRONG_POINTER:
        return struct.pack("<II", value.struct, value.index) if value else struct.pack("<II", 0xFFFFFFFF, 0xFFFFFFFF)
    if data_type == REFERENCE:
        return struct.pack("<I", 0) + (guid_bytes(value.id) if value else bytes(16))
    raise ValueError(f"data type {data_type:#x}")
