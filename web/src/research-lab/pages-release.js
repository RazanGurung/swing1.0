// Installed Release: what the deployment receipt says is installed. It is written at activation and never compares itself with GitHub.
import { esc, tile, tiles, sec, note, warn, empty, pill, table, stateGate } from './ui-kit.js';
import { humanize } from './format.js';

export const RELEASE_NEEDS = ['release'];

const short = (s) => (s ? String(s).slice(0, 12) : 'not recorded');
const yesNo = (v) => (v === true ? pill('Matches package', 'active') : v === false ? pill('Differs from package', 'bad') : pill('Not recorded', 'warn'));

export function uxRelease(ctx) {
  const r = ctx.api.release;
  const gate = stateGate(r, 'Installed release receipt');
  if (gate) return `${gate}${note('The receipt is written only when a deployment reaches the ACTIVE state. Until then no installed release is claimed.')}`;
  const d = r?.data;
  if (!d) return empty('Installed release receipt not published', 'No installed-release.json has been written on this server.');
  const files = Object.entries(d.source_digests || {}).map(([k, v]) => ({ k, v }));
  return `${d.compared_with_github === false ? note('Recorded at activation. It states what was installed and does not claim the installation equals the latest GitHub revision.') : ''}
    ${d.activation_status && d.activation_status !== 'ACTIVE' ? warn(`Deployment state is ${esc(d.activation_status)}, not ACTIVE.`) : ''}
    ${sec('Installed release', tiles([
      tile('Release', esc(d.release || 'not recorded'), esc(d.release_candidate || ''), 'neutral'),
      tile('Revision', esc(short(d.revision)), 'git commit', 'neutral'),
      tile('Installed at', esc(d.installed_at || 'not recorded'), 'UTC', 'neutral'),
      tile('Activation', esc(humanize(d.activation_status || 'unknown')), `${d.deployment_journal_entries ?? 0} journal entries`, d.activation_status === 'ACTIVE' ? 'good' : 'warn'),
    ]))}
    ${sec('Installed artifacts versus the package', table({ id: 'rel-art', emptyText: 'No artifacts recorded.', rows: [
      { a: 'Server binary', m: d.backend?.matches_package }, { a: 'Frontend index', m: d.installed_frontend_index_matches_package },
    ], cols: [{ key: 'a', label: 'Artifact' }, { key: 'm', label: 'Status', fmt: (x) => yesNo(x.m) }] }))}
    ${sec('Source digests', table({ id: 'rel-src', rows: files, emptyText: 'No source digests recorded.', cols: [{ key: 'k', label: 'Source' }, { key: 'v', label: 'SHA-256', fmt: (x) => esc(short(x.v)) }] }))}
    ${d.previous_release ? sec('Previous release', `<p class="rl-dim">${esc(d.previous_release.release || 'unreadable')} · ${esc(short(d.previous_release.revision))}</p>`) : ''}`;
}
