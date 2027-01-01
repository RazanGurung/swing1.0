import { escapeHtml as esc } from '../utils/html.js';
import { fmtNum } from './format.js';
const n=(v,d=5)=>Number.isFinite(v)?fmtNum(v,d):'—';
const date=t=>Number.isFinite(t)?new Date(t).toISOString().slice(0,16).replace('T',' '):'—';
const delta=v=>Number.isFinite(v)?(v>0?'+':'')+n(v):'—';
const cash=v=>Number.isFinite(v)?(v<0?'−':v>0?'+':'')+'$'+Math.abs(v).toFixed(2):'—';
const model=k=>k[0].toUpperCase()+k.slice(1).replace('_adjusted',' · adjusted');
const note=x=>'<div class="rl-note">'+esc(x)+'</div>';
const section=(title,body)=>'<section class="rl-sec"><div class="rl-sec-title">'+esc(title)+'</div>'+body+'</section>';
const tile=(label,value,sub)=>'<div class="rl-metric"><div class="rl-metric-label">'+esc(label)+'</div><div class="rl-metric-value">'+esc(String(value))+'</div><div class="rl-metric-sub">'+esc(sub)+'</div></div>';
function grid(cols,rows){
  return '<div class="rl-table-wrap"><table class="rl-table"><thead><tr>'+cols.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map((x,i)=>'<td class="'+(i?'n':'')+'">'+esc(String(x))+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
}

const names={structure:'Market structure',levels:'Support / resistance',volume_reference:'Volume reference',transition:'Trend transition'};
const label=r=>names[r.id.slice(0,-4)]+' · '+r.id.slice(-3);
export function analyticalLearning(resp,now){
  const d=resp?.data?.analytical_learning;
  if(!d?.items?.length)return note('Independent analytical evaluation unavailable.');
  const stale=now-d.at>600000||now<d.at-60000||resp?.freshness?.stale;
  const verdict=r=>stale?'Stale snapshot':d.issues.some(x=>x.id==='all'||x.id===r.id)?'Review required':r.last?.verdict||(r.version===1?'Baseline only':'Insufficient evidence');
  const rows=d.items;
  const a=rows[0].progress;
  const group=(title,items,price)=>section(title,grid(['Model','Version','Verdict','Latest P','Frozen P','Scored','Brier','V1 gain','Prior gain','Frequency gain',...(price?['Net $','Lift $']:[])],items.map(r=>{
    const z=r.overall;
    return [label(r),r.version,verdict(r),n(r.p),n(r.frozen),z.n,n(z.brier),delta(z.gain),delta(r.versions[0].prev),delta(z.frequency),...(price?[cash(z.net),cash(z.lift)]:[])];
  })));
  return '<div class="rl-metrics">'+tile('Live models',rows.length,'BTC and ETH')+
    tile('Forward forecasts',rows.reduce((s,r)=>s+r.registered,0),'Registered before target open')+
    tile('Scored forecasts',rows.reduce((s,r)=>s+r.overall.n,0),'Updated after target close')+
    tile('Historical studies',d.archive.length,'Separate from forward results')+'</div>'+
    note('Updated '+date(d.at)+' UTC · First target '+date(d.first)+' UTC. Positive gains mean lower error. A dash means no measurement.')+
    (stale?'<div class="rl-warnbox">Update overdue. Historical readings only.</div>':'')+
    (d.issues.length?note(d.issues.map(x=>x.id+' · '+x.msg).join(' / ')):'')+
    group('Probability of a positive eight-hour return',rows.filter(r=>!r.id.startsWith('transition')),true)+
    note('Detailed predictions are replayed independently, even when the model selected its direction benchmark. Matched $500 paper comparisons include costs. Lift compares net P&L with frozen v1.')+
    group('Probability of a trend-state change',rows.filter(r=>r.id.startsWith('transition')),false)+
    note('A change in trend state is a separate outcome. It carries no long or short instruction and has no simulated P&L.')+
    section('Review · '+date(a.start).slice(0,10)+' to '+date(a.end).slice(0,10),
      note('Each 84-day review needs 12 weeks with at least 40 of 42 labels each, plus 84 predictions different from frozen v1. Weekly paired tests use a 0.001 Brier margin and correct for eight streams.')+
      grid(['Model','Weeks','Changes','Missing','1d gain','7d gain','30d gain','Last review end','Review gain'],rows.map(r=>[label(r),r.progress.weeks+'/12',r.progress.changed+'/84',r.missing,...r.windows.map(delta),date(r.last?.end),delta(r.last?.gain)])))+
    section('Forecast quality and retraining',grid(['Model','Accuracy %','Log loss','Bias','Repeat errors / follow-ups','Latest fit UTC','Selected','Warnings'],rows.map(r=>{
      const x=r.overall;
      return [label(r),n(x.accuracy,1),n(x.logloss),n(x.bias),x.followups?x.repeat+' / '+x.followups:'—',date(r.created),r.selected,r.flags.join(', ')||'—'];
    })))+
    section('Recent fitted versions',grid(['Model','Version','Scored','Brier','V1 gain','Prior gain'],rows.flatMap(r=>r.versions.map(x=>[label(r),x.version,x.n,n(x.brier),delta(x.gain),delta(x.prev)]))))+
    section('Historical studies · archived evidence only',
      note('Rejected and inconclusive studies have no live learning verdict. Only matching assets, windows, outcomes and metrics are paired. CRPS uses archived distribution losses. Other scores are recomputed from predictions.')+
      (d.archive_error?note('Archive unavailable · '+d.archive_error):grid(['Study','Status','Version','Metric','Latest N','Mean loss','Prior','Matched N','Prior gain'],d.archive.map(x=>[x.name,x.status,x.version,x.metric,n(x.count,0),n(x.loss),x.prior||'—',n(x.paired,0),delta(x.gain)]))))+
    note('For the two directional ML engines and frozen volatility study, see ML Improvement.');
}
