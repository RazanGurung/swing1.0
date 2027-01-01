// @vitest-environment jsdom
import {it,expect} from 'vitest';
import {evaluation} from '../evaluation.js';
import {TABS} from '../render.js';
it('distinguishes missing evaluations from zero return',()=>{
 expect(TABS.find(x=>x[0]==='intelligence')[1]).toBe('Intelligence Performance');
 expect(evaluation({},1)).toContain('unavailable');
});
it('renders a comparison and suppresses stale verdicts',()=>{
 const d={at:1000,first:0,assessment:{verdict:'Insufficient evidence',changed:0,complete:0,start:0,end:7776000000},
  learning:{weights:[],changes:0,vetoes:0,comparisons:0},reviews:[],counts:{},live:[],pending:[],issues:[],series:['Adaptive','Frozen'],board:[],curve:[[100,[10001,9999]]],attribution:[],mistakes:[],missing:0,count:1,scored:1,periods:[{window:'All',n:1,net:1,lift:2}]};
 const r={data:{intelligence_evaluation:d}};
 document.body.innerHTML=evaluation(r,1000);
 expect(document.body.textContent).toContain('Insufficient evidence');
 expect(document.body.textContent).toContain('+$2.00');
 expect(document.querySelectorAll('polyline').length).toBe(2);
 expect(evaluation(r,500000)).toContain('Stale data');
 d.issues=['<img src=x>'];
 expect(evaluation(r,1000)).not.toContain('<img');
});
