#!/usr/bin/env python3.12
"""Record the native-burner digest in the limits-e2e pod manifests.

Reads image.json written by build-burner-image.py and replaces the
REPLACE_WITH_DIGEST placeholder (or an earlier burner digest) in every
*.yaml of --manifests.  Only the burner image reference is touched; a
manifest without one is left alone.  Prints the BURNER_IMAGE value for
run-limits-e2e.sh.  --check verifies instead of writing.
"""
import argparse,json,re,sys
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--image-json',type=Path,required=True)
p.add_argument('--manifests',type=Path,required=True)
p.add_argument('--check',action='store_true')
a=p.parse_args()
m=json.loads(a.image_json.read_text())['manifest']
if not re.fullmatch('sha256:[0-9a-f]{64}',m):p.error('bad manifest digest in image.json')
ref='127.0.0.1:5000/5bsd/native-burner@'+m
pat=re.compile(r'127\.0\.0\.1:5000/5bsd/native-burner@sha256:(?:REPLACE_WITH_DIGEST|[0-9a-f]{64})')
bad=0
for f in sorted(a.manifests.glob('*.yaml')):
 t=f.read_text();n=len(pat.findall(t))
 if not n:continue
 new=pat.sub(ref,t)
 if a.check:
  if new!=t:print('STALE',f);bad+=1
  else:print('OK',f,n)
 else:
  if new!=t:f.write_text(new)
  print('SET',f,n)
print('BURNER_IMAGE='+ref)
sys.exit(1 if bad else 0)
