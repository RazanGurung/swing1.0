/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it } from 'vitest';
import { applyTimeframeTabButton } from '../ticket-form-layout.js';

describe('ticket form control-group state', () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <button id="radar" class="ctrl-btn active">Radar</button>
      <button id="draw" class="ctrl-btn active">Draw</button>
      <button id="dom" class="ctrl-btn active">×5</button>
      <div class="tf-group">
        <button id="tf1" class="ctrl-btn active" data-action="setTimeframe">1m</button>
        <button id="tf5" class="ctrl-btn" data-action="setTimeframe">5m</button>
      </div>
    `;
  });

  it('changes only the timeframe group active state', () => {
    applyTimeframeTabButton(document.getElementById('tf5'));

    expect(document.getElementById('tf1').classList.contains('active')).toBe(false);
    expect(document.getElementById('tf5').classList.contains('active')).toBe(true);
    expect(document.getElementById('radar').classList.contains('active')).toBe(true);
    expect(document.getElementById('draw').classList.contains('active')).toBe(true);
    expect(document.getElementById('dom').classList.contains('active')).toBe(true);
  });

  it('resolves timeframe button by string argument when element is not provided', () => {
    document.body.innerHTML = `
      <div class="tf-group">
        <button class="ctrl-btn active" data-action="setTimeframe" data-arg="4h">4h</button>
        <button class="ctrl-btn" data-action="setTimeframe" data-arg="1d">1d</button>
      </div>
    `;
    applyTimeframeTabButton('1d');

    const btn4h = document.querySelector('[data-arg="4h"]');
    const btn1d = document.querySelector('[data-arg="1d"]');
    expect(btn4h.classList.contains('active')).toBe(false);
    expect(btn1d.classList.contains('active')).toBe(true);
  });

  it('hides jevSignalSection in bot order mode and restores it for limit mode', async () => {
    const { applyOrderTypeFormLayout } = await import('../ticket-form-layout.js');
    document.body.innerHTML = `
      <div id="jevSignalSection"></div>
      <div id="sideControl"></div>
      <div id="priceGroup"></div>
      <div id="priceSizeGrid"></div>
      <div id="sizeGroup"></div>
      <div id="sizeSliderGroup"></div>
      <div id="scaleGroup"></div>
      <div id="twapGroup"></div>
      <div id="botGroup"></div>
      <div id="orderSummary"></div>
      <div></div>
      <div id="tpslGroup"></div>
    `;

    applyOrderTypeFormLayout('bot');
    expect(document.getElementById('jevSignalSection').style.display).toBe('none');

    applyOrderTypeFormLayout('limit');
    expect(document.getElementById('jevSignalSection').style.display).toBe('');
  });
});
