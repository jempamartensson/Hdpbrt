# VDB Sample: reading .vdb files in a surface shader

Punk Ray's own MaterialX node, **Punk Ray VDB Sample** (`punkray_vdbsample`), reads a `.vdb` file
at the shading point. It has two modes.

![VDB points (left) and a volume grid (right) read by surfaces](vdbsample.png)

## Points mode: the painted ball

The ball's base colour comes from 300 **VDB points** (an OpenVDB point data grid) sitting on its
surface, each with a colour (`Cd`), a radius (`pscale`) and an `id`. At every shading point the
node finds the nearest points and blends their colours, the same lookup as Karma's Point Read
(`kma_pcread`), but on VDB points instead of `.bgeo`:

| Input | Value | |
|---|---|---|
| `mode` | points | |
| `file` | `dots.vdb` | made by `make_vdbsample.py` with Houdini's Convert VDB Points SOP |
| `attrib` / `radiusattrib` | `Cd` / `pscale` | the colour to read; each point's reach |
| `radius` | 0.045 | the search radius (here the same as every dot's `pscale`) |
| `blendmode` | atop | later points over earlier ones, in `id` order (overlapping dots stack) |
| `smoothrolloff` | 4 | how hard a dot's edge is |
| `default` | (0.82, 0.8, 0.76) | where no point is within reach: the white paper |

The lookup position is the shading point in object space (the default; an `ND_position` node in
world space would make it world space), so the dots stay on the ball when it moves. VDB points
are already bucketed in voxels, so the lookup needs no tree built at load time, and the grid
goes to the GPU as NanoVDB.

## Volume mode: the cloud slices

Fourteen thin cards cut through Houdini's sample `cloud.vdb`
(`$HFS/houdini/usd/scenes/noise_sampler`, referenced in place). Each card reads the cloud's
`density` grid where it is (`mode` volume, trilinear) and uses it as its **opacity**: 0 outside
the cloud, opaque inside (this cloud's density goes up to 25; anything from 1 up is opaque). So
every card shows the cloud's cross-section at its depth, like a CT scan. The cards' colours run
from blue at the back to orange at the front. The cards' object space is the cloud's own space
(their points are in the grid's coordinates and the group is moved as a whole), so the
lookups land in the grid.

Typical uses: a simulation's temperature or velocity as a surface colour, a mask painted as
points, scattered colour variation without uvs.

## Limits

- **Surfaces only take the node's output directly** (or through `ND_extract` for one channel).
  Math between the node and the surface input (multiply, mix, ramps, smoothstep...) isn't
  translated yet; such inputs fall back to their constant values. That's why the cards' colour is
  constant per card instead of a ramp over the density, and why the paper colour comes from
  `default` instead of a mix.
- Object-space positions need a mesh (the ball here is a mesh, not a USD `Sphere`).
- Karma can't render this node (it's Punk Ray's own). Karma's Point Read works in Punk Ray too.

## Rendering

```bash
examples/vdbsample/render.sh   # writes dots.vdb and vdbsample.png (GPU, 1024 spp; SPP=..., PUNKRAY_DEVICE=cpu)
```

In Houdini the node is the VOP "Punk Ray VDB Sample" (it hides the other mode's parameters).
