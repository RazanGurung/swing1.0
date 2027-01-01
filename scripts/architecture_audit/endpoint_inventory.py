#!/usr/bin/env python3
"""Regenerate the first-party HTTP/WS wiring inventory without reading runtime data.

Literal/import scanning is a review aid, not proof of execution or reachability.
The audit document records manually traced service and origin contracts.
"""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HANDLER_FILES = {
    'orderHandler': 'internal/handlers/http/order_handler.go',
    'accountHandler': 'internal/handlers/http/account_handler.go',
    'marketHandler': 'internal/handlers/http/market_handler.go',
    'botHandler': 'internal/handlers/http/bot_handler.go',
    'jevHandler': 'internal/handlers/http/jev_handler.go',
}
ORIGINS = {
    'orderHandler': ['internal/services/order_service*.go', 'internal/infrastructure/exchange/hyperliquid_execution*.go', 'internal/infrastructure/exchange/hlwire.go', 'Hyperliquid /exchange; execution journal and protection state'],
    'accountHandler': ['internal/services/account_service.go', 'internal/services/account_runtime.go', 'internal/infrastructure/exchange/hyperliquid_account*.go', 'Hyperliquid /info; signed close/leverage/margin also /exchange'],
    'marketHandler': ['internal/services/market_data_service.go', 'internal/services/mispricing.go', 'internal/services/market_data_news.go', 'internal/services/market_news_aggregator.go', 'Hyperliquid /info; RSS/Atom and market reference providers; metadata cache'],
    'botHandler': ['internal/services/bot_service*.go', 'Bot runtime state; candle store; exchange adapter /info and /exchange'],
    'jevHandler': ['internal/services/jev_service.go', 'internal/infrastructure/typesafe/client.go', 'Hyperliquid book/context/candles plus optional TypeSafe model and deterministic fallback'],
}


def line_of(source, offset):
    return source.count('\n', 0, offset) + 1


def generate():
    sources = {}
    graph = {}
    references = defaultdict(list)
    for path in sorted((ROOT / 'web/src').rglob('*.js')):
        relative = path.relative_to(ROOT).as_posix()
        if '/__tests__/' in relative or '/test-utils/' in relative:
            continue
        source = path.read_text()
        sources[relative] = source
        graph[relative] = []
        for match in re.finditer(r'''(?:from\s+|import\s*\(\s*|import\s+)["']([^"']+)["']''', source):
            name = match[1]
            if name.startswith('.'):
                target = (path.parent / name).resolve()
                if target.is_relative_to(ROOT):
                    graph[relative].append(target.relative_to(ROOT).as_posix())
        for match in re.finditer(r'''["'`](/api/[A-Za-z0-9_/-]+)(?:[?$"'`])''', source):
            line = source.splitlines()[line_of(source, match.start()) - 1].strip()
            if line.startswith('//') or line.startswith('*'):
                continue
            references[match[1]].append({'file': relative, 'line': line_of(source, match.start()), 'context': line})

    router = (ROOT / 'cmd/server/main.go').read_text()
    policy = {(item['method'], item['route']): item['auditIntercept']
              for item in json.loads((ROOT / 'internal/middleware/api-route-policy.json').read_text())}
    routes = []
    for match in re.finditer(r'r\.(GET|POST|PUT|DELETE|PATCH)\("(/api/[^"\n]+)",\s*([\w.]+)', router):
        method, route, handler = match.groups()
        owner = handler.split('.')[0]
        file = HANDLER_FILES.get(owner)
        name = handler.split('.')[-1]
        if name == 'preloadHint':
            name = 'preloadHintHandler'
        if file is None:
            candidates = list((ROOT / 'cmd/server').glob('*.go'))
            if handler.startswith('runtime.wsManager.'):
                candidates = list((ROOT / 'internal/handlers/websocket').glob('*.go'))
            for candidate in candidates:
                if not candidate.name.endswith('_test.go') and re.search(r'func\s+(?:\([^\n]*\)\s+)?' + re.escape(name) + r'\(', candidate.read_text()):
                    file = candidate.relative_to(ROOT).as_posix()
                    break
        handler_line = None
        if file:
            source = (ROOT / file).read_text()
            found = re.search(r'func\s+(?:\([^\n]*\)\s+)?' + re.escape(name) + r'\(', source)
            if found:
                handler_line = line_of(source, found.start())
        refs = references.get(route, [])
        callers = {ref['file'] for ref in refs}
        ancestors = set(callers)
        while True:
            parents = {module for module, imports in graph.items() if any(child in ancestors for child in imports)}
            if parents <= ancestors:
                break
            ancestors |= parents
        routes.append({'method': method, 'route': route, 'handler': handler,
                       'routerLine': line_of(router, match.start()), 'handlerFile': file, 'handlerLine': handler_line,
                       'frontendReferences': refs, 'frontendImportAncestors': sorted(ancestors),
                       'apiTokenPolicy': (method, route) in policy,
                       'auditIntercept': policy.get((method, route)),
                       'originTraceFamily': ORIGINS.get(owner, []),
                       'conditional': route.startswith('/api/jev/') or route == '/api/preload-hint'})
    registered = {item['route'] for item in routes}
    shell = (ROOT / 'web/index.html').read_text()
    actions = sorted(set(re.findall(r'data-(?:action|input-action|change-action|submit-action|enter-action)="([^"]+)"', shell)))
    return {
        'method': 'Literal endpoint and import scanning; manually reviewed origins are in the audit Markdown. A registry entry is not necessarily a live caller.',
        'apiOperations': len(routes), 'uniqueAPIPaths': len(registered),
        'unregisteredFrontendPaths': sorted(set(references) - registered),
        'operationsWithoutLiteralFrontendReferences': [f"{item['method']} {item['route']}" for item in routes if not item['frontendReferences']],
        'unresolvedHandlers': [item['handler'] for item in routes if not item['handlerFile']],
        'staticShellActions': actions, 'routes': routes,
        'frontendProductionFiles': len(sources),
        'sourceFingerprints': {name: hashlib.sha256(source.encode()).hexdigest() for name, source in sources.items()},
        'routerSHA256': hashlib.sha256(router.encode()).hexdigest(),
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = generate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: result[key] for key in ['apiOperations', 'uniqueAPIPaths', 'frontendProductionFiles', 'unregisteredFrontendPaths', 'unresolvedHandlers', 'operationsWithoutLiteralFrontendReferences']}))
