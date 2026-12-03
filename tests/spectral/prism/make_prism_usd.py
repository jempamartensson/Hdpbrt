import numpy as np
import os
g = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "prism_geom.npy"), allow_pickle=True).item()
rot, y0, tri, s = g["rot"], g["y0"], g["tri"], g["s"]
d5 = g["d5"]; o5 = g["o5"]
H = 1.0                      # beam height (Y), metres
PB, PT = 0.95, 1.05          # prism bottom / top
D_SCREEN = 0.6
W = lambda p2: np.array([p2[0], 0.0, p2[1]])     # optics 2D (x, y) -> world (X, Z)
R = np.array([[np.cos(rot), -np.sin(rot)], [np.sin(rot), np.cos(rot)]])
P2 = (R @ tri.T).T
exitW = W(o5); dW = W(d5); dW /= np.linalg.norm(dW)
perpW = np.array([-dW[2], 0, dW[0]])            # horizontal, perpendicular to the exit beam
if perpW[0] < 0: perpW = -perpW                 # the side away from the lamp
screen_c = exitW + dW * D_SCREEN + np.array([0, H, 0])

def f(v): return "(" + ", ".join(f"{x:.6g}" for x in v) + ")"
def mat(rows): return "( " + ", ".join(f(r) for r in rows) + " )"
def lookat(eye, target, up=np.array([0, 1, 0.0])):
    z = eye - target; z /= np.linalg.norm(z)
    x = np.cross(up, z); x /= np.linalg.norm(x); y = np.cross(z, x)
    return mat([[*x, 0], [*y, 0], [*z, 0], [*eye, 1]])
def frame(origin, x, y, z):
    return mat([[*x, 0], [*y, 0], [*z, 0], [*origin, 1]])

# prism mesh (outward-facing, counter-clockwise from outside)
v = [np.array([p[0], PB, p[1]]) for p in P2] + [np.array([p[0], PT, p[1]]) for p in P2]
cen = sum(v) / 6
faces = [[0, 1, 2], [3, 4, 5], [0, 1, 4, 3], [1, 2, 5, 4], [2, 0, 3, 5]]
fixed = []
for fc in faces:
    a, b, c = (v[i] for i in fc[:3])
    n = np.cross(b - a, c - a)
    if n @ (a - cen) < 0: fc = fc[::-1]
    fixed.append(fc)
counts = [len(fc) for fc in fixed]; idx = [i for fc in fixed for i in fc]

def box_mesh(name, lo, hi, mtl, indent="        "):
    lo, hi = np.array(lo), np.array(hi)
    pts = [np.array([x, y, z]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    c = (lo + hi) / 2
    quads = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    out = []
    for q in quads:
        a, b, cc = pts[q[0]], pts[q[1]], pts[q[2]]
        if np.cross(b - a, cc - a) @ (a - c) < 0: q = q[::-1]
        out.append(q)
    return (f'{indent}def Mesh "{name}" (\n{indent}    prepend apiSchemas = ["MaterialBindingAPI"]\n{indent})\n{indent}{{\n'
            f'{indent}    int[] faceVertexCounts = [{", ".join(["4"]*6)}]\n'
            f'{indent}    int[] faceVertexIndices = [{", ".join(str(i) for q in out for i in q)}]\n'
            f'{indent}    point3f[] points = [{", ".join(f(p) for p in pts)}]\n'
            f'{indent}    uniform token subdivisionScheme = "none"\n'   # USD's default (Catmull-Clark) rounds the thin card into pillows and opens the slit
            f'{indent}    rel material:binding = </World/mtl/{mtl}>\n'
            f'{indent}}}\n')

# slit card at X = -0.15: 120 x 120 mm, 2 mm thick, vertical slit 1.5 x 40 mm at (Y=H, Z=y0)
cx, t, half, sw, sh = -0.15, 0.001, 0.06, 0.00075, 0.02
card = ""
card += box_mesh("top",    (cx - t, H + sh, y0 - half), (cx + t, H + half, y0 + half), "black", "            ")
card += box_mesh("bottom", (cx - t, H - half, y0 - half), (cx + t, H - sh, y0 + half), "black", "            ")
card += box_mesh("left",   (cx - t, H - sh, y0 - half), (cx + t, H + sh, y0 - sw), "black", "            ")
card += box_mesh("right",  (cx - t, H - sh, y0 + sw), (cx + t, H + sh, y0 + half), "black", "            ")

# screen: 500 x 300 mm, 10 mm thick, facing the prism
sx = perpW; sy = np.array([0, 1.0, 0]); sz = -dW
screen_xf = frame(screen_c, sx, sy, sz)

# cameras
mid = exitW + dW * 0.32 + np.array([0, H, 0])
cam1 = lookat(mid + perpW * 0.95 + np.array([0, 0.38, 0]) - dW * 0.05, mid - dW * 0.04 - np.array([0, 0.03, 0]))
peek_eye = exitW + dW * 0.45 + np.array([0, H, 0])
cam2 = lookat(peek_eye, exitW + np.array([0, H, 0]))
front_c = screen_c - dW * 0.005                       # screen surface facing the prism
cam_close = lookat(front_c - dW * 0.45 + perpW * 0.10 + np.array([0, 0.06, 0]), front_c + perpW * -0.025)
top_eye = np.array([0.15, 2.4, -0.35]); cam3 = lookat(top_eye, np.array([0.15, 1.0, -0.35]), up=np.array([0, 0, -1.0]))

usda = f'''#usda 1.0
(
    defaultPrim = "World"
    metersPerUnit = 1
    upAxis = "Y"
    doc = """Dispersion demo for hdPbrt: white light through a slit and a dense-flint (SF11-like) prism.
Optics (computed): n_d 1.785, Abbe 25.8; prism rotated {np.degrees(rot):.1f} deg for ~minimum deviation
({np.degrees(np.arccos(d5[0])):.1f} deg at 550 nm). On the screen ({D_SCREEN} m from the prism) 400-700 nm spread over
about {0.6*201:.0f} mm, blue towards the far edge.
Variant set 'setup': projection = spectrum projected on the screen (needs pbrt:integrator bdpt,
Render Settings /Render/projection = close-up, /Render/overview = prism + screen); through_prism = looking back through the prism at a lit slit
(volpath / GPU fine, /Render/through_prism)."""
)

def Xform "World" (
    prepend variantSets = "setup"
    variants = {{
        string setup = "projection"
    }}
)
{{
    def Scope "mtl"
    {{
        def Material "glass_sf11"
        {{
            token outputs:mtlx:surface.connect = </World/mtl/glass_sf11/open_pbr.outputs:out>
            def Shader "open_pbr"
            {{
                uniform token info:id = "ND_open_pbr_surface_surfaceshader"
                float inputs:base_weight = 1
                color3f inputs:base_color = (1, 1, 1)
                float inputs:specular_weight = 1
                float inputs:specular_roughness = 0
                float inputs:specular_ior = 1.785
                float inputs:transmission_weight = 1
                color3f inputs:transmission_color = (1, 1, 1)
                float inputs:transmission_dispersion_scale = 1
                float inputs:transmission_dispersion_abbe_number = 25.8
                token outputs:out
            }}
        }}
        def Material "white_matte"
        {{
            token outputs:mtlx:surface.connect = </World/mtl/white_matte/open_pbr.outputs:out>
            def Shader "open_pbr"
            {{
                uniform token info:id = "ND_open_pbr_surface_surfaceshader"
                float inputs:base_weight = 1
                color3f inputs:base_color = (0.85, 0.85, 0.85)
                float inputs:specular_weight = 0
                token outputs:out
            }}
        }}
        def Material "black"
        {{
            token outputs:mtlx:surface.connect = </World/mtl/black/open_pbr.outputs:out>
            def Shader "open_pbr"
            {{
                uniform token info:id = "ND_open_pbr_surface_surfaceshader"
                float inputs:base_weight = 1
                color3f inputs:base_color = (0.03, 0.03, 0.03)
                float inputs:specular_weight = 0
                token outputs:out
            }}
        }}
        def Material "floor"
        {{
            token outputs:mtlx:surface.connect = </World/mtl/floor/open_pbr.outputs:out>
            def Shader "open_pbr"
            {{
                uniform token info:id = "ND_open_pbr_surface_surfaceshader"
                float inputs:base_weight = 1
                color3f inputs:base_color = (0.12, 0.12, 0.12)
                float inputs:specular_weight = 0.3
                float inputs:specular_roughness = 0.6
                token outputs:out
            }}
        }}
    }}

    def Xform "geo"
    {{
        def Mesh "prism" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {{
            int[] faceVertexCounts = [{", ".join(str(c) for c in counts)}]
            int[] faceVertexIndices = [{", ".join(str(i) for i in idx)}]
            point3f[] points = [{", ".join(f(p) for p in v)}]
            uniform token subdivisionScheme = "none"
            rel material:binding = </World/mtl/glass_sf11>
        }}
        def Cylinder "stand" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {{
            uniform token axis = "Y"
            double height = {PB - 0.002:.4f}
            double radius = 0.008
            double3 xformOp:translate = (0, {(PB - 0.002) / 2:.4f}, 0)
            uniform token[] xformOpOrder = ["xformOp:translate"]
            rel material:binding = </World/mtl/black>
        }}
        def Xform "slit_card"
        {{
{card}        }}
        def Cube "screen" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {{
            double size = 1
            matrix4d xformOp:transform = {screen_xf}
            float3 xformOp:scale = (0.5, 0.3, 0.01)
            uniform token[] xformOpOrder = ["xformOp:transform", "xformOp:scale"]
            rel material:binding = </World/mtl/white_matte>
        }}
        def Mesh "floor" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {{
            int[] faceVertexCounts = [4]
            int[] faceVertexIndices = [0, 1, 2, 3]
            point3f[] points = [(-3, 0, -3), (-3, 0, 3), (3, 0, 3), (3, 0, -3)]
            uniform token subdivisionScheme = "none"
            rel material:binding = </World/mtl/floor>
        }}
    }}

    def Xform "lights"
    {{
        def SphereLight "spot" (
            prepend apiSchemas = ["ShapingAPI"]
            doc = "Point light aimed along +X at the slit (UsdLux lights shine along their -Z)."
        )
        {{
            bool treatAsPoint = 1
            float inputs:radius = 0
            float inputs:intensity = 100
            float inputs:exposure = -4.5
            bool inputs:normalize = 0
            color3f inputs:color = (1, 1, 1)
            float inputs:shaping:cone:angle = 4
            float inputs:shaping:cone:softness = 0.2
            double3 xformOp:translate = (-0.55, {H}, {y0:.5f})
            float3 xformOp:rotateXYZ = (0, -90, 0)
            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateXYZ"]
        }}
        def RectLight "slit_strip" (
            doc = "Lit slit (4 x 60 mm) seen through the prism in the through_prism setup."
        )
        {{
            float inputs:width = 0.004
            float inputs:height = 0.06
            float inputs:intensity = 5
            bool inputs:normalize = 0
            color3f inputs:color = (1, 1, 1)
            double3 xformOp:translate = (-0.147, {H}, {y0:.5f})
            float3 xformOp:rotateXYZ = (0, -90, 0)
            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateXYZ"]
        }}
        def DomeLight "dome" (
            doc = "Very dim fill, so the prism, card and room read in the projection shot."
        )
        {{
            float inputs:intensity = 0.02
            color3f inputs:color = (1, 1, 1)
        }}
    }}

    def Camera "cam" (
        doc = "Active camera for scripts that render /World/cam (tests/render_settings.py): the screen close-up, or the through-prism view in that variant."
    )
    {{
        float horizontalAperture = 36
        float verticalAperture = 20.25
        float2 clippingRange = (0.01, 100)
        uniform token[] xformOpOrder = ["xformOp:transform"]
    }}
    def Scope "cams"
    {{
        def Camera "screen_cam"
        {{
            float focalLength = 50
            float horizontalAperture = 36
            float verticalAperture = 20.25
            float2 clippingRange = (0.01, 100)
            matrix4d xformOp:transform = {cam_close}
            uniform token[] xformOpOrder = ["xformOp:transform"]
        }}
        def Camera "overview_cam"
        {{
            float focalLength = 35
            float horizontalAperture = 36
            float verticalAperture = 20.25
            float2 clippingRange = (0.01, 100)
            matrix4d xformOp:transform = {cam1}
            uniform token[] xformOpOrder = ["xformOp:transform"]
        }}
        def Camera "peek_cam"
        {{
            float focalLength = 150
            float horizontalAperture = 36
            float verticalAperture = 20.25
            float2 clippingRange = (0.01, 100)
            matrix4d xformOp:transform = {cam2}
            uniform token[] xformOpOrder = ["xformOp:transform"]
        }}
        def Camera "top_cam"
        {{
            float focalLength = 24
            float horizontalAperture = 36
            float verticalAperture = 20.25
            float2 clippingRange = (0.01, 100)
            matrix4d xformOp:transform = {cam3}
            uniform token[] xformOpOrder = ["xformOp:transform"]
        }}
    }}

    variantSet "setup" = {{
        "projection" {{
            over "cam"
            {{
                float focalLength = 50
                matrix4d xformOp:transform = {cam_close}
            }}
            over "lights"
            {{
                over "slit_strip" (
                    active = false
                )
                {{
                }}
            }}
        }}
        "through_prism" {{
            over "cam"
            {{
                float focalLength = 150
                matrix4d xformOp:transform = {cam2}
            }}
            over "lights"
            {{
                over "spot" (
                    active = false
                )
                {{
                }}
                over "dome" (
                    active = false
                )
                {{
                }}
            }}
        }}
    }}
}}

def Scope "Render"
{{
    def RenderSettings "projection"
    {{
        rel camera = </World/cams/screen_cam>
        uniform int2 resolution = (1280, 720)
        custom string pbrt:integrator = "bdpt"
        custom int pbrt:pixelSamples = 2048
        custom int pbrt:maxDepth = 8
    }}
    def RenderSettings "overview"
    {{
        rel camera = </World/cams/overview_cam>
        uniform int2 resolution = (1280, 720)
        custom string pbrt:integrator = "bdpt"
        custom int pbrt:pixelSamples = 2048
        custom int pbrt:maxDepth = 8
    }}
    def RenderSettings "through_prism"
    {{
        rel camera = </World/cams/peek_cam>
        uniform int2 resolution = (1280, 720)
        custom string pbrt:integrator = "volpath"
        custom int pbrt:pixelSamples = 512
        custom int pbrt:maxDepth = 8
    }}
}}
'''
import os
here = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(here, "prism_dispersion.usda"), "w").write(usda)
open(os.path.join(here, "prism_through_prism.usda"), "w").write('''#usda 1.0
(
    defaultPrim = "World"
    metersPerUnit = 1
    upAxis = "Y"
    doc = "prism_dispersion.usda with the variant setup = through_prism selected (for scripts that can't pick variants)."
    subLayers = [@./prism_dispersion.usda@]
)

over "World" (
    variants = {
        string setup = "through_prism"
    }
)
{
}
''')
print("screen centre", screen_c.round(4), "exit", exitW.round(4), "dir", dW.round(4))
