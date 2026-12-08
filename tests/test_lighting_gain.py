"""Run generated gain/GlassPlatter shade helpers; prove only authorized shader edits.
CPU execution validates the curve, not Apple Metal compilation or mask visibility.
"""
from pathlib import Path
import importlib.util,shutil,subprocess,tempfile,unittest
P=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('folder_lighting',P/'tools/folder-lighting.py')
lighting=importlib.util.module_from_spec(spec);spec.loader.exec_module(lighting)
class LightingGain(unittest.TestCase):
    def test_exact_patch_scope_and_inverse(self):
        original=lighting.VENDOR.read_text();generated=lighting.transform(original)
        self.assertEqual(sum(c for _,_,c in lighting.PATCHES),9)
        self.assertIn((lighting.OLD_BAND,lighting.NEW_BAND,1),lighting.PATCHES)
        self.assertIn(('    float s = -frameD;',lighting.SHADE_COMPOSITE,1),lighting.PATCHES)
        self.assertIn((lighting.OPAQUE_FEATHER_BEFORE,lighting.OPAQUE_FEATHER_AFTER,1),lighting.PATCHES)
        self.assertIn((lighting.OPAQUE_OUTSIDE_BEFORE,lighting.OPAQUE_OUTSIDE_AFTER,1),lighting.PATCHES)
        self.assertEqual(generated.count('gfFolderEdgeAmplitude('),6)
        self.assertNotIn('color = half4(0.0h, 0.0h, 0.0h, half(shade));',generated)
        self.assertIn('outsideBackdrop',generated)
        inverse=generated
        for before,after,count in reversed(lighting.PATCHES):
            self.assertEqual(inverse.count(after),count)
            inverse=inverse.replace(after,before)
        self.assertEqual(inverse,original)
        with tempfile.TemporaryDirectory(prefix='gf-lighting-proof-') as d:
            output=Path(d)/'Folder.metal';proof=lighting.build(output)
            self.assertEqual(proof['increasePercent'],30);self.assertEqual(proof['gain'],1.3)
            self.assertEqual(proof['edgeGlowMix'],0.8);self.assertEqual(proof['edgeGlowReductionPercent'],20)
            self.assertTrue(proof['topBottomBlackLineRemoved'])
            self.assertTrue(proof['lateralCornerContinuity'])
            self.assertTrue(proof['opaqueBackdropOutsideSDF'])
            self.assertEqual(output.read_text(),generated)
            self.assertTrue(proof['geometryAndRefractionUnchanged'])
            self.assertTrue(proof['clearBlurUnchanged'])
            self.assertFalse(proof['geometryAndWidthsUnchanged'])
            self.assertTrue(proof['edgeShade']['legacySideBandReplaced'])
            self.assertEqual(proof['edgeShade']['distanceUnits'],'physical pixels')
            self.assertEqual(proof['edgeShade']['sha256'],
                             '9a0daa5bb42a79b21cfab489edbe44d7e22297fc9646f073b844d5a54ae984d9')
            shadow=proof['nativeShadow']
            self.assertEqual(shadow['color'],'black')
            self.assertAlmostEqual(shadow['baseOpacity']*shadow['gain'],0.0156)
            self.assertEqual(shadow['opacity'],0.0156)
            self.assertEqual(shadow['sigmaPt'],2.8)
            self.assertEqual(shadow['offsetPt'],[0.0,8.03])
            self.assertEqual(shadow['shaderAmount'],0.0)
            self.assertFalse(shadow['implementedByGenerator'])
    def test_active_native_branch_uses_gain(self):
        generated=lighting.transform(lighting.VENDOR.read_text())
        native=generated[generated.index('static half4 glassRimComposite('):generated.index('// MARK: - Glass Rendering')]
        for expression in ('gfFolderPlatterShadeAlpha(frameD, n.x, n.y, params.glassHighlight.w < 0.5)',
                           'color *= 1.0 - clamp(gfFolderEdgeAmplitude(shadeAlpha), 0.0, 1.0);',
                           'float3 glowed = clamp(color + gfFolderEdgeAmplitude(light) * (glassVibrancy(color, params.glassHighlight) - color), 0.0, 1.0);',
                           'color = mix(baseClamped, glowed, 0.8);',
                           'gfFolderEdgeAmplitude(params.glassShadow.x)',
                           'gfFolderEdgeAmplitude(params.glassShadow.y)'):
            self.assertEqual(native.count(expression),1)
        self.assertNotIn('GLASS_BAND_EXTENT_PT',native) # no double dark side band
        self.assertLess(native.index('gfFolderPlatterShadeAlpha('),native.index('color = mix(baseClamped, glowed, 0.8);'))
        self.assertEqual(generated.count('glassDropShadow(dropD, params.glassShadow.z, gfFolderEdgeAmplitude(params.glassShadow.y))'),2)
        # Theseus Clear enters the native-glass branch, not the generic rimGlow branch.
        renderer=(P/'backboard/GFTheseusClearRenderer.mm').read_text()
        self.assertIn('outParams->glassRim = simd_make_float4(1.0f,',renderer)
        self.assertIn('outParams->glassShadow = simd_make_float4(0.0f, 0.0f,',renderer)
    def test_real_helper_host_execution(self):
        generated=lighting.transform(lighting.VENDOR.read_text())
        start=generated.index('static float gfFolderEdgeAmplitude(')
        end=generated.index('static half4 glassRimComposite(')
        helpers=generated[start:end]
        self.assertEqual(helpers.count('static float '),3)
        source='''#include <algorithm>
#include <cmath>
#include <cstdio>
using std::abs; using std::min; using std::max; using std::pow; using std::exp;
static float clamp(float x, float a, float b) { return min(max(x,a),b); }
'''+helpers+'\n'+r'''
// Independent double oracle transcribed from Swift ngRimCoverage + AA branch.
static double coverage(double d, double nx, double ny) {
 double major=std::max(std::abs(nx),std::abs(ny));
 double minor=std::min(std::abs(nx),std::abs(ny));
 double outer=(major+minor)/2, offset=std::abs(d);
 if (offset>=outer) return d<0 ? 1 : 0;
 if (offset<=(major-minor)/2 || minor<0.0001)
   return std::min(std::max(0.5-d/major,0.0),1.0);
 double area=std::pow(outer-offset,2)/(2*major*minor);
 return d<0 ? 1-area : area;
}
static double shade(double d, double nx, double ny, bool dark) {
 double nx2=nx*nx, in=coverage(d,nx,ny);
 double t=std::min(std::max((std::abs(nx)-0.08)/0.37,0.0),1.0);
 double side=t*t*(3.0-2.0*t);
 double a=0.0;
 if (side>0.0001) {
   double near=coverage(d-1,nx,ny), far=coverage(d-2,nx,ny);
   a=(near-in)*((dark ? 0.70 : 0.35)*side)+(far-near)*((dark ? 0.34 : 0.17)*side);
 }
 if (in>0) {
   double depth=std::max(-d,0.0);
   if (ny<0) a+=0.016*std::exp(-std::pow((depth-33)/18,2))*ny*ny*in;
   a+=0.021*std::exp(-std::pow(depth/35,2))*nx2*in;
 }
 return a;
}
static int samples=0;
static bool check(float d, float nx, float ny, bool dark) {
 double expected=shade(d,nx,ny,dark);
 float actual=gfFolderPlatterShadeAlpha(d,nx,ny,dark);
 double boosted=std::min(std::max(expected*1.3,0.0),1.0);
 float opacity=clamp(gfFolderEdgeAmplitude(actual),0.0f,1.0f);
 ++samples;
 if (std::abs(gfFolderPlatterCoverage(d,nx,ny)-coverage(d,nx,ny))>3e-6
     || !std::isfinite(actual) || std::abs(actual-expected)>3e-6
     || std::abs(opacity-boosted)>4e-6) {
   std::printf("SHADE_MISMATCH d=%g nx=%g ny=%g dark=%d got=%g expected=%g\n",
               d,nx,ny,dark,actual,expected);
   return false;
 }
 return true;
}
int main() {
 if (gfFolderEdgeAmplitude(0.0f)!=0.0f) return 1;
 for(int i=-100000;i<=100000;++i) {
   float value=float(i)/100000.0f;
   double expected=double(value)*1.3;
   float actual=gfFolderEdgeAmplitude(value);
   if(std::fabs(double(actual)-expected)>4.0e-7) return 2;
 }
 // Fixed source landmarks: lateral & 45° corners full strength; top/bottom strictly zero!
 if (std::abs(gfFolderPlatterShadeAlpha(0.5f,1,0,true)-0.70f)>1e-7) return 3;
 if (std::abs(gfFolderPlatterShadeAlpha(1.5f,1,0,true)-0.34f)>1e-7) return 4;
 if (std::abs(gfFolderPlatterShadeAlpha(0.5f,1,0,false)-0.35f)>1e-7) return 5;
 if (gfFolderPlatterShadeAlpha(0.5f,0,1,false)!=0.0f) return 6;
 if (gfFolderPlatterShadeAlpha(0.5f,0,-1,false)!=0.0f) return 6;
 if (gfFolderPlatterShadeAlpha(0.5f,0,1,true)!=0.0f) return 8;
 if (gfFolderPlatterShadeAlpha(0.5f,0,-1,true)!=0.0f) return 8;
 if (std::abs(gfFolderPlatterShadeAlpha(-33,0,-1,true)-0.016f)>1e-7) return 6;
 if (std::abs(gfFolderPlatterShadeAlpha(-35,1,0,false)-0.021f/std::exp(1.0f))>1e-7) return 7;
 for (int angle=0;angle<=72;++angle) {
   float nx=std::cos(float(angle)*3.14159265358979323846f/36.0f);
   float ny=std::sin(float(angle)*3.14159265358979323846f/36.0f);
   float major=std::max(std::abs(nx),std::abs(ny));
   float minor=std::min(std::abs(nx),std::abs(ny));
   float outer=(major+minor)/2, inner=(major-minor)/2;
   for (bool dark : {false,true}) {
     for (int i=-512;i<=32;++i) if (!check(float(i)*0.25f,nx,ny,dark)) return 9;
     for (float cut : {-outer,-inner,0.0f,inner,outer})
       for (int ring=0;ring<=2;++ring)
         for (float jitter : {-0.00001f,0.0f,0.00001f})
           if (!check(cut+float(ring)+jitter,nx,ny,dark)) return 10;
   }
 }
 std::puts("LIGHTING_GAIN_OK samples=200001 gain=1.3 zero_preserved=1 top_bottom_black_line=0");
 std::printf("PLATTER_SHADE_OK samples=%d AA=1 units=physical_px gain_once=1\n",samples);
 return 0;
}
'''
        compiler=shutil.which('clang++') or shutil.which('g++')
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory(prefix='gf-light-gain-') as d:
            f=Path(d)/'test.cpp';exe=Path(d)/'test';f.write_text(source)
            subprocess.run([compiler,'-std=c++17',str(f),'-o',str(exe)],check=True,timeout=60)
            result=subprocess.run([str(exe)],capture_output=True,text=True,check=True,timeout=15)
            self.assertIn('LIGHTING_GAIN_OK',result.stdout)
            self.assertIn('PLATTER_SHADE_OK samples=86140',result.stdout)
            print(result.stdout,flush=True)
if __name__=='__main__':unittest.main(verbosity=2)
