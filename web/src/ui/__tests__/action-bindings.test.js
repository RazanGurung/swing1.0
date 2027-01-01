import { describe, expect, it, vi } from 'vitest';
import { bindTicketActions, applyTicketPrice, updateSummary } from '../ticket-actions.js';
import { bindChartLineActions, chartLineActions } from '../chart-line-actions.js';

describe('UI action boundaries', () => {
  it('dispatches ticket intents synchronously and returns the implementation result', () => {
    const result = { applied: true };
    const apply = vi.fn(() => result), summary = vi.fn();
    bindTicketActions({ applyTicketPrice: apply, updateSummary: summary });
    expect(applyTicketPrice(123, { userEdited: true })).toBe(result);
    expect(apply).toHaveBeenCalledWith(123, { userEdited: true });
    updateSummary();
    expect(summary).toHaveBeenCalledOnce();
    bindTicketActions({});
  });

  it('binds every chart command before replacing any handler and preserves immediate dispatch', () => {
    const handlers = Object.fromEntries(Object.keys(chartLineActions).map(key => [key, vi.fn(() => key)]));
    bindChartLineActions(handlers);
    expect(() => bindChartLineActions({ cancelOid: vi.fn() })).toThrow(/Missing chart action/);
    expect(chartLineActions.cancelOid('BTC', 12)).toBe('cancelOid');
    expect(handlers.cancelOid).toHaveBeenCalledWith('BTC', 12);
  });
});
