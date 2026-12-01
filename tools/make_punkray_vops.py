"""Houdini VOPs for Punk Ray's own MaterialX nodes (houdini/materialx/*.mtlx),
made with Houdini's mtlx2hda.py into houdini/otls/. Rerun after editing a
nodedef:

  rez env houdini-22 -- hython tools/make_punkray_vops.py
"""
import os
import shutil
import subprocess
import sys

import hou

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
hfs = os.environ.get('HFS', '/opt/hfs22.0.508')
script = os.path.join(hfs, 'houdini', 'python3.13libs', 'mtlx2hda.py')
mtlx = os.path.join(root, 'houdini', 'materialx')
otls = os.path.join(root, 'houdini', 'otls')
os.makedirs(otls, exist_ok=True)
LABELS = {'punkray_volumesample': 'Punk Ray Volume Sample'}
for node, label in LABELS.items():
    out = os.path.join(otls, node + '.hda')
    r = subprocess.run([sys.executable, script, '-l', '-o', out, '-p', mtlx, node])
    if r.returncode != 0 or not os.path.exists(out):
        sys.exit('mtlx2hda failed for ' + node)
    for d in hou.hda.definitionsInFile(out):
        d.setDescription(label)  # mtlx2hda's "MtlX Punkray Volumesample"
    print('wrote', out)
shutil.rmtree(os.path.join(otls, 'backup'), ignore_errors=True)  # setDescription's backup
