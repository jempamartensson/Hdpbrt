// SPDX-License-Identifier: Apache-2.0
// punkray_vdb2nvdb: convert float grids of an OpenVDB file to a NanoVDB file
// for pbrt's "nanovdb" medium.
//
//   punkray_vdb2nvdb in.vdb out.nvdb densityGrid [temperatureGrid]
//   punkray_vdb2nvdb --grid in.vdb out.nvdb name
//
// The density grid is written as "density", the temperature grid (if given
// and found) as "temperature" (pbrt's default grid names). The density
// grid's world-space bounding box goes to out.nvdb.bbox as six numbers
// (min x y z, max x y z). Exit status 0 on success.
//
// --grid (GPUPLAN L12.1, volume sampling in shaders): one grid, float (or
// double, written as float) or vector (Vec3s/Vec3d, as Vec3f), written as
// "value"; the grid's class (fog volume, level set) doesn't matter.
//
// Built with pbrt's own NanoVDB headers so the file version matches what pbrt
// reads, against OpenVDB (Houdini's libopenvdb_sesi).
#include <openvdb/openvdb.h>
#include <nanovdb/util/IO.h>
#include <nanovdb/util/OpenToNanoVDB.h>

#include <cstdio>
#include <string>
#include <vector>

static openvdb::FloatGrid::Ptr readFloatGrid(openvdb::io::File &file, const std::string &name)
{
    if (name.empty() || !file.hasGrid(name))
        return nullptr;
    openvdb::GridBase::Ptr base = file.readGrid(name);
    openvdb::FloatGrid::Ptr grid = openvdb::gridPtrCast<openvdb::FloatGrid>(base);
    if (!grid)
        fprintf(stderr, "punkray_vdb2nvdb: grid \"%s\" is not a float grid\n", name.c_str());
    return grid;
}

// A grid with another value type (double -> float, Vec3d -> Vec3s): active
// voxels and tiles copied over.
template <typename To, typename From>
static typename To::Ptr castGrid(const From &g)
{
    using V = typename To::ValueType;
    typename To::Ptr t = To::create(V(g.background()));
    t->setTransform(g.transform().copy());
    for (auto it = g.cbeginValueOn(); it; ++it) {
        if (it.isVoxelValue())
            t->tree().setValueOn(it.getCoord(), V(*it));
        else
            t->tree().fill(it.getBoundingBox(), V(*it), true);
    }
    return t;
}

// --grid in.vdb out.nvdb name
static int convertOne(const std::string &in, const std::string &out, const std::string &name)
{
    openvdb::initialize();
    openvdb::io::File file(in);
    file.open(false);
    if (!file.hasGrid(name)) {
        fprintf(stderr, "punkray_vdb2nvdb: %s: no grid \"%s\"\n", in.c_str(), name.c_str());
        return 1;
    }
    openvdb::GridBase::Ptr base = file.readGrid(name);
    file.close();
    nanovdb::GridHandle<nanovdb::HostBuffer> h;
    openvdb::FloatGrid::Ptr fg = openvdb::gridPtrCast<openvdb::FloatGrid>(base);
    openvdb::Vec3SGrid::Ptr vg = openvdb::gridPtrCast<openvdb::Vec3SGrid>(base);
    if (auto d = openvdb::gridPtrCast<openvdb::DoubleGrid>(base))
        fg = castGrid<openvdb::FloatGrid>(*d);
    else if (auto d = openvdb::gridPtrCast<openvdb::Vec3DGrid>(base))
        vg = castGrid<openvdb::Vec3SGrid>(*d);
    if (fg) {
        fg->setName("value");
        h = nanovdb::openToNanoVDB(*fg);
    } else if (vg) {
        vg->setName("value");
        h = nanovdb::openToNanoVDB(*vg);
    } else {
        fprintf(stderr, "punkray_vdb2nvdb: %s: grid \"%s\" is %s (float or vector only)\n",
                in.c_str(), name.c_str(), base->valueType().c_str());
        return 1;
    }
    std::vector<nanovdb::GridHandle<nanovdb::HostBuffer>> handles;
    handles.push_back(std::move(h));
    nanovdb::io::writeGrids(out, handles);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 5 && std::string(argv[1]) == "--grid") {
        try {
            return convertOne(argv[2], argv[3], argv[4]);
        } catch (const std::exception &e) {
            fprintf(stderr, "punkray_vdb2nvdb: %s\n", e.what());
            return 1;
        }
    }
    if (argc < 4) {
        fprintf(stderr, "usage: %s in.vdb out.nvdb densityGrid [temperatureGrid]\n", argv[0]);
        return 2;
    }
    const std::string in = argv[1], out = argv[2], dname = argv[3],
                      tname = argc > 4 ? argv[4] : "";
    try {
        openvdb::initialize();
        openvdb::io::File file(in);
        file.open(false);  // no delayed loading
        openvdb::FloatGrid::Ptr density = readFloatGrid(file, dname);
        if (!density) {
            fprintf(stderr, "punkray_vdb2nvdb: %s: no float grid \"%s\"\n", in.c_str(),
                    dname.c_str());
            return 1;
        }
        openvdb::FloatGrid::Ptr temperature = readFloatGrid(file, tname);
        file.close();

        std::vector<nanovdb::GridHandle<nanovdb::HostBuffer>> handles;
        density->setName("density");
        handles.push_back(nanovdb::openToNanoVDB(*density));
        if (temperature) {
            temperature->setName("temperature");
            handles.push_back(nanovdb::openToNanoVDB(*temperature));
        }
        nanovdb::io::writeGrids(out, handles);

        // World-space bounds of the active voxels (voxel corners), of the
        // temperature grid too (fire can reach past the smoke).
        openvdb::BBoxd wb;
        for (const openvdb::FloatGrid::Ptr &g : {density, temperature}) {
            if (!g)
                continue;
            const openvdb::CoordBBox ib = g->evalActiveVoxelBoundingBox();
            if (ib.empty())
                continue;
            const openvdb::Vec3d lo = ib.min().asVec3d() - openvdb::Vec3d(0.5);
            const openvdb::Vec3d hi = ib.max().asVec3d() + openvdb::Vec3d(0.5);
            for (int c = 0; c < 8; ++c) {
                openvdb::Vec3d p((c & 1) ? hi.x() : lo.x(), (c & 2) ? hi.y() : lo.y(),
                                 (c & 4) ? hi.z() : lo.z());
                wb.expand(g->transform().indexToWorld(p));
            }
        }
        FILE *f = fopen((out + ".bbox").c_str(), "w");
        if (!f)
            return 1;
        fprintf(f, "%.9g %.9g %.9g %.9g %.9g %.9g\n", wb.min().x(), wb.min().y(),
                wb.min().z(), wb.max().x(), wb.max().y(), wb.max().z());
        fclose(f);
    } catch (const std::exception &e) {
        fprintf(stderr, "punkray_vdb2nvdb: %s\n", e.what());
        return 1;
    }
    return 0;
}
