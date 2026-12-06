// ---------- data helpers ----------
const lines = {}, groups = {}, equip = {}, refs = {};
R.groups.forEach(g => { groups[g.id] = g; g.lines.forEach(l => lines[l.id] = l); });
R.equipment.forEach(e => equip[e.id] = e); R.refs.forEach(x => refs[x.id] = x);
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const GLYPH = { 0.125: '⅛', 0.25: '¼', 0.333: '⅓', 0.375: '⅜', 0.5: '½', 0.625: '⅝', 0.667: '⅔', 0.75: '¾', 0.875: '⅞' };
function fracText(x) {
  let w = Math.floor(x + 1e-9), f = x - w, best = null, bd = 1;
  for (const k in GLYPH) { const d = Math.abs(f - +k); if (d < bd) { bd = d; best = k; } }
  if (f < 0.06) return String(w || 0);
  if (f > 0.94) return String(w + 1);
  return (w ? w : '') + GLYPH[best];
}
const TSP = { tsp: 1, tbsp: 3, cup: 48 };
function fmtVolume(q, unit, scaled) {
  if (unit === 'ml') return Math.round(q) + ' ml';
  if (!scaled && !(unit !== 'cup' && q * TSP[unit] >= 12)) return fracText(q) + ' ' + unit + (unit === 'cup' && q > 1 ? 's' : '');
  const tsp = q * TSP[unit];
  if (tsp >= 12) { // cups: nearest ¼ or ⅓
    const c = tsp / 48, a = Math.round(c * 4) / 4, b = Math.round(c * 3) / 3, v = Math.abs(a - c) <= Math.abs(b - c) ? a : b;
    return fracText(v) + ' cup' + (v > 1 ? 's' : '');
  }
  const t = Math.round(tsp * 8) / 8;
  if (t >= 3) { const tb = Math.floor(t / 3 + 1e-9), rem = t - tb * 3;
    return tb + ' tbsp' + (rem > 0.06 ? ' + ' + fracText(rem) + ' tsp' : ''); }
  return fracText(t) + ' tsp';
}
const fmtWeight = g => (g >= 10 ? Math.round(g) : Math.round(g * 10) / 10) + 'g';
function fmtMeasure(m, mult) {
  const scaled = mult !== 1, lo = m.min * mult, hi = m.max * mult;
  const one = v => m.kind === 'weight' ? fmtWeight(v) : m.kind === 'volume' ? fmtVolume(v, m.unit, scaled || m.approx) : fracText(v) + ' ' + (v > 1 && m.unit_plural ? m.unit_plural : m.unit);
  return hi > lo ? one(lo).replace(/\s?\S+$/, m.kind === 'weight' ? '' : '') + '–' + one(hi) : one(lo);
}
const itemName = (l, mult = S.scale) => { const c = l.measures.find(m => m.kind === 'count'); return c && l.primary === 'count' && c.min * mult > 1 && l.item_plural ? l.item_plural : l.item; };
function lineAmount(l, mult = S.scale) {
  const ms = {}; l.measures.forEach(m => ms[m.kind] = m);
  let vol = ms.volume;
  if (vol && vol.unit === 'ml') vol = { ...vol, min: vol.min / 236.6, max: vol.max / 236.6, unit: 'cup', approx: true }; // cups, never ml
  let p = l.primary === 'volume' ? vol : (ms[l.primary] || l.measures[0]); if (!p) return '';
  const small = vol && vol.min * mult * TSP[vol.unit] < 12 - 1e-6;            // below ¼ cup: tbsp/tsp only, never grams
  if (p.kind === 'weight' && vol && (small || !S.grams)) p = vol;              // grams off, or small: volume takes over
  const weighedSmall = small && l.primary === 'weight';
  let out = weighedSmall ? (() => { const tb = Math.round(vol.min * mult * TSP[vol.unit] / 3 * 4) / 4; return fracText(tb) + ' tbsp'; })() // nearest ¼ tbsp
                         : fmtMeasure(p, mult);
  if (S.grams && p.kind === 'weight' && vol) out += ` (~${fmtMeasure(vol, mult)})`;
  if (S.grams && p.kind === 'volume' && !small && ms.weight) out += ` (${fmtMeasure(ms.weight, mult)})`;
  const n = p.min * mult;
  if (p.kind === 'count' && n % 1 && /egg/i.test(l.item) && !/remainder|rest of|leftover/i.test(l.prep_note || '')) out += S.grams ? ` — whisk ${Math.ceil(n)}, use ${Math.round(n * 50)}g` : ` — whisk ${Math.ceil(n)}, use ${fracText(n / Math.ceil(n))} of it`;
  return out;
}

// ---------- scaling (rectangular family only in this recipe) ----------
const RECT = [['8×8', 64, 'square pan'], ['9×9', 81, 'square pan'], ['9×13', 117, 'rectangular pan'], ['13×18', 234, 'half sheet pan']];
R.equipment.forEach(e => e.size = (e.size || '').replace(/x/g, '×'));
const basePan = R.equipment.find(e => e.type === 'rect_pan');
const otherPan = R.equipment.find(e => /pan|sheet|tin/.test(e.name) && e.type !== 'other') || R.equipment[0];
function scaleInfo(s) { // PROTOTYPE assumption: a pan outside the Standard pans (e.g. cookie sheet) stays the same at every scale
  if (!basePan) return { ok: true, size: otherPan.size || '', name: otherPan.name, count: 1, warn: false };
  const base = RECT.find(p => p[0] === basePan.size);
  if (s === 1 || (s === 0.5 && base[0] === '13×18')) return { ok: true, size: base[0], name: base[2], count: 1, warn: false }; // a sheet stays a sheet at ½×
  const target = base[1] * s, hit = RECT.find(p => p[0] !== base[0] && Math.abs(p[1] - target) / target <= 0.10);
  if (hit) return { ok: true, size: hit[0], name: hit[2], count: 1, warn: true };
  if (s === 2) return { ok: true, size: base[0], name: base[2], count: 2, warn: false };
  return { ok: false, reason: `No standard square or rectangular pan is close enough to half of a ${base[0]} pan.` };
}
const yieldText = () => `${R.yield.quantity * S.scale} ${R.yield.unit}`;
const panText = () => { const i = scaleInfo(S.scale); return (i.count > 1 ? `2 × ` : '') + `${i.size ? i.size + ' ' : ''}${i.name}${i.count > 1 ? 's' : ''}`; };

// ---------- reference rendering ----------
function refHTML(id, mode) {
  const x = refs[id]; if (!x) return '?';
  const plural = (u, v) => (u === 'cup' && v > 1) ? 'cups' : u;
  let text, tip = '';
  if (x.kind === 'ingredient') {
    const l = lines[x.target]; const name = itemName(l, S.scale * x.fraction).toLowerCase();
    if (Math.abs(x.fraction - 1) < 1e-9) { text = name; tip = lineAmount(l); }
    else { text = `${name} (${lineAmount(l, S.scale * x.fraction)})`; }
    if (mode === 'dot' && tip) return `<span class="ref-dot" title="${esc(tip)}">${esc(text)}</span>`;
    if (mode === 'mark') return `<span class="ref-ing">${esc(text)}</span>`;
    return esc(text);
  }
  if (x.kind === 'group') return esc((groups[x.target].name || 'ingredients').toLowerCase());
  if (x.kind === 'equipment') { const e = equip[x.target]; return esc(e.type === 'rect_pan' ? scaleInfo(S.scale).name + (scaleInfo(S.scale).count > 1 ? 's' : '') : e.name); }
  const rng = (a, b) => b > a ? `${a}–${b}` : `${a}`;
  if (x.kind === 'temperature') { // stored in °F; the app works out °C (oven temps to the nearest 10)
    if (x.unit === 'C') return `<span class="font-semibold">${rng(x.min, x.max)}°C</span>`;
    const c = f => { const v = (f - 32) * 5 / 9; return f >= 200 ? Math.round(v / 10) * 10 : Math.round(v); };
    return `<span class="font-semibold">${rng(x.min, x.max)}°F (${rng(c(x.min), c(x.max))}°C)${x.convection ? `, ${x.convection}°F (${c(x.convection)}°C) convection` : ''}</span>`; }
  if (x.kind === 'duration') return `<span class="font-semibold">${rng(x.min, x.max)} ${x.max > 1 ? 'minutes' : 'minute'}</span>`;
  if (x.kind === 'amount') return `${rng(x.min, x.max)} ${plural(x.unit, x.max)}`;
  return '?';
}
const stepText = (t, mode) => esc(t).replace(/\{(r\d+)\}/g, (_, id) => refHTML(id, mode));
const method = () => D.methods[S.level];
function stepNeeds(step) { // ingredient/group refs used in a step + substeps, for "you'll need" chips
  const ids = [...(step.text + step.substeps.join(' ')).matchAll(/\{(r\d+)\}/g)].map(m => m[1]);
  const seen = new Set(), out = [];
  ids.forEach(id => { const x = refs[id]; if (!x || seen.has(id)) return; seen.add(id);
    if (x.kind === 'ingredient') { const l = lines[x.target]; out.push(`${lineAmount(l, S.scale * x.fraction).replace(/ \(~.*\)$/, '')} ${l.item.toLowerCase()}`); }
    if (x.kind === 'group') out.push(groups[x.target].name.toLowerCase()); });
  return [...new Set(out)];
}

