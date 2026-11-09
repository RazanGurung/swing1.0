/**
 * Scanner Color Gradients - Uniform bull / bear / grayscale color gradient
 * system for real-time market opportunity scanner intensity (0-100).
 *
 * Replaces rainbow/purple/violet/indigo legacy colors with an institutional
 * palette-aligned gradient:
 * - Bullish: palette-bullish (#22cce6 by default) -> grayscale text
 * - Bearish: palette-bearish (#ff5050 by default) -> grayscale text
 * - Neutral: uniform grayscale gradient (text -> text2 -> text3)
 * - Contested / Conflicted / Toxic: warning amber (#e5a50a)
 */

import { getPaletteColor } from '../services/color-palette.js';

function hexToRgb(value) {
  const raw = String(value || '').trim().replace(/^#/, '');
  if (raw.length < 6) return null;
  const hex6 = raw.slice(0, 6);
  if (!/^[0-9a-fA-F]{6}$/.test(hex6)) return null;
  return {
    r: parseInt(hex6.slice(0, 2), 16),
    g: parseInt(hex6.slice(2, 4), 16),
    b: parseInt(hex6.slice(4, 6), 16),
  };
}

function rgbToHex(r, g, b) {
  const clamp = (v) => Math.round(Math.max(0, Math.min(255, v)));
  return `#${[r, g, b].map((v) => clamp(v).toString(16).padStart(2, '0')).join('')}`;
}

/**
 * Linearly blends two hex colors with a weight factor [0, 1].
 * weight = 1 returns colorA, weight = 0 returns colorB.
 */
export function blendHexColors(colorA, colorB, weight = 0.5) {
  const rgbA = hexToRgb(colorA);
  const rgbB = hexToRgb(colorB);
  if (!rgbA && !rgbB) return '#c1c7cf';
  if (!rgbA) return colorB;
  if (!rgbB) return colorA;
  const w = Math.max(0, Math.min(1, Number(weight) || 0));
  return rgbToHex(
    rgbA.r * w + rgbB.r * (1 - w),
    rgbA.g * w + rgbB.g * (1 - w),
    rgbA.b * w + rgbB.b * (1 - w)
  );
}

/**
 * Computes a uniform bull / bear / grayscale color gradient for scanner intensity (0-100).
 *
 * Tiers align with institutional setup conviction:
 * - High conviction (Score >= 80, Grade A/A+): 100% full vibrant bull/bear color
 * - Strong conviction (Score 60-79, Grade B): 75% bull/bear blended with light text
 * - Moderate conviction (Score 45-59, Grade C): 50% bull/bear blended with mid text
 * - Developing / low conviction (Score < 45, Grade D): 25% bull/bear blended with muted text
 *
 * For neutral direction:
 * - High score (>= 75): light text (#c1c7cf)
 * - Mid score (45-74): mid text (#8c949e)
 * - Low score (< 45): muted text (#5c6570)
 *
 * For contested / conflicting / toxic flow:
 * - Warning amber (#e5a50a)
 */
export function getIntensityGradientColor({
  direction = 'neutral',
  score = 0,
  isContested = false,
  bullishColor = null,
  bearishColor = null,
} = {}) {
  if (isContested) {
    return '#e5a50a';
  }

  const s = Math.max(0, Math.min(100, Number(score) || 0));
  const dir = String(direction || '').toLowerCase();
  const bullish = bullishColor || getPaletteColor('bullish') || '#22cce6';
  const bearish = bearishColor || getPaletteColor('bearish') || '#ff5050';
  const textLight = getPaletteColor('text') || '#c1c7cf';
  const textMid = '#8c949e';
  const textMuted = getPaletteColor('mutedText') || '#5c6570';

  if (dir === 'long') {
    if (s >= 80) return bullish;
    if (s >= 60) return blendHexColors(bullish, textLight, 0.75);
    if (s >= 45) return blendHexColors(bullish, textMid, 0.50);
    return blendHexColors(bullish, textMuted, 0.25);
  }

  if (dir === 'short') {
    if (s >= 80) return bearish;
    if (s >= 60) return blendHexColors(bearish, textLight, 0.75);
    if (s >= 45) return blendHexColors(bearish, textMid, 0.50);
    return blendHexColors(bearish, textMuted, 0.25);
  }

  // Neutral / no directional bias: uniform grayscale gradient
  if (s >= 75) return textLight;
  if (s >= 45) return textMid;
  return textMuted;
}
