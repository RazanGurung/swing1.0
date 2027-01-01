#!/usr/bin/env python3
"""Source fingerprint and approximate first-party import inventory; no secrets."""
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get('PEZ_AUDIT_REPORT_DIR', ROOT / 'performance-results/architecture-audit-2026-09-28'))
files = []
for folder in ['cmd', 'internal', 'pkg', 'web/src']:
    for path in (ROOT / folder).rglob('*'):
        if path.suffix not in ['.go', '.js', '.mjs'] or not path.is_file():
            continue
        relative = path.relative_to(ROOT).as_posix()
        data = path.read_bytes()
        source = data.decode()
        test = '_test.go' in relative or '__tests__' in relative or '/test-utils/' in relative or '/testutil/' in relative
        imports = re.findall(r'(?:from\s+|import\s*\(\s*|import\s+)[\'\"]([^\'\"]+)[\'\"]', source) if path.suffix != '.go' else re.findall(r'"(hyperliquid-go/[^"\n]+)"', source)
        files.append({'path': relative, 'sha256': hashlib.sha256(data).hexdigest(), 'lines': len(source.splitlines()),
                      'testOrFixture': test, 'imports': sorted(set(imports)),
                      'review': 'structural inventory plus compiler/test coverage; manual review tracked by subsystem in report'})
extra = ['go.mod','go.sum','web/package.json','web/package-lock.json','web/build.mjs','Makefile','internal/middleware/api-route-policy.json']
for relative in extra:
    path = ROOT / relative
    data = path.read_bytes()
    files.append({'path':relative,'sha256':hashlib.sha256(data).hexdigest(),'lines':len(data.splitlines()),'testOrFixture':False,'imports':[],
                  'review':'build/dependency configuration review'})
# Use the same parsed ESM graph as the regression gate. Lazy runtime imports
# remain separately visible instead of inflating static-cycle counts.
frontend = json.loads(subprocess.check_output(
    ['node', str(ROOT / 'scripts/lib/frontend-imports.mjs'), str(ROOT)], text=True))
cycles = frontend['staticCycles']
production = [f for f in files if not f['testOrFixture'] and f['path'] not in extra]
report = {'scope':'First-party sources only. Third-party vendor/node_modules excluded from manual line coverage.',
          'method':'SHA-256 source fingerprints; parsed static/lazy JavaScript imports; compiler/test/build and subsystem manual review.',
          'productionModules':len(production),'productionLines':sum(f['lines'] for f in production),
          'testAndFixtureModules':sum(f['testOrFixture'] for f in files),
          'moduleCountsByTree':dict(Counter(f['path'].split('/')[0] for f in production)),
          'frontendImportCycles':cycles,'frontendDynamicImports':frontend['dynamicImports'],'files':sorted(files,key=lambda f:f['path'])}
OUT.mkdir(parents=True,exist_ok=True)
(OUT/'source-inventory.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k not in ['files','frontendImportCycles','frontendDynamicImports']}))
print('Frontend static import SCC sizes:',[len(c) for c in cycles])
