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
LABELS = {'punkray_vdbsample': 'Punk Ray VDB Sample'}
# Parameters shown in one mode only (the node's "mode" input).
MODE_ONLY = {'punkray_vdbsample': {
    'volume': ('grid', 'filter'),
    'points': ('pointgrid', 'attrib', 'radiusattrib', 'radius', 'radiusscale', 'maxpoints',
               'linearfalloff', 'smoothrolloff', 'blendmode')}}
for node, label in LABELS.items():
    out = os.path.join(otls, node + '.hda')
    r = subprocess.run([sys.executable, script, '-l', '-o', out, '-p', mtlx, node])
    if r.returncode != 0 or not os.path.exists(out):
        sys.exit('mtlx2hda failed for ' + node)
    hou.hda.installFile(out)  # parameters can only be edited on an installed type
    for d in hou.hda.definitionsInFile(out):
        d.setDescription(label)  # mtlx2hda's "MtlX Punkray Vdbsample"
        g = d.parmTemplateGroup()
        for mode, names in MODE_ONLY.get(node, {}).items():
            for n in names:
                t = g.find(n)
                if t is None:
                    sys.exit('%s: no parameter %s' % (node, n))
                t.setConditional(hou.parmCondType.HideWhen, '{ mode != %s }' % mode)
                g.replace(n, t)
        d.setParmTemplateGroup(g)
    print('wrote', out)
shutil.rmtree(os.path.join(otls, 'backup'), ignore_errors=True)  # setDescription's backup
