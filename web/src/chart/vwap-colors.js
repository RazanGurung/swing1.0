import { colorOpacity, getPaletteColor, hexToRgb } from '../services/color-palette.js';

export const DEFAULT_AVWAP_HEX = '#306eb5';
export const DEFAULT_RVWAP_RGB = '48, 110, 181';

export function rollingVwapColor(opacity = 1) {
  const color = getPaletteColor('rvwap') || DEFAULT_AVWAP_HEX;
  const rgb = hexToRgb(color);
  const alpha = colorOpacity(color) === 1
    ? opacity
    : Number((colorOpacity(color) * Number(opacity)).toFixed(4));
  return `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${alpha})`;
}

export function rollingVwapBandHex() {
  return (getPaletteColor('rvwapBand') || getPaletteColor('rvwap') || DEFAULT_AVWAP_HEX).toLowerCase();
}

export function anchoredVwapHex() {
  return (getPaletteColor('avwap') || DEFAULT_AVWAP_HEX).toLowerCase();
}

export function anchoredVwapBandHex() {
  return (getPaletteColor('avwapBand') || getPaletteColor('avwap') || DEFAULT_AVWAP_HEX).toLowerCase();
}
