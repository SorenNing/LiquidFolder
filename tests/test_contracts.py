from pathlib import Path
import ast, hashlib, importlib.util, json, plistlib, struct, unittest
P=Path(__file__).resolve().parents[1]
S=(P/'src/GFFolder.mm').read_text()
R=(P/'backboard/GFBackboardRender.mm').read_text()
B=(P/'backboard/GFBackboardRegister.mm').read_text()
T=(P/'backboard/GFTheseusClearRenderer.mm').read_text()
class Contracts(unittest.TestCase):
    def test_python_parse_without_execution(self):
        for f in list((P/'tools').glob('*.py'))+list((P/'tests').glob('*.py')): ast.parse(f.read_text(),str(f))
    def test_only_two_target_classes(self):
        self.assertIn('GFInstall(&GFSmall,@"SBFolderIconImageView"',S)
        self.assertIn('GFInstall(&GFLarge,@"SBFolderBackgroundView"',S)
        self.assertNotIn('NSClassFromString(@"SBFolderControllerBackgroundView")',S)
    def test_direct_unambiguous_material(self):
        f=S[S.index('static UIView *GFMaterial('):S.index('static CGFloat GFNativeRadius(')]
        self.assertIn('for (UIView *child in view.subviews)',f)
        self.assertIn('if (found) return nil',f)
        self.assertNotIn('GFMaterial(child)',f)
    def test_no_parent_imp_mutation(self):
        self.assertIn('class_addMethod(cls,selectors[i]',S)
        self.assertIn('class_copyMethodList(cls,&count)',S)
        self.assertIn('method_setImplementation(local,replacements[i])',S)
        self.assertNotIn('method_setImplementation(inherited',S)
        self.assertIn('if (h->installed) return;',S)
    def test_radius_is_standard_confirmed_or_fallback(self):
        self.assertIn('material.layer.cornerRadius',S)
        self.assertIn('!v.clipsToBounds',S)
        self.assertIn('radius <= 0) { GFRestore(binding); return; }',S)
        self.assertNotIn('valueForKey:@"cornerRadius"',S)
    def test_slot_lifetime_is_reclaimed(self):
        self.assertNotIn('nextSlot',S)
        self.assertIn('GFFolderAcquireSlot',S)
        self.assertIn('GFFolderReleaseSlot',S)
        self.assertIn('[CATransaction setCompletionBlock:',S)
        self.assertIn('objc_setAssociatedObject(owner,&GFBindingKey,nil',S)
    def test_stock_restoration(self):
        self.assertIn('binding.material.hidden = binding.originalHidden',S)
        self.assertIn('notify_set_state(binding.token,0)',S)
        self.assertIn('binding.glass.layer.filters = nil',S)
    def test_opacity_and_absolute_animation_time(self):
        self.assertIn('@"opacity"',S)
        self.assertIn('glass.alpha = material.alpha',S)
        self.assertIn('animation.beginTime <= 0',S)
        self.assertIn('[glass.layer removeAllAnimations]',S)
        self.assertIn('[glass.layer addAnimation:anim forKey:key]',S)
        self.assertIn('[[material.layer animationForKey:key] copy]',S)
        self.assertIn('anim.delegate = nil;',S)
    def test_no_new_capture_or_resident_poll(self):
        for bad in ('CADisplayLink','NSTimer','dispatch_source_create','drawViewHierarchy','renderInContext','UIGraphicsBegin','snapshotViewAfterScreenUpdates'):
            self.assertNotIn(bad,S+R+B+T)
        self.assertIn('if (++attempts >= 40)',B)
    def test_geometry_dirty_and_notify_check(self):
        self.assertIn('if (packed != binding.packed)',S)
        self.assertIn('notify_check(token, &changed)',R)
        self.assertIn('GF_FOLDER_MAX_SLOTS * 4',B)
    def test_backend_failure_notifies_restore(self):
        self.assertIn('void GFBackboardDisableAfterRenderFailure(void)',B)
        self.assertIn('PublishReadyState(GF_FOLDER_READY_OFF, true)',B)
        self.assertIn('if (!GFTheseusRenderToDestination',R)
        self.assertIn('MTLCommandBufferStatusError',R)
        self.assertEqual(T.count('if (!EncodeBlurPass('),1)
        self.assertIn('static bool EncodeBlurPass',T)
        self.assertIn('if (!enc) return false',T)
    def test_half_resolution_native_final(self):
        self.assertIn('NSUInteger blurW = (srcW >= 64) ? ((srcW + 1) / 2) : srcW;',T)
        self.assertIn('NSUInteger blurH = (srcH >= 32) ? ((srcH + 1) / 2) : srcH;',T)
        self.assertIn('[enc setFragmentTexture:sourceTexture atIndex:1]',T)
        self.assertIn('(double)vpW, (double)vpH',T)
    def test_vendor_and_optics_proof_is_current(self):
        evidence=json.loads((P/'evidence/baseline.json').read_text())
        self.assertTrue(evidence['allOriginBytesMatchZIP'])
        self.assertTrue(evidence['originalPackerByteEqual'])
        self.assertEqual(evidence['zipSHA256'],'d4ca417ec3bae45e734583d49f38db8f67d60adde1234257bddd0ed9b335472b')
        self.assertEqual({str(f.relative_to(P)) for f in (P/'Vendor').rglob('*') if f.is_file()},{x['path'] for x in evidence['vendor']})
        for f in evidence['vendor']: self.assertEqual(hashlib.sha256((P/f['path']).read_bytes()).hexdigest(),f['sha256'])
        for f in evidence['opticalAndLRUFunctions']:
            raw=T[T.index(f['start']):T.index(f['end'])].encode()
            self.assertTrue(f['equal']); self.assertEqual(hashlib.sha256(raw).hexdigest(),f['normalizedSHA256'])
        for f in evidence['backboard']: self.assertEqual(hashlib.sha256((P/f['path']).read_bytes()).hexdigest(),f['actualSHA256'])
    def test_names_authorship_and_no_extra_features(self):
        cfg=json.loads((P/'packaging/config.json').read_text())
        self.assertEqual(cfg['displayName'],'液态文件夹')
        control=(P/'control').read_text()
        for text in ('Name: 液态文件夹','Maintainer: Ning','Author: Ning&Vadim Drobinin&Hung Phan'): self.assertIn(text,control)
        self.assertFalse((P/'prefs').exists()); self.assertFalse((P/'assets').exists())
        self.assertIn('CFSTR("Enabled")',S)
    def test_injection_filters_exact(self):
        for folder,bundle in [('src','com.apple.springboard'),('backboard','com.apple.backboardd')]:
            self.assertEqual(plistlib.loads((P/folder/'Filter.plist').read_bytes()),{'Filter':{'Bundles':[bundle]}})
    def test_manual_workflow_only_and_no_retry(self):
        import yaml
        workflow=yaml.load((P/'.github/workflows/build-manual.yml').read_text(),Loader=yaml.BaseLoader)
        self.assertEqual(set(workflow['on']),{'workflow_dispatch'})
        self.assertEqual(workflow['jobs']['build']['strategy']['matrix']['scheme'],['rootless','roothide'])
        self.assertEqual(workflow['jobs']['build']['runs-on'],'macos-latest')
        self.assertIn('test "$GITHUB_RUN_ATTEMPT" = 1',workflow['jobs']['build']['steps'][0]['run'])
        self.assertFalse(any(p.name!='build-manual.yml' for p in (P/'.github/workflows').iterdir()))
    def test_default_does_not_build(self):
        text=(P/'Makefile').read_text(); self.assertNotIn('all: build',text)
        self.assertNotIn('build-manual.py --',text)
    def test_package_parser_rejects_fake_unsigned_macho(self):
        spec=importlib.util.spec_from_file_location('verify_package',P/'tools/verify-package.py')
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        for arch,subtype in [('rootless',0),('roothide',0x80000002)]:
            raw=struct.pack('<8I',0xfeedfacf,0x100000c,subtype,6,0,0,0,0)
            with self.assertRaises(ValueError): module.macho(raw,arch)
            with self.assertRaises(ValueError): module.macho(raw,'roothide' if arch=='rootless' else 'rootless')
        with self.assertRaises(ValueError): module.ar_members(b'not an archive')
if __name__=='__main__': unittest.main(verbosity=2)
