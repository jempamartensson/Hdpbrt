# Punk Ray: working notes for Claude Code

Punk Ray (formerly hdPbrt) is a spectral renderer based on pbrt-v4 with a Hydra render
delegate (HdPunkRay), used from Houdini 22 Solaris (Indie licence since 2026-11-29; Apprentice
before) and Blender 5.3. It renders on the CPU and, through HIP (`punkray-hip`, GPUPLAN.md),
on the Strix Halo iGPU (gfx1151, 128 GB shared memory). Discrete GPUs aren't tested yet
(`HWPLAN.md`). This repo is `git@github.com:jempamartensson/Punk-Ray.git` (branch `main`;
renamed from `Hdpbrt` on 2026-11-30, GitHub redirects the old URL). The local folder is still
`~/dev/pbrt_hydra/hdPbrt`. It pushes over SSH with `~/.ssh/id_ed25519`, which is on Jens's
GitHub. There are no HTTPS credentials and no `gh`.

Full design and gotchas: `docs/BUILD_NOTES.md` (the same file as `~/dev/pbrt_hydra/BUILD_NOTES.md`).

## Layout on this machine

- `~/dev/pbrt_hydra/`: the working tree.
  - `Punk Ray/`: this repo (delegate source, `blender/hydra_punkray` add-on, patches, docs, tests).
  - `src/pbrt-v4`: pbrt-v4 at `20e41fd` plus branch `punkray` (81 commits, the same as `patches/`;
    regenerate from this repo with `git -C ../src/pbrt-v4 format-patch -q 20e41fd -o "$PWD/patches"`;
    a relative `-o` lands inside the pbrt checkout).
  - `src/OpenUSD-26.08`, `src/oneTBB-2022.3.0`, `src/usd-blender-generated`: headers for
    the Blender flavor.
  - `build/pbrt`, `build/hdpbrt-houdini`, `build/hdpbrt-blender`: build dirs. Since
    2026-11-25 they use `/opt/hfs22.0.508` (HFS, and the Blender flavor's PYTHON_INCLUDE):
    the `/opt/hfs22.0` symlink still points at the removed 22.0.368. `src/osd-include/opensubdiv`
    (the Blender flavor's OpenSubdiv headers) pointed through that symlink: the Blender build
    kept OpenSubdiv 3.5 objects and failed to load in Blender (3.7) until it was repointed at
    22.0.508 on 2026-11-26.
  - `install/houdini`, `install/blender`: hdPunkRay.so, plugInfo.json, and symlinks to pbrt and
    imgtool.
  - `houdini/dso/usd_plugins/`: what Houdini loads through `HOUDINI_PATH`.
  - `build.sh`: full local rebuild. The repo's `scripts/build.sh` is the portable version.
  - `test/`: scenes, renders, `viewport/` (live-viewport test). The repo copy is `tests/`.
- Houdini package: `~/dev/houdini_packages/hdpbrt_pkg`. rez package: `hdpbrt-0.1.0` in
  `~/dev/rez_packages`. Jens runs `rez env houdini-22 hdpbrt -- houdini`.
- Blender add-on symlink: `~/.config/blender/5.3/scripts/addons/hydra_punkray`.

## How it works (short)

Hydra prims become PLY files plus a `.pbrt` scene. pbrt runs as a child process
(`pbrt --display-server 127.0.0.1:<port>`) and streams its progressive image over the tev
protocol. The final image comes from the PFM pbrt writes. The pbrt patches are:
1. Exit when `PBRT_PARENT_PID` dies.
2. RGBFilm `"bool punkraydepth" true` records the nearest first-hit camera-space z and streams
   it as display channel `Z`.
3. RGBFilm `"bool punkrayids" true` records the `punkrayprimid` (shape parameter) and
   `punkrayinstanceid` (`Attribute "shape"` before `ObjectInstance`) of the nearest first hit,
   streamed as channels `primId`/`instanceId`. They fill the selection AOVs.
4. RGBFilm `"bool punkrayalpha" true` records coverage (the filter-weighted share of camera
   samples whose first hit is a surface) and streams it as channel `A`. The delegate asks for
   it only when the scene has no dome (and no fallback white environment); then the color AOV
   gets that alpha and pbrt's color is already premultiplied. Alpha comes only from the stream
   (the final PFM has RGB only; pbrt sends one last update on exit).
5. Deformation blur: `TriangleMesh` can hold end-pose vertices (`p1`, `n1`) and blends by ray
   time over `time0..time1`. `trianglemesh` takes `"point3 P1"`/`"normal N1"`, `plymesh` takes
   `"string motionfilename"` (PLY with the same vertices); both take `"float motiontimes"`.
   Bounds cover both poses; Area/SolidAngle use the start pose. Not for quads/displacement.
6. N-key motion. An `ObjectInstance` takes `Attribute "shape" "float punkraymotionxforms"
   [16*N]` (world-from-instance, Transform layout) and `"float punkraymotiontimes" [N]`;
   `MotionPrimitive` picks the segment by ray time (each segment an `AnimatedTransform`).
   Meshes hold N poses: `plymesh` `"string motionfilenames" [...]` + `"float motiontimes"
   [N]` (filename is pose 0; patch 5's `motionfilename` still works).
7. `Transform::Decompose` handles reflections (pbrt had `XXX TODO FIXME deal with flip`):
   an improper rotation is negated so the reflection lands in the scale. Without it an
   animated camera (our camera matrix flips z) looks the wrong way.
8. USD light shaping on `DiffuseAreaLight` and `PointLight` (`PunkRayShaping` in lights.h):
   `shapingfocus`, `shapingfocustint`, `shapingconeangle` (degrees), `shapingconesoftness`,
   `shapingies` (1-channel PFM, u = phi/2pi, v = theta/pi). Axis -z in light space.
9. Light/shadow linking in volpath: shapes `"integer punkraylinks"` (collection bits;
   [-1] = none; absent = all), lights `punkraylightlink` / `punkrayshadowlink`. Unlit
   surfaces skip the light in SampleLd and for BSDF-sampled emission (previous vertex's
   mask); shadow rays pass through non-member surfaces. Light link fields live on
   `LightBase`; dispatch over the 9 light types needs `DispatchCPU` on a const Light
   with a *named* lambda (pbrt's >8-type fallback forwards it as an lvalue).
10. USD light behavior: `DistantLight` `"float punkrayangle"` (angular diameter; a cone of
   radiance, an `Infinite`-type light that escaping rays hit, not seen by camera rays);
   area lights allowed on `interface` shapes (emit, never block or shadow);
   `DiffuseAreaLight` `"bool punkraycamera"` / `"rgb punkraytint"` (image tint); shaping
   `"float shapingframe"` [9] (rotation, for the rotated cylinder).
11. Display channel buffers include the channel name in their size. Patch 3's "instanceId"
   (10 characters) overflowed pbrt's `title.size() + 32` by 2 bytes: random malloc aborts
   (status 134) depending on the temp path length. Fixed 2026-11-22.
12. Material `"punkraylayered"` (`PunkRayLayeredMaterial` / `PunkRayLayeredBxDF`): MaterialX-style
   layering of a GGX dielectric specular lobe over Lambert, as Typhoon and MaterialX do it:
   f = w * tint * f_ggx(FrDielectric) + (1 - w * E_spec(cos theta_o)) * R / pi. E_spec is the
   untinted single-scatter albedo, tabulated at material creation (`PunkRayInitDielectricAlbedo`,
   33 cos x 33 sqrt(alpha) x 25 eta, numerically integrated: no Typhoon/USD LUTs). Not
   reciprocal (view-direction throughput, like MaterialX). Params: `reflectance`, `roughness`
   (`remaproughness`), `float eta`, `specularweight`, `speculartint`. Two-sided. White furnace:
   exactly 1 at every roughness (pbrt's coateddiffuse: 0.44-0.87, why it looked dark).
13. `DielectricMaterial` `"spectrum transmissiontint"` (texture ok): multiplies every
   transmission event (in and out), like MaterialX's dielectric tint.
14. volpath: a scattered ray (depth > 0), or a camera ray at a camera-visible emitter, that
   reaches an emitting `interface` shape (a USD light) ends the path there after adding its
   MIS-weighted emission, from either side, as Typhoon does. Before, rays passed through the
   light: in the shader-ball box they reached the grey backplanes behind the rect lights,
   +15-19% light per bounce from bounce 2 on, ~1.07x overall. Shadow rays still pass, and
   camera rays still pass camera-hidden lights.
15. `punkraylayered` layers: `sheenweight`/`sheencolor`/`sheenroughness` (Charlie D x Ashikhmin
   V, alpha = roughness, as Typhoon for both pbrlib sheen modes; albedo tabulated like
   E_spec) under the specular (standard_surface sheen) or on top (`bool sheenontop`: OpenPBR
   fuzz, pbrlib sheen_bsdf); `transmittance`: straight eta-1 transmission base (thin walls).
   Each layer scales those below by 1 - w * E(wo). Furnace: 1.000 for all combinations.
16. `punkraylayered` coat: `coatweight`, `coatroughness` (alpha unless remapped), `coateta`,
   `coattint` (multiplies every layer under the coat). Above the specular, under
   `sheenontop` sheen. `PunkRayDielectricLobe` is shared by coat and specular.
17. `DielectricMaterial` `"float punkraytopweight"`: transmission also scaled by
   1 - w E_R(|cos theta_o|) (albedo table). For pbrlib layer(dielectric R over dielectric T):
   MaterialX/Typhoon apply the top's layer throughput on top of the T lobe's own (1 - F), so
   transmission pays Fresnel twice per crossing. standard_surface glass uses it too (its
   MaterialX graph is that layer; weight = specular); OpenPBR glass doesn't.
30. `DielectricMaterial` `"float punkrayreflectionroughness"` (or `punkrayreflection{u,v}roughness`,
   same remap rule as `roughness`): the reflection lobe gets its own GGX distribution, the
   transmission keeps `roughness`. Split lobes are chosen by the macro Fresnel (clamped
   0.05-0.95) and sample their own microfacets; patch 17's top weight then uses the
   reflection roughness and, from inside, a reflection albedo with TIR (without it a wide
   transmission lobe adds to a TIR'd sharp reflection: furnace rim 1.34).
31. `ObjectInstance` light linking: Attribute "shape" "integer punkraylinks" [...] before an
   ObjectInstance is the instance's own membership, OR'ed into its prototype shapes' masks
   on each hit (native instances share one prototype; categories come per instance from
   `HdPunkRayInstancer::ComputeInstanceCategories`, flattened over nested instancers; a
   point instancer's own categories go on all its instances).
32. volpath: escaped rays weight each infinite light by its own pdf (pbrt multiplied `r_l`
   in place, so a second infinite light lit in the same direction, e.g. a dome and a
   distant light's cone, got both pdfs: fireflies, depending on the lights' order).
33. Burley diffuse (`PunkRayBurley`, as MaterialX burley_diffuse_bsdf and Typhoon): `diffuse`
   `"bool punkrayburley"` makes "roughness" Burley's instead of EON's; punkraylayered
   `"bool diffuseburley"` does the same for "diffuseroughness". f = rho/pi F(mu_i) F(mu_o),
   F(c) = 1 + (F90 - 1)(1 - c)^5, F90 = 0.5 + 2 r cos^2(theta_d); cosine sampling.
34. punkraylayered OpenPBR coat darkening per shading point: `"float coatdarkening"` (coat
   weight x coat_darkening) multiplies the coat tint by lerp(1, (1 - K) / (1 - E K), w), K =
   1 - (1 - F0) / n^2 from `coateta`, E = lerp(diffuse reflectance + `"rgb coatdarkeningadd"`,
   metal F0 x min(metalscale, 1), metal weight) (Typhoon's base albedo).
35. `nanovdb` medium Karma pyro mode (`"bool punkraypyro"`, `PunkRayPyro`): `punkraydensityrange`
   remap; with `"bool punkrayfire"` the temperature grid emits color(T) x intensity(T) per unit
   length (`MediumProperties::LeIsCoefficient`: volpath adds Le, not sigma_a Le), intensity =
   `punkrayfireintscale` x clamp over `punkrayfireintrange`, color a two-key ramp
   (`punkrayfirecolor0/1` over `punkrayfirecolorrange`) or blackbody(T x `punkrayfiretempscale`)
   from `punkrayfirebbtable` [K r g b ...] (else MaterialX's formula); RGB through
   RGBIlluminantSpectrum / photometric(illuminant), like pbrt's lights. Majorant cells the
   temperature can reach get >= 1 and SampleRay a sigma floor of 4 / cell, so fire without smoke
   is sampled.
36. ACEScg: `RGBColorSpace::ACEScg` ("acescg", AP1, ACES white, its own rgb2spec table; EXR
   chromaticities find it too). `"string colorspace"` on imagemap textures, diffuse area lights
   and infinite lights overrides an image's primaries (pbrt otherwise takes the file's metadata,
   else sRGB). RGBFilm `"bool punkraykeepcolorspace"` writes the PFM in the film's color space
   (pbrt converts PFM/PNG output to sRGB; the display stream was never converted, so without it
   the final image and the stream disagree).
37. Spectral lights and camera: `Lambda_max` 830 -> 1100 nm (visible rendering unchanged: camera
   wavelengths still come from SampleVisible, the CIE curves are 0 beyond 830). Lights take
   `"bool punkraypowernormalize"`: the spectrum carries the radiant power (360-830) of the color
   space's white at 1 nit instead of luminance 1 (an infrared spectrum has none). RGBFilm sensor
   `"punkraybands"` + `"float punkraysensorbands"` [center FWHM] x 3 (nm): Gaussian responses
   written raw (XYZFromSensorRGB = the output space's XYZFromRGB), each normalized so an
   equal-energy spectrum with white's visible power reads 1, and wavelengths sampled uniformly
   over the bands' +-3 sigma (PixelSensor::PunkRaySamplesRange, FilmBase::SampleWavelengths).
38. Infrared reflectance: `diffuse` and `punkraylayered` take `"float punkrayir"` (reflectance above
   the red edge), `"float punkrayiredge"` (nm, default 720) and `"float punkrayirwidth"` (60). The
   reflectance texture is wrapped in a SpectrumMixTexture that blends per wavelength (smoothstep
   across the edge; `SetHdPunkRayInfrared`) instead of by `amount`.
39. Displacement on `plymesh` (pbrt's own `TriQuadMesh::Displace`, extended): screen-space dicing
   with `"float punkraydicepixel"` (pixel size: radians, CameraWorld so the camera is at the
   render-space origin; world units with `"bool punkraydiceortho"`) and `"float punkraydicerate"`
   (edge length in pixels); `"float punkraydiceview"` [16] (camera from render space, USD camera
   looking down -z) + `"float punkraydicewindow"` [4]: edges outside the window (+10%) or behind
   the camera count `"punkraydiceoffscreen"` (0.25) as long; `"float punkraydicexform"` [16]
   (world from object for shapes inside ObjectBegin/Identity: the nearest instance);
   `"integer punkraydicemaxtris"` (refinement stops past it and restarts with the edge length
   doubled, warning); with dicing on, vertices sharing a position (unwelded seams) displace along
   their averaged normal and get averaged normals afterwards (no cracks); displacement =
   `punkraydisplacementscale` x (texture + `punkraydisplacementoffset`).
40. Vector displacement on `plymesh`: `"bool punkrayvectordisplacement"` reads the displacement
   texture (must be a float `imagemap`; `FloatImageTexture::EvaluateRGB`) as RGB, a vector in
   (dPdu, dPdv, N) space (MaterialX `ND_displacement_vector3`): d = `"float punkrayvdispscale"`
   [3] x rgb + `"float punkrayvdispbias"` [3]. `TriQuadMesh::ComputeTangents`: unit tangents from
   the uvs summed over vertices sharing position and uv, orthogonal to N (dPdv also to dPdu);
   `Displace` passes them to a callback that takes them (`std::is_invocable`), only when asked.
41. Procedural displacement: `"string punkraygraph"` on `plymesh` (in place of the displacement
   texture) is a register program (`util/punkraygraph.h/.cpp`: "op dst operands;...", constants
   "c", "out"; registers of 4 floats, floats broadcast so componentwise ops cover the FA
   variants) evaluated per vertex: math, mix/clamp/smoothstep/remap/if*/switch, dot/length/
   cross, extract/combine/convert, rotate2d/3d, object/world position/normal/tangent/bitangent,
   uv, MaterialX reference noise (perlin, fractal, cell, worley: mx_noise.glsl, OSL's) with
   Karma's vector2/vector4 variants (mxstd.h), image lookups (`"string punkraygraphimages"`
   file/encoding pairs). `"float punkraygraphcamera"` [3] (world position of the render origin)
   gives world space; displacement scalar (`punkraydisplacementscale`/offset) or vector
   (`punkrayvectordisplacement`).
42. Displacement with deformation motion and primvars: `TriQuadMesh::Displace` takes the other
   poses (`Pose` p/n; plymesh reads `motionfilenames` before displacing), logs Refine's splits
   (`splitParents`) and replays them on each pose (same topology), then displaces every pose
   (its own normals/tangents) for `TriangleMesh::SetMotion`; dicing follows the first pose.
   `TriQuadMesh::attr`/`attrWidth`: per-vertex attributes averaged by Refine;
   `"string punkrayprimvars"` [name width file ...] loads raw float32 files (width per PLY vertex),
   `"string punkraygraphprimvars"` [name width ...] are the graph's slots ("pv slot default" op,
   `PunkRayGraph::BindPrimvars`; a missing primvar gives the default).
43. Surface primvars: `plymesh` keeps `punkrayprimvars` (now read for every plymesh, not only
   displaced ones) on the final `TriangleMesh` (`SetPrimvars`; names interned by
   `PunkRayPrimvarId`, util/punkrayprimvar.h). Triangle hits carry `PunkRayPrimvarHit` (vertex
   indices + barycentrics) in SurfaceInteraction -> TextureEvalContext (copied through instance
   transforms). Textures `"punkrayprimvar"`: float (`"string primvar"`, `"integer component"`,
   `"float default"`, `"float scale"`, `"float power"`) and spectrum (`"float default"` [3],
   RGB in the scene's color space, albedo/unbounded/illuminant by use). Not on quads (bilinear
   patches), bump contexts or non-mesh shapes (default). Graph slots now bind by name and
   width (merged primvar lists may hold one name at two widths).
44. Per-shape primvars on any shape: `"string punkrayshapeprimvars"` [name width ...],
   `"float punkrayshapeprimvarvalues"` (per primvar count x width), `"integer
   punkrayshapeprimvarcount"` (1, or a curve's Bezier segment count + 1). Read once per Shape
   statement (scene.cpp `PunkRayReadShapePrimvars`) and set on its GeometricPrimitives, which
   fill the hit's `PunkRayPrimvarHit` (before the alpha test) when the shape has no per-vertex
   primvars of its own. Curves: `CurveCommon::punkraySeg` (segment index) and the hit's u go in
   the hit (v[0], b[0]); values interpolate linearly between that segment's boundaries.
45. punkraylayered: `"coatdarkening"` (patch 34) is a float texture (weight x coat_darkening can
   vary) and `"texture punkrayeta"` optionally replaces the constant `"eta"` of the specular
   lobe per shading point (clamped >= 1.0001; the albedo tables are indexed by eta anyway).
46. Emission textures: AreaLightSource "diffuse" `"string punkrayltexture"` names a spectrum
   texture (its illuminant version) that replaces L (times `scale`; L still sets the color
   space normalization). `Light::L` / `DiffuseAreaLight::L` take an optional
   `PunkRayPrimvarHit *`: `SurfaceInteraction::Le` passes the hit's, `SampleLi` the sampled
   point's (`ShapeSample::punkrayPrimvars`, set by both Triangle::Sample). Power for light
   sampling (`Phi`, `Bounds`): mean / max of the texture at 8 points of the shape x 3
   wavelengths (`SetHdPunkRayTexture`, floor 1e-3 so it stays sampled). Triangles only carry
   primvars (meshes; Punk Ray only makes meshes emit).
47. Instanced and moving emitters. An AreaLightSource inside ObjectBegin is kept (pbrt warned
   and dropped it). `BasicScene::CreateLights` (per-shape part now the `makeAreaLights` lambda)
   gives each emissive shape of a definition triangle lights in prototype space (not scene
   lights; `punkraySlot` / `punkrayTri` mark them) and a shared `PunkRayMeshEmitter` (per triangle:
   light, area, unit normal, bounds power; alias table by power; bounds, normal cone), and each
   instance one `DiffuseAreaLight` per emissive shape in mesh mode (`SetHdPunkRayMesh`, a copy of
   the first triangle light for the emission parameters) with `PunkRayLightXform` (static,
   ActiveTransform or N keys). Mesh mode: `SampleLi` picks a triangle by power, a point by area
   in prototype space, transforms it at `ctx.time`; pdf = P(tri) / (A x areaScale) x d^2 / cos
   (areaScale = |det M| |M^-T n|); `Phi`/`Bounds` sum the triangles scaled to the instance
   (normal cone kept only for static similarity transforms). Hits: Transformed/Animated/
   MotionPrimitive swap a prototype light for the instance's (`PunkRayInstanceEmitter`,
   `SetHdPunkRayLights`, arrays in `BasicScene::punkrayInstanceLights` by instance index) and set
   `SurfaceInteraction::punkrayEmitterTri`; path and volpath use `PunkRayAreaPDF(light, ctx, wi,
   hit)` for the MIS pdf (mesh mode can't answer PDF_Li(ctx, wi)). `LightSampleContext::time`
   (from the interaction): area lights sample deforming shapes at the right time too.
   `CreatePrimitivesForShapes` takes the area-light map, definitions use their own. Not for
   SampleLe (light-path integrators) or AnimatedShape area lights inside definitions.
48. Per-instance primvars: `ObjectInstance` reads Attribute "shape" `"string
   punkrayinstanceprimvars"` [name width ...] + `"float punkrayinstanceprimvarvalues"` (one value
   each) into `InstanceSceneEntity::punkrayPv*` (the `punkrayTag` lambda tags all three instance
   kinds); `CreateLights` builds `BasicScene::punkrayInstancePrimvars`; the instance
   primitives set `PunkRayPrimvarHit::inst/instCount` on hits, which `Lookup` checks before the
   shape's (USD: instance primvars override the prototype's); instanced emitters pass them to
   their samples (`DiffuseAreaLight::punkrayInstPv`). Alpha textures are evaluated inside the
   prototype (before the instance adds its primvars): per-instance opacity doesn't cut out.
49. Wavefront integrator (`--wavefront`, the GPU path's integrator; GPUPLAN.md phase W) brought
   up to volpath's Punk Ray behaviour, checked on the CPU against volpath
   (`tests/gpu/compare_backends.py`). Upstream fixes: infinite lights were collected by class
   (`l.Type() == LightType::Infinite` now, so the angular DistantLight is seen), depth was
   gated by loop iteration (now per ray; loop cap maxDepth + 64 + 256),
   `MediumSampleQueue::Push(RayWorkItem, tMax)` left depth unset, the `VisibleSurface` SOA
   dropped the ids (patch 3). Punk Ray features ported: interface emitters end paths (14),
   light/shadow linking (9, 31; helpers `PunkRayLit`/`PunkRayBlocks`/`PunkRayInLink` moved to
   lights.h, `LightSampleContext::punkrayLinkMask`), camera-hidden lights, primvar emission and
   mesh-emitter MIS pdfs (46, 47: `PunkRayAreaPDF(light, ctx, wi, p, n, time, tri)`; work items
   carry time, emitter triangle, primvar hit), terminator lift (26), thin-wall pass-through
   (27: `PunkRayLayeredMaterial::PunkRayThinWall()`, shadow rays through `TraceTransmittance`
   when the scene has thin walls or shadow links), subsurface walk budget (23: per-ray
   `sssSteps`), pyro `LeIsCoefficient` (35), hero-only MIS averages (24: `PunkRayMisAverage`
   in util/spectrum.h). CPU display stream sends A/Z/primId/instanceId as volpath does.
   Test hook (both integrators): `PUNKRAY_DUMP_AOVS` makes `RGBFilm::WriteImage` also write
   `<image>.za.pfm` (depth, coverage) and `.ids.pfm`. Volpath images are bit-identical to
   patch 48 (it keeps its own copy of the terminator weight: the inline shared one changes
   FP contraction).
50. HIP backend (GPUPLAN H1): `cmake -DPBRT_GPU_BACKEND=HIP -DGPU_TARGETS=gfx1151
   -DCMAKE_CXX_COMPILER=/opt/rocm/llvm/bin/clang++` builds `punkray-hip` (in `build/pbrt-hip`):
   the CUDA-language files compile as HIP (`-fgpu-rdc`), the rest as plain C++. GPU code uses
   `gpu/backend.h`'s `gpu*` names and `GPU_CHECK` (CUDA or HIP runtime), never raw cuda*/hip*;
   `gpu/backend.cpp` holds calls that differ and `GPUSelfTest` (`pbrt_test --test-filter
   GPUBackend*`). Macros in `pbrt.h`: `PBRT_GPU_HIP`, `PBRT_GPU_CUDA`, `PBRT_GPU_LANG`. HIP
   specifics: no directed rounding (CPU's conservative NextFloatUp/Down), no mipmapped texture
   objects (level 0), NanoVDB wrapped in `force_cuda_host_device`, MemcpyToSymbol targets
   `__device__` in both passes. Punk Ray data read by kernels lives in the scene allocator (albedo
   tables copied on GPU runs, mesh-emitter vectors, IES image, the aggregate's shapes). `--gpu`
   stops after loading (no HIP aggregate until H3); `--gpu-hybrid` runs the kernels on the GPU
   with CPU ray tracing (`CPUAggregate`, synchronized around each call; matches CPU wavefront on
   all 76 comparison scenes). GPU image textures honor `encoding` and `colorspace` (non-sRGB
   8-bit decoded to half), keep MIP levels (no anisotropy on HIP); displacement gets CPU
   versions of its image textures (`NamedTextures::ShapeFloatTextures`). AMD's workaround for a
   ROCm miscompile in `DiffuseTransmissionBxDF::f`. OptiX, the interactive window and imgtool's
   OptiX commands are CUDA-only. CPU output unchanged.
51. GPU ray tracing on HIP (GPUPLAN H3a): `punkray-hip --gpu` traverses pbrt's own BVH and
   primitives in kernels (`CPUAggregate` launches its entry points as kernels on GPU runs;
   `PunkRayForQueued`), so every Punk Ray hit feature matches the CPU exactly. Primitive dispatch,
   all primitive/BVH `Intersect`/`IntersectP` and curve intersection are host-device (kd-tree:
   device stub). On GPU runs BVH nodes, primitive arrays, `MotionPrimitive` keys and every
   primitive/BVH object are in managed memory (`GPUVisibleAllocator`, `GPUVisibleNew` in
   `gpu/memory.h`); CPU runs keep their allocations. 76/76 vs CPU wavefront; HIPRT traversal
   (H3b) is the speed step.
52. HIPRT traversal (GPUPLAN H3b): `PBRT_HIPRT_PATH` (default `../hiprt`, a built HIPRT 3.2
   checkout) compiles HIPRT's device library for `GPU_TARGETS` and device-links it into
   `punkray-hip`; libhiprt builds BVHs, compiling its build kernels at run time from `HIPRT_PATH`
   (pbrt sets it to that tree; cache `PUNKRAY_HIPRT_CACHE`, default `~/.cache/punkray/hiprt`).
   GPU runs traverse an AABB-list geometry over the root BVH's primitives whose leaf test is the
   primitive's own `Intersect` (`gpu/hiprt.h/.cpp`, `intersectFunc`): hits identical to pbrt's
   BVH; `PUNKRAY_HIPRT=0` turns it off. `--bvh-quality fast|balanced|quality` (default quality).
53. GPU delegate support (GPUPLAN H4): `GPUInit` prefers a discrete GPU without `--gpu-device`;
   HIP streams the display from the film (all channels); `GPUVisibleNew` uses per-thread
   monotonic buffers over managed memory.
54. GPU performance (GPUPLAN H5): hardware HIPRT triangles for static alpha-free top-level
   triangles (pbrt's Intersect confirms the candidate; rejected candidates fall back to pbrt's BVH;
   `PUNKRAY_HIPRT_TRIANGLES=0` off), `PBRT_HIP_LAUNCH_BOUND` 256 (fewer spills), 2M work items per
   pass on HIP (`PUNKRAY_WAVEFRONT_BATCH`), HIPRT builds from the cache dir (Orochi's `./cache/`).
55. SYCL backend layer and software GPU textures (GPUPLAN S2/S3): `PBRT_GPU_BACKEND=SYCL`
   (DPC++, `PBRT_SYCL_TARGETS` default native_cpu; backend kernels only, wavefront needs S2b),
   device globals via `PBRT_GPU_GLOBAL(_DEF)`/`PBRT_GPU_CONSTANT(_DEF)`; GPU `imagemap` uses the
   CPU image textures (MIPMap in managed memory) on every backend, `PUNKRAY_GPU_TEXTURES=hardware`
   for CUDA/HIP texture objects. SYCL tests run on the CPU device only (a gfx1151 SYCL run hung
   the iGPU and the desktop, 2026-11-29).
56. OpenImageDenoise (GPUPLAN L3): RGBFilm `"bool punkraydenoiseaux"` (first-hit albedo + camera-space
   normal guides) and `"bool punkraydenoise"` (OIDN RT filter in WriteImage; file and final display
   update denoised; `PUNKRAY_OIDN_DEVICE`); optional `PBRT_OIDN_PATH` (default
   `src/oidn-2.5.1.x86_64.linux`). Delegate setting `pbrt:denoise`.
57. Gaussian splats (GPUPLAN L5): shape `"punkraygaussians"` (binary splat file, format in
   shapes.cpp; stochastic acceptance alpha = min(0.99, opacity exp(-q/2)) hashed from the ray;
   emission-only hits via `SurfaceInteraction::punkraySplatCS/RGB`, handled in volpath and in
   `CPUAggregate::IntersectClosest` for wavefront/HIP). Delegate rprim `HdPunkRayParticleField`
   (splats.cpp, prim type particleField), `pbrt:splatIntensity`. Also: tracked-memory
   deallocation of unknown pointers is a LOG_FATAL (an intermittent GPU crash there, 2/~100 runs
   of mat_open_pbr--glass on 2026-11-29, not reproduced since).
58. Real lenses (GPUPLAN L6): realistic camera extended lens format `# punkray-lens 2` (vd=,
   sellmeier=, k=, a=A4..A16; `# focus` gap tables), hero-wavelength dispersion, Newton aspheres,
   `punkrayfstop`/`punkrayfocallength`/`punkraynormalizeexposure`. 4-column files: same images to float
   rounding (not bit-identical: any change in TraceLensesFromFilm shifts FMA contraction).
   Delegate: camera `pbrt:lensFile`/`pbrt:apertureShape`; tools/lens (converter, glass.json).
59. Film sensor (GPUPLAN L7): `"string sensor" "punkrayfilm"` (`punkrayfilmsensitivity` [lambda r g b],
   `punkrayfilmilluminant` CCT; neutral at the reference light reads its luminance). Delegate:
   camera `pbrt:sensor film`, `pbrt:filmStock`, `pbrt:filmExposure`; tools/filmsim (post, OCIO,
   spektrafilm importer: data local only, never in this repo, see data/film/README.md).
60. Camera sensors (GPUPLAN L8): `"string sensor" "punkraytable"` (`punkraysensorfile` CSV, `# exposure_k:`),
   `"bool punkrayrawsensor"` for named/table sensors, tabulated wavelength pdf for raw/band/film
   sensors (`SampledWavelengths::PunkRaySampleTabulated`). Delegate: `pbrt:sensor` named/table,
   `pbrt:sensorFile`, `pbrt:rawSensor`; tools/camera/compare_raw.py.
61. GPU scene memory (GPUPLAN L2, option B): `--gpu-memory managed|device|host|auto` (HIP; auto =
   device on discrete GPUs, managed on integrated ones). device: `CUDATrackedMemoryResource`
   serves scene allocations from an arena reserved with `hipMemAddressReserve`, backed by device
   memory (64 MiB chunks) and host-mapped at the same addresses (`mmap MAP_FIXED`), so pointers
   built on the host hold in kernels; `PrefetchGPUAllocations` uploads it (`Upload(true)`) and
   freezes it: later allocations are managed, and the host must not write arena memory after.
   GPU-written state (film, work queues, pixel state, stats) is allocated under
   `CUDATrackedMemoryResource::ManagedScope`, outside the arena. A scene larger than the GPU's
   memory stops with a message (out of scope, Jens). host: all GPU allocations pinned host memory
   (what a dGPU without XNACK reads; for measurements). Images identical in all modes.
62. Warm spare and prompt exits (GPUPLAN L4 A): `--serve` initializes (GPU: HIPRT build kernels via
   `PunkRayHiprtWarmUp`) and waits for commands on stdin (a socket); the display connection opens
   with the scene. Progress-bar and display threads wait on condition variables (they slept up
   to 250 ms at the end of every render).
63. Persistent session (GPUPLAN L4 B): `--serve --persistent`; commands `render<TAB>log<TAB>scene`
   and `stop`, replies `accepted`, `declined`, `done<TAB>ok|stopped`. Keeps the built world
   (`PunkRayCPUWorld` in cpu/render.cpp; the `WavefrontPathIntegrator`) while a scene changes only
   Film/Camera/Sampler/transform lines before WorldBegin (`WorldKey` in cmd/pbrt.cpp), parses
   just that header with `punkrayWorldFromRender` (cameras.h: the world's render origin) and
   rebinds (`PunkRayRebind`: same pixel bounds and visible-surface needs). Anything else:
   `declined` and exit. Cancel: `punkrayCancelRender` (options.h), checked per tile and per
   wavefront pass. Per-render memory: `pstd::pmr::set_default_resource` (the default allocator
   now follows it) to a capture resource, and `CUDATrackedMemoryResource::BeginCapture/
   FreeCaptured` on the GPU; freed after each fast-path render.
   Anything the kept world points to must outlive the render: the `BasicSceneBuilder` is kept
   with the world (its transform cache holds shapes' and instances' transforms), and the
   integrator never reads the camera/film/sampler of a previous fast-path render (freed). Test
   persistent changes with an analytic sphere and an instancer, not meshes alone; an ASan CPU
   build needs `ASAN_OPTIONS=detect_leaks=0:detect_stack_use_after_return=0`.
   `tests/restart/camera_moves.py` (sphere, disk, cylinder, instances, AOVs) runs 12 moves,
   a stop and a declined world change per mode (cpu, cpu-wf, gpu) against cold renders; run
   it after any change to `--serve`, the wavefront integrator or scene building. Freeing the
   builder after the first render makes all three modes segfault on move 1 (checked
   2026-11-30).
64-66. Punk Ray rename (RENAMEPLAN R1, R4, R5): binaries, `punkray*` scene-format names, notices.
67. HIPRT cache directory for every BVH build (`InHiprtCacheDir` in gpu/hiprt.cpp), including
   the warm spare's warm-up: Orochi otherwise writes `./cache` wherever pbrt runs.
68. GPU memory race: `CUDATrackedMemoryResource::do_deallocate` unregisters before freeing (freed
   first, the driver could hand the address to another thread's allocation before the erase:
   "freeing ... not allocated here", frequent under full CPU load).
69. Render stats to the delegate (GPUPLAN L11.1): `--display-stats` sends key/value pairs as
   display directive 100 (`PunkRayDisplayStat`/`PunkRayDisplayStage` in util/display.cpp; "pid"
   first; sent by the display update thread when changed, all again after a connect; off by
   default, tev doesn't know it). Stages: "Loading scene" (pbrt.cpp), "Building scene"
   (RenderCPU, PunkRayBuildCPUWorld, PunkRayCreateWavefront), the ProgressReporter's title
   ("Rendering", with `progress` 0..1 and `progress_elapsed` from its update loop; CPU, wavefront
   and GPU), "Denoising" (RGBFilm::Denoise). Not with `--quiet` (no ProgressReporter thread).
70. Problems to the delegate (GPUPLAN L11.3): `Warning`/`Error`/`ErrorExit` also call
   `PunkRayDisplayProblem` (stats key `problems`: unique "warning|error: msg" lines, at most
   20); ErrorExit's disconnect sends them before pbrt exits.
71. Statistics to the delegate (GPUPLAN L11.3c): with `--display-stats`, a disconnect hook
   (`PunkRaySetDisplayDisconnectHook`, run first in `DisconnectFromDisplayServer`) sends
   `PrintStats` as stat `statistics` and clears them (unless `--stats`), so a persistent pbrt
   reports each render on its own. The hook matters: the CPU integrator disconnects itself.
72. First-hit AOVs (GPUPLAN L15.1): RGBFilm `"string punkrayaovs" [P N Ng albedo uv]`, a
   packed per-pixel float array of filter-weighted means from the sample's `VisibleSurface`
   (escaped samples add 0; P/N/Ng in world space via `CameraTransform::WorldFromRender`;
   albedo like the denoiser guide). Streamed as display channels `aov:<name>.<i>` by volpath
   and wavefront (HIP uses the wavefront lambda: one path for CPU, wavefront and GPU).
73. Diagnostic AOVs (GPUPLAN L15.2): `punkray:pathDepth` (mean scattering vertices, as
   volpath's depth capped at maxdepth; wavefront writes the SOA field
   `VisibleSurface::punkrayPathDepth` in surfscatter/media), `punkray:nan` (fraction of NaN/Inf
   samples: RGBFilm::AddSample now drops them itself, so wavefront no longer poisons the
   pixel; CPU flags the ones it dropped), `punkray:variance` (variance of the pixel's mean
   luminance for independent samples; QMC samplers do better, so it is an upper bound),
   `punkray:sampleCount`, `punkray:time` (CPU only, seconds per pixel; wavefront warns).
   Unweighted per-sample statistics over all samples, escaped ones included.
74. Light-path AOVs (GPUPLAN L15.3): film AOVs `punkray:emission`, `background`,
   `directEmission` (both), and `diffuse`, `specular`, `diffuseTransmission`, `transmission`,
   `volume`, each also `...Direct`/`...Indirect` (`AovLpe`, a mask over 12 buckets; filter-weighted
   RGB, clamped like the beauty). A path is classified at its first scattering vertex: reflection
   or transmission (by the sampled direction's hemisphere), split per wavelength by the diffuse
   lobes' share of f (`BxDF::PunkRayDiffuseF`: all-diffuse BxDFs give f, others 0,
   `PunkRayLayeredBxDF` its base diffuse and subsurface entry/exit; sheen counts as specular),
   or a medium scatter (volume). Light reaching that vertex directly is direct; a subsurface
   walk's exit counts as the entry (Cycles). Camera rays: emission (emitters, medium
   emission, splats) or background (escaped). Volpath fills `VisibleSurface::punkrayLpe`
   (light sampling at the first vertex classified by the light's direction; `SampleLd`
   optional outputs); wavefront keeps a `PunkRayLpeState` per pixel sample (allocated only
   when asked; rebind declines if that changes) and files shadow-ray light after
   TraceShadowRays as `L - accounted`, so the aggregates are unchanged (splats add directly).
   Buckets sum to the beauty. pbrt's own BSSRDF and other integrators don't fill them.
75. Nested dielectrics (GPUPLAN L13, `punkraynest.h`): shape parameter `"integer
   punkraydielectricpriority"` (Karma's: 0 = highest) -> `punkrayNest` = id << 8 | priority on
   GeometricPrimitive and SurfaceInteraction (id = `punkrayprimid`, so a prim written as several
   shapes stays one object). If any shape has one, DielectricMaterial shapes without one get 0
   (Karma's default); otherwise nothing changes. A path keeps a `PunkRayNestStack` (4 entries: id,
   priority, IOR at lambda[0], interior medium; plus the medium outside the first one). A hit on
   an object that doesn't win the overlap (lower priority than the stack's best on entry; not the
   best on exit; ties: the latest entered wins) is a false interface: passed without a vertex,
   depth or sample (volpath: SkipIntersection, at most 64 in a row; wavefront: pushed at the same
   depth from intersect.h or media.cpp). Real hits refract by eta / the far side's eta
   (`MaterialEvalContext::punkrayEtaOuter`, `DielectricMaterial::GetBxDF`); transmission pushes
   or pops the object, and the path's medium becomes the winning entry's interior (a shape
   without a MediumInterface has none inside). Wavefront/GPU: a stack per pixel sample
   (`punkrayNest`, allocated only when `PunkRayNestInScene()`), reset with each camera ray.
   Shadow rays are blocked by nested dielectrics as by any dielectric.
76. Texture baking camera (GPUPLAN L10): `Camera "punkraybake"` (`PunkRayBakeCamera`, a fifth
   Camera type): `"string filename"` (PLY with uvs, object space), `"float meshxform"` [16] (world
   from object, Transform-statement layout), `"integer udim"` (tile; film pixels = its texels,
   row 0 = v top), `"float bias"` (default 1e-4 x the mesh's diagonal). Texel -> triangle map at
   creation (centre coverage, small triangles claim their centroid's texel); each sample finds
   its triangle in the 3x3 texels around (outside all: clamped to the nearest, so uv borders
   aren't darkened), and the ray starts at P + bias N pointing along -N, so every integrator
   (volpath, wavefront, GPU), AOV and LPE gives the surface's outgoing radiance along its normal.
   Texels with no triangle near get no ray (coverage 0). Differentials: CameraBase's finite ones
   (a texel's footprint). (Patch 77 replaced the clamp by exact coverage.)
77. Bake utility maps (GPUPLAN L10.2): film AOV `punkray:occlusion` (Karma's "Oc": the
   cosine-weighted unoccluded fraction around the shading normal at the first hit; film
   `"integer punkrayocsamples"` (16), `"float punkrayocmaxdist"` (< 0 unlimited), `"float
   punkrayocbias"` (1e-3, along the normal on top of pbrt's offset); `PunkRayOcclusion` in
   `punkraybake.h`, hashed Hammersley directions). Volpath/path fill
   `VisibleSurface::punkrayOcclusion` at the first hit; wavefront keeps a
   `PunkRayOcclusionState` per pixel sample (only when asked; rebind declines if that changes),
   recorded in surfscatter at depth 0 and traced by `CPUAggregate::PunkRayOcclusion` after each
   material evaluation (CPU, HIP, HIPRT; other aggregates leave it 0). `punkraybake` camera:
   each texel lists the triangles overlapping it (2D separating axes, CSR `texelStart`/
   `texelTris`); a sample inside none gets no ray, so coverage is the uv layout's (Karma's Af)
   and values at partly covered texels are premultiplied (Karma's padding un-premultiplies).
78. High-to-low baking (GPUPLAN L10.3): `punkraybake` `"string mode" "trace"` (Karma's trace
   mode): GenerateRay returns P_low along -N (or, with `"string cagefilename"` + `"float
   cagexform"`, a mesh with the low mesh's triangles, along cage point -> low point); the
   integrator calls `PunkRayRetarget(ray, closest)`, which probes both ways along that line
   (each probe starting `bias` behind P_low, so a coincident high surface is found; surfaces
   without a material, i.e. USD lights, are passed), takes the nearer hit within `"float
   tracemax"` and restarts the ray just outside it, still pointing back: every integrator, AOV
   and LPE then bakes the high surface. Volpath/path in `EvaluatePixelSample` (no ray: no
   sample), wavefront in `CPUAggregate::PunkRayBakeRetarget` after GenerateCameraRays (none:
   camera weight 0, ray sent off the scene). Film AOVs `punkray:bakeNt` / `bakeVd` / `bakeVdt` /
   `bakeDs` (Karma's Nt, Vd, Vdt, Ds): the texel's mean hit point and normal against the low
   mesh's frame at the texel centre (`PunkRayBakeFrame`: P, N, MikkTSpace T, B = sign N x T;
   computed by the camera for the film, `RGBFilm::SetPunkRayBakeFrames`). Nt = (n.T, n.B, n.N)
   (raw; Karma's LOP shifts it to 0..1), Vd = hit - P_low (world), Vdt in (T, B, N), Ds = |Vd|
   (Karma averages per-sample distances: differs on texels where the high surface crosses the
   low one). MikkTSpace: `src/ext/mikktspace` (Cycles' copy, Apache-2.0), only included by
   `util/punkraymikk.cpp` (it defines a `uint` macro; `LIKELY` defined there).
79. Images that emit light in the working space: an image whose color space isn't the scene's
   (`ColorSpace`) is converted to it with Bradford adaptation (`PunkRayAdaptRGBColorSpace` in
   util/colorspace) before it becomes illuminant spectra, so its white stays the working
   space's white: image infinite and portal lights, projection lights and image area lights
   convert their image at creation (`PunkRayEmissionToWorkingSpace` in lights.cpp, before
   SelectChannels so the copy lands in the light's allocator; normalization then uses the
   working illuminant), illuminant-type `imagemap` textures (emission textures, patch 46)
   multiply by the matrix at lookup (`SpectrumImageTexture::punkrayToIllum`). Before, pbrt used
   the image's own illuminant: a Rec.709 image emitted D65 white, bluish in ACEScg (R 0.96, B
   1.095 for a mid grey). Splats already did this. Albedo textures keep pbrt's spectral
   upsampling in the image's own space (unchanged). No change when the image is in the
   working space (Typhoon suites: Rec.709).

80. Shading lookups (GPUPLAN L12): textures `"punkraypointread"` (Karma's Point Read: `"string
   filename"` (pbrt point file, util/punkraypoints.h: "PRPOINT1", count, width, hasRadius, P,
   radius, attribute in point order), `radius`, `radiusscale`, `maxpoints` (<= 64), `linearfalloff`,
   `smoothrolloff`, `blendmode` 0-4; static kd-tree, bounded k-nearest, host-device) and
   `"punkrayvolumesample"` (a NanoVDB file's "value" grid, float or Vec3f, `"string filter"`
   nearest|trilinear, `"float default"` [3] outside the active bounds + half a voxel), float
   (`"integer component"`) and spectrum. Both take the lookup position from
   `PunkRayShadePosition` (textures.h): `"string source"` space (the hit in the texture's space:
   world at world scope) | primvar (`"string primvar"`, e.g. the delegate's object-space P) |
   constant (`"float position"` [3]).

81. VDB points in shading (GPUPLAN L12.3): `"punkraypointread"` also reads a NanoVDB point grid
   (`"string filename"` ending in .nvdb, written by the delegate's `punkray_vdb2nvdb --points`;
   `"string attrib"` / `"string radiusattrib"` name its blind data, "id" orders Atop):
   `PunkRayVdbPoints` (textures.h) walks the leaves and voxels within the radius. The k-nearest
   heap and blend are shared with the kd-tree cloud (`PunkRayPointHeap`, util/punkraypoints.h).
   `"float default"` [3]: the value where no point is within the radius (0 by default).

## Done in the 2026-11-22 session

1. **Blank Solaris viewport fixed.** Houdini's viewport (HdxTaskController, "Houdini VK")
   draws nothing from a delegate without a `depth` AOV, even when color is filled. The
   delegate now offers `depth` (Float32) and `primId`/`instanceId`/`elementId` (Int32, -1).
2. **Real depth.** It comes from patch 2 and is converted to NDC [0,1] with the projection
   matrix in `HdPunkRayRenderPass::_ToNdcDepth`. **Houdini VK expects reversed depth (1 = near,
   0 = far)**: with standard depth, the grid and handles disappear. The Houdini build reverses
   (`PUNKRAY_HOUDINI` define), Blender does not, and `PUNKRAY_REVERSED_DEPTH=0/1` overrides.
   Verified: the grid is hidden by the top of the sphere and shows in front of its lower half.
3. `PUNKRAY_DEBUG=1` prints the AOV bindings (name, format, size) on every execute, plus
   snapshot and depth ranges.
4. The repo was set up and pushed: README, Apache-2.0 LICENSE, `patches/`, `scripts/build.sh`
   (only syntax-checked, never run from a fresh clone), docs, tests.

## Rules and gotchas

- Build at no more than `-j8`, inside a memory cap:
  `systemd-run --user --scope -p MemoryMax=64G -p MemorySwapMax=0 ...`. No sudo.
- **Never `ninja install` over `install/houdini/hdPunkRay.so` while Houdini runs**, because it
  overwrites the mapped file. Build, then `cp` to a temp name and `mv` it over the old one.
  `ninja install` rewrites hdPunkRay.so in place even right after such a `mv` (CMake compares
  timestamps): to install the Houdini UI files (soho/, UsdRenderers.json) while Houdini runs,
  copy them by hand instead.
  Jens has to restart Houdini to load a new build.
- Never use `pkill -f` with a pattern that also appears in your own command line, because it
  kills your shell. Kill by PID.
- Houdini ignores `PXR_PLUGINPATH_NAME` set from a package. Register through `HOUDINI_PATH`
  and `dso/usd_plugins/plugInfo.json`.
- hython FrameRecorder tests (`test/hydra_render.py`) don't catch viewport problems. Use the
  live-viewport test.
- Husk: Jens has a Houdini **Indie** licence since 2026-11-29 (Apprentice refused third-party
  delegates). husk renders Punk Ray (checked 2026-11-30):
  `rez env houdini-22 hdpbrt -- husk -R HdPunkRayRendererPlugin -c /World/cam -o out.exr --res 320 240 tests/cycles_scene.usda`
  (or `-s /Render/<settings>` when the stage has a RenderSettings prim). The EXR carries
  `"__delegate": "HdPunkRayRendererPlugin"`; an unknown `-R` fails with "Unable to load render
  plugin". Prefer husk for batch tests: it goes through Solaris's own render path (Render
  Settings prims, render products/AOVs, frame ranges) and runs Karma and Punk Ray under one
  harness. husk can't select variants; use a wrapper layer (e.g.
  `tests/spectral/prism/prism_through_prism.usda`). Indie caps render resolution at 4K.

## Live-viewport test (without touching Jens's desktop)

1. Start a private headless compositor with a rootful X server. The rootless Xwayland of a
   headless gnome-shell hangs.
   ```bash
   # both.sh, run as: setsid dbus-run-session -- ./both.sh &
   gnome-shell --headless --virtual-monitor 1920x1080 --wayland --no-x11 --wayland-display=wl-hdtest &
   sleep 5; WAYLAND_DISPLAY=wl-hdtest Xwayland :7 -geometry 1920x1080 -fullscreen -ac -noreset &
   wait
   ```
2. Run Houdini on `DISPLAY=:7` with `QT_QPA_PLATFORM=xcb`, its own
   `HOUDINI_USER_PREF_DIR=<dir>/houdini__HVER__`, and
   `HOUDINI_SCRIPT_PATH=<dir with 123.py>:&`. The `123.py` runs
   `test/viewport/vp_test.py`. That script builds a scene (sphere, ground, sun, dome) with a
   Python Script LOP, switches the viewer to the renderer named in `VPT_RENDERER`, waits
   `VPT_WAIT` seconds, and flipbooks to `VPT_OUT`. See `test/viewport/run_real.sh`; its
   scratchpad paths need replacing.
3. To test a build without replacing the installed one, point `HOUDINI_PATH` at a temporary
   dir whose `dso/usd_plugins/plugInfo.json` includes a test install.
4. Afterwards, kill gnome-shell and Xwayland :7 by PID.
   If the shell runs from the VS Code snap, gnome-shell aborts with "Settings schema
   'org.gnome.desktop.privacy' does not contain a key named 'privacy-screen'". Run
   `unset GSETTINGS_SCHEMA_DIR; export XDG_DATA_DIRS=/usr/share/ubuntu:/usr/share/gnome:/usr/local/share/:/usr/share/`
   in both.sh and in the Houdini run script.
5. The Houdini segfault on `hou.exit()` from the startup script is Houdini's own and harmless.
6. Selection: `tests/viewport/vp_pick.py` clicks the viewport through QTest in the
   `scenegraphselect` state and logs `PICK ok/FAIL` lines. Houdini VK and Karma CPU work as
   controls. The default `lopview` state does not select on click.
7. `VPT_DOME=0` leaves the dome out of the vp_test scene (alpha test). Flipbooks keep the
   viewport's alpha: with no dome, pbrt's and Houdini VK's flipbooks are both transparent
   outside the geometry (checked 2026-11-22).

## Typhoon (USD's reference renderer) for comparisons

Typhoon is hdEmbree in a fork of OpenUSD 26.08 (`github.com/DGG3D/openusd-typhoon`, branch
`typhoon/main`), a CPU path tracer that implements UsdLux and MaterialX by the spec. It lives in
`~/dev/pbrt_hydra/typhoon/`: `bin/pixi` (the pixi binary, no shell changes), `openusd-typhoon/`
(shallow clone, built and installed into its `.pixi/envs/default`), `typhoon-test-suite/`
(scenes; its prebuilt-package environment 404s, so don't `pixi install` there), `refs/`
(the usdlux reference archive from the suite's GitHub release, hash-checked, extracted).
Always `export PIXI_HOME=~/dev/pbrt_hydra/typhoon/pixi-home PIXI_CACHE_DIR=~/dev/pbrt_hydra/typhoon/pixi-cache`.
Build: `pixi run configure`, then (never pixi's own `build`, it uses all cores)
`systemd-run --user --scope -p MemoryMax=64G -p MemorySwapMax=0 pixi run cmake --build build -j8 --target install`.
Render: `pixi run usdrender scene.usda -r Embree -f 25 --outputRoot <dir> -s '{settings}.ty:convergedSamplesPerPixel = 1024'`
(adaptive sampling). The env has no OpenImageIO Python/numpy; convert EXRs with pbrt's
`imgtool convert --channels R,G,B` and compare PFMs with system python3 (numpy 1.26).

`tests/typhoon/run_usdlux.sh` (SUITE, REFS, OUT, IMGTOOL, HYTHON) renders the suite's usdlux
scenes with Punk Ray (`render_hdpbrt.py`: camera/resolution from the RenderSettings prim,
`pbrt:maxDepth=1` = `ty:maxBounces 0`) and `compare.py` checks the frame means within 5%.
2026-11-22: 326/328 match; the 2 misses (frame 25 of disk/cylinder, a 10-degree cone) are
noise in the 16-spp references: at ~1000 spp Typhoon and Punk Ray agree within 2.5%. Lessons: light shapes must not block/shadow/show
(Typhoon: invisible unless `visibleInPrimaryRay`); color temperature is Gf Planckian locus
in linear Rec.709 normalized to luminance 1; distant lights are radiance cones (normalize
divides by pi sin^2); rect light textures flip u; specular-free UsdPreviewSurface (specular
workflow with specularColor 0, or ior 1) must be pbrt `diffuse`, not coateddiffuse.

## Open items and ideas

- Render stats (GPUPLAN L11.1, 2026-12-01): `PbrtSession` keeps pbrt's stats (directive 100,
  matched by pid), the time to first pixel and the process's RSS/peak (`/proc/<pid>/status`);
  `GetRenderStats` gives Houdini's generic panel its flat keys (`percentDone`, `fractionDone`,
  `rendererStage`, `totalClockTime` (stops when done), `totalMemory`, `peakMemory`, the two
  annotations) plus Karma-style nested ones (`percent_complete`, `system_time.wallclock`,
  `system_memory.peak`, `render_stage_label`, `time_to_first_pixel`) for husk.
  `houdini/python3.13libs/punkray_stats.py` is husk's verbose callback (UsdRenderers.json):
  `-V 1` start/summary lines, `-V 2` stages and progress. Test:
  `hython tests/diagnostics/render_stats.py` (cpu, cpu-wf, gpu; includes a camera move).
  This machine's `~/dev/pbrt_hydra/houdini/python3.13libs` links to the install.
- EXR metadata (GPUPLAN L11.2, 2026-12-01): husk writes it from `UsdRenderers.json`
  `husk.metadata` (`${render_stats.<key>}`; use `float`, not `int`; keys without colons).
  `GetRenderStats` adds `world_to_camera`/`world_to_screen` in Karma's conventions (camera
  space looks down +z; NDC depth f/(f-n) z - fn/(f-n)), `camera_near_far`, `resolution`,
  `engine`, `render_settings` (every `pbrt:*` setting), `renderer_version`/`punkray_commit`
  (`punkray_version.h`, regenerated every build by `cmake/punkray_version.cmake`), host, CPU,
  user. Test: `hython tests/diagnostics/exr_metadata.py --karma` (matrices equal Karma's).
- Problems (GPUPLAN L11.3, 2026-12-01): `PUNKRAY_WARN` (hdPunkRay.h) replaces TF_WARN: each
  message printed once per delegate session and kept (`HdPunkRay_Problems`); pbrt's `problems`
  stat joins them. `GetRenderStats`: `problems`, `problem_count`, "(N problems, see console)"
  on `rendererStage`, the first in `renderStatsAnnotation`; husk's summary lists them. Texture
  files that are missing, in an unsupported format or UDIM/<token> paths are reported and the
  input keeps its value (a missing file used to stop pbrt). Test:
  `hython tests/diagnostics/problems.py`.
- Statistics (GPUPLAN L11.3c, 2026-12-01): pbrt's `statistics` text is parsed into the nested
  `statistics.<category>.<title>` render stat. A camera-only render keeps the world, so its
  Scene/Geometry/BVH/Memory entries come from the last full build (`_worldStatistics`,
  `statistics_world_kept`). husk `-V3` prints them. Checked by `render_stats.py`.
- Render vars (GPUPLAN L15.1, 2026-12-01): `_ClassifyAov` (renderPass.cpp) reads a binding's
  aovSettings `sourceName`/`sourceType` (husk binds vars by their own name, e.g. `C`); without
  them Hydra's names apply. Beauty: `C`, `Ci`, `color`, `beauty`, beauty LPEs. pbrt film AOVs:
  `P`, `N`, `Ng`, `albedo`, `uv`/`st` (world space). `Pz`/`depth` render vars: camera-space z
  (no hit = the var's clear value); Hydra's own `depth` stays NDC. Other render vars are
  reported as problems; Hydra's picking buffers (no sourceName) aren't. husk writes one EXR
  part per var. Render vars with sourceName `punkray:pathDepth|nan|variance|sampleCount|time`
  pass through to pbrt (L15.2). Test: `hython tests/diagnostics/aovs.py [--mode
  cpu|cpu-wf|gpu]` (unit sphere: values against the analytic ones; the variance AOV against
  the measured spread of the beauty on the dome, independent sampler). Light-path AOVs
  (L15.3, `_LpeAov`): raw `punkray:<category>[Direct|Indirect]` names or LPEs `C<RD>`,
  `C<R[GS]>` (also RG/RS), `C<TD>`, `C<T[GS]>`, `CV` + nothing/`.+`/`.*` + `L`/`[LO]`; `CO`
  (emission), `C[LO]`/`CL` (emission + background). Other LPEs are reported. Test:
  `hython tests/diagnostics/lpe_aovs.py [--mode ...]` (buckets sum to the beauty, direct +
  indirect = combined, per-material zeros).

- Camera motion blur (done 2026-11-22): `HdPunkRayCamera` (`camera.cpp`) samples its transform
  like the prims; the render pass writes views at shutter open/close as
  C(t)^-1 * C(0) * view, and `StartRender` writes pbrt's two-key camera
  (`ActiveTransform StartTime/EndTime`, `TransformTimes` before `Camera`). pbrt cameras
  take two keys only, so camera motion is linear. Test: `tests/camera_motion.usda` (the
  camera tracks the red sphere: sphere sharp, the rest streaks).
- Light shaping (done 2026-11-22): `light.cpp` writes shaping params only for authored
  values (ShapingAPI's default cone 90 = hemisphere, per the spec); cylinders pass a
  `shapingframe` because their pbrt shape is rotated. IES: Cycles' parser (`third_party/cycles_ies`, Apache-2.0;
  not USD's pxrIES, which is under USD's license), our own eval/power in `ies.cpp`
  following hdEmbree's conventions (theta from the light axis; phi of the vector toward the
  light; normalize divides by the average intensity), tabulated 180x180 into a PFM. The
  phi orientation follows hdEmbree and wasn't checked against Karma. Tests:
  `tests/shaping_scene.usda` with synthetic `ring.ies` / `lobes.ies`. A profile whose
  intensity varies with phi at theta 0 shows a seam through the nadir; that's the profile.
- Light linking (done 2026-11-22, pbrt patch 9): needs `HdsiLightLinkingSceneIndex`
  (registered in `sceneIndexPlugin.cpp` and `plugInfo.json`, phase 4 like hdPrman), else
  Hydra reports no collections. Lights get `lightLink`/`shadowLink` category tokens, rprims
  `GetCategories`; the delegate maps tokens to bits (`LinkBit`, max 64) and `HdPunkRayGeom`
  writes `punkraylinks` at scene-write time (nothing when no light links). Works in
  Houdini's viewport too. Test: `tests/linking_scene.usda`. Volumes aren't linked. Point
  instancers (2026-11-25): USD publishes their membership as the instancer prim's own
  `categories` (for all its instances; prototypes get none, and linking to a prototype
  under a point instancer isn't supported by USD); `HdPunkRayInstancer` adds them to every
  instance. Before that, point instances were in no collection (unlit by any linked light). Area-light shapes don't block, shadow or show a
  back (pbrt `interface` material, patch 10; rechecked 2026-11-25 with a rect light seen
  from behind over a floor).
- Working color space ACEScg (2026-11-26, pbrt patch 36; Jens: always ACEScg, for Houdini with
  an ACES OCIO config and Blender files set to ACEScg). `ColorSpace "acescg"` heads the scene:
  material/light/displayColor numbers are ACEScg and so is the color AOV
  (`punkraykeepcolorspace`). `pbrt:workingSpace` = `lin_rec709` switches back; not in the
  settings UI; `tests/typhoon/render_hdpbrt.py` sets it (Typhoon and Karma's default config are
  Rec.709), so the suites are unchanged. Conventions measured from Karma CPU (husk) under
  Houdini's `cg-config` (scene_linear ACEScg): constants are raw ACEScg; every texture (8-bit
  sRGB, unlabeled EXR, EXR labeled Rec.709 and even labeled AP1, .hdr) is read as Rec.709 and
  converted; color temperature is Rec.709 converted (Bradford D65 -> ACES white). Punk Ray: images
  keep pbrt's rule (file metadata, else sRGB primaries; an AP1-labeled EXR stays AP1, unlike
  Karma; images that emit, i.e. dome/area/projection light images and emission textures, are
  converted to the working space with Bradford since pbrt patch 79, as Karma); `"string colorspace"` = working space for raw textures (UsdUVTexture raw, MaterialX
  Raw/data) and COP images; named MaterialX/OCIO spaces (ACEScg/AP1, 2020, sRGB/709) as such;
  `HdPunkRayWorkingSpace::FromRec709` for color temperature and Karma's pyro blackbody table;
  working-space luminance for the dome's color tint. Media in ACEScg use pbrt's RGB
  upsampling (`rgb sigma_a`): the 3-band spectra were fitted to Rec.709 channels. vs Karma
  (`tests/aces/run_aces.sh`, `ACES_RESULTS.txt`; diffuse under a white dome): constant albedo
  within 1-3%, textures +2%
  red (pbrt lifts sRGB images with its D65 table under D60 white, Karma uses Bradford),
  lights 0.4-0.6% (white, 3000 K, 6500 K). Blender 5.3 (working space ACEScg via
  `wm.set_working_color_space`) vs Cycles: same hue, 1-3% darker (BSDF mapping). Limit:
  colors near the AP1 primaries can't be reached by pbrt's smooth spectra (ACEScg (1,0,0)
  light -> (0.90, 0.18, 0.01), reflectance -> (0.63, 0.14, 0.00)); everything inside Rec.709
  round-trips within 1%. The Blender add-on warns when a file's working space isn't ACEScg;
  Houdini needs an ACEScg OCIO config (`$OCIO`, e.g. `$HFS/packages/ocio/cg-config-*.ocio`);
  Houdini 22.0.508's own default is that ACES cg-config (scene_linear ACEScg; checked
  2026-12-01 with PyOpenColorIO in hython, OCIO unset), and husk converts color render vars
  to the EXR's lin_rec709 on save (see Texture baking).
- Houdini op: images (done 2026-11-26, Houdini flavor): texture files (UsdUVTexture, MaterialX
  image nodes) and rect/dome light textures that start with `op:` (COP nodes, with Houdini's
  `{output}`, `[frame]`, `(xres,yres)` modifiers) are cooked with the HDK's
  `TIL_CopResolver::getRaster` (what Karma uses; it handles Copernicus) in `houdiniImage.cpp`,
  the only file built with the HDK's defines (from `hcustom -c`) and no USD headers; it links
  `libHoudiniUT`. Written as float PFM (1 channel stays 1, else RGB; Houdini's bottom-first rows
  are PFM's), read as linear. USD's Ar can't do it: Houdini's `FS_ArResolver` takes `op:` but
  returns an empty asset for COPs. Live edits: Houdini's viewport resyncs nothing when a COP
  changes (its COP watcher restarts Karma only; marking sprims dirty from the delegate is never
  synced either, because Houdini stops syncing once the render converges), so each op: path
  keeps one file (plus one equal-area EXR for domes) and the render pass polls
  `getRasterVersion` (it moves on edit, before the cook; no cook needed) at most 4x/s, rewrites the
  file (temp + rename) and restarts pbrt. Don't use the resolver's thread cache: Houdini only
  clears it for Karma, so it returns the old image after an edit. Each `[frame]` path is its own
  file; LOPs author that suffix as a time sample for time-dependent COPs (a Dome Light LOP
  writes op:/obj/copnet1/sky[3] at frame 3), so scrubbing an animated COP leaves one file per
  frame visited in the temp dir (frames revisited reuse theirs). Tests: `tests/cop_textures/cop_textures.py` (op: vs the same
  COPs saved by Houdini's rop_image: pixel-identical; text upright), `tests/viewport/vp_cop.py`
  (live edit of a texture COP and a dome COP), `tests/viewport/vp_cop_frames.py` (animated COP
  through a Dome Light LOP at frames 3, 7, 3: exact in the viewport).
- Houdini .ds files (done 2026-11-26, Jens's request): `tools/make_houdini_ds.py` (hython)
  writes `houdini/soho/parameters/HdPunkRayRendererPlugin_{Viewport,Global}.ds` from one settings
  list (keep it in step with `_Init`); CMake installs them with `houdini/UsdRenderers.json`
  into the install dir, which goes on HOUDINI_PATH (locally `~/dev/pbrt_hydra/houdini/soho` and
  `UsdRenderers.json` link to install/houdini). OpenMoonRay (hdMoonray `plugin/houdini/`) only
  ships a hand-written `_Viewport.ds` (parm names = the SetRenderSetting tokens) and a
  UsdRenderers.json entry; the Render Settings LOP needs Karma's pattern: `_Global.ds` with
  parm names `hou.text.encodeParm("pbrt:...")`, a `_control` parm each
  (`loputils.createEditPropertiesControlMenu`) and `usdvaluetype` tags. Checked: the LOP gets a
  **pbrt** tab, authors typed `pbrt:*` attributes on the RenderSettings prim, and the live
  viewport passes them to the delegate (an exported scene had pixelsamples 8 / path). The
  UsdRenderers.json entry is only `valid` + `menulabel` (flipbook pixel-identical without it;
  other fields such as depthstyle left at Houdini's defaults, which work).
- Spectral lights and camera (done 2026-11-26, Jens: "nanometers instead of RGB, think infrared
  photography"; pbrt patch 37). Lights: `pbrt:spectrum` = rgb (UsdLux color) | band (Gaussian at
  `pbrt:wavelength`, FWHM `pbrt:bandwidth`, nm; radiant power of a white light of the same
  intensity) | blackbody (pbrt's spectral black body at inputs:colorTemperature, luminance as
  white); spectral modes ignore color; textured lights stay RGB (`light.cpp` `emit`). Camera:
  `pbrt:sensor` = cie1931 | bands (`pbrt:sensorRed/Green/Blue` float2 center, FWHM; defaults
  850/100, 650/80, 550/80 = infrared false color), read in `HdPunkRayCamera::Sync`, passed as
  `HdPunkRayLens::sensor` onto the Film line. Hydra delivers plain `pbrt:*` attributes on light and
  camera prims (GetLightParamValue / GetCameraParamValue). `_Light.ds` / `_Camera.ds` give Light
  and Camera LOPs a pbrt tab (checked: authors those attributes; band fields hide unless their
  mode is on). Checks: an 850 nm light is black to the color camera, red (4.1) to the bands
  camera; white light through the bands reads (0.77, 1.03, 1.21) (ACES D60's real spectrum,
  with infrared). Test scene: `tests/spectral/ir_scene.usda` (+ `_infrared` override);
  `docs/images/infrared.png`. IR renders are noisier (uniform wavelength sampling).
- Infrared reflectance (2026-11-26, pbrt patch 38): RGB reflectances just extend their red end
  into the infrared (pbrt's sigmoid fit), so foliage stayed dark. A float shader input
  `pbrt:irReflectance` (any node of the material's network; `pbrt:irEdge` nm, default 720) or a
  constant geometry primvar `pbrt:irReflectance` / `pbrt_irReflectance` (SOP attribute name;
  overrides the material, per object) sets the diffuse reflectance above the red edge; only
  `diffuse` and `punkraylayered` take it (`HdPunkRay_MaterialLine`). The visible image is unchanged.
  The "leaf" sphere and the ground in `tests/spectral/ir_scene.usda` use both routes. Blender's
  Hydra export doesn't pass custom mesh attributes (checked), so Blender can't set it yet.
- Houdini material UI for it (2026-11-26). Houdini reads renderer .ds files only for Viewport,
  Global (Render Settings), Light, Camera and Geometry (Render Geometry Settings LOP; probed
  every LOP type): there is no material one. So: `houdini/scripts/vop/<type>_OnCreated.py` for
  mtlxstandard_surface, mtlxopen_pbr_surface, usdpreviewsurface and mtlxsurface call
  `scripts/python/punkray_houdini.py`, which adds a collapsible "pbrt" folder of spare parms tagged
  `sidefx::shader_isparm` / `sidefx::shader_parmname` (Houdini's translator then writes
  `inputs:pbrt:irReflectance` on the USD shader; untagged spare parms are dropped). Parms at their
  default aren't written, and `__activate__` toggles / `sidefx::shader_forceparmval` are ignored
  for spare parms, so the "Infrared Reflectance" checkbox (tagged `shader_isparm 0`) has a
  callback that sets the value to 0.6 (on) or back to the -1 default (off). Existing nodes:
  `punkray_houdini.add_material_parms(hou.selectedNodes())`. `_Geometry.ds` gives the Render
  Geometry Settings LOP `primvars:pbrt:irReflectance` (constant). Checked in hython: plain
  Material Library MaterialX shader -> `"float punkrayir" 0.6` in the pbrt scene.
- Material render contexts (2026-11-26, Jens: "try and switch, maybe add a toggle"): a Karma
  Material Builder writes its MaterialX graph on `outputs:kma:surface` plus a UsdPreviewSurface
  on `outputs:surface`. Punk Ray asked for mtlx, universal, kma, so such materials rendered as their
  preview. Now mtlx, kma, universal. `pbrt:materialPreview` (render setting, Materials) renders
  the universal context (UsdPreviewSurface) first, to compare. The delegate can't mark sprims
  dirty under scene indices ("requires emulation"), so `HdPunkRayMaterial::Sync` fetches each
  material twice (a thread_local flag flips `GetMaterialRenderContexts`, which Hydra reads per
  fetch; `HdPunkRay_PreviewContexts`) and keeps both descriptions; `GetDesc` picks by the setting
  and changing it only rewrites the scene. Checked in one session: builder material default ->
  its graph (with `punkrayir`), preview -> the UsdPreviewSurface, back -> the graph.
  The Karma pyro shader's kma network arrives flattened (100+ MaterialX nodes); `HdPunkRay_PyroVolume`
  only recognizes the single pyro node of the universal network, so both descriptions take the
  pyro volume from whichever version has it (kma-first alone made every pyro frame plain smoke;
  run_pyro.sh caught it, now identical to PYRO_RESULTS.txt).
- True displacement (2026-11-26, pbrt patch 39; Jens chose screen-space dicing and scalar height
  maps first). `HdPunkRayMaterial::_BuildDisplacement` reads the displacement terminal:
  `ND_displacement_float` (its `scale`) or UsdPreviewSurface's `displacement` input, an image
  through `_Builder::Texture` (float, linear), folding constant ND_multiply/add/subtract_float
  nodes into scale/offset (UsdUVTexture: scale on the pbrt texture, bias as offset). Other graphs
  are procedural (below). `HdPunkRayGeom::Write` adds the shape params when the mesh has uvs
  (`_CanDisplace`; else one TF_WARN) and `pbrt:displacement` is on; the write context carries the
  pixel size, camera position and view (`StartRender`). Settings: `pbrt:displacement` (on),
  `pbrt:dicingRate` (pixels, default 2: same silhouettes as 1 within noise, 4x fewer triangles;
  1 px = 0.4 px^2 triangles, finer than Karma), `pbrt:dicingMaxTriangles` (20M per mesh). Checks
  (`tests/displacement/run_displacement.sh`, Karma via husk): silhouettes differ on 0.9% of object
  pixels (antialiasing/noise), displaced ground within 1.5%; triangle count exactly 4x lower at
  twice the rate; off-screen dicing 8.1M -> 5.0M triangles at rate 1 with an identical image;
  face-varying-uv cube closed; PointInstancer dices by the nearest instance; Karma Material
  Builder `mtlxdisplacement` + `mtlximage` reaches pbrt. `docs/images/displacement.png` (Punk Ray
  left, Karma right; Karma's EXR has a black background). Limits: needs uvs; camera moves re-dice (the scene is rewritten).
  Deforming displaced meshes are motion blurred since patch 42 (below).
- Vector displacement (2026-11-27, pbrt patch 40): `ND_displacement_vector3` with an image
  (`ND_image_vector3`/color3) and constant `ND_multiply/add/subtract_vector3[FA]` nodes folded
  into per-component scale/bias (`HdPunkRayMaterialDesc::displacementVector*`). The vector is in
  (dPdu, dPdv, N) with unit tangents, as Karma: `tests/displacement/make_vector_scene.py`
  (mushroom overhangs on a grid, twisted ribs on a sphere sheared along dPdu) matches Karma's
  shapes and twist direction; silhouettes differ on 1.1-1.5% of object pixels (noise)
  (`docs/images/vector_displacement.png`). Its saturated base colors differ from Karma by
  5-15% on flat, undisplaced ground too (material, not displacement).
- Procedural displacement (2026-11-27, pbrt patch 41): graphs the image folding doesn't cover
  (or a connected `scale`) go to `HdPunkRay_CompileDisplacementGraph` (`mtlxGraph.cpp`), which
  compiles the displacement node's inputs into an punkraygraph program: nodes are primitives or
  expanded through their stdlib nodegraph; unauthored inputs take nodedef defaults (values,
  defaultgeomprop Pobject/Nworld/UV0...), both from `mtlxStdlib.inc` (generated by
  `tools/make_mtlx_defaults.py` from $HFS's MaterialX stdlib; rerun when MaterialX changes).
  noise/fractal/smoothstep/convert/separate/distance are native although nodegraphs exist.
  Unsupported (time, hextiledimage, UDIMs, matrices, string/integer primvars, ...) ->
  no displacement, reason under `PUNKRAY_DEBUG`. Checks (`tests/displacement/
  make_procedural_scene.py`, in run_displacement.sh): noise3d, fractal3d, worleynoise3d,
  cellnoise3d, vector noise3d, unifiednoise3d, place2d+trianglewave, range, rotate3d+separate3,
  tiledimage x noise and a world-space fractal ground match Karma: silhouettes differ on 0.7%
  (first row) to 1.5% (second; Karma has a spike at one sphere's pole)
  (`docs/images/procedural_displacement.png`). Typhoon's sin(position) `open_pbr--displacement`
  now displaces like Typhoon's reference (rel RMSE 0.086 -> 0.042, materials 34/8/0 unchanged).
  Karma Material Builder mtlxnoise3d graphs compile.
- Displacement motion blur and primvars in graphs (2026-11-27, pbrt patch 42). Deforming
  displaced meshes: Punk Ray already writes the poses (motion PLYs); pbrt now refines them alike
  and displaces each (noise follows the deformed object-space position). Primvars:
  `geompropvalue` (other than st/uv) and `geomcolor` (displayColor) compile to "pv" slots
  (`HdPunkRayMaterialDesc::displacementGraphPrimvars`); `HdPunkRayGeom::_PrimvarFile` (mesh) writes
  them per PLY vertex when the scene is written, fetched then from the scene delegate kept from
  Sync (`_PvSource`: PLY vertex/corner maps, triangles, coarse faces, subdiv), so a material
  edit that adds a primvar needs no mesh resync. Constant, vertex/varying (refined through
  the subdivision as points), uniform and face-varying (not on subdivided meshes: warning,
  default); on welded meshes per-face/corner values are averaged per vertex, on unwelded ones
  discontinuous values tear the seams apart (as the data says). Houdini's Cd falls back to
  displayColor. Checks (`tests/displacement/make_primvar_motion_scene.py`, in
  run_displacement.sh): one material with per-mesh constant `amp` (0.15, 0.45, missing ->
  default 0, undisplaced), a vertex mask (subdivided), a vertex vector3 primvar as vector
  displacement all match Karma (2.6% silhouette difference, a uniform 1 px rim from the
  metric's edge threshold against Punk Ray's sky, also on the undisplaced sphere); the deforming
  displaced sphere's blur coverage correlates 0.991 with Karma's (mean 0.43 vs 0.50, the same
  without displacement); with near-zero deformation the blurred sphere equals the static one
  (every pose displaced). `tests/motion_scene.usda` still blurs.
- Varying primvars in surface shading (2026-11-28, pbrt patch 43). `_Builder::Texture`: a
  primvar reader (UsdPrimvarReader_* varname/fallback, ND_geompropvalue_* geomprop/default,
  ND_geomcolor_*) on base color, roughness or opacity becomes an `punkrayprimvar` texture
  (`PrimvarTexture`, listed in `HdPunkRayMaterialDesc::surfacePrimvars`; width from the node type);
  roughness ones square in pbrt (`"float power" 2`, remaproughness off: MaterialX alpha = r^2;
  image roughness still goes through pbrt's remap). displayColor / Cd on the base color keeps
  the constant path, except that a mesh with non-constant displayColor (also with no material)
  uses the shared `punkray_displayColor` texture (`HdPunkRay_MaterialLine` displayColorTexture).
  `HdPunkRayGeom::Write` writes every needed primvar per PLY vertex with `_PrimvarFile` (merged with
  the displacement graph's) as one `punkrayprimvars` list. The displacement builder keeps primvar
  readers for its graph (`primvarTextures` false). Curves, points and implicit prims
  (2026-11-28, pbrt patch 44): `HdPunkRayGeom::_ShapePrimvars` (when the scene is written, from
  `_sd` kept by `_SyncDisplayColor`; meshes keep their files) gives one parameter string per
  pbrt Shape line (`_ShapePv(i)` in `_Shapes`): points one value per sphere (vertex/varying by
  point index via `_pointIndex`, else constant); curves (`_curveShapes`: point indices, segment
  count) values at Bezier segment boundaries: vertex primvars through `_Convert` like the
  points (linear; bspline boundary = (c0 + 4 c1 + c2) / 6), varying with one value per
  boundary as they are (else resampled), uniform per curve, constant; implicit prims constant
  only (`_ConstantShapePrimvars`). Varying displayColor uses `punkray_displayColor` there too.
  `HdPunkRay_FetchPrimvar` (geom.cpp, Cd -> displayColor) is shared with the mesh path. Not yet:
  other inputs (metalness, coat, ... aren't textured at all), per-instance primvars, varying
  displayOpacity without a material; cubic curves interpolate linearly within a segment.
  Check (`tests/primvars/run_primvars.sh`, vs Karma): vertex Cd on a subdivided sphere,
  uniform checker faces, a displaced sphere's colors, UsdPreviewSurface reader color + opacity,
  missing primvar -> default: patches within 1% of Karma; vertex roughness matches at r 0.05,
  and primvar roughness equals the same constant exactly (rough metal at r 0.8 is 0.63x Karma
  with or without primvars: a metal difference, not looked into). Karma shades unbound
  displayColor ~2x darker than its value (its default material), so the unbound grid and
  implicit sphere only check the pattern. Second scene (`make_curve_point_scene.py`, same
  script): points (vertex Cd) and implicit Sphere/Cylinder (constant tint) within 1-3% of
  Karma per patch; linear, bspline (boundary value = 2/3 of its vertex) and uniform-per-curve
  curves have the right colors, levels 0.8-1.08x Karma, as with a constant color (pbrt's
  "cylinder" curves are ribbons with bent normals, Karma's round tubes); run43 34/8/0 and usdlux
  326/328 unchanged. Materials run42 34/8/0 identical to run41;
  run_displacement.sh unchanged (0.83 / 1.54 / 1.40 / 2.57%, blur correlation 0.991).
- Primvars (and images) on every input pbrt can vary (2026-11-28, pbrt patch 45).
  `_Builder::Val` (texture or constant) with `In` (Texture() of an input), `Mul` (pbrt "scale"
  texture: value x float) and `Mix` (pbrt "mix"); `Param` writes either form. Varying:
  base weight (reflectance = base color x weight x the subsurface walk's share; textured base
  colors are now scaled by a constant weight too), metalness (forces the metal lobe), specular
  weight / color, metal F0 (base x weight) and F82 edge (specular color x weight; any varying
  edge or base uses F82-tint on standard_surface), coat weight / color (tint = mix(1, color,
  weight)) / roughness (squared), sheen / fuzz weight, color, roughness, diffuse roughness,
  transmission color (dielectric tint, thin-wall transmittance), and on UsdPreviewSurface
  metallic, clearcoat, clearcoatRoughness. Couplings with a varying coat weight: OpenPBR
  darkening = weight x coat_darkening (texture), specular IOR mix(uncoated, relative to the
  coat) (`punkrayeta`), specular GGX alpha mix(uncoated, coated) (both standard_surface
  coat_affect_roughness and OpenPBR's r'). UsdPreviewSurface changes (constant ones too):
  clearcoat is translated now (white coat, IOR 1.5; it was ignored), metallic uses
  punkraylayered's metal lobe (F0 = diffuseColor, white F82 edge, i.e. Schlick as the spec)
  instead of pbrt's conductor fit. Still constant in pbrt (a varying input warns, also on
  stderr under PUNKRAY_DEBUG since hython drops Tf warnings): IOR (except the coat coupling),
  coat IOR, thin film, subsurface, transmission weight / depth / scatter, specular
  anisotropy, coat_affect_color, metalscale (OpenPBR specular weight on metal), and pbrlib
  BSDF-node graphs other than their diffuse color. Check (`tests/primvars/make_inputs_scene.py`,
  in run_primvars.sh, Punk Ray only): 19 spheres, one input each driven by a primvar; with the
  primvar holding A (B) everywhere the image equals the constant-A (-B) render within 0.2%
  (before the coat couplings: OpenPBR coat weight 1.4-1.9x); split spheres agree up to
  light from neighbours (transmission color: light crosses both tints). Materials run44 34/8/0
  identical to run43; materials_extra (8 groups) unchanged.
- Varying emission (2026-11-28, pbrt patch 46): standard_surface emission_color x emission,
  OpenPBR emission_color x emission_luminance, UsdPreviewSurface emissiveColor (images through
  the uvs, or primvars) -> `HdPunkRayMaterialDesc::emissionTexture`; a mesh emits when the
  constant or the texture says so and writes `"rgb L" [1 1 1] "string punkrayltexture"`.
  Checks: the inputs scene's four emission spheres equal their constants exactly at A and B
  (camera hits and the light they cast); pbrt-only: a quad lit by a white-primvar texture equals
  "rgb L" [1 1 1] pixel for pixel. Emissive meshes only (instanced ones since patch 47).
  Materials run45 34/8/0 identical, usdlux 326/328.
- Instanced and moving emitters (2026-11-28, pbrt patch 47; plan: thousands of instances and
  motion blur). `HdPunkRayGeom::Write` writes the AreaLightSource inside ObjectBegin for
  instanced prototypes, and a moving emitter (two keys: ActiveTransform, or N keys) as a
  one-instance object; pbrt stopped with "Animated area lights are not supported" before
  (blurred renders with a moving emissive mesh failed). Checks (`tests/instanced_lights/
  run_instanced_lights.sh`): pbrt-only pairs agree within 0.1% (instance vs plain,
  rotated / non-uniformly scaled instances vs pre-transformed meshes, ActiveTransform and N-key
  motion vs the average of 16 static renders, primvar emission instanced); Punk Ray
  PointInstancer of 100 / 10k emissive quads vs separate meshes: means within 0.02%, noise
  vs a 1024 spp reference the same (0.141 vs 0.140); 100k instances render in ~4 s, pbrt peak
  RSS 219 MB (10k: 44 MB instanced vs 76 MB as meshes).
- Per-instance primvars (2026-11-28, pbrt patch 48). `HdPunkRayInstancer::ComputeInstancePrimvar`
  (instance-rate primvars it already sampled at sync, Cd -> displayColor, flattened like the
  transforms; a nested instancer's own value wins) feeds `HdPunkRayGeom::Write`: for every primvar
  the material reads (and displayColor when the base color reads it, also with no material)
  each ObjectInstance gets its values; per-instance displayColor uses `punkray_displayColor`
  (instances without one get the prototype's constant, unless the prototype has a varying
  one). `HdPunkRay_FlattenPrimvar` is shared now. Works for every instanced shape type and for
  instanced emitters (emission color per instance). Check (`tests/primvars/
  make_instance_primvars_scene.py`, in run_primvars.sh): PointInstancers with per-instance
  displayColor (no material), tint + rough (MaterialX), glow (emission) equal separate meshes
  with constant primvars pixel for pixel (bright lamp pools within noise); vs Karma the tinted
  spheres 1.01-1.04x, lamp pools 0.96-0.99x (unbound displayColor: Karma's darker default as
  before). Not per instance: displacement (one diced prototype), alpha cutouts. Materials run47
  34/8/0 identical, linking identical, run_instanced_lights.sh unchanged.
- GPU rendering (2026-11-28, GPUPLAN H1-H4, pbrt patches 50-53): `pbrt:device` = cpu | gpu
  (default cpu; `PUNKRAY_DEVICE` overrides it, as Houdini's viewport sends every setting) runs
  `punkray-hip --gpu --bvh-quality fast` found next to `pbrt` (install dirs link it; `GPU=1
  scripts/build.sh` builds it with HIPRT); without `punkray-hip` or `/dev/kfd` one warning and the
  CPU. `pbrt:gpuDevice` (-1 automatic) -> `--gpu-device`. Render stat `pbrt:device` shows pbrt's
  "GPU n:" line. GPU mode is always the wavefront integrator. Matches CPU wavefront on all 76
  comparison scenes; live viewport (depth, alpha, picks, live edits) and Blender checked on GPU.
- Wavefront integrator mode (2026-11-28, GPUPLAN W9, pbrt patch 49): hidden setting
  `pbrt:integratorMode` = volpath | wavefront (not in the settings UI or .ds files; env
  `PUNKRAY_INTEGRATOR_MODE` is its default, for tests) adds `--wavefront` to pbrt's command
  line (`PbrtSession::Start` extra args). CPU only until a GPU build exists (HWPLAN.md).
  Checked in the live viewport (wavefront): image, no-dome alpha, all 7 vp_pick.py picks.
  `tests/gpu/compare_backends.py --aovs` compares depth/ids/coverage between integrators.
  `tests/gpu/run_all.sh` builds the CPU and HIP binaries and runs both comparisons (volpath vs
  CPU wavefront, CPU wavefront vs GPU); run it after any pbrt patch touching shared code. A self-hosted
  GitHub Actions runner (`~/dev/pbrt_hydra/ci/runner`, user unit `punkray-runner`) runs
  `tests/ci/nightly.sh` nightly: `build.sh GPU=1` from `patches/` in `ci/work`, then run_all.sh
  and camera_moves.py on those binaries (`tests/ci/README.md`; schedule/manual only, the repo is
  public: never add a `pull_request` trigger).
- Per-object dicing (2026-11-27, Punk Ray only): constant primvars `pbrt:dicingRate` /
  `pbrt_dicingRate` (pixels, over the render setting), `karma:object:dicingquality` (divides
  the rate, min 0.01; Karma's meaning: 2 = twice as fine) and `pbrt:dicingMaxTriangles` /
  `pbrt_dicingMaxTriangles`, read in `_SyncDisplayColor` with irReflectance, applied in
  `HdPunkRayGeom::Write`; rate clamped to [0.05, 1e4]. Render Geometry Settings LOP tab
  (`GEOMETRY_SETTINGS`). Check (`tests/displacement/make_dicing_scene.py`, PUNKRAY_KEEP_TMP):
  the four spheres get rates 2, 16, 8, 0.5; 66k triangles per sphere at 2, 1.13M at 0.5, none
  added at 8/16 (the subdivided base mesh is already finer: dicing never coarsens).
- Not translated yet: in-memory Houdini volumes (`op:` paths). Volume materials other than
  the Karma pyro shader (e.g. MaterialX volumes on Volume prims) use the renderer settings.
- Karma pyro shader (2026-11-25, pbrt patch 35): Houdini exports kma_pyroshader as a MaterialX
  graph behind `outputs:kma:volume`; Punk Ray now asks for the "kma" render context (after
  mtlx; before universal since 2026-11-26). Hydra delivers the pyro nodegraph as one node with the shader's own
  parameters (`PUNKRAY_DUMP_MATERIALS=1` prints networks), recognized by `enablesmoke` /
  `densityscale` / `firetempscale` (`HdPunkRay_PyroVolume`, material.cpp): extinction = density x
  densityscale x complement(absorpcolor) (Karma's hmtlxcomplementcolor: same luminance,
  chromaticity mirrored through D65), scattering = that x smokecolor x smokeint, fire from the
  field `fireint` reads (`temperature` by default). The internal ramps aren't visible through
  Hydra (defaults assumed: identity intensity, black -> (1, 0.327, 0.1)); color remaps, scatter
  emission, masks, Cd tint, shadow tweaks and constant emission warn once. Karma's ND_blackbody
  isn't MaterialX's luminance-1 one: measured table `_karmaBlackbody`
  (`tests/pyro/measure_karma_blackbody.py`). `HdPunkRayVolume` takes the material's density and
  fire fields at sync and its medium parameters when the scene is written (material edits
  don't resync the volume); vdb2nvdb's box covers the temperature grid too. Test:
  `tests/pyro/run_pyro.sh` (builds the scene in hython, Karma via husk works under Apprentice):
  `PYRO_RESULTS.txt`, smoke / fire / blackbody within 1%, tinted smoke with multiple
  scattering 0.95 in red and blue (spectral).
- Volumes (done 2026-11-22): `volume.cpp` (`HdPunkRayField` bprims, `HdPunkRayVolume`), converter
  `tools/vdb2nvdb.cpp` -> `punkray_vdb2nvdb` next to pbrt (Houdini flavor, needs
  `-DPBRT_SOURCE`; Blender's install links to it). The interface box must face outward.
  Test: `tests/volume_scene.usda` (uses Houdini's sample cloud.vdb from /opt/hfs22.0.508).
- Texture baking (GPUPLAN L10, 2026-12-01, pbrt patches 76-77): the delegate reads the Karma Bake
  LOP's own settings (husk passes every RenderSettings attribute in the initial settings map;
  `PUNKRAY_DEBUG` prints them): `karma:global:bake_mode` (only `single` so far), `bake_low` (the
  mesh, or the first mesh rprim under it), `bake_udim`, `bake_uv` (st/uv only so far).
  `_BakeCamera` (renderDelegate.cpp) writes `Camera "punkraybake"` over the mesh's own PLY
  (`HdPunkRayGeom::BakePly`, `WorldXformAt`) instead of the projective camera (its screen window
  still sets dicing). Karma's bake outputs are render vars we already have: beauty `C.*[LO]`,
  diffuse LPEs, N/P. Karma's bake LOP makes one RenderSettings prim per UDIM tile. Tests:
  `hython tests/bake/bake_single.py` (gradient texture under a white dome reproduced in tiles
  1001 and 1002) and `tests/bake/bake_sphere.py [--karma]` (Lambert under a distant light, N, the
  diffuse LPE; with --karma vs Karma's own bake: C 0.995, N 0.0012, same layout), both
  `--mode cpu|cpu-wf|gpu`. Karma reads raw textures as Rec.709 (as noted under ACEScg), so a
  textured bake differs from Karma by that conversion.
  L10.2 (utility maps): bakes write `PixelFilter "box"` radius 0.5 (each texel its own uv area,
  as Karma) and always stream coverage. Render vars: `Oc` (pbrt patch 77's occlusion, settings
  `bake_oc_samples/maxdist/raybias`; scalar maps fill a color buffer's RGB), `Af` (coverage),
  `__bake_P` (P). A render without a beauty var renders too (the LOP makes one product per
  var). Karma's image filters (`karma:global:imagefilter` JSON) are applied in the render pass
  to every image before it's written (`bake.cpp`, `HdPunkRay_ApplyBakeFilters`): `shift`
  (swizzle, scale, offset, on un-premultiplied values: the 0..1 normal ranges, green up,
  world-space swizzles) and `uv_enlarger` diffusefill (partly covered texels un-premultiplied,
  empty ones filled by pull-push over the whole image; Karma's own fill fades past
  `borderpixels`, ours stays full strength), filters with `runlast` after the others. Karma's
  Oc reads higher than the analytic value close to a contact (its sphere tessellation?),
  ours matches it. Test: `hython tests/bake/bake_utility.py [--mode ...] [--karma]` (scenes
  made by the karmatexturebaker LOP itself). Not yet: Nt and the other tangent-space maps
  (MikkTSpace frames, with high-to-low in L10.3; Punk Ray translates no normal maps, so a
  single-mode Nt would be flat), Cv/Th/Cu/Eg/Rn, shader exports (`export_*`), denoise filter.
  L10.3 (high-to-low, pbrt patch 78): bake mode `trace` writes `"string mode" "trace"` with
  `bake_trace_bias` / `bake_trace_max` (global values only; attribute/texture variants warn) and
  the cage (`bake_cage`, mode `cagetopology`; `cageuv` warns and matches by topology). The LOP
  hides the low and cage meshes with `primvars:karma:object:rendervisibility` "": Punk Ray now
  leaves such prims out of the scene (`_renderHidden`; other visibility strings warn), their
  PLYs still feed the camera. Every visible mesh is "high" (the LOP's `bake_high` list and
  trace sets warn). Render vars Nt, Vd, Vdt, Ds (`_BakeMapAov`; Ds fills RGB). Karma's
  conventions, measured with the LOP (`tests/bake/bake_trace.py` docstring): rays along the low
  normal or cage line, hits on either side, Nt raw = (n.T, n.B, n.N) with B along dP/dv. Tests:
  `hython tests/bake/bake_trace.py [--mode ...] [--karma]` (analytic sphere cap over a floor:
  P, N, Nt, Vd, Vdt, Ds within 1.2e-3, lit beauty 0.5; cage Vd exact; vs Karma on a curved
  low/high sphere pair: Nt 0.0000, Vd/Vdt 0.0008, Ds 0.0016) and `tests/bake/bake_roundtrip.py`
  (the "done when": a baked combined-diffuse texture as emission re-renders the diffuse within
  0.05%, cpu / cpu-wf / gpu). Found on the way: (1) Hydra hands UsdUVTexture's
  `sourceColorSpace` over as `colorSpace:file`: `raw` was ignored (fixed in material.cpp; it
  matters for EXRs with chromaticities, e.g. husk's). (2) husk converts color-typed render vars
  (color3f/color4f/color3h, LPE or raw; not float3) from scene_linear (ACEScg in Houdini
  22.0.508's default config) to the EXR's lin_rec709 unless the var sets
  `driver:parameters:aov:husk:output_colorspace`, for Karma as for Punk Ray; tests comparing
  colors with known values must set it or expect Rec.709. (3) pbrt turns an image used as an
  illuminant (emission textures, image lights) into a spectrum with the image's own color
  space's illuminant: a Rec.709 image emits D65 white, bluish in an ACEScg render (R 0.96, B
  1.095 for a mid grey); Karma converts with Bradford. Fixed by pbrt patch 79
  (`tests/aces/image_illuminants.py`: sRGB image as dome and as emission vs Karma under the
  ACES config, within 0.2%; `bake_roundtrip.py` now also runs husk's Rec.709 output read back
  as an ordinary texture). (4) Only the first render var with the beauty's source gets it (others stay 0).
  Punk Ray shades meshes without authored normals flat, Karma smooths them (the pyramid test).
 Side finding: with
  `pbrt:workingSpace lin_rec709`, husk's EXR came out as if converted ACEScg -> Rec.709 (pbrt's
  PFM was right); not looked into.
- Curves as tubes (GPUPLAN L14 A, 2026-12-01, delegate only): `pbrt:curveTessellate` (or a
  displacing material) makes `HdPunkRayBasisCurves` write one PLY tube mesh instead of pbrt
  `curve` shapes. `HdPunkRayGeom::Write` calls the virtual `_PrepareWrite(displaced)` first (it sets
  `_tubes`; `_CanDisplace` returns it), then `_TubePly` sweeps each `_CurveShape` (control points,
  widths through the basis, ribbon normals) with a double-reflection RMF, `pbrt:curveSides` x
  `pbrt:curveSteps`, caps; `_tubeVertex` (curve, segment + t) lets `_PrimvarFile` evaluate primvars
  per tube vertex. `HdPunkRay_WritePlyFile` (mesh.cpp) is shared. Test:
  `hython tests/curves/tube_curves.py --mode cpu|cpu-wf|gpu` (widths are measured with the
  filter's ~3 px coverage, so the displaced check compares against the measured tube).
- Shading lookups (GPUPLAN L12, 2026-12-01, pbrt patch 80). Karma's Point Read (`kma_pcread`,
  its only point/volume lookup in the MaterialX node set): `_Builder::PointReadTexture`
  (material.cpp) writes `punkraypointread` over a point file the delegate converts with the HDK
  (`houdiniPoints.cpp`, GU_Detail: any geometry file Houdini reads; Houdini flavor only;
  `GetPointFile` caches by file, mtime and attribute names). Its behaviour was measured from
  Karma CPU (GPUPLAN L12.2): k nearest within the search radius, weight lerp(VEX smooth() falloff
  with rolloff, 1 - d/R, linear), R = pscale x radiusscale (no pscale: the search radius), blend
  average / max / add / screen / atop (over, in point order); a missing attribute or no points
  read 0; Karma doesn't read VDB points (a .vdb loads as one packed prim). Volume sampling has no
  Karma node outside VEX, so Punk Ray has its own MaterialX node `punkray_vdbsample`
  (`houdini/materialx/punkray_vdbsample.mtlx`, VOP "Punk Ray VDB Sample" in `houdini/otls/`,
  made by `tools/make_punkray_vops.py` with Houdini's mtlx2hda.py, which also hides the other
  mode's parameters; Karma can't render it; `_Builder::VdbSampleTexture`). Mode "volume":
  `GetVolumeGrid` runs `punkray_vdb2nvdb --grid` (float/double, Vec3s/Vec3d). Mode "points"
  (L12.3, 2026-12-02, pbrt patch 81): `GetPointGrid` runs `punkray_vdb2nvdb --points` (keeps P,
  attrib, radiusattrib, id; repacks Houdini's stride-3 float attributes as vec3s) and the node
  writes `punkraypointread` with Point Read's parameters (`PointQueryParams`, shared).
  Position for both: an `ND_position` node in world space -> the hit; object space (Point Read
  connected to ND_position, VDB Sample unconnected) -> the mesh's points as primvar
  `__punkrayPobject` (`HdPunkRay_ObjectPPrimvar`, read by `HdPunkRay_FetchPrimvar` as `points`;
  meshes only, other shapes get 0); Point Read unconnected -> the input's constant (Karma's 0).
  Float inputs read one channel through `ND_extract_*`. Tests: `hython tests/shading/point_read.py
  [--mode ...] [--karma]` (vs a brute-force model of Karma's lookup, and Karma) and
  `tests/shading/volume_sample.py [--mode ...]` (vs hou.VDB's own sample/samplev/voxel, including
  Houdini's cloud.vdb), `tests/shading/point_sample.py [--mode ...]` (VDB points through the node,
  same model as point_read.py: `tests/shading/pointlib.py`) and the benchmark
  `tests/shading/point_scale.py`. Colors near the AP1 primaries in a Point Read file hit the ACEScg spectral
  limit (below), as constants do.
- Curves, points and subdivision (done 2026-11-22): `curves.cpp`, `points.cpp`,
  `subdiv.cpp`. All geometry rprims share `HdPunkRayGeom` (`geom.cpp`: transform samples,
  visibility, display color, instancing, and `Write()` with material, motion keys and
  instances); a prim type only supplies object-space `Shape` lines (`_Shapes(extra)`).
  Subdivision needs `topology.SetSubdivTags(sd->GetSubdivTags(id))` or creases are lost.
  Tests: `tests/curves_points.usda`, `tests/subdiv_scene.usda` (`pbrt:subdivLevel=0` vs 3).
- Curved motion (done 2026-11-22, pbrt patch 6): `pbrt:xformSamples` / `pbrt:geoSamples`
  (default 2) keys evenly spaced over the shutter. Transforms are sampled at sync on a
  1/16-frame grid over +-1 frame, each with `SampleTransform(id, t, t + 1e-3)`: a zero-width
  interval returns nothing time-varying, a tiny one has its edges evaluated exactly by USD
  (a rotateY orbit follows its arc; Houdini's viewport does this too). Between keys,
  `HdPunkRay_InterpolateXform` decomposes (slerp), instance quaternions slerp. More than two
  transform keys need an ObjectInstance, so a moving non-instanced mesh is written as a
  one-instance object (emissive ones too since patch 47, as are their two-key motions).
  `tests/curved_scene.usda` + `tests/render_settings.py` (renders with renderer settings;
  reads pbrt's PFM from PUNKRAY_TMPDIR). `docs/images/curved_motion.png`: 2 vs 9 samples.
- Deformation blur (done 2026-11-22, pbrt patch 5): a mesh samples `points` over +-1 frame at
  sync; only when they move (same count) it keeps `_Motion` (samples, PLY vertex -> point
  map, indices, uvs, authored normals or a topology copy for smooth normals). `Write()`
  writes the shutter-open and -close PLYs (`_UpdateMotionPlys`, cached per shutter) as
  `filename` + `motionfilename`. Authored normals are treated as static. Changing point counts: no motion, unless velocities (below). Verified with `tests/motion_scene.usda` (green "flag") and in the live
  viewport.
- Motion blur (done 2026-11-22): transform blur over the camera shutter. Prims keep time
  samples over +-1 frame (`HdPunkRay_SampleWindow`) and the scene writer resamples at shutter
  open/close; instancers cache instance indices in `UpdateInstanceIndices` during the
  prototype's sync. Don't go back to re-dirtying rprims from the render pass on a shutter
  change: Houdini's viewport never resynced them. Verified in the live viewport (Python LOP
  with time samples, camera shutter 0..1) and with `tests/motion_scene.usda` at frame 1.
  Blender's Hydra sends shutter 0..0. Karma, in a FrameRecorder without RenderSettings,
  blurs less and doesn't blur instances, so it isn't a reference here.
- Depth of field (done 2026-11-22): the render pass reads the HdCamera from the pass state.
  Perspective + fStop > 0 + focusDistance > 0 -> pbrt `lensradius` = focalLength / (2 fStop),
  `focaldistance` = focusDistance (HdCamera values are already in world units). Off with
  `pbrt:depthOfField` false or `disableDepthOfField`. Blur matches Karma on the test scene.
  Houdini's free viewport camera has fStop 0. Blender exports focalLength in tenths (50 mm ->
  5) and multiplies fStop by 100, so the lens radius comes out right in meters. `focusOn`
  and `dofAspect` are ignored.
- pbrt's coateddiffuse looks darker and more saturated than Karma's or Cycles' diffuse.
- Jens's own test scene (a 1×1 rect light about 8 units away, no dome) renders almost black.
  That is the scene, not a bug.
- `scripts/build.sh` from a clean clone (done 2026-11-26): all 35 patches apply at 20e41fd, the
  patched tree equals `../src/pbrt-v4` (same tree hash), and `tests/volume_scene.usda` renders
  pixel-identical to the local install. Tested without the big download: `GIT_CONFIG_COUNT`
  `url.<local>.insteadOf` entries map pbrt and each submodule URL to the local checkouts (plus
  `protocol.file.allow=always`). Fixed then: HFS default -> /opt/hfs22.0.508, and
  `checkout -B punkray` (a clone of the local repo already has that branch).
- Camera exposure (done 2026-11-22): `GetLinearExposureScale()` (when the pass enables
  exposure compensation and the `enableExposureCompensation` setting is on) goes into the
  film `iso` with the shutter compensation. `tests/typhoon/exposure_scene.usda` matches
  Typhoon to 4 decimals. render_hdpbrt.py reuses the previous image when a frame changes
  nothing (Punk Ray doesn't re-render then).
- Materials vs Typhoon (2026-11-22): `tests/typhoon/run_materials.sh` renders clean Typhoon
  references (clamps off, caustics on) and compares; `MATERIALS_RESULTS.txt` 30 match /
  11 close / 1 differ (honey), median ratio 1.03; sheen/thin walls (patch 15) took it from
  27 / 11 / 4 (4 / 15 / 23 before patch 12; 12 / 9 / 21 after it;
  18 / 20 / 4 after the BSDF graphs and media; patch 14 took the median from 1.08). Still differ:
  open_pbr honey, pbr sheen_bsdf(_zeltner), standard_surface input_thin_walled. Fixed so far: subsurface weight blends
  toward subsurface_color, MaterialX tiledimage uvtiling (pbrt uscale/vscale), MaterialX images
  default to linear (only an authored sRGB colorspace decodes), (1) the layered BSDF
  (`punkraylayered`, patch 12; 2026-11-23). Layered fixtures now read ~1.08x Typhoon (were
  ~0.91x): Typhoon's default throughput is BSDL's ReflFront LUT, maybe including multiple
  scattering, and its diffuse may differ. open_pbr feature_coat dropped to close (coat isn't
  translated; coateddiffuse's darkness had hidden that). Typhoon refs and renders are kept in
  `~/dev/pbrt_hydra/typhoon/materials_work` (cached; delete `ref/` to re-render).
  (2) BSDF-node graphs (done 2026-11-23, `_MtlxMapper` in material.cpp): ND_surface /
  ND_surface_unlit reduced to one pbrt material. layer(dielectric R over diffuse) ->
  punkraylayered, over dielectric T -> dielectric, over conductor -> coatedconductor;
  mix -> the heavier side, add -> in1; Oren-Nayar/Burley/subsurface/sheen -> diffuse
  (no roughness, SSS or sheen yet); translucent -> diffusetransmission; conductor -> eta/k;
  generalized_schlick -> conductor with reflectance color0; EDFs -> emission
  (generalized_schlick_edf by its hemispherical average). Unauthored inputs use pbrlib
  nodedef defaults (Hydra passes only authored values); BSDF-node roughness is GGX alpha.
  (3) Transmission media (done 2026-11-23): standard_surface/OpenPBR transmission_depth > 0
  -> homogeneous interior medium (sigma_t = -ln(color)/depth, sigma_s = scatter/depth,
  sigma_a = difference shifted to >= 0, g = scatter_anisotropy), and layer_vdf volumes
  (absorption_vdf / anisotropic_vdf) in BSDF graphs. The material emits `MakeNamedMedium`
  with its textures; shapes get `MediumInterface "<mat>_interior" ""` (only right when the
  camera is outside). Tint (patch 13): standard_surface always, OpenPBR only without a
  medium (Typhoon's rules); transmission_extra_roughness adds to the roughness.
  Volume-only materials (2026-11-25): a material with no surface terminal but an ND_volume
  (absorption_vdf / anisotropic_vdf) becomes pbrt `interface` (invisible boundary) around the
  same homogeneous interior medium. pbr anisotropic_vdf_volume_only used to fall back to grey
  diffuse: close -> match (0.944 / 0.237 -> 1.029 / 0.043); suite 34/8/0.
  Brightness (2026-11-23): fixed by patch 14. The rest (~1.7% on the shader ball) is a
  Typhoon quirk: it ends paths at geometry with no material bound (the backplanes), where
  we use displayColor diffuse; not copied. Bisect such gaps per bounce
  (`ty:maxBounces` b vs `pbrt:maxDepth` b+1).
  Thin walls: transmission passes straight through under the specular layer (Typhoon:
  ior 1 transmission), base takes 1 - transmission; standard_surface `thin_walled`, OpenPBR
  `geometry_thin_walled`. Shadow rays pass thin walls (patch 27, below).
  Media as band spectra (2026-11-23, not pushed: 2 fixtures match -> close): pbrt's RGB
  upsampling leaks absorption into zero channels (honey red 0.75x); `_MediumSpectrum` writes
  sigma_a/sigma_s as 3-band steps (490/590 nm, fitted to RGB-exact transmittance). honey
  differ -> close (0.86 -> 0.90), scatter_anisotropy close -> match, dielectric_layer_absorption
  and _anisotropic match -> close (RMSE 0.09 -> 0.105, 1.07 -> 1.08 bright).
  (That band version did ship, 5c82058.) Honey's remaining gap (0.898, red 0.83, inside the
  ball) taken apart 2026-11-25 by editing the medium in Punk Ray's .pbrt and re-running pbrt:
  (1) Typhoon's medium NEE passes straight through the medium's own smooth dielectric
  boundary (visibility.cpp: exitsCurrentMedium -> visibility = transmission weight, no
  refraction or Fresnel, even with caustics on), so every interior scatter gets the dome
  directly. An env-var experiment doing the same in pbrt: 0.900 -> 0.952 (red 0.83 -> 0.92).
  Not physical (a smooth refracting boundary can't be crossed by a shadow ray); not copied.
  (2) RGB vs spectral: Typhoon's red channel has exactly 0 absorption (honey's red is pure
  scattering after the absorption shift), pbrt's red pixel also sees < 590 nm light from the
  absorbing 490-590 band over hundreds of scatters. Moving that edge to 560 nm takes red to
  1.005 but green to 1.075 (other media fixtures would move). Path length: pbrt maxdepth 16
  -> 64 adds red 0.83 -> 0.90 here, but Typhoon also stops at 16 bounces and counts medium
  scatters, so that isn't a mismatch. Left as is.
  Coat (2026-11-23, patch 16): OpenPBR coat roughens the specular below
  (r' = (r^4 + 2 c^4)^(1/4)), makes its IOR relative to the coat (both blended by weight),
  and darkens the base, (1 - K) / (1 - E K) with K = 1 - (1 - F0) / n^2 (spec; Typhoon does
  the same); coattint = darkening * lerp(1, coat_color, w). standard_surface: coat_color,
  coat_affect_color (base^(1 + w a)), coat_affect_roughness. feature_coat 1.14 -> 1.02
  (match). Coat over metal works since patch 18. Darkening per shading point (patch 34,
  2026-11-25): it used to be baked into coattint from the constant base color, so a textured
  base used the untextured fallback, and metal (E = F0 x specular_weight) and subsurface
  (E = lerp(base, subsurface_color, w)) were ignored. `materials_extra/coat_dark` (textured
  base, textured metal, metal at specular_weight 0.5, subsurface): all close -> match
  (tex_coat RMSE 0.107 -> 0.036, tex_coat_metal 0.109 -> 0.041, metal_coat 1.076 -> 1.027,
  sss_coat 1.059 -> 1.009). Suite 33/9/0; feature_coat 1.017 -> 1.010.
  Absorption fixtures (patch 17): dielectric_layer_absorption/_anisotropic back to match
  (1.08 -> 1.04), dielectric_layer 1.15 -> 1.07. 32 match / 10 close / 0 differ.
  Metal (patch 18): standard_surface/OpenPBR metal is a lobe inside punkraylayered, mixed
  by metalness under coat and sheen/fuzz (so coat over metal works now). OpenPBR: F82-tint
  (F0 = base_color, F82 = specular_color); standard_surface: artistic IOR (Gulbrandsen
  2014) to eta/k, or F82-tint when base_color is textured. Other shaders keep pbrt's
  conductor. standard_surface feature_metalness RMSE 0.065 -> 0.044; still 32/10/0.
  OpenPBR specular_weight on the metal lobe (patch 19, pbrt `metalscale`): weights the metal
  BSDF and its edge color (specular_color * specular_weight), as MaterialX. No suite fixture
  covers it: `tests/typhoon/materials_extra/open_pbr_metal` (4 fixtures, all match).
  Diffuse roughness (patch 20): energy-preserving Oren-Nayar (EON, Portsmouth et al. 2024,
  Typhoon's formula) for pbrt `diffuse` ("roughness") and the punkraylayered base
  ("diffuseroughness"); cosine sampling. From standard_surface diffuse_roughness, OpenPBR
  base_diffuse_roughness, pbrlib oren_nayar_diffuse_bsdf roughness (EON even when
  energy_compensation is false; Typhoon uses the classic qualitative ON there). Rough-1 fixtures
  RMSE 0.059 -> 0.031; pbr oren_nayar 0.046 -> 0.033.
  Burley diffuse (patch 33, 2026-11-25): pbrlib burley_diffuse_bsdf (also as a layer's base)
  writes the flag even at roughness 0 (F90 = 0.5 there, not Lambert). Suite fixture 1.016 ->
  1.024 (RMSE 0.035 both), now in line with the other diffuse-only fixtures (oren_nayar 1.025,
  feature_base_color 1.029; the shader-ball scene reads ~1.02-1.03 bright). 33/9/0.
  `tests/typhoon/burley.usda` (sphere, no floor; dome r 0/0.55/1, sun r 0/1): Punk Ray equals
  the numerically integrated dome radiance in every view-angle bin (e.g. r 1, mu 0.3: 0.924
  vs exact 0.921; r 0, mu 0.3: 0.712 vs 0.715); Typhoon agrees to 1% for mu > 0.4 and departs
  toward grazing (r 0: +13% at mu < 0.2), Typhoon-side (its smaller mesh sphere and BSDL's
  visible-normal adjustment).
  dielectric_layer (1.07, RMSE 0.101, close) left as a Typhoon-side difference (2026-11-23):
  it's the default roughness 0.05 (the absorption variants set 0 and match). White furnace
  (`tests/typhoon/materials_extra/furnace`, `furnace_stats.py`): Typhoon's plain rough
  dielectric loses ~15% at alpha 0.05 even at normal incidence (0.832 vs Punk Ray 0.975), its
  coupled R-over-T layer agrees with ours within ~2% (0.903 vs 0.885), yet on the shaderball
  we're ~6% brighter: cause not found inside Typhoon's coupled rough path (its transparent-shadow
  shortcut is off with caustics on). At 0.2 Typhoon compensates multiple scattering (0.864 vs 0.788).
  Rough-glass multiple scattering (patch 21, pbrt dielectric "punkraymultiscatter"): R and T
  scale by 1/E(wo), E the single-scattering R+T albedo for wo's side (VNDF-integrated table
  next to patch 12's, outside and inside incl. TIR), like Typhoon's coupled interface. Only
  for OpenPBR transmission, as Typhoon (not standard_surface, not pbrlib). Furnace OpenPBR
  glass r0.5 0.808 -> 0.996 (Typhoon 0.998); feature_transmission RMSE 0.082 -> 0.048.
  Thin film (patch 22): punkraylayered "filmweight"/"filmthickness" (nm)/"filmeta" on the
  specular layer: exact spectral Airy reflectance (s/p averaged, film over the specular eta),
  lerped with Fresnel by weight; the layers below get 1 - w R_film(wo) (smooth value for rough
  lobes too). The specular layer reflects at eta 1 when filmed (soap bubble). From OpenPBR
  thin_film_* (um) and standard_surface thin_film_thickness (nm)/thin_film_IOR. Not yet on
  metal or on transmissive (dielectric) glass. feature_thin_film RMSE 0.048 -> 0.041.
  soapbubble stays close (0.891, RMSE 0.212): the film matches (bubble centre 0.784 vs
  0.779), but what's seen through it was darker (0.55 vs 0.70): pbrt shadow rays stopped at
  thin-walled straight transmission; Typhoon's pass. Fixed by patch 27 (below).
  Subsurface (patch 23): a random walk, as Typhoon/Cycles. punkraylayered "subsurface" w: from
  outside the base's share w enters by cosine-weighted transmission (no Fresnel); from inside
  (wo.z < 0) the surface is a Lambertian exit only. The interior is a homogeneous medium
  ("bool punkraysss" true) from Chiang 2016's remap of walk albedo + mean free path (+ g), the
  radius used as the physical mfp (no Cycles 1/(4 pi)). volpath: scattering in such media
  counts against its own 256-step budget (reset at surfaces), not maxdepth, and does no NEE.
  From standard_surface subsurface*, OpenPBR subsurface_* (radius * radius_scale), pbrlib
  subsurface_bsdf; thin-walled (or zero radius) keeps the albedo blend. Base keeps 1 - w; a
  base texture stays unscaled unless w ~ 1. Other objects inside the mesh aren't handled
  (Typhoon walks only against the owner mesh). long_radius_anisotropic close -> match
  (0.159 -> 0.082); 33 match / 9 close. White furnace walk: 1.000.
  Patch 25: inside/outside and the entry/exit directions use the geometric normal (passed
  to the BxDF in the shading frame), as the medium switches by it; with the smooth shading
  normal, coarse meshes showed bright blotches along the terminator at short radii.
  Dispersion (patch 24): OpenPBR transmission_dispersion_scale/abbe_number -> "spectrum eta"
  (360-830 nm every 10) from a two-term Cauchy fit through n_d (589.3) with V = (n_d - 1) /
  (n_F - n_C), Abbe / scale, as Typhoon; pbrt traces it at the hero wavelength. pbrt fix in
  the same patch: volpath's spectral MIS averaged r_u/r_l over all four wavelengths even after
  the secondaries were terminated, biasing chromatic media (dispersion sweep went 2.4x blue,
  "differs"); now hero-only when terminated. Sweep 0.159 -> 0.153; dispersive glasses keep
  their means but get single-wavelength color noise (open_pbr--glass RMSE 0.069 -> 0.084).
  Thin-wall pass-through (patch 27, 2026-11-24): volpath treats punkraylayered's straight
  (eta 1) transmission like a medium boundary. Shadow rays continue through it times the
  lobe's weight (`PunkRayLayeredBxDF::PassThrough`, material evaluated at the shadow hit);
  a path that samples it doesn't count a bounce, keeps the previous vertex for light MIS
  and divides r_l by the lobe probability (NEE multiplies r_u by it), so light seen
  through a wall isn't counted twice. soapbubble 0.891 -> 0.922 (RMSE 0.212 -> 0.187),
  input_thin_walled 0.971 -> 0.999 (0.168 -> 0.156); both still close. 33/9/0, usdlux
  326/328 unchanged.
  Thin film on metal (patch 28, 2026-11-24): the metal lobe's Fresnel is lerped by film
  weight with an exact spectral Airy reflectance over the metal (`PunkRayThinFilmMetalR`):
  complex-index conductors directly (eta + ik relative to the film); F82-tint metals by the
  film-side amplitude that gives back the F82 value under a zero-thickness film, with the
  sign of a dielectric of F0's index (Typhoon also takes a dielectric's phase). OpenPBR and
  standard_surface metals get it through punkraylayered; pbrlib conductor_bsdf /
  generalized_schlick_bsdf with `thinfilm_thickness` > 0 become a metal-only punkraylayered
  (the film used to be dropped). conductor_bsdf_thinfilm_aluminum_500 RMSE 0.097 -> 0.048;
  33/9/0. F82 metals with a film read 10-28% brighter than Typhoon, which is on Typhoon's
  side (`materials_extra/film_check`: its 1 nm film darkens the metal; ours equals no film).
  Thin film on glass (patch 29, 2026-11-24): pbrt `dielectric` takes "filmweight" /
  "filmthickness" / "filmeta"; `DielectricBxDF::Fr` lerps Fresnel with the spectral Airy
  reflectance of a film on the outside (from inside: the matching outside angle, since a
  lossless stack reflects the same from both sides; TIR -> 1), transmission 1 - Fr, as Typhoon
  (R + T = 1). Sampling uses the spectra's averages. From OpenPBR / standard_surface glass and
  pbrlib dielectric_bsdf thinfilm_* (also on the R-over-T layer). Suite unchanged (no fixture
  has a film on solid glass); `materials_extra/glass_film` match.
  standard_surface glass (2026-11-25): its MaterialX graph is layer(specular R over
  transmission T), so T pays Fresnel twice per crossing; Typhoon follows the graph (furnace,
  smooth: 0.909, centre 0.927 = two crossings at (1-F)^2 + F). Punk Ray now writes patch 17's
  `punkraytopweight` (= specular) on standard_surface glass: furnace 1.000 -> 0.904 (r 0.2:
  0.982 -> 0.890 vs 0.905), shaderball ss_glass_nofilm 1.16 -> 1.08, ss_glass_film 1.16 -> 1.07.
  Suite 33/9/0; input_transmission_extra_roughness 0.926 -> 0.901 (RMSE 0.130 -> 0.160, still
  close): MaterialX keeps R at specular_roughness and only T gets the extra roughness.
  Separate reflection roughness (patch 30, 2026-11-25): standard_surface glass with
  transmission_extra_roughness and pbrlib layer(R over T) with different top/base roughness
  write `punkrayreflectionroughness`. input_transmission_extra_roughness 0.901 -> 0.931 (RMSE
  0.160 -> 0.136, close); 33/9/0, nothing else moved. Furnace f_ss_r02_x045 (0.2 + 0.45):
  Punk Ray 0.572 vs Typhoon 0.817. Typhoon's gap is its own: when a rough transmission-only
  sample fails (microfacet TIR, wrong side) it falls back to a delta transmission
  (`closureTraversal.cpp`, SampleDeltaDielectricTransmission) instead of losing the path; not
  copied. Tried and dropped: the inside (TIR) albedo for unsplit lobes too: dielectric_layer
  close -> match (1.068 -> 0.998) and ss_glass 1.077 -> 1.035, but furnace f_layer_r02 0.788
  -> 0.683 (Typhoon 0.863) and extra rough_glass layer_r02 match -> close.
- DistantLight cone vs Typhoon (done 2026-11-25): `tests/typhoon/distant_cone.usda` (12 frames:
  normalize on at 0.53/2/5/10/20/45/90/180 deg, off at 0.53/5/20/0), `run_distant_cone.sh`,
  `cone_stats.py`, results in `DISTANT_CONE_RESULTS.txt`. A plate 1 unit up (penumbra), a mirror
  sphere (the sun disk) and a rough metal sphere (highlight). Everything outside the mirror
  agrees (mean within 0.2%, rel RMSE <= 0.083) up to 90 deg; the unshadowed floor matches the
  analytic irradiance in both to 0.3%. Not ours: (1) at 180 deg (and +17% at 90) Typhoon
  barely shadows: under the plate Punk Ray 0.370 vs analytic 0.385, Typhoon 0.598 (cause not
  found in its NEE/visibility code). (2) angle 0: Typhoon shows a ~0.26 deg disk in a mirror
  (its delta direction test uses cos >= 1 - 1e-5); Punk Ray, physically, nothing. (3) A 0.53 deg
  sun in a mirror is ~1/30 px: both are very noisy even at 4096 spp. Residual: the sun in the
  mirror read 4-10% low in Punk Ray at 2-90 deg with subdivided sphere meshes; with exact
  spheres (implicit prims, below) it reads ~10% high, and the comparison drops to 4/4/4 (was
  3/6/3) from outline rings: Typhoon's spheres are ~10% small. Outside the mirror rel RMSE
  0.083 -> 0.063. Typhoon draws `Cube` prims as
  ellipsoids? (its shadow was an oval): the plate is a box mesh.
- Light linking vs Typhoon (done 2026-11-25): `tests/typhoon/linking.usda` (rect light linked to
  one sphere + a native instance, sun excluding a sphere, sphere light with a shadow link
  excluding a wall, dome excluding the floor; frame 1 all, 2-5 one light each),
  `run_linking.sh` (generic harness `run_frames.sh`), `LINKING_RESULTS.txt`. Typhoon doesn't
  register `HdsiLightLinkingSceneIndex`: through scene-index emulation it gets no collections
  and links nothing; `run_linking.sh` renders it with `USDIMAGINGGL_ENGINE_ENABLE_SCENE_INDEX=0`
  (USD's legacy delegate resolves categories). Found and fixed: native instances got no
  categories (unlit by every linked light: pbrt patch 31) and fireflies with a dome plus a
  distant cone (stock volpath MIS bug, patch 32). Now 3 match / 1 close / 1 "differs"; means
  0.98-1.01; frame 2 (rect light alone, mostly black) is noise, frame 5 see below. usdlux
  326/328, materials 33/9/0 unchanged. Point instancers added the same day (balls linked to
  the rect light and out of C's shadows, cubes out of the sun): still 3/1/1. Typhoon draws
  `Cube` prims as spheres, so the cubes are meshes. Frame 5 (dome alone) had brighter
  contact shadows in Typhoon: both renderers' spheres hovered (subdivided implicit meshes,
  see "Implicit prims" below).
- Implicit prims (2026-11-25, `implicit.cpp`, `HdPunkRayImplicit`): Sphere, Cylinder(_1), Cone and
  Capsule(_1) are no longer converted to meshes. USD's meshes for them are ~10-segment
  Catmull-Clark cages, and Punk Ray's default subdivision (level 2) shrank them: a radius-1
  sphere had vertices at 0.925-0.988 (hovering 0.075 over a floor it should touch; dark
  contact shadows came out 0.74x analytic) and cylinder/cone rims were rounded. Now: pbrt
  `sphere`; `cylinder` + `disk` caps (bottom flipped to face -z); capsule = cylinder + half
  spheres; cone and Cylinder_1 frustum = a 128-segment band with exact normals + disks;
  tapered Capsule_1 = GeomUtil's capsule mesh (96 x 24). Axis X/Y rotates pbrt's +z.
  Params via the emulated `Get(id, radius/height/axis/radiusTop/radiusBottom)`, re-read on
  DirtyPrimvar. Cube and plane stay bilinear meshes. Tests: `tests/implicit_scene.usda`
  (orthographic silhouettes match the authored sizes), `tests/typhoon/dome_contact.usda` +
  `dome_contact_stats.py`: sphere on a floor under a uniform dome vs the analytic
  0.8 (1 + n.y) / 2: Punk Ray 0.74-1.05x before, 1.001-1.003x after. Typhoon reads 1.1-4.2x
  there (its spheres are shrunk too; cause of the rest not looked into).
  Typhoon comparisons with Sphere prims lose agreement at outlines: linking 3/1/1 -> 2/2/1,
  distant cone 3/6/3 -> 4/4/4; materials 33/9/0 and usdlux 326/328 unchanged.
- Shadow/reflection terminator (done 2026-11-23, pbrt patch 26): on coarse smooth-shaded
  meshes, rays leaving near a facet's horizon were blocked by neighboring facets (whole dark
  polygons along the terminator; dark slivers in mirror reflections at silhouettes). Triangle
  hits with vertex normals store Hanika 2021's lift (hit point projected onto the vertex
  normals' tangent planes, barycentric mean; carried through instance transforms); volpath
  starts shadow rays and BSDF-sampled reflection rays from p + w * lift, w = Typhoon's
  facet-horizon weight (cutoff 0.1). Test: `tests/terminator_scene.usda` (12x6 sphere);
  `docs/images/terminator.png` rows off / on / always-on. Materials unchanged (33/9/0).
  Note: a DistantLight's unauthored angle is 0.53 deg and, without normalize, intensity is
  the radiance in that disk (UsdLux default intensity 50000; Typhoon the same): an intensity
  of a few is near black. Use normalize for sun-like values.
- Velocity motion blur (done 2026-11-23): `sceneIndexPlugin.cpp` registers USD's
  `HdsiVelocityMotionResolvingSceneIndex` (phase 2, as hdPrman; plugInfo entry), which turns
  `velocities`/`accelerations` (and point-instancer velocities) into point samples using the
  stage's timeCodesPerSecond. The deformation blur above then blurs meshes whose point count
  changes every frame (simulations). Test: `tests/velocity_scene.usda` at frame 1 (red "sim"
  changes count and has velocities: blurred 1 unit/frame; blue "still" without velocities:
  sharp); `docs/images/velocity_blur.png`.
- Punk Ray rename, phases R1-R3 (2026-11-30, see RENAMEPLAN.md Progress): binaries, banner,
  delegate, plugin, env vars (PUNKRAY_*, old HDPBRT_* still read with a warning), Houdini and
  Blender front ends renamed; pixel output unchanged. Scene-format names in the fork (R4),
  licence notices (R5) and docs (R6) are next.
- Punk Ray rename, phases R4-R6 (2026-11-30, see RENAMEPLAN.md Progress): scene-format names
  punkray* in the fork with an old-name alias table, fork env vars PUNKRAY_*, licence notices
  and NOTICE, docs. Pixel output unchanged. Left for Jens: GitHub repo rename, push, and the
  items outside the repo (Houdini package, rez package, Blender add-on link, shell rc).
