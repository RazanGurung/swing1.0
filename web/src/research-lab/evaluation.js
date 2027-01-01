import { escapeHtml as esc } from '../utils/html.js';
import { fmtNum } from './format.js';
const n=(x,d=2)=>Number.isFinite(x)?fmtNum(x,d):'—';
const money=x=>Number.isFinite(x)?(x<0?'−':x>0?'+':'')+'$'+Math.abs(x).toFixed(2):'—';
const utc=t=>new Date(t).toISOString().slice(0,16).replace('T',' ');
const name=x=>({Adaptive:'Adaptive Central',Frozen:'Frozen Central',Equal:'Equal weight',volume_reference:'Volume reference'}[x]||x[0].toUpperCase()+x.slice(1));
const action=x=>x===1?'Long':x===-1?'Short':'Skip';
const note=s=>'<div class="rl-note">'+esc(s)+'</div>';
const section=(title,body)=>'<section class="rl-sec"><div class="rl-sec-title">'+esc(title)+'</div>'+body+'</section>';
const tile=(title,value,sub)=>'<div class="rl-metric"><div class="rl-metric-label">'+esc(title)+'</div><div class="rl-metric-value">'+esc(value)+'</div><div class="rl-metric-sub">'+esc(sub)+'</div></div>';
function table(header,rows){
  if(!rows.length)return note('No eligible observations yet.');
  return '<div class="rl-table-wrap"><table class="rl-table"><thead><tr>'+header.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map((v,i)=>'<td class="'+(i?'n':'')+'">'+esc(String(v))+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
}
function chart(d){
  if(!d.curve.length)return note('The equity chart starts when the first eight-hour comparison closes.');
  const points=[[d.first-14400000,d.series.map(()=>10000)],...d.curve];
  const all=points.flatMap(p=>p[1]);
  const lo=Math.min(...all)-.5, hi=Math.max(...all)+.5;
  const x=t=>88+790*(t-points[0][0])/(points.at(-1)[0]-points[0][0]);
  const y=v=>15+173*(hi-v)/(hi-lo);
  const palette=['#2bc7a1','#f6ab46','#8798ff','#ef719b','#87cdea','#c783ed','#70b058','#b89068','#86939d','#ccca62'];
  const paths=d.series.map((m,i)=>'<polyline fill="none" stroke="'+palette[i]+'" stroke-width="'+(i===0?3:1.6)+'" '+(i===1?'stroke-dasharray="6 4"':'')+' points="'+points.map(([t,a])=>x(t).toFixed(2)+','+y(a[i]).toFixed(2)).join(' ')+'"><title>'+esc(name(m))+'</title></polyline>').reverse().join('');
  return '<svg viewBox="0 0 900 218" style="width:100%;max-height:280px" role="img" aria-label="Matched equity in USD by entry time">'+[hi,10000,lo].map(v=>'<path d="M86 '+y(v)+' H880" stroke="currentColor" opacity=".18"/><text x="80" y="'+(y(v)+4)+'" font-size="12" fill="currentColor" text-anchor="end">'+n(v)+'</text>').join('')+paths+'<text x="87" y="211" fill="currentColor" font-size="12">Start · $10,000</text><text x="880" y="211" fill="currentColor" text-anchor="end" font-size="12">'+utc(points.at(-1)[0])+' UTC</text></svg><div style="display:flex;flex-wrap:wrap;gap:10px;font-size:12px">'+d.series.map((m,i)=>'<span><b style="color:'+palette[i]+'">━</b> '+esc(name(m))+'</span>').join('')+'</div>';
}
export function evaluation(resp,now){
  const d=resp?.data?.intelligence_evaluation;
  if(!d)return note('Independent evaluation unavailable. No performance verdict can be drawn.');
  const stale=now-d.at>240000||now<d.at-60000||resp?.freshness?.stale;
  const a=d.assessment,last=d.reviews[0],l=d.learning,full=d.periods.at(-1);
  const verdict=stale?'Stale data':d.issues.length?'Review required':last?.verdict||a.verdict;
  const head='<div class="rl-metrics">'+tile('Learning verdict',verdict,last?'Last completed review':'First review in progress')+
    tile('Adaptive vs frozen',money(full.lift),'Matched net P&L difference')+tile('Vs best individual',money(full.edge),full.leader?name(full.leader):'No settled comparisons')+
    tile('Matched opportunities',d.count,d.scored+' with direction labels')+'</div>';
  return head+note('Updated '+utc(d.at)+' UTC · First target '+utc(d.first)+' UTC · Paper research only')+
   (stale?'<div class="rl-warnbox">Update overdue. Historical readings only.</div>':'')+
   (d.issues.length?'<div class="rl-warnbox">'+esc(d.issues.join(' · '))+'</div>':'')+
   section('Independent review · '+utc(a.start).slice(0,10)+' to '+utc(a.end).slice(0,10),
      '<div class="rl-metrics">'+tile('Complete days',a.complete+' / 90','At least 86 required')+tile('Changed decisions',a.changed+' / 30','Adaptive vs frozen')+
      tile('Excluded or missing',d.missing+(d.counts['missing entry']||0)+(d.counts['incomplete exit or funding']||0),'All windows · missing data never counts as a skip')+'</div>'+
      note('Every 90 days the evaluator compares daily net P&L using a 95% week-block bootstrap interval. Improvement requires the full interval above +$0.50/day. Deterioration requires it below −$0.50/day. An interval inside that band means practically unchanged.')+
      (last?table(['End UTC','Verdict','95% interval per day','Complete days','Changes'],d.reviews.map(r=>[utc(r.end).slice(0,10),r.verdict,r.interval?.map(money).join(' to ')||'—',r.complete,r.changed])):''))+
   section('Matched leaderboard · $500 per signal',note('Each strategy sees the same BTC and ETH opportunities. Frozen keeps the original equal family weights and agreement rule. Equal weight averages all six forecasts without the agreement rule. All three receive identical underlying forecasts.')+
     table(['Strategy','Net P&L','Trades','Skips','Win %','Profit factor','Drawdown %','Brier ↓','Sharpe','Sortino','Skip value'],d.board.map(r=>[name(r.name),money(r.net),r.trades,r.skips,n(r.win,1),n(r.factor),n(r.drawdown,3),n(r.brier,5),n(r.sharpe),n(r.sortino),money(r.avoided)]))+
     note('Eight-hour holds, 1× simulated exposure, spread, fees, slippage and funding. Windows may overlap. Drawdown uses settled equity. Ratios use at least 30 complete UTC days. Skip value compares abstention with following the forecast direction.'))+
   section('Matched equity · USD',chart(d))+
   section('Rolling comparisons · USD',table(['Window','Samples','Adaptive','Vs frozen','Vs equal','Best individual','Vs best'],d.periods.map(r=>[r.window,r.n,money(r.net),money(r.lift),money(r.equal),r.leader?name(r.leader):'—',money(r.edge)])))+
   section('Upcoming and open comparisons',table(['Target UTC','Asset','Status','Adaptive','Frozen','Equal weight'],d.pending.map(r=>[utc(r.t),r.coin,r.status,...['Adaptive','Frozen','Equal'].map(k=>action(r.actions[k]))])))+
   section('Learning history · '+l.changes+' weight updates',table(['Target UTC','Asset','Largest change','Shift (pp)','Outcomes','Price %','Activity %','Combined %','Structure %','Levels %','Volume %'],l.weights.map(r=>[utc(r.t),r.coin,name(r.model),n(r.delta,4),r.samples,...d.series.slice(3,9).map(k=>n(r.weights[k],3))])))+
   section('Decisions changed by weighting',table(['Target UTC','Asset','Frozen','Adaptive','Net difference'],d.attribution.map(r=>[utc(r.t),r.coin,action(r.before),action(r.after),money(r.gain)])))+
   section('Repeated direction errors',note('A repeat means a wrong direction on the next adjacent forecast after an error. Overlapping windows can share market moves.')+
     table(['Asset','Input','Errors with follow-up','Repeated','Repeat %'],d.mistakes.filter(r=>r.errors).map(r=>[r.coin,name(r.model),r.errors,r.repeat,n(100*r.repeat/r.errors,1)])))+
   section('Live portfolios · separate start times and risk',note('Live paper results include actual position sizing and stops. They do not determine the matched learning verdict.')+
     table(['Account','Closed','Realized','Total P&L','As of UTC'],d.live.map(r=>[name(r.model),r.closed,money(r.realized),money(r.net),utc(r.asof)]))+
     '<div class="rl-metrics">'+tile('Selected leverage vs 1×',money(l.leverage),l.comparisons+' settled comparisons')+tile('Knowledge veto benefit',money(l.knowledge),l.vetoes+' clean counterfactuals')+'</div>');
}
