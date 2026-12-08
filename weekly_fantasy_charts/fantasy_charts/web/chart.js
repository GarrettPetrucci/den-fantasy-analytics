'use strict';
const payload = JSON.parse(document.getElementById('chart-data').textContent);
const players = new Map(payload.chart.players.map(p => [p.player_id, p]));
const svg = document.querySelector('svg.chart');
const viewport = document.querySelector('.viewport');
const tooltip = document.getElementById('tooltip');
const details = document.getElementById('details');
let elements = [];
let visibleIds = new Set(players.keys());
const inspectNumber = n => new Intl.NumberFormat('en-US', {useGrouping:false, maximumFractionDigits:2}).format(n);
const signed = n => `${n > 0 ? '+' : ''}${inspectNumber(n)}`;
const reference = payload.chart.reference === 'historical' ? 'prior-game reference' : 'projection';
const referenceHeading = reference === 'projection' ? 'Projected' : 'Prior-game reference';
function description(p) {
  return `${p.name} · ${p.team} · ${p.position}\n${referenceHeading} PPR/G ${inspectNumber(p.projected)}   |   Actual PPR/G ${inspectNumber(p.actual)}\nPoints over ${reference}/G ${signed(p.difference)}   |   ${p.matched_games} matched games\nMatched weeks: ${p.matched_weeks.join(', ')}   |   ${p.quadrant}`;
}
function show(p, event, element) {
  tooltip.textContent = description(p);
  tooltip.hidden = false;
  const box = element.getBoundingClientRect();
  const x = event.clientX || box.right;
  const y = event.clientY || box.bottom;
  tooltip.style.left = `${Math.max(8, Math.min(x + 16, window.innerWidth - tooltip.offsetWidth - 8))}px`;
  tooltip.style.top = `${Math.max(8, Math.min(y + 14, window.innerHeight - tooltip.offsetHeight - 8))}px`;
}
function select(p, element) {
  elements.forEach(g => g.classList.toggle('selected', g === element));
  details.textContent = description(p) + '\n' + p.weekly_games.map(g => {
    const sample = g.reference ? ` (W${g.reference.map(r => r.week).join(', W')})` : '';
    return `W${g.week}: ${referenceHeading.toLowerCase()} ${inspectNumber(g.projected)}${sample} · actual ${inspectNumber(g.actual)} · ${g.team}`;
  }).join('  |  ');
}
function bindPlayers() {
  elements = [...svg.querySelectorAll('g.player')];
  elements.forEach(element => {
    const player = players.get(element.dataset.id);
    element.addEventListener('pointerenter', event => show(player, event, element));
    element.addEventListener('pointermove', event => show(player, event, element));
    element.addEventListener('focus', event => show(player, event, element));
    element.addEventListener('pointerleave', () => {tooltip.hidden = true;});
    element.addEventListener('blur', () => {tooltip.hidden = true;});
    element.addEventListener('click', () => select(player, element));
    element.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {event.preventDefault(); select(player, element);}
      if (event.key === 'Escape') tooltip.hidden = true;
    });
  });
}
document.getElementById('zoom').addEventListener('input', event => {
  svg.style.width = `${Math.max(viewport.clientWidth, 1500) * Number(event.target.value)}px`;
});
document.getElementById('reset').addEventListener('click', () => {
  document.getElementById('zoom').value = '1'; svg.style.width = '100%';
  viewport.scrollTo(0, 0); tooltip.hidden = true;
});
function search(event) {
  const query = event.target.value.toLowerCase().trim();
  let count = 0;
  elements.forEach(element => {
    const p = players.get(element.dataset.id);
    const found = visibleIds.has(p.player_id) && !!query && `${p.name} ${p.team}`.toLowerCase().includes(query);
    element.classList.toggle('found', found); if (found) count++;
  });
  document.getElementById('matches').textContent = query ? `${count} matching player${count === 1 ? '' : 's'}` : '';
}
document.getElementById('search').addEventListener('input', search);

const countInput = document.getElementById('player-count');
function snapConnectors() {
  // Match the renderer's chosen edge to the actual font/logo geometry.
  // Only the terminal coordinate moves; anchors and annotations stay fixed.
  const labels = new Map([...svg.querySelectorAll('g.player')].map(g => [g.dataset.id,g]));
  svg.querySelectorAll('.connector').forEach(connector => {
    if (connector.dataset.omitted === 'true') return;
    const b = labels.get(connector.dataset.id).getBBox();
    const values = connector.getAttribute('d').match(/-?\d+(?:\.\d+)?/g).map(Number);
    const points = [];
    for (let i=0;i<values.length;i+=2) points.push([values[i],values[i+1]]);
    const last = points[points.length-1];
    if (connector.dataset.attachment === 'left') last[0] = b.x;
    if (connector.dataset.attachment === 'right') last[0] = b.x+b.width;
    if (connector.dataset.attachment === 'top') last[1] = b.y;
    if (connector.dataset.attachment === 'bottom') last[1] = b.y+b.height;
    connector.setAttribute('d', 'M'+points.map(p => p.join(',')).join(' L'));
  });
}
function updateCount() {
  if (countInput.value === '' || !Number.isFinite(Number(countInput.value))) return;
  const count = Math.max(1, Math.min(payload.chart.players.length, Math.floor(Number(countInput.value))));
  countInput.value = String(count);
  const displayed = payload.chart.players.slice(0, count);
  visibleIds = new Set(displayed.map(p => p.player_id));
  const values = displayed.map(p => p.projected).sort((a,b) => a-b);
  const middle = Math.floor(count/2);
  const median = count % 2 ? values[middle] : (values[middle-1]+values[middle])/2;
  const view = payload.views[count];
  document.getElementById('plot-content').innerHTML = view.markup;
  for (const key of ['xmin','xmax','ymin','ymax','cutoff','zero']) svg.dataset[key] = String(view[key]);
  svg.dataset.visibleMedian = String(median);
  svg.dataset.visibleCount = String(count);
  bindPlayers();
  snapConnectors();
  elements.forEach(element => {
    const p = players.get(element.dataset.id);
    const direction = p.projected >= median ? 'right' : 'left';
    if (payload.chart.historical_actuals_only && Math.abs(p.difference) >= 1e-12) {
      const high = direction === 'right';
      const number = p.difference > 0 ? (high ? 1 : 2) : (high ? 4 : 3);
      p.quadrant = `Q${number} · ${high ? 'HIGH' : 'LOW'} BASELINE / ${p.difference > 0 ? 'ABOVE' : 'BELOW'} ${reference === 'projection' ? 'PROJECTION' : 'REFERENCE'}`;
    } else p.quadrant = Math.abs(p.difference) < 1e-12 ? (reference === 'projection' ? 'AT PROJECTION' : 'AT REFERENCE') : p.difference > 0 ?
      (direction === 'right' ? 'Q1 · HOLD' : 'Q2 · SELL HIGH') :
      (direction === 'right' ? 'Q4 · BUY LOW' : 'Q3 · AVOID');
    element.classList.remove('selected');
    element.style.display = visibleIds.has(p.player_id) ? '' : 'none';
    element.setAttribute('aria-hidden', String(!visibleIds.has(p.player_id)));
  });
  document.querySelectorAll('.player-mark, tbody tr[data-id]').forEach(node => {
    node.style.display = visibleIds.has(node.dataset.id) ? '' : 'none';
    const cell = node.querySelector('.quadrant-cell');
    if (cell) cell.textContent = players.get(node.dataset.id).quadrant;
  });
  document.getElementById('count-status').textContent = `Showing ${count} of ${payload.chart.players.length}`;
  const subtitle = document.getElementById('chart-subtitle');
  subtitle.textContent = payload.chart.selection_policy === 'starter_priority' ?
    subtitle.textContent.replace(/priority · \d+ players/, `priority · ${count} players`) :
    subtitle.textContent.replace(/Top \d+ by/, `Top ${count} by`);
  document.getElementById('chart-description').textContent = `${payload.chart.position}, ${payload.metadata.season}, ${count} displayed players. Signed labels show actual values; outlined arrows indicate vertical display clipping. Median ${median.toFixed(2)} ${referenceHeading.toLowerCase()} PPR/G.`;
  document.getElementById('median-method').textContent = `Median cutoff belongs to the currently displayed ${count} players: ${median.toFixed(4)} PPR/G.`;
  details.textContent = 'Select a displayed player to inspect matched weeks and weekly scores.';
  tooltip.hidden = true;
  search({target: document.getElementById('search')});
}
countInput.addEventListener('input', updateCount);
countInput.addEventListener('change', updateCount);
updateCount();
