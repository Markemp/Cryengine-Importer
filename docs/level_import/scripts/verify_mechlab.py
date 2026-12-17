import struct,sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from tparse import *
import toct
from collections import Counter, defaultdict
src=open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','..','scripts','match.py')).read().split('# lights')[0]
sys.argv=['x','D:/depot/MWO/Prefabs/mechlab.xml','../level_extract/mechlab_pak/mission_mission0.xml']
exec(src)
d=open('../level_extract/mechlab_pak/terrain/terrain.dat','rb').read()
hdr=read_header(d); veg,brushes,mats,o=read_tables(d); o=read_terrain_nodes(d,o,hdr)
objs=[]
toct.walk_octree(d,o,lambda t,p: objs.append(p),dict(nodes=0,unknown=[]))
inst=[]
for p in objs:
    m=struct.unpack_from('<12f',d,p+44); idx,=struct.unpack_from('<H',d,p+36)
    inst.append(((m[3],m[7],m[11]),brushes[idx].lower()))
for pn in pref:
    br=[(o_,w) for o_,w in pref[pn] if o_.get('Type')=='Brush']
    if not br: continue
    cnt=Counter()
    for o_,w in br:
        for t,_ in inst: cnt[tuple(round(t[i]-w[0][i],1) for i in range(3))]+=1
    off,votes=cnt.most_common(1)[0]
    ok=bad=un=0
    for o_,w in br:
        t,name=min(inst,key=lambda tn: sum((tn[0][i]-w[0][i]-off[i])**2 for i in range(3)))
        if max(abs(t[i]-w[0][i]-off[i]) for i in range(3))>0.1: un+=1; continue
        want=o_.get('Prefab').lower().replace('\\','/')
        if os.path.basename(want)==os.path.basename(name): ok+=1
        else:
            bad+=1
            if bad<4: print('   mismatch',want,name)
    print(pn,'brushes',len(br),'offset',off,'votes',votes,'name ok',ok,'name mismatch',bad,'no position match',un)
