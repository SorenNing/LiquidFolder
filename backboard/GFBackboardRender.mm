#import "GFBackboardRender.h"
#import "GFTheseusClearRenderer.h"
#import "GFFolderIPC.h"
#import <os/lock.h>
#include <notify.h>
#include <string.h>
#include <stdio.h>

namespace {

static GFBackboardRenderBindings gBindings{};
static bool gConfigured = false;
static os_unfair_lock gNotifyLock = OS_UNFAIR_LOCK_INIT;
static int gStateTokens[GF_FOLDER_MAX_SLOTS] = {};
static bool gStateRegistered[GF_FOLDER_MAX_SLOTS] = {};
static bool gHasCachedGeometry[GF_FOLDER_MAX_SLOTS] = {};
static GFFolderGeometryState gCachedGeometry[GF_FOLDER_MAX_SLOTS] = {};

struct RenderCall {
    void *self;
    void *filter;
    uintptr_t opaque2;
    void *context;
    float opacity;
    void *surface;
    float scale;
    uintptr_t flags;
    uintptr_t tail0;
    uintptr_t tail1;
    uintptr_t tail2;
    bool legacy;
    double opaqueD2;
};

template <typename T>
static T ReadField(const void *base, ptrdiff_t offset) {
    T value{};
    if (base && offset >= 0) memcpy(&value, (const char *)base + offset, sizeof(T));
    return value;
}

static id ReadObjCField(const void *base, ptrdiff_t offset) {
    if (!base || offset < 0) return nil;
    uintptr_t raw = ReadField<uintptr_t>(base, offset);
    if (raw < 0x10000u) return nil;
    return (__bridge id)(void *)raw;
}

static bool DimensionMatches(NSUInteger source, NSUInteger destination) {
    if (source < 2 || destination < 2) return false;
    return destination >= source
        ? ((destination - source <= 192) && (destination <= source * 2))
        : (source - destination <= 64);
}

static GFFolderGeometryState ReadFolderGeometry(uint32_t slot) {
    GFFolderGeometryState empty{};
    if (slot >= GF_FOLDER_MAX_SLOTS) return empty;
    os_unfair_lock_lock(&gNotifyLock);
    if (!gStateRegistered[slot]) {
        char name[128];
        snprintf(name, sizeof(name), GF_FOLDER_STATE_SLOT_PREFIX "%u", slot);
        int token = -1;
        if (notify_register_check(name, &token) == NOTIFY_STATUS_OK) {
            gStateTokens[slot] = token;
            gStateRegistered[slot] = true;
        }
    }
    int token = gStateRegistered[slot] ? gStateTokens[slot] : -1;
    if (token < 0) { os_unfair_lock_unlock(&gNotifyLock); return empty; }
    int changed = 0;
    if (gHasCachedGeometry[slot] &&
        notify_check(token, &changed) == NOTIFY_STATUS_OK && changed == 0) {
        GFFolderGeometryState cached = gCachedGeometry[slot];
        os_unfair_lock_unlock(&gNotifyLock);
        return cached;
    }
    uint64_t packed = 0;
    bool ok = notify_get_state(token, &packed) == NOTIFY_STATUS_OK;
    GFFolderGeometryState decoded = ok ? GFFolderUnpackGeometryState(packed) : empty;
    gCachedGeometry[slot] = decoded;
    gHasCachedGeometry[slot] = ok;
    os_unfair_lock_unlock(&gNotifyLock);
    return decoded;
}

static void RunStockPass(const RenderCall &a) {
    if (a.legacy && gBindings.previousRender14) {
        gBindings.previousRender14(a.self, a.filter, a.opaque2, a.context, a.opacity,
                                   a.surface, 0.0f, a.opaqueD2, a.tail0, a.tail1, a.tail2);
    } else if (gBindings.previousRender13) {
        gBindings.previousRender13(a.self, a.filter, a.opaque2, a.context, a.opacity,
                                   a.surface, 0.0f, a.flags, a.tail0, a.tail1, a.tail2);
    }
}

static void ExecuteRender(const RenderCall &a) {
    if (!gConfigured) {
        RunStockPass(a);
        return;
    }
    const GFBackboardRenderLayout &layout = gBindings.layout;
    if (layout.commandBufferOffset < 0 || layout.sourceTextureOffset < 0 ||
        layout.destinationTextureOffset < 0 || layout.contextDestinationOffset < 0) {
        RunStockPass(a);
        return;
    }

    id<MTLCommandBuffer> initialCommand = ReadObjCField(a.context, layout.commandBufferOffset);
    id<MTLTexture> source = ReadObjCField(a.surface, layout.sourceTextureOffset);
    if (!initialCommand || !source) {
        RunStockPass(a);
        GFBackboardDisableAfterRenderFailure();
        return;
    }

    uint32_t atom = a.filter ? ReadField<uint32_t>(a.filter, layout.filterAtomOffset) : 0;
    GFBackboardRoute route{};
    if (!gBindings.lookupRoute || !gBindings.lookupRoute(atom, &route)) {
        RunStockPass(a);
        return;
    }

    // Run stock pass at scale=0 to let QuartzCore allocate and bind the destination surface.
    RunStockPass(a);

    void *destSurface = ReadField<void *>(a.context, layout.contextDestinationOffset);
    if ((uintptr_t)destSurface < 0x10000u) { GFBackboardDisableAfterRenderFailure(); return; }
    id<MTLTexture> destination = ReadObjCField(destSurface, layout.destinationTextureOffset);
    id<MTLCommandBuffer> command = ReadObjCField(a.context, layout.commandBufferOffset);
    id<MTLDevice> device = source.device;
    if (!destination || !command || !device || destination.device != device ||
        !DimensionMatches(source.width, destination.width) ||
        !DimensionMatches(source.height, destination.height) ||
        !(destination.usage & MTLTextureUsageRenderTarget) || !gBindings.stopEncoders) {
        GFBackboardDisableAfterRenderFailure(); return;
    }

    gBindings.stopEncoders(a.context);
    command = ReadObjCField(a.context, layout.commandBufferOffset);
    if (!command) { GFBackboardDisableAfterRenderFailure(); return; }

    GFFolderGeometryState geometry = ReadFolderGeometry(route.slot);
    if (!geometry.valid) return; // retired route, not a renderer fault
    if (!GFTheseusRenderToDestination(device, nil, command, source, destination, &geometry, route.isDark)) {
        GFBackboardDisableAfterRenderFailure(); return;
    }
    [command addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        if (completed.status == MTLCommandBufferStatusError) GFBackboardDisableAfterRenderFailure();
    }];
}

} // namespace

GFBackboardRenderLayout GFBackboardLayoutForOS(unsigned major, ptrdiff_t commandBufferOffset) {
    GFBackboardRenderLayout layout{};
    layout.filterAtomOffset = major < 15 ? 0x14 : 0x18;
    layout.sourceTextureOffset = major < 17 ? 0x58 : 0x60;
    layout.destinationTextureOffset = layout.sourceTextureOffset;
    layout.contextDestinationOffset = major == 16 ? 0x110 : ((major >= 18 || major == 15) ? 0x108 : 0xf8);
    layout.commandBufferOffset = commandBufferOffset;
    return layout;
}

bool GFBackboardRenderConfigure(const GFBackboardRenderBindings *bindings) {
    if (!bindings || !bindings->lookupRoute || !bindings->stopEncoders) return false;
    if (!bindings->previousRender13 && !bindings->previousRender14) return false;
    if (bindings->layout.filterAtomOffset < 0 ||
        bindings->layout.sourceTextureOffset < 0 ||
        bindings->layout.destinationTextureOffset < 0 ||
        bindings->layout.contextDestinationOffset < 0 ||
        bindings->layout.commandBufferOffset < 0) return false;
    gBindings = *bindings;
    gConfigured = true;
    return true;
}

void GFBackboardRender13(void *self, void *filter, uintptr_t opaque2, void *context,
                         float opacity, void *sourceSurface, float scale, uintptr_t flags,
                         uintptr_t opaque6, uintptr_t opaque7, uintptr_t opaque8) {
    @autoreleasepool {
        ExecuteRender({self, filter, opaque2, context, opacity, sourceSurface, scale,
                       flags, opaque6, opaque7, opaque8, false, 0.0});
    }
}

void GFBackboardRender14(void *self, void *filter, uintptr_t opaque2, void *context,
                         float opacity, void *sourceSurface, float scale, double opaqueD2,
                         uintptr_t opaque5, uintptr_t opaque6, uintptr_t opaque7) {
    @autoreleasepool {
        ExecuteRender({self, filter, opaque2, context, opacity, sourceSurface, scale,
                       0, opaque5, opaque6, opaque7, true, opaqueD2});
    }
}

void GFBackboardRenderShutdown(void) {
    gConfigured = false;
    os_unfair_lock_lock(&gNotifyLock);
    for (int i = 0; i < GF_FOLDER_MAX_SLOTS; ++i) {
        if (gStateRegistered[i] && gStateTokens[i] >= 0) notify_cancel(gStateTokens[i]);
        gStateRegistered[i] = false;
        gStateTokens[i] = -1;
        gHasCachedGeometry[i] = false;
    }
    os_unfair_lock_unlock(&gNotifyLock);
    GFTheseusRendererShutdown();
    memset(&gBindings, 0, sizeof(gBindings));
}
