// GPUPLAN L2 option B probe (2026-11-29). Build: hipcc --offload-arch=gfx1151 -O1 probe_vmm.cpp -o probe_vmm
// L2 option B probe: device memory and host memory at the same virtual address.
#include <hip/hip_runtime.h>
#include <sys/mman.h>
#include <cstdio>
#include <cstring>
#include <vector>
#define CK(x) do { hipError_t e = (x); if (e != hipSuccess) { printf("FAIL %s: %s\n", #x, hipGetErrorString(e)); return 1; } } while (0)

struct Node { Node *next; int value; };

__global__ void walk(Node *head, int *out) {
    int sum = 0, n = 0;
    for (Node *p = head; p && n < 1000; p = p->next, ++n) sum += p->value;
    out[0] = sum; out[1] = n;
}

int main() {
    int dev = 0; CK(hipSetDevice(dev));
    hipMemAllocationProp prop = {};
    prop.type = hipMemAllocationTypePinned;
    prop.location.type = hipMemLocationTypeDevice;
    prop.location.id = dev;
    size_t gran = 0;
    CK(hipMemGetAllocationGranularity(&gran, &prop, hipMemAllocationGranularityMinimum));
    size_t size = ((1 << 20) + gran - 1) / gran * gran;
    void *va = nullptr;
    CK(hipMemAddressReserve(&va, size, 0, nullptr, 0));
    hipMemGenericAllocationHandle_t h;
    CK(hipMemCreate(&h, size, &prop, 0));
    CK(hipMemMap(va, size, 0, h, 0));
    hipMemAccessDesc acc = {}; acc.location = prop.location; acc.flags = hipMemAccessFlagsProtReadWrite;
    CK(hipMemSetAccess(va, size, &acc, 1));
    printf("device range reserved and mapped at %p (%zu bytes, granularity %zu)\n", va, size, gran);

    // Host memory at the same address.
    void *host = mmap(va, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    if (host != va) { printf("FAIL host mmap at %p: got %p\n", va, host); return 1; }
    printf("host mapping at the same address: ok\n");

    // A linked list with absolute pointers inside the arena, built on the host.
    Node *nodes = (Node *)va;
    for (int i = 0; i < 100; ++i) { nodes[i].value = i + 1; nodes[i].next = (i < 99) ? &nodes[i + 1] : nullptr; }
    // Upload: stage, then copy to the device allocation at the same address.
    std::vector<char> staging(size);
    memcpy(staging.data(), va, size);
    hipError_t ce = hipMemcpyHtoD((hipDeviceptr_t)va, staging.data(), size);
    printf("hipMemcpyHtoD to the shared address: %s\n", hipGetErrorString(ce));
    if (ce != hipSuccess) return 1;
    int *out; CK(hipMalloc(&out, 2 * sizeof(int)));
    hipLaunchKernelGGL(walk, dim3(1), dim3(1), 0, 0, (Node *)va, out);
    CK(hipDeviceSynchronize());
    int res[2]; CK(hipMemcpy(res, out, sizeof(res), hipMemcpyDeviceToHost));
    printf("kernel walked %d nodes, sum %d (expected 100, 5050)\n", res[1], res[0]);
    // Host side still sees host memory: change it, the device copy must not change.
    nodes[0].value = 1000;
    hipLaunchKernelGGL(walk, dim3(1), dim3(1), 0, 0, (Node *)va, out);
    CK(hipDeviceSynchronize());
    CK(hipMemcpy(res, out, sizeof(res), hipMemcpyDeviceToHost));
    printf("after a host-only change: device sum %d (5050 = separate copies), host value %d\n", res[0], nodes[0].value);
    bool ok = res[0] == 5050 && res[1] == 100;
    printf("%s\n", ok ? "PROBE OK: one virtual address, host and device copies, pointers valid on both"
                      : "PROBE FAILED");
    return ok ? 0 : 1;
}
