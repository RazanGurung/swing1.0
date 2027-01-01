// Installed Release: what the deployment receipt says is installed. It is written during activation and never compares itself with GitHub.
// Nothing here is a secret: digests are shown truncated, no paths, addresses or logs.
import { esc, tile, tiles, sec, note, warn, empty, pill, table, stateGate } from './ui-kit.js';
import { humanize } from './format.js';

export const RELEASE_NEEDS = ['release'];

const short = (s) => (s ? String(s).slice(0, 12) : 'not recorded');
const yesNo = (v) => (v === true ? pill('Matches package', 'active') : v === false ? pill('Differs from package', 'bad') : pill('Not recorded', 'warn'));

// Receipt statuses written by deploy/deployment_state.py and the activation / rollback scripts.
const STATUS = {
  ACTIVE: ['Active', 'good', null],
  RECEIPT_PENDING: ['Incomplete installation', 'warn', 'The release is running and verified, but its final transition is not recorded. Run recover-deployment.sh.'],
  SUPERSEDED_SWAP_IN_PROGRESS: ['Partial deployment', 'warn', 'A newer release was being activated when this receipt was relabelled. The running release is not confirmed by this receipt.'],
  ROLLED_BACK_NO_PREVIOUS_RECEIPT: ['Rolled back', 'warn', 'The release was rolled back and no earlier receipt existed. The installed release is unknown.'],
};

function engines(e) {
  if (!e || typeof e === 'string') return `<p class="rl-dim">${esc(e || 'Not recorded')}. Research engine versions are not claimed by this receipt.</p>`;
  return table({ id: 'rel-eng', emptyText: 'No engine identities recorded.', rows: Object.entries(e).map(([k, v]) => ({ k, v })),
    cols: [{ key: 'k', label: 'Engine' }, { key: 'v', label: 'Current link', fmt: (x) => (x.v === 'NOT_INSTALLED_AS_CURRENT_LINK' ? pill('Unknown / not linked', 'warn') : esc(x.v)) }] });
}

export function uxRelease(ctx) {
  const r = ctx.api.release;
  const gate = stateGate(r, 'Installed release receipt');
  if (gate) return `${gate}${note('Receipt unavailable. A receipt is written only once a deployment is verified; until then no installed release is claimed, and the receipt is never inferred from the running code.')}`;
  const d = r?.data;
  if (!d) return empty('Installed release receipt not published', 'No installed-release.json has been written on this server.');
  const st = STATUS[d.activation_status] || [humanize(String(d.activation_status || 'unknown')), 'warn', 'The receipt records a status this page does not recognise; treat the installation as unconfirmed.'];
  const files = Object.entries(d.source_digests || {}).map(([k, v]) => ({ k, v }));
  const pending = Array.isArray(d.pending_limitations) ? d.pending_limitations : [];
  return `${d.compared_with_github === false ? note('Recorded at activation. It states what was installed and does not claim the installation equals the latest GitHub revision.') : ''}
    ${st[2] ? warn(esc(st[2])) : ''}${d.status_note ? note(esc(d.status_note)) : ''}
    ${sec('Installed release', tiles([
      tile('Release', esc(d.release || 'not recorded'), esc(d.release_candidate || ''), 'neutral'),
      tile('Revision', esc(short(d.revision)), 'git commit', 'neutral'),
      tile('Installed', esc(d.installed_at || 'not recorded'), 'UTC', 'neutral'),
      tile('Activated', esc(d.activated_at || 'not yet'), 'UTC', d.activated_at ? 'neutral' : 'warn'),
      tile('Status', esc(st[0]), esc(d.verification_status ? humanize(d.verification_status) : ''), st[1]),
      tile('Journal', esc(String(d.deployment_journal?.entries ?? 0)), 'recorded transitions', 'neutral'),
    ]))}
    ${sec('Expected release', '<p class="rl-dim">Not compared. The server never queries GitHub, so it cannot say whether a newer approved revision exists; that comparison is made by the operator with the package identity shown here.</p>')}
    ${sec('Verified artifact identity', table({ id: 'rel-art', emptyText: 'No artifacts recorded.', rows: [
      { a: 'Server binary', m: d.backend?.matches_package }, { a: 'Frontend entry', m: d.installed_frontend_index_matches_package },
    ], cols: [{ key: 'a', label: 'Artifact' }, { key: 'm', label: 'Status', fmt: (x) => yesNo(x.m) }] }))}
    <p class="rl-dim">Package identity ${esc(short(d.package_identity))} · source tree ${esc(short(d.source_tree))}</p>
    ${sec('Research engine versions', engines(d.engine_identities))}
    ${sec('Source digests', table({ id: 'rel-src', rows: files, emptyText: 'No source digests recorded.', cols: [{ key: 'k', label: 'Source' }, { key: 'v', label: 'SHA-256', fmt: (x) => esc(short(x.v)) }] }))}
    ${d.previous_release ? sec('Previous release', `<p class="rl-dim">${esc(d.previous_release.release || 'unreadable')} · ${esc(short(d.previous_release.revision))}</p>`) : ''}
    ${d.migration_receipt ? sec('Migration', `<p class="rl-dim">Migration receipt ${esc(String(d.migration_receipt))}</p>`) : sec('Migration', '<p class="rl-dim">No migration receipt is recorded for this release; a pending database migration is shown by the engine pages as maintenance required.</p>')}
    ${pending.length ? sec('Pending limitations', `<ul>${pending.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`) : ''}`;
}
