"""Tests for io_cryengine_importer/CryXmlB/CryXmlReader.py: binary CryXmlB and text XML.

Fixtures are tiny files written to a temp folder; no game data needed.
"""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer", "CryXmlB"))
from CryXmlReader import CryXmlSerializer  # Plain Python: no need to import the add-on (and bpy)


def cryxmlb(nodes):
    """A CryXmlB file. nodes: [(tag, {name: value}, parent index or -1)], parents first."""
    strings = bytearray()
    offsets = {}

    def string(text):
        if text not in offsets:
            offsets[text] = len(strings)
            strings.extend(text.encode("utf-8") + b"\0")
        return offsets[text]

    node_table, references = bytearray(), bytearray()
    attribute_index = 0
    for index, (tag, attributes, parent) in enumerate(nodes):
        children = sum(1 for _, _, p in nodes if p == index)
        node_table += struct.pack("<iihhiiii", string(tag), 0, len(attributes), children, parent,
                                  attribute_index, 0, 0)
        for name, value in attributes.items():
            references += struct.pack("<ii", string(name), string(value))
        attribute_index += len(attributes)

    header = b"CryXmlB\0"
    nodes_at = len(header) + 9 * 4
    references_at = nodes_at + len(node_table)
    order_at = references_at + len(references)
    content_at = order_at
    length = content_at + len(strings)
    return (header + struct.pack("<9i", length, nodes_at, len(nodes), references_at, len(references) // 8,
                                 order_at, 0, content_at, len(strings))
            + node_table + references + strings)


class CryXmlReaderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.folder.cleanup()

    def read(self, data):
        path = os.path.join(self.folder.name, "file.xml")
        with open(path, "wb") as f:
            f.write(data)
        return CryXmlSerializer().read_file(path)

    def test_binary_nodes_and_attributes(self):
        root = self.read(cryxmlb([("Vehicle", {"name": "AEGS_Gladius"}, -1), ("Part", {"class": "Animated"}, 0)]))
        self.assertEqual(("Vehicle", "AEGS_Gladius"), (root.tag, root.get("name")))
        self.assertEqual([("Part", "Animated")], [(c.tag, c.get("class")) for c in root])

    def test_binary_strings_may_hold_multi_byte_utf8(self):  # SC's vehicle XML has some
        root = self.read(cryxmlb([("Vehicle", {"displayName": "Cyclone — Ü名"}, -1),
                                  ("Part", {"name": "après"}, 0)]))
        self.assertEqual("Cyclone — Ü名", root.get("displayName"))
        self.assertEqual("après", root[0].get("name"))

    def test_text_xml_is_parsed_as_is(self):
        tree = self.read('<PrefabsLibrary Name="hangar"><Prefab Name="pad"/></PrefabsLibrary>'.encode("utf-8"))
        self.assertEqual(["pad"], [p.get("Name") for p in tree.getroot()])

    def test_text_xml_may_start_with_a_byte_order_mark(self):  # MWO's Libs/Items/PaintStats.xml
        tree = self.read('\ufeff<PaintStats DefaultSkinPath="objects/mechs/skins/"/>'.encode("utf-8"))
        self.assertEqual("objects/mechs/skins/", tree.getroot().get("DefaultSkinPath"))

    def test_xml_in_memory_reads_like_a_file(self):  # a .soc's entity chunk
        data = cryxmlb([("Entities", {}, -1), ("Entity", {"Name": "door"}, 0)])
        root = CryXmlSerializer().read_bytes(data)
        self.assertEqual(["door"], [e.get("Name") for e in root])


if __name__ == "__main__":
    unittest.main()
