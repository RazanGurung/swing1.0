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
export function mlLearning(resp,now){
  const d=resp?.data?.ml_learning;
  if(!d?.items?.length)return note('Independent ML tracking unavailable. No learning verdict is available.');
  const stale=now-d.at>600000||now<d.at-60000||resp?.freshness?.stale;
  const warning=stale?'Stale snapshot':d.issues.length?'Review required':'';
  const verdict=r=>warning||r.last?.verdict||(r.v===1?'Baseline only':'Insufficient evidence');
  const current=d.items[0].progress;
  const scored=d.items.reduce((s,r)=>s+r.overall.n,0);
  const total=key=>d.items.reduce((s,r)=>s+r[key],0);
  const scoredChanges=d.items.reduce((s,r)=>s+r.overall.changed,0);
  const versions=d.versions.filter(x=>x.v>1);
  const top='<div class="rl-metrics">'+tile('Forecast streams',d.items.length,'Raw and adjusted · BTC and ETH')+
    tile('Scored forecasts',scored,total('waiting')+' awaiting outcomes · '+total('missing')+' missing')+
    tile('Changed predictions',scoredChanges,'Scored against frozen v1')+
    tile('Improving',warning?'—':d.items.filter(x=>verdict(x)==='Improving').length,warning||'Completed review windows only')+'</div>';
  const group=asset=>{
    const rows=d.items.filter(x=>x.asset===asset);
    if(!rows.length)return note(asset+' reporting unavailable');
    const base=rows[0];
    return section(asset+' · v'+base.v+' · next target '+date(base.target)+' UTC',
      grid(['Model','Verdict','P(up)','V1 P(up)','Scored','Live Brier','V1 Brier','Gain vs v1','Gain vs frequency','Latest vs prior','Net $','Lift vs v1','Priced'],rows.map(r=>{
        const z=r.overall;
        return [model(r.model)+(r.selected?' • selected':''),verdict(r),n(r.last_p),n(r.last_f),z.n,n(z.brier),n(z.frozen),delta(z.gain),delta(z.frequency),delta(r.latest.prev),cash(z.net),cash(z.lift),z.trades];
      }))+note(base.v===1?'No retrain yet. Version 1 is the control. Identical forecasts cannot demonstrate learning.':'Latest vs prior uses only the newest version on the same future inputs. The v1 comparison spans all registered forecasts.'));
  };
  const all=d.items;
  return top+note('Updated '+date(d.at)+' UTC · First target '+date(d.first)+' UTC · Positive gains mean lower forecast error. A dash means no measurement.')+
    (warning?'<div class="rl-warnbox">'+esc(warning+' '+d.issues.join(' · '))+'</div>':'')+
    group('BTC')+group('ETH')+
    note('Each control uses the original fitted coefficients, scales and calibration on the same inputs. Net and lift use common $500 simulated exposures after costs. Priced counts include skips. Model selection is separate from paper execution.')+
    section('Independent review · '+date(current.start).slice(0,10)+' to '+date(current.end).slice(0,10),
      note('A verdict requires 12 weeks with at least 40 of 42 outcomes each and 84 changed probabilities. Weekly paired sign flips test a 0.001 Brier improvement margin. Thresholds account for 12 comparisons per window.')+
      grid(['Asset','Model','Weeks','Changed','Latest review end','Review gain','Latest verdict'],all.map(r=>[r.asset,model(r.model),r.progress.weeks+'/12',r.progress.changed+'/84',date(r.last?.end),delta(r.last?.gain),verdict(r)])))+
    section('Forecast quality and repeat errors',grid(['Asset','Model','Accuracy %','Log loss','Bias','Repeat errors / follow-ups','1d gain','7d gain','30d gain'],all.map(r=>{
      const z=r.overall;return [r.asset,model(r.model),n(z.accuracy,1),n(z.logloss),n(z.bias),z.followups?z.repeat+' / '+z.followups:'—',...r.windows.map(w=>delta(w.gain))];
    }))+note('A repeat is another incorrect direction on the next adjacent forecast. Rolling changes are descriptive. Forecast windows overlap.'))+
    section('Retraining history',grid(['Asset','Version','Created UTC','Reason','Selected','Training warnings'],d.versions.map(r=>[r.asset,'v'+r.v,date(r.created),r.reason,r.selected,r.flags.join(', ')||'—'])))+
    (versions.length?section('Recent version comparisons',grid(['Asset','Model','Version','Scored','Gain vs v1','Gain vs prior'],all.flatMap(r=>r.by_version.filter(v=>v.version>1).map(v=>[r.asset,model(r.model),v.version,v.n,delta(v.gain),delta(v.prev)])))):'')+
    (d.fixed?section('Separate frozen study',note(d.fixed.name+' · '+d.fixed.lifecycle.replaceAll('_',' ')+'. Registry status only. No sealed results are used.')):'');
}
