# Displacement × motion blur: a procedural rock

A low-poly rock whose detail comes entirely from a MaterialX displacement graph, under a low
sun. Top row: displacement off (the bare subdivided cage). Bottom row: displacement on. In
each row the left rock is still and the right one tumbles and slides during the shutter.

![Displacement off (top) and on (bottom); still (left) and moving (right)](rock.png)

What to look for:
- **Silhouette and self-shadowing.** The low sun (12° up) grazes the surface: displaced ridges
  cast shadows onto the rock itself, and the outline and the shadow on the ground are jagged.
  Bump or normal mapping can't do either.
- **Displaced geometry in motion.** The moving rock (bottom right) smears its ridges along the
  motion. Each motion pose is displaced, not just the first one moved, so the blur follows
  the real surface.

## The rock

- **Cage:** an 80-triangle icosphere, squashed (30 × 19 × 24 cm), with its vertices jittered,
  rendered as a Catmull-Clark surface. It needs uvs only because Punk Ray displaces meshes that
  have them; this graph doesn't read them.
- **Graph** (material `/World/mtl/rock`), on the object-space position:

  ```
  d = fractal3d(P × 7, octaves 6, lacunarity 2.1, diminish 0.55)   lumps
    − 0.6 × worleynoise3d(P × 14)                                  chipped hollows
  displacement_float(d, scale 0.035)                               3.5 cm along the normal
  ```

  These are MaterialX's standard nodes, with the same noise functions as Karma's, so the same
  material displaces the same way in Karma. Being in object space, the pattern moves with the
  rock.
- **Dicing:** screen-space, `pbrt:dicingRate` 2 pixels (the default). The rock is diced finer
  the closer it is to the camera.

## Motion

The moving rock's transform has time samples a frame either side of frame 0; the camera's
shutter is open from frame 0 to 1. Over the shutter it slides 8 cm and turns about 10°. Punk Ray
takes two transform keys over the shutter by default; for curved paths, raise
`pbrt:xformSamples`. Deforming meshes work too: each pose is diced the same way and displaced.

## Rendering

```bash
examples/displacement/render.sh   # writes rock.png (GPU, 1024 spp per row; SPP=..., PUNKRAY_DEVICE=cpu)
```

`rock.usda` has two Render Settings prims that differ only in `pbrt:displacement`: `/Render/off`
and `/Render/on`. In Houdini: the same setting on the Render Settings LOP's pbrt tab
(Geometry), or per object with `pbrt:dicingRate` / `karma:object:dicingquality`.
