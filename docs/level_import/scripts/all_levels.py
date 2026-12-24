import sys, os, zipfile, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tdat_full
import xml.etree.ElementTree as ET
B = 'D:/depot/MWO/Levels'
print('level,pak_mb,terrain_m,brush,veg,decal,road,water,brush_meshes,veg_meshes,entities,entity_geom,status')
for lv in sorted(os.listdir(B)):
    p = f'{B}/{lv}/level.pak'
    if not os.path.isfile(p): print(f'{lv},,,,,,,,,,,,no level.pak'); continue
    try:
        z = zipfile.ZipFile(p); names = {n.lower(): n for n in z.namelist()}
        tmp = os.path.join(tempfile.gettempdir(), 'tdat_all.dat'); open(tmp, 'wb').write(z.read(names['terrain/terrain.dat']))
        r = tdat_full.parse(tmp)
        raw = z.read(names['mission_mission0.xml']); ne = ng = 0; st = 'ok'
        if raw[:1] == b'<':
            for e in ET.fromstring(raw).iter('Entity'):
                if e.get('EntityClass') is None: continue
                ne += 1; pr = e.find('Properties')
                if e.get('Geometry') or (pr is not None and (pr.get('object_Model') or pr.get('objModel'))): ng += 1
        else: st = 'binary mission xml'
        if r['unknown']: st += f' UNKNOWN_TYPES={sorted(set(u[0] for u in r["unknown"]))}'
        if r['end'] != len(r['data']): st += ' NOT_FULLY_CONSUMED'
        h = r['hdr']
        print(f"{lv},{os.path.getsize(p)/1e6:.1f},{h['hm']*h['unit']},{len(r['brush'])},{len(r['veg'])},{len(r['decal'])},{len(r['road'])},{len(r['water'])},{len(set(b[0] for b in r['brush']))},{len(set(v[0] for v in r['veg']))},{ne},{ng},{st} v{h['ver']}")
    except Exception as e:
        print(f'{lv},,,,,,,,,,,,ERROR {type(e).__name__}: {e}')
