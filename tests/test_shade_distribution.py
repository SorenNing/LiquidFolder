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
        # Mutate only the angular weight; execute the same production coverage,
        # distance bands, soft shade and gain for both implementations.
        weight = 'float edgeWeight = 1.0f;'
        self.assertEqual(helpers.count(weight), 1)
        legacy = helpers.replace(weight, 'float edgeWeight = pow(normalX * normalX, 3.0f);')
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
 const float axes[][2]={{1,0},{0,1},{-1,0},{0,-1}};
 for (bool dark : {false,true}) {
   const float first=dark ? 0.70f : 0.35f, second=dark ? 0.34f : 0.17f;
   for (int ring=0;ring<2;++ring) {
     const float d=0.5f+ring, expected=ring ? second : first;
     for (const auto& n : axes) {
       float a=current::gfFolderPlatterShadeAlpha(d,n[0],n[1],dark);
       require(std::abs(a-expected)<1e-7f,"four-direction band strength");
       float opacity=clamp(current::gfFolderEdgeAmplitude(a),0.0f,1.0f);
       require(std::abs(opacity-clamp(expected*1.728f,0.0f,1.0f))<1e-7f,
               "single unchanged gain and clamp");
     }
     float oldCap=legacy::gfFolderPlatterShadeAlpha(d,0,1,dark);
     require(std::abs(oldCap-(dark ? 0.0f : (ring ? 0.06f : 0.12f)))<1e-7f,
             "legacy cap landmark");
     require(std::abs(oldCap-expected)>0.1f,"legacy must fail equal-strength invariant");
     ++rejected;
   }
   // Entire original left/right profile, not only two landmark samples.
   for (int i=-256;i<=16;++i) for (float nx : {-1.0f,1.0f}) {
     float d=i*0.25f;
     require(current::gfFolderPlatterShadeAlpha(d,nx,0,dark)==
             legacy::gfFolderPlatterShadeAlpha(d,nx,0,dark),"left/right profile preserved");
   }
   for (int angle=0;angle<720;++angle) {
     double theta=angle*pi/360;
     float nx=std::cos(theta), ny=std::sin(theta);
     // At d=1, coverage is 0, 1/2, 1 for every unit normal.
     // This tests *all* contour angles, not just cardinal/diagonal symmetry.
     require(std::abs(current::gfFolderPlatterShadeAlpha(1,nx,ny,dark)-
                      (first+second)*0.5f)<2e-6f,"no angular darkening lobe");
     for (int i=6;i<=22;++i) {
       float d=i*0.125f;
       float a=current::gfFolderPlatterShadeAlpha(d,nx,ny,dark);
       float rotated=current::gfFolderPlatterShadeAlpha(d,-ny,nx,dark);
       require(std::isfinite(a) && a>=0 && a<=first+2e-6f,"finite nonnegative bands");
       require(std::abs(a-rotated)<2e-6f,"quarter-turn symmetry outside soft shade");
     }
     for (float d : {-1.0f,-33.0f,-35.0f,-64.0f})
       require(current::gfFolderPlatterShadeAlpha(d,nx,ny,dark)==
               legacy::gfFolderPlatterShadeAlpha(d,nx,ny,dark),"interior soft shade preserved");
   }
   // Independent 45-degree unit-pixel coverage at +/-0.25 physical pixels.
   const double tail=std::pow(std::sqrt(0.5)-0.25,2);
   for (int quadrant=0;quadrant<4;++quadrant) {
     double theta=pi/4+quadrant*pi/2;
     float nx=std::cos(theta), ny=std::sin(theta);
     require(std::abs(current::gfFolderPlatterShadeAlpha(0.75f,nx,ny,dark)-
                      (first*(1-tail)+second*tail))<2e-6,"corner first-band AA");
     require(std::abs(current::gfFolderPlatterShadeAlpha(2.25f,nx,ny,dark)-
                      second*tail)<2e-6,"corner second-band AA");
     require(current::gfFolderPlatterShadeAlpha(2.75f,nx,ny,dark)==0,
             "no widened outer footprint");
   }
   // Cross axes and corner bisectors, including AA and soft-shade overlap.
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
 std::puts("BAND_ALPHA light=0.35,0.17 dark=0.70,0.34 four_directions=equal gain=1.728");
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
