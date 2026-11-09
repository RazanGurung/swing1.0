// Chart labels receive command handlers from bootstrap. Keep them synchronous
// through dispatch so account/session capture still precedes any network wait.
const unavailable = () => { throw Error('Chart trading actions are not initialized'); };
export const chartLineActions = {
  cancelOid: unavailable, closePosition: unavailable,
  modifyLimitPrice: unavailable, modifyTriggerPrice: unavailable,
};
export function bindChartLineActions(actions) {
  for (const key of Object.keys(chartLineActions)) {
    if (typeof actions[key] !== 'function') throw Error(`Missing chart action: ${key}`);
  }
  Object.assign(chartLineActions, actions);
}
