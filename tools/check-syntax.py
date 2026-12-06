#!/usr/bin/env python3
"""Pure Clang syntax checking: never emits objects, links, or packages."""
from pathlib import Path
import subprocess,json,hashlib,sys,tempfile
P=Path(__file__).resolve().parents[1]
sdk=Path('/opt/theos/sdks/iPhoneOS16.5.sdk')
if not sdk.is_dir(): raise SystemExit('iPhoneOS16.5 SDK missing')
results=[]
with tempfile.TemporaryDirectory(prefix='gf-syntax-') as temp:
    # Declaration-only stand-in for generated metallib bytes, not a built library.
    Path(temp,'GFTheseusMetallib.inc').write_text('#include <stddef.h>\nstatic const size_t kGFTheseusMetallibSize=0;\nstatic const unsigned char kGFTheseusMetallibBytes[]={0};\n')
    for arch in ('arm64','arm64e'):
        for source in sorted((P/'src').glob('*.mm'))+sorted((P/'backboard').glob('*.mm')):
            cmd=['clang++','-target',arch+'-apple-ios15.0','-isysroot',str(sdk),'-std=c++17','-stdlib=libc++','-fobjc-arc','-fblocks','-fsyntax-only','-Werror=implicit-function-declaration','-Werror=return-type','-I'+str(P/'src'),'-I'+str(P/'backboard'),'-I'+temp,str(source)]
            r=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            results.append({'source':str(source.relative_to(P)),'target':arch,'exit':r.returncode,'output':r.stdout,'command':cmd})
report={'mode':'syntax-only, no object/link/Metal/deb','sdk':str(sdk),'results':results,'passed':all(r['exit']==0 for r in results),'nativeUIKitExecuted':False,'MetalCompiled':False,'debBuilt':False}
(P/'evidence/syntax.json').write_text(json.dumps(report,indent=2)+'\n')
for r in results:
 print(r['target'],r['source'],r['exit']);print(r['output'])
sys.exit(not report['passed'])
