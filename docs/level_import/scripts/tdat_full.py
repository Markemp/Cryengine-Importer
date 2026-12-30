"""Full terrain.dat reader (research). parse(path) -> dict."""
import struct, sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tparse import read_header, read_tables, read_terrain_nodes, cstr
sys.setrecursionlimit(10000)

def obj_size(d, p, t):
    if t == 1: return 104
    if t == 2: return 64
    if t == 7: return 120
    if t == 12: return 72
    if t == 9:
        n1, = struct.unpack_from('<i', d, p+108); n2, = struct.unpack_from('<i', d, p+120)
        return 124 + (n1+n2)*12
    if t == 11:
        n, = struct.unpack_from('<i', d, p+44)
        return 72 + n*12
    return None

def parse(path):
    d = open(path, 'rb').read()
    hdr = read_header(d); vegraw, brushes, mats, o = read_tables(d)
    nodes = []
    o = read_terrain_nodes(d, o, hdr, nodes)
    out = dict(hdr=hdr, veg_groups=[cstr(v[:256]) for v in vegraw], vegraw=vegraw, brushes=brushes, mats=mats,
               nodes=nodes, data=d, brush=[], veg=[], decal=[], water=[], road=[], unknown=[], octree_nodes=0)
    def walk(o):
        ver, mask = struct.unpack_from('<2h', d, o); bsize, = struct.unpack_from('<i', d, o+28)
        assert ver == 4
        out['octree_nodes'] += 1
        p = o + 32; end = p + bsize
        while p < end:
            t, = struct.unpack_from('<i', d, p)
            sz = obj_size(d, p, t)
            if sz is None or p + sz > end:
                out['unknown'].append((t, p, end)); break
            layer, = struct.unpack_from('<H', d, p+28); flags, = struct.unpack_from('<I', d, p+32)
            idx, = struct.unpack_from('<H', d, p+36)
            if t == 1:
                m = struct.unpack_from('<12f', d, p+44); mat, = struct.unpack_from('<i', d, p+96)
                out['brush'].append((idx, layer, m, mat, flags))
            elif t == 2:
                x, y, z, s = struct.unpack_from('<4f', d, p+44); br, ang = struct.unpack_from('<2B', d, p+60)
                out['veg'].append((idx, (x, y, z), s, ang, br))
            elif t == 7: out['decal'].append(p)
            elif t == 9: out['water'].append(p)
            elif t == 11: out['road'].append(p)
            p += sz
        o = end
        for i in range(8):
            if mask & (1 << i): o = walk(o)
        return o
    out['end'] = walk(o)
    return out

if __name__ == '__main__':
    r = parse(sys.argv[1])
    print({k: len(r[k]) for k in ('brush', 'veg', 'decal', 'water', 'road', 'unknown')}, 'end', r['end'], len(r['data']), 'octree nodes', r['octree_nodes'])
    from collections import Counter
    print('unknown types', Counter(u[0] for u in r['unknown']))
    for t, p, e in r['unknown'][:3]: print(t, p, e-p, r['data'][p:p+200].hex(' ', 4))
