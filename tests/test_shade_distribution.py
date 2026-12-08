"""Execute extracted production shade helpers, including the old-weight negative control.
CPU-only: no Metal SDK, generated resources, or device access required.
"""
from pathlib import Path
import importlib.util, shutil, subprocess, tempfile, unittest

P = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('folder_lighting', P/'tools/folder-lighting.py')
lighting = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lighting)


class ShadeDistribution(unittest.TestCase):
    def test_production_curve_and_legacy_negative_control(self):
        generated = lighting.transform(lighting.VENDOR.read_text())
        helpers = generated[generated.index('static float gfFolderEdgeAmplitude('):
                            generated.index('static half4 glassRimComposite(')]
        # Mutate only the angular weight back to legacy normalX^6 (which dropped 45° corners to 12.5%);
        # execute the same production coverage, distance bands, soft shade and 1.3x gain for both.
        weight = '    float t = clamp((abs(normalX) - 0.08f) / 0.37f, 0.0f, 1.0f);\n    float edgeWeight = t * t * (3.0f - 2.0f * t);'
        self.assertEqual(helpers.count(weight), 1)
        legacy = helpers.replace(weight, '    float edgeWeight = nx2 * nx2 * nx2;')
        source = r'''
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
using std::abs; using std::min; using std::max; using std::pow; using std::exp;
static float clamp(float x, float a, float b) { return min(max(x,a),b); }
'''+ '\nnamespace current {\n'+helpers+'\n}\nnamespace legacy {\n'+legacy+'\n}\n'+r'''
static int checks=0, rejected=0;
static void require(bool ok, const char* label) {
 ++checks;
 if (!ok) { std::printf("SHADE_DISTRIBUTION_FAIL %s\n",label); std::exit(1); }
}
int main() {
 const double pi=3.14159265358979323846;
 const float lateral[][2]={{1,0},{-1,0}};
 const float topBottom[][2]={{0,1},{0,-1}};
 for (bool dark : {false,true}) {
   const float first=dark ? 0.70f : 0.35f, second=dark ? 0.34f : 0.17f;
   for (int ring=0;ring<2;++ring) {
     const float d=0.5f+ring, expected=ring ? second : first;
     for (const auto& n : lateral) {
       float a=current::gfFolderPlatterShadeAlpha(d,n[0],n[1],dark);
       require(std::abs(a-expected)<1e-7f,"lateral band strength");
       float opacity=clamp(current::gfFolderEdgeAmplitude(a),0.0f,1.0f);
       require(std::abs(opacity-clamp(expected*1.3f,0.0f,1.0f))<1e-7f,
               "1.3x gain and clamp on lateral rim");
     }
     for (const auto& n : topBottom) {
       float a=current::gfFolderPlatterShadeAlpha(d,n[0],n[1],dark);
       require(a==0.0f,"top/bottom outer black line strictly zero");
       float opacity=clamp(current::gfFolderEdgeAmplitude(a),0.0f,1.0f);
       require(opacity==0.0f,"top/bottom opacity strictly zero");
     }
     // Negative control: old normalX^6 dropped 45° corner junctions to 12.5% of lateral strength.
     float cornerCurrent=current::gfFolderPlatterShadeAlpha(1.0f,std::cos(pi/4),std::sin(pi/4),dark);
     float cornerLegacy=legacy::gfFolderPlatterShadeAlpha(1.0f,std::cos(pi/4),std::sin(pi/4),dark);
     require(std::abs(cornerCurrent-(first+second)*0.5f)<2e-6f,"45-deg corner matches lateral 100%");
     require(cornerLegacy < cornerCurrent * 0.2f,"legacy normalX^6 must fail corner continuity invariant");
     ++rejected;
   }
   // Entire original left/right profile preserved identically.
   for (int i=-256;i<=16;++i) for (float nx : {-1.0f,1.0f}) {
     float d=i*0.25f;
     require(current::gfFolderPlatterShadeAlpha(d,nx,0,dark)==
             legacy::gfFolderPlatterShadeAlpha(d,nx,0,dark),"left/right profile preserved");
   }
   for (int angle=0;angle<720;++angle) {
     double theta=angle*pi/360;
     float nx=std::cos(theta), ny=std::sin(theta);
     float t=clamp((std::abs(nx)-0.08f)/0.37f,0.0f,1.0f);
     float w=t*t*(3.0f-2.0f*t);
     float expectedAt1=(w>0.0001f) ? (first+second)*0.5f*w : 0.0f;
     require(std::abs(current::gfFolderPlatterShadeAlpha(1,nx,ny,dark)-
                      expectedAt1)<2e-6f,"smoothstep[0.08,0.45] angular profile at d=1");
     for (int i=6;i<=22;++i) {
       float d=i*0.125f;
       float a=current::gfFolderPlatterShadeAlpha(d,nx,ny,dark);
       float mirrorX=current::gfFolderPlatterShadeAlpha(d,-nx,ny,dark);
       float mirrorY=current::gfFolderPlatterShadeAlpha(d,nx,-ny,dark);
       require(std::isfinite(a) && a>=0 && a<=first+2e-6f,"finite nonnegative bands");
       require(std::abs(a-mirrorX)<2e-6f && std::abs(a-mirrorY)<2e-6f,
               "mirror symmetry across left/right and top/bottom");
     }
     for (float d : {-1.0f,-33.0f,-35.0f,-64.0f})
       require(current::gfFolderPlatterShadeAlpha(d,nx,ny,dark)==
               legacy::gfFolderPlatterShadeAlpha(d,nx,ny,dark),"interior soft shade preserved");
   }
   // 45-degree and 60-degree corner junctions hold full edgeWeight = 1.0 (zero drop-off!).
   const double tail=std::pow(std::sqrt(0.5)-0.25,2);
   for (int quadrant=0;quadrant<4;++quadrant) {
     double theta=pi/4+quadrant*pi/2;
     float nx=std::cos(theta), ny=std::sin(theta);
     require(std::abs(current::gfFolderPlatterShadeAlpha(0.75f,nx,ny,dark)-
                      (first*(1-tail)+second*tail))<2e-6,"45-deg corner first-band AA at full 1.0 weight");
     require(std::abs(current::gfFolderPlatterShadeAlpha(2.25f,nx,ny,dark)-
                      second*tail)<2e-6,"45-deg corner second-band AA at full 1.0 weight");
     require(current::gfFolderPlatterShadeAlpha(2.75f,nx,ny,dark)==0,
             "no widened outer footprint");
   }
   // Cross axes and corner bisectors: smooth continuous transition without spikes.
   for (int seam=0;seam<8;++seam) for (int i=-3;i<=11;++i) {
     double theta=seam*pi/4, h=1e-4;
     float d=i*0.25f;
     float a=current::gfFolderPlatterShadeAlpha(d,std::cos(theta-h),std::sin(theta-h),dark);
     float b=current::gfFolderPlatterShadeAlpha(d,std::cos(theta),std::sin(theta),dark);
     float c=current::gfFolderPlatterShadeAlpha(d,std::cos(theta+h),std::sin(theta+h),dark);
     require(std::isfinite(a) && std::isfinite(b) && std::isfinite(c) &&
             a>=0 && b>=0 && c>=0,"seam finite and nonnegative");
     require(std::abs(a-b)<5e-4f && std::abs(c-b)<5e-4f,"continuous corner/axis transition");
   }
 }
 std::printf("SHADE_DISTRIBUTION_OK checks=%d angular_normals=720 themes=2 legacy_rejected=%d\n",
             checks,rejected);
 std::puts("BAND_ALPHA lateral_light=0.35,0.17 lateral_dark=0.70,0.34 top_bottom=0.0 gain=1.3");
 return 0;
}
'''
        compiler = shutil.which('clang++') or shutil.which('g++')
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory(prefix='gf-shade-distribution-') as d:
            source_file, exe = Path(d)/'test.cpp', Path(d)/'test'
            source_file.write_text(source)
            subprocess.run([compiler, '-std=c++17', str(source_file), '-o', str(exe)],
                           check=True, timeout=60)
            result = subprocess.run([str(exe)], capture_output=True, text=True,
                                    check=True, timeout=15)
            self.assertIn('SHADE_DISTRIBUTION_OK', result.stdout)
            self.assertIn('legacy_rejected=4', result.stdout)
            print(result.stdout, flush=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
