// Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
// SPDX-License-Identifier: Apache-2.0
//
// Environment variables: PUNKRAY_<name>, falling back to the pre-rename
// HDPBRT_<name> (or HDPBRT_<oldName>) with a warning, once per variable.
// The fallback goes at the next major version.
#ifndef HDPUNKRAY_ENV_H
#define HDPUNKRAY_ENV_H

#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <set>
#include <string>

inline const char *HdPunkRay_GetenvRaw(const char *name, const char *oldName = nullptr)
{
    const std::string now = std::string("PUNKRAY_") + name;
    if (const char *v = getenv(now.c_str()))
        return v;
    const std::string old = std::string("HDPBRT_") + (oldName ? oldName : name);
    const char *v = getenv(old.c_str());
    if (v) {
        static std::mutex mutex;
        static std::set<std::string> warned;
        std::lock_guard<std::mutex> lock(mutex);
        if (warned.insert(old).second)
            fprintf(stderr, "Punk Ray: %s is deprecated, use %s\n", old.c_str(), now.c_str());
    }
    return v;
}

// The variable's value, or def when neither name is set.
inline std::string HdPunkRay_Getenv(const char *name, const std::string &def = {},
                                    const char *oldName = nullptr)
{
    const char *v = HdPunkRay_GetenvRaw(name, oldName);
    return v ? std::string(v) : def;
}

// Whether either name is set (even to an empty string).
inline bool HdPunkRay_HasEnv(const char *name)
{
    return HdPunkRay_GetenvRaw(name) != nullptr;
}

#endif // HDPUNKRAY_ENV_H
