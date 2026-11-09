/**
 * Durable color palette templates — four slots stored on the server disk
 * so they survive browser cache / site-data clears. The active working palette
 * remains in localStorage via color-palette.js.
 */

import { apiGet, apiPut } from './api.js';
import {
  COLOR_KEYS,
  DEFAULT_COLOR_PALETTE,
  getColorPalette,
  normalizePaletteColor,
  setColorPalette,
} from './color-palette.js';

export const TEMPLATE_SLOT_COUNT = 4;
export const COLOR_TEMPLATES_API = '/api/color-palette-templates';

const listeners = new Set();

function emptySlots() {
  return Array.from({ length: TEMPLATE_SLOT_COUNT }, (_, index) => ({
    index,
    colors: null,
  }));
}

let slots = emptySlots();
let loaded = false;
let loadPromise = null;
let revision = 0;
let generation = 0;
let mutationQueue = Promise.resolve();

function snapshotSlots() {
  return slots.map((slot) => ({
    index: slot.index,
    colors: slot.colors ? { ...slot.colors } : null,
  }));
}

function notify() {
  const snap = snapshotSlots();
  for (const listener of listeners) {
    try { listener(snap); } catch {}
  }
}

function normalizeSlotColors(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const next = { ...DEFAULT_COLOR_PALETTE };
  let hasValid = false;
  for (const key of COLOR_KEYS) {
    const normalized = normalizePaletteColor(key, raw[key]);
    if (normalized) {
      next[key] = normalized;
      hasValid = true;
    }
  }
  return hasValid ? next : null;
}

function parseDocument(data) {
  const next = emptySlots();
  const list = Array.isArray(data?.slots) ? data.slots : [];
  for (let i = 0; i < list.length && i < TEMPLATE_SLOT_COUNT; i += 1) {
    const entry = list[i] || {};
    let index = Number(entry.index);
    if (!Number.isInteger(index) || index < 0 || index >= TEMPLATE_SLOT_COUNT) {
      index = i;
    }
    next[index] = {
      index,
      colors: normalizeSlotColors(entry.colors),
    };
  }
  return next;
}

function toDocument() {
  return {
    version: 1,
    revision,
    slots: snapshotSlots(),
  };
}

function adopt(data) {
  slots = parseDocument(data);
  revision = Number(data?.revision || 0);
  loaded = true;
  notify();
}

function mutateSlot(index, colors) {
  // Queue slot edits, not stale whole documents. Capture the palette at click.
  const work = mutationQueue.then(async () => {
    if (!loaded) {
      await loadColorTemplates();
      if (!loaded) return false; // never overwrite an unread revision-zero document
    }
    for (let attempt = 0; attempt < 3; attempt += 1) {
      generation += 1; // invalidate any older GET before dispatching this PUT
      const doc = toDocument();
      doc.slots[index] = { index, colors };
      try {
        const saved = await apiPut(COLOR_TEMPLATES_API, doc);
        generation += 1;
        adopt(saved);
        return true;
      } catch (error) {
        if (error?.status !== 409 || attempt === 2) return false;
        // Merge this one slot onto the latest cross-tab revision.
        try { adopt(await apiGet(COLOR_TEMPLATES_API)); } catch { return false; }
      }
    }
    return false;
  });
  mutationQueue = work.catch(() => false);
  return work;
}

export function getColorTemplates() {
  return snapshotSlots();
}

export function subscribeColorTemplates(listener) {
  if (typeof listener !== 'function') return () => {};
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export async function loadColorTemplates({ force = false } = {}) {
  if (loadPromise && !force) return loadPromise;
  const requestGeneration = ++generation;
  const work = (async () => {
    try {
      const data = await apiGet(COLOR_TEMPLATES_API);
      if (requestGeneration === generation) adopt(data);
    } catch {
      // Keep the last confirmed document; offline edits must not erase it.
    }
    return snapshotSlots();
  })();
  loadPromise = work;
  try { return await work; } finally { if (loadPromise === work) loadPromise = null; }
}

export async function saveColorTemplate(index) {
  const idx = Number(index);
  if (!Number.isInteger(idx) || idx < 0 || idx >= TEMPLATE_SLOT_COUNT) {
    return false;
  }
  return mutateSlot(idx, { ...getColorPalette() });
}

export async function applyColorTemplate(index) {
  const idx = Number(index);
  if (!Number.isInteger(idx) || idx < 0 || idx >= TEMPLATE_SLOT_COUNT) {
    return false;
  }
  if (!loaded) await loadColorTemplates();
  const slot = slots[idx];
  if (!slot?.colors) return false;
  return setColorPalette(slot.colors);
}

export async function clearColorTemplate(index) {
  const idx = Number(index);
  if (!Number.isInteger(idx) || idx < 0 || idx >= TEMPLATE_SLOT_COUNT) {
    return false;
  }
  return mutateSlot(idx, null);
}

/** Test helper — reset in-memory template state without touching the server. */
export function resetColorTemplatesForTests() {
  slots = emptySlots();
  loaded = false;
  loadPromise = null;
  revision = 0;
  generation += 1;
  mutationQueue = Promise.resolve();
}
