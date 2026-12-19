"""terrain.dat -> global height grid (numpy). step = output spacing in heightmap units (1,2,4,...,32)."""
import sys, os, math, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tdat_full
def leaf_heights(d, n):
    depth, box, foff, frange, ns, doff, surf, holes = n
    raw = np.frombuffer(d, '<u2', ns*ns, doff).reshape(ns, ns)        # [x][y]
    rng = frange*65535.0
    step = 0.05
    while 4095*step < rng - 1e-3: step *= 2
    return foff + (raw >> 4).astype('f4')*step, (raw & 15)
def build(r, step=1):
    h = r['hdr']; d = r['data']; per = h['sector']//h['unit']; m = per//step
    N = h['hm']//step + 1
    H = np.zeros((N, N), 'f4'); hole = np.zeros((N, N), bool)
    for n in r['nodes']:
        if not n[4]: continue
        g, s = leaf_heights(d, n); ns = n[4]
        ix = int(n[1][0]/h['unit'])//step; iy = int(n[1][1]/h['unit'])//step
        t = np.linspace(0, ns-1, m+1); i0 = np.minimum(t.astype(int), ns-2) if ns > 1 else t.astype(int); f = (t - i0).astype('f4')
        gx = g[i0]*(1-f)[:, None] + g[i0+1]*f[:, None]
        gy = gx[:, i0]*(1-f)[None, :] + gx[:, i0+1]*f[None, :]
        H[ix:ix+m+1, iy:iy+m+1] = gy
        if len(n[6]) == 0 or (s == 15).any():
            hs = s[np.rint(t).astype(int)][:, np.rint(t).astype(int)] == 15
            hole[ix:ix+m+1, iy:iy+m+1] |= hs
    return H, hole
if __name__ == '__main__':
    import time
    t = time.perf_counter(); r = tdat_full.parse(sys.argv[1]); t1 = time.perf_counter()
    step = int(sys.argv[2]); H, hole = build(r, step); t2 = time.perf_counter()
    print('parse %.2fs build %.2fs' % (t1-t, t2-t1), H.shape, 'z', H.min(), H.max(), 'holes', int(hole.sum()), 'mem MB', H.nbytes/1e6)
    if len(sys.argv) > 3: np.save(sys.argv[3], H)
