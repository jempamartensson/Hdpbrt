# HWPLAN.md: work that needs borrowed GPU cards

The parts of `GPUPLAN.md` that can't be done on this machine's own GPU (the Strix Halo iGPU,
gfx1151). Split out on 2026-11-28 because there are no extra cards yet. Jens plans to borrow one
discrete GPU per vendor and put it in a PCIe expansion box. Go through this plan **per card,
whenever one is installed**; each section stands on its own. GPUPLAN.md's rules (section 3),
testing (section 4) and push rules apply here too.

Prerequisite for every section: the matching GPUPLAN.md phase is done on the iGPU (or, for Intel
and NVIDIA, the backend code is written and builds).

## Rules for every card

- **Swap cards with the power off.** Hot-plugging an eGPU is unreliable on Linux. After a swap,
  check the driver before running tests: `rocminfo` for AMD, `sycl-ls` for Intel, `nvidia-smi`
  for NVIDIA.
- **Print the device** name and architecture at pbrt startup, so test logs show which GPU ran.
- **Managed memory on a discrete card** still works (pages move over the link), so correctness
  tests are valid. The link is slow (about PCIe 4.0 x4): **don't treat dGPU timings as
  performance results**; use the APU for performance work. If a dGPU turns out far slower than
  expected, that's evidence for flattening the scene (GPUPLAN.md L2); record it.
- **Borrowed cards are only available for a while:** finish the correctness run (GPUPLAN.md
  section 4) while the card is in, and keep its reference images and results in
  `tests/gpu/out/<vendor>/`. A later regression can then be compared without the card.
- Record each session in the progress log at the end of this file.

## A. AMD Radeon (discrete, HIP)

With the Radeon in, HIP sees two devices (iGPU and dGPU).

1. **Build for both targets:** add the card's architecture to `AMDGPU_TARGETS` next to
   `gfx1151` (for example `gfx1100`/`gfx1101` for RDNA3, `gfx1200`/`gfx1201` for RDNA4). HIPRT
   needs the same target (check its bitcode list, `src/hiprt/scripts/bitcodes/common_tools.py`).
2. **Device selection:** `punkray-hip --gpu --gpu-device <index>` picks each device; the delegate's
   `pbrt:gpuDevice` (GPUPLAN.md H4.1b; -1 = automatic, prefers a discrete GPU) picks the dGPU by
   default and either one when set.
3. **H3 acceptance on the dGPU:** every collected scene passes section 4, CPU wavefront against
   `punkray-hip --gpu` on the dGPU, including motion blur, instancing, curves, SSS and media. This
   completes the GPUPLAN.md H3 milestone (the iGPU half is done there).
4. **H4 on the dGPU:** the live-viewport test in GPU mode with the dGPU selected.
5. **L2 data (if L2 is done):** dGPU render times with managed memory against L2's explicit
   upload. Correctness: section 4 with managed memory off.
   L2 is done (2026-11-29): run section 4 with `--gpu-memory device` (HIP_BUILD pointing at a directory
   whose `punkray-hip` is `exec <build>/punkray-hip --gpu-memory device "$@"`, plus a `pbrt_test` link) and time managed / host / device on the scenes in GPUPLAN's L2 row;
   `auto` picks device on a discrete card, so also check that an unflagged run says "GPU scene arena"
   under `--log-level verbose`.
6. Store results in `tests/gpu/out/amd-dgpu/`.

## B. Intel Arc (SYCL + Embree GPU)

GPUPLAN.md phase S steps S1-S3 (toolchain, SYCL backend layer, software-filtered textures) are
done without the card. These need it:

1. Check the card: `sycl-ls` lists it as a Level Zero GPU device.
2. **S2/S3 on the real GPU:** run the backend tests and the texture tests on the Arc (sub-group
   size from the device, not 32).
3. **S4:** `EmbreeGPUAggregate : WavefrontAggregate`, mirroring H3: user geometry for curves,
   patches and quadrics; filters for alpha, linking and emitters; instance motion. Check
   Embree's GPU motion support before starting. The code can be written before the card
   arrives, but it can't be tested without it.
4. **S5 acceptance:** section 4 against CPU wavefront on the Arc, then delegate integration
   (`pbrt-sycl`; `pbrt:device` gets `gpu-intel` or picks the binary by vendor).
5. Store results in `tests/gpu/out/intel/`.

## C. NVIDIA (CUDA / OptiX, GPUPLAN.md L1)

CUDA/OptiX stays frozen until this card is in.

1. Check the card: `nvidia-smi`.
2. **Toolchain:** the CUDA toolkit (user-level install) and the OptiX SDK. The OptiX download
   needs an NVIDIA developer login: Jens downloads it.
3. **Unfreeze:** make the CUDA build compile with the H1 backend layer (`gpu/backend_cuda.cpp`)
   and every Punk Ray patch.
4. **OptiX motion blur** to match GPUPLAN.md H3.6 (transform motion with N keys, deformation
   blur as custom primitives), which upstream OptiX never had.
5. **Acceptance:** section 4 against CPU wavefront, and the Punk Ray-specific hit data of
   GPUPLAN.md H3.7b.
6. **L2 data (if L2 is done):** as in A.5.
7. Store results in `tests/gpu/out/nvidia/`.
8. Without the borrowed card, a rented cloud GPU works too; it costs money, so ask Jens first.

---

## Progress log

| Date | Card | Step | Result | Notes |
|---|---|---|---|---|
| 2026-11-28 | — | Plan | Written | Split out of GPUPLAN.md: no cards available yet. |
