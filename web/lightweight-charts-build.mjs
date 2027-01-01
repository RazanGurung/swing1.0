import { readFile } from 'node:fs/promises';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
const webDir = dirname(fileURLToPath(import.meta.url));

// Lightweight Charts 5.2.1 has upstream missing-item edge cases during rapid zoom/pan:
// 1. Internal barStyleFnMap (Pt) calls ensureNotNull(findBar(barIndex, precomputedBars)).
//    When bars are conflated during rapid zoom/pan or when overlay series have differing
//    lengths/whitespace, findBar returns null, causing an unhandled "Value is null" exception.
// 2. PaneRendererMarks._internal__drawImpl loops over visibleRange without checking if
//    items[i] is defined. When visibleRange bounds exceed items length during rapid wheel zoom,
//    accessing point._internal_x throws "Cannot read properties of undefined (reading '_t')".
// 3. Binary coordinate search (Tt) does not clamp search bounds [from, to] to [0, items.length].
//    When an overlay series has fewer points than the main series, visibleRange.to can exceed
//    items.length, causing Tt to index beyond array bounds and pass undefined to comparator (vs/ms),
//    which throws "Cannot read properties of undefined (reading '_t')".
// Only those narrow element lookups get null safety fallbacks. General library assertions remain intact.
export const lightweightChartsNullSafetyPlugin = {
  name: 'lightweight-charts-null-safety',
  setup(build) {
    build.onLoad({ filter: /lightweight-charts\.(production|development)\.mjs$/ }, async (args) => {
      let source = await readFile(args.path, 'utf8');
      const metadata = JSON.parse(await readFile(join(webDir, 'node_modules/lightweight-charts/package.json'), 'utf8'));
      if (metadata.version !== '5.2.1' || createHash('sha256').update(source).digest('hex') !== 'faf0924968b1cbb9ea5bb6baa43a27ed6a0802341c07238b72ae869ffebab90c') {
        throw new Error('Lightweight Charts input changed; review the narrow missing-bar patch before building');
      }
      const prodTarget = 'const Pt={Bar:(t,i,n,s)=>{const e=i.upColor,r=i.downColor,h=u(t(n,s)),a=c(h.Wt[0])<=c(h.Wt[3]);return{sh:h.R??(a?e:r)}},Candlestick:(t,i,n,s)=>{const e=i.upColor,r=i.downColor,h=i.borderUpColor,a=i.borderDownColor,l=i.wickUpColor,o=i.wickDownColor,_=u(t(n,s)),d=c(_.Wt[0])<=c(_.Wt[3]);return{sh:_.R??(d?e:r),eh:_.Ht??(d?h:a),rh:_.hh??(d?l:o)}},Custom:(t,i,n,s)=>({sh:u(t(n,s)).R??i.color}),Area:(t,i,n,s)=>{const e=u(t(n,s));return{sh:e.vt??i.lineColor,vt:e.vt??i.lineColor,ah:e.ah??i.topColor,oh:e.oh??i.bottomColor}},Baseline:(t,i,n,s)=>{const e=u(t(n,s));return{sh:e.Wt[3]>=i.baseValue.price?i.topLineColor:i.bottomLineColor,_h:e._h??i.topLineColor,uh:e.uh??i.bottomLineColor,dh:e.dh??i.topFillColor1,fh:e.fh??i.topFillColor2,ph:e.ph??i.bottomFillColor1,mh:e.mh??i.bottomFillColor2}},Line:(t,i,n,s)=>{const e=u(t(n,s));return{sh:e.R??i.color,vt:e.R??i.color}},Histogram:(t,i,n,s)=>({sh:u(t(n,s)).R??i.color})};';
      const prodReplacement = 'const Pt={Bar:(t,i,n,s)=>{const e=i.upColor,r=i.downColor,h=t(n,s);if(!h)return{sh:e};const a=c(h.Wt[0])<=c(h.Wt[3]);return{sh:h.R??(a?e:r)}},Candlestick:(t,i,n,s)=>{const e=i.upColor,r=i.downColor,h=i.borderUpColor,a=i.borderDownColor,l=i.wickUpColor,o=i.wickDownColor,_=t(n,s);if(!_)return{sh:e,eh:h,rh:l};const d=c(_.Wt[0])<=c(_.Wt[3]);return{sh:_.R??(d?e:r),eh:_.Ht??(d?h:a),rh:_.hh??(d?l:o)}},Custom:(t,i,n,s)=>{const e=t(n,s);return{sh:e?.R??i.color}},Area:(t,i,n,s)=>{const e=t(n,s);return{sh:e?.vt??i.lineColor,vt:e?.vt??i.lineColor,ah:e?.ah??i.topColor,oh:e?.oh??i.bottomColor}},Baseline:(t,i,n,s)=>{const e=t(n,s);return e?{sh:e.Wt[3]>=i.baseValue.price?i.topLineColor:i.bottomLineColor,_h:e._h??i.topLineColor,uh:e.uh??i.bottomLineColor,dh:e.dh??i.topFillColor1,fh:e.fh??i.topFillColor2,ph:e.ph??i.bottomFillColor1,mh:e.mh??i.bottomFillColor2}:{sh:i.topLineColor,_h:i.topLineColor,uh:i.bottomLineColor,dh:i.topFillColor1,fh:i.topFillColor2,ph:i.bottomFillColor1,mh:i.bottomFillColor2}},Line:(t,i,n,s)=>{const e=t(n,s);return{sh:e?.R??i.color,vt:e?.R??i.color}},Histogram:(t,i,n,s)=>{const e=t(n,s);return{sh:e?.R??i.color}}};';
      if (source.split(prodTarget).length !== 2) throw new Error('Expected exactly one chart style lookup patch target');
      source = source.replace(prodTarget, prodReplacement);

      const marksTarget = 'for(let a=s.to-1;a>=s.from;--a){const s=e.ot[a],l=Math.round(s._t*i)+r,o=s.ut*n,_=h*n+r;t.moveTo(l,o),t.arc(l,o,_,0,2*Math.PI)}';
      const marksReplacement = 'for(let a=s.to-1;a>=s.from;--a){const s=e.ot[a];if(!s)continue;const l=Math.round(s._t*i)+r,o=s.ut*n,_=h*n+r;t.moveTo(l,o),t.arc(l,o,_,0,2*Math.PI)}';
      if (source.split(marksTarget).length !== 2) throw new Error('Expected exactly one pane renderer marks patch target');
      source = source.replace(marksTarget, marksReplacement);

      const ttTarget = 'function Tt(t,i,n,s,e=0,r=i.length){let h=r-e;for(;0<h;){const r=h>>1,a=e+r;s(i[a],n)===t?(e=a+1,h-=r+1):h=r}return e}';
      const ttRepl = 'function Tt(t,i,n,s,e=0,r=i?.length||0){e=Math.max(0,e);r=Math.min(i?.length||0,r);let h=r-e;for(;0<h;){const r=h>>1,a=e+r;s(i[a],n)===t?(e=a+1,h-=r+1):h=r}return e}';
      if (source.split(ttTarget).length !== 2) throw new Error('Expected exactly one binary search bounds patch target');
      source = source.replace(ttTarget, ttRepl);

      const vsTarget = 'function vs(t,i){return t._t<i}function ms(t,i){return i<t._t}';
      const vsRepl = 'function vs(t,i){return Boolean(t&&t._t<i)}function ms(t,i){return Boolean(!t||i<t._t)}';
      if (source.split(vsTarget).length !== 2) throw new Error('Expected exactly one coordinate comparator patch target');
      source = source.replace(vsTarget, vsRepl);

      return { contents: source, loader: 'js' };
    });
  },
};

