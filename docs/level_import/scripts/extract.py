import sys, zipfile, os
src, dst = sys.argv[1], sys.argv[2]
z = zipfile.ZipFile(src)
root = os.path.realpath(dst)
for i in z.infolist():
    p = os.path.realpath(os.path.join(dst, i.filename))
    if not p.startswith(root): continue
    if i.is_dir(): os.makedirs(p, exist_ok=True); continue
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(z.read(i))
for i in z.infolist():
    if i.file_size > 50000 or '/' not in i.filename: print(i.file_size, i.filename)
print('files', len(z.infolist()))
