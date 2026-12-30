import struct, sys
sys.path.insert(0, __file__.rsplit('\\',1)[0].rsplit('/',1)[0])
from tparse import *
SIZES = {1: 104}
if len(sys.argv) > 3:
    for kv in sys.argv[3].split(','):
        k, v = kv.split(':'); SIZES[int(k)] = int(v)
def walk_octree(d, o, on_obj, stats):
    ver, mask = struct.unpack_from('<2h', d, o)
    box = struct.unpack_from('<6f', d, o+4)
    bsize, = struct.unpack_from('<i', d, o+28)
    assert ver == 4, (ver, o)
    o += 32
    end = o + bsize
    stats['nodes'] += 1
    p = o
    while p < end:
        t, = struct.unpack_from('<i', d, p)
        if t not in SIZES:
            stats['unknown'].append((t, p, end))
            break
        on_obj(t, p)
        p += SIZES[t]
    o = end
    for i in range(8):
        if mask & (1 << i): o = walk_octree(d, o, on_obj, stats)
    return o
if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read()
    hdr = read_header(d); veg, brushes, mats, o = read_tables(d)
    sys.setrecursionlimit(10000)
    o = read_terrain_nodes(d, o, hdr)
    from collections import Counter
    c = Counter(); stats = dict(nodes=0, unknown=[])
    end = walk_octree(d, o, lambda t, p: c.update([t]), stats)
    print('octree end', end, 'file', len(d), 'nodes', stats['nodes'], 'types', dict(c), 'unknown blocks', len(stats['unknown']), Counter(u[0] for u in stats['unknown']))
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    seen = Counter()
    for t, p, e in stats['unknown']:
        if seen[t] < n:
            seen[t] += 1
            print('type', t, 'at', p, 'block remaining', e-p)
            print(d[p:min(e, p+240)].hex(' ', 4))
    print(d[end:end+64].hex(' ',4))
