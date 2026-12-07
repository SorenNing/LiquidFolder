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
// Resolve QuartzCore's source/destination surfaces safely across steady-state,
// open/close zoom interpolation, App Library edge crops, and pooled surfaces
// whose backing texture is larger than the layer (e.g. 245x246 / 407x407 /
// 300x1464). When source and destination differ outside 16px-aligned padding,
// RunStockPass(scale=0) has already copied the exact aligned background region
// into destination, so copyDestinationAsSource=true blits destination into a
// dst-sized scratch source with zero UV stretching or region guessing.
typedef enum GFTheseusSurfaceStatus {
    GFTheseusSurfaceInvalid,
    GFTheseusSurfaceNeedsRegion,
    GFTheseusSurfaceLocal
} GFTheseusSurfaceStatus;

typedef struct GFTheseusSurfaceMapping {
    float widthPx, heightPx, pixelsPerPoint;
    bool copyDestinationAsSource;
} GFTheseusSurfaceMapping;

static inline GFTheseusSurfaceStatus GFTheseusResolveSurface(
    uint64_t srcW, uint64_t srcH, uint64_t dstW, uint64_t dstH,
    const GFFolderGeometryState * GF_NULLABLE geometry, GFTheseusSurfaceMapping * GF_NULLABLE out) {
    if (out) *out = (GFTheseusSurfaceMapping){0, 0, 0, false};
    if (!srcW || !srcH || !dstW || !dstH ||
        srcW > 8192ULL || srcH > 8192ULL ||
        dstW > 8192ULL || dstH > 8192ULL) return GFTheseusSurfaceInvalid;
    const bool hasGeometry = (geometry && geometry->valid);
    float gw = 0.0f, gh = 0.0f, geomScale = 3.0f;
    if (hasGeometry) {
        gw = geometry->widthPt;
        gh = geometry->heightPt;
        if (!isfinite(gw) || !isfinite(gh) || gw < 1.0f || gh < 1.0f ||
            !isfinite(geometry->cornerRadiusPt) || geometry->cornerRadiusPt < 0.0f)
            return GFTheseusSurfaceInvalid;
        if (isfinite(geometry->screenScale) && geometry->screenScale >= 1.0f && geometry->screenScale <= 4.0f) {
            geomScale = geometry->screenScale;
        }
        // Reject full-screen or wildly oversized destination framebuffers.
        float maxDstW = fmaxf(gw * geomScale * 2.5f + 256.0f, 512.0f);
        float maxDstH = fmaxf(gh * geomScale * 2.5f + 256.0f, 512.0f);
        if ((float)dstW > maxDstW || (float)dstH > maxDstH) return GFTheseusSurfaceNeedsRegion;
    } else {
        if (dstW > srcW * 2ULL + 192ULL || dstH > srcH * 2ULL + 192ULL) return GFTheseusSurfaceNeedsRegion;
    }

    const bool exactMatch = (srcW == dstW && srcH == dstH);
    const bool paddedDst = !exactMatch &&
        dstW >= srcW && dstH >= srcH &&
        (dstW - srcW) <= 192ULL && (dstH - srcH) <= 192ULL &&
        dstW <= srcW * 2ULL && dstH <= srcH * 2ULL &&
        ((dstW == srcW) || (dstW & 15ULL) == 0) &&
        ((dstH == srcH) || (dstH & 15ULL) == 0);

    // Reject degenerate 1px-thin strips of a full-sized folder; allow real 1pt
    // local geometry (e.g. 1x192@1) and real >=2px edge crops (e.g. 510x3, 64x512).
    if (!exactMatch && (srcW < 2ULL || srcH < 2ULL)) return GFTheseusSurfaceNeedsRegion;
    if (dstW < 2ULL || dstH < 2ULL) {
        if (!exactMatch || !hasGeometry) return GFTheseusSurfaceNeedsRegion;
        if ((dstW < 2ULL && gw > 2.0f) || (dstH < 2ULL && gh > 2.0f)) return GFTheseusSurfaceNeedsRegion;
    }

    float w = 0.0f, h = 0.0f;
    bool copyDest = false;
    if (exactMatch || paddedDst) {
        w = (float)srcW;
        h = (float)srcH;
        copyDest = false;
    } else {
        w = (float)dstW;
        h = (float)dstH;
        copyDest = true;
    }

    float scale = geomScale;
    if (hasGeometry) {
        float sx = w / gw;
        float sy = h / gh;
        // Dominant axis preserves @3x sharpness on edge crops (64x512, 510x10)
        // while tracking smooth shrink/expand scales during folder zoom (209x211).
        scale = fmaxf(sx, sy);
        if (!isfinite(scale) || scale < 0.15f) return GFTheseusSurfaceNeedsRegion;
        if (scale > 4.0f) scale = 4.0f;
    }
    if (!isfinite(scale) || scale < 0.15f || scale > 4.0f) return GFTheseusSurfaceNeedsRegion;
    if (out) *out = (GFTheseusSurfaceMapping){w, h, scale, copyDest};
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
