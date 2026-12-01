# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# Writes OUT (punkray_version.h) with this checkout's `git describe` and the
# number of pbrt patches; run at every build, rewrites the file only when the
# values change (GPUPLAN L11.2: version in render stats and EXR metadata).
execute_process(COMMAND git describe --always --dirty --abbrev=10
                WORKING_DIRECTORY "${SRC}" OUTPUT_VARIABLE commit
                OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
if(NOT commit)
  set(commit "unknown")
endif()
file(GLOB patches "${SRC}/patches/*.patch")
list(LENGTH patches npatches)
set(text "#define PUNKRAY_GIT_COMMIT \"${commit}\"\n#define PUNKRAY_PBRT_PATCHES ${npatches}\n")
if(EXISTS "${OUT}")
  file(READ "${OUT}" old)
endif()
if(NOT old STREQUAL text)
  file(WRITE "${OUT}" "${text}")
endif()
