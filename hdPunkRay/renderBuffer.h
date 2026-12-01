// Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
// SPDX-License-Identifier: Apache-2.0
// Adapted from OpenUSD's hdEmbree (Copyright 2018 Pixar),
// modified for Punk Ray. That part is under the Tomorrow Open Source Technology
// License 1.0 (third_party/openusd/LICENSE.txt, https://openusd.org/license).
// Simple CPU render buffer (adapted from USD's hdEmbree, Apache-2.0).
#ifndef HDPUNKRAY_RENDER_BUFFER_H
#define HDPUNKRAY_RENDER_BUFFER_H

#include "pxr/pxr.h"
#include "pxr/imaging/hd/renderBuffer.h"
#include "pxr/base/gf/vec3i.h"
#include <algorithm>
#include <atomic>
#include <vector>

PXR_NAMESPACE_OPEN_SCOPE

class HdPunkRayRenderBuffer : public HdRenderBuffer
{
public:
    HdPunkRayRenderBuffer(SdfPath const &id);
    ~HdPunkRayRenderBuffer() override;

    bool Allocate(GfVec3i const &dimensions, HdFormat format,
                  bool multiSampled) override;
    unsigned int GetWidth() const override { return _width; }
    unsigned int GetHeight() const override { return _height; }
    unsigned int GetDepth() const override { return 1; }
    HdFormat GetFormat() const override { return _format; }
    bool IsMultiSampled() const override { return false; }
    void *Map() override { _mappers++; return _buffer.data(); }
    void Unmap() override { _mappers--; }
    bool IsMapped() const override { return _mappers.load() != 0; }
    bool IsConverged() const override { return _converged.load(); }
    void SetConverged(bool cv) { _converged.store(cv); }
    void Resolve() override {}

    // Write a top-down RGB float image of size w x h into the data window
    // starting at (x0, y0) (y-down), converting to the buffer format.
    // alpha, if not null, is a matching single-channel image (else alpha = 1).
    void WriteRGB(const float *rgb, int w, int h, int x0, int y0,
                  const float *alpha = nullptr);
    void Clear(const float *value, size_t numComponents);
    // Write a top-down single-channel float image (same layout as WriteRGB).
    void WriteFloat(const float *v, int w, int h, int x0, int y0) {
        WriteChannels(v, 1, w, h, x0, y0);
    }
    // Write a top-down image of n interleaved floats per pixel; missing
    // components of the buffer format get 0 (alpha 1).
    void WriteChannels(const float *v, int n, int w, int h, int x0, int y0);

private:
    void _Deallocate() override;

    unsigned int _width = 0, _height = 0;
    HdFormat _format = HdFormatInvalid;
    std::vector<uint8_t> _buffer;
    std::atomic<int> _mappers{0};
    std::atomic<bool> _converged{false};
};

PXR_NAMESPACE_CLOSE_SCOPE

#endif
