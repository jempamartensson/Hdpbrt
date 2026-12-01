// Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
// SPDX-License-Identifier: Apache-2.0
// Point files for Karma's Point Read (kma_pcread), Houdini flavor only
// (GPUPLAN L12.2).
//
// Compiled with the HDK's defines (see CMakeLists.txt) and kept free of USD
// headers. Loads any geometry file Houdini reads (.bgeo, .bgeo.sc, .pc, ...)
// and writes pbrt's point file (util/punkraypoints.h): positions, the radius
// attribute and the looked-up attribute, in point number order (Karma's
// Atop blend composites in it).

#include <GA/GA_AIFTuple.h>
#include <GA/GA_Attribute.h>
#include <GU/GU_Detail.h>

#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace {

// Values of a numeric point attribute, `width` per point (missing components
// 0). False if there's no such numeric attribute.
bool ReadAttribute(const GU_Detail &gdp, const std::string &name, int width,
                   std::vector<float> *out)
{
    const GA_Attribute *a = gdp.findPointAttribute(name.c_str());
    if (!a)
        return false;
    const GA_AIFTuple *t = a->getAIFTuple();
    if (!t)
        return false;
    const int size = t->getTupleSize(a);
    out->assign(size_t(gdp.getNumPoints()) * width, 0.f);
    size_t i = 0;
    GA_Offset ptoff;
    GA_FOR_ALL_PTOFF(&gdp, ptoff)
    {
        for (int c = 0; c < width && c < size; ++c) {
            fpreal32 v = 0;
            t->get(a, ptoff, v, c);
            (*out)[i * width + c] = v;
        }
        ++i;
    }
    return true;
}

int TupleSize(const GU_Detail &gdp, const std::string &name)
{
    const GA_Attribute *a = gdp.findPointAttribute(name.c_str());
    const GA_AIFTuple *t = a ? a->getAIFTuple() : nullptr;
    return t ? t->getTupleSize(a) : 0;
}

}  // namespace

// Converts `in` to a Punk Ray point file `out`. *warning: something the
// render should report but that still gives a file (a missing attribute
// reads 0, as Karma). Returns false (with *error) if the file can't be read
// or written.
bool HdPunkRay_HoudiniPointFile(const std::string &in, const std::string &out,
                                const std::string &pattrib, const std::string &radattrib,
                                const std::string &attrib, std::string *warning,
                                std::string *error)
{
    GU_Detail gdp;
    if (!gdp.load(in.c_str()).success()) {
        *error = "could not load " + in;
        return false;
    }
    const int count = int(gdp.getNumPoints());
    std::vector<float> P, R, A;
    if (!ReadAttribute(gdp, pattrib.empty() ? "P" : pattrib, 3, &P)) {
        *error = "no point attribute \"" + pattrib + "\" in " + in;
        return false;
    }
    const bool hasRadius = !radattrib.empty() && ReadAttribute(gdp, radattrib, 1, &R);
    // A float attribute fills all three channels; vectors and colors give 3.
    const int width = TupleSize(gdp, attrib) >= 3 ? 3 : 1;
    if (attrib.empty() || !ReadAttribute(gdp, attrib, width, &A)) {
        *warning = "no point attribute \"" + attrib + "\" in " + in + " (reads 0)";
        A.assign(size_t(count) * width, 0.f);
    }
    FILE *f = fopen(out.c_str(), "wb");
    if (!f) {
        *error = "could not write " + out;
        return false;
    }
    const int32_t hdr[4] = {count, width, hasRadius ? 1 : 0, 0};
    bool ok = fwrite("PRPOINT1", 1, 8, f) == 8 && fwrite(hdr, sizeof(hdr), 1, f) == 1 &&
              fwrite(P.data(), sizeof(float), P.size(), f) == P.size() &&
              (!hasRadius || fwrite(R.data(), sizeof(float), R.size(), f) == R.size()) &&
              fwrite(A.data(), sizeof(float), A.size(), f) == A.size();
    ok = (fclose(f) == 0) && ok;
    if (!ok) {
        *error = "could not write " + out;
        remove(out.c_str());
    }
    return ok;
}
