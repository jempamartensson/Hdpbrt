# Light and shadow linking: a product shot

The same scene twice. Left: every light lights everything. Right: one extra USD layer of light
and shadow links.

![Unlinked (left) and linked (right)](linking.png)

The scene (`base.usda`): Houdini's rubber toy (the hero), two balls and a pole on a curved
backdrop, with four lights: a warm **key** front left, a cold **rim** strip behind right, a wide
blue **backdrop** light, and a dim fill dome.

Without links (left) the key and rim spill onto the backdrop and the balls, the backdrop light
washes over everything and flattens the toy, and the pole throws the key's shadow across the
toy. These are the usual problems of lighting a product shot with physical lights.

`linked.usda` sublayers `base.usda` and adds only these collections:

| Light | Collection | Effect |
|---|---|---|
| key | `lightLink`: includes `/World/hero` | lights only the toy |
| rim | `lightLink`: includes `/World/hero` | lights only the toy |
| backdrop | `lightLink`: includes `/World/backdrop` | lights only the backdrop |
| key | `shadowLink`: everything except `/World/pole` | the pole casts no shadow from the key (it still shows, and still blocks the other lights) |

Right: the backdrop takes only its own blue light, the toy has its key and rim, the balls fall
into the fill's shade, and the pole's shadow is gone from the toy.

## How it works

These are standard UsdLux collections on the lights (`collection:lightLink:*`,
`collection:shadowLink:*`), so the same layer works in Karma and in Houdini's viewport with
Punk Ray (Light Linker LOP, or a light's Light Linking / Shadow Linking parameters). Hydra
resolves the collections into categories; Punk Ray turns each into a bit per object and per
light, and both the CPU and the GPU integrators check them on every light sample and every
light hit (shadow rays pass through objects outside a light's shadow link).

Point instancers, native instances and lights of every type take part. Volumes aren't linked
yet.

## Rendering

```bash
examples/linking/render.sh   # writes base.usda, linked.usda and linking.png (GPU, 1024 spp per view)
```

The toy's own material reads its textures from `opdef:` paths (inside a Houdini asset
definition), which Punk Ray can't open yet, so the scene binds a plain orange rubber over it.
