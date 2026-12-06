"""Check actual shader gain helper and exact six-site patch scope; no GPU claims."""
from pathlib import Path
import importlib.util,math,os,re,shutil,subprocess,sys,tempfile,unittest
P=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('folder_lighting',P/'tools/folder-lighting.py')
lighting=importlib.util.module_from_spec(spec);spec.loader.exec_module(lighting)
class LightingGain(unittest.TestCase):
    def test_exact_patch_scope_and_inverse(self):
        original=lighting.VENDOR.read_text();generated=lighting.transform(original)
        self.assertEqual(sum(c for _,_,c in lighting.PATCHES),6)
        self.assertEqual(generated.count('gfFolderEdgeAmplitude('),6)
        inverse=generated
        for before,after,count in reversed(lighting.PATCHES):
            self.assertEqual(inverse.count(after),count)
            inverse=inverse.replace(after,before)
        self.assertEqual(inverse,original)
        with tempfile.TemporaryDirectory(prefix='gf-lighting-proof-') as d:
            output=Path(d)/'Folder.metal';proof=lighting.build(output)
            self.assertEqual(proof['increasePercent'],60);self.assertEqual(proof['gain'],1.6)
            self.assertEqual(output.read_text(),generated)
    def test_active_native_branch_uses_gain(self):
        generated=lighting.transform(lighting.VENDOR.read_text())
        native=generated[generated.index('static half4 glassRimComposite('):generated.index('// MARK: - Glass Rendering')]
        for expression in ('band = gfFolderEdgeAmplitude(band);',
                           'color += gfFolderEdgeAmplitude(light) *',
                           'gfFolderEdgeAmplitude(params.glassShadow.x)',
                           'gfFolderEdgeAmplitude(params.glassShadow.y)'):
            self.assertIn(expression,native)
        self.assertEqual(generated.count('glassDropShadow(dropD, params.glassShadow.z, gfFolderEdgeAmplitude(params.glassShadow.y))'),2)
        # Theseus Clear enters the native-glass branch, not the generic rimGlow branch.
        renderer=(P/'backboard/GFTheseusClearRenderer.mm').read_text()
        self.assertIn('outParams->glassRim = simd_make_float4(1.0f,',renderer)
        self.assertIn('outParams->glassShadow = simd_make_float4(0.0f, 0.0f,',renderer)
    def test_real_helper_host_execution(self):
        generated=lighting.transform(lighting.VENDOR.read_text())
        match=re.search(r'static float gfFolderEdgeAmplitude\(float value\) \{[^}]+\}',generated)
        self.assertIsNotNone(match)
        source='#include <cmath>\n#include <cstdio>\n'+match.group()+'\n'+r'''
int main() {
 if (gfFolderEdgeAmplitude(0.0f)!=0.0f) return 1;
 for(int i=-100000;i<=100000;++i) {
   float value=float(i)/100000.0f;
   double expected=double(value)*1.6;
   float actual=gfFolderEdgeAmplitude(value);
   if(std::fabs(double(actual)-expected)>1.3e-7) return 2;
 }
 std::puts("LIGHTING_GAIN_OK samples=200001 gain=1.6 zero_preserved=1");return 0;
}
'''
        compiler=shutil.which('clang++') or shutil.which('g++')
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory(prefix='gf-light-gain-') as d:
            f=Path(d)/'test.cpp';exe=Path(d)/'test';f.write_text(source)
            subprocess.run([compiler,'-std=c++17',str(f),'-o',str(exe)],check=True,timeout=60)
            result=subprocess.run([str(exe)],capture_output=True,text=True,check=True,timeout=15)
            self.assertIn('LIGHTING_GAIN_OK',result.stdout);print(result.stdout,flush=True)
if __name__=='__main__':unittest.main(verbosity=2)
