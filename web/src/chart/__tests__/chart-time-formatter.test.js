/** @vitest-environment node */
import { describe, expect, it, vi } from 'vitest';
import { defaultHorzScaleBehavior } from 'lightweight-charts';

describe('chart tick formatting', () => {
  it('matches the pinned library for all tick types, locales and input shapes', async () => {
    const { formatChartTick } = await import('../chart-time-formatter.js');
    const Behavior = defaultHorzScaleBehavior();
    const reference = new Behavior();
    const weights = [70, 60, 50, 30, 10];
    const previousZone = process.env.TZ;
    try {
      for (const zone of ['UTC', 'America/Vancouver', 'America/New_York']) {
        process.env.TZ = zone;
        for (const locale of ['en-US', 'en-GB', 'fr-FR']) {
          reference.setOptions({
            timeScale: { timeVisible: true, secondsVisible: true },
            localization: { locale, dateFormat: "dd MMM 'yy" },
          });
          for (const time of [0, 1704067200, 1741487400, 1762072200, { year: 2026, month: 10, day: 3 }, '2026-10-03']) {
            for (let type = 0; type < weights.length; type += 1) {
              const expected = reference.formatTickmark({
                originalTime: time,
                time: reference.convertHorzItemToInternal(time),
                weight: weights[type],
              }, { locale });
              expect(formatChartTick(time, type, locale)).toBe(expected);
            }
          }
        }
      }
    } finally {
      if (previousZone === undefined) delete process.env.TZ;
      else process.env.TZ = previousZone;
    }
    expect(formatChartTick(1704067200, 99, 'en-US')).toBeNull();
  });

  it('reuses the Intl formatter for repeated labels', async () => {
    vi.resetModules();
    const { formatChartTick } = await import('../chart-time-formatter.js');
    const DateTimeFormat = Intl.DateTimeFormat;
    const constructor = vi.spyOn(Intl, 'DateTimeFormat').mockImplementation(function (...args) {
      return new DateTimeFormat(...args);
    });
    try {
      for (let index = 0; index < 100; index += 1) formatChartTick(1704067200 + index * 3600, 3, 'en-US');
      expect(constructor).toHaveBeenCalledTimes(1);
    } finally { constructor.mockRestore(); }
  });
});
