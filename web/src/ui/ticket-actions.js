// Synchronous ticket intents used by chart/stream adapters without importing
// the ticket's complete market/session orchestration graph.
let actions = {};
export function bindTicketActions(next) { actions = next; }
export const applyTicketPrice = (...args) => actions.applyTicketPrice?.(...args);
export const setOrderType = (...args) => actions.setOrderType?.(...args);
export const setSide = (...args) => actions.setSide?.(...args);
export const updateSummary = (...args) => actions.updateSummary?.(...args);
export const syncLimitAutoTrackState = (...args) => actions.syncLimitAutoTrackState?.(...args);
