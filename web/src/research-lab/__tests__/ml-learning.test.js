// @vitest-environment jsdom
import {it,expect} from 'vitest';
import {mlLearning} from '../ml-learning.js';
import {TABS} from '../render.js';
it('keeps separate evaluation tabs and distinguishes missing results',()=>{
 expect(TABS.find(r=>r[0]==='mllearning')[1]).toBe('ML Improvement');
 expect(TABS.find(r=>r[0]==='intelligence')).toBeTruthy();
 expect(mlLearning({},0)).toContain('unavailable');
});
it('shows baseline status, updated versions, stale inputs and escaped warnings',()=>{
 const row={asset:'BTC',model:'price',v:1,registered:1,waiting:1,missing:0,progress:{start:0,end:100,weeks:0,changed:0},overall:{n:0,changed:0},latest:{},windows:[],by_version:[]};
 const d={at:1,items:[row],versions:[],issues:[]};
 const resp={data:{ml_learning:d}};
 expect(mlLearning(resp,2)).toContain('Baseline only');
 row.v=2;
 row.last={end:100,gain:.01,verdict:'Improving'};
 expect(mlLearning(resp,2)).toContain('+0.01');
 expect(mlLearning(resp,999999)).toContain('Stale snapshot');
 d.issues=['<img src=abc>'];
 expect(mlLearning(resp,2)).not.toContain('<img');
});
