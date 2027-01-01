#!/usr/bin/env node
// Compare the cached geometry and direct primitive painters in a real browser. No API,
// wallet or application page is involved; the target is a disposable blank tab.
import { build } from '../web/node_modules/esbuild/lib/main.js';
import { writeFile } from 'node:fs/promises';
import { ensureCdpEndpoint } from './lib/cdp-browser.mjs';
import { CdpSession } from './lib/cdp-session.mjs';

const endpoint = process.env.PEZ_CDP_URL || 'http://127.0.0.1:9223';
const lifecycle = await ensureCdpEndpoint(endpoint);
let session;
let target;
try {
  const fixture = `
    import { createCandleOverlay } from './web/src/chart/candle-overlay.js';
    import { createPriceProjectionOverlay } from './web/src/chart/price-projection-indicator.js';
    import { setPaletteColor } from './web/src/services/color-palette.js';
    globalThis.__PEZ_LIGHTWEIGHT_CHARTS_TEST_STUB__ = true;
    globalThis.runRasterVerification = () => {
      const NativeCanvas = globalThis.OffscreenCanvas;
      if (!NativeCanvas) throw new Error('Browser does not support OffscreenCanvas');
      const candles = []; let close = 100;
      for (let i = 0; i < 4000; i++) {
        const open = close; close *= Math.exp(Math.sin(i / 10) * 0.001 + 0.0001);
        candles.push({t: 1700000000 + i * 14400, o: String(open),
          h: String(Math.max(open,close)*1.002), l: String(Math.min(open,close)*0.998),
          c: String(close), v: String(100+i%31)});
      }
      const geometry = { pan: 3900, spacing: 6, gain: 15, invert: false, mode: 0, slot: 0, visible: 100 };
      const ts = {
        timeToIndex: time => (time - candles[0].t) / 14400 + (time > candles[3960].t ? geometry.slot : 0),
        logicalToCoordinate: index => (index - geometry.pan) * geometry.spacing,
        getVisibleLogicalRange: () => ({from:geometry.pan,to:geometry.pan+geometry.visible}),
        options: () => ({barSpacing:geometry.spacing}),
      };
      let primitive;
      const series = {
        priceScale: () => ({options: () => ({mode:geometry.mode,invertScale:geometry.invert})}),
        priceToCoordinate: price => 200 + (geometry.invert ? 1 : -1) * geometry.gain
          * (geometry.mode === 1 ? Math.log(price/close)*close : price-close),
        attachPrimitive: p => {primitive=p; p.attached({requestUpdate:()=>{}});},
        detachPrimitive: () => {},
      };
      const chart = {timeScale: () => ts};
      const cases = []; const timings = [];
      function benchmark(label) {
        const ctx=new NativeCanvas(700,400).getContext('2d');
        const renderer=primitive.paneViews()[0].renderer();
        const target={useBitmapCoordinateSpace:fn=>fn({context:ctx,bitmapSize:{width:700,height:400},horizontalPixelRatio:1,verticalPixelRatio:1})};
        for(let i=0;i<10;i++){ctx.clearRect(0,0,700,400);renderer.draw(target);}
        const start=performance.now();
        for(let i=0;i<100;i++){ctx.clearRect(0,0,700,400);renderer.draw(target);}
        timings.push({label,draws:100,durationMs:performance.now()-start});
      }
      function verify(label, width=700, height=400, ratio=1) {
        const renderer = primitive.paneViews()[0].renderer();
        const canvas = new NativeCanvas(width,height);
        const ctx = canvas.getContext('2d', {willReadFrequently:true});
        ctx.fillStyle='#101315'; ctx.fillRect(0,0,width,height);
        renderer.draw({useBitmapCoordinateSpace: fn => fn({context:ctx,bitmapSize:{width,height},
          horizontalPixelRatio:ratio,verticalPixelRatio:ratio})});
        cases.push({label,width,pixels:ctx.getImageData(0,0,width,height).data});
      }
      const overlay = createCandleOverlay({getChart:()=>chart,getCandleSeries:()=>series,
        options:{mode:'both',renko:{brickMode:'fixed',fixedSize:0.1,showWicks:true}}});
      overlay.setCandles(candles,'BTC','4h');
      verify('both'); verify('both-unchanged');
      geometry.pan=0; geometry.spacing=700/4000; geometry.visible=4100;
      verify('both-overview');
      geometry.pan=3900; geometry.spacing=6; geometry.visible=100;
      geometry.pan+=5; verify('pan'); geometry.spacing=8; verify('zoom');
      geometry.gain=12; verify('price-scale'); geometry.invert=true; verify('invert');
      geometry.mode=1; verify('log-scale'); verify('retina-resize',1000,600,2);
      geometry.slot=3; verify('shared-time-slot');
      overlay.setOptions({mode:'heikin-ashi'}); verify('ha-only');
      setPaletteColor('bullish','#ea60dc'); overlay.applyTheme(); verify('palette');
      const next=candles.map(row=>({...row})); next.at(-1).c=String(close*1.01);
      overlay.updateLast(next,'BTC','4h'); verify('live-candle');
      overlay.setOptions({mode:'renko'}); verify('renko-only'); overlay.detach();
      geometry.pan=3980; geometry.spacing=5; geometry.gain=20; geometry.mode=0; geometry.invert=false;
      const projection=createPriceProjectionOverlay({getChart:()=>chart,getCandleSeries:()=>series});
      projection.setOptions({visible:true});
      if(!projection.setCandles(candles,'BTC','4h',1)) throw new Error('Projection not ready');
      verify('projection'); verify('projection-unchanged'); benchmark('projection');
      geometry.pan+=10; verify('projection-pan'); geometry.slot=2; verify('projection-shared-time-slot');
      geometry.gain=18; verify('projection-price-scale'); geometry.invert=true; verify('projection-invert');
      geometry.mode=1; verify('projection-log');
      setPaletteColor('projection','#ea60dc'); projection.applyTheme(); verify('projection-palette');
      verify('projection-retina-resize',1000,600,2); projection.detach();
      globalThis.OffscreenCanvas=NativeCanvas;
      return {cases,timings};
    };
  `;
  const options={stdin:{contents:fixture,resolveDir:process.cwd(),loader:'js'},bundle:true,write:false,format:'iife',logLevel:'silent'};
  const bundle=await build(options);
  const direct=await build({...options,plugins:[{name:'direct-painter',setup(build){
    build.onLoad({filter:/primitive-paint-cache\.js$/},()=>({contents:'export const createPrimitivePaintCache = () => ({draw: ({context,paint}) => paint(context), clear() {}});',loader:'js'}));
  }}]});
  target=await (await fetch(`${endpoint}/json/new?about:blank`,{method:'PUT'})).json();
  session=await CdpSession.connect(target.webSocketDebuggerUrl);
  const call=(method,params)=>session.call(method,params);
  const result=await call('Runtime.evaluate',{expression:bundle.outputFiles[0].text+'\nglobalThis.cachedPaint=runRasterVerification();\n'+direct.outputFiles[0].text+`
(() => {
    const direct=runRasterVerification();
    const cases=direct.cases.map((row,index)=>{
      const cached=cachedPaint.cases[index]; let maxDifference=0,coloredPixels=0;
      for(let i=0;i<row.pixels.length;i++) {
        maxDifference=Math.max(maxDifference,Math.abs(row.pixels[i]-cached.pixels[i]));
        if(i%4===0 && row.pixels[i]!==16) coloredPixels++;
      }
      return {label:row.label,maxDifference,coloredPixels};
    });
    const timings=direct.timings.map((row,index)=>({label:row.label,draws:row.draws,directMs:row.durationMs,cachedMs:cachedPaint.timings[index].durationMs}));
    delete globalThis.cachedPaint;
    return {ok:cases.every(row=>row.maxDifference===0 && row.coloredPixels>0),cases,timings};
  })()`,returnByValue:true,awaitPromise:true});
  if(result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  await writeFile('performance-results/primitive-paint-20261004.json',JSON.stringify(result.result.value,null,2)+'\n');
  console.log(JSON.stringify(result.result.value));
  if(!result.result.value?.ok) process.exitCode=1;
} finally {
  session?.close();
  if(target) await fetch(`${endpoint}/json/close/${target.id}`).catch(()=>{});
  await lifecycle.cleanup();
}
