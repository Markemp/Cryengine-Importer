import sys,struct,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import tdat_full
import numpy as np
from collections import Counter, defaultdict
r=tdat_full.parse(sys.argv[1]); d=r['data']
leaves={ (n[1][0],n[1][1]):n for n in r['nodes'] if n[4]}
S=r['hdr']['sector']
def grid(n):
    ns=n[4]; return (np.frombuffer(d,'<u2',ns*ns,n[5]).reshape(ns,ns)>>4).astype(float)
rows=[]
for (x,y),a in leaves.items():
    b=leaves.get((x+S,y))
    if b is None or b[4]!=a[4] or a[4]<9: continue
    va=grid(a)[-1,:]; vb=grid(b)[0,:]
    if np.ptp(va)<50 or np.ptp(vb)<50: continue
    A=np.stack([va,-vb],1); rhs=np.full(len(va),b[2]-a[2])
    sol,_,rank,sv=np.linalg.lstsq(A,rhs,rcond=None)
    err=np.abs(A@sol-rhs).max()
    if err<0.05 and sv[1]/sv[0]>0.02: rows.append((a[3]*65535,sol[0])); rows.append((b[3]*65535,sol[1]))
rows.sort()
bins=defaultdict(list)
for rng,k in rows: bins[round(np.log2(k/0.05))].append((rng,k))
for b,v in sorted(bins.items()):
    print('step~0.05*2^%d'%b,'n',len(v),'range min/max %.1f %.1f'%(min(x[0] for x in v),max(x[0] for x in v)),'k mean %.4f sd %.4f'%(np.mean([x[1] for x in v]),np.std([x[1] for x in v])))
print('zratio',r['hdr']['zratio'])
