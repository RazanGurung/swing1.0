// @vitest-environment jsdom
import { describe, it, expect } from 'vitest';
import { brand, brandDom, portfolioLabel, BRAIN, CI } from '../format.js';

describe('official naming: text', () => {
  it('uses JEV Brain for every product name in the naming table', () => {
    const table = {
      'Decision Fusion': 'JEV Brain', 'Central Decision Fusion': 'JEV Brain', 'Fusion Intelligence': 'JEV Brain', 'Fusion Engine': 'JEV Brain', 'Fusion Model': 'JEV Brain',
      'Fusion Dashboard': 'JEV Brain Dashboard', 'Fusion Decisions': 'JEV Brain Decisions', 'Fusion Portfolio': 'JEV Brain Portfolio', 'Fusion Paper Trading': 'JEV Brain Paper Trading',
      'Fusion Performance': 'JEV Brain Performance', 'Fusion Learning': 'JEV Brain Learning', 'Fusion Evaluation': 'JEV Brain Evaluation', 'Fusion Challengers': 'JEV Brain Challengers',
      'Fusion Champion': 'JEV Brain Champion', 'Fusion Frozen Baseline': 'JEV Brain Frozen Baseline', 'Fusion Investigations': 'JEV Brain Investigations',
      'Original Central Intelligence': 'Original CI \u2014 Benchmark', 'Central Intelligence Portfolio': 'Original CI Benchmark Portfolio', 'Central vs Fusion': 'Original CI vs JEV Brain',
      'Central versus Fusion': 'Original CI vs JEV Brain', 'Original Central vs Fusion': 'Original CI vs JEV Brain', 'Original Central vs JEV Brain': 'Original CI vs JEV Brain',
      'JEV Central Brain': 'JEV Brain', 'Central Brain': 'JEV Brain', 'Main portfolio (JEV Central Brain)': 'Main portfolio (JEV Brain)',
      'Original Central (benchmark)': 'Original CI \u2014 Benchmark',
    };
    for (const [from, to] of Object.entries(table)) expect(brand(from), from).toBe(to);
  });
  it('is case-tolerant in prose and possessive-safe', () => {
    expect(brand("Fusion's decision")).toBe("JEV Brain's decision");
    expect(brand('the fusion engine decides')).toBe('the JEV Brain decides');
  });
  it('never touches technical identifiers', () => {
    for (const id of ['fusion-lab', 'fusion.db', 'fusion_decisions', 'fusion_decision_inputs', 'fusion_engine_usage', 'fusion_positions', 'fusion_position_results', 'fusion-primary',
      'fusion-engine-observer.timer', 'fusion-engine-analysis.timer', 'fusion-engine-positions.timer', 'fusion-engine-evaluator.timer', '/api/research/fusion/', '/api/research/fusion/brain',
      'fusion-lab/releases/abe34a3-pre1', 'fusion/brain_specialists.json']) expect(brand(id), id).toBe(id);
    expect(brand('Source: fusion-lab, table fusion_decisions')).toBe('Source: fusion-lab, table fusion_decisions');
  });
  it('keeps the mathematical sense of the word', () => {
    expect(brand('forecast fusion of six members')).toBe('forecast fusion of six members');
    expect(brand('sensor fusion')).toBe('sensor fusion');
    expect(brand('probability fusion')).toBe('probability fusion');
  });
  it('is idempotent and the identity on text that names nothing', () => {
    const once = brand('Fusion Decisions and Central vs Fusion');
    expect(brand(once)).toBe(once);
    expect(brand('Risk and leverage')).toBe('Risk and leverage');
    expect(brand(null)).toBe(null);
    expect(brand(undefined)).toBe(undefined);
    expect(brand(5)).toBe(5);
  });
  it('does not present Central as a second authority and does not rename plain Central elsewhere', () => {
    expect(brand('Central ROI (matched)')).toBe('Central ROI (matched)');            // only the table's names change; ordinary uses are not rewritten
    expect(brand('Original Central Intelligence')).toContain('Benchmark');
  });
});

describe('official naming: portfolio labels', () => {
  it('names the primary portfolio and keeps others readable', () => {
    expect(portfolioLabel('fusion-primary')).toBe(`${BRAIN} \u2014 Primary Portfolio`);
    expect(portfolioLabel('fusion-frozen-baseline')).toBe(`${BRAIN} Frozen Baseline`);
    expect(portfolioLabel('fusion-challenger-002')).toBe(`${BRAIN} Challenger 002`);
    expect(portfolioLabel('fusion-ablation-no-regime')).toBe(`${BRAIN} ablation \u2014 no regime`);
    expect(portfolioLabel('Central')).toBe(`${CI} \u2014 Benchmark`);
    expect(portfolioLabel('something-else')).toBeNull();
  });
});

describe('official naming: DOM', () => {
  const html = `<div id="r"><h3>Fusion Decisions</h3><p>Central vs Fusion</p>
    <table><tr><td>fusion-primary</td><td>fusion-frozen-baseline</td><td>Central</td><td>fusion_decisions</td></tr></table>
    <code>fusion-lab</code><pre>fusion.db</pre><span data-tech="1">fusion-lab</span>
    <button aria-label="Open Fusion Dashboard" title="Fusion Performance">x</button>
    <select id="sel"><option value="fusion-primary">fusion-primary</option></select><p>forecast fusion</p></div>`;
  const root = () => { document.body.innerHTML = html; return document.getElementById('r'); };

  it('renames visible text and accessible labels', () => {
    const r = brandDom(root());
    expect(r.querySelector('h3').textContent).toBe('JEV Brain Decisions');
    expect(r.querySelector('p').textContent).toBe('Original CI vs JEV Brain');
    const b = r.querySelector('button');
    expect(b.getAttribute('aria-label')).toBe('Open JEV Brain Dashboard');
    expect(b.getAttribute('title')).toBe('JEV Brain Performance');
  });
  it('shows portfolio names in cells and keeps the identifier as secondary technical information', () => {
    const cells = [...brandDom(root()).querySelectorAll('td')];
    expect(cells[0].textContent).toBe(`${BRAIN} \u2014 Primary Portfolio`);
    expect(cells[0].getAttribute('title')).toBe('Technical identifier: fusion-primary');
    expect(cells[1].textContent).toBe(`${BRAIN} Frozen Baseline`);
    expect(cells[2].textContent).toBe(`${CI} \u2014 Benchmark`);
    expect(cells[3].textContent).toBe('fusion_decisions');
  });
  it('leaves code, pre, data-tech, option values and mathematical wording untouched', () => {
    const r = brandDom(root());
    expect(r.querySelector('code').textContent).toBe('fusion-lab');
    expect(r.querySelector('pre').textContent).toBe('fusion.db');
    expect(r.querySelector('[data-tech]').textContent).toBe('fusion-lab');
    expect(r.querySelector('option').getAttribute('value')).toBe('fusion-primary');
    expect([...r.querySelectorAll('p')].pop().textContent).toBe('forecast fusion');
  });
  it('is idempotent', () => {
    const r = root();
    brandDom(r);
    const once = r.innerHTML;
    brandDom(r);
    expect(r.innerHTML).toBe(once);
  });
});
