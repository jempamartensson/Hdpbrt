// Copyright 2026 Jens Mårtensson. Part of Punk Ray.
// SPDX-License-Identifier: Apache-2.0

// GPUPLAN L10.2: Karma's bake image filters ("karma:global:imagefilter", a
// JSON list the Karma Bake LOP writes), applied to the baked images before
// they go to the render buffers:
//   ["shift", {"scale", "offset" (float or [3]), "swizzle" ("xzy"...),
//              "ispremultipliedalpha", "aovs" [names], "runlast"}]
//     v = swizzle(v) * scale + offset on the first three channels; with
//     ispremultipliedalpha on the un-premultiplied value (empty texels stay 0).
//   ["uv_enlarger", {"scheme": "diffusefill", "borderpixels", "alphaname"}]
//     edge padding of every image: texels with partial coverage are
//     un-premultiplied, empty ones filled from the uv islands by pull-push
//     (full strength everywhere; Karma's fill fades past borderpixels).
// Filters marked runlast run after the others, each group in list order.

#include "hdPunkRay.h"

#include <pxr/base/js/json.h>

#include <algorithm>
#include <cmath>

PXR_NAMESPACE_OPEN_SCOPE

namespace {

GfVec3f _Vec3(JsObject const &o, const char *key, float dflt)
{
    auto it = o.find(key);
    if (it == o.end())
        return GfVec3f(dflt);
    JsValue const &v = it->second;
    if (v.IsReal() || v.IsInt())
        return GfVec3f(float(v.GetReal()));
    if (v.IsArray()) {
        JsArray const &a = v.GetJsArray();
        GfVec3f r(dflt);
        for (size_t i = 0; i < 3 && i < a.size(); ++i)
            if (a[i].IsReal() || a[i].IsInt())
                r[i] = float(a[i].GetReal());
        return r;
    }
    return GfVec3f(dflt);
}

// Pull-push fill of the texels with weight 0 (values un-premultiplied where
// the weight is > 0). wt: per texel, 0 or 1.
void _PullPush(std::vector<float> &v, int n, int w, int h, std::vector<float> wt)
{
    if (n > 8 || w <= 0 || h <= 0)
        return;
    struct Level { int w, h; std::vector<float> v, wt; };
    std::vector<Level> levels;
    levels.push_back({w, h, v, wt});
    while (levels.back().w > 1 || levels.back().h > 1) {
        Level const &f = levels.back();
        Level c{(f.w + 1) / 2, (f.h + 1) / 2, {}, {}};
        c.v.assign(size_t(c.w) * c.h * n, 0.f);
        c.wt.assign(size_t(c.w) * c.h, 0.f);
        for (int y = 0; y < c.h; ++y)
            for (int x = 0; x < c.w; ++x) {
                float ws = 0.f;
                double acc[8] = {};
                for (int dy = 0; dy < 2; ++dy)
                    for (int dx = 0; dx < 2; ++dx) {
                        const int fx = 2 * x + dx, fy = 2 * y + dy;
                        if (fx >= f.w || fy >= f.h)
                            continue;
                        const size_t fi = size_t(fy) * f.w + fx;
                        const float fw = f.wt[fi];
                        ws += fw;
                        for (int k = 0; k < n; ++k)
                            acc[k] += double(fw) * f.v[fi * n + k];
                    }
                const size_t ci = size_t(y) * c.w + x;
                if (ws > 0.f)
                    for (int k = 0; k < n; ++k)
                        c.v[ci * n + k] = float(acc[k] / ws);
                c.wt[ci] = std::min(1.f, ws);
            }
        levels.push_back(std::move(c));
    }
    // Push: each level's holes from the bilinearly interpolated level above.
    for (int l = int(levels.size()) - 2; l >= 0; --l) {
        Level &f = levels[l];
        Level const &c = levels[l + 1];
        for (int y = 0; y < f.h; ++y)
            for (int x = 0; x < f.w; ++x) {
                const size_t fi = size_t(y) * f.w + x;
                const float fw = f.wt[fi];
                if (fw >= 1.f)
                    continue;
                // Fine texel centre in coarse texel coordinates.
                const float cx = std::min(std::max((x + 0.5f) * 0.5f - 0.5f, 0.f), float(c.w - 1));
                const float cy = std::min(std::max((y + 0.5f) * 0.5f - 0.5f, 0.f), float(c.h - 1));
                const int x0 = int(cx), y0 = int(cy);
                const int x1 = std::min(x0 + 1, c.w - 1), y1 = std::min(y0 + 1, c.h - 1);
                const float tx = cx - x0, ty = cy - y0;
                for (int k = 0; k < n; ++k) {
                    auto at = [&](int xx, int yy) { return c.v[(size_t(yy) * c.w + xx) * n + k]; };
                    const float up = (1 - ty) * ((1 - tx) * at(x0, y0) + tx * at(x1, y0)) +
                                     ty * ((1 - tx) * at(x0, y1) + tx * at(x1, y1));
                    f.v[fi * n + k] = fw * f.v[fi * n + k] + (1 - fw) * up;
                }
                f.wt[fi] = 1.f;
            }
    }
    v = std::move(levels[0].v);
}

}  // namespace

bool HdPunkRay_ApplyBakeFilters(std::string const &json, int w, int h,
                                std::vector<float> const &coverage,
                                std::vector<HdPunkRayBakeImage> &images)
{
    if (json.empty() || images.empty())
        return false;
    JsParseError err;
    const JsValue root = JsParseString(json, &err);
    if (!root.IsArray()) {
        PUNKRAY_WARN("Texture baking: can't read karma:global:imagefilter (%s)",
                     err.reason.c_str());
        return false;
    }
    const size_t np = size_t(w) * h;
    // The alpha the filters see per texel: coverage, 1 once padded.
    std::vector<float> alpha(np, 1.f);
    if (coverage.size() == np)
        alpha = coverage;
    std::vector<JsArray> first, last;
    for (JsValue const &f : root.GetJsArray()) {
        if (!f.IsArray() || f.GetJsArray().size() < 2 || !f.GetJsArray()[0].IsString() ||
            !f.GetJsArray()[1].IsObject())
            continue;
        JsObject const &o = f.GetJsArray()[1].GetJsObject();
        auto rl = o.find("runlast");
        const bool runLast = rl != o.end() && rl->second.IsBool() && rl->second.GetBool();
        (runLast ? last : first).push_back(f.GetJsArray());
    }
    first.insert(first.end(), last.begin(), last.end());
    bool applied = false;
    for (JsArray const &f : first) {
        const std::string kind = f[0].GetString();
        JsObject const &o = f[1].GetJsObject();
        if (kind == "uv_enlarger") {
            auto sc = o.find("scheme");
            if (sc != o.end() && sc->second.IsString() && sc->second.GetString() != "diffusefill")
                PUNKRAY_WARN("Texture baking: uv_enlarger scheme \"%s\" isn't supported; using "
                             "diffusefill", sc->second.GetString().c_str());
            std::vector<float> wt(np);
            for (size_t i = 0; i < np; ++i)
                wt[i] = alpha[i] > 0.f ? 1.f : 0.f;
            for (HdPunkRayBakeImage &im : images) {
                if (im.isCoverage || int(im.data->size()) != int(np) * im.n)
                    continue;
                for (size_t i = 0; i < np; ++i)
                    if (alpha[i] > 0.f && alpha[i] < 1.f)
                        for (int k = 0; k < im.n; ++k)
                            (*im.data)[i * im.n + k] /= alpha[i];
                _PullPush(*im.data, im.n, w, h, wt);
            }
            std::fill(alpha.begin(), alpha.end(), 1.f);
            applied = true;
        } else if (kind == "shift") {
            const GfVec3f scale = _Vec3(o, "scale", 1.f), offset = _Vec3(o, "offset", 0.f);
            std::string swizzle;
            auto sw = o.find("swizzle");
            if (sw != o.end() && sw->second.IsString())
                swizzle = sw->second.GetString();
            auto pm = o.find("ispremultipliedalpha");
            const bool premult = pm == o.end() || !pm->second.IsBool() || pm->second.GetBool();
            std::vector<std::string> names;
            auto an = o.find("aovs");
            if (an != o.end() && an->second.IsArray())
                for (JsValue const &a : an->second.GetJsArray())
                    if (a.IsString())
                        names.push_back(a.GetString());
            for (HdPunkRayBakeImage &im : images) {
                if (im.isCoverage || int(im.data->size()) != int(np) * im.n)
                    continue;
                if (!names.empty() &&
                    std::find(names.begin(), names.end(), im.name) == names.end())
                    continue;
                const int nc = std::min(im.n, 3);
                for (size_t i = 0; i < np; ++i) {
                    float *v = &(*im.data)[i * im.n];
                    const float a = premult ? alpha[i] : 1.f;
                    if (a <= 0.f)
                        continue;
                    float in[3] = {0, 0, 0}, out[3];
                    for (int k = 0; k < nc; ++k)
                        in[k] = v[k] / a;
                    for (int k = 0; k < nc; ++k) {
                        int src = k;
                        if (k < int(swizzle.size()) && swizzle[k] >= 'x' && swizzle[k] <= 'z')
                            src = swizzle[k] - 'x';
                        out[k] = (src < nc ? in[src] : 0.f) * scale[k] + offset[k];
                    }
                    for (int k = 0; k < nc; ++k)
                        v[k] = out[k] * a;
                }
            }
            applied = true;
        } else if (kind == "denoise") {
            PUNKRAY_WARN("Texture baking: the bake denoiser isn't supported; images left as "
                         "rendered");
        } else {
            PUNKRAY_WARN("Texture baking: image filter \"%s\" isn't supported", kind.c_str());
        }
    }
    return applied;
}

PXR_NAMESPACE_CLOSE_SCOPE
