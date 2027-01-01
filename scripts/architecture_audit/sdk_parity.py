#!/usr/bin/env python3
"""Execute selected, unmodified official SDK functions offline with a public test key."""
import ast
import hashlib
import json
import sys
from pathlib import Path

import msgpack
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak, to_hex

root = Path(__file__).resolve().parents[2]
out = Path(sys.argv[2]) if len(sys.argv) > 2 else root / 'performance-results/architecture-audit-2026-09-28'
source_path = Path(sys.argv[1])
source = source_path.read_bytes()
names = {'address_to_bytes','action_hash','construct_phantom_agent','l1_payload','sign_l1_action','sign_inner'}
tree = ast.parse(source)
functions = [node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
assert {node.name for node in functions} == names
namespace = dict(msgpack=msgpack,Account=Account,encode_typed_data=encode_typed_data,keccak=keccak,to_hex=to_hex)
exec(compile(ast.Module(body=functions,type_ignores=[]),str(source_path),'exec'),namespace)
wallet = Account.from_key('0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef')
cases = json.loads((out/'signing-cases.json').read_text())
rows = []
for case in cases:
    official = namespace['sign_l1_action'](wallet,case['action'],None,case['nonce'],case['expiresAfter'],case['mainnet'])
    ours = case['signature']
    equal = all(int(ours[key],16)==int(official[key],16) for key in ['r','s']) and ours['v']==official['v']
    rows.append({'name':case['name'],'variant':case['variant'],'equal':equal})
report = {'reference':'https://raw.githubusercontent.com/hyperliquid-dex/hyperliquid-python-sdk/master/hyperliquid/utils/signing.py',
          'referenceSha256':hashlib.sha256(source).hexdigest(),'method':'Selected official function AST nodes executed without modification; actual Go typed actions exported by the signing parity test. Numeric r/s/v comparison.',
          'cases':rows,'total':len(rows),'mismatches':sum(not row['equal'] for row in rows)}
(out/'official-sdk-parity.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
sys.exit(bool(report['mismatches']))
