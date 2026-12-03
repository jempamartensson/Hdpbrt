# Nested dielectrics: whisky on the rocks

A tumbler of whisky with two ice cubes. Left: with dielectric priorities. Right: the same scene
without them.

![Priorities on (left) and off (right)](nested.png)

## The problem

Three transparent materials touch each other here: glass (IOR 1.5), the drink (1.333) and ice
(1.31). How much light bends at a boundary depends on the IORs on *both* sides of it. Between
ice and the drink that is 1.31 against 1.333, almost nothing, which is why ice is hard to see
in a drink.

A renderer that treats each surface on its own assumes air on the other side. Two shared
boundaries are also hard to model exactly: the drink's outer surface would have to match the
glass's inner surface exactly. The usual approach (Karma, Arnold and others) is to model the
liquid a little too big, so it overlaps the glass wall, and to give each object a **priority**.
Where objects overlap, the one with the higher priority owns the space, and the lower one's
surface inside it is ignored.

## What to look for

- **Ice under the surface.** Left: almost invisible, only faint edges, because ice and drink
  nearly share an IOR. Right: each cube refracts as if it were surrounded by air, with bright
  total internal reflections.
- **The drink against the glass.** Left: the drink meets the glass wall and base without a
  seam. Right: the drink's surface inside the glass wall counts as an air boundary, so there
  are extra refractions and a dark line along the base.
- **Above the surface** the ice is in air on both sides and looks the same in both.

## Setting it up

Priority is Karma's primvar, which Punk Ray reads as is:

| Object | `primvars:karma:object:dielectricpriority` | IOR | Note |
|---|---|---|---|
| Glass | 0 (highest) | 1.5 | 3 mm wall, 8 mm base |
| Ice | 1 | 1.31 | rounded cubes (Catmull-Clark with semi-sharp creases) |
| Drink | 2 | 1.333 | modelled 1.2 mm into the glass wall and base; amber interior medium |

As in Karma, 0 is the highest priority and is the default for any glass without the primvar,
once one object in the scene has it. That is why the right image is a separate render
(`nested_off.usda`, no priorities anywhere): a stage that mixes the two would give every
unmarked glass priority 0.

In Houdini, set the primvar with a Render Geometry Settings LOP (Karma's "Dielectric
Priority") or any primvar edit.

Colour comes from the media: the drink's `transmission_color` (0.85, 0.5, 0.18) at
`transmission_depth` 6 cm; the ice is faintly blue. The media follow the priorities too: inside
the ice the path is in the ice's medium, not the drink's, so the ice cubes keep the drink's
colour out.

## The scene

- `make_nested.py` (hython) writes `nested_on.usda` and `nested_off.usda`. The glass and the
  drink are revolved profiles with exact normals.
- Lights: a 5600 K soft box front left and Houdini's `skylit_garage` HDRI (CC0, HDRI Haven,
  in `$HFS/houdini/pic/hdri`; `render.sh` converts it to `garage.exr`).
- A striped backdrop, so the refraction shows up as bent lines.
- Camera: 50 mm, 640×800 per image. Render Settings `/Render/nested`: `pbrt:maxDepth` 48
  (glass, drink and ice together need many bounces).

## Rendering

```bash
examples/nested/render.sh   # writes nested.png (GPU, 1024 spp per image; SPP=..., PUNKRAY_DEVICE=cpu)
```

Nested dielectrics work with the CPU and GPU integrators (volpath, wavefront), not with BDPT.
`tests/nested/nested_dielectrics.py` checks them against a scene modelled with exact shared
interfaces.
