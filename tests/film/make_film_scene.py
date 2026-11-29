# hython make_film_scene.py out.usda [stock] [exposure-stops]
# The lens test scene (tests/lens/make_lens_scene.py: checkerboard, spheres,
# sun, sky, small emitters) shot with a thin lens on a film stock
# (camera pbrt:sensor film, GPUPLAN L7.5): pbrt writes the raw layer exposures.
import os, subprocess, sys
from pxr import Sdf, Usd

out = sys.argv[1]
stock = sys.argv[2] if len(sys.argv) > 2 else 'hdpbrt_synthetic_negative'
ev = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
here = os.path.dirname(os.path.abspath(__file__))
subprocess.run([sys.executable, os.path.join(here, '..', 'lens', 'make_lens_scene.py'), out, ''],
               check=True, stdout=subprocess.DEVNULL)
st = Usd.Stage.Open(out)
cam = st.GetPrimAtPath('/World/cam')
cam.GetAttribute('pbrt:lensFile').Set(Sdf.AssetPath(''))
cam.CreateAttribute('pbrt:sensor', Sdf.ValueTypeNames.Token).Set('film')
cam.CreateAttribute('pbrt:filmStock', Sdf.ValueTypeNames.String).Set(stock)
cam.CreateAttribute('pbrt:filmExposure', Sdf.ValueTypeNames.Float).Set(ev)
# no depth of field: USD lens values are tenths of a scene unit, so focalLength
# 50 in this meters scene is a 5 m lens per the spec
cam.GetAttribute('fStop').Set(0.0)
st.GetRootLayer().Save()
print('wrote', out)
