import{a as r}from"./chunk-LJIQID2R.js";import{y as M}from"./chunk-2LQ5INUX.js";import{o as I,p as j}from"./chunk-C2TSWEDM.js";import{I as x}from"./chunk-PCE742F2.js";import{e as v}from"./chunk-TPGENEWI.js";var a={available:!1,model:"",analyzing:!1,fetchingSignal:!1,selectedTimeframe:"intraday",lastResult:null,lastSignal:null,signalsByTf:{},error:null},ie=!1,$=0,U=0;async function z(){try{let t=await I("/api/jev/status");return a.available=!!t?.available,a.model=t?.model||"",ie=!0,S(),a}catch(t){return a.available=!1,a.error=t?.message||"Status check failed",S(),a}}function W(t){$+=1;let i=(t||"intraday").toLowerCase();a.selectedTimeframe=i,F();let s=v.trading.currentCoin||"BTC",n=a.signalsByTf[i];n&&n.coin===s&&Date.now()-(n.timestamp||0)<15e3?(a.lastSignal=n,a.fetchingSignal=!1,x(n),m(n)):w(s,i).catch(()=>{})}function ae(t){switch(String(t||"").trim().toLowerCase()){case"1m":case"3m":case"5m":case"15m":case"30m":case"scalp":return"scalp";case"1d":case"3d":case"1w":case"swing":return"swing";default:return"intraday"}}function se(t){$+=1;let i=ae(t);a.selectedTimeframe=i,F();let s=v.trading.currentCoin||"BTC",n=a.signalsByTf[i];n&&n.coin===s&&Date.now()-(n.timestamp||0)<6e4?(a.lastSignal=n,a.fetchingSignal=!1,x(n),m(n)):a.available&&w(s,i).catch(()=>{})}typeof window<"u"&&(window.onChartTimeframeChanged=se);var oe={scalp:"SCALP 15m",intraday:"INTRADAY 4h",swing:"SWING 1d+"},b=0,L=null;function h(){L&&(clearInterval(L),L=null),b=0}function ce(t,i){h(),b=Math.max(1,t),L=setInterval(()=>{if(i!==v.trading.currentCoin){h();return}b--;let s=document.getElementById("jevToxicCountdownText");s&&(b>0?s.textContent=`TOXIC SWEEP HALT: ${b}s (STABILIZING)`:s.textContent="\u2713 ORDERBOOK STABILIZED \xB7 SCANNING..."),b<=0&&(h(),w(i,a.selectedTimeframe).catch(()=>{}))},1e3)}function F(){let t=document.getElementById("jevTfSelectorBar");if(!t)return;let i=a.selectedTimeframe||"intraday",s=v.trading.currentCoin||"BTC";t.querySelectorAll(".jev-tf-btn").forEach(c=>{let l=c.dataset.tf;l===i?c.classList.add("active"):c.classList.remove("active");let o=a.signalsByTf[l],e="edge-none",u="No signal cached";if(o&&o.coin===s){let d=(o.action||"HOLD").toUpperCase(),p=o.conviction||0;o.isToxicHalted||o.reason&&o.reason.includes("Toxic flow")?(e="edge-toxic",u="Toxic flow tripwire active"):d!=="HOLD"&&p>=.7?(e="edge-strong",u=`${d} (${Math.round(p*100)}% conviction)`):d!=="HOLD"&&p>=.55?(e="edge-moderate",u=`${d} (${Math.round(p*100)}% conviction)`):(e="edge-neutral",u="HOLD / Neutral flow")}let y=oe[l]||(l?l.toUpperCase():"");c.innerHTML=`${r(y)} <span class="jev-tf-edge-dot ${e}" title="${r(u)}"></span>`})}async function _(t){let i=t||v.trading.currentCoin||"BTC",s=++U,n=()=>s===U&&i===v.trading.currentCoin;a.analyzing=!0,a.error=null,S();try{let c=await j("/api/jev/analyze",{coin:i});return n()&&(a.lastResult=c,a.analyzing=!1,S()),c}catch(c){throw n()&&(a.analyzing=!1,a.error=c?.message||"Analysis failed",S()),c}}async function w(t,i){let s=t||v.trading.currentCoin||"BTC",n=i||a.selectedTimeframe||"intraday",c=++$,l=()=>c===$&&s===v.trading.currentCoin&&n===a.selectedTimeframe;a.selectedTimeframe=n,a.fetchingSignal=!0,m();try{let o=await I(`/api/jev/signal?coin=${encodeURIComponent(s)}&timeframe=${encodeURIComponent(n)}`);return l()&&(a.lastSignal=o,a.signalsByTf[n]=o,a.error=null,o&&o.coin===v.trading.currentCoin&&x(o),a.fetchingSignal=!1,m(o)),o}catch(o){throw l()&&(a.fetchingSignal=!1,a.error=o?.message||"Signal fetch failed",m()),o}}function f(t){return!t||!Number.isFinite(t)||t<=0?"\u2014":t>=1e3?"$"+t.toLocaleString(void 0,{minimumFractionDigits:1,maximumFractionDigits:2}):t>=1?"$"+t.toLocaleString(void 0,{minimumFractionDigits:2,maximumFractionDigits:4}):"$"+t.toLocaleString(void 0,{minimumFractionDigits:4,maximumFractionDigits:6})}function P(t){return!t||!Number.isFinite(t)||t<=0?"\u2014":t>=1e6?"$"+(t/1e6).toFixed(2)+"M":t>=1e4?"$"+(t/1e3).toFixed(1)+"K":t>=1e3?"$"+(t/1e3).toFixed(2)+"K":t>=100?"$"+t.toFixed(1):t>=1?"$"+t.toFixed(2):"$"+t.toFixed(4)}function k(t){let i=t||a.lastSignal;if(!i||!["BUY","SELL"].includes(String(i.action).toUpperCase())||i.coin&&i.coin!==v.trading.currentCoin||i.timeframe&&i.timeframe!==a.selectedTimeframe)return!1;let s=i.action.toUpperCase()==="BUY",n=s?"buyBtn":"sellBtn",c=document.getElementById(n);c&&typeof c.click=="function"?c.click():typeof window<"u"&&typeof window.setSide=="function"&&window.setSide(s?"buy":"sell");let l=document.getElementById("priceModeSelect");if(l&&(l.value="manual",l.dispatchEvent(new Event("change",{bubbles:!0}))),typeof window<"u"&&typeof window.setLimitPriceEntryModeSelection=="function"&&window.setLimitPriceEntryModeSelection("manual"),i.entryPrice>0){let e=document.getElementById("priceInput")||document.getElementById("price");e&&(e.value=i.entryPrice,e.dispatchEvent(new Event("input",{bubbles:!0})),e.dispatchEvent(new Event("change",{bubbles:!0})))}if(i.takeProfitPct>0){let e=document.getElementById("tpPctInput");e&&(e.value=i.takeProfitPct,e.dispatchEvent(new Event("input",{bubbles:!0})),e.dispatchEvent(new Event("change",{bubbles:!0})))}if(i.stopLossPct>0){let e=document.getElementById("slPctInput");e&&(e.value=i.stopLossPct,e.dispatchEvent(new Event("input",{bubbles:!0})),e.dispatchEvent(new Event("change",{bubbles:!0})))}return typeof window<"u"&&typeof window.updateSummary=="function"&&window.updateSummary(),[document.getElementById("jevTicketFillBtn"),document.getElementById("jevExecuteSignalBtn")].filter(Boolean).forEach(e=>{let u=e.textContent;e.classList.add("prepared"),e.textContent="\u2713 TICKET PREPARED (ENTRY, TP & SL)",setTimeout(()=>{e.classList.remove("prepared"),e.textContent=u},2500)}),!0}function m(t){let i=document.getElementById("jevSignalWindow"),s=document.getElementById("jevSignalSection"),n=document.getElementById("jevTicketFillBtn"),c=document.getElementById("jevSignalRefreshBtn");if(c&&(c.disabled=a.fetchingSignal),F(),!a.available){s&&s.classList.add("hidden"),n&&n.classList.add("hidden");return}s&&s.classList.remove("hidden");let l=t||a.lastSignal,o=v.trading.currentCoin||"BTC",e=l&&(!l.coin||l.coin===o)&&(!l.timeframe||l.timeframe===a.selectedTimeframe)?l:null;e||h();let u=(e?.timeframe||a.selectedTimeframe||"intraday").toUpperCase(),y=document.querySelector(".jev-copilot-header #jevSignalAction");if(y){let d=(e?.action||"HOLD").toUpperCase();y.textContent=d,y.className=`jev-signal-action ${d.toLowerCase()}`}if(i)if(!e&&a.fetchingSignal)i.innerHTML=`
        <div class="jev-window-empty">
          <span class="jev-spark-icon">\u26A1</span>
          <span>Analyzing ${r(o)} [${r(u)}] orderbook & flow...</span>
        </div>
      `;else if(e){let d=(e.action||"HOLD").toUpperCase(),p=Math.round((e.conviction||0)*100),T=Math.round((e.toxicRisk||0)*100),B=e.bookImbalance||0,V=B>0?"+":"",K=B>0?"text-green":B<0?"text-red":"text-neutral",g=d==="HOLD",A=d==="BUY",O=d==="SELL",D=!!(e.isToxicHalted||e.reason&&e.reason.includes("Toxic flow")),N=e.toxicHaltRemainingSeconds||15;D?ce(N,o):h();let R=e.signalType||"trend",H=e.marketEnvironment||"range",Y=R.toUpperCase().replace("_","-"),q=H.toUpperCase(),Z=A?`TP (+${e.takeProfitPct||1}%)`:O?`TP (-${e.takeProfitPct||1}%)`:`TP (${e.takeProfitPct?e.takeProfitPct.toFixed(2):"1.00"}% ATR)`,X=A?`SL (-${e.stopLossPct||.5}%)`:O?`SL (+${e.stopLossPct||.5}%)`:`SL (${e.stopLossPct?e.stopLossPct.toFixed(2):"0.50"}% ATR)`,Q=!!(e.vah&&e.val&&e.vah>e.val),J=(e.profileHorizon||(u==="swing"?"quarterly":"monthly")).toLowerCase(),ee=J==="quarterly"?"Quarterly":"Monthly",E=J==="quarterly"?"90D":"30D",C=e.distFromTwapPct!==void 0?e.distFromTwapPct:e.distFrom365dPct!==void 0?e.distFrom365dPct:0,te=C>=0?"+":"",ne=C>=6?"text-red":C<=-6?"text-green":"";i.innerHTML=`
        <div class="jev-window-card">
          <div class="jev-window-toprow">
            <div class="jev-window-coin-badge">
              <span class="jev-window-coin" id="jevSignalCoin">${r(e.coin||o)}</span>
              <span id="jevSignalAction" class="jev-signal-action ${r(d.toLowerCase())}">${r(d)}</span>
              ${g?"":`<span id="jevSignalTypeBadge" class="jev-signal-type-badge ${r(R.toLowerCase().replace("_","-"))}">${r(Y)}</span>`}
              ${g?"":`<span id="jevMarketEnvBadge" class="jev-market-env-badge ${r(H.toLowerCase())}">${r(q)}</span>`}
            </div>
            <span class="jev-window-conviction" id="jevSignalConv">Conv: <b>${p}%</b> (${e.score?.toFixed(1)||"3.0"}/5)</span>
          </div>

          <div class="jev-window-duration-row">
            <span class="jev-duration-badge" id="jevSignalDuration">\u23F1 ${r(e.estimatedDuration||"2h \u2013 8h (Session Intraday)")}</span>
            <span class="jev-duration-horizon" id="jevSignalHorizon">${r(u)}</span>
          </div>

          ${Q?`
          <div class="jev-window-vp-row" id="jevSignalVPRow">
            <span class="jev-vp-label" title="${ee} (${E}) Volume Profile Structure">${E} VP:</span>
            <span title="Value Area Low: ${f(e.val)}">VAL <b>${P(e.val)}</b></span>
            <span class="jev-vp-sep">\xB7</span>
            <span title="Point of Control: ${f(e.poc)}">POC <b>${P(e.poc)}</b></span>
            <span class="jev-vp-sep">\xB7</span>
            <span title="Value Area High: ${f(e.vah)}">VAH <b>${P(e.vah)}</b></span>
            <span class="jev-vp-twap ${ne}" title="Distance from ${E} TWAP">(${te}${C.toFixed(1)}% TWAP)</span>
          </div>`:""}

          <div class="jev-window-metrics-grid">
            <div class="jev-metric-card">
              <span class="jev-metric-label">Mid Price</span>
              <span class="jev-metric-value" id="jevSignalMid">${f(e.midPrice)}</span>
            </div>
            <div class="jev-metric-card">
              <span class="jev-metric-label">Limit Entry</span>
              <span class="jev-metric-value" id="jevSignalEntry">${g?"\u2014":f(e.entryPrice)}</span>
            </div>
            <div class="jev-metric-card">
              <span class="jev-metric-label">${Z}</span>
              <span class="jev-metric-value ${g?"text-neutral":"text-green"}" id="jevSignalTP">${g?"\u2014":f(e.takeProfitPrice)}</span>
            </div>
            <div class="jev-metric-card">
              <span class="jev-metric-label">${X}</span>
              <span class="jev-metric-value ${g?"text-neutral":"text-red"}" id="jevSignalSL">${g?"\u2014":f(e.stopLossPrice)}</span>
            </div>
          </div>

          <div class="jev-window-stats-row">
            <span title="Order Flow Imbalance">OFI: <b class="${K}">${V}${B.toFixed(2)}</b></span>
            <span title="Spread">Spread: <b>${e.spreadBps?.toFixed(1)||"0.0"} bps</b></span>
            <span title="Risk to Reward">R:R: <b>${e.riskRewardRatio?.toFixed(1)||"2.0"}:1</b></span>
            <span title="Toxic sweep risk">Toxic: <b class="${T>40?"text-red":"text-green"}">${T}%</b></span>
          </div>

          ${D?`
          <div class="jev-toxic-halt-pill" id="jevToxicHaltPill">
            <span class="jev-toxic-icon">\u26A0\uFE0F</span>
            <span id="jevToxicCountdownText">TOXIC SWEEP HALT: ${N}s (STABILIZING)</span>
          </div>`:""}

          <div class="jev-window-reason-card" id="jevSignalReason">${r(e.reason||"Order flow analyzed.")}</div>
          <div class="jev-window-footer">
            <span class="jev-window-model" id="jevSignalModel">${r(e.model||"jev-1.13.0")}${e.visibilityLevel?" \xB7 "+r(e.visibilityLevel.toUpperCase()):""}${e.cacheReused?" \xB7 CACHED":""}</span>
            <span class="jev-window-time">${new Date(e.timestamp||Date.now()).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit",second:"2-digit"})}</span>
          </div>
        </div>
      `}else{let d=a.error?`<div class="jev-error-hint" style="color:var(--text-subtle,#888);font-size:11px;margin-top:4px;">${r(a.error)}</div>`:"";i.innerHTML=`
        <div class="jev-window-empty">
          <span class="jev-spark-icon">\u26A1</span>
          <span>No active [${r(u)}] signal for ${r(o)}</span>
          ${d}
          <button type="button" class="btn btn-sm jev-execute-signal-btn" id="jevScanNowBtn">SCAN NOW</button>
        </div>
      `;let p=i.querySelector("#jevScanNowBtn");p&&p.addEventListener("click",()=>w(o,a.selectedTimeframe).catch(()=>{}))}if(n)if(n.classList.remove("hidden"),!e)n.textContent=a.fetchingSignal?`\u26A1 SCANNING ${u}...`:"\u26A1 FILL COPILOT TICKET",n.className="btn btn-sm jev-ticket-fill-btn hold",n.disabled=!0;else{let d=(e.action||"HOLD").toUpperCase(),p=u,T=e.signalType==="counter_trend"?"COUNTER-TREND ":"";d==="BUY"?(n.textContent=`\u26A1 FILL COPILOT TICKET (${p} ${T}BUY @ ${f(e.entryPrice)})`,n.className="btn btn-sm jev-ticket-fill-btn buy",n.disabled=!1):d==="SELL"?(n.textContent=`\u26A1 FILL COPILOT TICKET (${p} ${T}SELL @ ${f(e.entryPrice)})`,n.className="btn btn-sm jev-ticket-fill-btn sell",n.disabled=!1):(n.textContent=`\u26A1 COPILOT: HOLD (${p} NO EDGE)`,n.className="btn btn-sm jev-ticket-fill-btn hold",n.disabled=!0)}try{let d=v.ui.jevSignalsVisible&&e&&e.coin===o;M(d?e:null)}catch{}}function G(t){let i=t||a.lastResult;if(!i||i.coin&&i.coin!==v.trading.currentCoin)return!1;if(i.direction==="bullish"){let s=document.getElementById("buyBtn");s&&typeof s.click=="function"&&s.click()}else if(i.direction==="bearish"){let s=document.getElementById("sellBtn");s&&typeof s.click=="function"&&s.click()}if(i.suggestedLimitPrice>0){let s=document.getElementById("priceInput")||document.getElementById("price");s&&(s.value=i.suggestedLimitPrice,s.dispatchEvent(new Event("input",{bubbles:!0})),s.dispatchEvent(new Event("change",{bubbles:!0})))}return!0}function S(){let t=document.getElementById("jevStatusBadge"),i=document.getElementById("jevResultPanel"),s=document.getElementById("jevAnalyzeBtn");if(t&&(a.available?(t.classList.remove("hidden"),t.textContent=a.model?`COPILOT (${a.model})`:"COPILOT"):t.classList.add("hidden")),s&&(s.disabled=a.analyzing||!a.available,s.textContent=a.analyzing?"ANALYZING...":"COPILOT AUDIT"),i&&a.lastResult){let n=a.lastResult,c=n.direction==="bullish"?"text-green":n.direction==="bearish"?"text-red":"text-neutral",l=Math.round((n.directionConfidence||0)*100),o=Math.round((n.toxicFlowRisk||0)*100);i.innerHTML=`
      <div class="jev-result-row">
        <span class="jev-badge ${c}">${r(n.direction.toUpperCase())} (${l}%)</span>
        <span class="jev-score">Conviction: ${n.confidenceScore?.toFixed(1)||"3.0"}/5</span>
      </div>
      <div class="jev-result-details">
        <span>OFI: <b>${n.bookImbalance>0?"+":""}${n.bookImbalance?.toFixed(2)||"0.00"}</b></span>
        <span>Spread: <b>${n.spreadBps?.toFixed(1)||"0.0"} bps</b></span>
        <span>Toxic Risk: <b class="${o>50?"text-red":"text-green"}">${o}%</b></span>
      </div>
      <button type="button" class="btn btn-sm jev-align-btn" id="jevAlignTicketBtn">ALIGN TICKET</button>
    `;let e=document.getElementById("jevAlignTicketBtn");e&&(e.onclick=()=>G(n))}m(a.lastSignal)}function le(){let t=document.getElementById("jevAnalyzeBtn");t&&!t._jevBound&&(t._jevBound=!0,t.addEventListener("click",()=>{_().catch(o=>{console.error("Jev audit error:",o)})}));let i=document.getElementById("jevSignalRefreshBtn");i&&!i._jevBound&&(i._jevBound=!0,i.addEventListener("click",()=>{w().catch(o=>{console.error("Jev signal fetch failed:",o)})}));let s=document.getElementById("jevExecuteSignalBtn");s&&!s._jevBound&&(s._jevBound=!0,s.addEventListener("click",()=>{k()}));let n=document.getElementById("jevTicketFillBtn");n&&!n._jevBound&&(n._jevBound=!0,n.addEventListener("click",()=>{k()}));let c=document.getElementById("jevTfSelectorBar");c&&!c._jevBound&&(c._jevBound=!0,c.addEventListener("click",o=>{let e=o.target.closest(".jev-tf-btn");e&&e.dataset.tf&&W(e.dataset.tf)}));let l=document.getElementById("jevDetailsToggleBtn");l&&!l._jevBound&&(l._jevBound=!0,l.addEventListener("click",()=>{let o=document.getElementById("jevSignalSection");if(o){let e=o.classList.toggle("details-open");l.textContent=e?"\u25B4":"\u25BE",l.title=e?"Collapse detailed microstructure & volume profile telemetry":"Expand detailed microstructure & volume profile telemetry"}})),z().then(o=>{o&&o.available&&w().catch(()=>{})})}async function re(t,i,s){return j("/api/jev/pre-trade-audit",{coin:t,isBuy:i,sizeUsd:s})}async function de(t){return j("/api/jev/classify-news",{headline:t})}async function ue(t,i,s,n){return j("/api/jev/evaluate-mispricing",{coin:t,markPrice:i,referenceClose:s,deviationPct:n})}typeof window<"u"&&(window.checkJevStatus=z,window.initJevUI=le,window.setTimeframe=W,window.analyzeWithJev=_,window.alignTicketWithJev=G,window.fetchJevSignal=w,window.executeJevSignal=k,window.updateJevSignalUI=m,window.auditPreTradeWithJev=re,window.classifyNewsWithJev=de,window.evaluateMispricingWithJev=ue,window.JevState=a);export{a,le as b};
