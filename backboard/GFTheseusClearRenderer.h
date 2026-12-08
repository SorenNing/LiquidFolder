#pragma once
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <simd/simd.h>
#include <stddef.h>
#include <stdint.h>
#include "GFFolderIPC.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct GFTheseusBlurParams {
    simd_float2 texelSize;
    int32_t blurRadius;
    int32_t encodedAverage;
} GFTheseusBlurParams;

typedef struct GFTheseusQuadVertex {
    simd_float2 position;
    simd_float2 texCoord;
} GFTheseusQuadVertex;

typedef struct GFTheseusMergeShape {
    simd_float2 center;
    simd_float2 halfSize;
    float cornerRadius;
    float pad0;
    float pad1;
    float pad2;
} GFTheseusMergeShape;

typedef struct GFTheseusGlassParams {
    simd_float2 viewSize;
    float cornerRadius;
    float opacity;
    float edgeWidth;
    float iorFactor;
    float luminanceLift;
    float rimGlow;
    float lensRiseStart;
    float lensRiseEnd;
    float specularIntensity;
    float specularFocus;
    float lensFrost;
    float lensContour;
    float oppositeFalloff;
    float chromaticSpread;
    float mirrorMode;
    float bodyPole;
    simd_float2 stretchScale;
    simd_float2 shapePadding;
    float interiorSharpness;
    float magCenterY;
    simd_float4 tint;
    simd_float4 farSpecularColor;
    simd_float4 nearSpecularColor;
    simd_float4 tintWeights;
    simd_float4 mergeParams;
    simd_float4 lensLight;
    simd_float4 lensFall;
    simd_float4 bodyParams;
    simd_float4 tintParams;
    simd_float4 lensRim;
    simd_float4 lensRim2;
    simd_float4 lensRim3;
    simd_float4 lensRim4;
    simd_float4 lensRim5;
    simd_float4 lensRim6;
    simd_float4 lensRim7;
    simd_float4 lensRim8;
    simd_float4 lensRim9;
    simd_float4 shapeEdge;
    simd_float4 chainWarp;
    simd_float4 chainItems;
    simd_float4 chainSplit;
    simd_float4 chainInner;
    simd_float4 tintModel;
    simd_float4 glassRim;
    simd_float4 glassShadow;
    simd_float4 glassHighlight;
    simd_float4 glassScale;
    simd_float4 glassBlur;
    simd_float4 glassBlurOpacity;
    simd_float4 glassBlurSigma;
    simd_float4 glassFace;
    simd_float4 glassFaceFill;
    simd_float4 glassOuter;
    simd_float4 glassTintRed;
    simd_float4 glassTintGreen;
    simd_float4 glassTintBlue;
    simd_float4 bodyCurve[4];
    simd_float4 bodyCurveInfo;
    simd_float4 lens26;
    simd_float4 lens26Face;
    simd_float4 lens26BlurDistance;
    simd_float4 lens26BlurOpacity;
    simd_float4 lens26Blur;
    simd_float4 lens26Aberration;
    simd_float4 lens26AberrationAngle;
    simd_float4 lens26Shadow;
    simd_float4 lens26ShadowOffset;
    simd_float4 lens26Key0;
    simd_float4 lens26Key1;
    simd_float4 lens26Line;
    simd_float4 lens26Red0;
    simd_float4 lens26Green0;
    simd_float4 lens26Blue0;
    simd_float4 lens26Red1;
    simd_float4 lens26Green1;
    simd_float4 lens26Blue1;
    simd_float4 lens26Items;
    simd_float4 flexGlow;
    simd_float4 flexGlowCenter;
    simd_float4 flexBigRed;
    simd_float4 flexBigGreen;
    simd_float4 flexBigBlue;
} GFTheseusGlassParams;

#ifdef __cplusplus
static_assert(sizeof(GFTheseusBlurParams) == 16, "GaussianBlurParams must be 16 bytes");
static_assert(sizeof(GFTheseusQuadVertex) == 16, "QuadVertex must be 16 bytes");
static_assert(sizeof(GFTheseusMergeShape) == 32, "MergeShape must be 32 bytes");
static_assert(offsetof(GFTheseusGlassParams, tint) == 96, "GlassParams.tint must be at offset 96");
static_assert(sizeof(GFTheseusGlassParams) == 1152, "GlassParams must be 1152 bytes");
#endif

// GF_SURFACE_MAPPING_BEGIN
#if defined(__clang__)
#if __has_feature(nullability)
#define GF_NULLABLE _Nullable
#else
#define GF_NULLABLE
#endif
#else
#define GF_NULLABLE
#endif
// Resolve QuartzCore's source/destination surfaces safely across steady-state
// folders, blur-margin surfaces (src > dst such as 245x247 -> 194x194 and
// 983x1077 -> 887x970), padded destinations (dst > src such as 194x194 -> 245x247
// and 488x510 -> 510x510), open/close zoom morphs, and partial screen-edge
// scrolls, while strictly rejecting full-screen framebuffers (1293x2856),
// 1px/4px degenerate slivers, and wildly mismatched pooled textures (158x1464).
// Always samples sourceTexture (centered crop when src > dst); never reads destination.
typedef enum GFTheseusSurfaceStatus {
    GFTheseusSurfaceInvalid,
    GFTheseusSurfaceNeedsRegion,
    GFTheseusSurfaceLocal
} GFTheseusSurfaceStatus;

typedef struct GFTheseusSurfaceMapping {
    float widthPx, heightPx, pixelsPerPoint;
    bool cropSource;
    bool topLeftOrigin;
} GFTheseusSurfaceMapping;

static inline GFTheseusSurfaceStatus GFTheseusResolveSurface(
    uint64_t srcW, uint64_t srcH, uint64_t dstW, uint64_t dstH,
    const GFFolderGeometryState * GF_NULLABLE geometry, GFTheseusSurfaceMapping * GF_NULLABLE out) {
    if (out) *out = (GFTheseusSurfaceMapping){0, 0, 0, false, false};
    if (!srcW || !srcH || !dstW || !dstH ||
        srcW > 8192ULL || srcH > 8192ULL ||
        dstW > 8192ULL || dstH > 8192ULL) return GFTheseusSurfaceInvalid;

    const bool exactMatch = (srcW == dstW && srcH == dstH);
    const uint64_t diffW = srcW >= dstW ? (srcW - dstW) : (dstW - srcW);
    const uint64_t diffH = srcH >= dstH ? (srcH - dstH) : (dstH - srcH);
    const uint64_t minW = srcW < dstW ? srcW : dstW;
    const uint64_t minH = srcH < dstH ? srcH : dstH;
    const uint64_t maxW_pair = srcW > dstW ? srcW : dstW;
    const uint64_t maxH_pair = srcH > dstH ? srcH : dstH;
    const bool closePair = exactMatch || (
        diffW <= 128ULL && diffH <= 128ULL &&
        maxW_pair * 2ULL <= minW * 3ULL && maxH_pair * 2ULL <= minH * 3ULL);
    if (!closePair) return GFTheseusSurfaceNeedsRegion;

    uint64_t activeW = minW;
    uint64_t activeH = minH;
    bool topLeftOrigin = false;
    float scale = 3.0f;

    if (geometry && geometry->valid) {
        float gw = geometry->widthPt, gh = geometry->heightPt;
        if (!isfinite(gw) || !isfinite(gh) || gw < 1.0f || gh < 1.0f ||
            !isfinite(geometry->cornerRadiusPt) || geometry->cornerRadiusPt < 0.0f)
            return GFTheseusSurfaceInvalid;

        float geomScale = 3.0f;
        if (isfinite(geometry->screenScale) && geometry->screenScale >= 1.0f && geometry->screenScale <= 4.0f) {
            geomScale = geometry->screenScale;
        }

        // During desktop folder close settle, QuartzCore retains oversized
        // ~196..288px pooled animation textures (e.g. 201x198, 206x208, 245x245,
        // 244x251) for a 64x64@3 (192x192) small folder whose valid content sits
        // in the top-left (0, 0, 192, 192) while the right/bottom padding can be
        // zero-filled black. Clamp the entire +4..+96px band to top-left 192x192
        // so there is no gap between 192 and 216 where black padding leaks in.
        uint64_t geomPxW = (uint64_t)llroundf(gw * geomScale);
        uint64_t geomPxH = (uint64_t)llroundf(gh * geomScale);
        const bool oversizedW = (activeW >= geomPxW && activeW <= geomPxW + 96ULL);
        const bool oversizedH = (activeH >= geomPxH && activeH <= geomPxH + 96ULL);
        if (geomPxW >= 32ULL && geomPxH >= 32ULL && geomPxW <= 256ULL && geomPxH <= 256ULL &&
            oversizedW && oversizedH &&
            (activeW >= geomPxW + 4ULL || activeH >= geomPxH + 4ULL)) {
            activeW = geomPxW;
            activeH = geomPxH;
            topLeftOrigin = true;
        }
    }

    const bool cropSource = (srcW > activeW || srcH > activeH);
    float w = (float)activeW;
    float h = (float)activeH;

    if (geometry && geometry->valid) {
        float gw = geometry->widthPt, gh = geometry->heightPt;
        float geomScale = 3.0f;
        if (isfinite(geometry->screenScale) && geometry->screenScale >= 1.0f && geometry->screenScale <= 4.0f) {
            geomScale = geometry->screenScale;
        }

        // Reject degenerate thin slivers (e.g. 1x192, 4x192) of full-sized geometry
        // while still allowing true small-geometry local unit tests (e.g. 1x192@1).
        if ((w < 16.0f && gw > 8.0f) || (h < 16.0f && gh > 8.0f))
            return GFTheseusSurfaceNeedsRegion;
        if (!exactMatch && (srcW < 2ULL || srcH < 2ULL || dstW < 2ULL || dstH < 2ULL))
            return GFTheseusSurfaceNeedsRegion;

        // Hard upper bound on both active domain and destination: reject full-screen
        // framebuffers (e.g. 1293x2856) while allowing small folders zooming up to
        // expanded size (~959x1051 / 992x1088) and expanded folders themselves.
        float maxW = fmaxf(gw * geomScale * 1.35f + 64.0f, 1152.0f);
        float maxH = fmaxf(gh * geomScale * 1.35f + 64.0f, 1280.0f);
        if (w > maxW || h > maxH || (float)dstW > maxW || (float)dstH > maxH)
            return GFTheseusSurfaceNeedsRegion;

        float sx = w / gw;
        float sy = h / gh;
        float minAxisScale = fminf(sx, sy);
        float maxAxisScale = fmaxf(sx, sy);
        if (!isfinite(minAxisScale) || !isfinite(maxAxisScale) || maxAxisScale < 0.15f)
            return GFTheseusSurfaceNeedsRegion;
        // Allow partial screen-edge scroll crops (e.g. 387x510, 510x66 for 170x170@3)
        // when one axis stays near full scale and the cropped axis is >= 32px;
        // still reject uniform tiny downscales (1x1) and tiny thin slivers.
        if (minAxisScale < 0.15f && (w < 32.0f || h < 32.0f))
            return GFTheseusSurfaceNeedsRegion;

        // Track downscale during closing zoom; clamp upscale at native screenScale so
        // 64pt -> 959x1051 opening zoom and edge-scrolled pods keep crisp @3x rims.
        scale = fminf(maxAxisScale, geomScale);
    } else {
        if (!exactMatch && (srcW < 2ULL || srcH < 2ULL || dstW < 2ULL || dstH < 2ULL))
            return GFTheseusSurfaceNeedsRegion;
    }

    if (!isfinite(scale) || scale < 0.15f || scale > 4.0f)
        return GFTheseusSurfaceNeedsRegion;
    if (out) *out = (GFTheseusSurfaceMapping){w, h, scale, cropSource, topLeftOrigin};
    return GFTheseusSurfaceLocal;
}
// GF_SURFACE_MAPPING_END

NS_ASSUME_NONNULL_BEGIN

void GFTheseusBuildClearParams(float widthPx,
                               float heightPx,
                               float radiusPt,
                               float pixelsPerPoint,
                               bool isDark,
                               bool continuousCapsule,
                               bool hasCoarseBlur,
                               GFTheseusGlassParams *outParams);

void GFTheseusComputeBlurSpec(float pixelsPerPoint,
                              int32_t * _Nullable outDetailRadius,
                              float * _Nullable outDetailSigmaPx,
                              int32_t * _Nullable outCoarseRadius,
                              float * _Nullable outCoarseSigmaPx);

void GFTheseusComputeGaussianWeights(int32_t radius, float sigma, float *outWeights);

BOOL GFTheseusRenderToDestination(id<MTLDevice> device,
                                  id<MTLLibrary> _Nullable explicitLibrary,
                                  id<MTLCommandBuffer> commandBuffer,
                                  id<MTLTexture> sourceTexture,
                                  id<MTLTexture> destinationTexture,
                                  const GFFolderGeometryState * _Nullable geometry,
                                  bool isDark);

void GFTheseusRendererShutdown(void);

NS_ASSUME_NONNULL_END

#ifdef __cplusplus
}
#endif
