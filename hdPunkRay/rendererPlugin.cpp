// Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
// SPDX-License-Identifier: Apache-2.0

#include "hdPunkRay.h"
#include "pxr/imaging/hd/rendererPluginRegistry.h"

PXR_NAMESPACE_OPEN_SCOPE

TF_REGISTRY_FUNCTION(TfType)
{
    HdRendererPluginRegistry::Define<HdPunkRayRendererPlugin>();
}

HdRenderDelegate *HdPunkRayRendererPlugin::CreateRenderDelegate()
{
    return new HdPunkRayRenderDelegate();
}

HdRenderDelegate *HdPunkRayRendererPlugin::CreateRenderDelegate(HdRenderSettingsMap const &settingsMap)
{
    return new HdPunkRayRenderDelegate(settingsMap);
}

void HdPunkRayRendererPlugin::DeleteRenderDelegate(HdRenderDelegate *renderDelegate)
{
    delete renderDelegate;
}

#if PXR_VERSION >= 2608
bool HdPunkRayRendererPlugin::IsSupported(const HdRendererCreateArgsSchema &, std::string *) const
{
    return true;
}
#elif PXR_VERSION >= 2505
bool HdPunkRayRendererPlugin::IsSupported(HdRendererCreateArgs const &, std::string *) const
{
    return true;
}
#else
bool HdPunkRayRendererPlugin::IsSupported(bool) const { return true; }
#endif

PXR_NAMESPACE_CLOSE_SCOPE
