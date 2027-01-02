"""Reads Star Citizen's DataForge database (Game2.dcb, version 6, or 8 since SC 5.0). No bpy.

Only the definitions and the record list are parsed up front; a record's values are read by
seeking to its row, so a lookup touches a few KB of the 300 MB. Open the file with
`open_dataforge`, which memory-maps it.

Layout: header (counts), struct/property/enum definitions, data mappings (instances per
struct), records, value pools (arrays and pointers point into these), two string tables
(values and file names; type, property and record names), then every struct's instances as
fixed-size rows, struct by struct in mapping order.
"""

import mmap
import struct
import uuid
from dataclasses import dataclass

NO_STRUCT = 0xFFFFFFFF

BOOLEAN, SBYTE, INT16, INT32, INT64 = 0x01, 0x02, 0x03, 0x04, 0x05
BYTE, UINT16, UINT32, UINT64 = 0x06, 0x07, 0x08, 0x09
STRING, SINGLE, DOUBLE, LOCALE, GUID, ENUM = 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F
CLASS, STRONG_POINTER, WEAK_POINTER, REFERENCE = 0x10, 0x110, 0x210, 0x310

# Value pools in file order: (data type, element size).
_POOLS = ((BOOLEAN, 1), (SBYTE, 1), (INT16, 2), (INT32, 4), (INT64, 8), (BYTE, 1), (UINT16, 2),
          (UINT32, 4), (UINT64, 8), (SINGLE, 4), (DOUBLE, 8), (GUID, 16), (STRING, 4), (LOCALE, 4),
          (ENUM, 4), (STRONG_POINTER, 8), (WEAK_POINTER, 8), (REFERENCE, 20), (None, 4))
_POOL_SIZE = {t: size for t, size in _POOLS if t}
_INLINE_SIZE = dict(_POOL_SIZE)
_SCALAR = {BOOLEAN: "?", SBYTE: "b", INT16: "h", INT32: "i", INT64: "q", BYTE: "B",
           UINT16: "H", UINT32: "I", UINT64: "Q", SINGLE: "f", DOUBLE: "d"}


@dataclass(frozen=True)
class Record:
    """A named, top-level instance with an id other records refer to."""
    name: str
    file_name: str
    type_name: str
    id: uuid.UUID
    struct_index: int
    instance_index: int


@dataclass(frozen=True)
class Reference:
    """A reference to another record, by id (look it up with find_id)."""
    record_id: uuid.UUID


@dataclass(frozen=True)
class WeakPointer:
    """Left unresolved, because weak pointers may form cycles."""
    type_name: str
    instance_index: int


@dataclass(frozen=True)
class Object:
    """A struct instance's values by property name, parents' properties first."""
    type_name: str
    properties: dict

    def __getitem__(self, name):
        return self.properties[name]

    def get(self, name, default=None):
        return self.properties.get(name, default)


def read_guid(b):
    """A record id as the game writes it: two little-endian halves of the text form."""
    high, low = struct.unpack_from("<QQ", b)
    return uuid.UUID(int=(high << 64) | low)


def open_dataforge(path):
    """Memory-maps a .dcb; close the returned DataForge when done."""
    with open(path, "rb") as f:
        return DataForge(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))


class DataForge:
    """A DataForge file over a buffer (bytes or a memory map)."""

    def __init__(self, data):
        self.data = data
        version = struct.unpack_from("<I", data, 4)[0]
        if version not in (6, 8):
            raise ValueError(f"DataForge version {version} isn't supported (only 6 and 8)")
        counts = struct.unpack_from("<24I", data, 16)
        n_structs, n_props, n_enums, n_mappings, n_records = counts[:5]
        values_len, names_len = struct.unpack_from("<II", data, 112)

        at = 120
        self._structs = list(struct.iter_unpack("<IIHHI", data[at:at + n_structs * 16]))
        at += n_structs * 16
        self._props = list(struct.iter_unpack("<IHHHH", data[at:at + n_props * 12]))
        at += n_props * 12 + n_enums * 8
        mappings = list(struct.iter_unpack("<II", data[at:at + n_mappings * 8]))
        at += n_mappings * 8
        # Version 8 records have a field of unknown meaning after the file name
        record_format = "<IIxxxxI16sHH" if version == 8 else "<III16sHH"
        size = struct.calcsize(record_format)
        raw_records = list(struct.iter_unpack(record_format, data[at:at + n_records * size]))
        at += n_records * size

        self._pool_offsets = {}
        for (data_type, size), count in zip(_POOLS, counts[5:]):
            if data_type:
                self._pool_offsets[data_type] = at
            at += count * size
        self._values_at = at
        self._names_at = at + values_len
        at = self._names_at + names_len

        self._sizes = {}
        self._struct_offsets = {}
        for count, s in mappings:
            self._struct_offsets.setdefault(s, at)
            at += count * self._size(s)

        self.records = [Record(self._name(r[0]), self._value(r[1]), self._name(self._structs[r[2]][0]),
                               read_guid(r[3]), r[2], r[4]) for r in raw_records]
        self._by_name = None
        self._by_id = None

    def close(self):
        if hasattr(self.data, "close"):
            self.data.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def find(self, name):
        """The record with this name (e.g. "EntityClassDefinition.AEGS_Gladius"), any case."""
        if self._by_name is None:
            self._by_name = {}
            for r in self.records:
                self._by_name.setdefault(r.name.lower(), r)
        return self._by_name.get(name.lower())

    def find_id(self, record_id):
        """The record with this id (a UUID or its text form, any case)."""
        if self._by_id is None:
            self._by_id = {}
            for r in self.records:
                self._by_id.setdefault(r.id, r)
        if not isinstance(record_id, uuid.UUID):
            record_id = uuid.UUID(record_id)
        return self._by_id.get(record_id)

    def read(self, record):
        """A record's values, following strong pointers; references stay as ids."""
        return self._instance(record.struct_index, record.instance_index)

    def pointed(self, record, name, type_name):
        """The objects of type type_name that record's array of pointers called name points to, reading nothing else."""
        at = self._struct_offsets[record.struct_index] + record.instance_index * self._size(record.struct_index)
        for prop_name, prop_struct, data_type, conversion, _ in self._all_props(record.struct_index):
            if conversion and data_type == STRONG_POINTER and self._name(prop_name) == name:
                count, first = struct.unpack_from("<II", self.data, at)
                base = self._pool_offsets[STRONG_POINTER] + first * 8
                pointers = struct.iter_unpack("<II", self.data[base:base + count * 8])
                return [self._instance(s, i) for s, i in pointers
                        if s != NO_STRUCT and self._name(self._structs[s][0]) == type_name]
            at += 8 if conversion else self._size(prop_struct) if data_type == CLASS else _INLINE_SIZE[data_type]
        return []

    def _instance(self, s, index):
        return self._struct(s, self._struct_offsets[s] + index * self._size(s))

    def _struct(self, s, at):
        values = {}
        for name, prop_struct, data_type, conversion, _ in self._all_props(s):
            key = self._name(name)
            if conversion:
                count, first = struct.unpack_from("<II", self.data, at)
                values[key] = self._array(prop_struct, data_type, count, first)
                at += 8
            elif data_type == CLASS:
                values[key] = self._struct(prop_struct, at)
                at += self._size(prop_struct)
            else:
                values[key] = self._read_value(data_type, at)
                at += _INLINE_SIZE[data_type]
        return Object(self._name(self._structs[s][0]), values)

    def _array(self, prop_struct, data_type, count, first):
        if data_type == CLASS:
            return [self._instance(prop_struct, first + i) for i in range(count)]
        size = _POOL_SIZE[data_type]
        base = self._pool_offsets[data_type] + first * size
        return [self._read_value(data_type, base + i * size) for i in range(count)]

    def _read_value(self, data_type, at):
        data = self.data
        if data_type in _SCALAR:
            return struct.unpack_from("<" + _SCALAR[data_type], data, at)[0]
        if data_type in (STRING, LOCALE, ENUM):
            return self._value(struct.unpack_from("<I", data, at)[0])
        if data_type == GUID:
            return read_guid(data[at:at + 16])
        if data_type == STRONG_POINTER:
            s, index = struct.unpack_from("<II", data, at)
            return None if s == NO_STRUCT else self._instance(s, index)
        if data_type == WEAK_POINTER:
            s, index = struct.unpack_from("<II", data, at)
            return None if s == NO_STRUCT else WeakPointer(self._name(self._structs[s][0]), index)
        if data_type == REFERENCE:
            return Reference(read_guid(data[at + 4:at + 20]))
        raise ValueError(f"unknown DataForge data type {data_type:#x}")

    def _all_props(self, s):
        chain = []
        while s != NO_STRUCT:
            chain.append(self._structs[s])
            s = self._structs[s][1]
        return [self._props[first + i] for _, _, count, first, _ in reversed(chain) for i in range(count)]

    def _size(self, s):
        if s not in self._sizes:
            self._sizes[s] = sum(8 if conversion else self._size(ps) if data_type == CLASS else _INLINE_SIZE[data_type]
                                 for _, ps, data_type, conversion, _ in self._all_props(s))
        return self._sizes[s]

    def _value(self, offset):
        return self._string(self._values_at + offset)

    def _name(self, offset):
        return self._string(self._names_at + offset)

    def _string(self, at):
        end = self.data.find(b"\0", at)
        return self.data[at:end].decode("utf-8", "replace")
