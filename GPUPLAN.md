# GPUPLAN.md: GPU rendering for Punk Ray

Plan for adding GPU rendering to Punk Ray's pbrt-v4 fork. HIP (AMD) comes first, then SYCL
(Intel). Written 2026-11-27. Read `CLAUDE.md` first: its build rules, patch workflow and test
setup apply to everything here.

Work through the phases in order. Each phase ends with acceptance criteria. Don't start the next
phase until they pass. Record progress in the **Progress log** at the end.

---

## 1. Decisions (settled, don't revisit without asking Jens)

| Topic | Decision |
|---|---|
| Architecture | Follow Cycles: one C++ kernel source compiled by each vendor toolchain, with vendor ray tracing behind pbrt's `WavefrontAggregate` interface. No Vulkan/Slang rewrite. |
| Order | **HIP + HIPRT first** (this machine), **SYCL + Embree GPU second**. Metal is out of scope. |
| CUDA/OptiX | **Frozen.** There's no NVIDIA hardware here. Leave the code in place but don't build or test it. It may stop compiling; fix it when NVIDIA hardware or a rented GPU is available. |
| Memory model | **Keep pbrt's managed-memory, pointer-based scene.** Strix Halo is an APU (CPU and GPU share one memory pool), so managed memory costs nothing here. Flattening the scene into index-based arrays for discrete GPUs is **deferred** (phase L2). |
| Acceptance for HIP | **Match the CPU wavefront integrator** on every feature it supports, including all Punk Ray patches, within the tolerance in section 4. A viewport-only subset is not enough. |
| Process model | Unchanged. The delegate still runs pbrt as a child process; GPU mode is a different binary/flag (`punkray-hip --gpu`). |
| Reference implementation | AMD's pbrt-v4 HIP/HIPRT port, `github.com/GPUOpen-Effects/pbrt-v4`. Use branch **`hiprt-3.2`** (found 2026-11-28; HIPRT 3.2, recent ROCm), not the older `hip` branch (HIPRT 2.2, ROCm 5.7, gfx1100). Use it as a guide and port its changes onto our `punkray` branch. **Don't rebase onto it**: its upstream base `5acc5e4` (Dec 2023) is three years older than ours (`20e41fd`, Nov 2026). |

## 1b. Test hardware: borrowed cards → HWPLAN.md

Jens plans to borrow one discrete GPU per vendor (AMD Radeon, Intel Arc, NVIDIA) for a PCIe
expansion box, but has none yet (2026-11-28). Everything that needs those cards is in
**`HWPLAN.md`**, per card, to go through when one is installed. This plan covers what runs on
the Strix Halo iGPU (gfx1151) alone. Code written here must still allow several devices: the
H1 backend layer honours `--gpu-device <index>` on every backend, and pbrt prints the device
name and architecture at startup.

## 2. Current state (updated 2026-11-28)

- Machine: Strix Halo, **gfx1151** (RDNA 3.5, hardware ray accelerators), 128 GB shared memory.
- pbrt is built **CPU only**. pbrt-v4's GPU path is CUDA + OptiX only.
- ROCm is installed (`/opt/rocm`, core-10.1; HIP 7.16), the kernel is 7.0.0, and `rocminfo`
  shows the gfx1151 (Radeon 8060S). `hipcc --offload-arch=gfx1151` builds and runs a test
  kernel. HIPRT isn't installed.
- `src/pbrt-v4` is upstream `20e41fd` plus 49 Punk Ray commits (branch `punkray`, mirrored in
  `Punk Ray/patches/`). New GPU work continues that numbering (patch 50 onward).
- **Phase W is done (patch 49, 2026-11-28):** `pbrt --wavefront` on the CPU matches volpath on
  all 76 comparison scenes (color, and first-hit depth/ids/coverage with `--aovs`), and the
  delegate runs it with the hidden `pbrt:integratorMode` = wavefront (live viewport checked:
  image, alpha, selection). Volpath images are bit-identical to patch 48. Wavefront is ~3-8x
  slower than volpath on the CPU (expected; it is built for GPUs).
- Upstream OptiX has **no motion blur** (`motionOptions.numKeys = 1`; animated shapes and
  animated instances are ignored with a warning). Our motion patches (5, 6, 42) are therefore new
  GPU work in phase H3.
- CUDA-specific code to replace, outside `gpu/`:
  - `wavefront/workqueue.h`: `cuda::atomic` (libcu++)
  - `wavefront/integrator.cpp`: `cudaMemAdvise`, `cudaMalloc` for the display buffer, streams
  - `util/parallel.h`: `atomicAdd`/`atomicCAS`
  - `textures.cpp`/`textures.h`: `cudaTextureObject_t` (GPU image textures)
  - `shapes.cpp`: `cudaMemcpyToSymbol` for the global mesh tables
  - `util/float.h`: `cuda_fp16.h`
  - `pbrt.h`, `options.h`, `shapes.h`: `__CUDACC__`/`__CUDA_ARCH__` checks
  - `gpu/memory.cpp`, `gpu/util.*`: `cudaMallocManaged`, the `Kernel<F>` launch with extended lambdas, events
- **Punk Ray code that can't run on a GPU as written:**
  - The albedo tables in `bxdfs.cpp` (`punkrayAlbedo`, `punkrayAlbedoIn`, `punkrayRTAlbedo`,
    `punkraySheenAlbedo`) are plain host globals filled by `PunkRayInitDielectricAlbedo()`. Device
    code can't read them.
  - Patch 47's `PunkRayMeshEmitter` and `PunkRayLightXform` (`lights.h`) hold `std::vector`s,
    which live in host memory. Instanced emitters read them in `SampleLi`, `L` and the MIS pdf.
    They must become `pstd::vector` with the scene allocator.
  - Patch 43's primvar-name registry (`PunkRayPrimvarId`, a `std::unordered_map`) is load-time
    only and can stay on the host. The per-mesh, per-shape and per-instance primvar arrays are
    allocated with the scene allocator already.
  - Any other host global or `std::` container read inside `PBRT_CPU_GPU` code. Audit this in H1.

## 3. Rules for this work

- All pbrt changes are commits on `src/pbrt-v4` branch `punkray`. After each one, regenerate
  `patches/` (`git -C ../src/pbrt-v4 format-patch -q 20e41fd -o "$PWD/patches"`) and add a
  numbered entry to the patch list in `CLAUDE.md`.
- The CPU build must keep working and keep producing identical images after every commit. GPU
  code goes behind `#if` blocks or in GPU-only files.
- Build rules from `CLAUDE.md` still apply: `-j8` at most, inside
  `systemd-run --user --scope -p MemoryMax=64G -p MemorySwapMax=0`. Compiling the whole of pbrt
  with `hipcc` uses a lot of memory per process, so drop to `-j4` if the cap is hit. **No sudo.**
- Separate build directories: `build/pbrt` (CPU, unchanged) and `build/pbrt-hip`. The binary is
  `punkray-hip`; install it next to `pbrt`.
- Never replace the installed `pbrt` while Houdini runs: copy to a temp name, then `mv`.
- Write every new GPU source file so it builds for any backend. Use the backend macros from H1,
  never raw `hip*` or `cuda*` calls outside `gpu/backend_*.{h,cpp}`. That's what makes the SYCL
  phase practical.

## 4. Testing and tolerance (used by every phase)

Build `tests/gpu/compare_backends.py` in phase W and reuse it in every later phase.

1. **Scenes:** every scene in `tests/` that exercises a patch, plus a minimal scene per feature:
   triangles; bilinear patches; curves; spheres/disks/cylinders; instancing (nested);
   `punkraylayered` (all layers); dielectric patches 13, 17 and 30; Burley; area lights with
   shaping and IES; distant light with `punkrayangle`; dome; light and shadow linking; SSS;
   homogeneous and NanoVDB media, including pyro/fire; deformation and N-key transform motion;
   displacement (texture, vector, graph); ACEScg; spectral bands and IR; primvar textures on
   meshes, curves, points and instances (`tests/primvars/`); every varying material input and
   emission texture (`make_inputs_scene.py`); instanced and moving emitters
   (`tests/instanced_lights/`).
2. **Renders:**
   - `pbrt` (volpath, CPU)
   - `pbrt --wavefront` (CPU)
   - `punkray-hip --gpu`

   Use the same spp, sampler and resolution for all three, written as EXR/PFM, and include the
   AOV channels where the scene requests them.
3. **Noise floor:** render the reference twice, with `--seed 0` and `--seed 1`, and compute the
   RMSE between the two. That's the noise floor for the scene.
4. **Pass condition** (backend A against reference B), per channel:
   - RMSE(A, B) ≤ 1.25 × noise floor
   - The relative difference of the image mean is ≤ 0.5%.

   ID AOVs (primId, instanceId) must match exactly at pixels where both images have a hit. Depth
   must match to 1e-4 relative. Between CPU and GPU, camera rays differ by ulps, so up to 0.2%
   of hit pixels (silhouettes) may differ and depth matches to 1e-3 (curves intersect
   iteratively) (`compare_backends.py --aov-tol 0.002 --depth-tol 1e-3`). Scenes whose first
   hit is random per sample (media, thin walls, stochastic alpha) check only the coverage mean
   (`aovs=stat` in scenes.txt).
   Fireflies (rare, very bright samples) are clamped first, at the same level in all three
   images: 10x the reference's 99.9th percentile per channel (`compare_backends.py --clamp`).
   Without it, scenes such as a small sun in a mirror fail on firefly counts alone.
5. Output: a pass/fail table, plus difference images for any failure, in `tests/gpu/out/`.

Reference chain: **volpath → CPU wavefront** (phase W), then **CPU wavefront → HIP**
(phases H2 and H3).

---

## Phase 0: Prerequisites (Jens, needs sudo)

1. Kernel ≥ 6.18.4 and linux-firmware ≥ 20260108 (needed for gfx1151 support in ROCm).
2. ROCm ≥ 7.2, which supports gfx1151 natively. Don't use `HSA_OVERRIDE_GFX_VERSION`.
   Check it with:
   ```bash
   /opt/rocm/bin/rocminfo | grep -m1 gfx1151
   /opt/rocm/bin/hipconfig --version
   echo '__global__ void k(){}' > /tmp/k.hip && /opt/rocm/bin/hipcc --offload-arch=gfx1151 -c /tmp/k.hip -o /tmp/k.o
   ```
3. Add your user to the `render` and `video` groups if `rocminfo` needs root.
4. Claude, no sudo needed: clone and build HIPRT from source
   (`github.com/GPUOpen-LibrariesAndSDKs/HIPRT`, latest 3.x tag) into `~/dev/pbrt_hydra/src/hiprt`,
   against the installed ROCm. Confirm its tests run on gfx1151. HIPRT 3.2 lists newer APU
   targets, so check that the release notes include gfx1151 before choosing a tag.
5. Claude: clone `GPUOpen-Effects/pbrt-v4` (branch `hip`) into `~/dev/pbrt_hydra/src/pbrt-v4-amd`
   as a read-only reference. Make `git diff` of its HIP changes against its upstream base
   available for reading, saved as `docs/amd-hip-port.diff`.

**Done when:** `hipcc` builds for gfx1151, the HIPRT unit tests pass, and the AMD reference is
cloned.

**Status 2026-11-28: done.**
- Steps 1-3: see section 2.
- Step 4: HIPRT `3.2.0.ceba893` (its bitcode target list includes gfx1151) in `src/hiprt`, built
  with CMake/Ninja into `build/hiprt` (`-DBITCODE=OFF`, runtime-compiled kernels; library
  `src/hiprt/dist/bin/Release/libhiprt0300264.so`). Unit tests on the Radeon 8060S: `hiprt*`
  24/25 pass (`CudaEnabled` fails: no NVIDIA GPU, expected), `Obj*` 15/15 pass. Run them from
  `src/hiprt/scripts` as in `scripts/unittest.sh`.
- Step 5: AMD's `hiprt-3.2` branch (`d8dde6e`) cloned into `src/pbrt-v4-amd`; its 15 commits
  against upstream `5acc5e4` are in `docs/amd-hip-port.diff` (untracked, ~10k lines). Its
  commits include workarounds for a ROCm 10.2 miscompile (`DiffuseTransmissionBxDF::f`) and an
  AMDGPU long-branch hang; check both when HIP results differ or hang. AMD pins HIPRT to commit
  `e3e2581` for a batch scene build fix: compare with the 3.2.0 tag before H3.

---

## Phase W: Wavefront parity on the CPU (no GPU needed)

The GPU runs the wavefront integrator, so wavefront must first match volpath with every Punk Ray
patch. Everything here is plain C++ and runs on the CPU (`pbrt --wavefront`). Keep all new code
`PBRT_CPU_GPU`-clean so H1 compiles it unchanged.

W1. **Test harness:** write `tests/gpu/compare_backends.py` as described in section 4. Run volpath
    against wavefront on all scenes and record the failures. That list is this phase's backlog.

W2. **First-hit AOVs (patches 2, 3, 4):** carry `punkrayPrimId`, `punkrayInstanceId`, camera-space
    depth and coverage through the wavefront work items (`workitems.soa`) to the `VisibleSurface`
    built for `film.AddSample` in `wavefront/film.cpp`.

W3. **Display channels:** the wavefront display path (`wavefront/integrator.cpp`, around the
    `displayRGB` buffer) streams RGB only. Stream Z, primId, instanceId and A the way the CPU
    integrator does (patches 2, 3, 4, 11).

W4. **Light and shadow linking (patches 9, 31):**
    - Add masks to light sampling in `surfscatter.cpp`/`media.cpp`, and to BSDF-sampled emission
      (the previous vertex's mask carried in the ray work item).
    - Shadow rays must pass through surfaces outside the link set. This needs to go into the
      aggregate's shadow-ray test (`CPUAggregate::IntersectShadow*`), the same way phase H3 will
      do it in HIPRT.
    - Patch 9 uses `DispatchCPU` with a named lambda over the 9 light types. Device code can't
      call that, so replace it with `Dispatch`. (Done: the helpers in `lights.h` are
      `PBRT_CPU_GPU` with `Dispatch`.)

W5. **Emitting `interface` shapes end paths (patch 14)**, and each infinite light uses its own pdf
    (patch 32). Port both into the wavefront escape and hit handling. Also patch 10's camera
    rules there: emitters with `punkraycamera` false are invisible to camera rays, and camera
    rays don't see a distant light's disc.

W6. **Pyro fire emission (patch 35):** when `MediumProperties::LeIsCoefficient` is set, add Le
    directly instead of sigma_a × Le in `wavefront/media.cpp`.

W7. **Spectral and IR (patches 37, 38):** check that `FilmBase::SampleWavelengths` (band
    sampling) is what the wavefront camera-ray kernel calls. Fix it if not.

W8. **Motion and displacement (patches 5, 6, 39–42):** these live in shapes and primitives, so
    `CPUAggregate` should already handle them. Verify with the motion and displacement scenes.

W9. **Delegate:** add a hidden setting `pbrt:integratorMode` = `volpath|wavefront`, passing
    `--wavefront`, so the delegate can be tested in wavefront mode before any GPU exists.

W10. **Surface primvars (patches 43, 44, 48):** add the hit's `PunkRayPrimvarHit` to the
    work items that build material and texture contexts (`MaterialEvalWorkItem` and the
    surface-interaction fields in `workitems.soa`), and set `ctx.punkrayPrimvars` wherever
    `GetMaterialEvalContext`/`TextureEvalContext` are built. The struct is pointers, indices
    and barycentrics; it is POD, so SOA layout is fine. Check that `CPUAggregate` (and later
    HIPRT) fills it the way the CPU primitives do: per-vertex from triangles, per-shape from
    `GeometricPrimitive`, per-instance from the instance primitives.

W11. **Emission textures (patch 46):** pass the primvar hit into `HitAreaLightWorkItem` and call
    `L(p, n, uv, w, lambda, &pv)`. Light samples in `surfscatter.cpp`/`media.cpp`/
    `subsurface.cpp` already go through `SampleLi`, which fills `ShapeSample::punkrayPrimvars`.

W12. **Instanced and moving emitters (patch 47):**
    - Construct every `LightSampleContext` in the wavefront code with the ray time
      (`surfscatter.cpp`, `media.cpp`, `subsurface.cpp`, `prevIntrCtx`).
    - Carry `punkrayEmitterTri` in `HitAreaLightWorkItem`, and replace `areaLight.PDF_Li` in
      `integrator.cpp` (the area-light and escaped-ray MIS) with a hit-based variant of
      `PunkRayAreaPDF` that takes the hit point, normal, time and triangle instead of a
      `SurfaceInteraction`.

W13. **Coat textures (patch 45)** live entirely in the material, so they should already work;
    confirm with `make_inputs_scene.py` in wavefront mode.

W14. **Shadow/reflection terminator (patch 26):** shadow rays and BSDF-sampled reflection rays
    start from the hit point lifted onto the smooth surface (`PunkRayTerminatorWeight`,
    `PunkRayLifted` in `cpu/integrators.cpp`), using `SurfaceInteraction::punkrayShadowLift`.
    Carry the lift in the wavefront work items and apply it where `surfscatter.cpp` spawns
    shadow and indirect rays. Found by W1 (terminator_scene 0.966x).

W15. **Spectral MIS (patch 24):** after `TerminateSecondary`, volpath averages the rescaled path
    probabilities over the hero wavelength only (`PunkRayMisAverage`). Apply the same average
    wherever wavefront divides by `r_u`/`r_l` averages (surface emission, escaped rays,
    light samples, media).

W16. **Subsurface walk (patch 23):** scattering inside a medium flagged `punkraysss` counts
    against its own budget of 256 steps (reset at surfaces), not `maxdepth`, and does no light
    sampling. Port into `wavefront/media.cpp`.

W18. **Depth per ray, not per loop iteration (found by W1):** wavefront's main loop stops
    scattering (`SampleMediumScattering`) and shading (`EvaluateMaterialsAndBSDFs`) when its
    loop counter reaches `maxDepth`, but boundary crossings re-queue rays at the same depth.
    Gate both per work item by `w.depth`, keep looping while rays remain (bounded), and let
    media rays at the last depth reach the environment and emitters.

W17. **Thin walls (patch 27):** shadow rays continue through `PunkRayLayeredBxDF`'s straight
    transmission times the lobe weight (`PunkRayShadowPassThrough`, which evaluates the material
    at the shadow hit), and a path that samples it doesn't count a bounce and keeps the
    previous vertex for light MIS. In wavefront the shadow-ray test is the aggregate's
    (`IntersectShadow`), so this needs a transmittance-style shadow query for those surfaces,
    the same mechanism H3.4 will need in HIPRT.

**Done when:** every test scene passes volpath against CPU wavefront (section 4), and the
live-viewport test in Houdini works in wavefront mode with depth, selection and alpha.

---

## Phase H1: pbrt compiles and runs kernels with HIP

Goal: `punkray-hip --gpu` builds for gfx1151 and launches wavefront kernels. Ray tracing comes in H2
and H3; until then, stub the aggregate.

H1.1 **Backend macros** (`pbrt.h`, new `gpu/backend.h`):
   - `PBRT_GPU_CUDA` / `PBRT_GPU_HIP` (later `PBRT_GPU_SYCL`), chosen by CMake.
   - `PBRT_IS_GPU_CODE` set from `__CUDA_ARCH__` **or** `__HIP_DEVICE_COMPILE__`.
   - `PBRT_CPU_GPU` stays `__host__ __device__`; HIP accepts the same keywords.
   - Replace every `__CUDACC__`/`__CUDA_ARCH__` check outside `gpu/` with these macros.

H1.2 **Thin runtime layer** (`gpu/backend_hip.cpp`, keeping the CUDA version as
   `gpu/backend_cuda.cpp`): allocation (managed, device, pinned), copy, memset, synchronize,
   streams, events, timing, device query, and an error-check macro (`GPU_CHECK`) replacing
   `CUDA_CHECK`. `gpu/memory.cpp` and `gpu/util.cpp` call only this layer.
   - Managed memory: `hipMallocManaged`.
   - Drop the `cudaMemAdvise` calls on HIP. They do nothing useful on an APU.

H1.3 **Kernel launch:** port `GPUParallelFor`/`Kernel<F>` to HIP. HIP supports `__device__`
   lambdas without `--extended-lambda`. Replace `cudaOccupancyMaxPotentialBlockSize` with
   `hipOccupancyMaxPotentialBlockSize`. **Never assume 32 threads per wave.** Use `warpSize`,
   and build with gfx1151's default wave32.

H1.4 **Atomics:**
   - `wavefront/workqueue.h`: swap `cuda::atomic<int, thread_scope_device>` for a HIP device
     atomic (`__hip_atomic_fetch_add` with agent scope, or plain `atomicAdd`).
   - `util/parallel.h` `AtomicFloat`/`AtomicDouble`: HIP has `atomicAdd(float*)` and
     `atomicCAS(unsigned long long*)`.

H1.5 **Half floats:** `util/float.h`, swap `cuda_fp16.h` for `hip/hip_fp16.h`.

H1.6 **Global tables in device memory:**
   - `shapes.cpp` `allTriangleMeshesGPU`/`allBilinearMeshesGPU`: `hipMemcpyToSymbol`.
   - **Punk Ray albedo tables** (`bxdfs.cpp`): allocate them with the scene allocator (managed
     memory), keep a device-visible pointer in a `__device__` global, and set it after
     `PunkRayInitDielectricAlbedo()`. The CPU path keeps the static arrays.
   - Audit every Punk Ray patch for other host globals reached from `PBRT_CPU_GPU` code. Start
     with `PunkRayShaping` (IES image), `PunkRayPyro` (blackbody table) and the band-sensor data.
     The compiler won't catch all of them, so grep for globals.

H1.7 **Textures:** start with `hipTextureObject_t`, porting `GPUSpectrumImageTexture`/
   `GPUFloatImageTexture` from the AMD reference. Check that the Punk Ray texture options survive
   on the GPU path: `"string colorspace"` (patch 36), the IR mix texture (patch 38) and
   `EvaluateRGB` for vector displacement (patch 40, which runs on the CPU at load anyway).
   *Known later swap:* SYCL has no equivalent of texture objects, so plan for software filtering
   in the SYCL phase.

H1.8 **CMake:**
   - `-DPBRT_GPU_BACKEND=HIP` turns on the HIP language, compiles all of `pbrt_lib` as HIP with
     `--offload-arch=gfx1151`, and adds `-DPBRT_BUILD_GPU_RENDERER -DPBRT_GPU_HIP`.
   - Exclude `gpu/optix/*` and `gpu/cudagl.h` (the interactive GL window isn't needed, since
     Punk Ray uses the display server).
   - `AMDGPU_TARGETS` defaults to `gfx1151`.
   - Output: `punkray-hip`.

H1.9 **Stub aggregate:** `--gpu` with no HIP aggregate yet should exit with a clear message, or use
   the H2 hybrid if it's ready.

**Done when:** `punkray-hip` builds with no warnings in the files we touched; a test kernel
(`GPUParallelFor` filling a buffer) runs on gfx1151; the CPU `pbrt` build is unchanged and passes
section 4 against its old output.

---

## Phase H2: Hybrid bring-up (HIP shading, CPU ray tracing)

Run every wavefront kernel (camera rays, shading, lights, media, film) on the GPU, but answer
intersection queries with the existing `CPUAggregate`. On an APU the ray queues are in shared
managed memory, so the CPU can read them directly. This checks all shading code on the GPU
before HIPRT is involved.

H2.1 Add a `--gpu-hybrid` option (development only): `useGPU` kernels plus `CPUAggregate`. Put
     `GPUWait()` (device synchronize) before and after each aggregate call, so the CPU sees
     completed queues and the GPU sees the results.
H2.2 Run section 4 with CPU wavefront as the reference. Failures here are shading or kernel bugs.
     Fix them before H3.
H2.3 Record kernel timings (`ReportKernelStats`) as a baseline for later performance work.

**Done when:** every scene passes CPU wavefront against `punkray-hip --gpu-hybrid`.

---

## Phase H3: HIPRT aggregate (GPU ray tracing)

Implement `HIPRTAggregate : WavefrontAggregate` in `gpu/hiprt/`, following
`gpu/optix/aggregate.cpp` for structure and the AMD reference for HIPRT usage. Use HIPRT's
bitcode/precompiled traversal for gfx1151, and set a cache directory for its runtime-compiled
kernels (`PUNKRAY_HIPRT_CACHE`, default `~/.cache/punkray/hiprt`).

H3.1 **Triangles:** one geometry per mesh, hardware intersection. Fill
     `IntersectClosest`/`IntersectShadow` and the surface-interaction hit data the way the OptiX
     path does.
H3.2 **Custom primitives through HIPRT function tables:** bilinear patches, curves, spheres,
     cylinders, disks. Reuse pbrt's own shape `Intersect` code in the custom functions, so it
     stays identical to the CPU.
H3.3 **Instancing:** `ObjectInstance`, including nested point instancers (HIPRT supports
     multi-level instancing). Instance ids feed patch 3's `punkrayinstanceid`.
H3.4 **Filters (any-hit):**
     - alpha cut-outs;
     - light and shadow linking for shadow rays (patches 9, 31: skip surfaces outside the link
       set), using the same rule as W4;
     - `interface` emitters (patch 10/14 rules).
H3.5 **Transmittance and SSS:** `IntersectShadowTr` (shadow rays through media) and
     `IntersectOneRandom` (SSS probe rays, reservoir sampling over hits through a filter).
H3.6 **Motion blur, which upstream OptiX never had:**
     - **Transform motion** (patch 6, N keys with arbitrary times): use HIPRT instance frames
       with explicit key times. HIPRT interpolates the components itself.
     - **Deformation motion** (patches 5, 42, poses `p1`/`n1` and N-pose meshes): HIPRT
       triangles can't deform. Build these meshes as **custom primitives** with bounds covering
       all poses, and intersect by interpolating the triangle at ray time, the same math as
       `TriangleMesh` on the CPU. Optimize later (one BVH per time segment) only if profiling
       shows it's needed.
H3.7 **Media boundaries:** carry the `MediumInterface` on hits as the OptiX path does.
H3.7b **Punk Ray hit data that the CPU primitives add (patches 44, 47, 48):** the HIPRT hit
     programs must reproduce `GeometricPrimitive` and the instance primitives:
     - per-shape primvars on non-mesh shapes;
     - for instances: the instance's primvars, and swapping a prototype emitter's light for the
       instance's own mesh light (`PunkRayInstanceEmitter`), with `punkrayEmitterTri`.
     Store the per-instance light array and primvar pointer in the HIPRT instance user data.
H3.8 **Build cost:** time the BVH build on scene load, and use HIPRT's fast or balanced builder
     for viewport renders and its high-quality builder for final frames. Add a setting
     `pbrt:bvhQuality` = `fast|quality`.

**Done when:** every scene passes section 4 for CPU wavefront against `punkray-hip --gpu`,
**including motion blur, instancing, curves, SSS and media**, on the gfx1151 iGPU. This is the
milestone Jens set: HIP matches CPU wavefront. The same run on a discrete Radeon is in
`HWPLAN.md` (A.3).

---

## Phase H4: Delegate integration

H4.1 Add a `pbrt:device` setting (`cpu|gpu`, default `cpu`):
     - `gpu` runs `punkray-hip --gpu`;
     - if the binary is missing or there's no GPU, fall back to CPU with one warning;
     - add it to Houdini's `HdPunkRayRendererPlugin_Viewport.ds` and the render settings `.ds`,
       and to the Blender add-on panel.
H4.1b Add a `pbrt:gpuDevice` setting (integer, default -1 = automatic, which prefers a discrete
     GPU), passed as `--gpu-device`. Show the device name in the delegate's render stats. With
     only the iGPU, test -1 and 0; testing with a second device is `HWPLAN.md` A.2.
H4.2 GPU mode always uses the wavefront integrator. Hide or ignore `pbrt:integrator`, and
     `pbrt:threads` only affects scene loading.
H4.3 **Startup cost:** the delegate restarts pbrt on each change (debounced). Measure time to
     first pixel on GPU (HIP init, HIPRT kernel load, BVH build). If it's much slower than the
     CPU, record it in the progress log and propose a fix (for example a persistent pbrt process
     that reloads the scene) as a separate item; don't build that fix here.
H4.4 **Display stream:** check that the GPU display path streams all channels from W3. On GPU
     the integrator copies to the display buffer with its own code, so the extra channels need
     the same handling there.
H4.5 Live-viewport test (CLAUDE.md) in GPU mode: depth, selection (`vp_pick.py`), alpha
     without a dome, and stopping and restarting while editing.
H4.6 Update `README.md`, `docs/BUILD_NOTES.md` and `scripts/build.sh` (HIP build steps and the
     HIPRT dependency), plus the rez and Houdini packages (install `punkray-hip`).

**Done when:** Jens can switch the Houdini viewport and Blender between CPU and GPU, and both
pass the live-viewport test.

---

## Phase H5: Performance (after correctness)

- Profile with `rocprofv3`. Record per-kernel times compared to the H2 baseline.
- Sort hits by material type within the shading queues, as Cycles does, if shading divergence
  shows up.
- Tune `maxQueueSize`/`scanlinesPerPass` for the APU. With shared memory, larger waves are cheap.
- Check register pressure and occupancy of the biggest kernels (surface scattering with
  `punkraylayered`). Consider splitting the heaviest material into its own kernel.
- Record CPU vs GPU render times for the test scenes in `docs/BUILD_NOTES.md`.

## Phase H6: Automated tests on this machine

- A script, `tests/gpu/run_all.sh`, that builds both binaries and runs section 4. Run it after
  every pbrt patch that touches shared code.
- Optional: a self-hosted GitHub Actions runner on this machine running the script nightly. If
  so, note it in `CLAUDE.md`.
  Set up 2026-11-30: `.github/workflows/nightly.yml` -> `tests/ci/nightly.sh` (see `tests/ci/README.md`).

---

## Phase S: SYCL + Embree GPU (Intel), outline

Start only after H3 is done. S1-S3 don't need Intel hardware and are done here. S4-S5 need an
Intel Arc card: they're in `HWPLAN.md` (B).

- S1. Add oneAPI DPC++ (icpx) and Embree 4 with SYCL support (Embree's GPU ray tracing runs on
  Intel Xe-HPG/Xe2).
- S2. Add `PBRT_GPU_SYCL` to the backend layer from H1:
  - USM shared allocations for managed memory;
  - `GPUParallelFor` becomes `queue.parallel_for` with lambdas;
  - atomics through `sycl::atomic_ref`;
  - sub-group size from the device, not 32.
- S3. Textures: SYCL has no texture objects. Switch the GPU image textures to software filtering
  (pbrt's `MIPMap` on device buffers). Do this in the shared code, so HIP could use it too.
- S2/S3 checks without the card: the SYCL backend builds; where oneAPI offers a SYCL CPU device,
  run the backend's own tests on it. Software filtering (S3) is shared code: HIP must keep
  passing section 4 with it.
- S4, S5 (Embree GPU aggregate, acceptance): `HWPLAN.md` B.

## Later (not scheduled)

- L1. Unfreeze CUDA/OptiX: needs an NVIDIA card, so it's `HWPLAN.md` C.
- L2. Flatten the scene to index-based arrays with explicit upload, for discrete GPUs (PCIe) and
  any future Metal backend. Done and tested on the iGPU with managed memory off; discrete-GPU
  timings are `HWPLAN.md` A.5/C.6.
- L3. Denoising with OpenImageDenoise (works on every vendor) instead of the OptiX denoiser.
- L4. Persistent pbrt process for faster GPU restarts (depends on H4.3).
- L6. **Realistic lens camera.** Details below. Mostly CPU work in `cameras.cpp`. Keep it
  `PBRT_CPU_GPU`-clean so it runs on every GPU backend unchanged.
- L7. **Film simulation.** Details below. The renderer part builds on patch 37's raw-sensor mode.
  Everything after exposure is post-processing, so it doesn't depend on the GPU work.
- L8. **Reference camera: Canon EOS 5D Mark II.** Details below. Named and tabulated camera
  sensors with raw output, plus the raw-comparison test that validates the whole spectral chain.
- L5. **Gaussian splats (3DGS).** Details below. A CPU version can start at any time; the GPU
  version needs H3, because it uses the same custom-primitive and filter machinery.
- L10. **Texture baking** (UV camera: every integrator bakes unchanged). Details below.
- L11. **Diagnostics**: live render view stats, EXR metadata, problems surfaced. Details below.
- L12. **VDB in shading**: sample VDB volumes and VDB points at shading points. Details below.
- L13. **Nested dielectrics** (priority-based). Details below.
- L14. **Curves with real thickness and displacement** (tube tessellation, then exact round
  curves). Details below.
- L15. **AOVs** (render vars to pbrt channels to Houdini buffers; L11.3b builds on it). Details below.

### L2. Explicit GPU memory for discrete cards: design (2026-11-29, for Jens's OK before code)

**Why.** pbrt's GPU scene lives in managed memory and is full of pointers: about 15 tagged-pointer
families (Shape, Material, Float/SpectrumTexture, Light, Medium, BxDF, PhaseFunction,
LightSampler, BSSRDF, Camera, Film, Filter, Sampler, ...) plus raw pointers and `pstd::vector`s
inside them (meshes, images, MIP pyramids, light tables, NanoVDB grids, splat clouds, primvar
arrays, BVH nodes). On this APU that is free. On a discrete AMD card it isn't: XNACK is off on
RDNA (`rocminfo`: gfx1151 "XNACK enabled: NO"), so `hipMallocManaged` gives no page migration (HIP
documents a fallback to host memory the GPU reads over the bus), which is why punkray-hip's memory
advice/prefetch are no-ops (`gpu/backend.cpp`). Every scene read in a kernel would then cross
PCIe. (CUDA cards migrate pages, so upstream pbrt runs acceptably there; L1 is parked anyway.)

**Three ways, from smallest to largest:**

- **A. Bulk data in device memory (recommended first).** Keep the object graph (the tagged
  pointers and the small structs they point at: materials, textures, lights, ~MBs) in pinned host
  memory (`hipHostMalloc`, read through the GPU caches; read-only during a render). After scene
  setup, copy the *bulk* arrays to device memory (`hipMalloc` + `hipMemcpy`) and switch the owning
  structs' pointers to the device copies: triangle/bilinear meshes (P, N, UV, indices), BVH nodes
  and HIPRT geometry, image textures (MIP levels), NanoVDB grids, splat clouds, per-instance and
  per-vertex primvar arrays, emitter tables, film pixels (with a copy back for display and file
  output). A "frozen after upload" rule: CPU code must not read those arrays once uploaded
  (audit: CPUAggregate's CPU paths, displacement, light preprocessing; all run before upload). No
  change to how any object is written; ~15 owner types touched in one new `gpu/upload.cpp`.
  Expected to recover most of the bandwidth, since bulk arrays are what kernels stream.
- **B. Pointer-preserving mirror (probe first).** Allocate *all* scene memory from one arena
  reserved at the same virtual address on both sides (host `mmap` of the range HIP's
  `hipMemAddressReserve` returns, device memory mapped there with `hipMemMap`), and upload the
  arena with one copy. Pointers stay valid on both sides, nothing is rewritten. Whether ROCm lets
  the host map a range HIP reserved for the device is unknown: a 1-day probe on the iGPU decides.
  If it works, it supersedes A for scene data with less code.
- **C. Index-based flattening (the plan's original L2).** Tagged pointers become (tag, index) into
  typed arrays, every pointer member an index, arrays uploaded explicitly. Fully portable (also to
  Metal, SYCL without USM), but it rewrites every shape, light, material, texture, medium and
  BxDF access and their creation: weeks, and the riskiest for section 4. Only if A/B leave
  measurable bandwidth on the table or another backend needs it.

**Steps.**
1. *Measure the cost of the status quo:* a `PBRT_GPU_MANAGED=host` build mode that allocates the
   scene with `hipHostMalloc` instead of `hipMallocManaged` (what a dGPU without XNACK gets), and
   time section 4's scenes on the iGPU (a lower bound: the iGPU reads host memory at full speed;
   the real dGPU cost waits for a card, HWPLAN A.5).
2. *Probe B* (VMM arena at one address on both sides). Record the result here.
3. *Implement A* (or B if the probe works): `--gpu-memory managed|device` (default managed on
   APUs, device on discrete cards, chosen from `hipDeviceAttributeIntegrated`), the upload pass,
   the audit, display/film copy-back.
4. *Acceptance* (as queued): the CPU build unchanged; HIP on the iGPU passes section 4 with
   managed memory off (`--gpu-memory device`); kernel times reported against managed (the iGPU
   shows the overhead of the extra copies, not the PCIe benefit); dGPU timings later (HWPLAN A.5,
   C.6).

**Questions for Jens.** (1) Start with A (and the B probe), and keep C parked unless measurements
ask for it? **Yes (2026-11-29).** (2) **Yes.** (3) **Out of scope** (a clear error). (2) Default `--gpu-memory` by device type as above? (3) Is a scene that doesn't fit in
VRAM a case to handle (fall back to managed/host for the largest arrays), or out of scope?

### L4. Faster pbrt restarts: design (2026-11-29, for Jens's OK before code)

**Where restart time goes today.** Every edit (camera move included; debounced to 100 ms) makes
the delegate rewrite the scene and start a new pbrt. Measured on the glass shaderball (458k
triangles, five 2K EXR textures), 1 spp, wall clock:

| | CPU wavefront | GPU (punkray-hip) |
|---|---|---|
| whole run | 1.23-1.28 s | 1.19-1.31 s |
| empty scene (process, tables, device init) | 0.25 s | 0.33-0.49 s |
| image textures (MIP pyramids from five EXRs) | ~0.6 s | ~0.6 s |
| shapes + pbrt BVH | ~0.17 s | ~0.17 s |
| HIPRT (build 0.054 s, rest kernel/cache loading) | - | ~0.21 s |
| rendering 1 spp | | 0.05 s |

So the GPU start itself costs only 0.1-0.25 s more than the CPU's; most of a restart is
rebuilding a scene that usually hasn't changed (a camera move changes nothing but the camera).

**Three ways, smallest first:**

- **A. Warm spare process.** pbrt gets `--serve`: it initializes (tables, GPU context, HIPRT)
  and waits for one line on stdin (scene file and per-render arguments), renders it, exits. The
  delegate keeps one spare running for the active device and starts the next spare as soon as
  one is taken. Every render is still a fresh process (no state carried over, same failure
  behaviour as today). Saves ~0.25 s (CPU) to ~0.35-0.5 s (GPU) per restart. Small: a pbrt
  option plus `PbrtSession` keeping a spare. Cost: one idle process (GPU: its context and
  HIPRT kernels, a few hundred MB).
- **B. Persistent session with scene reuse (recommended next).** One pbrt process per
  viewport, kept between renders: the delegate sends each new scene (file + a hash of the
  world part, which it already writes separately from camera/film/sampler). pbrt keeps
  (1) image textures, keyed by file, parameters and mtime (would save the 0.6 s above on most
  edits); (2) when only camera, film or sampler changed, the whole built world (aggregate, BVH,
  HIPRT, lights, materials), rebuilding just camera and film: a camera move on the shaderball
  from ~1.2 s to ~0.1-0.2 s. Limits: camera-dependent dicing (displacement) rewrites meshes on
  camera moves, so those scenes rebuild the world (or re-dice only past a threshold, later);
  memory held between renders (cache budget); a crashed session is respawned. Needs pbrt's
  integrators to rebind camera/film on an existing scene (wavefront and volpath).
- **C. Full incremental updates** (per-prim edits applied in place, BVH refit), as Cycles or
  Karma sessions. Weeks; parked.

**Steps.** (1) A. (2) B's texture cache. (3) B's camera-only fast path. Each checked by time to
first pixel (H4.3's scenes plus the shaderball; CPU and GPU), the live-viewport test (images,
picks, live COP edits), and section 4 unchanged (renders from files don't use the new paths).

**Questions for Jens.** (1) A first, then B (texture cache, camera fast path), C parked? (2) Keep
a spare only for the active device (`pbrt:device`), or for both? (3) A memory budget for B's
caches between renders (e.g. textures up to 25% of RAM, oldest dropped first)?

**Answers (Jens, 2026-11-30):** (1) A, then B; C on hold. (2)/(3) not answered: spare for the
active device only; B's texture cache budget 25% of RAM if it's built. **What was built:** A
(spare, GPU only: the CPU's start-up turned out to be a 250 ms sleep, fixed for every render) and
B's camera fast path in a persistent process per world. B's texture cache needs a process that
outlives world changes (freeing a whole pbrt scene in place); not built yet, see the progress log.

### L5. Gaussian splats

**Input:** `UsdVolParticleField3DGaussianSplat` (new in OpenUSD 26.03; we build against 26.08).
Per splat it has positions, scales, orientations (quaternions), opacities and spherical-harmonics
radiance. Read the exact attribute names, the SH degree and its coefficient layout from the schema
in our USD build; don't guess them. OpenUSD's example renderer `hdParticleField` and its
`.ply` → USD converter (`py3dgsPlyToUsd.py`) are the references for the Hydra prim type and for
test data.

**What a splat is in a path tracer:** splats store *view-dependent radiance with lighting baked
in*, not a material. Treat them as semi-transparent emitters:
- A ray meeting a splat gets its response `α = opacity · G_max`, where `G_max` is the Gaussian's
  peak along the ray (closed form for an ellipsoidal Gaussian).
- **Stochastic transparency:** accept the hit with probability `α`. On accept, add
  `throughput · SH(-ray dir)` and **end the path** (the splat is opaque radiance). Otherwise
  continue through it. In expectation this equals 3DGS front-to-back alpha blending, so no sorting
  or k-buffer is needed, and it works unchanged in HIPRT/Embree filter functions.
- **Shadow rays:** transmittance is the product of `(1 - α)` over the splats crossed (or the
  stochastic version). So splats occlude CG and cast shadows onto it.
- **Secondary rays:** CG mirrors, glass and diffuse bounces that hit splats pick up the splat
  radiance, so CG reflects and refracts the captured scene for free.
- **Known limit:** splats don't receive CG lighting or shadows (their lighting is baked). Relightable
  splat variants are out of scope.

**pbrt side:**
- A new shape, `punkraygaussians`, with one BVH primitive per splat, bounded by its 3σ ellipsoid
  (or the bounding-icosahedron proxy used by 3D Gaussian Ray Tracing, if the AABBs prove too loose).
- Intersection returns the peak-response point, and an emission-only interaction whose radiance
  comes from evaluating the SH. Don't let it pass through the BSDF code.
- Ray differentials aren't needed.

**Color:** SH radiance from 3DGS training is display-referred sRGB. Convert it to the working
space (ACEScg, patch 36) and treat it as an illuminant spectrum. Add a delegate setting
`pbrt:splatIntensity` (default 1) for exposure matching.

**Delegate:** a new rprim for the particle-field prim type, with SH arrays uploaded as-is. Respect
`casts shadows`/visibility primvars, so a splat environment can be used as background-only.

**Performance:** captures run to millions of splats at about 60 floats each with degree-3 SH. On
the APU that fits easily. Watch BVH build time on scene load, and cache it if the delegate
restarts pbrt often (H4.3).

**Tests:** a small trained `.ply` converted to USD; compare against `hdParticleField` for primary
visibility (expect small differences, because 3DGS rasterizers use screen-space approximations);
a CG sphere inside the capture (occlusion, shadows, reflections); CPU against HIP per section 4.

### L6. Realistic lens camera

pbrt's `realistic` camera reads a lens file (`"string lensfile"`): rows of
`radius thickness ior aperture-diameter` in mm, ordered from the scene side to the film.
Radius 0 with IOR 0 marks the aperture stop, and the last thickness is replaced by the
lens-to-film distance computed from `focusdistance`. Starter lenses: the `lenses/` folder in the
pbrt scenes repositories, and `data/lens` in ISET3d (its "omni" camera is the reference for
aspherics).

**L6.1 Prescription converter:** `tools/lens/prescription2pbrt.py`
- Inputs:
  - a CSV/TSV table pasted from a patent or book (radius, thickness, glass name or nd/vd,
    semi-diameter or diameter);
  - Zemax `.zmx` files (`CURV` = 1/radius, `DISZ` = thickness, `GLAS` = glass,
    `DIAM` = semi-diameter, `CONI`/`PARM` = asphere terms).
- Options: `--focal-length` (scale a normalized prescription to a target focal length; report the
  computed paraxial focal length so it can be checked), `--stop <row>`, `--flip-signs`.
- Glass lookup: a small JSON catalogue of nd, vd and Sellmeier B1–3/C1–3 for common glasses
  (Schott, Ohara, Hoya), built from vendor AGF catalogues. Unknown glasses: fall back to nd/vd
  from the table, and warn.
- Output: a classic 4-column `.dat`, so it stays compatible with upstream, plus the extended
  format from L6.2 when dispersion or asphere data exist.
- Checks: paraxial focal length, f-number at full aperture, image circle against
  `--film-diagonal`, and a rendered lens cross-section (matplotlib PNG) to catch sign errors by
  eye.

**L6.2 Dispersion (chromatic aberration).** Patch `RealisticCamera`:
- Accept an extended lens-file format, recognised by a header line `# punkray-lens 2`, so
  4-column files still load. Per element, add either Abbe `vd` (Cauchy fit from nd/vd) or
  Sellmeier coefficients.
- Evaluate the IOR **per sampled wavelength** in `TraceLensesFromFilm`. Camera rays then depend
  on wavelength: trace the hero wavelength and terminate the secondary wavelengths (pbrt's
  standard `SampledWavelengths::TerminateSecondary`), so each path carries one wavelength
  through the lens. Expect more colour noise at the same spp. That's the cost of real lateral
  and longitudinal chromatic aberration.
- Keep a 4-column file behaving exactly as before (no dispersion, no termination).
- Exit-pupil bounds: compute them over the union of a few wavelengths (for example 400, 550 and
  700 nm) so no rays are lost at the extremes.

**L6.3 Aspheric surfaces.** Extend the surface model with conic `k` and even polynomial
coefficients `A4…A16` (the standard sag equation). Intersect by Newton iteration on the sag,
starting from the spherical hit, with a bounded number of iterations; compute the normal from the
sag derivative. Use ISET3d's omni camera as the reference implementation and for test lenses.

**L6.4 Internal focusing and breathing.** Allow several thickness columns per variable gap
(`# focus <distance_m>` blocks in the extended format). Interpolate gaps between the given focus
distances instead of only moving the film. This reproduces focus breathing and correct
close-focus framing for lenses whose patents list variable-gap tables.

**L6.5 Delegate:**
- `pbrt:lensFile` (asset path) on the camera. When it's set, write `Camera "realistic"` and take
  the f-stop and focus distance from USD's `fStop`/`focusDistance`, using
  `aperturediameter = focal length / fStop`. The focal length is reported by the converter (L6.1)
  or computed in pbrt.
- Film diagonal from the USD aperture (`horizontalAperture`/`verticalAperture`, mm).
- `pbrt:apertureShape` (`circular|pentagon|star|square|gaussian`, or an image path for custom
  bokeh).
- Add these to the camera `.ds` and to Blender.
- Note: USD's `focalLength` is ignored when a lens file is used. The lens defines it. Log a
  warning if the two differ by more than 5%.

**Tests:**
- Double-Gauss lens against the classic 4-column file: unchanged image with dispersion off.
- Spot diagrams or edge-spread at the image centre and corner against Zemax/ISET3d numbers where
  available.
- Chromatic-aberration scene: black/white edges at the frame corners show colour fringing with
  dispersion on, and none with it off.
- Aspheric lens from ISET3d: matches its omni camera.
- Breathing: framing changes with focus distance as the patent's tables predict.
- CPU against HIP, per section 4.

### L7. Film simulation

Goal: final colour comes from a real stock's physics rather than a look LUT. The chain is: scene
spectrum → each emulsion layer's spectral sensitivity → characteristic curve → dye densities →
(for negatives) print stock → viewing light → observer.

**Why part of it has to be in the renderer:** a layer's exposure is the scene *spectrum*
integrated against that layer's sensitivity. It can't be recovered from an RGB render. Everything
after exposure is a per-image transform and belongs in post.

**L7.1 Stock data (`data/film/<stock>.json`):**
- Sources: manufacturer datasheets. Kodak Vision3 (5219/5207/5213/5203), 2383/2393 print, Portra,
  Ektar, Ektachrome; Fuji stills stocks; B&W (Double-X 5222, Tri-X, HP5); Aerochrome (false-colour
  infrared). Digitise the curves (WebPlotDigitizer or similar). Before digitising from scratch, see
  whether open film-simulation projects (for example agx-emulsion) already publish usable data and
  tools; check their licences.
- Per stock:
  - log spectral sensitivity per layer (convert to linear);
  - characteristic curves (density against log H) per layer, plus D-min;
  - spectral dye density of the C/M/Y dyes (and the base or mask);
  - MTF per layer;
  - RMS granularity;
  - the exposure index (EI) the data refers to.
- Store everything resampled to 5 nm, 360–830 nm (to 900+ nm for Aerochrome, using
  `Lambda_max` = 1100 from patch 37).
- A validation script plots each stock's curves next to the datasheet image for checking by eye.

**L7.2 Renderer: layer exposure** (extends patch 37's `punkraybands` sensor):
- A new sensor mode, `"string sensor" "punkrayfilm"`, with `"string punkrayfilmstock"` (JSON path).
  It loads the 3 tabulated layer sensitivities (4 for stocks with an extra layer is out of scope)
  as `PiecewiseLinearSpectrum`.
- Output is **raw layer exposure** (identity matrix, same as `punkraybands`), written as an EXR
  with channels named `film.R/G/B` (red-, green- and blue-sensitive layers).
- Wavelength sampling: importance-sample the sum of the three sensitivities, through the
  existing `PunkRaySamplesRange`/`SampleWavelengths` hook.
- Absolute exposure: H (lux·s, the datasheets' unit) = (π/4) · L · t / N² · lens transmission.
  Take `t` from the shutter, `N` from the camera's f-stop, and normalise so that 18% grey under
  the stock's EI lands on the datasheet's mid-grey log H. Keep pbrt's `iso` as an exposure trim
  in stops (`pbrt:filmExposure`). This is the step that makes the same scene look correctly
  exposed on a 500T and a 50D stock.
- **Alternative workflow, recommended for look development:** render `Film "spectral"`
  (multi-band EXR, 16–32 bands) once, then run the whole film simulation in post. That lets you
  re-shoot on any stock without re-rendering. L7.3 must accept either input: layer exposures, or
  spectral bands it integrates itself.

**L7.3 Post tool: `tools/filmsim/` (Python + numpy first; move to C++/OIIO only if too slow):**
1. **Exposure image** (from L7.2, or by integrating a spectral EXR against the stock's curves).
2. **Spatial effects at exposure level, per layer:**
   - **Halation:** light scattered back from the base into the red layer (wide, red-dominant
     glow). Strength and radius per stock; stocks without rem-jet, such as CineStill, get a
     strong setting.
   - **MTF:** per-layer blur from the datasheet MTF curve.
3. **Characteristic curve:** log H → density per layer.
4. **Grain:** density-dependent, per layer, scaled to the datasheet RMS granularity and correlated
   between layers. Seed it from the frame number, so grain moves over time but rerendering the
   same frame gives the same grain.
5. **Dye densities → spectral transmittance** of the developed film: transmittance at λ is
   10^-(sum over dyes of dye density at λ × layer density), plus D-min and the mask.
6. Depending on the stock type:
   - **Negative → print:** expose the print stock (2383) with a printer lamp spectrum × negative
     transmittance, with printer-light offsets in points (`--printer-lights R G B`). Then apply
     the print stock's characteristic curves and dye densities, project with a xenon spectrum,
     and integrate with the CIE 1931 observer.
   - **Reversal:** transmittance × viewing illuminant, then CIE.
   - **Scan path:** transmittance through scanner/Status M sensitivities, output as ADX10/Cineon
     log density for an ACES film-out style workflow.
   - **B&W:** one layer, silver density, neutral.
7. **Output:** XYZ → working/display space (ACEScg EXR, or display-referred through OCIO).
8. **Gate weave and flicker:** optional, per-frame random, off by default.

**L7.4 Viewport preview:**
- Steps 3, 5, 6 and 7 are a per-pixel function of the 3 layer exposures, so bake them into a
  3D LUT (log-encoded input). Generate OCIO views from it, for example
  `Film / Vision3 500T → 2383`, in an `punkray-film.ocio` that includes the studio config.
- Then the Houdini or Blender viewport shows the film look live from the `punkrayfilm` sensor's
  output.
- Halation, MTF and grain are spatial, so they only appear in the final post step (or in a
  Copernicus/Nuke node version later).

**L7.5 Delegate:**
- Settings: `pbrt:sensor = film`, `pbrt:filmStock` (menu built from `data/film/*.json`),
  `pbrt:filmExposure` (stops), `pbrt:filmFormat` (sets the default film diagonal, for example
  Super 35 or 35 mm full frame stills; works with L6 lens files).
- Write the stock name, EI, shutter and f-stop into the EXR metadata, so the post tool needs no
  extra arguments.

**Tests:**
- **Grey ramp:** densities match the datasheet characteristic curves at each step.
- **Macbeth chart under D55 (daylight stock) and under 3200 K (tungsten stock):** neutral greys
  after print.
- **Spectral round trip:** integrating a spectral render in post equals the in-render
  `punkrayfilm` exposure, within noise.
- **Exposure:** an 18% card at the stock's EI lands on mid-grey density.
- **Aerochrome:** foliage (patch 38 `punkrayir`) turns red, sky stays blue.
- **Speed:** a 4K post pass completes in seconds, not minutes.

---

### L8. Reference camera: Canon EOS 5D Mark II (decided 2026-11-29)

Jens chose the 5D Mark II as Punk Ray's calibration camera: cheap used, 14-bit raw, and measured
independently several times, which gives an error bar on any single measurement.

**Published curves:**
- **Built into our pbrt:** `canon_eos_5d_mkii_r/g/b` in `util/spectrum.cpp`, contributed by Wētā
  (PhysLight, Langlands and Fascione, Apache-2.0). 380–720 nm at 10 nm. Usable today as
  `Film "rgb" "string sensor" "canon_eos_5d_mkii"`.
- **EPFL IVRL (camSPECS, 56 filters, 380–1100 nm):** unmodified 5D Mark II with two lenses, and a
  hot-mirror-removed (IR-converted) 5D Mark II with no filter and with several IR filters. CSV
  downloads. Check the licence before copying them into the repo.
- **Kawakami et al. and Jiang et al.:** research ground-truth sets that include the 5D Mark II.
- **Jens's own:** the spectral rig (`~/dev/spectral_rig`) measures this camera first; see its
  PLAN.md P6.

**L8.1 Named sensors in the delegate.** `pbrt:sensor` gets pbrt's named camera sensors as menu
entries (`canon_eos_5d_mkii`, …) next to `cie1931` and `bands`. Pass the name through to
`Film "rgb" "string sensor"`. Add it to the camera `.ds` and to Blender.

**L8.2 Tabulated sensor plus raw output.**
- `"string sensor" "punkraytable"` with `"string punkraysensorfile"`, a CSV (`wavelength_nm,r,g,b`)
  in the format the spectral rig exports.
- `"bool punkrayrawsensor"` for named and tabulated sensors: skip the XYZ fit and write
  camera-native RGB, as `punkraybands` does (patch 37).
- Wavelength sampling: proportional to the sum of the three curves, through the existing
  `PunkRaySamplesRange` / `SampleWavelengths` hook.
- This is one patch serving L8, the spectral rig's exports and L7.2's film sensor.

**L8.3 Absolute exposure.** One constant per camera, k = raw DN per rendered unit at a given ISO,
shutter and f-stop. Find it from a grey card at a known luminance (the dodecahedron's 18 % grey
works) and store it in the sensor file's header. Then a render predicts raw digital numbers, not
just ratios.

**L8.4 Raw-comparison test (validation of the whole chain).**
1. Shoot a ColorChecker or the calibration dodecahedron in raw, under a light with a known
   spectrum (halogen at a measured CCT, or a measured daylight spectrum).
2. Decode with rawpy: black level subtracted, no white balance, half-size, linear.
3. Render the same scene in Punk Ray with `canon_eos_5d_mkii` (raw output), the measured chip
   spectra and the light spectrum.
4. Compare per patch and channel.

**Done when:**
- After the single exposure constant, the grey patches match within 3 % per channel and the colour
  patches within 5 %.
- Results are recorded in the validation matrix (`docs/VALIDATION.md` once it exists), including
  the comparison between Wētā's, EPFL's and the rig's curves.

Later: an IR-converted 5D Mark II (EPFL's data as a starting point) as the IR reference for the band
sensors.

### L9. Spectral rig integration (from `~/dev/spectral_rig/PLAN.md` P6, P7, T3, T4; added 2026-11-29)

The spectral rig measures camera and film sensitivities and a calibration dodecahedron's chip
reflectances. Punk Ray has to load what it exports, and render the target for its tests and for
the real-capture check. Depends on L8.2 (tabulated sensor) and L7 (film schema).

**L9.1 Rig exports in Punk Ray.**
- Camera curves: `data/results/<camera>/curves.csv` (`wavelength_nm,r,g,b`) and
  `<name>_r/g/b.spd` load through L8.2's `punkraytable` sensor (raw output, the exposure constant
  from the file header, L8.3). Delegate: `pbrt:sensor` = a rig result by path or name.
- Film stocks: the rig's layer sensitivities in the L7.1 schema, with characteristic curves from
  its step-wedge work (P7) when they exist; until then, merged with a spektrafilm-imported stock's
  curves (L7) by `tools/filmsim`.
- Check: the rig's 5D Mark II curves against pbrt's built-in (Wētā) set and EPFL's, normalised to
  the green peak, RMS per channel (the rig's P6 acceptance: within the spread between published
  sets, about 3 % of peak, 420–680 nm).

**L9.2 Measured spectral materials.** A material input `pbrt:reflectanceSpectrum` (CSV
`wavelength_nm,reflectance`, the rig's `data/target/chips/<id>.csv`) overriding base colour with a
tabulated spectrum (pbrt `PiecewiseLinear` reflectance), plus a constant primvar of the same name
for per-object chips. Without it, chips can only be approximated by RGB.

**L9.3 Synthetic target renders (test data for the rig's T3).**
`tests/target/render_target.py`: the dodecahedron from `cad/target.py` (STLs placed by
`target_layout.csv`, chips as separate meshes with their measured, or for now designed, spectra),
lit by a known environment (order-2 SH per channel, and a spectral illuminant: CIE daylight at a
given CCT or a blackbody), camera = a sensor file (5D Mark II), raw output at a known exposure.
Writes the images plus a ground-truth JSON (exposure, SH coefficients, CCT, camera pose) that
`host/specrig/target.py` must recover.
**Done when:** the rig's T3 acceptance passes on these renders: exposure within 1 %, SH
irradiance within 3 % in the directions the faces cover, CCT within 100 K.

**L9.4 CG insert for the real-capture check (the rig's T4).** Render the target with the
recovered lighting and the measured camera curves, composited next to the real one in the splat
capture (L5: splats trained on linear raw). Script the per-chip comparison.
**Done when:** grey chips within 3 %, colour chips ΔE00 < 3 (needs Jens's capture).

**Needs from Jens:** the built target and its chip measurements (T1, T2), the rig's camera curves
(P5, P6), a raw capture (T4). Until then L9.2–L9.3 run on the designed chip colours and pbrt's
built-in 5D Mark II curves.

**Scope now (Jens, 2026-11-29):** after L8, only the hardware-free parts: L9.2 and the synthetic
part of L9.3 (designed chip colours, pbrt's built-in 5D Mark II curves). L9.1, L9.4 and the
acceptance tests that need measured spectra or real captures wait for the rig and target.

### L10. Texture baking (added 2026-12-01)

Bake what a surface looks like into its UV space: beauty, diffuse or full lighting, albedo,
normals, AO, and high-to-low detail (normal/displacement from a high-res mesh onto a low one).

**Approach: a UV camera.** A new camera `punkrayuv` maps film pixels to texels of one target mesh
instead of to screen positions. Before rendering, the mesh's UV triangles are rasterized into a
texel map (texel -> surface point p, normal n, triangle id; empty texels flagged). For each
pixel sample the camera returns a ray that starts at `p + n*eps` and points along `-n` with a
`tMax` just past the surface, so the first hit is the surface itself and the integrator continues
as usual. The radiance the "camera" sees is the surface's outgoing radiance along `+n`, so every
integrator (volpath, CPU wavefront, GPU) bakes with no integrator change: only the camera and the
film's pixel layout are new. AOVs (albedo, normal, ids) come from the existing first-hit guides.
- Lighting-only bakes (diffuse, or "no view-dependent terms") need a flag that evaluates the
  BSDF's diffuse lobes only; full beauty bakes glossy as seen along `+n`.
- High-to-low: the ray starts on a cage (`p + n*cageDistance`) and may hit a different mesh (the
  high-res one, which is made camera-invisible to everything else); normal/displacement maps are
  then written from the hit's frame relative to the low mesh's tangent frame (MikkTSpace, as Blender,
  Substance, Karma and game engines expect).
- Edge padding (dilate a few texels into empty space) and UDIM tiles (one image per tile).
- Delegate: render settings `pbrt:bake:target` (mesh prim), `pbrt:bake:uvSet` (default `st`),
  `pbrt:bake:resolution`, `pbrt:bake:aovs`, `pbrt:bake:cage`; Houdini: a Render Settings tab and
  husk output; Blender: Cycles-like bake panel later.
- Check first what Karma's bake (Houdini 22 "Karma Bake" LOP/ROP) calls its settings, so Houdini
  scenes made for Karma bake the same way. Don't guess the names.

**Karma's bake, as Houdini 22 writes it** (read 2026-12-01 from `$HFS/houdini/python3.13libs/husd/karmatexturebaker.py`,
the Karma Bake LOP's script): a RenderSettings prim per UDIM tile (`primpath` with `<UDIM>`,
products' `productName` with `<UDIM>`; tiles from the bake mesh's uvs, face by face:
1001 + 10 floor(v) + floor(u)), camera `/__HoudiniTextureBakeCamera` framed on the mesh (unused
by the bake itself), and on the settings prim: `karma:global:bake_mode` (`single`: the low mesh
itself; `trace`: rays from the low mesh (or cage) onto the high meshes; `uvmatch`), `bake_low`,
`bake_high`, `bake_cage`, `bake_cagemode` (`cagetopology`, `cageuv`), `bake_uv` (primvar, default
`st`), `bake_udim`, `bake_use_lighting`, `bake_use_mikkt`, `bake_trace_bias(_opt/_attr/_tex)`,
`bake_trace_max(...)`, `bake_trace_skew_tex`, `bake_pbox_*`, per-map `bake_<oc|th|cv|cu|eg|rn>_*`
(occlusion, thickness, cavity, curvature, edge, rounded-edge normal), `disableMotionBlur`;
low/cage meshes hidden with `primvars:karma:object:rendervisibility` "". Outputs are render vars:
`Nt` (tangent-space normal), `Ds`, `Vd`, `Vdt`, `Oc`, ..., `P` (`__bake_P`), `N`, `Ng`, shader
exports (`export_base_color`, ...) and, with lighting, LPEs `C.*[LO]`, `C<RD>.*L`, `C<RD>L`,
`C<RD>.+L`. Plan: Punk Ray reads these `karma:global:bake_*` settings itself (as it reads
Karma's dielectric priority), so a Karma Bake LOP scene bakes through husk with `-R
HdPunkRayRendererPlugin`; `pbrt:bake:*` names only for what Karma lacks.

**Jens, 2026-12-01:** all bakes, in the order beauty + lighting only, then albedo / normals / AO,
then high-to-low; UDIMs from the start.

**Done when:** a lit test object baked to a texture and re-rendered with that texture as an
emission-only material matches the normal render's diffuse within noise (CPU and GPU); baked
tangent-space normals of a high-res sphere onto a low-res one match the analytic normals;
padding and UDIMs checked.

### L11. Diagnostics: live render view, EXR metadata, problem reporting (added 2026-12-01)

Today the viewport gets almost nothing: `GetRenderStats` reports renderer name, elapsed time,
device, and `percentDone` jumps from 0 to 100 at the end. pbrt's warnings end up in a log file.

**L11.1 Live render view stats.** pbrt sends progress over the session socket (pass/spp done,
total spp, samples/s, rays/s if cheap, memory host + GPU, stage: export, parse, BVH, render,
denoise); the delegate puts them in `GetRenderStats` under the keys Houdini's viewport and husk
show (check the Hydra render-stats keys Houdini 22 reads, e.g. `percentDone`, `totalClockTime`,
`peakMemory`, stage/name keys; don't guess) and Blender's `update_stats`. Time to first pixel and
per-stage times, also logged for L4 comparisons.

**L11.2 EXR metadata.** First find which code writes the final EXR in each path (husk's writer,
Blender, pbrt's own `--outfile`) and how a delegate adds metadata there (render-stats keys,
`driver:parameters:OpenEXR:*` on the product, or pbrt's `ImageMetadata`). Write: Punk Ray
version and git commit, pbrt patch count, device, integrator, spp, max depth, seed, render time
per stage, peak memory, scene file, camera matrices (world-to-camera, NDC, as pbrt already does for
its own EXRs), color space (ACEScg/linear Rec.709 chromaticities), denoise on/off, and L7/L8's
film/sensor data (stock, EI, shutter, f-stop: already planned in L7).

**L11.3 Better diagnostics.**
- Problems surfaced where the artist looks: missing textures, unsupported shader nodes or
  material fallbacks, ignored primvars, prims skipped, GPU fallback to CPU, out-of-memory
  near-misses: counted per render, listed once in the Houdini/Blender console and in the stats
  dictionary (e.g. `pbrt:warnings` with the first N), not buried in a log file.
- Diagnostic AOVs: samples per pixel taken, time per pixel (heat map), path depth reached,
  variance/noise estimate (feeds adaptive sampling later), NaN/Inf mask, ray-escape mask.
- A `punkray --diagnose` report (or a delegate setting) that dumps scene stats: primitive and
  light counts by type, texture memory, BVH build time and quality, instancing ratio.

**Done when:** in the Houdini viewport the progress bar moves with the render and the HUD shows
spp, time and memory; a husk EXR carries the metadata above (checked with `iinfo -v`); a scene
with a missing texture and an unsupported node says so in Houdini's console; the diagnostic AOVs
render on CPU and GPU (section 4 with `--aovs`).

### L12. VDB in shading: sampling volumes and points at surface hits (added 2026-12-01)

Surface (and volume) shaders read VDB data at the shading point, as Karma's VDB/volume-sample
and point-cloud lookups do: e.g. colour a surface by a fluid's temperature, wetness from a
particle sim, or attributes carried by VDB points.

**L12.1 Volume sampling.** Karma has no volume-sample node outside VEX (`volumesamplefile`, which
Hydra hands over as compiled code), so Punk Ray has its own MaterialX node, since L12.3 the
volume mode of `punkray_vdbsample` (`houdini/materialx/punkray_vdbsample.mtlx`:
`ND_punkray_vdbsample_float|vector3|color3`; inputs `mode` volume|points, `file`, `position`
(defaultgeomprop Pobject), `default`; volume: `grid` (default density / vel / Cd), `filter`
nearest|trilinear; output `out`), a Houdini VOP made from it with Houdini's `mtlx2hda.py`
(`tools/make_punkray_vops.py` -> `houdini/otls/punkray_vdbsample.hda`, "Punk Ray VDB Sample", the
other mode's parameters hidden). The delegate converts the grid with `punkray_vdb2nvdb --grid` (float/double or
Vec3s/Vec3d, as "value") and writes pbrt's `punkrayvolumesample` texture (float or spectrum;
NanoVDB SampleFromVoxels order 0/1 in index space, `default` outside the active bounds + half a
voxel). Position as for L12.2 (object-space P primvar unless an ND_position says world).
Karma can't render the node (it's Punk Ray's), so the reference is Houdini's own `hou.VDB`
lookups.

**L12.2 Point sampling (Karma Point Read).** Jens 2026-12-01: map Karma's `kma_pcread` exactly (Karma's
only point or volume lookup in its MaterialX/XPU node set), plus our own volume node (L12.1; Karma
samples volumes only in VEX, which Hydra hands over as compiled code). The USD shader is `info:id
kma_pcread` with inputs `file` (asset), `pattrib` (P), `radiusattrib` (pscale), `attrib`,
`position` (float3, usually connected to `ND_position_vector3`), `radius` (0.1), `radiusscale` (1),
`maxpoints` (10), `linearfalloff` (0), `smoothrolloff` (1), `blendmode` (0), output `result`
(vector3). Measured with Karma CPU (husk, scratchpad probes, 2026-12-01), errors within the pixel
filter (p95 <= 0.004):
- Candidates: the `maxpoints` nearest points to `position` with distance < `radius` (hard cut;
  a point outside its own falloff still takes a slot). Distances to the file's positions as they
  are: `position` is used in whatever space it comes (ND_position object space follows the prim).
- Weight: t = d / R, R = pscale x radiusscale (no radius attribute: R = `radius`, radiusscale
  ignored); s = smoothstep(t); smooth part (1 - s)^(1/r) for rolloff r <= 1, 1 - s^r for r >= 1
  (VEX smooth()'s rolloff); w = lerp(smooth, 1 - t, linearfalloff); 0 for t >= 1.
- Blend (c = the attribute, a float fills all three): 0 Average sum(w c) / sum(w) (one point: c
  inside its radius), 1 Max per channel max(w c), 2 Add sum(w c), 3 Screen 1 - prod(1 - w c),
  4 Atop: "over" in the file's point order, later points on top (r = w c + (1 - w) r).
- Missing attribute or no candidates: 0.
- Files: `.bgeo(.sc)`/`.pc` geometry points. A `.vdb` with VDB points loads as one packed prim
  (one point, no attributes): Karma returns 0, so VDB points aren't read by Karma at all.
Punk Ray: the delegate (Houdini flavor) loads the file with the HDK (`GU_Detail`; like Karma,
VDB points aren't unpacked) and writes pbrt's own point file (P, radius, attribute); pbrt texture
`punkraypointread` (float and spectrum) with a static kd-tree and a bounded k-nearest search
(k <= 64), host-device for the GPU. Position: `ND_position_vector3` (object/world), unconnected = 0
as Karma.

**Done when:** a surface coloured by the volume node from Houdini's sample cloud.vdb matches the
same lookup done in Python (hou.VDB) at the pixels; a points file's colour lookup matches a
brute-force reference and Karma; both run on CPU and GPU (section 4). Done 2026-12-01 (pbrt patch
80): `tests/shading/point_read.py` and `tests/shading/volume_sample.py` (cpu / cpu-wf / gpu).

**L12.3 VDB points (Punk Ray VDB Sample, points mode).** Jens 2026-12-02: a real point lookup
on VDB points (not rasterized to a volume), in our own node, merged with L12.1's volume node as a
mode (`punkray_volumesample` was renamed `punkray_vdbsample` before it was ever pushed). Points
mode reads a VDB points grid (`pointgrid`, empty = the first) with Karma's Point Read lookup and
parameters (`attrib`, `radiusattrib`, `radius`, `radiusscale`, `maxpoints`, `linearfalloff`,
`smoothrolloff`, `blendmode`) and `default` where no point is within the radius.
- Why: VDB points are bucketed by voxel, so the tree is the spatial index (no kd-tree build),
  and the conversion needs no HDK (`punkray_vdb2nvdb` is standalone: the Blender build can use
  it too; Point Read's .bgeo path is Houdini only).
- `punkray_vdb2nvdb --points in out grid attrib radiusattrib`: OpenVDB PointDataGrid -> NanoVDB
  point grid (pbrt's bundled NanoVDB 32.3 has `GridClass::PointData`; its `openToNanoVDB`
  converts it, decoding every codec to float32). Only P, attrib, radiusattrib and id are kept
  (groups and other attributes dropped first). Houdini writes a float[3] attribute without type
  info (e.g. Cd made in Python) as a float array with stride 3, which NanoVDB's converter would
  copy one float of: such attributes are repacked as vec3s first.
- pbrt: `PunkRayVdbPoints` (textures.h): the query's index-space box, leaf blocks (8^3) and then
  voxels skipped when their box is farther than the current k-th candidate; points are
  voxel-local offsets (index units) + the voxel coordinate, through the grid's map. The k-nearest
  heap and Karma's blend are shared with the kd-tree (`PunkRayPointHeap`, util/punkraypoints.h).
  Atop: in "id" order (else voxel order). Voxels are assumed close to cubic (the smallest side
  bounds the search).
- Tests: `tests/shading/point_sample.py` (point_read.py's 13 cases on VDB points through the
  node, plus `default` and a coarse voxel size; shared model in `tests/shading/pointlib.py`): p99
  <= 0.0018 cpu / cpu-wf / gpu. `tests/shading/point_scale.py`: the benchmark below.

  Benchmark 2026-12-02 (`point_scale.py`, Ryzen AI Max+ 395 / gfx1151, 512x512 quad through a
  unit cube of points, 16 spp, radius 3x the mean spacing, maxpoints 10; total = husk wall time
  incl. the delegate's conversion; render and peak memory from Punk Ray's log, pbrt's load and
  kd-tree build included; image means identical in every row):

  | points | device | bgeo + kd-tree: total / render s, peak MiB | VDB points (8/voxel): total / render s, peak MiB |
  |---|---|---|---|
  | 1M | cpu | 1.8 / 0.8, 164 | 1.6 / 0.6, 69 |
  | 1M | gpu | 2.4 / 1.4, 794 | 1.9 / 0.8, 765 |
  | 10M | cpu | 5.6 / 4.3, 1331 | 1.9 / 0.7, 348 |
  | 10M | gpu | 6.1 / 4.7, 1638 | 2.2 / 1.0, 1024 |
  | 50M | cpu | 21.8 / 19.0, 6554 | 3.0 / 0.9, 1638 |
  | 50M | gpu | 23.0 / 20.1, 6963 | 5.2 / 3.1, 2253 |

  Voxel size at 10M (cpu): 8 points/voxel 1.9 s, voxel = r/4 2.5 s, voxel = 4r 2.8 s: the
  default is the best of the three, and neither extreme is costly. The kd-tree path's time is
  mostly the single-threaded build and the PRPOINT1 round trip; VDB points skip both, and use
  about a quarter of the memory. The float32 decode (step 4 of the plan, keeping 16-bit P) wasn't
  needed.

### L13. Nested dielectrics (added 2026-12-01)

Glass with liquid inside, ice in a drink, bubbles: overlapping closed dielectrics need the
interface IOR to be the ratio of the two media (e.g. water/glass), and the overlap volume must
belong to one of them. Today every dielectric surface assumes air on the other side.

**Approach: priority-based nested dielectrics (Schmidt and Budge 2002, as in Arnold, Karma and
Cycles' "nested").** Each dielectric material gets an integer priority. Every path keeps a small
stack of the media it is inside (material id, priority, IOR, and the interior medium for
absorption). At a hit: if the surface's priority is lower than the stack's top, the hit is a
false interface: skip it (continue the ray, counting the transition); else the interface IOR is
eta_inside/eta_outside from the stack, and the stack is pushed/popped on transmission.
- CPU volpath: the stack lives in the path loop. CPU wavefront and GPU: a fixed-size stack (4
  entries) in the ray queues' SoA, so every queue carries it (memory and bandwidth cost: measure).
- Shadow rays have to walk the same stack rule (or treat false interfaces as transparent).
- Interior absorption (Beer-Lambert) with the stack's medium, so coloured liquid works without a
  full volume.
- Delegate: a per-material priority input (find the Karma/MaterialX name Houdini uses; don't
  guess) and `pbrt:dielectricPriority` as fallback.

**Done when:** a glass with water filling it to the glass wall (coincident or slightly overlapping
surfaces) renders without the dark/bright rim of the naive version and matches a reference built
with a single water/glass interface mesh; same on CPU wavefront and GPU (section 4).

### L14. Curves with real thickness and displacement (feasibility checked 2026-12-01)

Today: Hydra `BasisCurves` become pbrt `curve` shapes (`curves.cpp`): `ribbon` with normals,
otherwise `cylinder`, which in pbrt is a flat camera-facing ribbon whose shading normal is bent
to look round (`CurveType::Cylinder`). So curves have no real thickness (wrong silhouettes and
self-shadowing up close, no refraction through a thick tube) and no displacement. NURBS curves
aren't read (check what UsdImaging hands Hydra for `NurbsCurves`).

It is possible, two ways that complement each other:
- **A. Tessellate to tubes (thick curves, displacement).** The delegate (or pbrt at load time,
  like the dicing path) sweeps each curve into a tube mesh: N sides (6-12, or screen-space from
  the dicing rate) around a rotation-minimizing frame, width from the curve's widths, UVs (u
  around, v along the curve) and curve primvars carried over. Then it is a mesh: real thickness,
  the existing displacement (patches 39/40, scalar and vector, dicing) and deformation blur work
  unchanged, on CPU and GPU (HIPRT hardware triangles). Cost: memory, so only for curves that ask
  for it (`pbrt:curveTessellate`, automatically when the curve's material has displacement).
  Caps on open ends.
- **B. Exact round curves (thick hair without meshes).** A true swept-circle intersector
  (Reshetov's phantom ray-hair intersector, as Embree's "round curves" and Cycles use) as a new
  `CurveType::Round` for host and device. Correct silhouettes and self-shadowing for millions of
  hairs at curve memory cost. No displacement (it is analytic); bump/normal maps only.

Recommendation: A first (it gives displacement and thickness with code we already have), B when
hair/fur quality matters. Test: a tube's silhouette and self-shadowing match a modelled tube mesh;
a displaced curve matches the same displacement on the tessellated mesh in Karma.

### L15. AOVs: render vars to pbrt channels to Houdini buffers (added 2026-12-01)

Jens, 2026-12-01: general AOVs first (option 1), then L11.3b's diagnostic AOVs on top of them.

**Today:** the delegate fills only `color`, `depth`, `primId`, `instanceId` (and pbrt's alpha);
every other render var gets its clear value. husk binds render vars by their own name (`C`, `N`,
`albedo`...) and keeps the meaning in `aovSettings` (`sourceName`, `sourceType` raw/primvar/lpe,
`dataType`); `driver:parameters:aov:name` names the EXR part. A render var named `C` (Houdini's
Render Settings LOP default) is not recognised as the beauty, so **husk renders with explicit
render vars come out black** (checked 2026-12-01, every part 0).

**L15.1 Plumbing and first-hit AOVs.**
- Delegate: classify each binding by `sourceName`/`sourceType` (falling back to `aovName`):
  beauty (`C`, `Ci`, `color`, an LPE `C.*[LO]`), `depth`/`Pz`, ids, alpha (`A`, `alpha`),
  and the AOVs below. Unknown ones keep their clear value and are reported once (L11.3).
- Film: `"string punkrayaovs" [names]` on RGBFilm; requested AOVs get a packed per-pixel float
  array (no cost when none are asked for). First-hit AOVs accumulate filter-weighted means from
  the sample's `VisibleSurface`, like the denoiser guides: `P` (world position), `N` (world
  shading normal), `Ng`, `albedo`, `st`/`uv`, `Z` (camera depth, nearest). (`emission` moved
  to L15.3: it is a light-path split, not visible-surface data.) Streamed to the delegate over the display connection as named channels, like Z.
- Wavefront and GPU: the same AOVs from the visible-surface data they already store for the
  guides and ids (extended with P and uv where missing).
- husk writes them as EXR parts/layers through its own driver; the viewport can show any of them
  (Houdini's AOV menu).
- Acceptance: `tests/diagnostics/aovs.py` renders a scene with C, N, P, albedo, depth, uv render
  vars through husk and checks values against analytic ones (sphere normal and position), and
  that C equals the default-color render; section 4 gets the new AOVs (`--aovs`) for
  wavefront vs GPU.

**L15.2 Diagnostic AOVs (L11.3b).** `punkray:pathDepth` (mean bounces), `punkray:nan` (fraction
of samples with NaN/Inf radiance, dropped), `punkray:variance` (per-pixel variance of the
mean luminance, for noise maps and later adaptive sampling), `punkray:sampleCount`. CPU time
per pixel (`punkray:time`) on the CPU integrator only (no per-pixel clock in wavefront/GPU).

**L15.3 Light-path AOVs.** Radiance split by the first scattering event and light type, as
Karma/Cycles passes: `diffuse`, `specular`, `transmission`, `sss`, `volume`, `emission`,
`background`, each direct/indirect; the beauty stays their sum. Mapped from Houdini's common
LPEs (`C<RD>.*L`, `C<RS>.*L`, ...) by pattern; a general LPE engine is out of scope (check
again after L15.3). Needs the split carried per path in all three integrators: the biggest
part (wavefront/GPU queues carry one extra RGB per category).

**Questions for Jens (defaults used until answered):** (1) Which light-path AOVs matter most
(default: diffuse, specular, emission, transmission, direct/indirect for the first two)?
(2) AOVs in the live viewport too, or husk only (default: both, they share the path)?

## 5. Open questions (ask Jens when the phase is reached)

1. ~~Phase S hardware~~: answered. A borrowed Intel Arc card goes in the expansion box
   (`HWPLAN.md`; no cards yet as of 2026-11-28).
2. **H4:** should GPU become the default `pbrt:device` once H4 passes? (H4 passed 2026-11-28;
   asked in the report, default stays `cpu` until Jens decides.)
3. **H3.6:** are deformation-blurred meshes common enough in production to optimize now (one BVH
   per time segment), or is the custom-primitive version enough?
4. ~~**L10-L14 order**~~: answered 2026-12-01: L11, L13, L14 A, L10, L12 (the suggested order).
5. ~~**L10:** which bakes, UDIMs?~~ answered 2026-12-01: all, in the order beauty + lighting,
   utility maps, high-to-low; UDIMs from the start.
6. ~~**L12:** what is it for?~~ answered 2026-12-01: map Karma Point Read (kma_pcread) exactly,
   plus a Punk Ray node for VDB volume sampling (Karma has none outside VEX).
7. **L14:** is displacement on curves the main need (then A), or thick round hair/fur (then B)?

## 6. Risks

- **HIPRT on gfx1151:** confirm support in phase 0. If the newest HIPRT lacks it, build HIPRT
  from source with gfx1151 added to its targets (it compiles traversal kernels per architecture).
- **ROCm on this kernel:** gfx1151 needs a recent kernel and firmware. Breakage after a system
  update shows up as `rocminfo` failing, so check that first when HIP tests suddenly fail.
- **Float differences between CPU and GPU** (fused multiply-add, fast-math, denormals): if
  section 4 fails by small amounts across a whole image, compare with fast-math off before
  hunting for logic bugs.
- **Compile memory:** compiling pbrt as HIP uses much more memory than the CPU build. Keep within
  the systemd memory cap.
- **AMD reference drift:** their port is based on an older pbrt and HIPRT, so treat it as a guide
  and don't copy it wholesale.

---

## Progress log

| Date | Phase/step | Result | Notes |
|---|---|---|---|
| 2026-11-27 | Plan | Written | Decisions agreed with Jens: HIP first, CUDA frozen, APU managed memory, match CPU wavefront. |
| 2026-11-27 | Plan | Updated | Expansion box with borrowed AMD/Intel/NVIDIA cards (section 1b); multi-device selection added to H1/H4. |
| 2026-11-27 | Plan | Updated | Added L5, Gaussian splats (UsdVol ParticleField3DGaussianSplat, stochastic transparency). |
| 2026-11-27 | Plan | Updated | Added L6, realistic lens camera (prescription converter, dispersion, aspherics, internal focus, delegate settings). |
| 2026-11-27 | Plan | Updated | Added L7, film simulation (layer-exposure sensor, spectral-EXR workflow, negative/print/reversal post tool, OCIO viewport LUTs). |
| 2026-11-28 | Plan | Updated | pbrt patches 43-48 (surface primvars, coat textures, emission textures, instanced/moving emitters, per-instance primvars) added to section 2, the section 4 scenes, Phase W (W10-W13), the H1 audit and H3.7b. Next free patch number: 49. |
| 2026-11-28 | W1 | First run | `tests/gpu/collect_scenes.sh` collected 70 scenes (13 USD tests, 2 IR, 8 generated, 42 Typhoon material fixtures, 5 pbrt-only); `compare_backends.py` volpath vs CPU wavefront at 64 spp: **11 pass, 59 fail**. Fixtures 0.80-0.93x (USD lights, W5); instanced emitters ~1.97x (W12); glass/transmission/SSS/thin walls 0.74-0.84x; primvars (W10/W11), linking 2.5x (W4), terminator 0.966x (W14), IR mean 0.994x (W7), implicit_scene borderline noise. Results: `~/dev/pbrt_hydra/gpu_work/compare_w1/`. |
| 2026-11-28 | W5 | Fixed (local) | Interface emitters end paths, camera-hidden emitters, no distant-light disc for camera rays (`wavefront/intersect.h`, `media.cpp`, `integrator.cpp`): test_scene, motion_scene, camera_motion now pass. |
| 2026-11-28 | W | Found | **New item W18: wavefront gates scattering and shading by its loop counter, not by each ray's depth.** Crossing an interface or medium boundary re-queues a ray at the same depth but uses a loop iteration, so every boundary crossing costs a bounce (volume in an interface box at maxdepth 1: 0.036x). Also, at the last depth, media rays were dropped (`media.cpp` returned on `w.depth == maxDepth`) and boundary-crossing rays lost. Upstream pbrt behaviour, not an Punk Ray patch. |
| 2026-11-28 | W18 | Fixed (local) | Scattering and material evaluation gated by each item's depth (`surfscatter.cpp`, `media.cpp`); the loop runs while rays remain (cap maxDepth + 64); media rays at the last depth reach the environment and emitters. volume_scene: cloud 0.83x -> 1.000x at every maxdepth tried (1, 2, 5). |
| 2026-11-28 | W10-W12 | Fixed (local) | Work items carry the hit's `PunkRayPrimvarHit` (flat in `workitems.soa`), time and instanced-emitter triangle; `LightSampleContext::time` added to `pbrt.soa` (it was dropped in SOA copies) and set where wavefront builds light contexts; emitter hits use `L(..., &pv)` and `PunkRayAreaPDF` with hit data. All primvar, displacement, instanced-emitter and pbrt-only scenes pass (15/15; instanced emitters were ~1.97x). |
| 2026-11-28 | W1 | Rerun | With W5 + W18 (`build/pbrt-w`): **51 pass, 19 fail**; the material fixtures pass except subsurface (3), dispersion sweep 1.47x, soapbubble/thin-walled 0.97x. |
| 2026-11-28 | W4 | Fixed (local) | Light linking: `LightSampleContext::punkrayLinkMask` (also in `pbrt.soa`) carries the previous vertex's collections; surfaces' masks in the material work items; unlinked lights skipped for light samples, escaped rays and emitter hits; shadow rays carry the light's shadow-link bit and walk past non-member surfaces (`TraceTransmittance`). `PunkRayLit`/`PunkRayBlocks` moved to `lights.h` (shared with volpath, unchanged there). linking_scene 2.71x -> 1.000x. |
| 2026-11-28 | W15 | Fixed (local) | `PunkRayMisAverage` moved to `util/spectrum.h`, used for every r_u/r_l average in wavefront (emission, escaped rays, shadow rays, transmittance, RR). Dispersion sweep 1.47x -> 0.998x. |
| 2026-11-28 | W | Status | **Uncommitted, in `src/pbrt-v4` and `build/pbrt-dev`:** W4, W5, W10-W12, W15, W18. Still open: W14 terminator, W16 SSS walk (3 fixtures), W17 thin walls (soapbubble, thin-walled), W2/W3 AOVs, W6 pyro, W7 IR mean (0.994x), W9 delegate setting; implicit_scene is borderline noise. Next: finish those, rerun all 70, then the CPU suites before committing (patch 49) and pushing. |
| 2026-11-28 | W14 | Fixed (local) | Terminator lift in wavefront: `PunkRayTerminatorWeight` shared (`interaction.h`), the hit's lift in the material/medium work items, applied to shadow rays and BSDF-sampled reflection rays (`surfscatter.cpp`). |
| 2026-11-28 | W5 | Fixed (local) | Found while checking W14: wavefront collected escaped-ray lights by class (uniform/image/portal infinite lights), so a distant light with an angular size (patch 10, `Type()` Infinite) was never hit by rays: no sun reflections in smooth surfaces. Now by `Type() == LightType::Infinite`, as volpath. terminator_scene sun reflection 0.22x -> 1.000x (4096-spp crop); ir_scene_infrared 0.994x -> 1.000x. |
| 2026-11-28 | W1 | Harness | Fireflies clamped at 10x the reference's 99.9th percentile in all three images (section 4); scenes.txt takes `spp=N` per scene: terminator_scene 1024 (sun fireflies), implicit_scene 256 (64-spp noise floor too rough; passes at 256). |
| 2026-11-28 | W17 | Fixed (local) | Thin walls: `PunkRayLayeredMaterial::PunkRayThinWall()` (has "transmittance"); `CPUAggregate::punkrayThinWalls` routes shadow rays through `TraceTransmittance`, which passes walls with the lobe's weight (`PunkRayShadowPassThrough`, `intersect.h`); paths sampling the straight lobe keep their depth, previous vertex and r_l / pdf (material work items now carry r_l, prevIntrCtx, specularBounce); a wall at the last depth still lets the path through. soapbubble 0.968x -> 0.996x, input_thin_walled 0.975x -> 0.998x. |
| 2026-11-28 | W16 | Fixed (local) | Subsurface walk: steps counted per ray (`sssSteps` in ray, medium-sample and medium-scatter items), budget 256, no light sampling, no bounce; each step gets its own sample dimensions; loop cap maxDepth + 64 + 256. Upstream bug fixed on the way: `MediumSampleQueue::Push(RayWorkItem, tMax)` didn't set depth. Three SSS fixtures 0.88-0.97x -> pass. |
| 2026-11-28 | W6 | Fixed (local) | Pyro fire `LeIsCoefficient` in `wavefront/media.cpp`. Pyro scene frames 1-5 collected (`PYRO_SCENE`): all pass (frame 1 needs 256 spp for a stable mean). |
| 2026-11-28 | W7 | Fixed (local) | IR mean was the infinite-light list (W5 entry): ir_scene_infrared 1.000x. |
| 2026-11-28 | W2/W3 | Fixed (local) | First-hit ids: `VisibleSurface` SOA (`pbrt.soa`) lacked `punkrayPrimId`/`punkrayInstanceId` (dropped, ids -1); material items carry the ids. Wavefront's CPU display streams A, Z, primId, instanceId as volpath. Test hook: `PUNKRAY_DUMP_AOVS` writes `<image>.za.pfm` / `.ids.pfm` (`RGBFilm::WriteImage`); `compare_backends.py --aovs` checks ids exact, depth 1e-4, coverage vs noise: ids/depth exact on test, linking, curves, instance primvars; coverage on a no-dome variant 0.7442/0.7442. volume_scene depth behind the cloud differs by design (`aovdepth=off`). The GPU display path is H4.4. |
| 2026-11-28 | W9 | Done (local) | Hidden delegate setting `pbrt:integratorMode` = `volpath|wavefront` (`--wavefront`, `PbrtSession::Start` extra args). implicit_scene through Hydra: equal means, wavefront run confirmed. |
| 2026-11-28 | Plan | Updated | Phase W: added W14 (terminator, patch 26; found by W1), W15 (spectral MIS, 24), W16 (SSS walk, 23), W17 (thin walls, 27) and patch 10's camera rules in W5, from an audit of volpath's Punk Ray code. |
| 2026-11-28 | Plan | Updated | No borrowed cards yet: card-dependent work (section 1b, H3 dGPU run, H4 device tests, S4-S5, L1, L2 dGPU timings) moved to HWPLAN.md. |
| 2026-11-28 | Phase 0 | Done | Kernel 7.0.0; ROCm in /opt/rocm (core-10.1), HIP 7.16; rocminfo shows gfx1151; hipcc builds and runs a gfx1151 kernel; user in render/video. HIPRT 3.2.0 built, unit tests 24/25 + 15/15 (only CudaEnabled fails). AMD reference: branch hiprt-3.2 (newer than the planned `hip`), diff in docs/amd-hip-port.diff. |
| 2026-11-28 | W8/W13 | Confirmed | Motion (camera, transform, curved, velocity, deformation, pbrt-only 2-key and N-key emitters), displacement (image, procedural, primvar motion) and every input/coat primvar scene pass with no wavefront changes. |
| 2026-11-28 | W4 | Done | Link helpers (`PunkRayLightLinkBit`, `PunkRayShadowLinkBit`, `PunkRayLit`, `PunkRayBlocks`) are `PBRT_CPU_GPU` with `Dispatch` (named lambda), since wavefront kernels call them. Volpath unchanged (integer reads). |
| 2026-11-28 | Harness | Updated | `--aovs` (first-hit depth exact to 1e-4, ids exact, coverage against the noise floor) via `PUNKRAY_DUMP_AOVS`; per-scene `aovs=stat` (only the coverage mean) for first hits through media or thin walls: volume_scene, pbr anisotropic_vdf_volume_only, soapbubble, input_thin_walled. Both integrators overwrite the visible surface when a path passes a thin wall or interface at depth 0, so which surface a pixel reports is random there; wavefront's medium RNG (ray hash, not the stratified sampler) makes its coverage ~2x noisier (0.039 vs 0.019 RMSE between seeds) with no bias (4x4-blurred difference 0.004). collect_scenes.sh adds `curves_points_nodome` (coverage needs no dome) and `spp=256` for the pyro frames. |
| 2026-11-28 | W | **Done** | Final comparison (`gpu_work/compare_final/`, `build/pbrt-dev`, 64 spp, `--aovs`): **76 pass, 0 fail**. Volpath: bit-identical to patch 48 on test, linking, instanced lights, terminator, volume, primvars, soapbubble, thin-walled, IR, moving2 (volpath keeps its own copy of the terminator weight: the inline shared one changed FP contraction, 1 pixel in gen_primvars). Typhoon materials 34/8/0 (identical to run47), usdlux 326/328, linking 2/2/1. Live viewport in wavefront mode: image, no-dome alpha, 7/7 picks. Committed as pbrt patch 49. Next: H1. |
| 2026-11-28 | H1 | Done (local) | `build/pbrt-hip` (`-DPBRT_GPU_BACKEND=HIP`, ROCm clang++, `GPU_TARGETS=gfx1151`) builds `punkray-hip` with no warnings. **Backend layer:** `gpu/backend.h` maps `gpu*` names (69 runtime identifiers, `make_gpuExtent`, HIP spellings for `hipDeviceProp_t`/`hipDeviceAttribute*`/`hipHostMalloc`) and `GPU_CHECK` (do/while); `gpu/backend.cpp` has the calls that differ (memory advice/prefetch: no-ops on HIP; `GPUDeviceDescription`; `GPUSelfTest`). One file instead of plan's backend_hip/backend_cuda pair. `pbrt.h`: `PBRT_GPU_HIP`/`PBRT_GPU_CUDA`/`PBRT_GPU_LANG`, `PBRT_IS_GPU_CODE` also from `__HIP_DEVICE_COMPILE__`, HIP files include `hip_runtime.h`. **CMake:** files upstream compiles as CUDA get `-x hip -fgpu-rdc --offload-arch`; link `--hip-link -fgpu-rdc`, `-Xoffload-linker --whole-archive`, AMD's `-amdgpu-long-branch-factor=0`; OptiX, the GL interop window (`--interactive` exits on HIP) and imgtool's OptiX commands are CUDA-only. **Ports:** work-queue counter and `AtomicDouble` use HIP atomics; half intrinsics from `hip_fp16.h`; HIP has no directed rounding: `Add/Mul/Div/Sqrt/FMARound{Up,Down}` use the CPU's `NextFloatUp/Down` (conservative, same as CPU wavefront; AMD's port used round-to-nearest); `[[noreturn]]` before `__host__ __device__`, device `LogFatal` traps with `__builtin_trap`; 30 definitions given the `PBRT_CPU_GPU` their declarations had (clang is strict, nvcc wasn't); NanoVDB headers wrapped in `#pragma clang force_cuda_host_device` (submodule untouched); device symbols set with MemcpyToSymbol must be `__device__` in both passes (clang registers them in the host pass): the colour-space pointers are `PBRT_GPU` now. **H1.6:** Punk Ray albedo tables in one struct, copied to managed memory on GPU runs (`punkrayTablesGPU`); patch 47's `PunkRayMeshEmitter`/`PunkRayLightXform` use `pstd::vector` in the scene allocator; patch 8's IES image is held by pointer in the scene allocator (copies of `pstd::vector`/`Image` take the default allocator = host memory). **H1.7:** HIP texture objects (see the H2 row: mipmapped arrays work; anisotropy and sRGB on float texels don't). **H1.9:** `punkray-hip --gpu` loads scenes (managed memory, textures, symbols) and exits with "the HIP backend has no ray-tracing aggregate yet". Prints `GPU 0: AMD Radeon 8060S Graphics (gfx1151, 20 CUs, 110592 MB), HIP`. **Test:** `pbrt_test --test-filter GPUBackend*`: fill kernel 1M items exact, int/float/double atomics exact. Lesson: a kernel lambda must capture the same in both passes (a device-only body under `#ifdef PBRT_IS_GPU_CODE` left the host closure empty: aperture violation); no pbrt lambda does that (checked). CPU: `build/pbrt` volpath bit-identical to patch 48 (11 scenes incl. IES), CPU wavefront bit-identical to Phase W. **For H2:** structs copied with `pstd::vector`/`Image` members fall back to host memory (patch 47's per-instance `DiffuseAreaLight` copies carry the image of textured area lights); check device reads of Punk Ray data when shading runs. |
| 2026-11-28 | H2 | **Done** (local) | `punkray-hip --gpu-hybrid` (also `--gpu`): all wavefront kernels on gfx1151, rays traced by `CPUAggregate`, `GPUWait()` around its four calls (`HybridSync`). **Section 4, CPU wavefront vs hybrid, 64 spp, `--aovs`: 76 pass / 0 fail** (`gpu_work/compare_h2`, `compare_h2b.log`). Fixed on the way: (1) `BasicScene::CreateAggregate` made shapes, meshes and primvar arrays with a host `Allocator()` (OptiX makes its own copies upstream): managed memory on GPU runs (5 primvar scenes faulted). (2) GPU image textures ignored `encoding` and patch 36's `colorspace` (8-bit linear images decoded as sRGB: textured 0.905x): read with the encoding, non-sRGB 8-bit decoded to half on the CPU, `colorspace` override, cache key filename + encoding. (3) Displacement evaluates its texture on the CPU at load: GPU runs give shapes CPU versions of the image textures they displace by (`NamedTextures::ShapeFloatTextures`). (4) HIP refuses `maxAnisotropy` and sRGB on half/float texels (probed: `hipCreateTextureObject`); mipmapped arrays, MIP clamps and MIP filtering work, so HIP keeps MIP levels (H1's level-0 fallback removed). (5) ROCm miscompile of `DiffuseTransmissionBxDF::f` (select between member addresses, fault at 0): AMD's by-value blend (d8dde6e), HIP device pass only. Harness: `hybrid` backend, `--aov-tol` (0.002) and `--depth-tol` (1e-3) for CPU vs GPU (ulp-different camera rays at silhouettes; curves intersect iteratively, median 1.5e-4), `feature_opacity` `aovs=stat` (stochastic alpha hashed from ray bits). Not covered by hybrid: image-textured alpha or thin walls evaluated by the CPU aggregate (GPU texture objects can't be read on the CPU; none in the scene set) — H3 tests alpha on the GPU. **H2.3 baseline** (`--stats`, 256 spp): test_scene GPU kernels 7.6 s of 38.2 s wall (rest CPU rays + sync; CPU wavefront 57.9 s, volpath 14.3 s), top kernel PunkRayLayeredMaterial eval 48%; open_pbr glass 5.4 s, Diffuse eval 23%, medium sampling 21%, HG sampling 20%. CPU volpath bit-identical to patch 48. |
| 2026-11-28 | H3 | Plan | H3 split in two steps (the plan's decision, vendor ray tracing behind `WavefrontAggregate`, stands): **H3a** traverses pbrt's own BVH and primitives in kernels (`--gpu` on HIP): exact CPU parity for every Punk Ray hit feature (motion, instancing, curves, linking, primvars, instance emitters) at once; **H3b** replaces the traversal with HIPRT for speed, keeping the device primitive code for what HIPRT can't do natively (deforming meshes). HIPRT bitcode linking proven: `hiprt_amd_lib.bc` compiled for gfx1151 from `hiprt/impl/hiprt_kernels_bitcode.h` (3 s) and device-linked into a `-fgpu-rdc` executable traces against BVHs built by `libhiprt0300264.so` (needs `HIPRT_PATH` = HIPRT tree for its runtime-compiled build kernels; HIPRT 3.2.0's `BAKE_KERNEL` misses `hiprt_types.h`; first build 22 s, cached after). |
| 2026-11-28 | H3a | **Done** (pbrt patch 51) | Device-callable `Primitive` dispatch and all primitive/BVH `Intersect`/`IntersectP` (kd-tree: device stub), `Curve` intersection (recursive) too; `BVHAggregate` nodes + primitive array, `MotionPrimitive` keys, and every primitive/BVH object (`GPUVisibleNew`) in managed memory on GPU runs (`GPUVisibleAllocator`; CPU runs keep `new`). `CPUAggregate`'s four entry points launch kernels on GPU runs (`PunkRayForQueued`). First full-GPU render: test_scene mean equal to hybrid's exactly. CPU volpath bit-identical to patch 48. |
| 2026-11-28 | H3a | Result | **Section 4, CPU wavefront vs `punkray-hip --gpu`, 64 spp, `--aovs`: 76 pass / 0 fail** (`gpu_work/compare_h3`), so H3's acceptance (incl. motion, instancing, curves, SSS, media) is met on gfx1151. Times (harness, wall): test_scene 5.3 s (CPU wavefront 16.3), volume 9.2 (33.4), 100 instanced lights 2.6 (8.1), curves 2.3 (11.4), terminator 1024 spp 56.9 (244.5); open_pbr glass 9.6 vs 3.7 (slower: to look at in H3b/H5). Next, H3b: HIPRT traversal. |
| 2026-11-28 | H3b | **Done** (pbrt patch 52) | HIPRT traversal: `PBRT_HIPRT_PATH` (default `../hiprt`) compiles HIPRT's device library for `GPU_TARGETS` and device-links it into `punkray-hip` (bitcode linking, no separate module, one set of device globals); `libhiprt` builds the BVHs (pbrt sets `HIPRT_PATH` to the HIPRT tree for its run-time compiled build kernels; cache `PUNKRAY_HIPRT_CACHE`, default `~/.cache/punkray/hiprt`; first build of a builder ~10 s, cached after). GPU runs build an AABB-list geometry over the root BVH's primitives (`gpu/hiprt.h/.cpp`); the leaf test is the primitive's own `Intersect`, so hits are pbrt's: image identical to pbrt's BVH on the GPU at every pixel; `PUNKRAY_HIPRT=0` keeps pbrt's BVH. **76/76 vs CPU wavefront** (`compare_h3b`). Trace kernels 1.1-1.7x faster (displacement 8.2 -> 4.9 s, volume 6.0 -> 4.5, terminator 1.8 -> 1.5, instanced lights 0.97 -> 0.91: prototypes still pbrt BVHs). H3.8: `--bvh-quality fast|balanced|quality` (1.27M leaves: 0.023 / 0.025 / 0.26 s, trace times within noise; default quality, delegate passes fast for the viewport in H4). **Deferred to H5 (needs measuring against the tolerance):** native HIPRT triangles (hardware triangle test differs from pbrt's watertight one), prototype-level HIPRT geometries and HIPRT instancing/motion (H3.1-H3.6 as written), filters. |
| 2026-11-28 | H4 | Done (local, pbrt patch 53) | **H4.1/H4.2:** `pbrt:device` cpu\|gpu (default cpu; open question 2) runs `punkray-hip --gpu --bvh-quality fast` from next to `pbrt` (wavefront: `pbrt:integrator` doesn't apply; Blender greys it out); without `punkray-hip` or `/dev/kfd` it warns once and renders on the CPU; `PUNKRAY_DEVICE` overrides (tests: Houdini's viewport sends every setting). Houdini `.ds` (viewport + Render Settings, regenerated) and Blender panel. **H4.1b:** `pbrt:gpuDevice` (-1 automatic) -> `--gpu-device`; pbrt's automatic choice prefers a discrete GPU (only the iGPU here: device 0), worker threads use the same device; render stat `pbrt:device` = "gpu (GPU 0: AMD Radeon 8060S Graphics (gfx1151, ...))". **H4.3:** time to first pixel (1 spp): 1.3-2.1 s GPU vs 0.8-1.3 s CPU (test, displacement, glass). Found on the way: `GPUVisibleNew` made one `hipMallocManaged` per primitive (9.7 s start-up for 1.27M): per-thread monotonic buffers now (BVH nodes, alignas(32), stay on the page-aligned resource). The remaining ~0.5-1 s is HIP start-up; a persistent process is L4. **H4.4:** HIP uses the CPU display path (APU: the film is readable while kernels run), streaming RGB, A, Z, primId, instanceId; the CUDA copy thread stays CUDA-only. **H4.5:** live viewport on the GPU (`PUNKRAY_DEVICE=gpu`, `GPU 0` in every pbrt log): image with depth compositing, no-dome alpha (30% transparent, as CPU), 7/7 picks, live COP edits restart pbrt on the GPU (`vp_cop.py`). Blender 5.3 (`/opt/blender-5.3.0-linux-x64`; the 5.3 alphas in ~/opt lack the USD typeinfo the plugin needs): `tests/blender_test.py` with device gpu equals CPU (mean 61.18 both, max 2/255). Delegate GPU render of implicit_scene equals CPU wavefront (mean 0.97038). Comparison after these pbrt changes: see next row. **H4.6:** README, BUILD_NOTES (GPU build section), `scripts/build.sh` `GPU=1` (HIPRT 3.2.0 `0629d08` + punkray-hip; syntax-checked, not run from a clean clone), rez PATH, `punkray-hip` linked next to `pbrt` in both installs. |
| 2026-11-28 | H4 | Check | Comparison after the H4 pbrt changes (pooling, display path, device choice): 76/76 (`compare_h4`). CPU volpath bit-identical to patch 48. |
| 2026-11-29 | H5 | Done (local, pbrt patch 54) | Profile (`--stats` kernel times; `rocprofv3` is installed, not needed so far): tracing took 58-69% of GPU kernel time (closest + transmittance shadow walks), `punkraylayered` shading 21% (test_scene). (1) **Hardware HIPRT triangles** for static, alpha-free top-level triangles (H3.1 as planned): the hardware picks the closest candidate, pbrt's `Intersect` on it makes the hit; when pbrt's watertight test rejects the candidate (ray along a shared edge) the ray falls back to pbrt's BVH on the GPU (without it 38 fixtures lost coverage at edges); shadow any-hits are confirmed the same way. Trace 2x faster on triangle scenes (glass 2.5 -> 1.2 s, displacement 3.8 -> 1.9 s); `PUNKRAY_HIPRT_TRIANGLES=0` turns it off. (2) **Launch bound** 256 (`PBRT_HIP_LAUNCH_BOUND`, `__launch_bounds__` + block size cap): at 1024 every big kernel sat at 192 VGPRs with 100-960 spilled and 7-12 KB scratch per lane (`-Rpass-analysis=kernel-resource-usage` at the device link); 256 cuts kernel time 10-22% (test 8.4 -> 6.6 s, volume 12.6 -> 10.6 s), 128 no better. (3) **Batch** 2M work items per pass on HIP (1080p in one pass: 6-9% faster than 1M; 4M same); `PUNKRAY_WAVEFRONT_BATCH` overrides. (4) HIPRT's BVH build runs from the kernel cache directory: Orochi hard-codes `./cache/` and wrote into the user's working directory. Not done: material sorting in the shading queues (each material already has its own kernel; no divergence measurement yet), splitting `punkraylayered`. Section 4: 76/76 (`compare_h5b.log`). |
| 2026-11-29 | H5 | Times | 256 spp wall, volpath / CPU wavefront / GPU: test 14.1 / 57.8 / 14.7 s, volume 15.2 / 121.7 / 22.1, curves 5.6 / 45.6 / 7.4, displacement 15.7 / 51.4 / 15.0, 100 instanced lights 7.0 / 30.6 / 7.2, glass 3.1 / 12.4 / 9.7, subsurface 7.4 / 85.4 / 115.0, pyro 4.3 / 8.7 / 6.7 (also in BUILD_NOTES). The iGPU about ties the 16-core CPU's volpath. **Next performance items:** subsurface (the W16 walk keeps few rays alive for ~320 passes; each pass launches every stage kernel: skip empty stages on the host, or run the walk to completion in one kernel), glass/deep specular paths, material sorting, splitting `punkraylayered`. |
| 2026-11-29 | H6 | **Done** | `tests/gpu/run_all.sh`: builds `build/pbrt` and `build/pbrt-hip` (-j8, 64G cap), runs the GPU self-test, collects scenes if `gpu_work/scenes.txt` is missing, then volpath vs CPU wavefront and CPU wavefront vs `punkray-hip --gpu` into one directory (the wavefront renders are shared); report.txt, exit 0 on pass. First full run: self-test exact, **76/76 and 76/76** (`gpu_work/run_20261129-0047`). Self-hosted GitHub runner not set up (needs Jens's go-ahead). |
| 2026-11-29 | Plan | Updated | Added L8, reference camera Canon EOS 5D Mark II (named/tabulated sensors, raw output, exposure constant, raw-comparison test). |
| 2026-11-29 | S1 | Done | DPC++ v7.2.0 built from source (`src/dpcpp-src` -> `build/dpcpp/install`, user-level) with the native CPU, HIP, Level Zero and OpenCL adapters; `sycl-ls` with `ONEAPI_DEVICE_SELECTOR=native_cpu:cpu` shows `SYCL Native CPU`. Embree 4.5.0 SYCL release (sha256-checked tarball in `src/dl-embree`) unpacked in `src/embree-sycl`; not linked yet (its GPU path needs an Intel card: S4, HWPLAN.md B). |
| 2026-11-29 | S2 | Done (local) | `-DPBRT_GPU_BACKEND=SYCL` (`PBRT_SYCL_TARGETS`, default `native_cpu`; `PBRT_SYCL_OPTIONS`), all of pbrt_lib compiled with `-fsycl`. Backend layer (`gpu/backend.{h,cpp}`, `gpu/sycl_compat.h`): one in-order queue, USM shared allocations for managed memory, `GPUParallelFor` as `parallel_for` with the device's work-group size (`PBRT_SYCL_WORK_GROUP`), atomics through `sycl::atomic_ref`, sub-group size from the device. Device globals: `PBRT_GPU_GLOBAL(_DEF)` / `PBRT_GPU_CONSTANT(_DEF)` (`__device__`/`__constant__` on CUDA/HIP, image-scope `device_global` on SYCL); colour spaces, spectra, options, log level, mesh lists use them. **Check:** `build/pbrt-sycl` on the SYCL CPU device: `GPUBackend.SelfTest` (fill 1M exact, int/float/double atomics exact) and the MIPMap/Image tests (25) pass. **Not done (S2b):** wavefront kernels under SYCL: SYCL forbids recursion in device code (nested textures through `Dispatch`, curve intersection, `ErfInv`, motion bounds), so SYCL builds compile the backend's kernels only and `--gpu` exits with a message; it can't render before S4's Embree aggregate anyway. **Incident:** a `build/pbrt-sycl-amd` test (`PBRT_SYCL_TARGETS=amd_gpu_gfx1151`, beyond this plan) hung the iGPU at 09:45 (gfx ring timeout, MES reset failed, two mode-2 resets) and took the desktop with it: SYCL runs stay on the CPU device here. Found by section 4: an S2 change made `punkrayTablesGPU` a `const void *` device global; HIP then reported "invalid device symbol" (48/76 GPU renders failed): CUDA/HIP keep the typed pointer, SYCL the `void *`. |
| 2026-11-29 | S3 | Done (local) | GPU runs filter image textures in software: `imagemap` creates the CPU `SpectrumImageTexture`/`FloatImageTexture` (pbrt's `MIPMap`, pyramid in the scene allocator = managed memory) on every backend; `MIPMap::Filter`/`Bilerp`/`EWA`/`Texel` are `PBRT_CPU_GPU`, `mipmap.cpp` is GPU-compiled. `PUNKRAY_GPU_TEXTURES=hardware` brings back CUDA/HIP texture objects; SYCL has none. **Section 4** (`gpu_work/run_s3`, 64 spp, `--aovs`): volpath vs CPU wavefront **76/76**, CPU wavefront vs `punkray-hip --gpu` **76/76**, no GPU faults. |
| 2026-11-29 | L2 | Skipped for now | Jens away: L2 needs its design written here and his OK before code; left for later. |
| 2026-11-29 | L3 | Done (local, pbrt patch 56) | **OIDN:** 2.5.1 prebuilt (Apache-2.0, sha256 from the GitHub release) in `src/oidn-2.5.1.x86_64.linux`; its HIP device lists the 8060S (gfx1151 supported), CPU device too. **Guides:** `RGBFilm` `"bool punkraydenoiseaux"`: weighted mean first-hit albedo (as GBufferFilm: `rho` at fixed points, film color space, clamped to [0,1]) and camera-space shading normal per pixel (escaped camera rays: clamped background color, normal 0), in the film's allocator (managed memory on GPU runs); `PUNKRAY_DUMP_AOVS` writes `.albedo.pfm`/`.normal.pfm`. Beauty bit-identical with the guides on. test_scene: volpath = CPU wavefront exactly; GPU 1 pixel off (silhouette ulps, as depth). Textured albedo differs slightly between volpath and wavefront (subdiv_scene: 0.45% of pixels, median 0.006: first-hit texture filter widths), within the noise floor (0.15x). **Denoise:** `"bool punkraydenoise"`: `RGBFilm::WriteImage` runs OIDN's RT filter (HDR, albedo + normal) through device buffers, so the file and the final display update (`GetDisplayRGB`) are denoised; `PUNKRAY_OIDN_DEVICE=cpu|hip|default` (CPU fallback); pbrt builds without OIDN warn and keep the noisy image (`PBRT_OIDN_PATH`). test_scene 4 spp vs 1024 spp volpath: relative MSE 0.204 -> 0.0052 (39x), 16 spp 0.042 -> 0.0017 (25x), means within 0.1-0.2%; same on `punkray-hip --gpu` with OIDN on HIP (0.018 s for 640x400) or CPU (0.040 s). Limit: refraction through glass is blurred (guides from the glass surface; next: guides from the first non-specular hit). **Delegate:** `pbrt:denoise` (default off; .ds files regenerated, Blender panel), checked through hython (film flag, 4.9x less pixel noise) and Blender (`blender_test.py` with denoise). **Harness:** `compare_backends.py --guides` (renders `<scene>.guides.pbrt` copies with the guides on; equal pixels or RMSE within 1.25x the floor), used by `run_all.sh`. `scripts/build.sh` downloads OIDN (`OIDN=0` skips). Not done: progressive denoising of viewport updates. **Open item:** behind thin walls the guides differ between volpath and CPU wavefront (soapbubble, input_thin_walled: guide means 2-5% apart, 4x4-blurred difference ~7x the floor), though depth, ids and coverage distributions agree and both integrators write the visible surface at depth 0 and restore depth 0 after a pass-through; cause not found. These are `aovs=stat` scenes, so their guides are reported, not checked, like their depth and ids. |
| 2026-11-29 | L4 | Skipped for now | Needs its design here and Jens's OK before code (like L2). |
| 2026-11-29 | L5 | Done (pbrt patch 57) | **pbrt:** shape `punkraygaussians` (binary file from the delegate: positions, xyzw quaternions, scales = standard deviations, opacities, SH degree 0-3 as UsdVol, DC first; semantics from OpenUSD's py3dgsPlyToUsd.py and hdParticleField). One BVH primitive per splat (3-sigma ellipsoid bounds, render-space whitening matrix, so non-uniform transforms work). A ray meets splat i at the peak response t* with q = min squared Mahalanobis distance; alpha = min(0.99, opacity exp(-q/2)), cut at q > 9 and alpha < 1/255 (3DGS); accepted with probability alpha via HashFloat(ray.o, ray.d, i): the nearest accepted splat is 3DGS front-to-back blending in expectation; shadow rays get prod(1 - alpha). Hits: `SurfaceInteraction::punkraySplatCS/RGB` (SH of the view direction in the capture's frame + 0.5, clamp [0,1], sRGB decode, Bradford sRGB -> working space, / photometric of the illuminant as area lights, x `float scale`); volpath adds beta Le / r_u and ends the path; wavefront/HIP do the same in `CPUAggregate::IntersectClosest` (pixel state pointer set by the integrator), not inside media (falls back to a plain surface). Scenes with only splats need no lights. **Checks:** single splat centre 0.2116 vs 0.2119, profile within 2% to 3 sigma, nothing beyond; red-over-green blend 0.6%; degree-1 SH direction exact (x 0.99 cap); shadow transmittance 0.745/0.498/0.0088 vs 0.75/0.5/0.01 (black splat; a bright one also lights the floor, as it should); wavefront = volpath, GPU within 0.05%. **Delegate:** `HdPunkRayParticleField` (splats.cpp, Hydra prim type particleField, float or half arrays, missing orientations/scales/opacities/SH default to identity/1/1/grey), `pbrt:splatIntensity` (.ds). `tests/splats/make_splat_scene.py` (20k degree-1 splats, ground, mirror sphere, sun; `--splats-only`): renders through hython; vs OpenUSD's hdParticleField (`/usr/local` usdrecord, colour correction off) on the splats-only scene: same silhouette, display values 0.02 apart inside it (pbrt a little brighter; screen-space vs exact ray-Gaussian peak on very flat discs). 1M degree-3 splats: CPU load+BVH+512x512x16spp 1.1 s, 530 MB; GPU 2.1 s. **Section 4** (78 scenes, + gen_splat_scene/gen_splats_only as `aovs=stat`: acceptance hashed from ray bits, ulp-different GPU camera rays pick other splats in ~1% of pixels, as feature_opacity): 78/78 and 78/78 (`gpu_work/run_l5`); Typhoon materials 34/8/0 identical to run57, usdlux 326/328, linking 2/2/1. **Open:** an intermittent host-side crash in `CUDATrackedMemoryResource::do_deallocate` (erase of a pointer it didn't track) hit mat_open_pbr--glass twice within 20 s during the run (once with a second GPU process running), then not in ~80 runs (30 serial, 40 as concurrent pairs); now a LOG_FATAL with the pointer and a stack trace. Not done: a trained capture (needs a CC licensed .ply; none local), splats in wavefront media, visibility/casts-shadows primvars. |
| 2026-11-29 | L6 | Done (pbrt patch 58) | **L6.1** `tools/lens/prescription2pbrt.py` (CSV/TSV with radius/thickness/glass or nd,vd/diameter or sd/k/A4..A16, or Zemax .zmx: CURV, DISZ, GLAS, DIAM, CONI, EVENASPH PARM 2-8, STOP; `--focal-length` scaling, `--stop`, `--flip-signs`, `--film-diagonal`, `--plot`): writes 4-column `.dat` (flat surfaces as R = 1e6 mm, since pbrt reads 0 as the stop) + `.ext.dat`; prints paraxial EFL/BFD, f-number, real-ray image circle. dgauss 50 mm round trip: rows identical, EFL 50.358 mm = pbrt's, f/2.03. `tools/lens/glass.json`: 756 SCHOTT/OHARA/HOYA glasses (378 Sellmeier, the polynomial-formula rest nd/vd only; N-BK7 1.5168/64.17, N-SF11 1.78472/25.68, S-LAH58 1.88300/40.77) from the refractiveindex.info database (CC0, pinned commit; numbers from the makers' Zemax catalogues) via `build_glass_catalog.py`. pbrt-v4-scenes lenses: no licence, downloaded to `src/dl-lenses` (pinned, sha256), not committed. **L6.2** `vd=`/`sellmeier=` per element; `GenerateRay` terminates secondary wavelengths and traces the hero one; exit pupils over 400/550/700 nm; focus at nd. N-SF11 singlet (spectral film, 6 um pixels): edges at 456/531/643 nm 22 px (130 um) apart at the corner (independent chief-ray trace: ~170 um at 14 mm field), none without dispersion. **L6.3** `k=`, `a=A4..A16` (per mm, scaled to m), Newton on the sag from the spherical hit (double): plano-convex f 50 mm spot RMS 118 um sphere -> 6.3 um hyperboloid (k = -n^2) -> 5.9 um as sphere + series A4..A16; k = 0 path bit-identical to the sphere. **L6.4** `# focus <m|inf> row=gap` lines, interpolated in 1/distance, then pbrt's thick-lens film focus: identical to the plain lens at the table's far entry; breathing at 1.5 m (checker half-period 24.4 -> 31.3 px with a synthetic table). **L6.5** camera `pbrt:lensFile` -> `Camera "realistic"` with focus distance, `punkrayfstop` (stop from a paraxial y-nu trace: f/4 on dgauss -> 8.679 mm, converter confirms f/4.000; image = explicit diameter), `punkrayfocallength` (warns past 5%), `punkraynormalizeexposure` (centre 0.99/1.00 of a pinhole at f/2/f/8; vignetting kept), film diagonal from the horizontal aperture, `pbrt:apertureShape`; Camera LOP .ds. Blender: no (its Hydra export drops camera attributes). 4-column files: same images to float rounding (1% of pixels, < 2e-4; bit-identity not kept: FMA contraction moves with any code change there; tried verbatim copies and a templated tracer). **Section 4** 79/79 + 79/79 (`gen_lens_singlet`: tests/lens/test_singlet.csv, our own aspheric N-SF11 singlet, f/4 pentagon); Typhoon materials 34/8/0 identical to run58, usdlux 326/328, linking 2/2/1. **Not done:** ISET3d omni and Zemax spot-diagram references (downloads/licences), focus tables in the converter, viewport framing (screen window) with a real lens, scene units other than meters. |
| 2026-11-29 | L7 | Done (pbrt patch 59) | **L7.2** sensor `punkrayfilm` (`punkrayfilmsensitivity` [lambda r g b], `punkrayfilmilluminant` CCT: neutral under the stock's light reads its luminance; raw layers out): 3200 K at 1 nit reads 1.000/1.000/1.001 on a tungsten stock, daylight 0.64/1.10/2.32. **L7.3** `tools/filmsim/filmsim.py`: halation, MTF, curves, grain (frame-seeded), 64^3 density LUT (dyes -> transmittance -> printing -> projection / viewing -> CIE 1931 from pbrt's tables -> ACEScg); `--spectral` integrates a pbrt spectral EXR (round trip vs in-render: 0.2% mean). 4K in 6-11 s. **L7.4** `make_ocio.py`: OCIO v2 config + .cube per look; validates (OCIO 2.5); view = filmsim without spatial effects within 0.0007. **L7.5** delegate camera `pbrt:sensor film`, `pbrt:filmStock` (JSON via pxr/base/js; name lookup in $PUNKRAY_FILM_DIR and data/film next to the plugin), `pbrt:filmExposure` (+1 stop = 2.000x); .ds. **L7.1 data:** synthetic stocks in data/film (schema in data/film/README.md); real stocks from spektrafilm (code GPL-3.0, profiles CC BY-SA 4.0) via `import_spektrafilm.py` into a directory outside the repo (Jens: local download only, never shipped). Printing as spektrafilm's colour enlarger (TH-KG3 lamp from its KG3 data, analytic dichroic filters, geometric-mean normalization), M/Y solved for a neutral mid grey, plus an assumed printer UV edge at 410 nm (without it the print's violet/UV sensitivity halves the blue printing contrast). Vision3 50D/250D/200T/500T -> 2383 greys: mid < 0.2% chroma, -1..+3 stops <= 6.7%, -2/-3 stops 12-21% (deep shadows; spektrafilm's coupler model not reimplemented). `test_filmsim.py` (synthetic always; real stocks with PUNKRAY_FILM_DIR). **Section 4** 80/80 + 80/80 (`gen_film_scene`; its first collection had a 0.89 m thin-lens aperture, USD focalLength 50 = 5 m in a meters scene, and failed on first-hit depth only: recollected without DoF); Typhoon materials 34/8/0 identical to run59, usdlux 326/328, linking 2/2/1. **Not done:** MTF/grain/halation from data, EXR metadata from the delegate, wavelength importance sampling (L8.2), scan path, B&W/Aerochrome, gate weave. |
| 2026-11-29 | L8 | Done (pbrt patch 60), L8.4 waits for Jens's shoot | **L8.1** camera `pbrt:sensor` = pbrt's 17 named sensors (canon_eos_5d_mkii, nikon_d850, sony_ilce_7m3, ...); `pbrt:rawSensor`. **L8.2** `"string sensor" "punkraytable"` + `punkraysensorfile` (CSV wavelength_nm,r,g,b), `"bool punkrayrawsensor"` (named: off by default, table: on); raw/band/film sensors sample wavelengths from a tabulated pdf (`SampledWavelengths::PunkRaySampleTabulated`): channel curves each normalized to unit area, summed, 90% + 10% uniform (Vision3 500T: per-sample std -15..25% in every layer vs uniform; a plain sum gave red +44%). Delegate `pbrt:sensor table` + `pbrt:sensorFile`. **L8.3** `# exposure_k:` header multiplies the output (2 -> 2.000x). Checks: table CSV of the built-in 5D Mark II = named raw within 0.02% (hython 0.04%); film sensor unbiased (0.9996/0.9998/1.0001). **L8.4 tool** `tools/camera/compare_raw.py`: ColorChecker (BabelColor spectra read from pbrt's film.cpp at run time) rendered raw vs the curves' prediction: one k, greys 0.01%, colours 0.09% (3200 K and 5500 K); `--raw` + rawpy for the real shot. Section 4: `gen_film_scene` now `spp=256` (its small emitters made the seed-0/1 floor 10% low: wavefront/GPU 1.26x on G with statistics identical to volpath across 4 seeds); 80/80 + 80/80; Typhoon materials 34/8/0 identical to run61, usdlux 326/328, linking 2/2/1. A stray `PBRT_CPU_GPU` in spectrum.h broke only the HIP build on the first run (fixed). |
| 2026-11-29 | L9 | Hardware-free parts done (no pbrt patch) | **L9.2** `pbrt:reflectanceSpectrum` shader input / constant primvar (`pbrt_reflectanceSpectrum`) -> `"spectrum reflectance"` from a CSV (hython: red step renders (1.10, 0.30, 0.04), flat 0.3 neutral within 0.2%). **L9.3** `tests/target/render_target.py`: the rig's dodecahedron (target.py face frames, 55 chips from target_layout.csv), flat greys, RGB colours, D50/D65 or blackbody sky + sun, raw 5D Mark II views and truth.json (poses, exposure, lighting incl. SH and per-face irradiance, chip centres/normals); no ArUco stickers yet. Waiting for the rig: L9.1, L9.4, T3/T4 acceptance with measured data. |
| 2026-11-29 | L6.5 | USD lens units | Jens: follow the USD spec. Real-lens path now reads focal length and apertures as tenths of a scene unit (x1000 mm in the meters scene it needs), as the thin lens already did. Test scenes author 0.5 / 0.36 / 0.24 for 50 mm on 36 x 24 mm; the film scene has its depth of field back (lens radius 8.9 mm at f/2.8). Section 4 80/80 + 80/80 (gen_lens_singlet, gen_film_scene recollected); Typhoon materials 34/8/0 identical to run62, usdlux 326/328, linking 2/2/1. |
| 2026-11-29 | L2 | B probe: works (iGPU) | Jens: start with A + the B probe, C parked. `tests/gpu/probe_vmm.cpp`: `hipMemAddressReserve` + `hipMemCreate/Map/SetAccess` (granularity 4 KiB), host `mmap(MAP_FIXED)` over the same range, a pointer-linked list built on the host, staged and copied with one `hipMemcpyHtoD` to the same address: the kernel walks it (100 nodes, sum 5050), host and device copies stay separate. So B (one arena at one address on both sides, uploaded in one copy, no pointer rewriting) is the implementation path, A the fallback. On this APU the 'device' memory is still system RAM: the address mechanics are proven here, the PCIe benefit needs a dGPU (HWPLAN A.5). Open: Jens's questions 2 (default by device type) and 3 (scenes larger than VRAM). |
| 2026-11-29 | L2 | Done (iGPU; dGPU timings in HWPLAN A.5) | Option B in pbrt patch 61: \`--gpu-memory managed\|device\|host\|auto\` (auto: device on discrete GPUs). The scene arena (one address on host and device, uploaded before rendering, frozen after); film, queues, pixel state and stats stay managed (the host reads them). Scenes larger than VRAM stop with a message. Section 4 with every GPU render in device mode: 80/80 both ways. Images identical in managed, host and device modes (5 scenes, 64 spp). iGPU render times managed / host / device: glass shaderball 2.20 / 2.20 / 2.38 s, volume 5.6 / 5.6 / 5.2, pyro 1.70 / 1.70 / 1.41, displacement 3.40 / 3.40 / 3.42, 100 instanced lights 1.80 / 1.80 / 1.81 (host = managed here: the APU reads both from the same RAM; the PCIe effect needs a card). The shaderball's arena is 2.7 GB, 1.9 GB of it image textures (the same in managed memory). |
| 2026-11-30 | L4 A | Done (pbrt patch 62) | `pbrt --serve`: initializes (tables, threads, GPU context, HIPRT build kernels: `PunkRayHiprtWarmUp` builds a 1-triangle and a 1-box geometry) and waits for the scene on stdin; the display connection opens with the scene. Found on the way: pbrt's progress-bar and display threads slept 250 ms in a loop that `Done()`/disconnect joined, so **every render ended with up to 0.25 s of sleep** (an empty CPU scene took 0.25 s, now < 10 ms): condition variables now. Measured on the glass shaderball (128x128, 1 spp; standalone): CPU 1.20 -> 0.97 s from the sleep fix alone, a CPU spare gains nothing more (process start is a few ms), so **spares are GPU only**: GPU 1.24 -> 0.88 s (tiny scene 0.34-0.49 -> 0.09-0.15 s). The delegate's session checked for pbrt's exit every 100 ms; 10 ms while a render runs. Through Hydra (`tests/restart/restart_timing.py`, camera orbit, includes the 100 ms debounce): GPU 1.34 -> 1.09 s, CPU 1.15 -> 1.07 s. `PUNKRAY_WARM_SPARE=0` off. |
| 2026-11-30 | L4 B | Camera fast path done (pbrt patch 63); texture cache not built | `pbrt --serve --persistent` takes `render<TAB>log<TAB>scene` and `stop` on its stdin socket and answers `accepted`/`declined`/`done<TAB>ok\|stopped`. It keeps the world (CPU: `PunkRayCPUWorld` = media, textures, lights, aggregate; wavefront/GPU: the integrator with its queues) while a new scene differs only in Film/Camera/Sampler/transform lines before WorldBegin (`WorldKey`); then it parses just the header (render origin fixed to the world's: `punkrayWorldFromRender`), rebinds camera/film/sampler (`WavefrontPathIntegrator::PunkRayRebind`; same pixel bounds and first-hit needs, else declined) and renders. A fast-path render's allocations are captured (default pstd resource, now settable; `CUDATrackedMemoryResource::BeginCapture/FreeCaptured`) and freed after it: RSS flat over 40 moves (CPU 965 MB, GPU 1464 MB). Any other change: `declined`, the process exits and a new one (GPU: the spare) takes the scene, as before. `stop` is checked per tile (CPU) and per pass (wavefront): 0.07 s (CPU), 0.11 s (GPU). The delegate (`PbrtSession`) keeps the process, reads its replies in the display thread (draining the display stream before `done`, so the last A/Z/id pixels arrive), matches display updates by film file (the pid stays), and adds a counter of COP images rewritten in place to the world text. Hydra camera orbit on the shaderball: **GPU 1.42 -> 0.18 s, CPU 1.15 -> 0.18 s** per move (0.1 s of it the debounce). Fast-path images vs a cold render of the same file: 87% of pixels bit-identical, mean within 0.05%, mean abs difference 0.3-0.4% (the fixed render origin changes float rounding). Displaced meshes write camera-dependent dicing into the world, so those scenes still rebuild on every move. `PUNKRAY_PERSISTENT=0` starts a new pbrt for every render. Texture cache: needs the process to survive world changes (free a whole scene in place: pbrt never destroys scene objects, and Triangle/BilinearPatch keep global mesh lists); left for later. Live-viewport check found two use-after-frees, fixed before the push: the scene builder (whose transform cache holds the object-to-render transforms of analytic shapes and instances) died after the first render, so a sphere or point instancer faulted the GPU on the first move (meshes bake their transforms, so the mesh-only tests missed it); and `PunkRayRebind` read the previous fast-path film after it was freed (CPU wavefront, third move). Checked after the fix: an AddressSanitizer CPU build (`detect_stack_use_after_return=0`: ASan's fake stack breaks `-march=native` AVX-512 stores) runs sphere+instancer and shaderball sessions clean; the viewport scene matches cold renders exactly over 12 moves in CPU, CPU wavefront and GPU; Houdini picks after a 36° tumble 7/7 (CPU, GPU); live COP edits show; Typhoon materials 34/8/0, usdlux 326/328, linking 2/2/1 (unchanged); section 4 80/80 twice. |
| 2026-12-01 | L10-L14 | Plan | Added texture baking (UV camera), diagnostics (live stats, EXR metadata, warnings, diagnostic AOVs), VDB volume/point sampling in shading, nested dielectrics (priority stack), curves with thickness and displacement (tube tessellation; exact round curves). Open questions 4-7. |
| 2026-12-01 | L11.1 | Done (pbrt patch 69) | Live stats: pbrt `--display-stats` sends stage and progress (display directive 100); the delegate's `GetRenderStats` fills Houdini's generic panel (progress bar, ETA, stage, memory, first pixel) and Karma-style keys; husk verbose callback `punkray_stats.py` (`-V 1` summary, `-V 2` progress). `tests/diagnostics/render_stats.py` passes cpu, cpu-wf, gpu incl. a camera move. Elapsed time now stops when the render is done. Next: L11.2 EXR metadata. |
| 2026-12-01 | L11.2 | Done | EXR metadata through husk (`UsdRenderers.json` husk.metadata): version and commit, engine, spp, every `pbrt:*` setting, render time, peak memory, time to first pixel, host/CPU/user, USD file and husk command, worldToCamera/worldToNDC and clip range in Karma's conventions (equal to Karma's for the same camera). `tests/diagnostics/exr_metadata.py --karma`. Blender and pbrt's own `--outfile` EXRs not covered (pbrt already writes its own matrices). |
| 2026-12-01 | L11.3a | Done (pbrt patch 70) | Problems surfaced: `PUNKRAY_WARN` registry (once per session, listed in the stats, count on the stage line, husk summary); pbrt warnings/errors (also fatal ones) over the stats channel. A missing texture no longer stops the render (reported, input value used); unsupported formats and UDIM paths reported instead of dropped silently. `tests/diagnostics/problems.py`. Next: L11.3b diagnostic AOVs, L11.3c scene report. |
| 2026-12-01 | L11.3c | Done (pbrt patch 71) | pbrt statistics per render in the render stats (`statistics.<category>.<title>`, world entries kept for camera-only renders), husk -V3 prints them; `render_stats.py` checks they arrive and are per render. Suites: materials 34/8/0, linking 2/2/1, usdlux 326/328, section 4 80/80 + 80/80, camera moves pass. L11.3b moves into L15.2 (diagnostic AOVs on the general AOV path). Next: L15.1. |
| 2026-12-01 | L15.1 | Done (pbrt patch 72) | husk render vars: `C` is the beauty (husk renders with explicit vars were black); first-hit AOVs P, N, Ng, albedo, uv (world space) from RGBFilm `punkrayaovs`, streamed as `aov:<name>.<i>`, one path for CPU, wavefront and GPU; `Pz`/`depth` render vars = camera z. Unsupported vars listed as problems. `tests/diagnostics/aovs.py --mode cpu|cpu-wf|gpu` against the analytic sphere: N/Ng 5e-6, albedo mean exact, all three modes pass (stands in for a section 4 `--aovs`). Viewport AOV menu untested (needs Jens at the GUI). Next: L15.2. |
| 2026-12-01 | L15.2 | Done (pbrt patch 73) | Diagnostic AOVs as render vars (sourceName `punkray:pathDepth`, `punkray:nan`, `punkray:variance`, `punkray:sampleCount`, `punkray:time`), CPU, wavefront and GPU (time CPU only, warned otherwise). NaN/Inf samples are now dropped by the film for every integrator. The variance is the independent-sample estimate (matches the measured noise within 4 % with the independent sampler; zsobol's real error is lower). `aovs.py` checks all of them. L11.3b is covered by this. Next: L15.3 light-path AOVs. |
| 2026-12-01 | L15.3 | Done (pbrt patch 74) | Light-path AOVs: emission, background, diffuse, specular, diffuse transmission, transmission, volume, each direct/indirect, as raw `punkray:*` render vars or common LPEs (`C<RD>.*[LO]`, `C<RG>L`, `C<TS>.+L`, `CV.*L`, `CO`, `C[LO]`); other LPEs reported. Split at the first scattering vertex by the diffuse lobes' share of f per wavelength (exact, sums to the beauty); volpath and wavefront (shadow-ray light filed after tracing; aggregates unchanged). `tests/diagnostics/lpe_aovs.py`: buckets sum to the beauty within 8e-4 of the peak, direct + indirect = combined to 5e-7, zeros where a material has no such lobe; a second scene (Houdini's sample cloud VDB over a floor) fills volume direct/indirect and sums too; cpu / cpu-wf / gpu. Defaults used for Jens's open question (1); sss isn't its own AOV (diffuse transmission, as Cycles folds it into diffuse). Not yet: viewport AOV menu (needs the GUI). |
| 2026-12-01 | L13 | Done (pbrt patch 75) | Priority-based nested dielectrics as Karma's Dielectric Priority (`karma:object:dielectricpriority`, `pbrt:dielectricPriority` fallback; 0 = highest; in a scene with any priority, unset dielectrics are 0). Per-path stack of up to 4 objects (id, priority, IOR, interior medium): false interfaces are passed without a vertex, real ones refract by the IOR ratio, the interior medium follows the winning object (coloured water inside glass). Volpath, wavefront and GPU (per-pixel-sample stack, only allocated for nested scenes). pbrt test (analytic spheres): nested = a single water/glass interface reference exactly on CPU (identical sample paths, with or without the water medium), noise-level on wavefront/GPU with media; naive 10x off. `tests/nested/nested_dielectrics.py` (husk; glass shell mesh, OpenPBR coloured water overlapping the wall, only the water's priority set): nested vs reference block mean 0.0005-0.0012, naive 0.0071, cpu / cpu-wf / gpu. Shadow rays stay blocked by nested dielectrics (as by any dielectric). Found, not fixed (upstream pbrt, changes texture filtering only): `ReverseOrientation` flips a surface's normal but not dndu/dndv, so ray differentials refracted through a reversed surface are wrong (blurrier textures behind it); meshes with reversed winding aren't affected. Next: L14 A. |
| 2026-12-01 | L14 A | Done (delegate only) | Curves as tube meshes: `pbrt:curveTessellate` (constant primvar, `pbrt_curveTessellate` SOP), automatic when the material displaces. `curves.cpp` sweeps each pbrt curve (bezier/bspline segments, widths through the same basis) with a rotation-minimizing frame (double reflection): `pbrt:curveSides` (8) around, `pbrt:curveSteps` (8) rings per segment, normals tilted by the taper, caps on open ends, flat strips for curves with authored normals; uvs u around, v along. Written as a PLY plymesh, so displacement (scalar, vector, graphs, dicing), primvars (vertex/varying/uniform/constant evaluated per tube vertex) and GPU hardware triangles work unchanged. `tests/curves/tube_curves.py` (ortho, cpu / cpu-wf / gpu): tube width = native curve = modelled mesh, displaced 0.05 adds exactly 2 x 0.05, tube shading = modelled mesh (mean 0.0019), bspline displayColor red to blue, taper 32 -> 13 px. Not yet: B (exact round curves), deformation blur (curves have none either way; transform blur works), Karma comparison of a displaced curve. Next: L10. |
| 2026-12-01 | L10.1 | Done (pbrt patch 76) | Texture baking, single mode: pbrt camera `punkraybake` (texels of one UDIM tile of a mesh's uvs; rays from P + bias N along -N, so every integrator, AOV and LPE bakes unchanged; uv-edge samples snap to the nearest triangle) on CPU, wavefront and GPU. The delegate reads the Karma Bake LOP's `karma:global:bake_*` settings (husk passes them; mode, low mesh, UDIM, uv set) and writes that camera over the mesh's own PLY; Karma's lighting outputs are LPEs we already have (L15.3). Tests `tests/bake/bake_single.py` (gradient texture under a white dome reproduced in tiles 1001/1002, 10x10 blocks within 0.009) and `tests/bake/bake_sphere.py [--karma]` (Lambert C / n.l cv 0.3%, unlit 0, N vs analytic 0.0014, diffuse LPE = C; vs Karma's own bake C 0.995, N 0.0012, same texel layout), cpu / cpu-wf / gpu. Next: L10.2 utility maps (albedo, occlusion, `__bake_P`, tangent-space normals), edge padding, then L10.3 high-to-low (trace mode, cage). |
| 2026-12-01 | L10.2 | Done (pbrt patch 77) | Bake utility maps and padding. Occlusion: film AOV `punkray:occlusion` (Karma's `Oc` is the cosine-weighted unoccluded fraction, measured: it fits 1 - h R^2 / D^3 for a sphere over a floor), hashed Hammersley rays at the first hit in volpath and in a wavefront pass after material evaluation (CPU, HIP, HIPRT), settings from `bake_oc_samples/maxdist/raybias`. Coverage: the bake camera lists the triangles overlapping each texel, samples outside them get no ray (Karma's semantics: `Af` is the uv layout's share, values premultiplied), and bakes use a 1-texel box filter (as Karma; the Gaussian blurred half a texel). Delegate: `Oc`, `Af`, `__bake_P` render vars, renders without a beauty var (one product per var), and Karma's `karma:global:imagefilter` (`shift`: 0..1 ranges, green up, swizzles; `uv_enlarger` diffusefill: un-premultiply partial texels, pull-push fill) in `bake.cpp`. `tests/bake/bake_utility.py [--karma]` (scenes made by the karmatexturebaker LOP): Oc ring means within 0.002 of the analytic value (Karma 0.03 above it at r 0.6-1, more near the contact), P exact to 7e-5, N/Af exact, island coverage = analytic (840 texels), padding continuous; vs Karma: P 0.008, N 0, Af 0.006, padding within 4 px P 0.04 / N 0 (Karma's fill fades beyond). cpu / cpu-wf / gpu. Albedo: the `albedo` render var (the BSDF's reflectance); shader exports (`export_*`) not yet. Next: L10.3 high-to-low with Nt (MikkTSpace frames, Cycles' Apache-2.0 header-only mikktspace), Ds/Vd. |
| 2026-12-01 | L10.3 | Done (pbrt patch 78) | High-to-low baking: `punkraybake` trace mode (rays along the low normal, or the cage line for Karma's `cagetopology`; both directions probed, nearest hit within `bake_trace_max`, the ray restarted just outside it so every integrator/AOV/LPE bakes the high surface; volpath and a wavefront aggregate pass, CPU/HIP/HIPRT), film AOVs Nt/Vd/Vdt/Ds against per-texel low frames (MikkTSpace, Cycles' Apache-2.0 header-only copy). Delegate: Karma's trace settings and cage, `karma:object:rendervisibility` "" leaves a prim out (the LOP's hidden low/cage). Karma's conventions measured with its own LOP (Nt = (n.T, n.B, n.N), B along dP/dv; hits on either side of the low mesh; Ds = |distance|). `tests/bake/bake_trace.py [--karma]`: analytic sphere cap over a floor (both signs of displacement) P/N/Nt/Vd/Vdt/Ds within 1.2e-3, beauty 0.5 exact, cage Vd exact; vs Karma on low/high spheres Nt 0.0000, Vd 0.0008, Ds 0.0016. `tests/bake/bake_roundtrip.py`: done-when check, a baked combined diffuse as an emission texture re-renders the diffuse (ratio 0.9995, every channel within 0.1%), cpu / cpu-wf / gpu. Found: UsdUVTexture `raw` arrives as `colorSpace:file` (was ignored; fixed); husk converts color vars ACEScg -> Rec.709 on save (Houdini 22.0.508's default OCIO is ACES); pbrt's image illuminants use the image's own white (D65 bluish in ACEScg) - next patch. Not yet: cageuv, bake_high lists / trace sets, per-attribute/texture bias and max distance, Cv/Th/Cu/Eg/Rn, shader exports. |
| 2026-12-01 | L10.3 follow-up | Done (pbrt patch 79) | Images that emit light (image dome/portal/projection/area lights, emission textures) are converted to the working space with Bradford before they become illuminant spectra; pbrt used the image's own white (a Rec.709 image emitted D65 white, R 0.96 / B 1.095 in ACEScg). `tests/aces/image_illuminants.py`: an sRGB image as dome and as emission vs Karma under the ACES config, within 0.2% (cpu / cpu-wf / gpu); `bake_roundtrip.py` passes with husk's default Rec.709 output read back as an ordinary texture too. |
| 2026-12-01 | L12 | Done (pbrt patch 80) | Jens: map Karma's Point Read exactly, plus our own volume node. Point Read (`kma_pcread`) measured from Karma CPU (L12.2: k nearest within the search radius, VEX smooth() falloff with rolloff and linear blend, 5 blend modes, Atop in point order); pbrt texture `punkraypointread` (kd-tree, bounded k <= 64, host-device), the delegate converts the geometry file with the HDK (`houdiniPoints.cpp`, GU_Detail). Object-space position: the mesh's points as a primvar (`__punkrayPobject`); world: the hit. `tests/shading/point_read.py`: 13 cases vs a brute-force model, p99 <= 0.0018, Karma (--karma) agrees within its noise. Volume Sample: our MaterialX node + VOP, `punkrayvolumesample` over NanoVDB (`punkray_vdb2nvdb --grid`); `tests/shading/volume_sample.py`: 8 cases (float, vector, nearest, default, object/world, extract, cloud.vdb) vs hou.VDB, p99 <= 0.0075 of range, means equal. Karma reads no VDB points (a .vdb loads as one packed prim). |
| 2026-12-02 | L12.3 | Done (pbrt patch 81) | Jens: VDB points with a real point lookup, in our own node, merged with the volume node as a mode ("Punk Ray VDB Sample", `punkray_vdbsample`, mode volume\|points). `punkray_vdb2nvdb --points` (NanoVDB point grid, P/attrib/radius/id only, stride-3 floats repacked); pbrt `PunkRayVdbPoints` (leaf and voxel walk, heap and blend shared with the kd-tree). `tests/shading/point_sample.py` p99 <= 0.0018 cpu/cpu-wf/gpu; 50M points 3.0 s / 1.6 GB vs 21.8 s / 6.5 GB for bgeo (`point_scale.py`). |
