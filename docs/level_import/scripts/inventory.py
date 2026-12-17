import sys, os, json, zipfile, tempfile, struct, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tdat_full
import xml.etree.ElementTree as ET
from collections import Counter
BASE = 'D:/depot/MWO'
def usda_for(cgf):
    return os.path.join(BASE, os.path.splitext(cgf.replace('\\', '/'))[0] + '.usda')
def inv(level, verbose=True):
    z = zipfile.ZipFile(f'{BASE}/Levels/{level}/level.pak')
    names = {n.lower(): n for n in z.namelist()}
    tmp = os.path.join(tempfile.gettempdir(), 'tdat_tmp.dat')
    open(tmp, 'wb').write(z.read(names['terrain/terrain.dat']))
    r = tdat_full.parse(tmp)
    h = r['hdr']
    res = dict(level=level, pak_mb=round(os.path.getsize(f'{BASE}/Levels/{level}/level.pak')/1e6, 1),
               hm_units=h['hm'], unit_m=h['unit'], terrain_m=h['hm']*h['unit'], water=h['water'])
    leaves = [n for n in r['nodes'] if n[4]]
    res['terrain_leaf_sectors'] = len(leaves)
    res['terrain_samples_stored'] = sum(n[4]*n[4] for n in leaves)
    res['leaf_res_hist'] = dict(sorted(Counter(n[4] for n in leaves).items()))
    for k in ('brush', 'veg', 'decal', 'water', 'road'): res['n_'+k] = len(r[k])
    bc = Counter(r['brushes'][b[0]].lower() for b in r['brush'])
    vc = Counter(r['veg_groups'][v[0]].lower() for v in r['veg'])
    res['brush_table'] = len(r['brushes']); res['brush_distinct_used'] = len(bc)
    res['veg_table'] = len(r['veg_groups']); res['veg_distinct_used'] = len(vc)
    res['level_brush_cgf'] = sum(1 for b in bc if b.startswith('%level%')); res['level_brush_inst'] = sum(c for b, c in bc.items() if b.startswith('%level%'))
    res['brush_layers'] = dict(Counter(b[1] for b in r['brush']))
    # mission entities
    raw = z.read(names['mission_mission0.xml'])
    root = ET.fromstring(raw) if raw[:1] == b'<' else None
    ents=[]; ec = Counter(); geo = Counter(); layers = Counter(); archetypes = Counter()
    if root is not None:
        for e in root.iter('Entity'):
            if e.get('EntityClass') is None: continue
            ec[e.get('EntityClass')] += 1; layers[e.get('Layer')] += 1
            if e.get('Archetype'): archetypes[e.get('Archetype')] += 1
            g = e.get('Geometry')
            p = e.find('Properties')
            if p is not None:
                g = g or p.get('object_Model') or p.get('objModel') or p.get('object_ModelFrozen')
            if g:
                geo[g.lower().replace('\\', '/')] += 1
                ents.append((g.lower().replace('\\', '/'), e.get('Pos'), e.get('Rotate'), e.get('Scale'), e.get('EntityClass'), e.get('Layer')))
        res['mission_top'] = dict(Counter(c.tag for c in root))
        objs = root.find('Objects')
        res['mission_object_tags'] = dict(Counter(c.tag for c in objs)) if objs is not None else {}
    else: res['mission_binary'] = True
    res['entities'] = sum(ec.values()); res['entity_classes'] = dict(ec.most_common())
    res['entity_geo_inst'] = sum(geo.values()); res['entity_geo_distinct'] = len(geo)
    res['entity_layers'] = dict(layers.most_common()); res['archetype_inst'] = sum(archetypes.values()); res['archetype_distinct'] = len(archetypes)
    # disk sizes
    allmesh = set(bc) | set(vc) | set(geo)
    have = 0; size = 0; miss = []
    sizes = {}
    for m in allmesh:
        if m.startswith('%level%'): miss.append(m); continue
        u = usda_for(m)
        if os.path.isfile(u): have += 1; s = os.path.getsize(u); size += s; sizes[m] = s
        else: miss.append(m)
    res['distinct_meshes'] = len(allmesh); res['usda_found'] = have; res['usda_total_mb'] = round(size/1e6, 1)
    res['usda_missing'] = len(miss); res['missing_examples'] = [m for m in miss if not m.startswith('%level%')][:8]
    res['usda_biggest'] = [(m, round(s/1e6, 1)) for m, s in sorted(sizes.items(), key=lambda x: -x[1])[:5]]
    cov=Counter()
    for src,cnt in (('brush',bc),('veg',vc),('ent',geo)):
        for m,c in cnt.items(): cov[(src, m in sizes)]+=c
    res['instance_coverage']={f'{k[0]}_{"usda" if k[1] else "missing"}':v for k,v in cov.items()}
    res['missing_nonlevel']=len([m for m in miss if not m.startswith('%level%')])
    res['top_brush'] = bc.most_common(8); res['top_veg'] = vc.most_common(8)
    res['top_entity_geo'] = geo.most_common(5)
    json.dump(dict(brush=[(r['brushes'][b[0]].lower(), b[1], b[2]) for b in r['brush']],
                   veg=[(r['veg_groups'][v[0]].lower(),) + tuple(v[1:]) for v in r['veg']], ent=ents),
              open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', f'inst_{level}.json'), 'w'))
    return res
if __name__ == '__main__':
    for lv in sys.argv[1:]:
        r = inv(lv)
        print('=====', lv)
        for k, v in r.items(): print(f'  {k}: {v}')
