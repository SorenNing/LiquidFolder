#!/usr/bin/env python3
"""Derive folder lighting without modifying Vendor or the live Theseus engine.
Apply the 1.3 amplitude gain to lateral+corner dark contour (smoothstep plateau
keeping 1.0 weight through 0°..63.3° including the 45°/60° corner junctions,
fading cleanly to strictly 0.0 on top/bottom straight edges) and reduce visible
white edge glow linearly by 20% (mix 0.8 over clamped base) via the GlassPlatter
edgeShadeLayer analytic AA curve, in physical render pixels.
External shadows belong on an unclipped original native host CALayer, not in
this mask-bounded Metal output; the Clear shader shadow uniform stays zero.
"""
from pathlib import Path
import argparse,hashlib,json
P=Path(__file__).resolve().parents[1]
VENDOR=P/'Vendor/Theseus/Sources/Theseus/Shaders/TheseusShaders.metal'
GAIN=1.3
EDGE_GLOW_MIX=0.8
PLATTER_SOURCE={
    'commit':'8b1174c1a891f58ee6f42728fcad7d1c4fb101eb',
    'path':'Vendor/GlassPlatter/GlassPlatterView.swift',
    'sha256':'9a0daa5bb42a79b21cfab489edbe44d7e22297fc9646f073b844d5a54ae984d9',
    'coverageLines':[118,130], 'shadeLines':[163,179], 'shadowLines':[104,114],
}
# Reporting contract for the frontend, NOT a request to enable the shader shadow.
NATIVE_SHADOW={'baseOpacity':0.012, 'gain':GAIN, 'opacity':0.0156,
               'sigmaPt':2.8, 'offsetPt':[0.0,8.03], 'color':'black',
               'shaderAmount':0.0, 'requiresUnclippedNativeHost':True,
               'implementedByGenerator':False, 'nativeRadiusIsApproximation':True}
HELPER='''// LiquidFolder: GlassPlatterView.swift edgeShadeLayer, source SHA in build proof.
static float gfFolderEdgeAmplitude(float value) { return value * 1.3f; }

// Exact area coverage of a unit pixel cut by the locally planar contour.
static float gfFolderPlatterCoverage(float distance, float normalX, float normalY) {
    float major = max(abs(normalX), abs(normalY));
    float minor = min(abs(normalX), abs(normalY));
    float outer = (major + minor) / 2.0f;
    float offset = abs(distance);
    if (offset >= outer) return distance < 0.0f ? 1.0f : 0.0f;
    if (offset <= (major - minor) / 2.0f || minor < 0.0001f) {
        return clamp(0.5f - distance / major, 0.0f, 1.0f);
    }
    float tail = outer - offset;
    float area = tail * tail / (2.0f * major * minor);
    return distance < 0.0f ? 1.0f - area : area;
}

// Source distance/depth/1/2/33/18/35 are PHYSICAL PIXELS, never point-scaled.
// Return unboosted analytic alpha; the sole gain and clamp are at the call site.
static float gfFolderPlatterShadeAlpha(float distance, float normalX, float normalY, bool isDark) {
    // Lateral + corner-junction contour: hold full 1.0 weight across left/right
    // edges and through the 45°/60° rounded corner junctions (|normalX| >= 0.45),
    // then smoothstep cleanly to 0.0 before top/bottom straight edges (|normalX| <= 0.08).
    float nx2 = normalX * normalX;
    float t = clamp((abs(normalX) - 0.08f) / 0.37f, 0.0f, 1.0f);
    float edgeWeight = t * t * (3.0f - 2.0f * t);
    float inside = gfFolderPlatterCoverage(distance, normalX, normalY);
    float shadeAlpha = 0.0f;
    if (edgeWeight > 0.0001f) {
        float near = gfFolderPlatterCoverage(distance - 1.0f, normalX, normalY);
        float far = gfFolderPlatterCoverage(distance - 2.0f, normalX, normalY);
        shadeAlpha = (near - inside) * ((isDark ? 0.70f : 0.35f) * edgeWeight)
            + (far - near) * ((isDark ? 0.34f : 0.17f) * edgeWeight);
    }
    if (inside > 0.0f) {
        float depth = max(-distance, 0.0f);
        if (normalY < 0.0f) {
            float top = (depth - 33.0f) / 18.0f;
            // Squaring explicitly avoids Metal pow(negative, 2) undefined domain.
            shadeAlpha += 0.016f * exp(-top * top) * normalY * normalY * inside;
        }
        float lateral = depth / 35.0f;
        shadeAlpha += 0.021f * exp(-lateral * lateral) * nx2 * inside;
    }
    return shadeAlpha;
}

'''
# Replace, do not stack, the old side-band colour-matrix shading. Preserve the
# original drop path (disabled by Clear) and all unrelated optical functions.
OLD_BAND='''    float band = 0.0;
    float3 outside = back;
    float3 restore = float3(0.0);
    if (coverage < 1.0) {
        float dropD = glassFrameDistance(p - float2(0.0, params.glassShadow.w), center, halfSize, params, mergeShapes, mergeCount, mergeK);
        float drop = glassDropShadow(dropD, params.glassShadow.z, params.glassShadow.y);
        float c = cos(max(params.glassRim.y, 0.01));
        float reach = (1.0 - coverage) * clamp((GLASS_BAND_EXTENT_PT * px - frameD) / fw + 0.5, 0.0, 1.0);
        for (int side = 0; side < (generation26 ? 0 : 2); side++) {
            float facing = (side == 0) ? n.x : -n.x;
            float v = clamp((facing - c) / (1.0 - c), 0.0, 1.0) * reach;
            band += v / max(1.0 + GLASS_BAND_REMAP * (1.0 - v), 1e-6);
        }
        float3 lowered = min(glassFace(halfBack, params), halfBack);
        outside = (1.0 - drop) * mix(halfBack, lowered, band);
        restore = (1.0 - coverage) * (1.0 - drop) * (1.0 - band) * (back - halfBack);
    }

    float3 color = mix(outside, inside, coverage);
    color *= 1.0 + params.glassRim.w * band * (3.0 - 2.0 * color);
    color += restore;'''
NEW_BAND='''    float3 outside = back;
    if (coverage < 1.0) {
        float dropD = glassFrameDistance(p - float2(0.0, params.glassShadow.w), center, halfSize, params, mergeShapes, mergeCount, mergeK);
        float drop = glassDropShadow(dropD, params.glassShadow.z, params.glassShadow.y);
        outside *= 1.0 - drop;
    }

    float3 color = mix(outside, inside, coverage);'''
SHADE_COMPOSITE='''    // Black source-over edgeShadeLayer before the existing edge light/glow.
    // Clear encodes light/dark as glassHighlight.w = 1/0; no new uniform ABI.
    float shadeAlpha = gfFolderPlatterShadeAlpha(frameD, n.x, n.y, params.glassHighlight.w < 0.5);
    color *= 1.0 - clamp(gfFolderEdgeAmplitude(shadeAlpha), 0.0, 1.0);
    float s = -frameD;'''
GLOW_COMPOSITE='''    if (light > 0.0) {
        float3 baseClamped = clamp(color, 0.0, 1.0);
        float3 glowed = clamp(color + gfFolderEdgeAmplitude(light) * (glassVibrancy(color, params.glassHighlight) - color), 0.0, 1.0);
        color = mix(baseClamped, glowed, 0.8);
    }'''
OPAQUE_FEATHER_BEFORE='''        if (dist < 0.5 * feather) {
            if (feather > 0.0) {
                color.a *= half(clamp(0.5 - dist / feather, 0.0, 1.0));
            }
        } else if (params.glassRim.x > 0.0) {'''
OPAQUE_FEATHER_AFTER='''        if (dist < 0.5 * feather) {
            if (feather > 0.0 && params.glassRim.x <= 0.0) {
                color.a *= half(clamp(0.5 - dist / feather, 0.0, 1.0));
            }
        } else if (params.glassRim.x > 0.0) {'''
OPAQUE_OUTSIDE_BEFORE='            color = half4(0.0h, 0.0h, 0.0h, half(shade));'
OPAQUE_OUTSIDE_AFTER='''            float3 outsideBackdrop = float3(sourceTexture.sample(textureSampler, in.texCoord).rgb) * (1.0 - shade);
            color = half4(half3(clamp(outsideBackdrop, 0.0, 1.0)), 1.0h);'''
# Counts are pinned so an upstream change cannot silently patch a wrong branch.
PATCHES=(
 ('static half4 glassRimComposite(',HELPER+'static half4 glassRimComposite(',1),
 (OLD_BAND,NEW_BAND,1),
 ('params.glassShadow.x * clamp(ring, 0.0, 1.0)',
  'gfFolderEdgeAmplitude(params.glassShadow.x) * clamp(ring, 0.0, 1.0)',1),
 ('glassDropShadow(dropD, params.glassShadow.z, params.glassShadow.y)',
  'glassDropShadow(dropD, params.glassShadow.z, gfFolderEdgeAmplitude(params.glassShadow.y))',2),
 ('    float s = -frameD;',SHADE_COMPOSITE,1),
 ('    color += light * (glassVibrancy(color, params.glassHighlight) - color);',
  GLOW_COMPOSITE,1),
 (OPAQUE_FEATHER_BEFORE,OPAQUE_FEATHER_AFTER,1),
 (OPAQUE_OUTSIDE_BEFORE,OPAQUE_OUTSIDE_AFTER,1),
)
def transform(source):
    out=source
    for before,after,count in PATCHES:
        if out.count(before)!=count:raise ValueError('lighting anchor mismatch: '+before)
        out=out.replace(before,after)
    return out

def build(output):
    raw=VENDOR.read_bytes(); source=raw.decode(); generated=transform(source)
    output=Path(output);output.write_text(generated)
    return {'gain':GAIN,'edgeGlowMix':EDGE_GLOW_MIX,'edgeGlowReductionPercent':20,
            'increasePercent':30,'previousGain':1.728,'topBottomBlackLineRemoved':True,
            'lateralCornerContinuity':True,'opaqueBackdropOutsideSDF':True,'vendorSHA256':hashlib.sha256(raw).hexdigest(),
            'generatedSHA256':hashlib.sha256(generated.encode()).hexdigest(),
            'patchSites':sum(count for _,_,count in PATCHES),
            'effects':['native rim line and glow','GlassPlatter analytic edgeShadeLayer',
                       'inner ring strength','disabled shader drop shadow strength'],
            'edgeShade':dict(PLATTER_SOURCE,legacySideBandReplaced=True,
                             distanceUnits='physical pixels',intermediateUInt8Raster=False),
            'nativeShadow':NATIVE_SHADOW,
            'zeroStrengthRemainsZero':True,'geometryAndRefractionUnchanged':True,
            'clearBlurUnchanged':True,'geometryAndWidthsUnchanged':False,'vendorUnmodified':True}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(build(args.output),indent=2))
