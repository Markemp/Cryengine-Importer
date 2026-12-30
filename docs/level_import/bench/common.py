import ctypes, ctypes.wintypes as wt, time, os, json, sys
class PMC(ctypes.Structure):
    _fields_ = [('cb', wt.DWORD), ('PageFaultCount', wt.DWORD), ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t), ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t), ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
_k = ctypes.WinDLL('kernel32'); _p = ctypes.WinDLL('psapi')
_k.GetCurrentProcess.restype = wt.HANDLE
_p.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), wt.DWORD]
def mem_mb():
    """(working set MB, private commit MB, peak commit MB)"""
    c = PMC(); c.cb = ctypes.sizeof(PMC)
    _p.GetProcessMemoryInfo(_k.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return round(c.WorkingSetSize/2**20, 1), round(c.PagefileUsage/2**20, 1), round(c.PeakPagefileUsage/2**20, 1)
class T:
    def __init__(s): s.t = time.perf_counter()
    def lap(s):
        n = time.perf_counter(); d = n - s.t; s.t = n; return round(d, 3)
BASE = 'D:/depot/MWO'
def usda_for(cgf):
    return os.path.join(BASE, os.path.splitext(cgf.replace('\\', '/'))[0] + '.usda')
def args():
    return sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
def log(path, obj):
    print('RESULT', json.dumps(obj))
    with open(path, 'a') as f: f.write(json.dumps(obj) + '\n')
