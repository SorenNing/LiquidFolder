"""Backend frame-failure recovery contracts and a real-entry-point macOS fixture.

Run: python3 tests/test_backend_lifecycle.py
Only Darwin compiles/runs the temporary Objective-C++ fixture (not the project).
Other platforms still run the source contracts and fixture-generation checks.
No Metal GPU, live notify service, network, or third-party Python modules needed.
"""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "backboard/GFBackboardRender.mm"
NATIVE_SKIP = (
    "SKIP: native Objective-C++ execution requires Darwin/macOS Foundation, Metal "
    "and the Apple SDK; Linux cannot execute MacFoundation. "
    "Static contracts and fixture generation still run."
)

# The production implementation is included, never copied or rewritten. NSObject
# doubles deliberately implement only selectors used by ExecuteRender; no GPU is
# created and no Metal protocols with hundreds of unrelated methods are adopted.
NATIVE_FIXTURE = r'''#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <notify.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vector>
#include "GFFolderIPC.h"
// Import first, then override without a macro-redefinition warning. Diagnostics
// deliberately encounter ENOTDIR; logging failures must not affect rendering.
#undef GF_FOLDER_RENDER_DIAGNOSTIC_PATH
#define GF_FOLDER_RENDER_DIAGNOSTIC_PATH "/dev/null/gf-backend-lifecycle.json"

static const char *gCase = "startup";
static void GFCheck(bool ok, const char *expression, int line) {
    if (!ok) {
        fprintf(stderr, "FAIL [%s] line %d: %s\n", gCase, line, expression);
        exit(1);
    }
}
#define CHECK(x) GFCheck(!!(x), #x, __LINE__)

static uint64_t gPacked[GF_FOLDER_MAX_SLOTS] = {};
static bool gChanged[GF_FOLDER_MAX_SLOTS] = {};
static bool gReadFails[GF_FOLDER_MAX_SLOTS] = {};
static unsigned gReads[GF_FOLDER_MAX_SLOTS] = {};
static unsigned gReadyWrites = 0, gReadyPosts = 0;
static uint32_t GFSlotForToken(int token) {
    CHECK(token > 0 && token <= (int)GF_FOLDER_MAX_SLOTS);
    return (uint32_t)(token - 1);
}
static uint32_t GFMockRegister(const char *name, int *token) {
    const size_t n = strlen(GF_FOLDER_STATE_SLOT_PREFIX);
    CHECK(strncmp(name, GF_FOLDER_STATE_SLOT_PREFIX, n) == 0);
    char *end = nullptr;
    unsigned long slot = strtoul(name + n, &end, 10);
    CHECK(end != name + n && *end == '\0' && slot < GF_FOLDER_MAX_SLOTS);
    *token = (int)slot + 1;
    return NOTIFY_STATUS_OK;
}
static uint32_t GFMockCheck(int token, int *changed) {
    uint32_t slot = GFSlotForToken(token);
    *changed = gChanged[slot] ? 1 : 0;
    gChanged[slot] = false;
    return NOTIFY_STATUS_OK;
}
static uint32_t GFMockGet(int token, uint64_t *state) {
    uint32_t slot = GFSlotForToken(token);
    ++gReads[slot];
    if (gReadFails[slot]) return NOTIFY_STATUS_FAILED;
    *state = gPacked[slot];
    gChanged[slot] = false;
    return NOTIFY_STATUS_OK;
}
static uint32_t GFMockCancel(int token) {
    (void)GFSlotForToken(token);
    return NOTIFY_STATUS_OK;
}
// A rendering frame is a read-only IPC consumer. Catch attempted publication,
// even if a future implementation adds direct notify writes instead of a helper.
static uint32_t GFMockSet(int, uint64_t) { ++gReadyWrites; return NOTIFY_STATUS_OK; }
static uint32_t GFMockPost(const char *) { ++gReadyPosts; return NOTIFY_STATUS_OK; }
#define notify_register_check GFMockRegister
#define notify_check GFMockCheck
#define notify_get_state GFMockGet
#define notify_cancel GFMockCancel
#define notify_set_state GFMockSet
#define notify_post GFMockPost
#include "GFBackboardRender.mm"
#undef notify_register_check
#undef notify_check
#undef notify_get_state
#undef notify_cancel
#undef notify_set_state
#undef notify_post

static unsigned gRenderCalls = 0, gStockCalls = 0, gStopCalls = 0;
static unsigned gShutdownCalls = 0, gTextureReads = 0;
static BOOL gRenderResult = YES;
static bool gClearOnStop = false, gClearInStock = false;
static void *gStockDestination = nullptr;
static void *gStockSource = nullptr, *gStockCommand = nullptr, *gStopCommand = nullptr;
static bool gReplaceSource = false;

@interface GFMockDevice : NSObject
@end
@implementation GFMockDevice
@end

@interface GFMockTexture : NSObject {
@public
    NSUInteger testWidth, testHeight;
    MTLTextureUsage testUsage;
    id<MTLDevice> testDevice;
}
- (NSUInteger)width;
- (NSUInteger)height;
- (MTLTextureUsage)usage;
- (MTLPixelFormat)pixelFormat;
- (id<MTLDevice>)device;
@end
@implementation GFMockTexture
- (NSUInteger)width { ++gTextureReads; return testWidth; }
- (NSUInteger)height { ++gTextureReads; return testHeight; }
- (MTLTextureUsage)usage { ++gTextureReads; return testUsage; }
- (MTLPixelFormat)pixelFormat { ++gTextureReads; return MTLPixelFormatBGRA8Unorm; }
- (id<MTLDevice>)device { ++gTextureReads; return testDevice; }
@end

@interface GFMockCommand : NSObject
@property(nonatomic) MTLCommandBufferStatus status;
@property(nonatomic, strong) id<MTLDevice> device;
@property(nonatomic, strong) NSMutableArray *handlers;
- (void)addCompletedHandler:(MTLCommandBufferHandler)handler;
- (void)finishWithStatus:(MTLCommandBufferStatus)status;
- (NSError *)error;
@end
@implementation GFMockCommand
- (instancetype)init {
    if ((self = [super init])) {
        _status = MTLCommandBufferStatusNotEnqueued;
        _handlers = [NSMutableArray new];
    }
    return self;
}
- (void)addCompletedHandler:(MTLCommandBufferHandler)handler {
    CHECK(handler != nil);
    [_handlers addObject:[handler copy]];
}
- (void)finishWithStatus:(MTLCommandBufferStatus)status {
    self.status = status;
    NSArray *pending = [_handlers copy];
    [_handlers removeAllObjects];
    for (id item in pending) {
        MTLCommandBufferHandler handler = (MTLCommandBufferHandler)item;
        handler((id<MTLCommandBuffer>)self);
    }
}
- (NSError *)error {
    return self.status == MTLCommandBufferStatusError
        ? [NSError errorWithDomain:@"GFMockCommand" code:1 userInfo:nil] : nil;
}
@end

struct GFFilterMemory { uintptr_t padding; uint32_t atom; };
struct GFSurfaceMemory { uintptr_t padding[2]; void *texture; };
struct GFContextMemory { uintptr_t padding; void *command; void *destination; };
struct GFObservation {
    void *command, *source, *destination;
    GFFolderGeometryState geometry;
    bool isDark;
};
static std::vector<GFObservation> gObservations;

// Definitions intentionally follow the real implementation/header. No stub or
// reference to the removed process-lifetime disable function is required.
extern "C" BOOL GFTheseusRenderToDestination(
    id<MTLDevice> device, id<MTLLibrary> library, id<MTLCommandBuffer> command,
    id<MTLTexture> source, id<MTLTexture> destination,
    const GFFolderGeometryState *geometry, bool isDark) {
    CHECK(device && !library && command && source && destination);
    CHECK(geometry && geometry->valid);
    ++gRenderCalls;
    gObservations.push_back({(__bridge void *)command, (__bridge void *)source,
                             (__bridge void *)destination, *geometry, isDark});
    return gRenderResult;
}
extern "C" void GFTheseusRendererShutdown(void) { ++gShutdownCalls; }

static bool GFLookup(uint32_t atom, GFBackboardRoute *out) {
    if (atom == 101) { *out = {3, false}; return true; }
    if (atom == 202) { *out = {17, true}; return true; }
    return false;
}
static void GFStock(void *, void *, uintptr_t, void *context, float,
                    void *surface, float scale, uintptr_t, uintptr_t, uintptr_t, uintptr_t) {
    CHECK(scale == 0.0f);
    ++gStockCalls;
    GFContextMemory *memory = (GFContextMemory *)context;
    memory->destination = gStockDestination;
    if (gStockCommand) memory->command = gStockCommand;
    if (gReplaceSource) ((GFSurfaceMemory *)surface)->texture = gStockSource;
    if (gClearInStock) memory->command = nullptr;
}
static void GFStop(void *context) {
    ++gStopCalls;
    if (gStopCommand) ((GFContextMemory *)context)->command = gStopCommand;
    if (gClearOnStop) ((GFContextMemory *)context)->command = nullptr;
}
static void GFSetGeometry(uint32_t slot, float width, bool dark) {
    gPacked[slot] = GFFolderPackGeometryState(width, 80, 12, 2, dark, false);
    gChanged[slot] = true;
}
static void GFAvailable(void) {
    CHECK(gConfigured);
    CHECK(gShutdownCalls == 0);
    CHECK(gReadyWrites == 0 && gReadyPosts == 0);
}
''' 


def fixture_source():
    """Return the complete native fixture without touching production sources."""
    return NATIVE_FIXTURE + NATIVE_CASES

NATIVE_CASES = r'''
struct GFFixture {
    GFMockDevice *__strong device = [GFMockDevice new];
    GFMockDevice *__strong otherDevice = [GFMockDevice new];
    GFMockTexture *__strong source = [GFMockTexture new];
    GFMockTexture *__strong destination = [GFMockTexture new];
    GFMockCommand *__strong command = nil;
    GFFilterMemory filter{};
    GFSurfaceMemory sourceSurface{}, destinationSurface{};
    GFContextMemory context{};
    uint32_t slot;
    bool produceDestination = true;
    explicit GFFixture(uint32_t s = 3) : slot(s) { restore(); }
    void restore() {
        command = [GFMockCommand new];
        command.device = (id<MTLDevice>)device;
        source->testWidth = destination->testWidth = 256;
        source->testHeight = destination->testHeight = 192;
        source->testUsage = MTLTextureUsageShaderRead;
        destination->testUsage = MTLTextureUsageRenderTarget;
        source->testDevice = destination->testDevice = (id<MTLDevice>)device;
        sourceSurface.texture = (__bridge void *)source;
        destinationSurface.texture = (__bridge void *)destination;
        context.command = (__bridge void *)command;
        context.destination = nullptr; // stock must bind it on every frame
        filter.atom = slot == 3 ? 101 : 202;
        produceDestination = true;
        gClearOnStop = gClearInStock = gReplaceSource = false;
        gStockSource = gStockCommand = gStopCommand = nullptr;
        gRenderResult = YES;
        gBindings.stopEncoders = GFStop;
    }
    void run() {
        unsigned stockBefore = gStockCalls;
        gStockDestination = produceDestination ? &destinationSurface : nullptr;
        RenderCall call{};
        call.filter = &filter;
        call.context = &context;
        call.surface = &sourceSurface;
        call.opacity = 1.0f;
        call.scale = 1.0f;
        ExecuteRender(call); // actual static production entry point
        CHECK(gStockCalls == stockBefore + 1);
        GFAvailable();
    }
    void expectRender() {
        unsigned before = gRenderCalls, stops = gStopCalls;
        run();
        CHECK(gRenderCalls == before + 1);
        CHECK(gStopCalls == stops + 1);
        const GFObservation &last = gObservations.back();
        CHECK(last.command == (__bridge void *)command);
        CHECK(last.source == (__bridge void *)source);
        CHECK(last.destination == (__bridge void *)destination);
        CHECK(last.geometry.widthPt == (slot == 3 ? 120.0f : 220.0f));
        CHECK(last.geometry.heightPt == 80.0f && last.geometry.screenScale == 2.0f);
        CHECK(last.isDark == (slot == 17));
    }
};

template <typename Mutation>
static void GFFault(const char *name, Mutation mutate,
                    unsigned attemptedRenders = 0, unsigned expectedStops = 0) {
    gCase = name;
    GFFixture fixture;
    unsigned before = gRenderCalls, stops = gStopCalls;
    mutate(fixture);
    fixture.run();
    CHECK(gRenderCalls == before + attemptedRenders);
    CHECK(gStopCalls == stops + expectedStops);
    // Do not configure/reset/shutdown the backend, or change its IPC readiness.
    // Repair only this frame's input. The *immediately next* frame must encode.
    fixture.restore();
    fixture.expectRender();
    printf("PASS transient: %s\n", name);
}

static void GFUnknownUsageAndResourceTiming() {
    gCase = "unknown_usage_and_post_stock_resources";
    GFFixture fixture;
    fixture.source->testUsage = MTLTextureUsageUnknown;
    fixture.expectRender();
    fixture.restore();
    fixture.destination->testUsage = MTLTextureUsageUnknown;
    fixture.expectRender();
    fixture.source->testUsage = MTLTextureUsageUnknown;
    fixture.expectRender();
    fixture.restore();
    GFMockTexture *replacementSource = [GFMockTexture new];
    replacementSource->testWidth = 256; replacementSource->testHeight = 192;
    replacementSource->testUsage = MTLTextureUsageUnknown;
    replacementSource->testDevice = (id<MTLDevice>)fixture.device;
    GFMockCommand *replacementCommand = [GFMockCommand new];
    replacementCommand.device = (id<MTLDevice>)fixture.device;
    gReplaceSource = true;
    gStockSource = (__bridge void *)replacementSource;
    gStockCommand = (__bridge void *)replacementCommand;
    fixture.run();
    CHECK(gObservations.back().source == (__bridge void *)replacementSource);
    CHECK(gObservations.back().command == (__bridge void *)replacementCommand);
    CHECK(fixture.command.handlers.count == 0 && replacementCommand.handlers.count == 1);
    fixture.restore();
    gStopCommand = (__bridge void *)replacementCommand;
    fixture.run();
    CHECK(gObservations.back().command == (__bridge void *)replacementCommand);
    fixture.restore();
    fixture.expectRender();
    puts("PASS unknown_usage_and_post_stock_resources");
}

static void GFCompletionError() {
    gCase = "command_completion_error";
    GFFixture fixture;
    fixture.expectRender();
    GFMockCommand *failedCommand = fixture.command;
    CHECK(failedCommand.handlers.count == 1);
    [failedCommand finishWithStatus:MTLCommandBufferStatusError];
    CHECK(failedCommand.status == MTLCommandBufferStatusError);
    GFAvailable();
    fixture.restore();
    fixture.expectRender();
    // Keep a genuinely pending handler while a newer command renders first.
    GFMockCommand *lateCommand = fixture.command;
    CHECK(lateCommand.handlers.count == 1);
    fixture.restore();
    fixture.expectRender();
    [lateCommand finishWithStatus:MTLCommandBufferStatusError];
    GFAvailable();
    fixture.restore();
    fixture.expectRender();
    puts("PASS command_completion_error");
}

static void GFSlotsAndRetirement() {
    gCase = "independent_slots_and_retired_geometry";
    GFFixture first(3), second(17);
    unsigned before = gRenderCalls;
    first.sourceSurface.texture = nullptr;
    first.run();
    CHECK(gRenderCalls == before);
    second.expectRender();
    first.restore();
    first.expectRender();
    CHECK(gStateRegistered[3] && gStateRegistered[17]);
    CHECK(gStateTokens[3] != gStateTokens[17]);
    CHECK(gCachedGeometry[3].widthPt == 120.0f);
    CHECK(gCachedGeometry[17].widthPt == 220.0f);

    // Invalidate previously cached geometry through the same notify path that
    // production uses. A retired route is stock-only, not a renderer failure.
    gPacked[3] = 0;
    gChanged[3] = true;
    unsigned reads = gReads[3];
    before = gRenderCalls;
    unsigned stops = gStopCalls, textureReads = gTextureReads;
    first.run();
    CHECK(gRenderCalls == before && gStopCalls == stops);
    CHECK(gTextureReads == textureReads);
    CHECK(gReads[3] == reads + 1 && !gCachedGeometry[3].valid);
    second.expectRender();

    // Cached-invalid geometry must still short-circuit before touching Metal.
    first.sourceSurface.texture = nullptr;
    first.context.command = nullptr;
    first.produceDestination = false;
    before = gRenderCalls;
    stops = gStopCalls;
    reads = gReads[3];
    first.run();
    CHECK(gRenderCalls == before && gStopCalls == stops);
    CHECK(gReads[3] == reads); // unchanged notify state uses cached retirement
    second.expectRender();

    GFSetGeometry(3, 120, false);
    first.restore();
    first.expectRender();
    CHECK(gCachedGeometry[3].valid);
    puts("PASS independent_slots_and_retired_geometry");
}

static void GFStableAtomThemeAndIPCFailure() {
    gCase="stable_atom_live_theme_and_ipc_error";
    GFFixture fixture(3);
    fixture.expectRender();
    GFSetGeometry(3,120,true); // same light.v0 route; shared geometry is dark
    fixture.run();
    CHECK(gObservations.back().isDark);
    CHECK(gObservations.back().geometry.isDark);
    gReadFails[3]=true; gChanged[3]=true;
    unsigned before=gRenderCalls;
    fixture.run();
    CHECK(gRenderCalls==before+1);
    CHECK(gObservations.back().isDark); // failed read cannot blank a live route
    gReadFails[3]=false;
    GFSetGeometry(3,120,false);
    fixture.expectRender();
    puts("PASS stable_atom_live_theme_and_ipc_error");
}
int main() {
    @autoreleasepool {
        GFBackboardRenderBindings bindings{};
        bindings.layout.filterAtomOffset = offsetof(GFFilterMemory, atom);
        bindings.layout.sourceTextureOffset = offsetof(GFSurfaceMemory, texture);
        bindings.layout.destinationTextureOffset = offsetof(GFSurfaceMemory, texture);
        bindings.layout.contextDestinationOffset = offsetof(GFContextMemory, destination);
        bindings.layout.commandBufferOffset = offsetof(GFContextMemory, command);
        bindings.previousRender13 = GFStock;
        bindings.stopEncoders = GFStop;
        bindings.lookupRoute = GFLookup;
        CHECK(GFBackboardRenderConfigure(&bindings)); // only configure call
        GFSetGeometry(3, 120, false);
        GFSetGeometry(17, 220, true);
        GFFixture baseline;
        baseline.expectRender();
        puts("PASS baseline");

        GFFault("nil_source", [](GFFixture &f) { f.sourceSurface.texture = nullptr; });
        GFFault("nil_initial_command", [](GFFixture &f) { f.context.command = nullptr; });
        GFFault("nil_destination_surface", [](GFFixture &f) { f.produceDestination = false; });
        GFFault("nil_destination_texture", [](GFFixture &f) { f.destinationSurface.texture = nullptr; });
        GFFault("width_mismatch", [](GFFixture &f) { f.destination->testWidth = 1024; });
        GFFault("height_mismatch", [](GFFixture &f) { f.destination->testHeight = 1024; });
        GFFault("undersized_dimension", [](GFFixture &f) { f.destination->testWidth = 1; });
        GFFault("usage_mismatch", [](GFFixture &f) { f.destination->testUsage = MTLTextureUsageShaderRead; });
        GFFault("source_usage_mismatch", [](GFFixture &f) { f.source->testUsage = MTLTextureUsageRenderTarget; });
        GFFault("nil_source_after_stock", [](GFFixture &) { gReplaceSource = true; });
        GFFault("nil_destination_device", [](GFFixture &f) { f.destination->testDevice = nil; });
        GFFault("command_device_mismatch", [](GFFixture &f) { f.command.device = (id<MTLDevice>)f.otherDevice; });
        GFFault("command_state_unavailable", [](GFFixture &f) { f.command.status = MTLCommandBufferStatusCommitted; }, 0, 1);
        GFFault("stop_encoder_unavailable", [](GFFixture &) { gBindings.stopEncoders = nullptr; });
        GFFault("device_mismatch", [](GFFixture &f) { f.destination->testDevice = (id<MTLDevice>)f.otherDevice; });
        GFFault("nil_source_device", [](GFFixture &f) { f.source->testDevice = nil; });
        GFFault("nil_command_after_stock", [](GFFixture &) { gClearInStock = true; });
        GFFault("nil_command_after_stop", [](GFFixture &) { gClearOnStop = true; }, 0, 1);
        GFFault("render_returns_NO", [](GFFixture &) { gRenderResult = NO; }, 1, 1);
        GFUnknownUsageAndResourceTiming();
        GFCompletionError();
        GFSlotsAndRetirement();
        GFStableAtomThemeAndIPCFailure();
        GFAvailable();
        GFBackboardRenderShutdown();
        CHECK(!gConfigured && gShutdownCalls == 1);
        CHECK(gReadyWrites == 0 && gReadyPosts == 0);
        puts("PASS backend lifecycle: ready_writes=0 ready_posts=0");
    }
    return 0;
}
'''

TRANSIENT_CASES = (
    "nil_source", "nil_initial_command", "nil_destination_surface",
    "nil_destination_texture", "width_mismatch", "height_mismatch",
    "undersized_dimension", "usage_mismatch", "source_usage_mismatch", "device_mismatch",
    "nil_destination_device", "command_device_mismatch", "command_state_unavailable",
    "stop_encoder_unavailable", "nil_source_after_stock",
    "nil_source_device", "nil_command_after_stock", "nil_command_after_stop",
    "render_returns_NO",
)


def _without_comments(text):
    return re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)


def _execute_body(source):
    start = re.search(r"static\s+void\s+ExecuteRender\s*\([^)]*\)\s*\{", source)
    if not start:
        raise AssertionError("production ExecuteRender definition missing")
    depth = 1
    pos = start.end()
    end = pos
    while end < len(source) and depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    if depth:
        raise AssertionError("unbalanced ExecuteRender body")
    return source[pos:end - 1]


class BackendLifecycle(unittest.TestCase):
    def test_frame_failures_cannot_disable_backend_or_publish_ready(self):
        source = _without_comments(RENDER.read_text())
        self.assertNotIn("GFBackboardDisableAfterRenderFailure", source)
        for forbidden in ("PublishReadyState", "GF_FOLDER_READY_OFF",
                          "GF_FOLDER_BACKBOARD_READY_STATE", "GF_FOLDER_BACKBOARD_READY_NOTIFY",
                          "notify_set_state", "notify_post"):
            self.assertNotIn(forbidden, source, "rendering must not publish readiness")
        body = _execute_body(source)
        self.assertNotRegex(body, r"\bgConfigured\s*=")
        self.assertNotIn("GFBackboardRenderShutdown", body)
        self.assertNotIn("GFTheseusRendererShutdown", body)
        self.assertIn("GFRenderDiagnostic", source)
        self.assertIn("MTLCommandBufferStatusError", body)

    def test_retired_geometry_is_stock_only_before_metal_validation(self):
        body = _execute_body(_without_comments(RENDER.read_text()))
        geometry = re.search(r"ReadFolderGeometry\s*\(\s*route\.slot\s*\)", body)
        self.assertIsNotNone(geometry)
        lookup = body.index("lookupRoute")
        first_object_read = body.index("ReadObjCField")
        self.assertLess(lookup, geometry.start())
        self.assertLess(geometry.start(), first_object_read)
        invalid = re.search(r"if\s*\(\s*!geometry\.valid\s*\)\s*\{([^{}]*)\}", body)
        self.assertIsNotNone(invalid, "retirement must have an explicit stock-return branch")
        self.assertLess(geometry.start(), invalid.start())
        self.assertLess(invalid.end(), first_object_read)
        self.assertRegex(invalid.group(1), r"RunStockPass\s*\(\s*a\s*\)\s*;\s*return\s*;")
        self.assertNotIn("GFRenderDiagnostic", invalid.group(1))

    def test_unknown_usage_and_bounded_scalar_diagnostics(self):
        renderer = (ROOT / "backboard/GFTheseusClearRenderer.mm").read_text()
        backend = RENDER.read_text()
        for field in ("sourceTexture", "destinationTexture"):
            self.assertRegex(renderer, rf"{field}\.usage\s*!=\s*MTLTextureUsageUnknown\s*&&")
        for field in ("source", "destination"):
            self.assertRegex(backend, rf"snapshot\.{field}\.usage\s*!=\s*MTLTextureUsageUnknown\s*&&")
        for name in ("destination-texture-unavailable", "command-after-stock-unavailable",
                     "source-device-unavailable", "texture-device-mismatch", "texture-dimensions",
                     "source-usage", "destination-usage", "stop-encoder-unavailable"):
            self.assertIn('"' + name + '"', backend)
        self.assertNotIn('"texture-compatibility"', backend)
        self.assertIn('@"version": @"0.1.4"', backend)
        self.assertIn("recorded[GF_FOLDER_MAX_SLOTS]", backend)
        self.assertIn("count < limit", backend)
        self.assertIn("? 8 : 64", backend)
        snapshot = backend.split("struct GFRenderSnapshot {", 1)[1].split("};", 1)[0]
        self.assertNotIn("id<", snapshot)
        self.assertNotIn("*", snapshot)
        for field in ("width", "height", "pixelFormat", "usage", "geometry", "time", "slot"):
            self.assertIn('@"' + field + '"', backend)
        self.assertIn("PASS unknown_usage_and_post_stock_resources", fixture_source())

    def test_fixture_generation_and_coverage(self):
        source = fixture_source()
        self.assertEqual(source, fixture_source(), "fixture must be deterministic")
        self.assertEqual(source.count('#include "GFBackboardRender.mm"'), 1)
        self.assertNotRegex(source, r"static\s+void\s+ExecuteRender\s*\(")
        self.assertNotIn("GFBackboardDisableAfterRenderFailure", source)
        self.assertEqual(source.count("CHECK(GFBackboardRenderConfigure(&bindings))"), 1)
        for name in TRANSIENT_CASES:
            self.assertIn('GFFault("' + name + '"', source)
        for marker in ("fixture.restore();\n    fixture.expectRender();",
                       "MTLCommandBufferStatusError", "gPacked[3] = 0;",
                       "GFMockPost", "GFMockSet", "ExecuteRender(call)",
                       "gTextureReads == textureReads"):
            self.assertIn(marker, source)
        with tempfile.TemporaryDirectory(prefix="gf-lifecycle-generation-") as directory:
            path = Path(directory) / "fixture.mm"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(path.read_text(encoding="utf-8"), source)
        for relative in ("src/GFFolderIPC.h", "backboard/GFBackboardRender.h",
                         "backboard/GFTheseusClearRenderer.h"):
            self.assertTrue((ROOT / relative).is_file(), relative)

    @unittest.skipUnless(sys.platform == "darwin", NATIVE_SKIP)
    def test_native_execute_render_recovery(self):
        xcrun = shutil.which("xcrun")
        self.assertIsNotNone(xcrun, "Darwin CI requires Xcode command-line tools; do not silently skip")

        def run(command, timeout):
            try:
                result = subprocess.run(command, capture_output=True, text=True,
                                        timeout=timeout, check=False)
            except (OSError, subprocess.TimeoutExpired) as error:
                self.fail(f"native fixture command failed: {command!r}: {error}")
            self.assertEqual(result.returncode, 0,
                             f"command: {command!r}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}")
            return result.stdout

        compiler = run([xcrun, "--sdk", "macosx", "--find", "clang++"], 30).strip()
        sdk = run([xcrun, "--sdk", "macosx", "--show-sdk-path"], 30).strip()
        with tempfile.TemporaryDirectory(prefix="gf-backend-lifecycle-") as directory:
            fixture = Path(directory) / "fixture.mm"
            executable = Path(directory) / "fixture"
            fixture.write_text(fixture_source(), encoding="utf-8")
            run([compiler, "-std=c++17", "-fobjc-arc", "-fblocks", "-isysroot", sdk,
                 "-I", str(ROOT / "src"), "-I", str(ROOT / "backboard"),
                 str(fixture), "-framework", "Foundation", "-framework", "Metal",
                 "-o", str(executable)], 120)
            output = run([str(executable)], 30)
        for name in TRANSIENT_CASES:
            self.assertIn(f"PASS transient: {name}\n", output)
        for marker in ("PASS baseline", "PASS command_completion_error",
                       "PASS independent_slots_and_retired_geometry",
                       "PASS backend lifecycle: ready_writes=0 ready_posts=0"):
            self.assertIn(marker, output)
        print(output, end="", flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit-fixture", type=Path, metavar="PATH",
                        help="write native fixture without compiling/running (also on Linux)")
    options, remaining = parser.parse_known_args()
    if options.emit_fixture:
        options.emit_fixture.write_text(fixture_source(), encoding="utf-8")
        print(f"Emitted native fixture: {options.emit_fixture}")
        print(f"Syntax-check include paths: -I{ROOT / 'src'} -I{ROOT / 'backboard'}")
    else:
        unittest.main(argv=[sys.argv[0], *remaining], verbosity=2)
