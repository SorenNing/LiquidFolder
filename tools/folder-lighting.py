#!/usr/bin/env python3
"""Derive the folder-only +60% amplitude shader from the untouched Vendor source.
Only light/shadow amplitudes change; source sampling, widths, offsets, geometry,
blur passes, timing and refraction formulae remain byte-identical elsewhere.
"""
from pathlib import Path
import argparse,hashlib,json
P=Path(__file__).resolve().parents[1]
VENDOR=P/'Vendor/Theseus/Sources/Theseus/Shaders/TheseusShaders.metal'
GAIN=1.6
HELPER='static float gfFolderEdgeAmplitude(float value) { return value * 1.6f; }\n\n'
# Counts are pinned so an upstream change cannot silently patch a wrong branch.
PATCHES=(
 ('static half4 glassRimComposite(',HELPER+'static half4 glassRimComposite(',1),
 ('params.glassShadow.x * clamp(ring, 0.0, 1.0)',
  'gfFolderEdgeAmplitude(params.glassShadow.x) * clamp(ring, 0.0, 1.0)',1),
 ('glassDropShadow(dropD, params.glassShadow.z, params.glassShadow.y)',
  'glassDropShadow(dropD, params.glassShadow.z, gfFolderEdgeAmplitude(params.glassShadow.y))',2),
 ('        float3 lowered = min(glassFace(halfBack, params), halfBack);',
  '        band = gfFolderEdgeAmplitude(band);\n        float3 lowered = min(glassFace(halfBack, params), halfBack);',1),
 ('    color += light * (glassVibrancy(color, params.glassHighlight) - color);',
  '    color += gfFolderEdgeAmplitude(light) * (glassVibrancy(color, params.glassHighlight) - color);',1),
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
    return {'gain':GAIN,'increasePercent':60,'vendorSHA256':hashlib.sha256(raw).hexdigest(),
            'generatedSHA256':hashlib.sha256(generated.encode()).hexdigest(),
            'patchSites':sum(count for _,_,count in PATCHES),
            'effects':['native rim line and glow','side dark band','inner ring strength','drop shadow strength'],
            'zeroStrengthRemainsZero':True,'geometryAndWidthsUnchanged':True,'vendorUnmodified':True}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(build(args.output),indent=2))
