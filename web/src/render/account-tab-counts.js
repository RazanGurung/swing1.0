import { getAccountTabCounts } from '../state/account-state.js';

export function updateTabCounts() {
  const counts = getAccountTabCounts();
  
  const $ = id => document.getElementById(id);
  
  const posCount = $('positionsCount');
  const ordCount = $('ordersCount');
  
  if (posCount) posCount.textContent = `(${counts.positions})`;
  if (ordCount) ordCount.textContent = `(${counts.orders})`;
}

