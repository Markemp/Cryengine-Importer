"""terrain.dat walker (CryEngine 3 / MWO, chunk version 24). Research script."""
import struct, sys, math

def cstr(b): return b.split(b'\0')[0].decode('latin1')

def read_header(d):
    ver, _, flags, flags2, size, hm, unit, sector, table, zratio, water = struct.unpack_from('<4b i 4i 2f', d, 0)
    return dict(ver=ver, flags=flags, flags2=flags2, size=size, hm=hm, unit=unit, sector=sector, table=table, zratio=zratio, water=water)

def read_tables(d, o=32):
    nv, = struct.unpack_from('<i', d, o); o += 4
    veg = [d[o+i*336:o+(i+1)*336] for i in range(nv)]; o += nv*336
    nb, = struct.unpack_from('<i', d, o); o += 4
    brushes = [cstr(d[o+i*256:o+(i+1)*256]) for i in range(nb)]; o += nb*256
    nm, = struct.unpack_from('<i', d, o); o += 4
    mats = [cstr(d[o+i*256:o+(i+1)*256]) for i in range(nm)]; o += nm*256
    return veg, brushes, mats, o

def read_terrain_nodes(d, o, hdr, keep=None):
    """Recursive quadtree. Returns new offset; appends (depth, aabb, offset, range, nSize, data_off, surf) to keep."""
    nerr = int(math.log2(hdr['sector'] // hdr['unit']))
    depth_max = int(math.log2(hdr['table']))
    def node(o, depth):
        ver, holes = struct.unpack_from('<2h', d, o)
        box = struct.unpack_from('<6f', d, o+4)
        foff, frange, nsize, nsurf = struct.unpack_from('<2f2i', d, o+28)
        assert ver == 7, (ver, o)
        o += 44
        doff = o
        o += (nsize*nsize*2 + 3) & ~3
        o += nerr*4
        surf = d[o:o+nsurf]
        o += (nsurf + 3) & ~3
        if keep is not None: keep.append((depth, box, foff, frange, nsize, doff, surf, holes))
        if depth < depth_max:
            for _ in range(4): o = node(o, depth+1)
        return o
    return node(o, 0)

if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read()
    hdr = read_header(d); print(hdr)
    veg, brushes, mats, o = read_tables(d)
    print('veg', len(veg), 'brush', len(brushes), 'mats', len(mats), 'tables end', o)
    nodes = []
    sys.setrecursionlimit(10000)
    o = read_terrain_nodes(d, o, hdr, nodes)
    print('terrain nodes', len(nodes), 'end', o, 'of', len(d))
    from collections import Counter
    print('nSize by depth', sorted(Counter((n[0], n[4]) for n in nodes).items()))
    print(d[o:o+160].hex(' ', 4))
