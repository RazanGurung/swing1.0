// @vitest-environment jsdom
import {it,expect} from 'vitest';
import {analyticalLearning} from '../analytical-learning.js';
import {TABS} from '../render.js';
it('keeps all evaluation views and reports unavailable data',()=>{
 for (const id of ['mllearning','analearn','intelligence']) expect(TABS.some(r=>r[0]===id)).toBe(true);
 expect(analyticalLearning({},1)).toContain('unavailable');
});
it('separates transition risk and historical evidence from directional P&L',()=>{
 const item={id:'transition_BTC',version:1,registered:1,overall:{n:0,net:999},windows:[],flags:[],progress:{start:0,end:1},versions:[{version:1,n:0}]};
 const d={at:100,first:1,items:[item],issues:[],archive:[]};
 const r={data:{analytical_learning:d}};
 const html=analyticalLearning(r,100);
 expect(html).toContain('Baseline only');
 expect(html).not.toContain('$999.00');
 expect(analyticalLearning(r,700000)).toContain('Stale snapshot');
 d.issues.push({id:'all',msg:'<script>'});
 expect(analyticalLearning(r,100)).not.toContain('<script>');
});
